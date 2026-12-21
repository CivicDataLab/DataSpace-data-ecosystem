"""
Periods: the time a file covers, in one canonical form, parsed from what the source wrote.

Indian sources write the same period many ways ("2023-24", "FY24", "F.Y. 2023-24",
"Jan 2024", "01/2024", "Q1 2024-25", "15/01/2024"). parse_period() finds the one period in
a piece of text and returns a Period with:

  - str(period)  the canonical, file-name-safe form: 2024 · FY2023-24 · 2024-Q1 ·
                 FY2024-25-Q1 · 2024-01 · 2024-01-15
  - period.label how DataSpace shows it: 2024 · 2023-24 · Q1 2024 · Q1 2024-25 ·
                 January 2024 · 15 January 2024
  - period.start / period.end  the first and last day it covers.

Fiscal years run April to March (Indian government years); FY24 is 2023-24; fiscal Q1 is
April to June. Dates written with slashes are day/month/year.

It refuses to guess: no period, two different periods, or an impossible one ("2023-25",
"31/02/2024") raise PeriodError, so a period always comes from the source's own label and
never from today's date. Pass the part of the text that names the period when a label
mentions more than one year.
"""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

PeriodKind = Literal["year", "fiscal_year", "quarter", "fiscal_quarter", "month", "date"]

MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}  # fmt: skip
TWO_DIGIT_YEAR_CUTOFF = 50
MONTHS_IN_YEAR = 12


class PeriodError(ValueError):
    """The text names no period, more than one, or an impossible one."""


@dataclass(frozen=True, order=True)
class Period:
    """One period. Sorts by start date; prints as its canonical form."""

    start: date
    end: date
    kind: PeriodKind = field(compare=False)
    canonical: str = field(compare=False)
    label: str = field(compare=False)

    def __str__(self) -> str:
        return self.canonical


def year(value: int) -> Period:
    return Period(date(value, 1, 1), date(value, 12, 31), "year", f"{value}", f"{value}")


def fiscal_year(start_year: int) -> Period:
    """The Indian fiscal year that starts in April of start_year."""
    span = f"{start_year}-{(start_year + 1) % 100:02d}"
    return Period(
        date(start_year, 4, 1), date(start_year + 1, 3, 31), "fiscal_year", f"FY{span}", span
    )


def quarter(year_value: int, number: int) -> Period:
    first_month = 3 * (number - 1) + 1
    return Period(
        date(year_value, first_month, 1),
        _month_end(year_value, first_month + 2),
        "quarter",
        f"{year_value}-Q{number}",
        f"Q{number} {year_value}",
    )


def fiscal_quarter(start_year: int, number: int) -> Period:
    """Quarter `number` of the fiscal year starting in April of start_year (Q1 = April to June)."""
    first_month = 3 * number + 1
    year_value = start_year if first_month <= MONTHS_IN_YEAR else start_year + 1
    first_month = first_month if first_month <= MONTHS_IN_YEAR else first_month - MONTHS_IN_YEAR
    span = f"{start_year}-{(start_year + 1) % 100:02d}"
    return Period(
        date(year_value, first_month, 1),
        _month_end(year_value, first_month + 2),
        "fiscal_quarter",
        f"FY{span}-Q{number}",
        f"Q{number} {span}",
    )


def month(year_value: int, number: int) -> Period:
    return Period(
        date(year_value, number, 1),
        _month_end(year_value, number),
        "month",
        f"{year_value}-{number:02d}",
        f"{calendar.month_name[number]} {year_value}",
    )


def day(year_value: int, month_value: int, day_value: int) -> Period:
    when = date(year_value, month_value, day_value)
    label = f"{when.day} {calendar.month_name[when.month]} {when.year}"
    return Period(when, when, "date", when.isoformat(), label)


class Periods:
    """What ctx.periods offers a scraper: parse text, or build a period from numbers."""

    year = staticmethod(year)
    fiscal_year = staticmethod(fiscal_year)
    quarter = staticmethod(quarter)
    fiscal_quarter = staticmethod(fiscal_quarter)
    month = staticmethod(month)
    day = staticmethod(day)

    @staticmethod
    def parse(text: str) -> Period:
        return parse_period(text)


_LEFT = r"(?<![A-Za-z0-9])(?<![0-9][/.-])"
_RIGHT = r"(?![A-Za-z0-9])(?![/.-][0-9])"
_MONTH = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?(?![a-z])"
)
_FY = r"F\.?\s?Y\.?\s*"
_SPAN = r"(?P<y1>\d{4})\s*[-/]\s*(?P<y2>\d{4}|\d{2})"

Builder = Callable[[dict[str, str]], Period | None]


def _build_fy_span(g: dict[str, str]) -> Period | None:
    start = int(g["y1"])
    second = int(g["y2"])
    follows = second == start + 1 if len(g["y2"]) == len(g["y1"]) else second == (start + 1) % 100
    return fiscal_year(start) if follows else None


def _build_fiscal_quarter(g: dict[str, str]) -> Period | None:
    if g.get("yy"):
        return fiscal_quarter(_full_year(g["yy"]) - 1, int(g["q"]))
    span = _build_fy_span(g)
    return fiscal_quarter(span.start.year, int(g["q"])) if span else None


