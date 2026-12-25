"""HDFC Bank savings statement: centred narration header and a summary block after the rows."""

from app.ingestion.parsers.header import Column
from app.ingestion.parsers.layout import COMMON_FOOTERS, BankLayout, account_pattern, pattern
from app.ingestion.parsers.pdf_table import BankPdfParser

_DATE = r"(\d{2}/\d{2}/\d{4})"

HDFC_LAYOUT = BankLayout(
    institution="HDFC Bank",
    bank_name="HDFC BANK",
    ifsc_prefix="HDFC0",
    columns=(
        Column("date", "Date"),
        Column("desc", "Narration"),
        Column("other", "Chq./Ref.No."),
        Column("other", "Value Dt"),
        Column("debit", "Withdrawal Amt."),
        Column("credit", "Deposit Amt."),
        Column("balance", "Closing Balance"),
    ),
    date_format="%d/%m/%y",
    account_pattern=account_pattern("account no"),
    period_patterns=(pattern(rf"statement from *: *{_DATE} *to *: *{_DATE}"),),
    period_date_format="%d/%m/%Y",
    centred_description=True,
    footer_patterns=(*COMMON_FOOTERS, pattern(r"^hdfc bank limited"), pattern(r"^\*closing balance")),
    summary_marker=pattern(r"statement\s*summary\s*:?\s*-?"),
)


class HdfcPdfParser(BankPdfParser):
    name = "hdfc_pdf"
    layout = HDFC_LAYOUT
