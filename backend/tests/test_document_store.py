import hashlib
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.ingestion.document_store import DocumentStore, DocumentStoreError

MASTER_KEY = bytes(range(32))
OTHER_KEY = bytes(range(1, 33))
CONTENT = b"ACCOUNT-SECRET-STATEMENT-BODY " * 20


def _sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def store_root(tmp_path):
    return tmp_path / "documents"


@pytest.fixture
def store(store_root):
    return DocumentStore(store_root, MASTER_KEY)


def test_round_trip_returns_original_content(store):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    relative = store.save(CONTENT, digest)
    loaded = store.load(relative, digest)

    # Assert
    assert loaded == CONTENT


def test_save_returns_sharded_posix_relative_path_and_creates_file(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    relative = store.save(CONTENT, digest)

    # Assert
    assert relative == f"{digest[:2]}/{digest}.bin"
    assert (store_root / digest[:2] / f"{digest}.bin").is_file()


def test_saved_file_on_disk_does_not_contain_plaintext(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    relative = store.save(CONTENT, digest)
    blob = (store_root / relative).read_bytes()

    # Assert
    assert CONTENT not in blob
    assert b"ACCOUNT-SECRET" not in blob


def test_each_save_uses_a_fresh_nonce(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    relative = store.save(CONTENT, digest)
    first_blob = (store_root / relative).read_bytes()
    store.save(CONTENT, digest)
    second_blob = (store_root / relative).read_bytes()

    # Assert
    assert first_blob[:12] != second_blob[:12]


def test_no_temporary_files_remain_after_save(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    store.save(CONTENT, digest)

    # Assert
    shard_entries = sorted(entry.name for entry in (store_root / digest[:2]).iterdir())
    assert shard_entries == [f"{digest}.bin"]


def test_tampered_file_fails_to_load(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    path = store_root / relative
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0x01
    path.write_bytes(bytes(blob))

    # Act / Assert
    with pytest.raises(DocumentStoreError):
        store.load(relative, digest)


def test_wrong_key_fails_to_load_without_leaking_key_material(store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = DocumentStore(store_root, MASTER_KEY).save(CONTENT, digest)
    wrong_store = DocumentStore(store_root, OTHER_KEY)

    # Act / Assert
    with pytest.raises(DocumentStoreError) as excinfo:
        wrong_store.load(relative, digest)
    assert OTHER_KEY.hex() not in str(excinfo.value)
    assert MASTER_KEY.hex() not in str(excinfo.value)


def test_wrong_sha_fails_to_load(store):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    other_digest = _sha256_hex(b"something else")

    # Act / Assert
    with pytest.raises(DocumentStoreError):
        store.load(relative, other_digest)


def test_missing_document_raises_store_error(store):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act / Assert
    with pytest.raises(DocumentStoreError):
        store.load(f"{digest[:2]}/{digest}.bin", digest)


def test_truncated_document_raises_store_error(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    (store_root / relative).write_bytes(b"short")

    # Act / Assert
    with pytest.raises(DocumentStoreError, match="truncated"):
        store.load(relative, digest)


@pytest.mark.parametrize(
    "escaping_path",
    [
        "../escape.bin",
        "aa/../../escape.bin",
        "ab/../../../escape.bin",
    ],
)
def test_path_traversal_is_rejected(store, store_root, escaping_path):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act / Assert
    with pytest.raises(ValueError, match="inside the document store"):
        store.load(escaping_path, digest)


def test_absolute_path_outside_root_is_rejected(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    outside = store_root.parent / "outside.bin"

    # Act / Assert
    with pytest.raises(ValueError, match="inside the document store"):
        store.load(str(outside), digest)


@pytest.mark.parametrize("bad_key", [b"", bytes(16), bytes(31), bytes(33)])
def test_master_key_must_be_32_bytes(store_root, bad_key):
    # Act / Assert
    with pytest.raises(ValueError, match="32 bytes"):
        DocumentStore(store_root, bad_key)


@pytest.mark.parametrize(
    "bad_sha",
    [
        "",
        "abc",
        "g" * 64,
        _sha256_hex(CONTENT).upper(),
        _sha256_hex(CONTENT)[:63],
        _sha256_hex(CONTENT) + "0",
    ],
)
def test_save_rejects_malformed_sha256_hex(store, bad_sha):
    # Act / Assert
    with pytest.raises(ValueError, match="sha256_hex"):
        store.save(CONTENT, bad_sha)


@pytest.mark.parametrize("bad_sha", ["", "ABC", "z" * 64])
def test_load_rejects_malformed_sha256_hex(store, bad_sha):
    # Act / Assert
    with pytest.raises(ValueError, match="sha256_hex"):
        store.load("aa/aa.bin", bad_sha)


def test_save_rejects_content_that_does_not_match_sha256(store):
    # Act / Assert
    with pytest.raises(ValueError, match="does not match"):
        store.save(b"different bytes", _sha256_hex(CONTENT))


# ------------------------------------------------------------------ per-file keys (SPEC-7.1.4)

FORMAT_MAGIC = b"FSD2"
# Offsets in the current layout: magic | wrap nonce | wrapped key | content nonce | ciphertext.
WRAP_NONCE_OFFSET = 4
WRAPPED_KEY_OFFSET = 16
CONTENT_NONCE_OFFSET = 64
CIPHERTEXT_OFFSET = 76


def _legacy_blob(content: bytes, digest: str, nonce: bytes | None = None) -> bytes:
    """The pre-SPEC-7.1.4 layout: nonce | ciphertext under the master key."""
    nonce = nonce if nonce is not None else os.urandom(12)
    return nonce + AESGCM(MASTER_KEY).encrypt(nonce, content, digest.encode("ascii"))


def _write_legacy(store_root, content: bytes, digest: str, nonce: bytes | None = None) -> str:
    relative = f"{digest[:2]}/{digest}.bin"
    (store_root / digest[:2]).mkdir(parents=True, exist_ok=True)
    (store_root / relative).write_bytes(_legacy_blob(content, digest, nonce))
    return relative


def test_new_format_file_starts_with_magic_and_has_the_specified_layout(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)

    # Act
    relative = store.save(CONTENT, digest)
    blob = (store_root / relative).read_bytes()

    # Assert
    assert blob.startswith(FORMAT_MAGIC)
    assert len(blob) == CIPHERTEXT_OFFSET + len(CONTENT) + 16


def test_each_save_wraps_a_fresh_data_key_with_a_fresh_nonce(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    first = (store_root / relative).read_bytes()

    # Act
    store.save(CONTENT, digest)
    second = (store_root / relative).read_bytes()

    # Assert
    assert first[WRAP_NONCE_OFFSET:WRAPPED_KEY_OFFSET] != second[WRAP_NONCE_OFFSET:WRAPPED_KEY_OFFSET]
    assert first[WRAPPED_KEY_OFFSET:CONTENT_NONCE_OFFSET] != second[WRAPPED_KEY_OFFSET:CONTENT_NONCE_OFFSET]
    assert first[CONTENT_NONCE_OFFSET:CIPHERTEXT_OFFSET] != second[CONTENT_NONCE_OFFSET:CIPHERTEXT_OFFSET]
    assert store.load(relative, digest) == CONTENT


def test_legacy_format_file_still_loads(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = _write_legacy(store_root, CONTENT, digest)

    # Act / Assert
    assert store.load(relative, digest) == CONTENT


def test_legacy_file_whose_random_nonce_starts_with_magic_still_loads(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = _write_legacy(store_root, CONTENT, digest, nonce=FORMAT_MAGIC + os.urandom(8))

    # Act / Assert
    assert store.load(relative, digest) == CONTENT


@pytest.mark.parametrize(
    "offset",
    [WRAP_NONCE_OFFSET, WRAPPED_KEY_OFFSET, CONTENT_NONCE_OFFSET, CIPHERTEXT_OFFSET],
    ids=["wrap-nonce", "wrapped-key", "content-nonce", "ciphertext"],
)
def test_tampering_with_any_region_fails_to_load(store, store_root, offset):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    path = store_root / relative
    blob = bytearray(path.read_bytes())
    blob[offset] ^= 0x01
    path.write_bytes(bytes(blob))

    # Act / Assert
    with pytest.raises(DocumentStoreError):
        store.load(relative, digest)


def test_wrong_master_key_fails_for_per_file_keys(store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = DocumentStore(store_root, MASTER_KEY).save(CONTENT, digest)

    # Act / Assert
    with pytest.raises(DocumentStoreError) as excinfo:
        DocumentStore(store_root, OTHER_KEY).load(relative, digest)
    assert "failed authentication" in str(excinfo.value)


def test_swapping_two_files_contents_fails_to_load(store, store_root):
    # Arrange
    first_content = b"first statement " * 10
    second_content = b"second statement " * 10
    first_digest = _sha256_hex(first_content)
    second_digest = _sha256_hex(second_content)
    first_relative = store.save(first_content, first_digest)
    second_relative = store.save(second_content, second_digest)
    first_path = store_root / first_relative
    second_path = store_root / second_relative
    first_blob, second_blob = first_path.read_bytes(), second_path.read_bytes()
    first_path.write_bytes(second_blob)
    second_path.write_bytes(first_blob)

    # Act / Assert
    with pytest.raises(DocumentStoreError):
        store.load(first_relative, first_digest)
    with pytest.raises(DocumentStoreError):
        store.load(second_relative, second_digest)


def _unwrap_data_key(blob: bytes, digest: str) -> bytes:
    aad = digest.encode("ascii")
    return AESGCM(MASTER_KEY).decrypt(blob[4:16], blob[16:64], b"finsight-doc-key" + aad)


def test_wrapped_per_file_key_is_what_encrypts_the_content(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    blob = (store_root / relative).read_bytes()

    # Act
    data_key = _unwrap_data_key(blob, digest)
    plaintext = AESGCM(data_key).decrypt(blob[64:76], blob[76:], b"FSD2" + digest.encode("ascii"))

    # Assert
    assert plaintext == CONTENT


def test_each_save_is_encrypted_under_a_different_data_key(store, store_root):
    # Arrange
    digest = _sha256_hex(CONTENT)
    relative = store.save(CONTENT, digest)
    first_key = _unwrap_data_key((store_root / relative).read_bytes(), digest)

    # Act
    store.save(CONTENT, digest)
    second_key = _unwrap_data_key((store_root / relative).read_bytes(), digest)

    # Assert
    assert first_key != second_key
    assert len(first_key) == 32


def test_delete_removes_the_stored_document(store, store_root):
    content = b"statement to discard"
    path = store.save(content, _sha256_hex(content))

    store.delete(path)

    assert not (store_root / path).exists()


def test_delete_of_a_missing_document_is_not_an_error(store):
    store.delete(f"ab/{'a' * 64}.bin")


def test_delete_refuses_a_path_outside_the_store(store):
    with pytest.raises(ValueError):
        store.delete("../outside.bin")


def test_delete_failure_raises_store_error_without_the_path(store, store_root, monkeypatch):
    content = b"statement that cannot be removed"
    path = store.save(content, _sha256_hex(content))

    def refuse(self, *args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "unlink", refuse)
    with pytest.raises(DocumentStoreError) as raised:
        store.delete(path)

    assert path not in str(raised.value)
