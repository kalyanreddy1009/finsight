import csv
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.finance.tax_export import HEADER, fy_label, guard_formula, render_csv
from tests.api_helpers import API, ApiEnv, build_env

BOM = b"\xef\xbb\xbf"
GRAND_TOTAL = ["Grand total", "", "", "", "1834.55"]


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def bank(env: ApiEnv) -> str:
    return env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")


def tag_tax(env: ApiEnv, transaction_id: str, section: str) -> None:
    response = env.client.patch(
        f"{API}/transactions/{transaction_id}", json={"tax_section": section}, headers={"If-Match": "1"}
    )
    assert response.status_code == 200, response.text


def export(env: ApiEnv, fy: int) -> Any:
    response = env.client.get(f"{API}/tax/summary/{fy}/export")
    assert response.status_code == 200, response.text
    return response


def parse(response: Any) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.text.removeprefix("\ufeff"))))


def seed_fy_2026(env: ApiEnv) -> None:
    """80C: 1234.50 plus a 900.00 split whose user share is 600.00; 80D: 0.05."""
    account = bank(env)
    dining = env.category("Dining")
    premium = env.expense(account, dining, 123_450, "2026-05-01", description="Premium")
    tag_tax(env, premium["id"], "80C")
    clinic = env.expense(
        account,
        dining,
        90_000,
        "2026-05-03",
        description="Clinic",
        splits=[{"counterparty_name": "Asha", "owed_amount_minor": 30_000}],
    )
    tag_tax(env, clinic["id"], "80C")
    env.sql("INSERT INTO merchants (id, canonical_name) VALUES ('m-clinic', 'City Clinic')")
    env.sql("UPDATE transactions SET merchant_id = 'm-clinic' WHERE id = ?", (clinic["id"],))
    tiny = env.expense(account, dining, 5, "2026-05-02", description="Tiny")
    tag_tax(env, tiny["id"], "80D")


def test_export_is_csv_with_bom_and_attachment_filename(env: ApiEnv) -> None:
    seed_fy_2026(env)

    response = export(env, 2025)

    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == 'attachment; filename="finsight-tax-FY2025-26.csv"'
    assert response.content.startswith(BOM)


def test_export_lists_items_then_section_totals_then_grand_total(env: ApiEnv) -> None:
    seed_fy_2026(env)

    rows = parse(export(env, 2026))

    assert rows == [
        list(HEADER),
        ["80C", "2026-05-01", "", "Premium", "1234.50"],
        ["80C", "2026-05-03", "City Clinic", "Clinic", "600.00"],
        ["80D", "2026-05-02", "", "Tiny", "0.05"],
        ["80C", "", "", "Section total", "1834.50"],
        ["80D", "", "", "Section total", "0.05"],
        GRAND_TOTAL,
    ]


def test_export_guards_text_cells_that_spreadsheets_read_as_formulas(env: ApiEnv) -> None:
    account = bank(env)
    dining = env.category("Dining")
    hostile = ['=HYPERLINK("http://x")', "+1", "-2", "@SUM(A1)", "\tindented", "\rreturned"]
    for index, text in enumerate(hostile):
        tx = env.expense(account, dining, 100, f"2026-06-0{index + 1}", description=text)
        tag_tax(env, tx["id"], "80C")
    plain = env.expense(account, dining, 100, "2026-06-09", description="Rent = monthly")
    tag_tax(env, plain["id"], "80C")
    env.sql("INSERT INTO merchants (id, canonical_name) VALUES ('m-eq', '=cmd|calc')")
    env.sql("UPDATE transactions SET merchant_id = 'm-eq' WHERE id = ?", (plain["id"],))

    rows = parse(export(env, 2026))
    item_rows = rows[1 : 1 + len(hostile) + 1]
    descriptions = [row[3] for row in item_rows]

    assert descriptions == [f"'{text}" for text in hostile] + ["Rent = monthly"]
    assert item_rows[-1][2] == "'=cmd|calc"


def test_export_without_tagged_rows_has_header_and_zero_grand_total(env: ApiEnv) -> None:
    rows = parse(export(env, 2030))

    assert rows == [list(HEADER), ["Grand total", "", "", "", "0.00"]]


def test_export_filename_for_fy_2099_wraps_end_year_to_two_digits(env: ApiEnv) -> None:
    response = export(env, 2099)

    assert response.headers["content-disposition"] == 'attachment; filename="finsight-tax-FY2099-00.csv"'


@pytest.mark.parametrize("fy", [1999, 2101])
def test_export_rejects_year_out_of_range(env: ApiEnv, fy: int) -> None:
    assert env.client.get(f"{API}/tax/summary/{fy}/export").status_code == 422


def test_fy_label_matches_financial_year_naming() -> None:
    assert fy_label(2025) == "FY2025-26"
    assert fy_label(2099) == "FY2099-00"


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_guard_formula_prefixes_only_formula_like_text(prefix: str) -> None:
    assert guard_formula(prefix + "x") == "'" + prefix + "x"


def test_guard_formula_leaves_other_text_unchanged() -> None:
    assert guard_formula("Groceries - weekly") == "Groceries - weekly"
    assert guard_formula("") == ""


def test_render_csv_formats_paise_as_plain_decimal_without_grouping() -> None:
    sections = [
        {
            "tax_section": "24B",
            "total_minor": 123_456_789,
            "items": [
                {
                    "transaction_id": "t1",
                    "date": "2026-04-01",
                    "merchant": None,
                    "description": "Interest",
                    "amount_minor": 123_456_789,
                }
            ],
        }
    ]

    rows = list(csv.reader(io.StringIO(render_csv(sections).removeprefix("\ufeff"))))

    assert rows[1] == ["24B", "2026-04-01", "", "Interest", "1234567.89"]
    assert rows[-1] == ["Grand total", "", "", "", "1234567.89"]
