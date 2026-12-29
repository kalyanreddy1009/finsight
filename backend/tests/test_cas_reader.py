"""Reading a detailed CAS: what is taken from it, and every file that is refused."""

from dataclasses import replace
from datetime import date

import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.cas.reader import read_cas
from tests.cas_pdfs import (
    ISIN_A,
    ISIN_B,
    PERSONAL,
    Cas,
    Row,
    Scheme,
    buy,
    make_cas_pdf,
    make_scan_pdf,
    make_text_pdf,
    stamp,
)

APR, MAY, JUN = date(2025, 4, 1), date(2025, 5, 2), date(2025, 6, 3)
NAME = "Sample Flexi Cap Fund - Direct Growth"


def scheme(*rows: Row, **changes) -> Scheme:
    return Scheme(**{"name": NAME, "rows": rows, **changes})


def read(*schemes: Scheme, **changes):
    return read_cas(make_cas_pdf(Cas(schemes, **changes)))


def flows(*rows: Row, **changes) -> list[tuple]:
    found = read(scheme(*rows, **changes)).schemes[0].flows
    return [(f.flow_date, f.kind, f.amount_minor, f.units_micro) for f in found]


def refusal(content: bytes) -> str:
    with pytest.raises(StatementParseError) as refused:
        read_cas(content)
    message = str(refused.value)
    assert not any(secret in message for secret in PERSONAL)
    assert "91234567" not in message
    return message


def refused_scheme(*rows: Row, **changes) -> str:
    return refusal(make_cas_pdf(Cas((scheme(*rows, **changes),))))


def test_a_scheme_is_read_with_its_figures() -> None:
    statement = read(scheme(buy(APR, 100_000, 100_000)))

    assert (statement.period_start, statement.period_end) == (date(2025, 4, 1), date(2026, 3, 31))
    (found,) = statement.schemes
    assert (found.name, found.isin, found.folio) == (NAME, ISIN_A, "91234567/89")
    assert (found.opening_micro, found.closing_micro) == (0, 100_000_000)
    assert (found.nav_micro, found.nav_date, found.cost_minor) == (11_000_000, date(2026, 3, 31), 100_000)


def test_nothing_personal_is_in_what_was_read() -> None:
    text = str(read(scheme(buy(APR, 100_000, 100_000), wrap_name=True)))

    assert not any(secret in text for secret in PERSONAL)
    assert "91234567" not in text  # the folio stays out of repr


def test_wrapped_name_indian_grouping_and_four_decimals() -> None:
    row = buy(APR, 1_23_45_678_90, 12_34_567_8901)
    found = read(scheme(row, wrap_name=True, unit_places=4)).schemes[0]

    assert found.name == NAME
    assert found.flows[0].amount_minor == 1_23_45_678_90
    assert found.flows[0].units_micro == 1_234_567_890_100


def test_a_table_goes_on_over_the_page_break() -> None:
    rows = tuple(buy(date(2025, month, 5), 10_000, 10_000) for month in range(4, 13))
    found = read(scheme(*rows), rows_per_page=4).schemes[0]

    assert len(found.flows) == 9
    assert found.closing_micro == 90_000_000


def test_folios_and_fund_houses_are_kept_apart() -> None:
    statement = read(
        scheme(buy(APR, 100_000, 100_000)),
        scheme(buy(MAY, 200_000, 200_000), folio="55500011"),
        scheme(buy(JUN, 300_000, 300_000), isin=ISIN_B, amc="Other Mutual Fund", code="P8ZZ"),
    )

    assert [(s.isin, s.folio, s.closing_micro) for s in statement.schemes] == [
        (ISIN_A, "91234567/89", 100_000_000),
        (ISIN_A, "55500011", 200_000_000),
        (ISIN_B, "91234567/89", 300_000_000),
    ]


@pytest.mark.parametrize(
    ("text", "units", "kind"),
    [
        ("Purchase - Systematic (SIP)", 100_000, "BUY"),
        ("SIP Purchase 3/12", 100_000, "BUY"),
        ("Switch-In - From Sample Liquid Fund", 100_000, "BUY"),
        ("Switch Over In", 100_000, "BUY"),
        ("Redemption", -100_000, "SELL"),
        ("Switch-Out - To Sample Purchase Fund", -100_000, "SELL"),
        ("SWP - Systematic Withdrawal", -100_000, "SELL"),
        ("IDCW Reinvestment @ Rs. 0.50 per unit", 100_000, "DIVIDEND_REINVEST"),
    ],
)
def test_line_types(text: str, units: int, kind: str) -> None:
    opening = 200_000 if units < 0 else 0
    amount = -100_000 if units < 0 else 100_000

    assert flows(Row(APR, text, amount, units), opening=opening) == [(APR, kind, 100_000, 100_000_000)]


