"""PDF statement parsers. Order matters: the catch-all for unrecognised PDFs comes last."""

from app.ingestion.base_parser import StatementParser
from app.ingestion.parsers.axis_parser import AxisPdfParser
from app.ingestion.parsers.hdfc_parser import HdfcPdfParser
from app.ingestion.parsers.icici_parser import IciciPdfParser
from app.ingestion.parsers.pdf_table import UnrecognisedPdfParser
from app.ingestion.parsers.sbi_parser import SbiPdfParser

BANK_PDF_PARSERS: tuple[StatementParser, ...] = (
    SbiPdfParser(),
    HdfcPdfParser(),
    IciciPdfParser(),
    AxisPdfParser(),
    UnrecognisedPdfParser(),
)

__all__ = ["BANK_PDF_PARSERS"]
