"""Local-only AI assistant endpoints (Ollama on loopback). Read-only: nothing here writes the ledger."""

import asyncio
import hashlib
import json
import logging
import sqlite3
import time
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import ValidationError

from app.ai import assistant, tool_agent
from app.ai import ollama_provider as ollama
from app.ai.privacy_filter import DEFAULT_DISCLAIMER, AIInsightResponseSchema
from app.api.deps import AiReplaysDep, ClockDep, Conn, DeviceId, IdempotencyKey, SettingsDep
from app.api.envelope import ok
from app.api.errors import ApiError
from app.api.v1.schemas import ChatIn
from app.core.config import Settings
from app.core.replay_cache import ReplayCache, ReplayMismatchError
from app.database.session import connect
from app.finance.ledger_service import IdempotencyConflictError
from app.mcp import server as mcp_server

logger = logging.getLogger("finsight.api")
router = APIRouter(prefix="/ai", tags=["ai"])

# One AI request at a time; a second caller is refused rather than queued.
AI_LOCK = asyncio.Lock()

_ERRORS: dict[str, tuple[int, str, str]] = {
    ollama.UNREACHABLE: (503, "AI_UNAVAILABLE", "The local AI is not running. Start Ollama, then try again."),
    ollama.MODEL_MISSING: (
        503,
        "AI_MODEL_MISSING",
        "The AI model is not installed. Install the model in Ollama, then try again.",
    ),
    ollama.NOT_LOCAL: (
        503,
        "AI_NOT_LOCAL",
        "The AI address is not on this computer. Point the Ollama URL at localhost to use the assistant.",
    ),
    ollama.MODEL_NOT_LOCAL: (
        503,
        "AI_NOT_LOCAL",
        "The AI model runs in the cloud, not on this computer. Choose a local model to use the assistant.",
    ),
    ollama.TIMEOUT: (504, "AI_TIMEOUT", "The local AI took too long to answer. Try again in a moment."),
    ollama.PROVIDER_ERROR: (
        502,
        "AI_PROVIDER_ERROR",
        "The local AI reported an error. Check that Ollama is healthy, then try again.",
    ),
    ollama.INVALID_RESPONSE: (
        502,
        "AI_INVALID_RESPONSE",
        "The local AI sent an answer that could not be used. Try again.",
    ),
}
_BUSY = ApiError(429, "AI_BUSY", "The AI is busy with another request. Wait a moment, then try again.")


def get_ollama_provider(settings: SettingsDep) -> ollama.OllamaProvider:
    """Overridable in tests (``app.dependency_overrides``) to inject a mock transport."""
    return ollama.OllamaProvider(settings.ollama_url, settings.ollama_model, settings.ai_timeout_seconds)


Provider = Annotated[ollama.OllamaProvider, Depends(get_ollama_provider)]


def _api_error(kind: str) -> ApiError:
    status, code, message = _ERRORS[kind]
    return ApiError(status, code, message)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


@router.get("/status")
async def status(provider: Provider, _: DeviceId) -> dict:
    try:
        result = await provider.status()
    except ollama.OllamaError as exc:
        raise _api_error(exc.kind) from None
    return ok(
        {
            "provider": assistant.PROVIDER,
            "reachable": result.reachable,
            "model": provider.model,
            "model_available": result.reachable and ollama.model_installed(provider.model, result.models),
            "installed_models": result.models,
            "local_only": True,
        }
    )


@router.post("/chat")
async def chat(
    body: ChatIn,
    conn: Conn,
    clock: ClockDep,
    provider: Provider,
    settings: SettingsDep,
    device_id: DeviceId,
    key: IdempotencyKey,
    replays: AiReplaysDep,
) -> dict:
    _guard(provider)
    replay_key = f"{device_id}:{key}"
    fingerprint = _digest(json.dumps(body.model_dump(), sort_keys=True))
    stored = _replay_lookup(replays, replay_key, fingerprint)
    if stored is not None:
        return ok(stored)
    async with _exclusive():
        digest = _chat_digest(len(body.question), [])
        started = time.monotonic()
        try:
            result = await _answer_with_tools(provider, settings, clock().date(), body)
        except ollama.OllamaError as exc:
            _audit_failure(conn, "CHAT", digest, exc, started)
            raise _api_error(exc.kind) from None
        except BaseException:
            _audit_unexpected(conn, "CHAT", digest, started)
            raise
        latency = _elapsed_ms(started)
        names = [use.name for use in result.tools_used]
        assistant.record_request(conn, "CHAT", _chat_digest(len(body.question), names), "COMPLETED", latency)
        tools_used = [{"name": use.name, "ok": use.ok} for use in result.tools_used]
        data = {
            "answer": result.answer,
            "model": provider.model,
            "latency_ms": latency,
            "tools_used": tools_used,
        }
        replays.put(replay_key, fingerprint, data)
    return ok(data)


