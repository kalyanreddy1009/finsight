"""Parser tests over small PDFs built here from docs/STATEMENT_LAYOUTS.md."""

import time
from datetime import date

import fitz
import pytest

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.parsers.axis_parser import AXIS_LAYOUT
from app.ingestion.parsers.hdfc_parser import HDFC_LAYOUT
from app.ingestion.parsers.icici_parser import ICICI_LAYOUT
from app.ingestion.parsers.sbi_parser import SBI_LAYOUT
from app.ingestion.pipeline import ingest_statement
from tests.ingestion_fakes import InMemoryDocumentStore, make_account, verify_layout

FONT_SIZE = 8
HEADER_SIZE = 7
L, R = "left", "right"

# (header lines, left edge, right edge, alignment)
COLUMNS = {
    "sbi": [
        (("Txn Date",), 30, 80, L),
        (("Value Date",), 85, 135, L),
        (("Description",), 140, 280, L),
        (("Ref No./Cheque No.",), 285, 365, L),
        (("Debit",), 370, 430, R),
        (("Credit",), 435, 495, R),
        (("Balance",), 500, 565, R),
    ],
    "hdfc": [
        (("Date",), 30, 70, L),
        (("Narration",), 75, 240, L),
        (("Chq./Ref.No.",), 245, 325, L),
        (("Value Dt",), 330, 370, L),
        (("Withdrawal Amt.",), 375, 440, R),
        (("Deposit Amt.",), 445, 505, R),
        (("Closing Balance",), 510, 575, R),
    ],
    "icici": [
        (("S No.",), 25, 50, L),
        (("Value Date",), 55, 110, L),
        (("Transaction", "Date"), 115, 170, L),
        (("Cheque Number",), 175, 225, L),
        (("Transaction Remarks",), 230, 365, L),
        (("Withdrawal Amount", "(INR )"), 370, 430, R),
        (("Deposit Amount", "(INR )"), 435, 495, R),
        (("Balance (INR )",), 500, 570, R),
    ],
    "axis": [
        (("Tran Date",), 30, 85, L),
        (("Chq No",), 90, 130, L),
        (("Particulars",), 135, 330, L),
        (("Debit",), 335, 400, R),
        (("Credit",), 405, 470, R),
        (("Balance",), 475, 540, R),
        (("Init. Br",), 545, 575, L),
    ],
}
PREAMBLE = {
    "sbi": [
        "State Bank of India",
        "IFSC : SBIN0001234",
        "Asha Rao, 4 Lake Road",
        "Account Number : 00000012345678901",
        "Start Date : 1 Jan 2026",
        "End Date : 31 Jan 2026",
        "Balance as on 1 Jan 2026 : 10,000.00",
    ],
    "hdfc": [
        "HDFC BANK",
        "IFSC : HDFC0001234",
        "Account No : 50100012345678",
        "Statement From : 01/01/2026 To : 31/01/2026",
    ],
    "icici": [
        "ICICI Bank",
        "IFSC : ICIC0000012",
        "Account Number : 001201512345",
        "Statement of Transactions in Savings Account for the period 01/01/2026 to 31/01/2026",
    ],
    "axis": [
        "AXIS BANK",
        "IFSC : UTIB0000123",
        "Statement of Account No : 912010012345678",
        "for the period (From : 01-01-2026 To : 31-01-2026)",
    ],
}
LAST4 = {"sbi": "8901", "hdfc": "5678", "icici": "2345", "axis": "5678"}


def _put(page, x: float, y: float, text: str, align: str = L, size: int = FONT_SIZE) -> None:
    if align == R:
        x -= fitz.get_text_length(text, fontsize=size)
    page.insert_text((x, y), text, fontsize=size)


def _header(page, columns, y: float) -> float:
    for lines, left, right, align in columns:
        for offset, text in enumerate(lines):
            if lines[0] == "Narration":
                left_edge = (left + right - fitz.get_text_length(text, fontsize=HEADER_SIZE)) / 2
                _put(page, left_edge, y, text, size=HEADER_SIZE)
            else:
                _put(page, right if align == R else left, y + 10 * offset, text, align, HEADER_SIZE)
    return y + 10 * max(len(column[0]) for column in columns)


