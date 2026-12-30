"""Cloud AI routes: nothing leaves unless enabled and the exact previewed bytes were approved."""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ai import assistant
from app.api.v1 import ai as ai_routes
from app.api.v1 import ai_cloud
from tests.api_helpers import API, PASSWORD, ApiEnv, build_env, key, make_client

KEY = "test-key"
ACCOUNT_NAME = "Zebra Salary Account"
INSIGHT = {
    "summary_headline": "Food was steady.",
    "key_observations": ["Food stayed near the same level."],
    "recommended_actions": ["Keep watching it."],
    "disclaimer": "Buy this fund.",
}
Handler = Callable[[httpx.Request], httpx.Response]


def reply(text: str | None = None) -> httpx.Response:
    text = json.dumps(INSIGHT) if text is None else text
    content = {"parts": [{"text": text}]}
    return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": content}]})


class Fake:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler: Handler = lambda _: reply()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def make_env(tmp_path: Path, fake: Fake, **settings: Any) -> ApiEnv:
    built = build_env(tmp_path, **settings)
    built.app.dependency_overrides[ai_cloud.get_cloud_client] = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(fake)
    )
    return built


@pytest.fixture
def fake() -> Fake:
    return Fake()


@pytest.fixture
def env(tmp_path: Path, fake: Fake) -> Iterator[ApiEnv]:
    built = make_env(tmp_path, fake, cloud_ai_enabled=True, cloud_ai_key=KEY)
    seed(built)
    yield built
    built.assert_ledger_clean()


def seed(env: ApiEnv) -> tuple[str, str]:
    account = env.account(ACCOUNT_NAME, opening_balance_minor=100_000_000, opening_date="2026-01-01")
    food = env.category("Food")
    env.expense(account, food, 300_000, "2026-10-05", description="Quokka Diner")
    env.expense(account, food, 320_000, "2026-11-05", description="Quokka Diner")
    body = {"name": "Therapy", "category_type": "EXPENSE", "is_sensitive_private": True}
    private = env.post("/categories", body, **key())["data"]["id"]
    env.expense(account, private, 200_000, "2026-11-06")
    env.expense(account, env.category("Wombat hobby"), 100_000, "2026-11-07")
    return account, food


def preview(env: ApiEnv) -> dict[str, Any]:
    response = env.client.post(f"{API}/ai/cloud/preview-payload")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def approval(shown: dict[str, Any]) -> dict[str, str]:
    return {"payload_hash": shown["payload_hash"], "consent_token": shown["consent_token"]}


def analyze(
    env: ApiEnv, body: dict[str, str], headers: dict[str, str] | None = None, client: Any = None
) -> httpx.Response:
    sender = client or env.client
    return sender.post(f"{API}/ai/cloud/analyze", json=body, headers=key() if headers is None else headers)


def error_code(response: httpx.Response) -> str:
    return response.json()["error"]["code"]


def requests_rows(env: ApiEnv) -> list[dict[str, Any]]:
    return [dict(r) for r in env.sql("SELECT * FROM ai_requests ORDER BY created_at, id")]


def consent_rows(env: ApiEnv) -> list[dict[str, Any]]:
    sql = "SELECT * FROM audit_events WHERE event_type = 'AI_CLOUD_CONSENT_GRANTED'"
    return [dict(r) for r in env.sql(sql)]


def status_of(env: ApiEnv) -> dict[str, Any]:
    return env.client.get(f"{API}/ai/cloud/status").json()["data"]


ROUTES = [("GET", "/ai/cloud/status"), ("POST", "/ai/cloud/preview-payload"), ("POST", "/ai/cloud/analyze")]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_needs_a_token(env: ApiEnv, fake: Fake, method: str, path: str) -> None:
    response = env.anon.request(method, f"{API}{path}", headers=key())
    assert response.status_code == 401
    assert fake.requests == []


def test_off_by_default_sends_nothing_on_every_route(tmp_path: Path, fake: Fake) -> None:
    env = make_env(tmp_path, fake, cloud_ai_key=KEY)
    seed(env)
    assert status_of(env)["enabled"] is False
    assert status_of(env)["configured"] is False
    shown = env.client.post(f"{API}/ai/cloud/preview-payload")
    sent = analyze(env, {"payload_hash": "a" * 64, "consent_token": "x.y"})
    for response in (shown, sent):
        assert response.status_code == 403
        assert response.json()["error"] == {"code": "AI_CLOUD_OFF", "message": "Cloud AI is turned off."}
    assert fake.requests == []
    assert consent_rows(env) == requests_rows(env) == []


