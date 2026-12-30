"""Optional cloud AI monthly review: off by default, previewed, and sent only with one-time consent."""

import sqlite3
import time
from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from pydantic import SecretStr, ValidationError

from app.ai import assistant
from app.ai import cloud_providers as cloud
from app.ai import cloud_review as review
from app.ai.privacy_filter import DEFAULT_DISCLAIMER, AIInsightResponseSchema
from app.api.deps import AiReplaysDep, ClockDep, Conn, DeviceId, IdempotencyKey, SettingsDep
from app.api.envelope import ok
from app.api.errors import ApiError
from app.api.v1 import ai as local_ai
from app.api.v1.schemas import CloudAnalyzeIn
from app.core.config import Settings

router = APIRouter(prefix="/ai/cloud", tags=["ai"])

_ERRORS: dict[str, tuple[int, str, str]] = {
    cloud.KEY_REJECTED: (
        502,
        "AI_CLOUD_KEY_REJECTED",
        "The cloud AI did not accept the key. Check FINSIGHT_CLOUD_AI_KEY, then review again.",
    ),
    cloud.LIMIT: (503, "AI_CLOUD_LIMIT", "The cloud AI account has reached its limit. Try again later."),
    cloud.MODEL_MISSING: (
        503,
        "AI_CLOUD_MODEL_MISSING",
        "The cloud AI does not offer this model. Check FINSIGHT_CLOUD_AI_MODEL, then review again.",
    ),
    cloud.TIMEOUT: (504, "AI_CLOUD_TIMEOUT", "The cloud AI took too long to answer. Try again in a moment."),
    cloud.UNREACHABLE: (
        503,
        "AI_CLOUD_UNREACHABLE",
        "The cloud AI could not be reached. Check the internet connection, then try again.",
    ),
    cloud.DECLINED: (502, "AI_CLOUD_DECLINED", "The cloud AI declined to answer. Try again later."),
    cloud.PROVIDER_ERROR: (502, "AI_CLOUD_ERROR", "The cloud AI reported an error. Try again later."),
    cloud.INVALID_RESPONSE: (
        502,
        "AI_INVALID_RESPONSE",
        "The cloud AI sent an answer that could not be used. Try again.",
    ),
}
_OFF = ApiError(403, "AI_CLOUD_OFF", "Cloud AI is turned off.")
_NOT_CONFIGURED = ApiError(
    503, "AI_CLOUD_NOT_CONFIGURED", "Cloud AI has no key. Set FINSIGHT_CLOUD_AI_KEY, then restart."
)
_NOTHING = ApiError(
    409, "AI_NOTHING_TO_REVIEW", "There is nothing to review yet. Add some transactions first."
)
_INVALID_CONSENT = ApiError(403, "AI_CONSENT_INVALID", "This approval is not valid. Review it again.")
_CHANGED = ApiError(409, "AI_PREVIEW_CHANGED", "Your figures changed since the preview. Review it again.")
_USED = ApiError(409, "AI_CONSENT_USED", "This approval was already used. Review it again.")


def get_cloud_client() -> httpx.AsyncClient | None:
    """None means a fresh client per call. Tests override this with a mock transport."""
    return None


CloudClient = Annotated[httpx.AsyncClient | None, Depends(get_cloud_client)]


def _model(settings: Settings) -> str:
    return cloud.model_for(settings.cloud_ai_provider, settings.cloud_ai_model)


def _require_key(settings: Settings) -> SecretStr:
    if not settings.cloud_ai_enabled:
        raise _OFF
    if settings.cloud_ai_key is None:
        raise _NOT_CONFIGURED
    return settings.cloud_ai_key


def _secret(settings: Settings) -> str:
    # create_app refuses to start without a long enough JWT secret.
    return settings.jwt_secret.get_secret_value() if settings.jwt_secret else ""


def _describe(settings: Settings) -> dict[str, str]:
    spec = cloud.PROVIDERS[settings.cloud_ai_provider]
    return {
        "provider": settings.cloud_ai_provider,
        "provider_name": spec.name,
        "host": spec.host,
        "model": _model(settings),
    }


@router.get("/status")
async def status(settings: SettingsDep, _: DeviceId) -> dict:
    configured = settings.cloud_ai_enabled and settings.cloud_ai_key is not None
    return ok({"enabled": settings.cloud_ai_enabled, "configured": configured, **_describe(settings)})


@router.post("/preview-payload")
async def preview_payload(conn: Conn, clock: ClockDep, settings: SettingsDep, device_id: DeviceId) -> dict:
    _require_key(settings)
    now = clock()
    try:
        built = review.build_review(conn, now.date(), settings.cloud_ai_provider, _model(settings))
    except review.NothingToReview:
        raise _NOTHING from None
    token, expires = review.issue_consent(
        _secret(settings),
        now.timestamp(),
        payload_hash=built.payload_hash,
        provider=settings.cloud_ai_provider,
        model=_model(settings),
        device_id=device_id,
    )
    return ok(
        {
            **_describe(settings),
            "months": built.months,
            "request_body": built.body.decode("utf-8"),
            "payload_hash": built.payload_hash,
            "consent_token": token,
            "expires_at": datetime.fromtimestamp(expires, tz=now.tzinfo).isoformat(),
        }
    )


