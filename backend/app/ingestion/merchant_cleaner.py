"""Merchant descriptor keys: strip payment-processor, channel, store and legal-entity noise.

Pure logic: no database access. ``descriptor_key`` is deterministic and bounded in cost.
"""

import re
from difflib import SequenceMatcher

MAX_KEY_LENGTH = 120
# Hostile or oversized narrations are cut before processing; the key is still deterministic.
MAX_INPUT_CHARS = 512
MAX_DIGITS_IN_TOKEN = 2  # tokens with 3+ digits are store, reference or card numbers

# Processor brand names that prefix a merchant as "PAYU*SWIGGY". Bare "PAYTM" is a brand, so only
# the prefix form is stripped for these.
_PROCESSOR_PREFIX = re.compile(r"\b(?:PAYTM|PTM)\*")
_NOISE_PHRASES = re.compile(r"\bNEW DELHI\b")
_NON_ALNUM = re.compile(r"[^A-Z0-9]+")
_NOISE_TOKENS = frozenset(
    {
        # payment processors and bank channels
        "PAYU", "PYU", "RAZ", "RAZORPAY", "RZP", "CCAVENUE", "BILLDESK", "BBPS", "CASHFREE", "JUSPAY",
        "UPI", "POS", "ECOM", "ECOMM", "VPS", "IMPS", "NEFT", "MPS", "SI", "AUTOPAY", "NACH", "ACH",
        # country codes
        "IN", "IND", "INDIA",
        # cities
        "MUMBAI", "BANGALORE", "BENGALURU", "BLR", "DELHI", "GURGAON", "GURUGRAM", "NOIDA",
        "HYDERABAD", "CHENNAI", "PUNE", "KOLKATA", "AHMEDABAD", "JAIPUR",
        # legal suffixes (TECHNOLOGIES is kept: it distinguishes legal names)
        "PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "INC", "CO",
    }
)  # fmt: skip


def _keep(token: str) -> bool:
    if token in _NOISE_TOKENS:
        return False
    return sum(ch.isdigit() for ch in token) <= MAX_DIGITS_IN_TOKEN


def _bounded(key: str) -> str:
    if len(key) <= MAX_KEY_LENGTH:
        return key
    cut = key[:MAX_KEY_LENGTH]
    return cut.rsplit(" ", 1)[0] if " " in cut else cut


def descriptor_key(text: str) -> str:
    """Normalised merchant key for a bank narration or description; "" when nothing remains."""
    if not text:
        return ""
    upper = text[:MAX_INPUT_CHARS].upper()
    upper = _PROCESSOR_PREFIX.sub(" ", upper)
    upper = _NOISE_PHRASES.sub(" ", upper.replace("'", ""))
    tokens = [token for token in _NON_ALNUM.split(upper) if token and _keep(token)]
    return _bounded(" ".join(tokens))


def key_similarity(first: str, second: str, minimum: float = 0.0) -> float:
    """Similarity ratio in [0, 1] between two descriptor keys (difflib, stdlib only).

    Returns 0.0 without the full comparison when the cheap upper bounds already rule out ``minimum``.
    """
    matcher = SequenceMatcher(None, first, second)
    if matcher.real_quick_ratio() < minimum or matcher.quick_ratio() < minimum:
        return 0.0
    return matcher.ratio()
