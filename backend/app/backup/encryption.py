"""age encryption through pyrage. Encryption is injected, so the backup logic only sees two callables."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pyrage
from pyrage import x25519

from app.backup.errors import BackupError, os_reason

# (plain source, encrypted target) and (encrypted source, plain target).
Encryptor = Callable[[Path, Path], None]
Decryptor = Callable[[Path, Path], None]

_SECRET_PREFIX = "AGE-SECRET-KEY-"
_MAX_IDENTITY_BYTES = 64 * 1024


@dataclass(frozen=True)
class Encryption:
    encrypt: Encryptor | None
    decrypt: Decryptor | None


def _parse_recipient(recipient: str | None) -> x25519.Recipient:
    text = (recipient or "").strip()
    if not text:
        raise BackupError(
            "RECIPIENT_MISSING",
            "Set FINSIGHT_BACKUP_RECIPIENT to your age public key (create one with the keygen command).",
        )
    if _SECRET_PREFIX in text.upper():
        raise BackupError(
            "RECIPIENT_IS_PRIVATE_KEY",
            "FINSIGHT_BACKUP_RECIPIENT holds a private key. Replace it with the public key (age1...) and "
            "create a new key pair, because this one has been exposed.",
        )
    try:
        return x25519.Recipient.from_str(text)
    except Exception:  # not chained: the parser's message may quote the value
        raise BackupError(
            "RECIPIENT_INVALID", "FINSIGHT_BACKUP_RECIPIENT is not a valid age public key (age1...)."
        ) from None


def _read_identities(path: Path) -> list[x25519.Identity]:
    """An age identity file: comment lines start with #, every other non-empty line is a key."""
    invalid = BackupError("IDENTITY_INVALID", "The identity file does not contain a valid age private key.")
    try:
        if path.stat().st_size > _MAX_IDENTITY_BYTES:
            raise invalid
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        reason = os_reason(exc)
        raise BackupError("IDENTITY_UNREADABLE", f"The identity file cannot be read: {reason}") from exc
    except UnicodeDecodeError:
        raise invalid from None
    keys = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
    try:
        identities = [x25519.Identity.from_str(key) for key in keys]
    except Exception:  # not chained: the parser's message may quote the key
        raise invalid from None
    if not identities:
        raise invalid
    return identities


def _guarded(operation: Callable[[], None], target: Path) -> None:
    """Run a pyrage call and delete its output unless it succeeded (it leaves partial files behind)."""
    succeeded = False
    try:
        operation()
        succeeded = True
    finally:
        if not succeeded:
            target.unlink(missing_ok=True)


def _encryptor(recipient: x25519.Recipient) -> Encryptor:
    def encrypt(source: Path, target: Path) -> None:
        try:
            _guarded(lambda: pyrage.encrypt_file(str(source), str(target), [recipient]), target)
        except (pyrage.EncryptError, OSError) as exc:
            raise BackupError(
                "ENCRYPTION_FAILED", "The backup could not be encrypted. Check the free space on the disk."
            ) from exc

    return encrypt


def _decryptor(identities: list[x25519.Identity]) -> Decryptor:
    def decrypt(source: Path, target: Path) -> None:
        try:
            _guarded(lambda: pyrage.decrypt_file(str(source), str(target), identities), target)
        except pyrage.DecryptError as exc:
            raise BackupError(
                "WRONG_KEY",
                "The backup could not be decrypted. The identity file does not match it, or the file is "
                "not an age backup.",
            ) from exc
        except OSError as exc:
            raise BackupError(
                "BACKUP_DAMAGED",
                "The backup could not be decrypted. It is damaged or was changed, or the disk is full.",
            ) from exc

    return decrypt


def age_encryption(recipient: str | None, identity_file: Path | None) -> Encryption:
    """Without identity_file: an encryptor for recipient. With it: a decryptor (recipient not needed)."""
    if identity_file is None:
        return Encryption(_encryptor(_parse_recipient(recipient)), None)
    return Encryption(None, _decryptor(_read_identities(identity_file)))


def generate_identity(path: Path, created: datetime) -> str:
    """Write a new private identity file (never over an existing one); returns the public key."""
    identity = x25519.Identity.generate()
    public = str(identity.to_public())
    text = f"# created: {created.astimezone(UTC).isoformat()}\n# public key: {public}\n{identity}\n"
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise BackupError("IDENTITY_EXISTS", "That file already exists. Choose a new file name.") from None
    except OSError as exc:
        raise BackupError("IDENTITY_UNWRITABLE", f"The file cannot be created: {os_reason(exc)}") from exc
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise BackupError("IDENTITY_UNWRITABLE", f"The file cannot be written: {os_reason(exc)}") from exc
    return public
