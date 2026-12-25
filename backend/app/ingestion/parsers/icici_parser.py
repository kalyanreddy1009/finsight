"""ICICI Bank savings statement: newest first, two-line header on page 1 only."""

from app.ingestion.parsers.header import Column
from app.ingestion.parsers.layout import COMMON_FOOTERS, BankLayout, account_pattern, pattern
from app.ingestion.parsers.pdf_table import BankPdfParser

_DATE = r"(\d{2}/\d{2}/\d{4})"

ICICI_LAYOUT = BankLayout(
    institution="ICICI Bank",
    bank_name="ICICI Bank",
    ifsc_prefix="ICIC0",
    columns=(
        Column("other", "S No."),
        Column("other", "Value Date"),
        Column("date", "Transaction Date"),
        Column("other", "Cheque Number"),
        Column("desc", "Transaction Remarks"),
        Column("debit", "Withdrawal Amount (INR )"),
        Column("credit", "Deposit Amount (INR )"),
        Column("balance", "Balance (INR )"),
    ),
    date_format="%d/%m/%Y",
    account_pattern=account_pattern("account number"),
    period_patterns=(pattern(rf"for the period *{_DATE} *to *{_DATE}"),),
    period_date_format="%d/%m/%Y",
    newest_first=True,
    header_repeated=False,
    footer_patterns=COMMON_FOOTERS,
)


class IciciPdfParser(BankPdfParser):
    name = "icici_pdf"
    layout = ICICI_LAYOUT
