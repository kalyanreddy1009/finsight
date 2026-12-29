"""FastAPI dependencies: settings, per-request DB connection, clock and bearer authentication.

Handlers are ``async`` on purpose: the connection dependency and the handler then run on the same
event-loop thread, which a sqlite3 connection requires. A single-owner app does not need more.
"""

import math
import sqlite3
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Header, Request

from app.api import auth_service
from app.api.errors import ApiError, unauthorized
from app.core import security
from app.core.config import Settings
from app.core.replay_cache import ReplayCache
from app.database.session import connect
from app.ingestion.embedding_model import EmbeddingModel
from app.ingestion.pdf_reader import PdfReader

Clock = Callable[[], datetime]


def default_clock() -> datetime:
    return datetime.now().astimezone()


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


async def get_conn(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AsyncIterator[sqlite3.Connection]:
    key = settings.db_key.get_secret_value() if settings.db_key else None
    conn = connect(settings.db_path, key)
    try:
        yield conn
    finally:
        conn.close()


def get_pdf_reader(request: Request) -> PdfReader:
    return request.app.state.pdf_reader


PdfReaderDep = Annotated[PdfReader, Depends(get_pdf_reader)]


def get_embedding_model(request: Request) -> EmbeddingModel | None:
    return request.app.state.embedding_model


EmbeddingModelDep = Annotated[EmbeddingModel | None, Depends(get_embedding_model)]

Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
ClockDep = Annotated[Clock, Depends(get_clock)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthorized()
    return token.strip()


async def current_device_id(request: Request, conn: Conn, clock: ClockDep, settings: SettingsDep) -> str:
    """Validate the bearer token and that its device is still active (checked on every request)."""
    secret = settings.jwt_secret.get_secret_value() if settings.jwt_secret else ""
    try:
        device_id = security.decode_access_token(_bearer_token(request), secret, clock().timestamp())
    except security.TokenError:
        raise unauthorized("Invalid or expired access token.") from None
    if auth_service.find_active_device(conn, device_id) is None:
        raise unauthorized("Session has been revoked.")
    return device_id


DeviceId = Annotated[str, Depends(current_device_id)]


_KEY_MAX_LENGTH = 128


def idempotency_key(
    request: Request, _device: DeviceId, idempotency_key: Annotated[str | None, Header()] = None
) -> str:
    """Return the client's key namespaced by method and route, so it cannot collide with another
    endpoint's key or an internal ledger key (``opening-balance:*``, ``recategorize:*``, ``stmt:*``)."""
    key = (idempotency_key or "").strip()
    if not key:
        raise ApiError(400, "MISSING_IDEMPOTENCY_KEY", "The Idempotency-Key header is required.")
    if len(key) > _KEY_MAX_LENGTH or not key.isascii() or not key.isprintable():
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "The Idempotency-Key header is invalid.")
    route = request.scope.get("route")
    template = getattr(route, "path", request.url.path)
    return f"api:{request.method} {template}:{key}"


IdempotencyKey = Annotated[str, Depends(idempotency_key)]


def client_address(request: Request) -> str:
    """The peer address as uvicorn reports it; the app itself never reads X-Forwarded-For.

    Outside Docker, uvicorn must run with --no-proxy-headers: otherwise it would take X-Forwarded-For
    from loopback peers, so a client behind the dev proxy could fake its address. In Docker it trusts
    the header, because only the web container can reach the API and it always overwrites the header.
    """
    return request.client.host if request.client else "unknown"


ClientAddress = Annotated[str, Depends(client_address)]


def get_throttle(request: Request) -> security.LoginThrottle:
    return request.app.state.login_throttle


ThrottleDep = Annotated[security.LoginThrottle, Depends(get_throttle)]


def get_rate_limiter(request: Request) -> security.RateLimiter:
    return request.app.state.rate_limiter


LimiterDep = Annotated[security.RateLimiter, Depends(get_rate_limiter)]


def get_ai_replays(request: Request) -> ReplayCache:
    return request.app.state.ai_replays


AiReplaysDep = Annotated[ReplayCache, Depends(get_ai_replays)]

_RATE_LIMIT_EXEMPT_PATHS = frozenset({"/api/v1/health"})
_AI_PATH_PREFIX = "/api/v1/ai"
_RATE_LIMITED_MESSAGE = "Too many requests. Wait a moment, then try again."


def _path_without_root(request: Request) -> str:
    """The request path as the app's routes see it, so a server --root-path cannot change the bucket.

    The matched route's own template is no use here: this FastAPI version leaves out the /api/v1 prefix.
    """
    path = request.scope["path"]
    root_path = request.scope.get("root_path", "").rstrip("/")
    return path[len(root_path) :] if root_path and path.startswith(root_path + "/") else path


def _rate_limit_bucket(request: Request, settings: Settings) -> tuple[str, int]:
    path = _path_without_root(request)
    is_ai_route = path == _AI_PATH_PREFIX or path.startswith(_AI_PATH_PREFIX + "/")
    if request.method == "POST" and is_ai_route:
        return "ai", settings.rate_limit_ai_per_minute
    if request.method in ("GET", "HEAD"):
        return "reads", settings.rate_limit_reads_per_minute
    return "writes", settings.rate_limit_writes_per_minute


def enforce_rate_limit(
    request: Request, address: ClientAddress, settings: SettingsDep, limiter: LimiterDep
) -> None:
    """Per-client limit applied to every /api/v1 route. OPTIONS preflights and health are exempt.

    Runs as a dependency, so a request with a malformed JSON body is rejected before this check
    and is not counted.
    """
    if request.method == "OPTIONS" or _path_without_root(request) in _RATE_LIMIT_EXEMPT_PATHS:
        return
    bucket, limit = _rate_limit_bucket(request, settings)
    retry_after = limiter.check(f"{bucket}:{address}", limit)
    if retry_after is None:
        return
    raise ApiError(
        429,
        "RATE_LIMITED",
        _RATE_LIMITED_MESSAGE,
        headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
    )
