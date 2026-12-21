"""The description DataSpace shows: paragraphs of sentences, never a list."""

from pathlib import Path

from cds_bulk.description import Description, render_description
from tests.bulk.helpers import POLICY, REFERENCE, Batch, check


def described(tmp_path: Path, **changes: str) -> Description:
    batch = Batch()
    batch.datasets[0].update(changes)
    result = check(batch.write(tmp_path))
    assert result.batch is not None
    return render_description(result.batch.datasets[0], REFERENCE, POLICY)


def test_the_description_is_paragraphs_never_a_list(tmp_path: Path) -> None:
    description = described(
        tmp_path,
        method="Joined the yearly files.",
        caveats="Two districts are missing in 2022.\nFigures for 2023 are provisional.",
    )
    assert description.html == (
        "<p>Annual rainfall in millimetres for each district of Kerala, made up for tests.</p>\n"
        "<p>Coverage: Kerala; smallest unit: district. Period: from 2022, updated every year. "
        'Source: <a href="https://example.org/rainfall/">Example Department</a>.</p>\n'
        "<p><strong>How it was made:</strong> Joined the yearly files.</p>\n"
        "<p><strong>Before you use it:</strong> Two districts are missing in 2022. "
        "Figures for 2023 are provisional.</p>"
    )
    assert description.markdown == (
        "Annual rainfall in millimetres for each district of Kerala, made up for tests.\n\n"
        "Coverage: Kerala; smallest unit: district. Period: from 2022, updated every year. "
        "Source: [Example Department](<https://example.org/rainfall/>).\n\n"
        "**How it was made:** Joined the yearly files.\n\n"
        "**Before you use it:** Two districts are missing in 2022. "
        "Figures for 2023 are provisional."
    )


def test_each_caveat_ends_as_a_sentence(tmp_path: Path) -> None:
    description = described(tmp_path, caveats="Two districts are missing\nFigures are provisional.")
    assert "Two districts are missing. Figures are provisional.</p>" in description.html


def test_without_method_or_caveats_there_are_two_paragraphs(tmp_path: Path) -> None:
    description = described(tmp_path)
    assert description.html.count("<p>") == 2
    assert "<strong>" not in description.html