def test_dividend_payout_carries_no_units() -> None:
    assert flows(Row(APR, "IDCW Payout @ Rs.1.50 per unit", 5_000), opening=100_000) == [
        (APR, "DIVIDEND_PAYOUT", 5_000, 0)
    ]


def test_lines_without_money_are_ignored() -> None:
    assert flows(Row(APR, "*** Address Updated from KRA Data ***"), buy(MAY, 100_000, 100_000)) == [
        (MAY, "BUY", 100_000, 100_000_000)
    ]


def test_stamp_duty_raises_what_the_purchase_cost() -> None:
    rows = (buy(APR, 499_975, 100_000), stamp(APR, 25), buy(APR, 99_995, 20_000), stamp(APR, 5))

    assert [flow[2] for flow in flows(*rows)] == [500_000, 100_000]


def test_stt_and_tds_lower_what_the_sale_returned() -> None:
    rows = (
        Row(APR, "Redemption", -100_000, -100_000),
        Row(APR, "*** STT Paid ***", 10),
        Row(APR, "*** TDS on above ***", 1_000),
        Row(MAY, "IDCW Payout", 5_000),
        Row(MAY, "*** TDS on above ***", 500),
    )

    assert [(f[1], f[2]) for f in flows(*rows, opening=200_000)] == [
        ("SELL", 98_990),
        ("DIVIDEND_PAYOUT", 4_500),
    ]


@pytest.mark.parametrize("text", ["*** Stamp Duty ***", "*** STT Paid ***", "*** TDS on above ***"])
def test_a_charge_with_nothing_to_belong_to_refuses_the_file(text: str) -> None:
    message = refused_scheme(buy(APR, 100_000, 100_000), Row(MAY, text, 5))

    assert message.startswith("CAS_CHARGE_UNMATCHED: ")
    assert NAME in message and "02-05-2025" in message


@pytest.mark.parametrize(
    "text", ["Purchase - Reversal", "SIP Purchase - Rejected", "Purchase - Systematic (SIP)"]
)
def test_a_reversed_purchase_cancels_it_and_its_stamp_duty(text: str) -> None:
    rows = (
        buy(APR, 100_000, 100_000),
        buy(MAY, 499_975, 40_000),
        stamp(MAY, 25),
        Row(JUN, text, -499_975, -40_000),
    )
    found = read(scheme(*rows)).schemes[0]

    assert [(f.flow_date, f.kind, f.amount_minor) for f in found.flows] == [(APR, "BUY", 100_000)]
    assert [(f.flow_date, f.amount_minor) for f in found.reversed_flows] == [(MAY, 500_000)]


def test_the_reversal_word_on_a_wrapped_line_is_seen() -> None:
    rows = (buy(APR, 100_000, 100_000), Row(MAY, "SIP Purchase", -100_000, -100_000, wrapped="*** Rejected"))

    assert flows(*rows) == []


def test_a_reversal_without_its_purchase_refuses_the_file() -> None:
    message = refused_scheme(Row(MAY, "Purchase - Reversal", -100_000, -100_000), opening=200_000)

    assert message.startswith("CAS_REVERSAL_UNMATCHED: ")
    assert NAME in message and "02-05-2025" in message


@pytest.mark.parametrize(
    "row",
    [
        Row(APR, "Lateral Shift In", 100_000, 100_000),
        Row(APR, "Segregated portfolio units", 100_000, 100_000),
        Row(APR, "Mystery charge", 500),
        Row(APR, "Redemption", 100_000, 100_000),
    ],
)
def test_an_unknown_line_refuses_the_file(row: Row) -> None:
    message = refused_scheme(row)

    assert message.startswith("CAS_UNKNOWN_LINE: ")
    assert NAME in message and "01-04-2025" in message


def test_a_row_that_does_not_add_up_refuses_the_file() -> None:
    message = refused_scheme(Row(APR, "Purchase", 100_000, 100_000, balance=100_001))

    assert message.startswith("CAS_DOES_NOT_ADD_UP: ")
    assert NAME in message and "01-04-2025" in message


def test_a_wrong_closing_balance_refuses_the_file() -> None:
    message = refused_scheme(buy(APR, 100_000, 100_000), closing=100_001)

    assert message.startswith("CAS_DOES_NOT_ADD_UP: ")
    assert "31-03-2026" in message


def test_market_value_may_differ_only_by_printed_rounding() -> None:
    # 100 units x 11.0000 is 1,100.00; half a NAV step and one paisa allow 1 paisa, not 2.
    row = buy(APR, 100_000, 100_000)

    assert read(scheme(row, value_minor=110_001)).schemes
    assert refused_scheme(row, value_minor=110_002).startswith("CAS_DOES_NOT_ADD_UP: ")