async def _answer_with_tools(
    provider: ollama.OllamaProvider, settings: Settings, today: date, body: ChatIn
) -> tool_agent.ToolAnswer:
    history = [m.model_dump() for m in body.history]
    reader = _open_tool_reader(settings)
    try:
        return await tool_agent.answer_with_tools(
            provider, reader, today, body.question, history, time_limit=settings.ai_timeout_seconds
        )
    finally:
        reader.close()


def _chat_digest(question_length: int, tool_names: list[str]) -> str:
    """Audit digest of a chat request: the question's length and the tools used, never the text."""
    canonical = json.dumps({"question_len": question_length, "tools": tool_names}, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _open_tool_reader(settings: Settings) -> sqlite3.Connection:
    """A read-only connection for the tools, so the model's tool calls cannot write the ledger."""
    if settings.db_driver == "sqlcipher":
        # The MCP server's own opener has no key support, so open as the app does and then block writes.
        conn = connect(settings.db_path, settings.db_key.get_secret_value() if settings.db_key else None)
        conn.execute("PRAGMA query_only = ON")
        return conn
    try:
        return mcp_server.open_readonly(mcp_server.resolve_db_path(settings))
    except mcp_server.DatabaseUnavailableError:
        raise ollama.OllamaError(ollama.PROVIDER_ERROR) from None


@router.post("/insight")
async def insight(
    conn: Conn,
    clock: ClockDep,
    provider: Provider,
    device_id: DeviceId,
    key: IdempotencyKey,
    replays: AiReplaysDep,
) -> dict:
    _guard(provider)
    replay_key = f"{device_id}:{key}"
    fingerprint = _digest("insight")
    stored = _replay_lookup(replays, replay_key, fingerprint)
    if stored is not None:
        return ok(stored)
    today = clock().date()
    async with _exclusive():
        facts = assistant.build_facts(conn, today)
        digest = assistant.facts_hash(facts)
        schema = AIInsightResponseSchema.model_json_schema()
        started = time.monotonic()
        try:
            raw = await provider.chat(assistant.insight_messages(facts), schema)
            parsed = AIInsightResponseSchema.model_validate_json(raw)
        except ValidationError:
            _audit_failure(conn, "INSIGHT", digest, ollama.OllamaError(ollama.INVALID_RESPONSE), started)
            raise _api_error(ollama.INVALID_RESPONSE) from None
        except ollama.OllamaError as exc:
            _audit_failure(conn, "INSIGHT", digest, exc, started)
            raise _api_error(exc.kind) from None
        except BaseException:
            _audit_unexpected(conn, "INSIGHT", digest, started)
            raise
        latency = _elapsed_ms(started)
        result = parsed.model_copy(update={"disclaimer": DEFAULT_DISCLAIMER}).model_dump()
        assistant.record_insight(conn, digest, latency, today, result)
        data = {"insight": result, "model": provider.model, "latency_ms": latency}
        replays.put(replay_key, fingerprint, data)
    return ok(data)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _replay_lookup(replays: ReplayCache, replay_key: str, fingerprint: str) -> dict[str, Any] | None:
    """A stored answer for this key, or None. A key reused for another request is a 409."""
    try:
        return replays.get(replay_key, fingerprint)
    except ReplayMismatchError:
        raise IdempotencyConflictError("Idempotency key reused with different arguments.") from None


def _guard(provider: ollama.OllamaProvider) -> None:
    try:
        provider.ensure_local()
    except ollama.OllamaError as exc:
        raise _api_error(exc.kind) from None


class _exclusive:  # noqa: N801 - used as a context manager
    async def __aenter__(self) -> None:
        if AI_LOCK.locked():
            raise _BUSY
        await AI_LOCK.acquire()

    async def __aexit__(self, *exc_info: object) -> None:
        AI_LOCK.release()


def _audit_failure(
    conn: sqlite3.Connection, purpose: str, digest: str, exc: ollama.OllamaError, started: float
) -> None:
    outcome = "VALIDATION_FAILED" if exc.kind == ollama.INVALID_RESPONSE else "PROVIDER_ERROR"
    assistant.record_request(conn, purpose, digest, outcome, _elapsed_ms(started))


def _audit_unexpected(conn: sqlite3.Connection, purpose: str, digest: str, started: float) -> None:
    """Best-effort PROVIDER_ERROR row for an unexpected exit (including cancellation); never masks it."""
    try:
        assistant.record_request(conn, purpose, digest, "PROVIDER_ERROR", _elapsed_ms(started))
    except Exception:  # noqa: BLE001 - the original exception is re-raised by the caller
        logger.warning("Could not write the AI audit row.")
