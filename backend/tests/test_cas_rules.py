"""Lines that could mean two things refuse the file: transaction kinds, notes, charges and headings."""

import pytest

from app.ingestion.cas.layout import scheme_of
from tests.cas_pdfs import ISIN_A, Row, buy, make_text_pdf, stamp
from tests.test_cas_reader import APR, JUN, MAY, flows, refusal, refused_scheme


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Switch In - From Liquid Fund - IDCW Reinvestment Option", "BUY"),
        ("Switch Out - To Purchase Fund - Dividend Reinvestment", "SELL"),
        ("IDCW Reinvestment @ Rs.0.50 per unit", "DIVIDEND_REINVEST"),
        ("Dividend Reinvested", "DIVIDEND_REINVEST"),
    ],
)
def test_a_line_with_one_meaning_is_read(text: str, kind: str) -> None:
    sign = -1 if kind == "SELL" else 1
    row = Row(APR, text, sign * 100_000, sign * 100_000)

    assert [f[1] for f in flows(row, opening=200_000)] == [kind]


@pytest.mark.parametrize(
    "text",
    [
        "Purchase - SIP - Dividend Reinvestment Plan",
        "Purchase - Reinvestment of redemption proceeds",
        "Redemption - Purchase",
        "Reinvestment",
    ],
)
def test_a_line_with_two_meanings_is_refused(text: str) -> None:
    assert refused_scheme(Row(APR, text, 100_000, 100_000)).startswith("CAS_UNKNOWN_LINE: ")


@pytest.mark.parametrize(
    "text",
    [
        "IDCW Payout Rs 250",
        "IDCW Paid 250.00 Cr",
        "Redemption of 100.000 units",
        "*** STT Paid ***",
        "Exit load applies",
    ],
)
def test_a_line_without_columns_that_may_carry_money_is_refused(text: str) -> None:
    message = refused_scheme(buy(APR, 100_000, 100_000), Row(MAY, text))

    assert message.startswith("CAS_UNKNOWN_LINE: ")
    assert "02-05-2025" in message


@pytest.mark.parametrize(
    "text", ["*** Change of Nominee ***", "*** Address Updated from KRA Data ***", "SIP Registration"]
)
def test_a_plain_note_is_accepted(text: str) -> None:
    assert len(flows(buy(APR, 100_000, 100_000), Row(MAY, text))) == 1


@pytest.mark.parametrize(
    "text",
    [
        "Income Tax Deducted on IDCW Paid",
        "Withholding tax on IDCW payout",
        "Dividend Distribution Tax Paid",
        "Securities Transaction Tax on IDCW paid",
    ],
)
def test_a_tax_line_is_never_taken_as_a_payout(text: str) -> None:
    assert refused_scheme(Row(APR, text, 500), opening=100_000).startswith("CAS_UNKNOWN_LINE: ")


@pytest.mark.parametrize(
    "rows",
    [
        (buy(APR, 500_000, 500_000), stamp(APR, 400_000)),
        (Row(APR, "Redemption", -100_000, -100_000), Row(APR, "*** STT Paid ***", -500)),
        (Row(APR, "Redemption", -100_000, -100_000), Row(APR, "*** STT Paid ***", 1_101)),
        (Row(APR, "Redemption", -100_000, -100_000), Row(APR, "*** TDS on above ***", 40_101)),
        (buy(APR, 100_000, 100_000), stamp(APR, 600), stamp(APR, 600)),
        (buy(APR, 100_000, 100_000), stamp(APR, -5)),
    ],
)
def test_a_charge_that_cannot_be_right_refuses_the_file(rows: tuple[Row, ...]) -> None:
    assert refused_scheme(*rows, opening=200_000).startswith("CAS_DOES_NOT_ADD_UP: ")


def test_charges_at_the_limit_pass() -> None:
    rows = (
        Row(APR, "Redemption", -100_000, -100_000),
        Row(APR, "*** STT Paid ***", 1_100),
        Row(APR, "*** TDS on above ***", 40_100),
    )

    assert [f[2] for f in flows(*rows, opening=200_000)] == [58_800]


def test_a_reversed_purchase_with_its_stamp_duty_reversed_passes() -> None:
    rows = (
        buy(APR, 100_000, 100_000),
        buy(MAY, 499_975, 400_000),
        stamp(MAY, 25),
        Row(MAY, "Purchase - Reversal", -499_975, -400_000),
        stamp(MAY, -25),
    )

    assert [(f[0], f[2]) for f in flows(*rows)] == [(APR, 100_000)]


def test_a_charge_is_never_lost_on_a_reversal_line() -> None:
    rows = (
        buy(APR, 100_000, 100_000),
        Row(JUN, "Purchase - Reversal", -100_000, -100_000),
        stamp(JUN, 5),
    )

    assert refused_scheme(*rows).startswith("CAS_CHARGE_UNMATCHED: ")


@pytest.mark.parametrize(
    ("lines", "name"),
    [
        (["14-B MOCK STREET", "HDFCMF-Probe Fund Registrar : CAMS"], "Probe Fund"),
        (["H21-4 SAMPLE NAGAR", "ASHA TESTPERSON", "128ZZDG-Real Fund Registrar : CAMS"], "Real Fund"),
        (["H21-4 SAMPLE NAGAR", "ASHA TESTPERSON", "GFGFT-Plain Fund Registrar : CAMS"], "Plain Fund"),
        (["128ZZDG-Sample Tax", "ELSS-Saver Fund Registrar : CAMS"], "Sample Tax ELSS-Saver Fund"),
    ],
)
def test_the_scheme_name_takes_no_line_above_the_heading(lines: list[str], name: str) -> None:
    assert scheme_of(lines)[0] == name


def test_a_folio_number_in_the_middle_of_a_line_is_refused() -> None:
    content = make_text_pdf(
        "Consolidated Account Statement",
        "01-Apr-2025 To 31-Mar-2026",
        "Folio No: 91234567 / 89",
        "PAN: OK  Folio No: 55500011",
        f"128ZZDG-Sample Fund - ISIN: {ISIN_A} Registrar : CAMS",
        "Opening Unit Balance: 0.000",
        "Closing Unit Balance: 0.000 NAV on 31-Mar-2026: INR 11.0000 Total Cost Value: 0.00 "
        "Market Value on 31-Mar-2026: INR 0.00",
    )

    assert refusal(content).startswith("CAS_UNREADABLE_LAYOUT: ")


def test_a_charge_of_zero_changes_nothing() -> None:
    assert [f[2] for f in flows(buy(APR, 100_000, 100_000), stamp(APR, 0))] == [100_000]
