"""Draws synthetic detailed CAMS/KFintech CAS PDFs.

The layout is the one documented in app/ingestion/cas/__init__.py. It comes from the known format, not
from a real file. Every name, folio, PAN, address and ISIN here is made up.
"""

from dataclasses import dataclass
from datetime import date

import fitz

INVESTOR = "ASHA TESTPERSON"
PAN = "AAAPZ0000Z"
EMAIL = "asha.testperson@example.invalid"
PHONE = "9000000000"
ADDRESS = "14 MOCK STREET, SAMPLE NAGAR, TESTPUR 400001"
NOMINEE = "RAVI TESTNOMINEE"
PERSONAL = ("TESTPERSON", "AAAPZ0000Z", "example.invalid", "9000000000", "MOCK STREET", "TESTNOMINEE")

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DESC_X = 85
_RIGHT = (365, 430, 490, 560)  # amount, units, NAV, unit balance
_SIZE = 7
_STEP = 11
_BREAK_Y = 780


def isin(stem: str) -> str:
    """The stem (11 characters) with its ISO 6166 check digit."""
    for check in "0123456789":
        digits = "".join(str(int(char, 36)) for char in stem + check)
        total = 0
        for position, char in enumerate(reversed(digits)):
            doubled = int(char) * (2 if position % 2 else 1)
            total += doubled // 10 + doubled % 10
        if total % 10 == 0:
            return stem + check
    raise ValueError(stem)


ISIN_A = isin("INF000ZZ001")
ISIN_B = isin("INF000ZZ002")


def day(value: date) -> str:
    return f"{value.day:02d}-{_MONTHS[value.month - 1]}-{value.year}"


def indian(value: int, places: int) -> str:
    """A scaled integer with Indian digit grouping; negatives in brackets."""
    whole, fraction = divmod(abs(value), 10**places)
    text = str(whole)
    head, tail = text[:-3], text[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*groups, tail]) + (f".{fraction:0{places}d}" if places else "")
    return f"({text})" if value < 0 else text


@dataclass(frozen=True)
class Row:
    """units is in 10^-unit_places units; 0 units means an amount-only line."""

    on: date
    text: str
    amount_minor: int | None = None
    units: int = 0
    wrapped: str = ""  # second line of the description
    balance: int | None = None  # overrides the computed running balance
    price: int | None = None  # 4 decimals; otherwise amount / units


def buy(on: date, amount_minor: int, units: int, text: str = "Purchase") -> Row:
    return Row(on, text, amount_minor, units)


def stamp(on: date, amount_minor: int) -> Row:
    return Row(on, "*** Stamp Duty ***", amount_minor)


@dataclass(frozen=True)
class Scheme:
    name: str
    isin: str | None = ISIN_A
    folio: str = "91234567 / 89"
    rows: tuple[Row, ...] = ()
    nav: int = 110_000  # 4 decimals
    nav_date: date = date(2026, 3, 31)
    cost_minor: int = 100_000
    opening: int = 0
    unit_places: int = 3
    value_minor: int | None = None  # overrides units x NAV
    closing: int | None = None
    amc: str = "Sample Mutual Fund"
    code: str = "128ZZDG"
    wrap_name: bool = False


@dataclass(frozen=True)
class Cas:
    schemes: tuple[Scheme, ...]
    start: date = date(2025, 4, 1)
    end: date = date(2026, 3, 31)
    title: str = "Consolidated Account Statement"
    password: str | None = None
    rows_per_page: int | None = None


class _Sheet:
    def __init__(self, cas: Cas) -> None:
        self.cas = cas
        self.doc = fitz.open()
        self.page: fitz.Page
        self.y = 0.0
        self.new_page()

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=595, height=842)
        self.y = 40
        self.line(self.cas.title)
        self.line(f"{day(self.cas.start)} To {day(self.cas.end)}")
        self.line("Date        Transaction        Amount (INR)    Units    NAV (INR)    Unit Balance")

    def put(self, x: float, text: str) -> None:
        self.page.insert_text((x, self.y), text, fontname="helv", fontsize=_SIZE)

    def right(self, edge: float, text: str) -> None:
        self.put(edge - fitz.get_text_length(text, "helv", _SIZE), text)

    def advance(self) -> None:
        self.y += _STEP
        if self.y > _BREAK_Y:
            self.new_page()

    def line(self, text: str, x: float = 30) -> None:
        self.put(x, text)
        self.y += _STEP


