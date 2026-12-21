"""
What DataSpace shows beside a column, and which columns a dataset describes for one period.
"""

from cds_bulk.batch import ColumnRow
from cds_toolkit.periods import parse_canonical

NOT_EXPLAINED = "Not explained by the source."


def column_text(column: ColumnRow) -> str:
    """What DataSpace shows beside a column: its description, then its unit."""
    unit = f" Unit: {column.unit}." if column.unit else ""
    return f"{column.description.strip()}{unit}"


def described(columns: list[ColumnRow]) -> list[ColumnRow]:
    """The columns that have a description: only these go to DataSpace and the dictionary."""
    return [column for column in columns if column.description.strip()]


def in_period(column: ColumnRow, period: str) -> bool:
    """Whether files of this canonical period have the column (`from` and `until`)."""
    span = parse_canonical(period)
    if column.first_period and span.start < parse_canonical(column.first_period).start:
        return False
    return not (column.last_period and span.end > parse_canonical(column.last_period).end)
