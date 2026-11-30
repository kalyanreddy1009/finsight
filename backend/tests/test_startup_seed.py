from pathlib import Path

from app.database.session import connect
from app.main import create_app
from tests.api_helpers import make_settings


def _count(db_path: Path, sql: str) -> int:
    conn = connect(db_path)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_startup_seeds_the_merchant_library(tmp_path: Path):
    settings = make_settings(tmp_path)
    create_app(settings)

    assert _count(settings.db_path, "SELECT COUNT(*) FROM merchants WHERE canonical_name = 'Swiggy'") == 1
    assert _count(settings.db_path, "SELECT COUNT(*) FROM merchant_aliases WHERE source = 'LIBRARY'") > 0


def test_second_startup_is_idempotent_and_keeps_user_aliases(tmp_path: Path):
    settings = make_settings(tmp_path)
    create_app(settings)
    conn = connect(settings.db_path)
    try:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES ('m-user', 'Zeta')")
        conn.execute(
            "INSERT INTO merchant_aliases (id, merchant_id, descriptor_key, source) "
            "VALUES ('a-user', 'm-user', 'ZETA CAFE', 'USER')"
        )
        merchants_before = conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0]
        aliases_before = conn.execute("SELECT COUNT(*) FROM merchant_aliases").fetchone()[0]
    finally:
        conn.close()

    create_app(settings)

    conn = connect(settings.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0] == merchants_before
        assert conn.execute("SELECT COUNT(*) FROM merchant_aliases").fetchone()[0] == aliases_before
        row = conn.execute(
            "SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = 'ZETA CAFE'"
        )
        assert tuple(row.fetchone()) == ("m-user", "USER")
    finally:
        conn.close()