def build_pdf(bank: str, *pages: list, preamble=None, columns=None, header_every_page=None) -> bytes:
    """A body line is a list of cells, or a tuple (x, text) of free text."""
    columns = columns or COLUMNS[bank]
    repeat = bank != "icici" if header_every_page is None else header_every_page
    doc = fitz.open()
    for number, body in enumerate(pages, start=1):
        page = doc.new_page(width=595, height=842)
        y = 40.0
        if number == 1:
            for text in preamble or PREAMBLE[bank]:
                _put(page, 30, y, text)
                y += 14
            y += 10
        if number == 1 or repeat:
            y = _header(page, columns, y) + 6
        for line in body:
            if isinstance(line, tuple):
                _put(page, line[0], y, line[1])
            else:
                for text, (_, left, right, align) in zip(line, columns, strict=True):
                    if text:
                        _put(page, right if align == R else left, y, text, align)
            y += 12
        _put(page, 30, 800, f"Page {number} of {len(pages)}")
        _put(page, 30, 815, "This is a computer generated statement and needs no signature 1 2 3")
    content = doc.tobytes()
    doc.close()
    return content


def row(bank: str, day: int, text: str, debit: str = "", credit: str = "", balance: str = "") -> list:
    stamp = date(2026, 1, day)
    if bank == "sbi":
        written = f"{day} Jan 2026"
        return [written, written, text, "REF123", debit, credit, balance]
    if bank == "hdfc":
        written = stamp.strftime("%d/%m/%y")
        return [written, text, "000123", written, debit, credit, balance]
    if bank == "icici":
        written = stamp.strftime("%d/%m/%Y")
        return ["1", written, written, "", text, debit or "0.00", credit or "0.00", balance]
    return [stamp.strftime("%d-%m-%Y"), "", text, debit, credit, balance, "001"]


def cont(bank: str, text: str) -> list:
    index = {"sbi": 2, "hdfc": 1, "icici": 4, "axis": 2}[bank]
    cells = [""] * len(COLUMNS[bank])
    cells[index] = text
    return cells


def special(label: str, debit: str = "", credit: str = "", balance: str = "") -> list:
    return ["", "", label, debit, credit, balance, ""]


def standard_rows(bank: str) -> list:
    """Oldest first: +20,000.00, -500.00, -1,000.00 from an opening of 10,000.00."""
    return [
        row(bank, 5, "NEFT salary", credit="20,000.00", balance="30,000.00"),
        row(bank, 9, "UPI grocer", debit="500.00", balance="29,500.00"),
        row(bank, 12, "ATM cash", debit="1,000.00", balance="28,500.00"),
    ]


def summary(opening: str = "10,000.00", closing: str = "28,500.00") -> list:
    return [
        (30, "STATEMENT SUMMARY :-"),
        (30, "Opening Balance Dr Count Cr Count Debits Credits Closing Bal"),
        (30, f"{opening} 2 1 1,500.00 20,000.00 {closing}"),
    ]


def closing_block(bank: str, rows: list) -> tuple[list, list]:
    """The lines before and after the rows that HDFC and Axis always print, with correct totals."""
    data = [cells for cells in rows if isinstance(cells, list) and cells[0]]
    if bank not in ("hdfc", "axis"):
        return [], []
    debit_at, balance_at = (4, 6) if bank == "hdfc" else (3, 5)
    debits = [_paise(cells[debit_at]) for cells in data if _paise(cells[debit_at])]
    credits = [_paise(cells[debit_at + 1]) for cells in data if _paise(cells[debit_at + 1])]
    closing = data[-1][balance_at]
    totals = _rupees(sum(debits)), _rupees(sum(credits))
    if bank == "axis":
        head = [special("OPENING BALANCE", balance="10,000.00")]
        return head, [special("TRANSACTION TOTAL", *totals), special("CLOSING BALANCE", balance=closing)]
    values = f"10,000.00 {len(debits)} {len(credits)} {totals[0]} {totals[1]} {closing}"
    return [], [*summary()[:2], (30, values)]


def _paise(cell: str) -> int:
    return 0 if cell in ("", "-") else int(cell.replace(",", "").replace(".", ""))


def _rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def closed(bank: str, rows: list) -> list:
    head, tail = closing_block(bank, rows)
    return [*head, *rows, *tail]


