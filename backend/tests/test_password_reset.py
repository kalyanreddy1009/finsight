"""Resetting a forgotten password from the computer that holds the data."""

import getpass
import logging
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.account.cli import main
from app.api import auth_service
from app.core import security
from app.database.migrate import apply_migrations
from app.database.session import connect
from tests.api_helpers import API, PASSWORD, START, ApiEnv, build_env, make_settings

NEW_PASSWORD = "a brand new passphrase"
NOT_SET_UP = "FinSight has no password yet. Open the app and use the Setup screen."


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    yield build_env(tmp_path)


def run(settings, entries=(NEW_PASSWORD, NEW_PASSWORD), argv=("reset-password",), terminal=True):
    answers = iter(entries)
    prompts: list[str] = []

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        answer = next(answers)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    code = main(list(argv), settings=settings, clock=lambda: START, ask=ask, is_terminal=lambda: terminal)
    return code, prompts


def login(env: ApiEnv, password: str):
    return env.anon.post(f"{API}/auth/login", json={"password": password, "device_name": "Again"})


def stored_hash(env: ApiEnv) -> str:
    return env.sql("SELECT password_hash FROM owner_credentials")[0][0]


def test_reset_replaces_the_password_and_ends_every_session(env: ApiEnv, capsys, caplog) -> None:
    other = login(env, PASSWORD)
    env.anon.cookies.clear()
    access = other.json()["data"]["access_token"]
    caplog.set_level(logging.DEBUG)

    code, prompts = run(env.settings)

    output = capsys.readouterr().out
    assert code == 0 and len(prompts) == 2
    assert str(Path(env.settings.db_path).resolve()) in output
    assert "The password was changed. 2 signed-in browsers were signed out." in output
    assert "wait 15 minutes or restart it" in output
    for secret in (NEW_PASSWORD, stored_hash(env)):
        assert secret not in output and secret not in caplog.text
    for token in (env.token, access):
        response = env.anon.get(f"{API}/accounts", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
    refreshed = env.client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "finsight"})
    assert refreshed.status_code == 401
    assert login(env, PASSWORD).status_code == 401
    assert login(env, NEW_PASSWORD).status_code == 200


def test_reset_audits_each_revoked_device_once(env: ApiEnv) -> None:
    revoked_before = login(env, PASSWORD).json()["data"]["device_id"]
    with env.db() as conn:
        auth_service.revoke_device(conn, revoked_before, None, START, "TEST")
        count = auth_service.reset_owner_password(conn, security.hash_password(NEW_PASSWORD), START)
    rows = env.sql(
        "SELECT target_object_id, actor_device_id, metadata_json FROM audit_events "
        "WHERE event_type = 'DEVICE_REVOKED' AND metadata_json LIKE '%PASSWORD_RESET%'"
    )
    assert count == 1
    assert [(row[0], row[1]) for row in rows] == [(env.device_id, None)]
    updated = env.sql("SELECT updated_at FROM owner_credentials")[0][0]
    assert updated == auth_service.to_iso(START)


def test_reset_is_all_or_nothing(env: ApiEnv, monkeypatch) -> None:
    before = stored_hash(env)

    def fail(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(auth_service, "revoke_device", fail)
    with env.db() as conn, pytest.raises(RuntimeError, match="boom"):
        auth_service.reset_owner_password(conn, "new-hash", START)
    assert stored_hash(env) == before


def test_reset_service_refuses_when_there_is_no_owner(conn) -> None:
    with pytest.raises(LookupError):
        auth_service.reset_owner_password(conn, "new-hash", START)


@pytest.mark.parametrize(
    ("revoke_first", "sentence"),
    [(False, "1 signed-in browser was signed out."), (True, "No browser was signed in.")],
)
def test_success_message_counts_browsers(env: ApiEnv, capsys, revoke_first, sentence) -> None:
    if revoke_first:
        with env.db() as conn:
            auth_service.revoke_device(conn, env.device_id, None, START, "TEST")
    assert run(env.settings)[0] == 0
    assert f"The password was changed. {sentence}" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ((NEW_PASSWORD, NEW_PASSWORD + "x"), "The two passwords are not the same."),
        (("x" * 11, "x" * 11), "from 12 to 256 characters"),
        (("x" * 257, "x" * 257), "from 12 to 256 characters"),
        (("\udc80" * 12, "\udc80" * 12), "cannot be used"),
        ((KeyboardInterrupt(),), "Nothing was changed."),
        ((NEW_PASSWORD, EOFError()), "Nothing was changed."),
    ],
)
def test_bad_entries_change_nothing(env: ApiEnv, capsys, entries, message) -> None:
    before = stored_hash(env)

    assert run(env.settings, entries)[0] == 1

    output = capsys.readouterr().out
    assert message in output and "Traceback" not in output
    assert stored_hash(env) == before
    assert env.sql("SELECT count(*) FROM devices WHERE is_revoked = 1")[0][0] == 0