def test_enabled_without_a_key_is_not_configured(tmp_path: Path, fake: Fake) -> None:
    env = make_env(tmp_path, fake, cloud_ai_enabled=True)
    seed(env)
    assert (status_of(env)["enabled"], status_of(env)["configured"]) == (True, False)
    shown = env.client.post(f"{API}/ai/cloud/preview-payload")
    sent = analyze(env, {"payload_hash": "a" * 64, "consent_token": "x.y"})
    for response in (shown, sent):
        assert (response.status_code, error_code(response)) == (503, "AI_CLOUD_NOT_CONFIGURED")
    assert fake.requests == []


def test_status_never_shows_the_key(env: ApiEnv) -> None:
    assert status_of(env) == {
        "enabled": True,
        "configured": True,
        "provider": "gemini",
        "provider_name": "Google Gemini",
        "model": "gemini-3.6-flash",
        "host": "generativelanguage.googleapis.com",
    }


def test_preview_sends_nothing_and_shows_only_safe_figures(env: ApiEnv, fake: Fake) -> None:
    shown = preview(env)
    assert fake.requests == []
    assert set(shown) == {
        "provider",
        "provider_name",
        "host",
        "model",
        "months",
        "request_body",
        "payload_hash",
        "consent_token",
        "expires_at",
    }
    assert [m["period"] for m in shown["months"]] == ["2026-10", "2026-11"]
    assert shown["months"][1]["category_expenses_inr"] == {
        "Food": 3000,
        "Other": 1000,
        "Redacted_Private": 2000,
    }
    assert shown["expires_at"] == "2026-11-12T10:10:00+05:30"
    for secret in (ACCOUNT_NAME, "Quokka", "Therapy", "Wombat", "Uncategorized", KEY):
        assert secret not in json.dumps(shown)
    assert shown["request_body"] == preview(env)["request_body"]


def test_analyze_sends_the_previewed_bytes_after_recording_consent(
    env: ApiEnv, fake: Fake, caplog: pytest.LogCaptureFixture
) -> None:
    shown = preview(env)
    seen_before_send: list[int] = []

    def check(_: httpx.Request) -> httpx.Response:
        seen_before_send.append(len(consent_rows(env)))
        return reply()

    fake.handler = check
    caplog.set_level(logging.DEBUG)
    response = analyze(env, approval(shown))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == {"insight", "provider_name", "model", "latency_ms"}
    assert data["insight"]["summary_headline"] == "Food was steady."
    assert "fund" not in data["insight"]["disclaimer"]
    [request] = fake.requests
    assert request.content == shown["request_body"].encode("utf-8")
    assert request.url.host == "generativelanguage.googleapis.com"
    assert request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(request.url)
    assert seen_before_send == [1]
    assert KEY not in response.text
    assert KEY not in caplog.text

    [consent] = consent_rows(env)
    assert consent["actor_device_id"] == env.device_id
    metadata = json.loads(consent["metadata_json"])
    assert metadata == {
        "provider": "gemini",
        "model": "gemini-3.6-flash",
        "payload_hash": shown["payload_hash"],
    }
    [row] = requests_rows(env)
    assert (row["requested_provider"], row["status"]) == ("CLOUD_GEMINI", "COMPLETED")
    assert row["sanitized_payload_hash"] == shown["payload_hash"]
    assert row["consent_signature"] == shown["consent_token"].split(".")[1]
    [stored] = env.sql("SELECT * FROM ai_insights")
    assert (stored["provider"], stored["insight_type"]) == ("CLOUD_GEMINI", "CLOUD_REVIEW")
    assert (stored["period_start"], stored["period_end"]) == ("2026-10-01", "2026-11-30")
    assert KEY not in json.dumps([consent, row, dict(stored)])


def test_openai_uses_its_own_host_and_header(tmp_path: Path, fake: Fake) -> None:
    env = make_env(tmp_path, fake, cloud_ai_enabled=True, cloud_ai_key=KEY, cloud_ai_provider="openai")
    seed(env)
    text = [{"type": "output_text", "text": json.dumps(INSIGHT)}]
    body = {"status": "completed", "output": [{"type": "message", "content": text}]}
    fake.handler = lambda _: httpx.Response(200, json=body)
    shown = preview(env)
    response = analyze(env, approval(shown))
    assert response.status_code == 200, response.text
    [request] = fake.requests
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.content == shown["request_body"].encode("utf-8")
    assert requests_rows(env)[0]["requested_provider"] == "CLOUD_OPENAI"


