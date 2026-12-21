from datetime import date

import pytest

from cds_toolkit.periods import Period, PeriodError, Periods, parse_canonical, parse_period


@pytest.mark.parametrize(
    ("text", "canonical", "label"),
    [
        ("2023-24", "FY2023-24", "2023-24"),
        ("2023-2024", "FY2023-24", "2023-24"),
        ("FY24", "FY2023-24", "2023-24"),
        ("FY 2023-24", "FY2023-24", "2023-24"),
        ("F.Y. 2023–24", "FY2023-24", "2023-24"),
        ("1999-00", "FY1999-00", "1999-00"),
        ("Jan 2024", "2024-01", "January 2024"),
        ("January, 2024", "2024-01", "January 2024"),
        ("Sept 2023", "2023-09", "September 2023"),
        ("2024-01", "2024-01", "January 2024"),
        ("01/2024", "2024-01", "January 2024"),
        ("Q1 2024", "2024-Q1", "Q1 2024"),
        ("2024 Q3", "2024-Q3", "Q3 2024"),
        ("Q1 2024-25", "FY2024-25-Q1", "Q1 2024-25"),
        ("Q2 FY25", "FY2024-25-Q2", "Q2 2024-25"),
        ("15/01/2024", "2024-01-15", "15 January 2024"),
        ("2024-01-15", "2024-01-15", "15 January 2024"),
        ("15 Jan 2024", "2024-01-15", "15 January 2024"),
        ("2024", "2024", "2024"),
    ],
)
def test_parses_what_indian_sources_write(text: str, canonical: str, label: str) -> None:
    period = parse_period(text)

    assert str(period) == canonical
    assert period.label == label


def test_finds_the_period_inside_link_text() -> None:
    assert str(parse_period("CPI All India 2023-24 (xlsx, 2 MB)")) == "FY2023-24"


def test_a_fiscal_year_runs_april_to_march() -> None:
    period = parse_period("2023-24")

    assert (period.start, period.end) == (date(2023, 4, 1), date(2024, 3, 31))


def test_a_fiscal_quarter_one_is_april_to_june() -> None:
    period = parse_period("Q1 2024-25")

    assert (period.start, period.end) == (date(2024, 4, 1), date(2024, 6, 30))


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("Annual report", "no period"),
        ("2022-23 and 2023-24", "more than one period"),
        ("Data for 2023-24, released 2025", "more than one period"),
        ("2023-25", "no period"),
        ("31/02/2024", "no period"),
        ("Q1", "no period"),
    ],
)
def test_refuses_to_guess(text: str, complaint: str) -> None:
    with pytest.raises(PeriodError, match=complaint):
        parse_period(text)


def test_the_same_period_written_twice_is_fine() -> None:
    assert str(parse_period("2023-24 (FY2023-24)")) == "FY2023-24"


@pytest.mark.parametrize(
    "canonical",
    ["2024", "FY2023-24", "2024-Q1", "FY2023-24-Q4", "2024-01", "2024-01-15"],
)
def test_canonical_strings_round_trip(canonical: str) -> None:
    assert str(parse_canonical(canonical)) == canonical


def test_canonical_parsing_is_strict() -> None:
    with pytest.raises(PeriodError):
        parse_canonical("2023-24")


def test_periods_sort_by_time() -> None:
    periods = [parse_period(t) for t in ["2024-02", "FY2023-24", "2023", "2024-01"]]

    assert [str(p) for p in sorted(periods)] == ["2023", "FY2023-24", "2024-01", "2024-02"]


def test_builders_for_numeric_sources() -> None:
    periods = Periods()

    assert str(periods.year(2024)) == "2024"
    assert str(periods.fiscal_year(2023)) == "FY2023-24"
    assert str(periods.month(2024, 3)) == "2024-03"
    assert str(periods.quarter(2024, 2)) == "2024-Q2"
    assert str(periods.fiscal_quarter(2024, 1)) == "FY2024-25-Q1"
    assert str(periods.day(2024, 1, 15)) == "2024-01-15"
    assert isinstance(periods.parse("FY24"), Period)