def standard_body(bank: str) -> list:
    rows = standard_rows(bank)
    if bank == "icici":
        return rows[::-1]
    if bank == "hdfc":
        return rows + summary()
    if bank == "axis":
        return [
            special("OPENING BALANCE", balance="10,000.00"),
            *rows,
            special("TRANSACTION TOTAL", "1,500.00", "20,000.00"),
            special("CLOSING BALANCE", balance="28,500.00"),
        ]
    return rows


def parser_for(content: bytes):
    return next(p for p in BANK_PDF_PARSERS if p.can_parse(content, "s.pdf"))


def parse(content: bytes) -> ParsedStatement:
    return parser_for(content).parse(content, "s.pdf")


def refused(content: bytes) -> str:
    with pytest.raises(StatementParseError) as caught:
        parse(content)
    return str(caught.value)


def amounts(statement: ParsedStatement) -> list[tuple[int, int, int | None]]:
    return [(r.debit_minor, r.credit_minor, r.stated_running_balance_minor) for r in statement.rows]


EXPECTED = [(0, 2_000_000, 3_000_000), (50_000, 0, 2_950_000), (100_000, 0, 2_850_000)]
BANKS = ["sbi", "hdfc", "icici", "axis"]


@pytest.mark.parametrize("bank", BANKS)
def test_reads_a_whole_statement(bank):
    content = build_pdf(bank, standard_body(bank))

    statement = parse(content)

    assert statement.parser_name == f"{bank}_pdf"
    assert statement.parser_version == "1"
    assert amounts(statement) == EXPECTED
    assert [r.row_index for r in statement.rows] == [0, 1, 2]
    assert [r.page_number for r in statement.rows] == [1, 1, 1]
    assert [r.tx_date.day for r in statement.rows] == [5, 9, 12]
    assert [r.raw_description for r in statement.rows] == ["NEFT salary", "UPI grocer", "ATM cash"]
    assert statement.opening_balance_minor == 1_000_000
    assert statement.closing_balance_minor == 2_850_000
    assert statement.statement_start_date == date(2026, 1, 1)
    assert statement.statement_end_date == date(2026, 1, 31)
    assert statement.account_number_masked == f"XXXX{LAST4[bank]}"
    assert statement.institution


@pytest.mark.parametrize("bank", BANKS)
def test_fingerprint_depends_on_layout_not_rows(bank):
    base = parse(build_pdf(bank, standard_body(bank))).layout_fingerprint
    other_rows = build_pdf(bank, closed(bank, [row(bank, 7, "x", debit="1.00", balance="9.00")]))
    moved = [(lines, left - 12, right - 12, align) for lines, left, right, align in COLUMNS[bank][-2:]]
    shifted = build_pdf(bank, standard_body(bank), columns=COLUMNS[bank][:-2] + moved)

    assert parse(other_rows).layout_fingerprint == base
    assert parse(shifted).layout_fingerprint != base


@pytest.mark.parametrize("bank", ["sbi", "axis"])
def test_swapped_debit_and_credit_columns_are_read_by_header(bank):
    columns = list(COLUMNS[bank])
    debit = 4 if bank == "sbi" else 3
    first, second = columns[debit], columns[debit + 1]
    columns[debit] = (second[0], *first[1:])
    columns[debit + 1] = (first[0], *second[1:])
    body = [row(bank, 5, "shop", balance="9,000.00")]
    body[0][debit + 1] = "1,000.00"

    statement = parse(build_pdf(bank, closed(bank, body), columns=columns))

    assert amounts(statement) == [(100_000, 0, 900_000)]


@pytest.mark.parametrize("bank", BANKS)
def test_description_naming_another_bank_with_amounts_and_dates(bank):
    text = "HDFC AXIS 5,000.00 05/01/26"
    body = [row(bank, 5, text, debit="1.00", balance="9.00")]

    content = build_pdf(bank, closed(bank, body))

    assert [p.name for p in BANK_PDF_PARSERS[:-1] if p.can_parse(content, "s.pdf")] == [f"{bank}_pdf"]
    assert parse(content).rows[0].raw_description == text
    assert amounts(parse(content)) == [(100, 0, 900)]


