"""Command line: python -m app.account reset-password.

Whoever can run this can already open the database, so it asks for no old password. It has no web
counterpart, and the new password can only be typed: never passed as an argument, variable or pipe.
"""

import argparse
import getpass
import sqlite3
import sys
import warnings
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from pydantic import ValidationError
from pydantic_settings import SettingsError

from app.api import auth_service
from app.api.deps import Clock, default_clock
from app.api.v1.schemas import SetupIn
from app.core import security
from app.core.config import Settings, get_settings
from app.database.session import connect

Ask = Callable[[str], str]
_USAGE = "python -m app.account reset-password"
_NEEDS_TERMINAL = "Run this command in a terminal window, so that the password can be typed privately."
_NOT_SET_UP = "FinSight has no password yet. Open the app and use the Setup screen."
_UNCHANGED = "Nothing was changed."


class _Refused(Exception):
    """A reason to stop, worded for the person at the terminal."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse would echo what was typed, which could be a password.
        raise _Refused(f"The command was not understood. Usage: {self.usage}")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m app.account", usage=_USAGE, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    commands.add_parser("reset-password", usage=_USAGE, allow_abbrev=False)
    return parser


def _stdin_is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _database_errors(settings: Settings) -> tuple[type[Exception], ...]:
    errors: tuple[type[Exception], ...] = (sqlite3.Error, OSError, RuntimeError, ValueError, ImportError)
    if settings.db_driver == "sqlcipher":
        try:
            from sqlcipher3 import dbapi2 as driver  # noqa: PLC0415
        except ImportError:
            return errors  # connect() raises the same ImportError, which is reported as unreadable.
        errors += (driver.Error,)
    return errors


def _database_problem(exc: Exception) -> str:
    text = str(exc)
    if "no such table" in text:
        return _NOT_SET_UP
    if "locked" in text or "busy" in text:
        return f"The database is busy. Close anything else that is using it and try again. {_UNCHANGED}"
    return f"The database could not be read. Check the FINSIGHT_DB settings. {_UNCHANGED}"


def _read_password(ask: Ask) -> str:
    try:
        with warnings.catch_warnings():
            # getpass warns, then shows what is typed, when it cannot turn the echo off.
            warnings.simplefilter("error", getpass.GetPassWarning)
            first = ask("New password: ")
            second = ask("Type it again: ")
    except getpass.GetPassWarning:
        raise _Refused(_NEEDS_TERMINAL) from None
    if first != second:
        raise _Refused(f"The two passwords are not the same. {_UNCHANGED}")
    return _checked(first)


def _checked(typed: str) -> str:
    try:
        # A Windows console delivers characters such as emoji as two halves; the browser sends one.
        password = typed.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:
        raise _Refused(f"The password has a character that cannot be used. {_UNCHANGED}") from None
    try:
        SetupIn.model_validate({"password": password, "device_name": "command line"}, strict=False)
    except ValidationError:
        raise _Refused(f"The password must be from 12 to 256 characters long. {_UNCHANGED}") from None
    return password


def _success(revoked: int) -> str:
    if revoked == 0:
        return "The password was changed. No browser was signed in."
    browsers = "1 signed-in browser was" if revoked == 1 else f"{revoked} signed-in browsers were"
    return f"The password was changed. {browsers} signed out."


def _reset_password(settings: Settings, clock: Clock, ask: Ask) -> None:
    path = Path(settings.db_path).resolve()
    # Checked first because opening a missing file would create an empty database.
    if not path.is_file():
        raise _Refused(f"There is no database at {path}. Check FINSIGHT_DB_PATH. {_UNCHANGED}")
    key = settings.db_key.get_secret_value() if settings.db_key else None
    try:
        with closing(connect(path, key)) as conn:
            if not auth_service.is_configured(conn):
                raise _Refused(_NOT_SET_UP)
            print(f"Changing the password in {path}")
            password_hash = security.hash_password(_read_password(ask))
            revoked = auth_service.reset_owner_password(conn, password_hash, clock())
    except _database_errors(settings) as exc:
        raise _Refused(_database_problem(exc)) from None
    print(_success(revoked))
    print("If FinSight says there were too many attempts, wait 15 minutes or restart it.")


def main(
    argv: list[str] | None = None,
    settings: Settings | None = None,
    clock: Clock = default_clock,
    ask: Ask = getpass.getpass,
    is_terminal: Callable[[], bool] = _stdin_is_terminal,
) -> int:
    try:
        _parser().parse_args(argv)
        if not is_terminal():
            raise _Refused(_NEEDS_TERMINAL)
        _reset_password(settings or get_settings(), clock, ask)
        return 0
    except _Refused as exc:
        print(exc)
    except (KeyboardInterrupt, EOFError):
        print(f"\n{_UNCHANGED}")
    except ValidationError as exc:
        names = ", ".join(str(error["loc"][0]) for error in exc.errors() if error["loc"])
        print(f"The settings are not valid. Check: {names}.")
    except SettingsError:
        print("The settings are not valid. Check the FINSIGHT_ environment variables.")
    return 1