def test_the_same_scheme_and_folio_twice_is_refused() -> None:
    one = scheme(buy(APR, 100_000, 100_000))

    assert refusal(make_cas_pdf(Cas((one, one)))).startswith("CAS_REPEATED_SCHEME: ")


def test_a_scheme_without_isin_is_read_so_that_it_can_be_skipped() -> None:
    found = read(scheme(buy(APR, 100_000, 100_000), isin=None)).schemes[0]

    assert (found.name, found.isin) == (NAME, None)


def test_a_sold_out_scheme_is_read() -> None:
    rows = (buy(APR, 100_000, 100_000), Row(MAY, "Redemption", -120_000, -100_000))

    assert read(scheme(*rows, cost_minor=0)).schemes[0].closing_micro == 0


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (make_text_pdf("Consolidated Account Summary", "As on 31-Mar-2026", "Folio No Market Value"),
         "CAS_SUMMARY_ONLY"),
        (make_text_pdf("NSDL Consolidated Account Statement", "National Securities Depository Limited"),
         "CAS_DEMAT_NOT_SUPPORTED"),
        (make_text_pdf("Central Depository Services (India) Limited", "Consolidated Account Statement"),
         "CAS_DEMAT_NOT_SUPPORTED"),
        (make_text_pdf("Electricity bill for March", "Amount due 1,200.00"), "CAS_NOT_A_CAS"),
        (make_scan_pdf(), "CAS_SCANNED"),
    ],
)  # fmt: skip
def test_other_files_are_refused(content: bytes, code: str) -> None:
    assert refusal(content).startswith(f"{code}: ")


def test_a_row_outside_any_scheme_is_refused() -> None:
    content = make_text_pdf(
        "Consolidated Account Statement",
        "01-Apr-2025 To 31-Mar-2026",
        "Opening Unit Balance: 0.000",
    )

    assert refusal(content).startswith("CAS_UNREADABLE_LAYOUT: ")


def test_a_fund_name_keeps_hyphenated_wrapped_words() -> None:
    name = "Sample Tax ELSS-Saver Fund - Growth"

    wrapped = replace(scheme(buy(APR, 100_000, 100_000)), name=name, wrap_name=True)

    assert read(wrapped).schemes[0].name == name


# 100 units at 11.0000 is 1,100.00.
PRICE = 110_000


@pytest.mark.parametrize("amount", [1_100_000, 11_000])
def test_an_amount_off_by_a_factor_of_ten_refuses_the_file(amount: int) -> None:
    message = refused_scheme(Row(APR, "Purchase", amount, 100_000, price=PRICE))

    assert message.startswith("CAS_DOES_NOT_ADD_UP: ")
    assert NAME in message and "01-04-2025" in message


def test_swapped_amount_and_price_values_refuse_the_file() -> None:
    message = refused_scheme(Row(APR, "Purchase", 1_100, 100_000, price=11_000_000))

    assert message.startswith("CAS_DOES_NOT_ADD_UP: ")


def test_swapped_columns_as_printed_refuse_the_file() -> None:
    content = make_text_pdf(
        "Consolidated Account Statement",
        "01-Apr-2025 To 31-Mar-2026",
        "Folio No: 91234567 / 89",
        "128ZZDG-Sample Fund - ISIN: " + ISIN_A + " Registrar : CAMS",
        "Opening Unit Balance: 0.000",
        "01-Apr-2025 Purchase 11.0000 100.000 1,100.00 100.000",
        "Closing Unit Balance: 100.000 NAV on 31-Mar-2026: INR 11.0000 Total Cost Value: 1,100.00 "
        "Market Value on 31-Mar-2026: INR 1,100.00",
    )

    assert refusal(content).startswith("CAS_")


@pytest.mark.parametrize("price", [0, -PRICE])
def test_a_price_of_zero_or_less_refuses_the_file(price: int) -> None:
    message = refused_scheme(Row(APR, "Purchase", 100, 100_000, price=price))

    assert message.startswith("CAS_DOES_NOT_ADD_UP: ")


def test_loads_within_the_limit_pass() -> None:
    rows = (
        Row(APR, "Purchase", 112_475, 100_000, price=PRICE),  # 2.25% entry load
        Row(MAY, "Redemption", -108_900, -100_000, price=PRICE),  # 1% exit load
    )

    assert [flow[2] for flow in flows(*rows)] == [112_475, 108_900]


def test_a_tiny_line_passes() -> None:
    assert flows(Row(APR, "Purchase", 1, 1, price=PRICE)) == [(APR, "BUY", 1, 1_000)]


def test_a_reversal_line_passes_the_price_check() -> None:
    rows = (
        Row(APR, "Purchase", 112_475, 100_000, price=PRICE),
        Row(MAY, "Purchase - Reversal", -112_475, -100_000, price=PRICE),
    )

    assert flows(*rows) == []
