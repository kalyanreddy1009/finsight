"""State Bank of India savings statement."""

from app.ingestion.parsers.header import Column
from app.ingestion.parsers.layout import COMMON_FOOTERS, BankLayout, account_pattern, pattern
from app.ingestion.parsers.pdf_table import BankPdfParser

_DATE = r"(\d{1,2} [A-Za-z]{3} \d{4})"

SBI_LAYOUT = BankLayout(
    institution="State Bank of India",
    bank_name="State Bank of India",
    ifsc_prefix="SBIN0",
    columns=(
        Column("date", "Txn Date"),
        Column("other", "Value Date"),
        Column("desc", "Description"),
        Column("other", "Ref No./Cheque No."),
        Column("debit", "Debit"),
        Column("credit", "Credit"),
        Column("balance", "Balance"),
    ),
    date_format="%d %b %Y",
    account_pattern=account_pattern("account number"),
    period_patterns=(pattern(rf"start date *: *{_DATE}"), pattern(rf"end date *: *{_DATE}")),
    period_date_format="%d %b %Y",
    opening_pattern=pattern(r"balance as on [^:\n]{0,40}: *(.+)"),
    footer_patterns=COMMON_FOOTERS,
)


class SbiPdfParser(BankPdfParser):
    name = "sbi_pdf"
    layout = SBI_LAYOUT