@pytest.mark.parametrize("length", [12, 256])
def test_boundary_lengths_are_accepted(env: ApiEnv, length: int) -> None:
    assert run(env.settings, ("p" * length, "p" * length))[0] == 0
    assert login(env, "p" * length).status_code == 200


def test_utf16_pairs_from_a_windows_console_match_the_browser(env: ApiEnv) -> None:
    typed = "long password \ud83d\ude00"
    assert run(env.settings, (typed, typed))[0] == 0
    assert login(env, "long password \U0001f600").status_code == 200


def test_missing_database_is_refused_and_not_created(tmp_path: Path, capsys) -> None:
    settings = make_settings(tmp_path)

    code, prompts = run(settings)

    assert code == 1 and prompts == []
    assert not Path(settings.db_path).exists()
    assert "There is no database at" in capsys.readouterr().out


@pytest.mark.parametrize("migrated", [False, True])
def test_not_set_up_is_refused_before_asking(tmp_path: Path, capsys, migrated: bool) -> None:
    settings = make_settings(tmp_path)
    connection = connect(settings.db_path)
    if migrated:
        apply_migrations(connection)
    connection.close()

    code, prompts = run(settings)

    assert code == 1 and prompts == []
    assert NOT_SET_UP in capsys.readouterr().out


def test_a_file_that_is_not_a_database_is_refused(tmp_path: Path, capsys) -> None:
    settings = make_settings(tmp_path)
    Path(settings.db_path).write_bytes(b"not a database " * 100)

    code, prompts = run(settings)

    assert code == 1 and prompts == []
    assert "The database could not be read." in capsys.readouterr().out


def test_a_locked_database_is_refused(env: ApiEnv, capsys) -> None:
    before = stored_hash(env)
    with env.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        assert run(env.settings)[0] == 1
        conn.execute("ROLLBACK")
    assert "The database is busy." in capsys.readouterr().out
    assert stored_hash(env) == before


def test_without_a_terminal_nothing_is_asked(env: ApiEnv, capsys) -> None:
    code, prompts = run(env.settings, terminal=False)

    assert code == 1 and prompts == []
    assert capsys.readouterr().out.strip() == (
        "Run this command in a terminal window, so that the password can be typed privately."
    )


def test_a_prompt_that_would_echo_is_refused(env: ApiEnv, capsys) -> None:
    before = stored_hash(env)

    def echoing(prompt: str) -> str:
        warnings.warn("echo", getpass.GetPassWarning, stacklevel=1)
        return NEW_PASSWORD

    code = main(["reset-password"], settings=env.settings, ask=echoing, is_terminal=lambda: True)

    assert code == 1
    assert "typed privately" in capsys.readouterr().out
    assert stored_hash(env) == before


@pytest.mark.parametrize(
    "argv",
    [("reset-password", "hunter2-secret"), ("reset-password", "--password=hunter2-secret"), ()],
)
def test_usage_errors_do_not_echo_what_was_typed(env: ApiEnv, capsys, argv) -> None:
    code, prompts = run(env.settings, argv=argv)

    captured = capsys.readouterr()
    assert code == 1 and prompts == []
    assert "python -m app.account reset-password" in captured.out
    assert "hunter2" not in captured.out + captured.err


def test_invalid_settings_are_named_without_values(monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINSIGHT_DB_DRIVER", "hunter2-driver")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        assert main(["reset-password"], is_terminal=lambda: True) == 1
    finally:
        get_settings.cache_clear()
    output = capsys.readouterr().out
    assert "The settings are not valid. Check: db_driver." in output and "hunter2" not in output


def test_a_sign_in_that_overlaps_the_reset_is_refused(env: ApiEnv, monkeypatch) -> None:
    verify = security.verify_password_async

    async def verify_then_reset(password: str, password_hash: str | None) -> bool:
        correct = await verify(password, password_hash)
        assert run(env.settings)[0] == 0
        return correct

    monkeypatch.setattr(security, "verify_password_async", verify_then_reset)

    assert login(env, PASSWORD).status_code == 401
    assert env.sql("SELECT COUNT(*) FROM devices WHERE is_revoked = 0")[0][0] == 0
