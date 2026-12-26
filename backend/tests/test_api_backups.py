"""Backup status and "Back up now" over HTTP, with a fake backup."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pyrage import x25519

from app.backup.schedule import BackupScheduler
from tests.api_helpers import API, ApiEnv, build_env, make_client
from tests.test_backup_schedule import FakeBackup

RECIPIENT = str(x25519.Identity.generate().to_public())


def configured(tmp_path: Path, **overrides) -> tuple[ApiEnv, FakeBackup]:
    values = {"backup_dir": str(tmp_path / "backups"), "backup_recipient": RECIPIENT, **overrides}
    env = build_env(tmp_path, **values)
    backup = FakeBackup()
    env.app.state.backup_scheduler = BackupScheduler(env.settings, env.clock, backup)
    return env, backup


def status(client: TestClient) -> dict:
    response = client.get(f"{API}/backups/status")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def finish(env: ApiEnv) -> None:
    env.app.state.backup_scheduler.stop(timeout=2)


@pytest.mark.parametrize(("method", "path"), [("get", "/backups/status"), ("post", "/backups")])
def test_sign_in_is_required(tmp_path, method, path):
    env, backup = configured(tmp_path)

    assert env.anon.request(method, f"{API}{path}").status_code == 401
    assert backup.calls == 0


def test_two_quick_posts_start_one_run(tmp_path):
    env, backup = configured(tmp_path)
    backup.release.clear()

    first = env.client.post(f"{API}/backups")
    second = env.client.post(f"{API}/backups")
    backup.release.set()
    finish(env)

    assert first.status_code == 202 and first.json()["data"]["running"] is True
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "BACKUP_IN_PROGRESS"
    assert backup.calls == 1
    after = status(env.client)
    assert after["running"] is False and after["last_backup"]["size_bytes"] == 3
    assert after["last_backup"]["created_at"] == "2026-11-12T04:30:00+00:00"


def test_off_state(tmp_path):
    env = build_env(tmp_path)

    assert status(env.client) == {
        "enabled": False,
        "running": False,
        "last_backup": None,
        "is_late": False,
        "second_copy": "OFF",
        "missing_documents": None,
        "warnings": [],
        "last_error": None,
        "keep": 14,
    }
    response = env.client.post(f"{API}/backups")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "BACKUPS_OFF"


def test_bad_recipient_starts_the_api_and_is_reported(tmp_path):
    env = build_env(tmp_path, backup_dir=str(tmp_path / "backups"), backup_recipient="not-a-key")

    with env.client:
        body = status(env.client)

    assert body["enabled"] is True and body["is_late"] is True
    assert body["last_error"]["code"] == "RECIPIENT_INVALID"
    assert "not-a-key" not in json.dumps(body)


def test_last_backup_survives_a_restart(tmp_path):
    env, _ = configured(tmp_path)
    env.client.post(f"{API}/backups")
    finish(env)

    env.app.state.backup_scheduler = BackupScheduler(env.settings, env.clock, FakeBackup())
    body = status(env.client)

    assert body["last_backup"]["size_bytes"] == 3
    assert body["missing_documents"] is None and body["last_error"] is None


def test_unreadable_folder_is_an_error_without_paths_or_keys(tmp_path, monkeypatch):
    env, _ = configured(tmp_path)
    (tmp_path / "backups").mkdir()

    def refuse(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "iterdir", refuse)
    response = env.client.get(f"{API}/backups/status")

    assert response.status_code == 200
    assert response.json()["data"]["last_error"]["code"] == "FOLDER_UNREADABLE"
    assert tmp_path.name not in response.text and RECIPIENT not in response.text


def test_lifespan_starts_and_stops_the_nightly_thread(tmp_path):
    env, _ = configured(tmp_path)
    scheduler = env.app.state.backup_scheduler
    assert scheduler._nightly is None

    with make_client(env.app):
        assert scheduler._nightly.is_alive()

    assert not scheduler._nightly.is_alive()


@pytest.mark.parametrize(
    ("method", "path", "name"),
    [("get", "/backups/status", "status"), ("post", "/backups", "start_manual")],
)
def test_file_and_database_work_stays_off_the_event_loop(tmp_path, monkeypatch, method, path, name):
    env, _ = configured(tmp_path)
    scheduler = env.app.state.backup_scheduler
    original = getattr(scheduler, name)
    on_loop = []

    def spy():
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return original()

    monkeypatch.setattr(scheduler, name, spy)
    env.client.request(method, f"{API}{path}")
    finish(env)

    assert on_loop == [False]
