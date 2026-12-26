"""The command line with the real age adapter."""

import pytest
from pyrage import x25519

from app.backup import BackupError, age_encryption, create_backup, generate_identity, verify_backup
from app.backup.cli import main
from tests.test_backup_helpers import (
    MASTER_KEY,
    NAME,
    NOW,
    assert_no_staging,
    files_in,
    make_settings,
)


def cli(argv, settings=None):
    return main(argv, settings=settings, clock=lambda: NOW)


@pytest.fixture
def keys(tmp_path):
    identity = tmp_path / "identity.txt"
    public = generate_identity(identity, NOW)
    return identity, public


def secret_of(identity) -> str:
    return identity.read_text().splitlines()[-1]


def test_keygen_prints_only_the_public_key_and_never_overwrites(tmp_path, capsys):
    path = tmp_path / "key.txt"

    assert cli(["keygen", str(path)]) == 0
    output = capsys.readouterr().out
    first = path.read_text()

    lines = first.splitlines()
    assert lines[0].startswith("# created:") and lines[1].startswith("# public key: age1")
    assert lines[2].startswith("AGE-SECRET-KEY-1")
    assert output.splitlines()[0] == str(x25519.Identity.from_str(lines[2]).to_public())
    assert len(output.splitlines()) == 2 and "AGE-SECRET-KEY" not in output
    assert cli(["keygen", str(path)]) == 1
    assert path.read_text() == first


def test_round_trip_through_the_command_line_with_real_age(tmp_path, keys, capsys):
    identity, public = keys
    settings = make_settings(tmp_path, backup_recipient=public)
    backup = str(tmp_path / "backups" / NAME)

    assert cli(["status"], settings) == 0
    assert cli(["create"], settings) == 0
    assert cli(["status"], settings) == 0
    assert cli(["verify", backup, "--identity", str(identity)]) == 0
    assert cli(["restore", backup, str(tmp_path / "out"), "--identity", str(identity)]) == 0

    output = capsys.readouterr().out
    assert (tmp_path / "backups" / NAME).read_bytes().startswith(b"age-encryption.org/")
    assert (tmp_path / "out" / "finsight.db").is_file()
    assert "There is no backup yet." in output and NAME in output
    assert secret_of(identity) not in output and MASTER_KEY.hex() not in output
    assert_no_staging(settings)


@pytest.mark.parametrize(("fault", "code"), [("tamper", "BACKUP_DAMAGED"), ("wrong_key", "WRONG_KEY")])
def test_tampered_file_and_wrong_key_leave_no_plaintext(tmp_path, keys, fault, code):
    identity, public = keys
    settings = make_settings(tmp_path, backup_recipient=public)
    create_backup(settings, age_encryption(public, None).encrypt, lambda: NOW)
    backup = tmp_path / "backups" / NAME
    if fault == "tamper":
        data = bytearray(backup.read_bytes())
        data[-20] ^= 1
        backup.write_bytes(bytes(data))
    else:
        identity = tmp_path / "other.txt"
        generate_identity(identity, NOW)
    decrypt = age_encryption(None, identity).decrypt

    with pytest.raises(BackupError) as caught:
        decrypt(backup, tmp_path / "plain.tar")
    assert caught.value.code == code
    assert not (tmp_path / "plain.tar").exists()
    with pytest.raises(BackupError):
        verify_backup(backup, decrypt)


def test_private_key_pasted_as_recipient_is_refused_without_echo(tmp_path, keys, capsys):
    secret = secret_of(keys[0])
    settings = make_settings(tmp_path, backup_recipient=secret)

    assert cli(["create"], settings) == 1

    output = capsys.readouterr().out
    assert "private key" in output and secret not in output
    assert not (tmp_path / "backups").exists()


@pytest.mark.parametrize("recipient", [None, "", "age1notakey"])
def test_missing_or_invalid_recipient_is_refused(tmp_path, recipient, capsys):
    settings = make_settings(tmp_path, backup_recipient=recipient)

    assert cli(["create"], settings) == 1

    assert "FINSIGHT_BACKUP_RECIPIENT" in capsys.readouterr().out
    assert not (tmp_path / "backups").exists() or files_in(tmp_path / "backups") == []


def test_key_typed_on_the_command_line_is_never_echoed(tmp_path, keys, capsys):
    secret = secret_of(keys[0])

    assert cli(["verify", "x", "--identity", secret]) == 1
    assert cli(["create", secret]) == 1
    assert cli([secret]) == 1

    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err


@pytest.mark.parametrize("content", ["", "# only a comment\n", "AGE-SECRET-KEY-1broken\n"])
def test_identity_file_without_a_key_is_refused(tmp_path, content):
    path = tmp_path / "bad.txt"
    path.write_text(content)

    with pytest.raises(BackupError) as caught:
        age_encryption(None, path)

    assert caught.value.code == "IDENTITY_INVALID"
    assert "broken" not in caught.value.message
