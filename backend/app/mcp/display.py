"""Ready-to-quote rupee strings beside each exact paise amount in MCP results.

A key ending in ``_minor`` with an integer value gets a sibling ``<base>_rupees`` string in Indian
grouping, for example 12345678 paise becomes "₹1,23,456.78". Integer arithmetic only. Inputs are never
changed, and a key that already exists is never overwritten.
"""

from typing import Any

PAISE_PER_RUPEE = 100
MINOR_SUFFIX = "_minor"
RUPEES_SUFFIX = "_rupees"
RUPEE_SYMBOL = "₹"
THOUSANDS_GROUP = 3
LAKH_GROUP = 2


def _indian_grouping(digits: str) -> str:
    """Groups of three from the right, then groups of two: 12345678 becomes 1,23,45,678."""
    if len(digits) <= THOUSANDS_GROUP:
        return digits
    head, tail = digits[:-THOUSANDS_GROUP], digits[-THOUSANDS_GROUP:]
    groups: list[str] = []
    while len(head) > LAKH_GROUP:
        groups.append(head[-LAKH_GROUP:])
        head = head[:-LAKH_GROUP]
    if head:
        groups.append(head)
    return ",".join([*reversed(groups), tail])


def format_rupees(paise: int) -> str:
    """Rupee string for an exact paise amount, for example -208000 becomes "-₹2,080.00"."""
    sign = "-" if paise < 0 else ""
    rupees, paisa = divmod(abs(paise), PAISE_PER_RUPEE)
    return f"{sign}{RUPEE_SYMBOL}{_indian_grouping(str(rupees))}.{paisa:02d}"


def _is_minor_amount(key: str, value: Any) -> bool:
    return key.endswith(MINOR_SUFFIX) and isinstance(value, int) and not isinstance(value, bool)


def add_rupee_fields(value: Any) -> Any:
    """A new value with a ``_rupees`` sibling for every integer ``_minor`` amount, at any depth."""
    if isinstance(value, list):
        return [add_rupee_fields(item) for item in value]
    if not isinstance(value, dict):
        return value
    result: dict[str, Any] = {}
    for key, item in value.items():
        result[key] = add_rupee_fields(item)
        if not _is_minor_amount(key, item):
            continue
        rupees_key = key[: -len(MINOR_SUFFIX)] + RUPEES_SUFFIX
        if rupees_key not in value:
            result[rupees_key] = format_rupees(item)
    return result