def assert_refused(env: ApiEnv, fake: Fake, response: httpx.Response, status: int, code: str) -> None:
    assert (response.status_code, error_code(response)) == (status, code), response.text
    assert fake.requests == []
    assert consent_rows(env) == []


def test_a_tampered_token_or_hash_is_refused_and_audited(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    for bad in ({**good, "consent_token": good["consent_token"] + "x"}, {**good, "payload_hash": "0" * 64}):
        assert_refused(env, fake, analyze(env, bad), 403, "AI_CONSENT_INVALID")
    assert [r["status"] for r in requests_rows(env)] == ["REJECTED_NO_CONSENT"] * 2


def test_an_expired_token_is_refused(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    env.clock.advance(minutes=10)
    assert_refused(env, fake, analyze(env, good), 403, "AI_CONSENT_INVALID")


def test_another_device_cannot_use_the_token(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    login = env.anon.post(f"{API}/auth/login", json={"password": PASSWORD, "device_name": "Phone"})
    other = make_client(env.app)
    other.headers["Authorization"] = f"Bearer {login.json()['data']['access_token']}"
    assert_refused(env, fake, analyze(env, good, client=other), 403, "AI_CONSENT_INVALID")


def test_a_changed_ledger_sends_nothing(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    account = env.account("Second", opening_balance_minor=1_000_000, opening_date="2026-01-01")
    env.expense(account, env.category("Fuel"), 500_000, "2026-11-09")
    response = analyze(env, good)
    assert_refused(env, fake, response, 409, "AI_PREVIEW_CHANGED")
    assert response.json()["error"]["message"] == "Your figures changed since the preview. Review it again."


def test_a_token_works_once(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    assert analyze(env, good).status_code == 200
    response = analyze(env, good)
    assert (response.status_code, error_code(response)) == (409, "AI_CONSENT_USED")
    assert len(fake.requests) == 1
    assert len(consent_rows(env)) == 1


def test_the_same_key_replays_and_sends_once(env: ApiEnv, fake: Fake) -> None:
    good, headers = approval(preview(env)), key()
    first = analyze(env, good, headers)
    second = analyze(env, good, headers)
    assert first.json() == second.json()
    assert len(fake.requests) == 1
    assert len(requests_rows(env)) == 1
    other = analyze(env, approval(preview(env)), headers)
    assert (other.status_code, error_code(other)) == (409, "IDEMPOTENCY_KEY_REUSED")


def test_analyze_needs_an_idempotency_key_and_bounded_input(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    assert error_code(analyze(env, good, headers={})) == "MISSING_IDEMPOTENCY_KEY"
    for bad in (
        {},
        {**good, "extra": "1"},
        {**good, "payload_hash": "A" * 64},
        {**good, "consent_token": "x" * 1025},
    ):
        assert analyze(env, bad).status_code == 422
    assert fake.requests == []


def test_nothing_to_review(tmp_path: Path, fake: Fake) -> None:
    env = make_env(tmp_path, fake, cloud_ai_enabled=True, cloud_ai_key=KEY)
    response = env.client.post(f"{API}/ai/cloud/preview-payload")
    assert (response.status_code, error_code(response)) == (409, "AI_NOTHING_TO_REVIEW")
    assert fake.requests == []


def raising(exc_type: type[httpx.HTTPError]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_type(f"boom {KEY}", request=request)

    return handler


def status_reply(status: int) -> Handler:
    return lambda _: httpx.Response(status, json={"error": {"message": "provider secret words"}})


@pytest.mark.parametrize(
    ("handler", "status", "code", "audit"),
    [
        (status_reply(401), 502, "AI_CLOUD_KEY_REJECTED", "PROVIDER_ERROR"),
        (status_reply(429), 503, "AI_CLOUD_LIMIT", "PROVIDER_ERROR"),
        (status_reply(404), 503, "AI_CLOUD_MODEL_MISSING", "PROVIDER_ERROR"),
        (status_reply(500), 502, "AI_CLOUD_ERROR", "PROVIDER_ERROR"),
        (raising(httpx.ReadTimeout), 504, "AI_CLOUD_TIMEOUT", "PROVIDER_ERROR"),
        (raising(httpx.ConnectError), 503, "AI_CLOUD_UNREACHABLE", "PROVIDER_ERROR"),
        (lambda _: httpx.Response(200, json={}), 502, "AI_CLOUD_DECLINED", "PROVIDER_ERROR"),
        (lambda _: reply("not json"), 502, "AI_INVALID_RESPONSE", "VALIDATION_FAILED"),
        (
            lambda _: reply(json.dumps({**INSIGHT, "summary_headline": "x" * 161})),
            502,
            "AI_INVALID_RESPONSE",
            "VALIDATION_FAILED",
        ),
    ],
)
def test_provider_errors_are_mapped_audited_and_use_up_the_consent(
    env: ApiEnv, fake: Fake, handler: Handler, status: int, code: str, audit: str
) -> None:
    fake.handler = handler
    good, headers = approval(preview(env)), key()
    response = analyze(env, good, headers)
    assert (response.status_code, error_code(response)) == (status, code), response.text
    for secret in (KEY, "boom", "provider secret words"):
        assert secret not in response.text
    [row] = requests_rows(env)
    assert row["status"] == audit
    assert env.sql("SELECT COUNT(*) AS n FROM ai_insights")[0]["n"] == 0
    assert error_code(analyze(env, good, headers)) == "AI_CONSENT_USED"
    assert len(fake.requests) == 1


def test_an_unexpected_error_is_audited_and_releases_the_lock(env: ApiEnv, fake: Fake) -> None:
    def explode(_: httpx.Request) -> httpx.Response:
        raise RuntimeError("transport bug")

    fake.handler = explode
    assert analyze(env, approval(preview(env))).status_code == 500
    assert not ai_routes.AI_LOCK.locked()
    assert [(r["purpose"], r["status"]) for r in requests_rows(env)] == [("CLOUD_REVIEW", "PROVIDER_ERROR")]


def test_cancellation_is_audited_and_releases_the_lock(env: ApiEnv, fake: Fake) -> None:
    def cancel(_: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    fake.handler = cancel
    good = approval(preview(env))
    try:
        analyze(env, good)
    except BaseException:  # noqa: BLE001 - how the test client surfaces a cancelled request varies
        pass
    assert not ai_routes.AI_LOCK.locked()
    assert [r["status"] for r in requests_rows(env)] == ["PROVIDER_ERROR"]


def test_analyze_is_refused_while_the_local_ai_is_busy(env: ApiEnv, fake: Fake) -> None:
    good = approval(preview(env))
    asyncio.run(ai_routes.AI_LOCK.acquire())
    try:
        response = analyze(env, good)
    finally:
        ai_routes.AI_LOCK.release()
    assert_refused(env, fake, response, 429, "AI_BUSY")


def test_cloud_posts_count_in_the_ai_rate_limit(tmp_path: Path, fake: Fake) -> None:
    env = make_env(tmp_path, fake, rate_limit_ai_per_minute=1)
    assert env.client.post(f"{API}/ai/cloud/preview-payload").status_code == 403
    assert error_code(env.client.post(f"{API}/ai/cloud/preview-payload")) == "RATE_LIMITED"


def failing(error: BaseException) -> Callable[..., None]:
    def fail(*_: Any, **__: Any) -> None:
        raise error

    return fail


@pytest.mark.parametrize("audit_also_fails", [False, True])
def test_the_answer_is_still_returned_when_storing_it_fails(
    env: ApiEnv,
    fake: Fake,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    audit_also_fails: bool,
) -> None:
    broken = failing(sqlite3.OperationalError("private detail"))
    monkeypatch.setattr(assistant, "record_insight", broken)
    if audit_also_fails:
        monkeypatch.setattr(assistant, "record_request", broken)
    good, headers = approval(preview(env)), key()
    response = analyze(env, good, headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["insight"]["summary_headline"] == "Food was steady."
    assert analyze(env, good, headers).json() == response.json()
    assert len(fake.requests) == 1
    rows = [(r["purpose"], r["status"], r["requested_provider"]) for r in requests_rows(env)]
    assert rows == ([] if audit_also_fails else [("CLOUD_REVIEW", "COMPLETED", "CLOUD_GEMINI")])
    assert "Could not store the cloud review." in caplog.text
    for secret in ("private detail", "Food was steady.", KEY):
        assert secret not in caplog.text


def test_cancellation_while_storing_still_propagates(env: ApiEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant, "record_insight", failing(asyncio.CancelledError()))
    good = approval(preview(env))
    response = None
    try:
        response = analyze(env, good)
    except BaseException:  # noqa: BLE001 - how the test client surfaces a cancelled request varies
        pass
    assert response is None or response.status_code != 200
    assert not ai_routes.AI_LOCK.locked()
