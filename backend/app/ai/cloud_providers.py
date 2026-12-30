"""Optional cloud AI client (Gemini, OpenAI): fixed https hosts, exact bytes out, strict answers in.

Nothing here decides what may leave the computer: ``generate`` sends the bytes it is given, which the
caller built and the owner approved. Errors carry only a kind, never the key or the provider's text.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

GEMINI = "gemini"
OPENAI = "openai"

GEMINI_HOST = "generativelanguage.googleapis.com"
OPENAI_HOST = "api.openai.com"

MAX_RESPONSE_BYTES = 256 * 1024
MAX_OUTPUT_TOKENS = 8192
SCHEMA_NAME = "monthly_review"

KEY_REJECTED = "KEY_REJECTED"
LIMIT = "LIMIT"
MODEL_MISSING = "MODEL_MISSING"
TIMEOUT = "TIMEOUT"
UNREACHABLE = "UNREACHABLE"
DECLINED = "DECLINED"
PROVIDER_ERROR = "PROVIDER_ERROR"
INVALID_RESPONSE = "INVALID_RESPONSE"

_GEMINI_DECLINED = frozenset({"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"})
_STATUS_KINDS = {401: KEY_REJECTED, 403: KEY_REJECTED, 404: MODEL_MISSING, 429: LIMIT}
_BAD_KEY_REASON = "API_KEY_INVALID"

_TEXT = {"type": "string"}
# Kept minimal: both providers' strict modes reject some keywords. Lengths are enforced locally.
REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary_headline": _TEXT,
        "key_observations": {"type": "array", "items": _TEXT},
        "recommended_actions": {"type": "array", "items": _TEXT},
    },
    "required": ["summary_headline", "key_observations", "recommended_actions"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    host: str
    default_model: str
    audit_name: str


PROVIDERS = {
    GEMINI: ProviderSpec("Google Gemini", GEMINI_HOST, "gemini-3.6-flash", "CLOUD_GEMINI"),
    OPENAI: ProviderSpec("OpenAI", OPENAI_HOST, "gpt-5.4-mini", "CLOUD_OPENAI"),
}


class CloudError(Exception):
    """A failed cloud call; ``kind`` is one of the module constants above."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def model_for(provider: str, model: str | None) -> str:
    return model or PROVIDERS[provider].default_model


def request_document(provider: str, model: str, system: str, user: str) -> dict[str, Any]:
    """The request body as data. The caller serializes it once; those bytes are shown and sent."""
    if provider == GEMINI:
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": REVIEW_SCHEMA,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
            },
            "store": False,
        }
    return {
        "model": model,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "text": {
            "format": {"type": "json_schema", "name": SCHEMA_NAME, "strict": True, "schema": REVIEW_SCHEMA}
        },
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "store": False,
    }


def _usable_key(key: str) -> bool:
    """Printable ASCII without spaces. Anything else would fail inside httpx with the key in the error."""
    return bool(key) and key.isascii() and key.isprintable() and " " not in key


class CloudProvider:
    def __init__(
        self,
        provider: str,
        model: str,
        key: SecretStr,
        timeout_seconds: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._key = key
        self._client = client

    def _url(self) -> str:
        if self.provider == GEMINI:
            return f"https://{GEMINI_HOST}/v1beta/models/{self.model}:generateContent"
        return f"https://{OPENAI_HOST}/v1/responses"

    def _headers(self) -> dict[str, str]:
        key = self._key.get_secret_value()
        if not _usable_key(key):
            raise CloudError(KEY_REJECTED)
        auth = {"x-goog-api-key": key} if self.provider == GEMINI else {"Authorization": f"Bearer {key}"}
        # The size cap counts decoded bytes, so no compression: a small reply must not expand in memory.
        return {**auth, "Content-Type": "application/json", "Accept-Encoding": "identity"}

    async def generate(self, body: bytes) -> str:
        """Send ``body`` unchanged and return the model's answer text, under one total deadline."""
        headers = self._headers()
        try:
            async with asyncio.timeout(self.timeout_seconds):
                if self._client is not None:
                    status, content = await self._post(self._client, headers, body)
                else:
                    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                        status, content = await self._post(client, headers, body)
        except (TimeoutError, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout):
            raise CloudError(TIMEOUT) from None
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise CloudError(UNREACHABLE) from None
        except httpx.HTTPError:
            raise CloudError(PROVIDER_ERROR) from None
        if status != 200:
            raise CloudError(self._status_kind(status, content))
        data = _parse_json(content)
        return _gemini_text(data) if self.provider == GEMINI else _openai_text(data)

    async def _post(
        self, client: httpx.AsyncClient, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        async with client.stream(
            "POST",
            self._url(),
            content=body,
            headers=headers,
            timeout=self.timeout_seconds,
            follow_redirects=False,
        ) as response:
            if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise CloudError(INVALID_RESPONSE)
            return response.status_code, await _read_capped(response)

    def _status_kind(self, status: int, content: bytes) -> str:
        if status == 400 and self.provider == GEMINI and _says_bad_key(content):
            return KEY_REJECTED
        return _STATUS_KINDS.get(status, PROVIDER_ERROR)


async def _read_capped(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            raise CloudError(INVALID_RESPONSE)
        chunks.append(chunk)
    return b"".join(chunks)


def _parse_json(content: bytes) -> dict[str, Any]:
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        raise CloudError(INVALID_RESPONSE) from None
    if not isinstance(data, dict):
        raise CloudError(INVALID_RESPONSE)
    return data


def _says_bad_key(content: bytes) -> bool:
    try:
        error = _parse_json(content).get("error")
    except CloudError:
        return False
    if not isinstance(error, dict):
        return False
    details = error.get("details")
    items = details if isinstance(details, list) else []
    reasons = [item.get("reason") for item in items if isinstance(item, dict)]
    return _BAD_KEY_REASON in (error.get("status"), error.get("reason"), *reasons)


def _dicts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise CloudError(INVALID_RESPONSE)
    return value


def _joined(parts: list[dict[str, Any]]) -> str:
    texts = [part.get("text") for part in parts]
    if not texts or not all(isinstance(text, str) for text in texts):
        raise CloudError(INVALID_RESPONSE)
    return "".join(texts)


def _gemini_text(data: dict[str, Any]) -> str:
    if not data.get("candidates"):
        raise CloudError(DECLINED)
    candidates = _dicts(data["candidates"])
    if len(candidates) != 1:
        raise CloudError(INVALID_RESPONSE)
    reason = candidates[0].get("finishReason")
    if reason != "STOP":
        declined = isinstance(reason, str) and reason in _GEMINI_DECLINED
        raise CloudError(DECLINED if declined else INVALID_RESPONSE)
    content = candidates[0].get("content")
    if not isinstance(content, dict):
        raise CloudError(INVALID_RESPONSE)
    return _joined([part for part in _dicts(content.get("parts")) if part.get("thought") is not True])


def _openai_text(data: dict[str, Any]) -> str:
    status = data.get("status")
    if status != "completed":
        details = data.get("incomplete_details")
        if isinstance(details, dict) and details.get("reason") == "content_filter":
            raise CloudError(DECLINED)
        raise CloudError(PROVIDER_ERROR if status == "failed" else INVALID_RESPONSE)
    messages = [item for item in _dicts(data.get("output")) if item.get("type") == "message"]
    parts = [part for message in messages for part in _dicts(message.get("content"))]
    if any(part.get("type") == "refusal" for part in parts):
        raise CloudError(DECLINED)
    return _joined([part for part in parts if part.get("type") == "output_text"])