@pytest.mark.parametrize("bank", BANKS)
def test_wide_amounts_stay_in_their_column(bank):
    body = [row(bank, 5, "big", credit="12,34,56,789.00", balance="12,34,56,789.00")]

    statement = parse(build_pdf(bank, closed(bank, body)))

    assert amounts(statement) == [(0, 12_345_678_900, 12_345_678_900)]


@pytest.mark.parametrize("bank", BANKS)
def test_description_wraps_over_a_page_break(bank):
    rows = standard_rows(bank)
    if bank == "icici":
        rows = rows[::-1]
    head, tail = closing_block(bank, rows)
    first = [*head, rows[0], rows[1], cont(bank, "first wrap")]
    second = [cont(bank, "second wrap"), rows[2], *tail]

    statement = parse(build_pdf(bank, first, second))

    wrapped = [r for r in statement.rows if "wrap" in r.raw_description]
    assert [r.raw_description for r in wrapped] == ["UPI grocer first wrap second wrap"]
    assert sorted(r.page_number for r in statement.rows) == [1, 1, 2]


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize("balance", ["1,250.00Dr", "1,250.00 Dr", "-1,250.00"])
def test_overdrawn_balance_is_negative(bank, balance):
    body = [row(bank, 5, "fee", debit="1,250.00", balance=balance)]

    assert amounts(parse(build_pdf(bank, closed(bank, body)))) == [(125_000, 0, -125_000)]


def test_cr_balance_and_dash_in_unused_cell():
    body = [row("sbi", 5, "x", debit="-", credit="10.00", balance="10.00 Cr")]

    assert amounts(parse(build_pdf("sbi", body))) == [(0, 1_000, 1_000)]


@pytest.mark.parametrize(
    ("debit", "credit", "balance", "code"),
    [
        ("10.00", "10.00", "5.00", "PDF_BAD_ROW_AMOUNT"),
        ("", "", "5.00", "PDF_BAD_ROW_AMOUNT"),
        ("0.00", "-", "5.00", "PDF_BAD_ROW_AMOUNT"),
        ("10.00", "", "", "PDF_MISSING_BALANCE"),
        ("10", "", "5.00", "PDF_BAD_AMOUNT"),
        ("10.5", "", "5.00", "PDF_BAD_AMOUNT"),
        ("N/A", "", "5.00", "PDF_BAD_AMOUNT"),
        ("-10.00", "", "5.00", "PDF_BAD_AMOUNT"),
        ("2,00,00,00,00,00,000.00", "", "5.00", "PDF_BAD_AMOUNT"),
        ("10.00", "", "-5.00 Dr", "PDF_BAD_AMOUNT"),
    ],
)
def test_refuses_bad_amount_cells(debit, credit, balance, code):
    body = [row("sbi", 5, "x", debit=debit, credit=credit, balance=balance)]

    assert refused(build_pdf("sbi", body)).startswith(code)


@pytest.mark.parametrize(
    ("x", "text"),
    [(340, "1,000.00"), (415, "1,00,00,00,00,00,000.00")],  # over no header; over two headers
)
def test_amount_outside_or_between_headers_is_ambiguous(x, text):
    cells = row("sbi", 5, "x", balance="5.00")
    cells[3] = ""
    doc = fitz.open(stream=build_pdf("sbi", [cells]), filetype="pdf")
    baseline = next(w[3] for w in doc[0].get_text("words") if w[4] == "x") - 2
    doc[0].insert_text((x, baseline), text, fontsize=FONT_SIZE)

    message = refused(doc.tobytes())

    assert message.startswith("PDF_AMBIGUOUS_COLUMN: page 1 row 1")


@pytest.mark.parametrize("bank", BANKS)
def test_amounts_without_a_date_are_never_skipped(bank):
    orphan = cont(bank, "mystery")
    orphan[-2 if bank != "axis" else -3] = "99.00"

    content = build_pdf(bank, [row(bank, 5, "x", debit="1.00", balance="9.00"), orphan])

    assert refused(content).startswith("PDF_BAD_ROW:")


def test_invalid_date_on_a_row_is_refused():
    body = [["31/02/26", "x", "", "", "1.00", "", "9.00"]]

    assert refused(build_pdf("hdfc", body)).startswith("PDF_BAD_ROW:")


