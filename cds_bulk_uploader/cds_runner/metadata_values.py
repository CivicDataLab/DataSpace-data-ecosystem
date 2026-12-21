"""
Checks one metadata value against its DataSpace metadata item, the way DataSpace does.

DataSpace validates each value when it saves it (STRING, NUMBER, SELECT, MULTISELECT,
DATE as YYYY-MM-DD, URL) and stores at most 1,000 characters. A value DataSpace would
reject must fail here, in the pull request, rather than halfway through an upload.
Returns a plain-English reason, or None when the value is fine.
"""

import re
from datetime import datetime
from urllib.parse import urlparse

from cds_runner.reference import ReferenceMetadataItem

MAX_METADATA_VALUE_CHARS = 1000
WEB_SCHEMES = {"http", "https", "ftp", "ftps"}


def check_metadata_value(item: ReferenceMetadataItem, value: str) -> str | None:
    """Why DataSpace would refuse this value for this item, or None if it would accept it."""
    if len(value) > MAX_METADATA_VALUE_CHARS:
        return f"{len(value)} characters; metadata values must be 1,000 or fewer"
    if not value.strip():
        return "is empty"
    type_problem = _check_data_type(item, value)
    if type_problem:
        return type_problem
    return _check_custom_validators(item, value)


def _check_data_type(item: ReferenceMetadataItem, value: str) -> str | None:
    match item.data_type:
        case "STRING":
            return None
        case "NUMBER":
            try:
                float(value)
            except ValueError:
                return f"'{value}' is not a number"
            return None
        case "SELECT":
            if value not in item.options:
                return f"'{value}' is not one of: {', '.join(item.options)}"
            return None
        case "MULTISELECT":
            chosen = [part.strip() for part in value.split(",")]
            unknown = [part for part in chosen if part not in item.options]
            if unknown:
                return f"'{', '.join(unknown)}' not among: {', '.join(item.options)}"
            return None
        case "DATE":
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                return f"'{value}' is not a date like 2024-01-31"
            return None
        case "URL":
            parsed = urlparse(value)
            if parsed.scheme not in WEB_SCHEMES or "." not in parsed.netloc:
                return f"'{value}' is not a web address (start it with https://)"
            return None


def _check_custom_validators(item: ReferenceMetadataItem, value: str) -> str | None:
    for validator in item.validators:
        pattern = item.validator_options
        if (
            validator == "regex_validator"
            and isinstance(pattern, str)
            and not re.match(pattern, value)
        ):
            return f"'{value}' does not match the pattern DataSpace requires"
        if (
            validator == "min_length_validator"
            and isinstance(pattern, int)
            and len(value) < pattern
        ):
            return f"must be at least {pattern} characters"
    return None