def _build_month(g: dict[str, str]) -> Period | None:
    number = MONTH_NUMBERS[g["mon"][:3].lower()] if g.get("mon") else int(g["m"])
    year_value = int(g["y"]) if g.get("y") else _full_year(g["yy"])
    return month(year_value, number) if 1 <= number <= MONTHS_IN_YEAR else None


def _build_day(g: dict[str, str]) -> Period | None:
    number = MONTH_NUMBERS[g["mon"][:3].lower()] if g.get("mon") else int(g["m"])
    try:
        return day(int(g["y"]), number, int(g["d"]))
    except ValueError:
        return None


_PATTERNS: list[tuple[str, Builder]] = [
    (r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})", _build_day),
    (r"(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<y>\d{4})", _build_day),
    (r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r",?\s+(?P<y>\d{4})", _build_day),
    (_MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,\s*(?P<y>\d{4})", _build_day),
    (r"Q(?P<q>[1-4])\s*(?:of\s+)?(?:" + _FY + r")?" + _SPAN, _build_fiscal_quarter),
    (r"Q(?P<q>[1-4])\s*" + _FY + r"'?(?P<yy>\d{2})", _build_fiscal_quarter),
    (r"Q(?P<q>[1-4])\s*[-/,]?\s*(?P<y>\d{4})", lambda g: quarter(int(g["y"]), int(g["q"]))),
    (r"(?P<y>\d{4})\s*[-/]?\s*Q(?P<q>[1-4])", lambda g: quarter(int(g["y"]), int(g["q"]))),
    (_FY + _SPAN, _build_fy_span),
    (_FY + r"'?(?P<yy>\d{2})", lambda g: fiscal_year(_full_year(g["yy"]) - 1)),
    (_SPAN, _build_fy_span),
    (_MONTH + r"[\s,'-]*(?P<y>\d{4})", _build_month),
    (_MONTH + r"['-](?P<yy>\d{2})", _build_month),
    (r"(?P<y>\d{4})-(?P<m>\d{2})", _build_month),
    (r"(?P<m>\d{1,2})/(?P<y>\d{4})", _build_month),
    (r"(?P<y>(?:19|20)\d{2})", lambda g: year(int(g["y"]))),
]
_COMPILED = [
    (re.compile(_LEFT + pattern + _RIGHT, re.IGNORECASE), build) for pattern, build in _PATTERNS
]


def parse_period(text: str) -> Period:
    """The single period named in `text`; raises PeriodError rather than guess."""
    cleaned = " ".join(text.replace("–", "-").replace("—", "-").split())
    candidates: list[tuple[int, int, int, Period]] = []
    for priority, (pattern, build) in enumerate(_COMPILED):
        for match in pattern.finditer(cleaned):
            groups = {k: v for k, v in match.groupdict().items() if v is not None}
            period = build(groups)
            if period is not None:
                candidates.append((match.start(), match.end(), priority, period))
    chosen: list[tuple[int, int, Period]] = []
    for start, end, _, period in sorted(candidates, key=lambda c: (c[0] - c[1], c[2])):
        if all(end <= s or start >= e for s, e, _ in chosen):
            chosen.append((start, end, period))
    distinct = sorted({str(period): period for _, _, period in chosen}.values())
    if not distinct:
        raise PeriodError(f"no period found in {text!r}")
    if len(distinct) > 1:
        found = ", ".join(p.label for p in distinct)
        raise PeriodError(f"{text!r} names more than one period ({found}); pass just one")
    return distinct[0]


_CANONICAL: list[tuple[re.Pattern[str], Builder]] = [
    (re.compile(r"^(?P<y>\d{4})$"), lambda g: year(int(g["y"]))),
    (re.compile(r"^FY(?P<y1>\d{4})-(?P<y2>\d{2})$"), _build_fy_span),
    (re.compile(r"^(?P<y>\d{4})-Q(?P<q>[1-4])$"), lambda g: quarter(int(g["y"]), int(g["q"]))),
    (
        re.compile(r"^FY(?P<y1>\d{4})-(?P<y2>\d{2})-Q(?P<q>[1-4])$"),
        _build_fiscal_quarter,
    ),
    (re.compile(r"^(?P<y>\d{4})-(?P<m>\d{2})$"), _build_month),
    (re.compile(r"^(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})$"), _build_day),
]


def parse_canonical(text: str) -> Period:
    """A period from its canonical form only (FY2023-24, 2024-01, …); anything else fails."""
    for pattern, build in _CANONICAL:
        match = pattern.match(text)
        if match:
            period = build(match.groupdict())
            if period is not None and str(period) == text:
                return period
    raise PeriodError(f"{text!r} is not a canonical period such as 2024, FY2023-24 or 2024-01")


def _full_year(two_digits: str) -> int:
    value = int(two_digits)
    return (1900 if value >= TWO_DIGIT_YEAR_CUTOFF else 2000) + value


def _month_end(year_value: int, month_value: int) -> date:
    return date(year_value, month_value, calendar.monthrange(year_value, month_value)[1])
