"""Owner credential, browser sessions (devices rows) and their audit trail."""

import json
import logging
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

from app.api.errors import ApiError
from app.core import security
from app.database.session import transaction

logger = logging.getLogger("finsight.api")

WEB_PLATFORM = "WEB_ADMIN"
_NO_KEY = "NONE"


def to_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def is_configured(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM owner_credentials WHERE id = 1").fetchone() is not None


def get_password_hash(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT password_hash FROM owner_credentials WHERE id = 1").fetchone()
    return row["password_hash"] if row else None


def create_owner(
    conn: sqlite3.Connection, password_hash: str, device_name: str, now: datetime
) -> tuple[str, str]:
    """Store the owner credential (once) and open the first session; returns (device_id, refresh)."""
    if is_configured(conn):
        raise ApiError(409, "ALREADY_CONFIGURED", "FinSight is already set up.")
    with transaction(conn):
        if is_configured(conn):
            raise ApiError(409, "ALREADY_CONFIGURED", "FinSight is already set up.")
        conn.execute(
            "INSERT INTO owner_credentials (id, password_hash, updated_at) VALUES (1, ?, ?)",
            (password_hash, to_iso(now)),
        )
        return create_session(conn, device_name, now)


def reset_owner_password(conn: sqlite3.Connection, password_hash: str, now: datetime) -> int:
    """Replace the owner password and sign every browser out; returns how many were signed out."""
    with transaction(conn):
        updated = conn.execute(
            "UPDATE owner_credentials SET password_hash = ?, updated_at = ? WHERE id = 1",
            (password_hash, to_iso(now)),
        )
        if updated.rowcount != 1:
            raise LookupError("There is no owner password to reset.")
        active = conn.execute("SELECT id FROM devices WHERE is_revoked = 0 ORDER BY id").fetchall()
        for device in active:
            revoke_device(conn, device["id"], None, now, "PASSWORD_RESET")
    return len(active)


def _audit(
    conn: sqlite3.Connection, event_type: str, actor_id: str | None, device_id: str, metadata: dict[str, str]
) -> None:
    conn.execute(
        "INSERT INTO audit_events (id, event_type, actor_device_id, target_object_type, target_object_id, "
        "metadata_json, created_at) VALUES (?, ?, ?, 'DEVICE', ?, ?, ?)",
        (str(uuid.uuid4()), event_type, actor_id, device_id, json.dumps(metadata), metadata["at"]),
    )


def _new_refresh_token(device_id: str) -> str:
    # The device id prefix lets a replayed (already rotated) token be traced to its device.
    return f"{device_id}.{security.new_refresh_token()}"


def create_session(conn: sqlite3.Connection, device_name: str, now: datetime) -> tuple[str, str]:
    device_id = str(uuid.uuid4())
    refresh = _new_refresh_token(device_id)
    stamp = to_iso(now)
    with transaction(conn):
        conn.execute(
            "INSERT INTO devices (id, device_name, platform, public_key_pem, refresh_token_hash, "
            "created_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                device_id,
                device_name,
                WEB_PLATFORM,
                _NO_KEY,
                security.hash_refresh_token(refresh),
                stamp,
                stamp,
            ),
        )
        _audit(conn, "DEVICE_LOGIN", device_id, device_id, {"device_name": device_name, "at": stamp})
    return device_id, refresh


def create_session_after_password(
    conn: sqlite3.Connection, checked_hash: str | None, device_name: str, now: datetime
) -> tuple[str, str]:
    """Open a session, unless the password was reset since the typed one was checked."""
    with transaction(conn):
        if checked_hash is None or get_password_hash(conn) != checked_hash:
            raise ApiError(401, "INVALID_CREDENTIALS", "Invalid credentials.")
        return create_session(conn, device_name, now)


def find_active_device(conn: sqlite3.Connection, device_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM devices WHERE id = ? AND is_revoked = 0", (device_id,)).fetchone()


def revoke_device(
    conn: sqlite3.Connection, device_id: str, actor_id: str | None, now: datetime, reason: str
) -> bool:
    """Revoke a device; returns False if it does not exist. Already revoked devices are left as-is."""
    with transaction(conn):
        row = conn.execute("SELECT is_revoked FROM devices WHERE id = ?", (device_id,)).fetchone()
        if row is None:
            return False
        if not row["is_revoked"]:
            conn.execute("UPDATE devices SET is_revoked = 1 WHERE id = ?", (device_id,))
            _audit(conn, "DEVICE_REVOKED", actor_id, device_id, {"reason": reason, "at": to_iso(now)})
    return True


class RefreshRejected(ApiError):
    """A refresh attempt failed; ``clear_cookie`` is False on the benign stale-token (grace) path."""

    def __init__(self, *, clear_cookie: bool) -> None:
        super().__init__(401, "INVALID_REFRESH_TOKEN", "Session expired. Please sign in again.")
        self.clear_cookie = clear_cookie


def _seconds_since_replaced(device: sqlite3.Row, presented: str, now: datetime) -> float | None:
    """Age of the rotation that replaced ``presented``; None unless it is the immediate predecessor.

    Slightly negative when the server clock was set back since the rotation.
    """
    prev, rotated_at = device["prev_refresh_token_hash"], device["refresh_rotated_at"]
    if prev is None or rotated_at is None or not security.tokens_match(presented, prev):
        return None
    return (now - datetime.fromisoformat(rotated_at)).total_seconds()


def _successor(device_id: str, presented: str, server_secret: str) -> str:
    return f"{device_id}.{security.next_refresh_secret(presented, server_secret)}"


def _expiry_reason(device: sqlite3.Row, now: datetime) -> str | None:
    if now - datetime.fromisoformat(device["created_at"]) > timedelta(
        seconds=security.ABSOLUTE_SESSION_LIFETIME_SECONDS
    ):
        return "SESSION_LIFETIME_EXCEEDED"
    if now - datetime.fromisoformat(device["last_seen_at"]) > timedelta(
        seconds=security.REFRESH_TOKEN_TTL_SECONDS
    ):
        return "SESSION_IDLE_EXPIRED"
    return None


def session_expired(device: sqlite3.Row, now: datetime) -> bool:
    """Whether the session can no longer be refreshed. It is only revoked when it next tries."""
    return _expiry_reason(device, now) is not None


def rotate_refresh(
    conn: sqlite3.Connection, presented: str, now: datetime, server_secret: str
) -> tuple[str, str]:
    """Validate and rotate a refresh token; returns (device_id, replacement).

    The token replaced most recently still works for ``REFRESH_RETRY_SECONDS`` and returns the same
    replacement again, because a page reload can lose the reply that carried it. Until
    ``REFRESH_REUSE_GRACE_SECONDS``, or if the clock was set back by less than that, it is refused
    without revoking anything. Any other token that does not match a known device's current hash
    revokes that device.
    """
    device_id, _, secret = presented.partition(".")
    if not secret:
        raise RefreshRejected(clear_cookie=True)
    with transaction(conn):
        device = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if device is None or device["is_revoked"]:
            raise RefreshRejected(clear_cookie=True)
        replacement = _successor(device_id, presented, server_secret)
        replaced_for = _seconds_since_replaced(device, presented, now)
        if security.tokens_match(presented, device["refresh_token_hash"]):
            reason = _expiry_reason(device, now)
            if reason is None:
                _rotate(conn, device, replacement, now)
                return device_id, replacement
        elif replaced_for is not None and abs(replaced_for) <= security.REFRESH_REUSE_GRACE_SECONDS:
            reason = _expiry_reason(device, now)
            if reason is None:
                # Never true for a replacement made with another server secret, or a random one.
                issued = security.tokens_match(replacement, device["refresh_token_hash"])
                if issued and 0 <= replaced_for <= security.REFRESH_RETRY_SECONDS:
                    logger.info("Refresh retried with the previous token by device %s", device_id)
                    return device_id, replacement
                raise RefreshRejected(clear_cookie=False)
        else:
            reason = "REFRESH_TOKEN_REUSE"
        revoke_device(conn, device_id, device_id, now, reason)
    raise RefreshRejected(clear_cookie=True)


def _rotate(conn: sqlite3.Connection, device: sqlite3.Row, replacement: str, now: datetime) -> None:
    stamp = to_iso(now)
    conn.execute(
        "UPDATE devices SET refresh_token_hash = ?, prev_refresh_token_hash = ?, refresh_rotated_at = ?, "
        "last_seen_at = ? WHERE id = ?",
        (security.hash_refresh_token(replacement), device["refresh_token_hash"], stamp, stamp, device["id"]),
    )


def list_devices(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, device_name, platform, created_at, last_seen_at, is_revoked FROM devices "
        "ORDER BY created_at DESC, id"
    ).fetchall()