@pytest.mark.parametrize("bank", ["sbi", "hdfc", "axis"])
def test_page_without_header_is_refused_where_the_layout_repeats_it(bank):
    body = [row(bank, 5, "x", debit="1.00", balance="9.00")]

    content = build_pdf(bank, body, body, header_every_page=False)

    assert refused(content).startswith("PDF_MISSING_HEADER")


def test_missing_pages_are_refused():
    doc = fitz.open(stream=build_pdf("sbi", standard_rows("sbi"), standard_rows("sbi")), filetype="pdf")
    doc.delete_page(1)

    assert refused(doc.tobytes()).startswith("PDF_INCOMPLETE")


def test_hdfc_summary_balances_are_taken_even_when_rows_disagree():
    content = build_pdf("hdfc", standard_rows("hdfc") + summary("1.00", "2.00"))

    statement = parse(content)

    assert (statement.opening_balance_minor, statement.closing_balance_minor) == (100, 200)


def test_hdfc_summary_on_its_own_page():
    statement = parse(build_pdf("hdfc", standard_rows("hdfc"), summary()))

    assert len(statement.rows) == 3
    assert statement.closing_balance_minor == 2_850_000


def test_hdfc_broken_summary_is_refused():
    content = build_pdf("hdfc", standard_rows("hdfc") + summary()[:2])

    assert refused(content).startswith("PDF_BAD_SUMMARY")


def test_hdfc_row_after_the_summary_is_refused():
    content = build_pdf("hdfc", standard_rows("hdfc") + summary() + standard_rows("hdfc")[:1])

    assert refused(content).startswith("PDF_BAD_ROW:")


@pytest.mark.parametrize(
    "extra",
    [
        special("OPENING BALANCE", debit="1.00", balance="5.00"),
        special("CLOSING BALANCE"),
        special("SUB TOTAL", "1.00", "2.00"),
    ],
)
def test_axis_malformed_or_unknown_special_rows_are_refused(extra):
    content = build_pdf("axis", [extra, *standard_rows("axis")])

    assert refused(content).startswith("PDF_BAD_ROW:")


@pytest.mark.parametrize("balances", [("9.00", "7.00"), ("7.00", "9.00")])
def test_icici_single_day_order_follows_the_balance_chain(balances):
    newest_first = balances == ("7.00", "9.00")
    body = [
        row("icici", 5, "a", debit="2.00" if newest_first else "1.00", balance=balances[0]),
        row("icici", 5, "b", debit="1.00" if newest_first else "2.00", balance=balances[1]),
    ]

    statement = parse(build_pdf("icici", body))

    assert [r.stated_running_balance_minor for r in statement.rows] == [900, 700]


def test_single_day_order_keeps_documented_order_when_no_chain_adds_up():
    body = [row("icici", 5, t, debit="1.00", balance="50.00") for t in ("newer", "older")]

    statement = parse(build_pdf("icici", body))

    assert [r.raw_description for r in statement.rows] == ["older", "newer"]


def test_without_printed_period_and_balances_they_come_from_rows():
    preamble = PREAMBLE["sbi"][:4]

    statement = parse(build_pdf("sbi", standard_rows("sbi"), preamble=preamble))

    assert (statement.statement_start_date, statement.statement_end_date) == (
        date(2026, 1, 5),
        date(2026, 1, 12),
    )
    assert statement.opening_balance_minor == 1_000_000


def test_row_outside_printed_period_is_refused():
    preamble = [line.replace("31 Jan", "10 Jan") for line in PREAMBLE["sbi"]]

    content = build_pdf("sbi", standard_rows("sbi"), preamble=preamble)

    assert refused(content).startswith("PDF_DATE_OUTSIDE_PERIOD")


def test_masked_account_number_keeps_last_four():
    preamble = [*PREAMBLE["hdfc"][:2], "Account No : XXXXXXXX9999"]

    statement = parse(build_pdf("hdfc", closed("hdfc", standard_rows("hdfc")), preamble=preamble))

    assert statement.account_number_masked == "XXXX9999"


def test_no_rows():
    assert refused(build_pdf("sbi", [])).startswith("PDF_NO_ROWS")


def test_row_limit(monkeypatch):
    monkeypatch.setattr("app.ingestion.parsers.row_reader.MAX_DATA_ROWS", 2)

    assert refused(build_pdf("sbi", standard_rows("sbi"))).startswith("PDF_TOO_MANY_ROWS")


