"""If-Match parsing for the PATCH routes that guard an edit with a row version."""

import re

from app.api.errors import ApiError

_VERSION_RE = re.compile(r'^(?:W/)?"?(\d{1,9})"?$')


def parse_if_match_version(if_match: str | None, noun: str) -> int:
    """Return the version in If-Match. `noun` names the row in messages, e.g. "account"."""
    if if_match is None:
        raise ApiError(428, "PRECONDITION_REQUIRED", f"The If-Match header ({noun} version) is required.")
    match = _VERSION_RE.match(if_match.strip())
    if match is None:
        raise ApiError(400, "INVALID_IF_MATCH", f"If-Match must be the {noun} version number.")
    return int(match.group(1))
