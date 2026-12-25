"""Draws synthetic bank statement PDFs for the statement parser regression corpus.

The layouts follow docs/STATEMENT_LAYOUTS.md. Every name, number and address drawn here is made up.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta

import fitz

FONT = "helv"
PAGE_WIDTH = 595
PAGE_HEIGHT = 842
BODY_SIZE = 7
HEADER_SIZE = 6.5
INFO_SIZE = 9
HEADING_SIZE = 12
LINE_STEP = 9
HEADER_STEP = 8
ROW_GAP = 3
MARGIN_X = 30
INFO_TOP = 40
INFO_STEP = 13
TOP_Y = 40
BREAK_Y = 760
FOOTER_TOP = 792
FOOTER_STEP = 11
SAMPLE_SPAN_DAYS = 28
POS_AMOUNTS = (50_000, 12_550, 99_900)
AXIS_BRANCH = "PUN"
ADDRESS = "14 MOCK STREET, SAMPLE NAGAR, TESTPUR 400001"
LEGAL_TEXT = "This is a computer generated statement. All names and numbers are synthetic."
NEGATIVE_STYLES = ("Dr", " Dr", "-")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class TxRow:
    tx_date: date
    description: str
    debit_minor: int = 0
    credit_minor: int = 0
    reference: str = ""


@dataclass(frozen=True)
class StatementSpec:
    bank: str  # "SBI" | "HDFC" | "ICICI" | "AXIS"
    rows: tuple[TxRow, ...]  # oldest first
    opening_minor: int
    start: date
    end: date
    account_number: str = "001201512345"
    holder: str = "ASHA TEST"
    password: str | None = None
    swap_debit_credit: bool = False  # prints the two amount columns in the other order, headers included
    closing_override_minor: int | None = None
    skip_row: int | None = None  # 0-based row left out of the table; printed balances still include it
    negative_style: str = "Dr"  # "Dr", " Dr" or "-"


@dataclass(frozen=True)
class _Column:
    key: str
    left: float
    right: float
    align: str  # "left", "right" or "center" for the body cells
    header: tuple[str, ...]
    header_align: str = ""  # empty means the same as align


@dataclass(frozen=True)
class _Bank:
    key: str
    heading: str
    ifsc_prefix: str
    columns: tuple[_Column, ...]
    repeat_header: bool
    reverse_rows: bool
    blank: str  # text for an unused debit or credit cell
    date_fmt: Callable[[date], str]
    period: Callable[[StatementSpec], tuple[str, ...]]
    footer_extra: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Text:
    x: float
    y: float
    text: str
    size: float


def _sbi_date(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _hdfc_date(day: date) -> str:
    return f"{day.day:02d}/{day.month:02d}/{day.year % 100:02d}"


def _slash4(day: date) -> str:
    return f"{day.day:02d}/{day.month:02d}/{day.year}"


def _dash4(day: date) -> str:
    return f"{day.day:02d}-{day.month:02d}-{day.year}"


def _sbi_period(spec: StatementSpec) -> tuple[str, ...]:
    return (
        f"Account Number : {spec.account_number}",
        f"Start Date : {_sbi_date(spec.start)}",
        f"End Date : {_sbi_date(spec.end)}",
        f"Balance as on {_sbi_date(spec.start)} : {format_inr(spec.opening_minor)}",
    )


def _hdfc_period(spec: StatementSpec) -> tuple[str, ...]:
    return (
        f"Account No : {spec.account_number}",
        f"Statement From : {_slash4(spec.start)} To : {_slash4(spec.end)}",
    )


def _icici_period(spec: StatementSpec) -> tuple[str, ...]:
    return (
        f"Account Number : {spec.account_number}",
        f"Statement of Transactions in Savings Account for the period "
        f"{_slash4(spec.start)} to {_slash4(spec.end)}",
    )


def _axis_period(spec: StatementSpec) -> tuple[str, ...]:
    return (
        f"Statement of Account No : {spec.account_number}",
        f"for the period (From : {_dash4(spec.start)} To : {_dash4(spec.end)})",
    )


SBI_COLUMNS = (
    _Column("date", 30, 80, "left", ("Txn Date",)),
    _Column("value_date", 85, 135, "left", ("Value Date",)),
    _Column("description", 140, 280, "left", ("Description",)),
    _Column("reference", 285, 365, "left", ("Ref No./Cheque No.",)),
    _Column("debit", 370, 430, "right", ("Debit",)),
    _Column("credit", 435, 495, "right", ("Credit",)),
    _Column("balance", 500, 565, "right", ("Balance",)),
)
HDFC_COLUMNS = (
    _Column("date", 30, 70, "left", ("Date",)),
    _Column("description", 75, 240, "left", ("Narration",), header_align="center"),
    _Column("reference", 245, 325, "left", ("Chq./Ref.No.",)),
    _Column("value_date", 330, 370, "left", ("Value Dt",)),
    _Column("debit", 375, 440, "right", ("Withdrawal Amt.",)),
    _Column("credit", 445, 505, "right", ("Deposit Amt.",)),
    _Column("balance", 510, 575, "right", ("Closing Balance",)),
)
ICICI_COLUMNS = (
    _Column("sno", 25, 50, "left", ("S No.",)),
    _Column("value_date", 55, 110, "left", ("Value Date",)),
    _Column("date", 115, 170, "left", ("Transaction Date",)),
    _Column("reference", 175, 225, "left", ("Cheque Number",)),
    _Column("description", 230, 365, "left", ("Transaction Remarks",)),
    _Column("debit", 370, 430, "right", ("Withdrawal Amount", "(INR )")),
    _Column("credit", 435, 495, "right", ("Deposit Amount", "(INR )")),
    _Column("balance", 500, 570, "right", ("Balance", "(INR )")),
)
AXIS_COLUMNS = (
    _Column("date", 30, 85, "left", ("Tran Date",)),
    _Column("reference", 90, 130, "left", ("Chq No",)),
    _Column("description", 135, 330, "left", ("Particulars",)),
    _Column("debit", 335, 400, "right", ("Debit",)),
    _Column("credit", 405, 470, "right", ("Credit",)),
    _Column("balance", 475, 540, "right", ("Balance",)),
    _Column("init_br", 545, 575, "left", ("Init. Br",)),
)

_BANKS: dict[str, _Bank] = {
    "SBI": _Bank(
        key="SBI",
        heading="State Bank of India",
        ifsc_prefix="SBIN0",
        columns=SBI_COLUMNS,
        repeat_header=True,
        reverse_rows=False,
        blank="",
        date_fmt=_sbi_date,
        period=_sbi_period,
    ),
    "HDFC": _Bank(
        key="HDFC",
        heading="HDFC BANK",
        ifsc_prefix="HDFC0",
        columns=HDFC_COLUMNS,
        repeat_header=True,
        reverse_rows=False,
        blank="",
        date_fmt=_hdfc_date,
        period=_hdfc_period,
        footer_extra=("HDFC BANK LIMITED", "*Closing balance includes funds earmarked for hold"),
    ),
    "ICICI": _Bank(
        key="ICICI",
        heading="ICICI Bank",
        ifsc_prefix="ICIC0",
        columns=ICICI_COLUMNS,
        repeat_header=False,
        reverse_rows=True,
        blank="0.00",
        date_fmt=_slash4,
        period=_icici_period,
    ),
    "AXIS": _Bank(
        key="AXIS",
        heading="AXIS BANK",
        ifsc_prefix="UTIB0",
        columns=AXIS_COLUMNS,
        repeat_header=True,
        reverse_rows=False,
        blank="-",
        date_fmt=_dash4,
        period=_axis_period,
    ),
}


def format_inr(minor: int) -> str:
    """Formats paise with Indian digit grouping and two decimals, using integer arithmetic only."""
    sign = "-" if minor < 0 else ""
    rupees, paise = divmod(abs(minor), 100)
    digits = str(rupees)
    rest, last_three = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return f"{sign}{','.join([*groups, last_three])}.{paise:02d}"


def balances(spec: StatementSpec) -> list[int]:
    """Running balance after each row, oldest first, counting every row including a skipped one."""
    running = spec.opening_minor
    result: list[int] = []
    for row in spec.rows:
        running += row.credit_minor - row.debit_minor
        result.append(running)
    return result


def sample_rows(count: int, start: date, seed: int = 1) -> tuple[TxRow, ...]:
    """Deterministic rows, oldest first, spread over 28 days from start."""
    rng = random.Random(seed)
    offsets = sorted(rng.randint(0, SAMPLE_SPAN_DAYS) for _ in range(count))
    rows: list[TxRow] = []
    for offset in offsets:
        description = _description(rng)
        amount = rng.randint(100, 15_000_000)
        is_debit = rng.random() < 0.5
        rows.append(
            TxRow(
                tx_date=start + timedelta(days=offset),
                description=description,
                debit_minor=amount if is_debit else 0,
                credit_minor=0 if is_debit else amount,
                reference=str(rng.randint(100_000, 999_999)),
            )
        )
    return tuple(rows)


def _description(rng: random.Random) -> str:
    utr = str(rng.randint(10**11, 10**12 - 1))
    kind = rng.randrange(5)
    if kind == 0:
        return f"UPI/DR/{utr}/ZOMATO/YESB0000001/zomato@yesbank"
    if kind == 1:
        return "NEFT CR-ICIC0000007-ASHA TEST-SALARY"
    if kind == 2:
        return f"POS {format_inr(rng.choice(POS_AMOUNTS))} FUEL STATION"
    if kind == 3:
        return f"ATM WDL {rng.randint(1, 9):02d}/01/2026 MAIN BRANCH"
    return f"UPI/CR/{utr}/TEST PAYEE/ABCD0000002/payee.test@examplebank"


def make_statement_pdf(spec: StatementSpec) -> bytes:
    """Draws the statement for spec and returns the PDF bytes."""
    _validate(spec)
    bank = _BANKS[spec.bank]
    pages = _build_pages(spec)
    doc = fitz.open()
    try:
        for number, texts in enumerate(pages, start=1):
            page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            shape = page.new_shape()
            for text in [*texts, *_footer_texts(bank, number, len(pages))]:
                shape.insert_text(fitz.Point(text.x, text.y), text.text, fontname=FONT, fontsize=text.size)
            shape.commit()
        if spec.password is None:
            return doc.tobytes()
        return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=spec.password, user_pw=spec.password)
    finally:
        doc.close()


def _validate(spec: StatementSpec) -> None:
    if spec.bank not in _BANKS:
        raise ValueError(f"unknown bank: {spec.bank}")
    if spec.negative_style not in NEGATIVE_STYLES:
        raise ValueError(f"unknown negative style: {spec.negative_style!r}")
    for index, row in enumerate(spec.rows):
        if row.debit_minor < 0 or row.credit_minor < 0:
            raise ValueError(f"row {index} has a negative amount")
        if (row.debit_minor > 0) == (row.credit_minor > 0):
            raise ValueError(f"row {index} needs exactly one of debit or credit")
    if spec.skip_row is not None and not 0 <= spec.skip_row < len(spec.rows):
        raise ValueError(f"skip_row {spec.skip_row} is out of range")


def _build_pages(spec: StatementSpec) -> list[list[_Text]]:
    bank = _BANKS[spec.bank]
    columns = _apply_swap(bank.columns) if spec.swap_debit_credit else bank.columns
    pager = _Pager(bank, columns)
    pager.start((bank.heading, f"IFSC : {bank.ifsc_prefix}001234", spec.holder, ADDRESS, *bank.period(spec)))
    running = balances(spec)
    if bank.key == "AXIS":
        opening = _balance_text(spec.opening_minor, spec.negative_style)
        pager.row({"description": "OPENING BALANCE", "balance": opening})
    order = [index for index in range(len(spec.rows)) if index != spec.skip_row]
    if bank.reverse_rows:
        order.reverse()
    for number, index in enumerate(order, start=1):
        pager.row(_row_values(bank, spec, index, number, running[index]))
    _closing_block(pager, bank, spec, running)
    return pager.pages


def _closing_block(pager: "_Pager", bank: _Bank, spec: StatementSpec, running: list[int]) -> None:
    closing = spec.closing_override_minor
    if closing is None:
        closing = running[-1] if running else spec.opening_minor
    if bank.key == "AXIS":
        debits = sum(row.debit_minor for row in spec.rows)
        credits = sum(row.credit_minor for row in spec.rows)
        pager.row(
            {"description": "TRANSACTION TOTAL", "debit": format_inr(debits), "credit": format_inr(credits)}
        )
        pager.row({"description": "CLOSING BALANCE", "balance": _balance_text(closing, spec.negative_style)})
    if bank.key == "HDFC":
        debit_count = sum(1 for row in spec.rows if row.debit_minor)
        credit_count = sum(1 for row in spec.rows if row.credit_minor)
        debits = sum(row.debit_minor for row in spec.rows)
        credits = sum(row.credit_minor for row in spec.rows)
        pager.text_line("STATEMENT SUMMARY :-")
        pager.text_line("Opening Balance Dr Count Cr Count Debits Credits Closing Bal")
        pager.text_line(
            f"{format_inr(spec.opening_minor)} {debit_count} {credit_count} {format_inr(debits)} "
            f"{format_inr(credits)} {format_inr(closing)}"
        )


def _row_values(bank: _Bank, spec: StatementSpec, index: int, number: int, balance: int) -> dict[str, str]:
    row = spec.rows[index]
    return {
        "sno": str(number),
        "date": bank.date_fmt(row.tx_date),
        "value_date": bank.date_fmt(row.tx_date),
        "description": row.description,
        "reference": row.reference,
        "debit": format_inr(row.debit_minor) if row.debit_minor else bank.blank,
        "credit": format_inr(row.credit_minor) if row.credit_minor else bank.blank,
        "balance": _balance_text(balance, spec.negative_style),
        "init_br": AXIS_BRANCH,
    }


def _balance_text(balance: int, style: str) -> str:
    if balance >= 0 or style == "-":
        return format_inr(balance)
    return f"{format_inr(-balance)}{style}"


def _apply_swap(columns: tuple[_Column, ...]) -> tuple[_Column, ...]:
    debit = next(col for col in columns if col.key == "debit")
    credit = next(col for col in columns if col.key == "credit")
    swapped: list[_Column] = []
    for col in columns:
        if col is debit:
            swapped.append(replace(col, key="credit", header=credit.header))
        elif col is credit:
            swapped.append(replace(col, key="debit", header=debit.header))
        else:
            swapped.append(col)
    return tuple(swapped)


def _footer_texts(bank: _Bank, number: int, total: int) -> list[_Text]:
    lines = [f"Page {number} of {total}", LEGAL_TEXT, *bank.footer_extra]
    return [
        _Text(MARGIN_X, FOOTER_TOP + index * FOOTER_STEP, line, BODY_SIZE) for index, line in enumerate(lines)
    ]


def _fits(text: str, width: float) -> bool:
    return fitz.get_text_length(text, fontname=FONT, fontsize=BODY_SIZE) <= width


def _break_word(word: str, width: float) -> list[str]:
    pieces: list[str] = []
    chunk = ""
    for char in word:
        if chunk and not _fits(chunk + char, width):
            pieces.append(chunk)
            chunk = char
        else:
            chunk += char
    pieces.append(chunk)
    return pieces


def _wrap(text: str, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if _fits(candidate, width):
            current = candidate
            continue
        if current:
            lines.append(current)
        *full, current = _break_word(word, width)
        lines.extend(full)
    if current:
        lines.append(current)
    return lines or [""]


class _Pager:
    """Lays out text on A4 pages; each page is a list of _Text items, footers are added later."""

    def __init__(self, bank: _Bank, columns: tuple[_Column, ...]) -> None:
        self.bank = bank
        self.columns = columns
        self.pages: list[list[_Text]] = [[]]
        self.y = TOP_Y

    def start(self, intro: tuple[str, ...]) -> None:
        for index, text in enumerate(intro):
            size = HEADING_SIZE if index == 0 else INFO_SIZE
            self.pages[-1].append(_Text(MARGIN_X, INFO_TOP + index * INFO_STEP, text, size))
        self.y = INFO_TOP + len(intro) * INFO_STEP + 5
        self.header()

    def header(self) -> None:
        depth = max(len(col.header) for col in self.columns)
        for col in self.columns:
            for line_no, text in enumerate(col.header):
                y = self.y + line_no * HEADER_STEP
                self._place(col, text, HEADER_SIZE, y, col.header_align or col.align)
        self.y += depth * HEADER_STEP + ROW_GAP

    def row(self, values: dict[str, str]) -> None:
        width = self._column("description").right - self._column("description").left
        for line_no, line in enumerate(_wrap(values["description"], width)):
            self._ensure_room()
            cells = {**(values if line_no == 0 else {}), "description": line}
            for col in self.columns:
                if col.key in cells:
                    self._place(col, cells[col.key], BODY_SIZE, self.y, col.align)
            self.y += LINE_STEP
        self.y += ROW_GAP

    def text_line(self, text: str) -> None:
        self._ensure_room()
        self.pages[-1].append(_Text(MARGIN_X, self.y, text, BODY_SIZE))
        self.y += LINE_STEP

    def _ensure_room(self) -> None:
        if self.y < BREAK_Y:
            return
        self.pages.append([])
        self.y = TOP_Y
        if self.bank.repeat_header:
            self.header()

    def _column(self, key: str) -> _Column:
        return next(col for col in self.columns if col.key == key)

    def _place(self, col: _Column, text: str, size: float, y: float, align: str) -> None:
        width = fitz.get_text_length(text, fontname=FONT, fontsize=size)
        span = col.right - col.left
        if width > span:
            raise ValueError(f"'{text}' does not fit column '{col.key}'")
        if align == "right":
            x = col.right - width
        elif align == "center":
            x = col.left + (span - width) / 2
        else:
            x = col.left
        self.pages[-1].append(_Text(x, y, text, size))