def test_encrypted_and_garbage_and_unknown_files_get_their_own_code():
    doc = fitz.open(stream=build_pdf("sbi", standard_rows("sbi")), filetype="pdf")
    locked = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="o")
    unknown = build_pdf("sbi", standard_rows("sbi"), preamble=["Some Other Cooperative Society"])

    assert [p.name for p in BANK_PDF_PARSERS] == [
        "sbi_pdf",
        "hdfc_pdf",
        "icici_pdf",
        "axis_pdf",
        "pdf_unknown",
    ]
    assert refused(locked).startswith("PDF_PASSWORD_REQUIRED")
    assert refused(b"%PDF-1.7\ngarbage").startswith("PDF_UNREADABLE")
    assert refused(unknown).startswith("PDF_UNKNOWN_LAYOUT")
    assert not any(p.can_parse(b"Date,Description", "s.csv") for p in BANK_PDF_PARSERS)


@pytest.mark.parametrize("bank", BANKS)
def test_ingest_reconciles_with_zero_mismatches(bank, conn):
    result = ingest_statement(
        conn,
        account_id=make_account(conn),
        filename="s.pdf",
        content=build_pdf(bank, standard_body(bank)),
        statement_kind="BANK_PDF",
        parsers=BANK_PDF_PARSERS,
        document_store=InMemoryDocumentStore(),
        verify_layout=verify_layout,
    )

    assert (result.row_count, result.mismatch_count, result.reconciliation_diff_minor) == (3, 0, 0)


@pytest.mark.parametrize("bank", BANKS)
def test_footer_text_close_under_the_table_is_not_stitched(bank):
    legal = (30, "HDFC BANK LIMITED - contents of this statement are taken as correct unless reported " * 2)
    body = closed(bank, [row(bank, 5, "x", debit="1.00", balance="9.00")])

    statement = parse(build_pdf(bank, [*body, (30, "Registered office, Mumbai"), legal]))

    assert [r.raw_description for r in statement.rows] == ["x"]


def test_row_between_a_summary_marker_and_its_labels_is_refused():
    body = [*standard_rows("hdfc")[:2], summary()[0], standard_rows("hdfc")[2], *summary()[1:]]

    assert refused(build_pdf("hdfc", body)).startswith("PDF_BAD_SUMMARY")


@pytest.mark.parametrize("number", ["5010-0012-3456-78", "501000 12345678-01"])
def test_account_number_in_an_unknown_shape_is_dropped_not_truncated(number):
    preamble = [*PREAMBLE["hdfc"][:2], f"Account No : {number}"]

    statement = parse(build_pdf("hdfc", closed("hdfc", standard_rows("hdfc")), preamble=preamble))

    assert statement.account_number_masked is None


def test_rows_on_a_headerless_summary_page_are_refused():
    first = build_pdf("hdfc", standard_rows("hdfc"), [], header_every_page=False)
    doc = fitz.open(stream=first, filetype="pdf")
    for offset, (_, text) in enumerate(summary()):
        doc[1].insert_text((30, 100 + 12 * offset), text, fontsize=FONT_SIZE)
    doc[1].insert_text((30, 60), "13/01/26", fontsize=FONT_SIZE)
    doc[1].insert_text((380, 60), "1.00", fontsize=FONT_SIZE)

    assert refused(doc.tobytes()).startswith("PDF_BAD_ROW:")


@pytest.mark.parametrize(
    "stray",
    [
        (30, "Closing Balance : 50,000.00"),
        (30, "Closing Balance : Rs.50,000.00"),
        (400, "5,000"),
        (30, "13 Jan 2026"),
        (30, "This is a computer generated statement 9.00"),
    ],
)
@pytest.mark.parametrize("gap", [0, 8])  # directly under the row, and well below the table
def test_stray_money_dates_and_figures_below_the_table_are_refused(stray, gap):
    body = [row("sbi", 5, "x", debit="1.00", balance="9.00"), *[(30, "")] * gap, stray]

    # Directly under the row, a date or a figure is read as a row or a cell and gets that code.
    assert refused(build_pdf("sbi", body)).startswith("PDF_BAD_")