def _header(sheet: _Sheet, scheme: Scheme) -> None:
    sheet.line(scheme.amc)
    sheet.line(f"Folio No: {scheme.folio}    PAN: {PAN}    KYC: OK  PAN: OK")
    sheet.line(INVESTOR)
    tail = "(Advisor: DIRECT)  Registrar : CAMS"
    stated = f" - ISIN: {scheme.isin}" if scheme.isin else ""
    if scheme.wrap_name:
        words = scheme.name.split()
        sheet.line(f"{scheme.code}-{' '.join(words[:2])}")
        sheet.line(f"{' '.join(words[2:])}{stated}{tail}")
    else:
        sheet.line(f"{scheme.code}-{scheme.name}{stated}{tail}")
    sheet.line(f"Nominee 1: {NOMINEE}")


def _price(scheme: Scheme, row: Row) -> int:
    if row.price is not None:
        return row.price
    if row.amount_minor is None:
        return scheme.nav
    scaled = abs(row.amount_minor) * 10 ** (scheme.unit_places + 4 - 2)
    return (scaled + abs(row.units) // 2) // abs(row.units)


def _row(sheet: _Sheet, scheme: Scheme, row: Row, balance: int) -> None:
    sheet.put(30, day(row.on))
    sheet.put(_DESC_X, row.text)
    cells = []
    if row.amount_minor is not None:
        cells.append(indian(row.amount_minor, 2))
    if row.units:
        shown = balance if row.balance is None else row.balance
        cells += [indian(row.units, scheme.unit_places), indian(_price(scheme, row), 4)]
        cells.append(indian(shown, scheme.unit_places))
    for edge, cell in zip(_RIGHT, cells, strict=False):
        sheet.right(edge, cell)
    sheet.advance()
    if row.wrapped:
        sheet.put(_DESC_X, row.wrapped)
        sheet.advance()


def _scheme(sheet: _Sheet, scheme: Scheme) -> None:
    _header(sheet, scheme)
    sheet.line(f"Opening Unit Balance: {indian(scheme.opening, scheme.unit_places)}")
    balance = scheme.opening
    for index, row in enumerate(scheme.rows):
        if sheet.cas.rows_per_page and index and index % sheet.cas.rows_per_page == 0:
            sheet.line("Page 1 of 9")
            sheet.new_page()
        balance += row.units
        _row(sheet, scheme, row, balance)
    closing = balance if scheme.closing is None else scheme.closing
    scale = 10 ** (scheme.unit_places + 4 - 2)
    value = scheme.value_minor
    if value is None:
        value = (closing * scheme.nav + scale // 2) // scale
    sheet.line(
        f"Closing Unit Balance: {indian(closing, scheme.unit_places)}  NAV on {day(scheme.nav_date)}: "
        f"INR {indian(scheme.nav, 4)}  Total Cost Value: {indian(scheme.cost_minor, 2)}  "
        f"Market Value on {day(scheme.nav_date)}: INR {indian(value, 2)}"
    )


def make_cas_pdf(cas: Cas) -> bytes:
    sheet = _Sheet(cas)
    sheet.line(f"Email Id: {EMAIL}")
    sheet.line(INVESTOR)
    sheet.line(ADDRESS)
    sheet.line(f"Mobile: {PHONE}")
    for scheme in cas.schemes:
        _scheme(sheet, scheme)
    options = {}
    if cas.password:
        options = {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": cas.password, "owner_pw": "owner-x"}
    return sheet.doc.tobytes(**options)


def make_text_pdf(*lines: str) -> bytes:
    with fitz.open() as doc:
        page = doc.new_page()
        for number, text in enumerate(lines):
            page.insert_text((30, 40 + number * _STEP), text, fontsize=_SIZE)
        return doc.tobytes()


def make_scan_pdf() -> bytes:
    with fitz.open() as doc:
        page = doc.new_page()
        pixels = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 60, 80), False)
        pixels.clear_with(200)
        page.insert_image(page.rect, pixmap=pixels)
        return doc.tobytes()