@router.post("/analyze")
async def analyze(
    body: CloudAnalyzeIn,
    conn: Conn,
    clock: ClockDep,
    settings: SettingsDep,
    client: CloudClient,
    device_id: DeviceId,
    key: IdempotencyKey,
    replays: AiReplaysDep,
) -> dict:
    api_key = _require_key(settings)
    replay_key = f"{device_id}:{key}"
    fingerprint = local_ai._digest(review.canonical_json(body.model_dump()).decode("utf-8"))
    stored = local_ai._replay_lookup(replays, replay_key, fingerprint)
    if stored is not None:
        return ok(stored)
    async with local_ai._exclusive():
        consent = _verify(conn, settings, clock(), body, device_id)
        built = _rebuild(conn, clock(), settings, body.payload_hash)
        _grant(conn, settings, consent, device_id, built)
        provider = cloud.CloudProvider(
            settings.cloud_ai_provider,
            _model(settings),
            api_key,
            settings.ai_timeout_seconds,
            client=client,
        )
        data = await _send_and_record(conn, provider, built, consent, clock())
        replays.put(replay_key, fingerprint, data)
    return ok(data)


def _verify(
    conn: sqlite3.Connection, settings: Settings, now: datetime, body: CloudAnalyzeIn, device_id: str
) -> review.Consent:
    try:
        return review.verify_consent(
            _secret(settings),
            now.timestamp(),
            body.consent_token,
            payload_hash=body.payload_hash,
            provider=settings.cloud_ai_provider,
            model=_model(settings),
            device_id=device_id,
        )
    except review.ConsentInvalid:
        assistant.record_request(
            conn,
            review.PURPOSE,
            body.payload_hash,
            "REJECTED_NO_CONSENT",
            0,
            provider=cloud.PROVIDERS[settings.cloud_ai_provider].audit_name,
        )
        raise _INVALID_CONSENT from None


def _rebuild(
    conn: sqlite3.Connection, now: datetime, settings: Settings, approved_hash: str
) -> review.Review:
    """The request as it would be built now; it must still be the one that was approved."""
    try:
        built = review.build_review(conn, now.date(), settings.cloud_ai_provider, _model(settings))
    except review.NothingToReview:
        raise _CHANGED from None
    if built.payload_hash != approved_hash:
        raise _CHANGED
    return built


def _grant(
    conn: sqlite3.Connection,
    settings: Settings,
    consent: review.Consent,
    device_id: str,
    built: review.Review,
) -> None:
    metadata = {
        "provider": settings.cloud_ai_provider,
        "model": _model(settings),
        "payload_hash": built.payload_hash,
    }
    try:
        review.grant_consent(conn, consent, device_id, metadata)
    except review.ConsentUsed:
        raise _USED from None


async def _send_and_record(
    conn: sqlite3.Connection,
    provider: cloud.CloudProvider,
    built: review.Review,
    consent: review.Consent,
    now: datetime,
) -> dict[str, Any]:
    spec = cloud.PROVIDERS[provider.provider]
    audit = {"provider": spec.audit_name, "consent_signature": consent.signature}
    started = time.monotonic()
    try:
        answer = await provider.generate(built.body)
        parsed = AIInsightResponseSchema.model_validate_json(answer)
    except ValidationError:
        _audit_failure(conn, built, cloud.INVALID_RESPONSE, started, audit)
        raise _api_error(cloud.INVALID_RESPONSE) from None
    except cloud.CloudError as exc:
        _audit_failure(conn, built, exc.kind, started, audit)
        raise _api_error(exc.kind) from None
    except BaseException:
        _audit_unexpected(conn, built, started, audit)
        raise
    latency = local_ai._elapsed_ms(started)
    result = parsed.model_copy(update={"disclaimer": DEFAULT_DISCLAIMER}).model_dump()
    _store_result(conn, built, latency, now, result, audit)
    return {"insight": result, "provider_name": spec.name, "model": provider.model, "latency_ms": latency}


def _store_result(
    conn: sqlite3.Connection,
    built: review.Review,
    latency_ms: int,
    now: datetime,
    result: dict[str, Any],
    audit: dict[str, str],
) -> None:
    """Never fails the request: the send has happened, and losing the answer would invite a second one."""
    try:
        assistant.record_insight(
            conn,
            built.payload_hash,
            latency_ms,
            now.date(),
            result,
            purpose=review.PURPOSE,
            insight_type=review.INSIGHT_TYPE,
            period=(built.period_start, built.period_end),
            **audit,
        )
    except Exception:  # noqa: BLE001 - logged without details, which could hold private data
        local_ai.logger.warning("Could not store the cloud review.")
        try:
            assistant.record_request(
                conn, review.PURPOSE, built.payload_hash, "COMPLETED", latency_ms, **audit
            )
        except Exception:  # noqa: BLE001 - the owner still gets the answer
            local_ai.logger.warning("Could not write the AI audit row.")


def _api_error(kind: str) -> ApiError:
    status_code, code, message = _ERRORS[kind]
    return ApiError(status_code, code, message)


def _audit_failure(
    conn: sqlite3.Connection, built: review.Review, kind: str, started: float, audit: dict[str, str]
) -> None:
    outcome = "VALIDATION_FAILED" if kind == cloud.INVALID_RESPONSE else "PROVIDER_ERROR"
    assistant.record_request(
        conn, review.PURPOSE, built.payload_hash, outcome, local_ai._elapsed_ms(started), **audit
    )


def _audit_unexpected(
    conn: sqlite3.Connection, built: review.Review, started: float, audit: dict[str, str]
) -> None:
    """Best-effort row for an unexpected exit (including cancellation); never masks it."""
    try:
        _audit_failure(conn, built, cloud.PROVIDER_ERROR, started, audit)
    except Exception:  # noqa: BLE001 - the original exception is re-raised by the caller
        local_ai.logger.warning("Could not write the AI audit row.")
