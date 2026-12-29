"""The bundled shops get their category once the person creates it; a new install starts without any."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.api_helpers import ApiEnv, build_env
from tests.test_api_statements import MASTER_KEY, review_rows, statement_csv, upload


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key=MASTER_KEY, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


def default_of(env: ApiEnv, shop: str) -> str | None:
    return env.sql("SELECT default_category_id FROM merchants WHERE canonical_name = ?", (shop,))[0][0]


def test_a_new_category_is_given_to_the_shops_meant_for_it(env: ApiEnv) -> None:
    assert default_of(env, "Swiggy") is None

    food = env.category(" food ")

    assert (default_of(env, "Swiggy"), default_of(env, "Zomato")) == (food, food)
    assert default_of(env, "Uber") is None


def test_a_shop_that_has_a_category_keeps_it(env: ApiEnv) -> None:
    eating_out = env.category("Eating out")
    with env.db() as conn:
        conn.execute(
            "UPDATE merchants SET default_category_id = ? WHERE canonical_name = 'Swiggy'", (eating_out,)
        )
        conn.commit()

    food = env.category("Food")

    assert (default_of(env, "Swiggy"), default_of(env, "Zomato")) == (eating_out, food)


def test_an_income_category_or_a_shop_of_the_persons_own_is_left_alone(env: ApiEnv) -> None:
    with env.db() as conn:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES ('own', 'Corner Cafe')")
        conn.commit()

    env.category("Travel", "INCOME")
    env.category("Food")

    assert default_of(env, "IRCTC") is None
    assert default_of(env, "Corner Cafe") is None


def test_an_import_after_creating_the_category_uses_it(env: ApiEnv) -> None:
    food = env.category("Food")

    response = upload(env, env.account("HDFC"), statement_csv(["02/11/2026,SWIGGY,500.00,,9500.00"]))

    row = review_rows(env, response.json()["data"]["statement_id"])[0]
    assert row["suggested_category_id"] == food
