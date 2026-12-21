from dataclasses import replace

from cds_uploader.mapper import plan_dataset
from cds_uploader.preview import render_preview
from cds_uploader.state import DatasetState
from tests.uploader.specs import FY23, FY24, SPEC, file_spec

DRAFT_NOTE = "Left as a draft on DataSpace: a person checks it there and publishes it."


def test_shows_the_dataset_its_metadata_and_one_line_per_resource() -> None:
    plan = plan_dataset(SPEC, [FY24, FY23], DatasetState.new())

    markdown = render_preview("cpi-monthly", "mospi", [(SPEC, plan)])

    assert "### DataSpace preview: `cpi-monthly`" in markdown
    assert "**Organisation:** mospi" in markdown
    assert "#### Consumer Price Index, All India (monthly)" in markdown
    assert "| Licence | Government Open Data Licence – India |" in markdown
    assert "| Sectors | Economy |" in markdown
    assert "| Source identifier | dataspace-scrapers/cpi-monthly/cpi-all-india |" in markdown
    assert "| CPI All India, 2022-23 | 2022-23 | XLSX | 12.1 KB | new |" in markdown
    assert (
        "addDataset → updateDataset → addUpdateDatasetMetadata → createFileResources ×2" in markdown
    )


def test_marks_held_and_unchanged_files() -> None:
    big = file_spec("FY2021-22", "2021-22", "d", size=60 * 1024 * 1024)
    plan = plan_dataset(SPEC, [FY24, big], DatasetState.new())

    markdown = render_preview("cpi-monthly", "mospi", [(SPEC, plan)])

    assert (
        "| CPI All India, 2021-22 | 2021-22 | XLSX | 60.0 MB | held: over 50 MB, upload by hand |"
        in markdown
    )


def test_escapes_table_characters_in_values() -> None:
    spec = replace(SPEC, title="CPI | All India")
    plan = plan_dataset(spec, [FY24], DatasetState.new())

    assert "#### CPI \\| All India" in render_preview("cpi-monthly", "mospi", [(spec, plan)])


def test_says_when_a_scraper_produced_nothing_to_upload() -> None:
    plan = plan_dataset(SPEC, [], DatasetState.new())

    assert "No files to upload for this dataset." in render_preview(
        "cpi-monthly", "mospi", [(SPEC, plan)]
    )


def test_says_a_new_dataset_is_left_as_a_draft_for_a_person_to_publish() -> None:
    new = plan_dataset(SPEC, [FY24], DatasetState.new())
    known = DatasetState("d-1", published=True, metadata_fingerprint=SPEC.fingerprint())
    added = plan_dataset(SPEC, [FY24], known)

    assert DRAFT_NOTE in render_preview("cpi-monthly", "mospi", [(SPEC, new)])
    assert DRAFT_NOTE not in render_preview("cpi-monthly", "mospi", [(SPEC, added)])


def test_shows_the_description_with_its_paragraphs_and_lists() -> None:
    spec = replace(SPEC, description_preview="Monthly CPI.\n\n**Details**\n\n- Coverage: India")
    plan = plan_dataset(spec, [FY24], DatasetState.new())

    markdown = render_preview("cpi-monthly", "mospi", [(spec, plan)])

    assert "\nMonthly CPI.\n\n**Details**\n\n- Coverage: India\n" in markdown


def test_shows_what_dataspace_shows_beside_each_column_and_the_dictionary() -> None:
    from tests.uploader.specs import DESCRIBED

    plan = plan_dataset(DESCRIBED, [FY24], DatasetState.new())

    markdown = render_preview("cpi-monthly", "civicdatalab", [(DESCRIBED, plan)])

    assert "<summary>What DataSpace shows beside each column (4)</summary>" in markdown
    assert "| Rural | Index for rural India. Unit: index points. |" in markdown
    assert "| Data dictionary | all | CSV | 0.1 KB | new |" in markdown
