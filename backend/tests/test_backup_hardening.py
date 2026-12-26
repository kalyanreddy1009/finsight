"""Silent truncation by age, archive limits on writing, and errors that must not carry paths."""

import pyrage
import pytest

from app.backup import BackupError, age_encryption, create_backup, generate_identity
from app.backup.encryption import age_payload_size
from tests.test_backup_helpers import NOW, fake_encrypt, files_in, make_settings

SIZES = [0, 1, 65535, 65536, 65537, 1_000_003]


@pytest.fixture
def age(tmp_path):
    identity = tmp_path / "identity.txt"
    public = generate_identity(identity, NOW)
    return age_encryption(public, None).encrypt, age_encryption(None, identity).decrypt


@pytest.mark.parametrize("size", SIZES)
def test_size_formula_matches_real_age(tmp_path, age, size):
    encrypt, decrypt = age
    plain, sealed, opened = tmp_path / "plain", tmp_path / "sealed", tmp_path / "opened"
    plain.write_bytes(b"a" * size)

    encrypt(plain, sealed)
    decrypt(sealed, opened)

    data = sealed.read_bytes()
    header = data.index(b"\n", data.index(b"\n--- ") + 1) + 1
    assert len(data) == header + age_payload_size(size)
    assert opened.read_bytes() == plain.read_bytes()


@pytest.mark.parametrize("size", [1, 65537, 1_000_003])
@pytest.mark.parametrize("cut", [1, 17])
def test_truncated_encrypted_output_is_refused_and_removed(tmp_path, age, monkeypatch, size, cut):
    real = pyrage.encrypt_file

    def flush_lost(source, target, recipients):
        real(source, target, recipients)
        with open(target, "rb+") as handle:
            handle.truncate(handle.seek(0, 2) - cut)

    monkeypatch.setattr(pyrage, "encrypt_file", flush_lost)
    (tmp_path / "plain").write_bytes(b"a" * size)

    with pytest.raises(BackupError) as caught:
        age[0](tmp_path / "plain", tmp_path / "sealed")

    assert caught.value.code == "ENCRYPTION_FAILED"
    assert not (tmp_path / "sealed").exists()


@pytest.mark.parametrize("size", [1, 65537])
def test_truncated_decrypted_output_is_refused_and_removed(tmp_path, age, monkeypatch, size):
    real = pyrage.decrypt_file

    def flush_lost(source, target, identities):
        real(source, target, identities)
        with open(target, "rb+") as handle:
            handle.truncate(handle.seek(0, 2) - 1)

    (tmp_path / "plain").write_bytes(b"a" * size)
    age[0](tmp_path / "plain", tmp_path / "sealed")
    monkeypatch.setattr(pyrage, "decrypt_file", flush_lost)

    with pytest.raises(BackupError) as caught:
        age[1](tmp_path / "sealed", tmp_path / "opened")

    assert caught.value.code == "BACKUP_DAMAGED"
    assert not (tmp_path / "opened").exists()


def test_a_truncated_backup_file_is_refused(tmp_path, age):
    (tmp_path / "plain").write_bytes(b"a" * 200_000)
    age[0](tmp_path / "plain", tmp_path / "sealed")
    (tmp_path / "sealed").write_bytes((tmp_path / "sealed").read_bytes()[:-100])

    with pytest.raises(BackupError):
        age[1](tmp_path / "sealed", tmp_path / "opened")

    assert not (tmp_path / "opened").exists()


@pytest.mark.parametrize("limit", ["MAX_MEMBERS", "MAX_TOTAL_BYTES", "MAX_MANIFEST_BYTES"])
def test_a_backup_that_could_not_be_restored_is_not_written(tmp_path, monkeypatch, limit):
    monkeypatch.setattr(f"app.backup.archive.{limit}", 2)

    with pytest.raises(BackupError) as caught:
        create_backup(make_settings(tmp_path), fake_encrypt, lambda: NOW)

    assert caught.value.code == "BACKUP_TOO_LARGE"
    assert files_in(tmp_path / "backups") == []


@pytest.mark.parametrize("error", [OSError(13, "Access is denied", "C:/private/path"), RuntimeError("x")])
def test_errors_do_not_carry_their_cause(tmp_path, error):
    def broken(source, target):
        raise error

    with pytest.raises(BackupError) as caught:
        create_backup(make_settings(tmp_path), broken, lambda: NOW)

    assert caught.value.__cause__ is None and caught.value.__suppress_context__
