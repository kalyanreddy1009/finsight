"""Cloud provider client: fixed hosts, exact bytes, strict answer parsing. Mock transport only."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.ai import cloud_providers as cloud
from app.core.config import Settings

KEY = "test-key"
BODY = b'{"exact":"bytes \xe2\x82\xb9"}'
Handler = Callable[[httpx.Request], httpx.Response]


def gemini_reply(text: str = "answer", finish: str = "STOP") -> dict[str, Any]:
    parts = [{"text": "hidden thinking", "thought": True}, {"text": text[:3]}, {"text": text[3:]}]
    return {"candidates": [{"finishReason": finish, "content": {"parts": parts}}]}


def openai_reply(text: str = "answer", status: str = "completed") -> dict[str, Any]:
    message = {"type": "message", "content": [{"type": "output_text", "text": text}]}
    return {"status": status, "output": [{"type": "reasoning", "summary": []}, message]}


def generate(provider: str, handler: Handler, key: str = KEY, timeout: float = 5) -> str:
    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            made = cloud.CloudProvider(provider, "model-1", SecretStr(key), timeout, client=client)
            return await made.generate(BODY)

    return asyncio.run(run())


def failure(provider: str, handler: Handler, **kwargs: Any) -> str:
    with pytest.raises(cloud.CloudError) as caught:
        generate(provider, handler, **kwargs)
    assert KEY not in str(caught.value)
    assert caught.value.__suppress_context__ or caught.value.__context__ is None
    return caught.value.kind


@pytest.mark.parametrize(
    ("provider", "url", "header", "value", "reply"),
    [
        (
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/models/model-1:generateContent",
            "x-goog-api-key",
            KEY,
            gemini_reply(),
        ),
        ("openai", "https://api.openai.com/v1/responses", "authorization", f"Bearer {KEY}", openai_reply()),
    ],
)
def test_sends_the_exact_bytes_to_the_fixed_host(
    provider: str, url: str, header: str, value: str, reply: dict[str, Any]
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=reply)

    assert generate(provider, handler) == "answer"
    [request] = seen
    assert (request.method, str(request.url), request.content) == ("POST", url, BODY)
    assert request.headers[header] == value
    assert request.headers["content-type"] == "application/json"
    assert KEY not in str(request.url)


@pytest.mark.parametrize("provider", ["gemini", "openai"])
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, cloud.KEY_REJECTED),
        (403, cloud.KEY_REJECTED),
        (429, cloud.LIMIT),
        (404, cloud.MODEL_MISSING),
        (400, cloud.PROVIDER_ERROR),
        (500, cloud.PROVIDER_ERROR),
    ],
)
def test_http_status_maps_to_a_kind(provider: str, status: int, kind: str) -> None:
    assert failure(provider, lambda _: httpx.Response(status, json={"error": {"message": KEY}})) == kind


@pytest.mark.parametrize(
    "error",
    [
        {"status": "API_KEY_INVALID"},
        {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]},
    ],
)
def test_gemini_reports_a_bad_key_as_400(error: dict[str, Any]) -> None:
    handler = lambda _: httpx.Response(400, json={"error": error})  # noqa: E731
    assert failure("gemini", handler) == cloud.KEY_REJECTED
    assert failure("openai", handler) == cloud.PROVIDER_ERROR


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (httpx.ConnectError, cloud.UNREACHABLE),
        (httpx.ConnectTimeout, cloud.UNREACHABLE),
        (httpx.ReadTimeout, cloud.TIMEOUT),
        (httpx.ReadError, cloud.PROVIDER_ERROR),
    ],
)
def test_transport_failures(exc: type[httpx.HTTPError], kind: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc(f"boom {KEY}", request=request)

    assert failure("openai", handler) == kind


def test_total_deadline_covers_a_slow_server() -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=openai_reply())

    assert failure("openai", slow, timeout=0.05) == cloud.TIMEOUT  # type: ignore[arg-type]


def test_redirect_is_not_followed() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(307, headers={"Location": "https://evil.example/steal"})

    assert failure("openai", handler) == cloud.PROVIDER_ERROR
    assert seen == ["api.openai.com"]


def test_oversized_reply_is_refused() -> None:
    big = openai_reply("x" * (cloud.MAX_RESPONSE_BYTES + 1))
    assert failure("openai", lambda _: httpx.Response(200, json=big)) == cloud.INVALID_RESPONSE


@pytest.mark.parametrize("key", ["bad key", "bad\nkey", "k\u00e9y"])
def test_a_key_that_cannot_be_a_header_is_rejected_without_sending(key: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=openai_reply())

    assert failure("openai", handler, key=key) == cloud.KEY_REJECTED
    assert seen == []


@pytest.mark.parametrize(
    ("provider", "reply", "kind"),
    [
        ("gemini", {"promptFeedback": {"blockReason": "SAFETY"}}, cloud.DECLINED),
        ("gemini", gemini_reply(finish="SAFETY"), cloud.DECLINED),
        ("gemini", gemini_reply(finish="MAX_TOKENS"), cloud.INVALID_RESPONSE),
        ("gemini", {"candidates": gemini_reply()["candidates"] * 2}, cloud.INVALID_RESPONSE),
        ("gemini", {"candidates": [{"finishReason": "STOP"}]}, cloud.INVALID_RESPONSE),
        ("gemini", [], cloud.INVALID_RESPONSE),
        ("openai", openai_reply(status="incomplete"), cloud.INVALID_RESPONSE),
        ("openai", openai_reply(status="failed"), cloud.PROVIDER_ERROR),
        (
            "openai",
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]},
            cloud.DECLINED,
        ),
        ("openai", {"status": "completed", "output": []}, cloud.INVALID_RESPONSE),
        ("openai", {"status": "completed", "output": "no"}, cloud.INVALID_RESPONSE),
    ],
)
def test_unusable_answers(provider: str, reply: Any, kind: str) -> None:
    assert failure(provider, lambda _: httpx.Response(200, json=reply)) == kind


def test_non_json_reply_is_invalid() -> None:
    assert failure("gemini", lambda _: httpx.Response(200, text="<html>")) == cloud.INVALID_RESPONSE


@pytest.mark.parametrize("provider", ["gemini", "openai"])
def test_request_document_asks_for_json_and_no_storage(provider: str) -> None:
    document = cloud.request_document(provider, "model-1", "system words", "user words")
    text = json.dumps(document)
    assert document["store"] is False
    assert "system words" in text
    assert "user words" in text
    assert "disclaimer" not in text
    assert "maxLength" not in text
    assert '"additionalProperties": false' in text


def test_settings_defaults_are_off_with_a_model_per_provider() -> None:
    settings = Settings()
    assert (settings.cloud_ai_enabled, settings.cloud_ai_provider) == (False, "gemini")
    assert (settings.cloud_ai_model, settings.cloud_ai_key) == (None, None)
    assert cloud.model_for("gemini", None) == "gemini-3.6-flash"
    assert cloud.model_for("openai", None) == "gpt-5.4-mini"
    assert cloud.model_for("openai", "other-1") == "other-1"


@pytest.mark.parametrize("model", ["../x", "a/b", "a?b=1", "a b", "-a", "a" * 101, "ok\n"])
def test_settings_refuse_a_model_that_is_unsafe_in_a_url(model: str) -> None:
    with pytest.raises(ValidationError):
        Settings(cloud_ai_model=model)


def test_blank_settings_mean_none_and_the_key_is_not_shown() -> None:
    blank = Settings(cloud_ai_key="   ", cloud_ai_model="")
    assert (blank.cloud_ai_key, blank.cloud_ai_model) == (None, None)
    settings = Settings(cloud_ai_key=f" {KEY}\n")
    assert settings.cloud_ai_key is not None
    assert settings.cloud_ai_key.get_secret_value() == KEY
    assert KEY not in repr(settings)


class Unread(httpx.AsyncByteStream):
    """A reply body that records whether anyone started reading it."""

    def __init__(self) -> None:
        self.read = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.read = True
        yield json.dumps(openai_reply()).encode()


@pytest.mark.parametrize("provider", ["gemini", "openai"])
def test_asks_for_an_uncompressed_reply(provider: str) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["accept-encoding"])
        return httpx.Response(200, json=gemini_reply() if provider == "gemini" else openai_reply())

    generate(provider, handler)
    assert seen == ["identity"]


@pytest.mark.parametrize("status", [200, 500])
@pytest.mark.parametrize("encoding", ["gzip", "br", "deflate", "identity, gzip"])
def test_a_compressed_reply_is_refused_before_its_body_is_read(status: int, encoding: str) -> None:
    body = Unread()
    headers = {"Content-Encoding": encoding}
    kind = failure("openai", lambda _: httpx.Response(status, headers=headers, stream=body))
    assert kind == cloud.INVALID_RESPONSE
    assert body.read is False


def test_an_identity_encoded_reply_is_accepted() -> None:
    reply = openai_reply()
    headers = {"Content-Encoding": "Identity"}
    assert generate("openai", lambda _: httpx.Response(200, headers=headers, json=reply)) == "answer"


def test_the_default_client_is_locked_down(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[dict[str, Any]] = []
    real_client = httpx.AsyncClient

    def recorder(**kwargs: Any) -> httpx.AsyncClient:
        made.append(kwargs)
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=openai_reply()))
        return real_client(**kwargs, transport=transport)

    monkeypatch.setattr(cloud.httpx, "AsyncClient", recorder)
    provider = cloud.CloudProvider("openai", "model-1", SecretStr(KEY), 5)
    assert asyncio.run(provider.generate(BODY)) == "answer"
    [kwargs] = made
    assert kwargs["follow_redirects"] is False
    assert kwargs["trust_env"] is False
    assert kwargs.get("verify", True) is True
