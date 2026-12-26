import io
import json
import sqlite3
import tarfile
from contextlib import closing

import pytest

from app.backup import BackupError, create_backup, restore_backup, verify_backup
from app.ingestion.document_store import DocumentStore
from tests.test_backup_helpers import (
    DOCUMENT,
    DOCUMENT_SHA,
    MASTER_KEY,
    NAME,
    NOW,
    fake_decrypt,
    fake_encrypt,
    files_in,
    make_settings,
)


@pytest.fixture
def backup(tmp_path):
    create_backup(make_settings(tmp_path), fake_encrypt, lambda: NOW)
    return tmp_path / "backups" / NAME


def plain_copy(source, target):
    target.write_bytes(source.read_bytes())


def members_of(backup, tmp_path) -> dict[str, bytes]:
    plain = tmp_path / "plain.tar"
    fake_decrypt(backup, plain)
    with tarfile.open(plain) as tar:
        return {member.name: tar.extractfile(member).read() for member in tar}


def build(tmp_path, entries, extra=()):
    """A tar (read back with plain_copy) from (name, bytes) pairs and ready-made TarInfo objects."""
    path = tmp_path / "crafted.tar"
    with tarfile.open(path, "w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra:
            tar.addfile(info)
    return path


def refused(file, tmp_path, decryptor=plain_copy):
    with pytest.raises(BackupError) as caught:
        restore_backup(file, decryptor, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    return caught.value.code


def test_round_trip_restores_rows_key_and_document(backup, tmp_path):
    verified = verify_backup(backup, fake_decrypt)
    restored = restore_backup(backup, fake_decrypt, tmp_path / "out")

    out = tmp_path / "out"
    assert verified == restored
    assert (verified.posted_entries, verified.documents.unreadable) == (1, 0)
    assert files_in(out) == [f"docs/{DOCUMENT_SHA[:2]}/{DOCUMENT_SHA}.bin", "finsight.db", "master.key"]
    assert bytes.fromhex((out / "master.key").read_text()) == MASTER_KEY
    store = DocumentStore(out / "docs", MASTER_KEY)
    assert store.load(f"{DOCUMENT_SHA[:2]}/{DOCUMENT_SHA}.bin", DOCUMENT_SHA) == DOCUMENT
    with closing(sqlite3.connect(out / "finsight.db")) as conn:
        assert conn.execute("SELECT SUM(signed_amount_minor) FROM journal_lines").fetchone()[0] == 0
        assert conn.execute("SELECT id FROM statements").fetchall() == [("s1",)]


def test_manifest_lists_every_member_and_holds_no_key(backup, tmp_path):
    members = members_of(backup, tmp_path)

    manifest = json.loads(members["manifest.json"])

    assert set(manifest["members"]) == set(members) - {"manifest.json"}
    assert MASTER_KEY.hex() not in members["manifest.json"].decode()


def test_restore_into_a_folder_with_files_is_refused(backup, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "finsight.db").write_text("mine")

    with pytest.raises(BackupError) as caught:
        restore_backup(backup, fake_decrypt, tmp_path / "out")

    assert caught.value.code == "TARGET_NOT_EMPTY"
    assert (tmp_path / "out" / "finsight.db").read_text() == "mine"


def test_restore_into_an_empty_folder_works(backup, tmp_path):
    (tmp_path / "out").mkdir()

    restore_backup(backup, fake_decrypt, tmp_path / "out")

    assert (tmp_path / "out" / "finsight.db").is_file()


def test_changed_member_is_refused(backup, tmp_path):
    members = members_of(backup, tmp_path)
    members["finsight.db"] = members["finsight.db"][:-1] + b"\x01"

    assert refused(build(tmp_path, members.items()), tmp_path) == "HASH_MISMATCH"


@pytest.mark.parametrize("name", ["../evil", "/etc/evil", "docs/../../evil", "C:/evil", "extra.txt"])
def test_member_with_an_unsafe_name_is_refused(backup, tmp_path, name):
    entries = [*members_of(backup, tmp_path).items(), (name, b"x")]

    assert refused(build(tmp_path, entries), tmp_path) == "UNSAFE_ARCHIVE"
    assert not (tmp_path / "evil").exists()


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.DIRTYPE])
def test_links_devices_and_folders_are_refused(backup, tmp_path, kind):
    info = tarfile.TarInfo("master.key")
    info.type, info.linkname = kind, "finsight.db"
    members = members_of(backup, tmp_path)
    del members["master.key"]

    assert refused(build(tmp_path, members.items(), [info]), tmp_path) == "UNSAFE_ARCHIVE"


def test_duplicate_and_unlisted_members_are_refused(backup, tmp_path):
    members = members_of(backup, tmp_path)
    duplicated = [*members.items(), ("finsight.db", members["finsight.db"])]
    assert refused(build(tmp_path, duplicated), tmp_path) == "UNSAFE_ARCHIVE"

    unlisted = [*members.items(), (f"docs/aa/{'a' * 64}.bin", b"x")]

    assert refused(build(tmp_path, unlisted), tmp_path) == "UNSAFE_ARCHIVE"


@pytest.mark.parametrize("limit", ["MAX_MEMBERS", "MAX_TOTAL_BYTES"])
def test_archive_over_the_limits_is_refused(backup, tmp_path, monkeypatch, limit):
    monkeypatch.setattr(f"app.backup.archive.{limit}", 2)

    assert refused(backup, tmp_path, fake_decrypt) == "UNSAFE_ARCHIVE"


def test_file_that_is_not_an_archive_is_refused(tmp_path):
    junk = tmp_path / "junk"
    junk.write_bytes(b"not a tar" * 200)

    assert refused(junk, tmp_path) == "BAD_ARCHIVE"
