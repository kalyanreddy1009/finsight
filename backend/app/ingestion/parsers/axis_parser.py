"""Axis Bank savings statement: opening, total and closing rows inside the table."""

from app.ingestion.parsers.header import Column
from app.ingestion.parsers.layout import COMMON_FOOTERS, BankLayout, account_pattern, pattern
from app.ingestion.parsers.pdf_table import BankPdfParser

_DATE = r"(\d{2}-\d{2}-\d{4})"

AXIS_LAYOUT = BankLayout(
    institution="Axis Bank",
    bank_name="AXIS BANK",
    ifsc_prefix="UTIB0",
    columns=(
        Column("date", "Tran Date"),
        Column("other", "Chq No"),
        Column("desc", "Particulars"),
        Column("debit", "Debit"),
        Column("credit", "Credit"),
        Column("balance", "Balance"),
        Column("other", "Init. Br"),
    ),
    date_format="%d-%m-%Y",
    account_pattern=account_pattern("statement of account no"),
    period_patterns=(pattern(rf"from *: *{_DATE} *to *: *{_DATE}"),),
    period_date_format="%d-%m-%Y",
    footer_patterns=COMMON_FOOTERS,
    opening_row="OPENING BALANCE",
    totals_row="TRANSACTION TOTAL",
    closing_row="CLOSING BALANCE",
)


class AxisPdfParser(BankPdfParser):
    name = "axis_pdf"
    layout = AXIS_LAYOUT
