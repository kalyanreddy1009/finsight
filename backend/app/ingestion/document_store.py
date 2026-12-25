"""Encrypted at-rest store for source statement documents.

Each document is one file, `<root>/<first 2 hex chars>/<sha256>.bin`.

Current format (`FSD2`): every document gets its own random data key. The content is encrypted
with that key, and the data key is wrapped with the master key. Layout:
magic | wrap nonce | wrapped data key | content nonce | ciphertext.

Legacy format (no magic): `nonce + ciphertext` under the master key. Legacy files are still read,
and are never rewritten.
The SHA-256 hex is bound as associated data in both formats.
"""

import contextlib
import hashlib
import os
import re
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
FORMAT_MAGIC = b"FSD2"
DATA_KEY_BYTES = 32
WRAPPED_KEY_BYTES = DATA_KEY_BYTES + TAG_BYTES
_WRAP_AAD_PREFIX = b"finsight-doc-key"
_WRAP_NONCE_OFFSET = len(FORMAT_MAGIC)
_WRAPPED_KEY_OFFSET = _WRAP_NONCE_OFFSET + NONCE_BYTES
_CONTENT_NONCE_OFFSET = _WRAPPED_KEY_OFFSET + WRAPPED_KEY_BYTES
_CIPHERTEXT_OFFSET = _CONTENT_NONCE_OFFSET + NONCE_BYTES
_LEGACY_MIN_BYTES = NONCE_BYTES + TAG_BYTES
_CURRENT_MIN_BYTES = _CIPHERTEXT_OFFSET + TAG_BYTES
_SHA256_HEX_PATTERN = re.compile(r"[0-9a-f]{64}")
_DOCUMENT_SUFFIX = ".bin"
_SHARD_HEX_CHARS = 2


class DocumentStoreError(Exception):
    """Raised when a stored document is missing, truncated, or fails authentication.

    Messages never include key material.
    """


def _require_sha256_hex(value: str) -> None:
    if not isinstance(value, str) or _SHA256_HEX_PATTERN.fullmatch(value) is None:
        raise ValueError("sha256_hex must be 64 lowercase hex characters")


def _write_atomically(target: Path, payload: bytes) -> None:
    file_descriptor, temp_name = tempfile.mkstemp(dir=target.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(file_descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp_name)
        raise


class DocumentStore:
    def __init__(self, root_dir: Path, master_key: bytes) -> None:
        if not isinstance(master_key, bytes) or len(master_key) != KEY_BYTES:
            raise ValueError(f"master_key must be {KEY_BYTES} bytes")
        self._root = Path(root_dir).resolve()
        self._aead = AESGCM(master_key)

    def save(self, content: bytes, sha256_hex: str) -> str:
        """Encrypts and stores content; returns its POSIX-style path relative to the root."""
        _require_sha256_hex(sha256_hex)
        if hashlib.sha256(content).hexdigest() != sha256_hex:
            raise ValueError("content does not match sha256_hex")
        blob = self._encrypt_current(content, sha256_hex)
        shard = sha256_hex[:_SHARD_HEX_CHARS]
        directory = self._root / shard
        directory.mkdir(parents=True, exist_ok=True)
        _write_atomically(directory / f"{sha256_hex}{_DOCUMENT_SUFFIX}", blob)
        return f"{shard}/{sha256_hex}{_DOCUMENT_SUFFIX}"

    def load(self, relative_path: str, sha256_hex: str) -> bytes:
        """Decrypts a stored document and verifies that its plaintext hashes to sha256_hex."""
        _require_sha256_hex(sha256_hex)
        path = self._resolve_inside_root(relative_path)
        try:
            blob = path.read_bytes()
        except OSError as exc:
            raise DocumentStoreError("stored document is missing or unreadable") from exc
        if len(blob) < _LEGACY_MIN_BYTES:
            raise DocumentStoreError("stored document is truncated")
        plaintext = None
        if blob.startswith(FORMAT_MAGIC) and len(blob) >= _CURRENT_MIN_BYTES:
            plaintext = self._decrypt_current(blob, sha256_hex)
        if plaintext is None:
            # A legacy nonce may begin with the magic by chance, so fall back before failing.
            plaintext = self._decrypt_legacy(blob, sha256_hex)
        if hashlib.sha256(plaintext).hexdigest() != sha256_hex:
            raise DocumentStoreError("stored document hash does not match")
        return plaintext

    def delete(self, relative_path: str) -> None:
        """Removes a stored document; one that is already gone is not an error."""
        path = self._resolve_inside_root(relative_path)
        try:
            path.unlink()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise DocumentStoreError("stored document could not be removed") from exc

    def _encrypt_current(self, content: bytes, sha256_hex: str) -> bytes:
        aad = sha256_hex.encode("ascii")
        data_key = os.urandom(DATA_KEY_BYTES)
        content_nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(data_key).encrypt(content_nonce, content, FORMAT_MAGIC + aad)
        wrap_nonce = os.urandom(NONCE_BYTES)
        wrapped_key = self._aead.encrypt(wrap_nonce, data_key, _WRAP_AAD_PREFIX + aad)
        return FORMAT_MAGIC + wrap_nonce + wrapped_key + content_nonce + ciphertext

    def _decrypt_current(self, blob: bytes, sha256_hex: str) -> bytes | None:
        """Returns None when authentication fails, so the caller can try the legacy format."""
        aad = sha256_hex.encode("ascii")
        wrap_nonce = blob[_WRAP_NONCE_OFFSET:_WRAPPED_KEY_OFFSET]
        wrapped_key = blob[_WRAPPED_KEY_OFFSET:_CONTENT_NONCE_OFFSET]
        content_nonce = blob[_CONTENT_NONCE_OFFSET:_CIPHERTEXT_OFFSET]
        ciphertext = blob[_CIPHERTEXT_OFFSET:]
        try:
            data_key = self._aead.decrypt(wrap_nonce, wrapped_key, _WRAP_AAD_PREFIX + aad)
            return AESGCM(data_key).decrypt(content_nonce, ciphertext, FORMAT_MAGIC + aad)
        except InvalidTag:
            return None

    def _decrypt_legacy(self, blob: bytes, sha256_hex: str) -> bytes:
        nonce, ciphertext = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
        try:
            return self._aead.decrypt(nonce, ciphertext, sha256_hex.encode("ascii"))
        except InvalidTag as exc:
            raise DocumentStoreError("stored document failed authentication") from exc

    def _resolve_inside_root(self, relative_path: str) -> Path:
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("relative_path must be a non-empty string")
        candidate = (self._root / relative_path).resolve()
        if candidate == self._root or not candidate.is_relative_to(self._root):
            raise ValueError("relative_path must point inside the document store")
        return candidate
