"""CSV rendering of the itemised financial-year tax report.

Amounts are integer paise, rendered with ``format_minor`` (no floats). Text cells that a spreadsheet
could run as a formula get a leading single quote. The output starts with a UTF-8 byte order mark so
Excel reads the rupee sign and non-ASCII merchant names correctly.
"""

import csv
import io
from typing import Any

from app.core.money import format_minor

UTF8_BOM = "\ufeff"
HEADER = ("Section", "Date", "Merchant", "Description", "Amount (INR)")
SECTION_TOTAL_LABEL = "Section total"
GRAND_TOTAL_LABEL = "Grand total"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
FORMULA_GUARD = "'"
CENTURY_DIGITS = 100


def fy_label(year: int) -> str:
    """FY label for the year the financial year starts in: 2025 becomes "FY2025-26", 2099 "FY2099-00"."""
    return f"FY{year}-{(year + 1) % CENTURY_DIGITS:02d}"


def guard_formula(text: str) -> str:
    """Prefix a single quote when a spreadsheet would read the text as a formula."""
    return f"{FORMULA_GUARD}{text}" if text.startswith(FORMULA_PREFIXES) else text


def _item_row(section: str, item: dict[str, Any]) -> list[str]:
    return [
        guard_formula(section),
        guard_formula(item["date"]),
        guard_formula(item["merchant"] or ""),
        guard_formula(item["description"]),
        format_minor(item["amount_minor"]),
    ]


def build_rows(sections: list[dict[str, Any]]) -> list[list[str]]:
    """Item rows for every section, then one total row per section, then the grand total."""
    rows = [_item_row(section["tax_section"], item) for section in sections for item in section["items"]]
    rows += [
        [
            guard_formula(section["tax_section"]),
            "",
            "",
            SECTION_TOTAL_LABEL,
            format_minor(section["total_minor"]),
        ]
        for section in sections
    ]
    grand_total = sum(section["total_minor"] for section in sections)
    rows.append([GRAND_TOTAL_LABEL, "", "", "", format_minor(grand_total)])
    return rows


def render_csv(sections: list[dict[str, Any]]) -> str:
    """The full CSV document, BOM included, with the header row first."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    writer.writerows(build_rows(sections))
    return UTF8_BOM + buffer.getvalue()