def test_money_on_a_headerless_page_is_refused():
    body = [row("sbi", 5, "x", debit="1.00", balance="9.00")]
    doc = fitz.open(stream=build_pdf("sbi", body, [], header_every_page=False), filetype="pdf")
    doc[1].insert_text((140, 100), "Late fee 500.00", fontsize=FONT_SIZE)

    assert refused(doc.tobytes()).startswith("PDF_BAD_ROW:")


def test_summary_title_with_extra_spacing_is_still_read():
    block = summary("1.00", "2.00")
    block[0] = (30, "STATEMENT  SUMMARY : -")

    statement = parse(build_pdf("hdfc", standard_rows("hdfc") + block))

    assert (statement.opening_balance_minor, statement.closing_balance_minor) == (100, 200)


def test_hdfc_without_its_summary_is_incomplete():
    assert refused(build_pdf("hdfc", standard_rows("hdfc"))).startswith("PDF_INCOMPLETE")


@pytest.mark.parametrize("missing", ["OPENING BALANCE", "TRANSACTION TOTAL", "CLOSING BALANCE"])
def test_axis_without_one_of_its_closing_rows_is_incomplete(missing):
    body = [line for line in standard_body("axis") if line[2] != missing]

    assert refused(build_pdf("axis", body)).startswith("PDF_INCOMPLETE")


@pytest.mark.parametrize(
    "values",
    [
        "3 1 1,500.00 20,000.00",
        "2 2 1,500.00 20,000.00",
        "2 1 1,500.01 20,000.00",
        "2 1 1,500.00 20,000.01",
    ],
)
def test_hdfc_totals_that_differ_from_the_rows_are_refused(values):
    block = [*summary()[:2], (30, f"10,000.00 {values} 28,500.00")]

    message = refused(build_pdf("hdfc", standard_rows("hdfc") + block))

    assert message.startswith("PDF_TOTALS_MISMATCH")
    assert "500" not in message


@pytest.mark.parametrize("totals", [("1,500.01", "20,000.00"), ("1,500.00", "20,000.01")])
def test_axis_totals_that_differ_from_the_rows_are_refused(totals):
    body = standard_body("axis")
    body[-2] = special("TRANSACTION TOTAL", *totals)

    message = refused(build_pdf("axis", body))

    assert message.startswith("PDF_TOTALS_MISMATCH")
    assert "500" not in message


@pytest.mark.parametrize(
    "line",
    ["Ref " * 4000, "Txn Date Value Debit Credit Balance Ref " * 286],
    ids=["x4000", "label-fragments"],
)
def test_a_very_long_line_is_refused_quickly(line):
    doc = fitz.open()
    page = doc.new_page(width=100_000, height=842)
    page.insert_text((30, 100), line, fontsize=FONT_SIZE)
    content = doc.tobytes()
    started = time.perf_counter()

    assert refused(content).startswith("PDF_UNKNOWN_LAYOUT")
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "layout",
    [SBI_LAYOUT, HDFC_LAYOUT, ICICI_LAYOUT, AXIS_LAYOUT],
    ids=BANKS,
)
def test_header_area_patterns_stay_fast_on_repeated_input(layout):
    patterns = [layout.account_pattern, *layout.period_patterns, layout.opening_pattern]
    prefixes = [
        "balance as on ",
        "account number : 1 ",
        "account no : 1 ",
        "statement of account no : 1 ",
        "start date : 1 ",
        "end date : ",
        "statement from : 01/01/2026 to : ",
        "for the period 01/01/2026 to ",
        "from : ",
    ]
    for compiled in filter(None, patterns):
        for prefix in prefixes:
            text = prefix * 8000 + "-"
            started = time.perf_counter()
            compiled.search(text)
            assert time.perf_counter() - started < 1, (compiled.pattern, prefix)


@pytest.mark.parametrize("counter", ["9" * 5000 + " of 1", "1 of " + "9" * 5000, "12345 of 1"])
def test_an_absurd_page_counter_is_incomplete(counter):
    body = closed("sbi", [row("sbi", 5, "x", debit="1.00", balance="9.00")])
    doc = fitz.open(stream=build_pdf("sbi", body), filetype="pdf")
    doc[0].insert_text((30, 700), f"Page {counter}", fontsize=0.05)

    assert refused(doc.tobytes()).startswith("PDF_INCOMPLETE")
