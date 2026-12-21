"""
The mapper turns one dataset's wanted state, its checked files and what DataSpace already
has into the ordered GraphQL calls. Each case is pinned by a reviewed snapshot.
"""

from dataclasses import replace
from pathlib import Path

from cds_uploader.dryrun import describe_operations
from cds_uploader.mapper import plan_dataset
from cds_uploader.state import DatasetState, ResourceState
from tests.helpers.snapshots import assert_matches_snapshot
from tests.uploader.specs import FY23, FY24, SPEC, file_spec

SNAPSHOTS = Path(__file__).parent / "snapshots"
PUBLISHED = DatasetState(
    dataset_id="d-1",
    published=True,
    metadata_fingerprint=SPEC.fingerprint(),
    resources={
        ("FY2022-23", None): ResourceState(
            resource_id="r-23", sha256=FY23.sha256, name="CPI All India, 2022-23"
        )
    },
)

DRAFT = replace(PUBLISHED, published=False)


def names(plan) -> list[str]:  # type: ignore[no-untyped-def]
    return [op.operation for op in plan.operations]


def test_a_new_dataset_is_created_filled_uploaded_and_left_as_a_draft() -> None:
    plan = plan_dataset(SPEC, [FY24, FY23], DatasetState.new())

    assert names(plan) == [
        "addDataset", "updateDataset", "addUpdateDatasetMetadata",
        "createFileResources", "updateFileResource",
        "createFileResources", "updateFileResource",
    ]  # fmt: skip
    assert plan.needs_draft is False
    assert_matches_snapshot(describe_operations(plan.operations), SNAPSHOTS / "new_dataset.json")


def test_a_new_period_of_a_published_dataset_is_added_without_unpublishing() -> None:
    plan = plan_dataset(SPEC, [FY24, FY23], PUBLISHED)

    assert names(plan) == ["createFileResources", "updateFileResource"]
    assert plan.unchanged == [FY23]
    assert plan.needs_draft is False
    assert_matches_snapshot(describe_operations(plan.operations), SNAPSHOTS / "new_period.json")


def test_a_new_period_can_be_wrapped_in_unpublish_and_publish() -> None:
    plan = plan_dataset(SPEC, [FY24], PUBLISHED, unpublish_for_resource_changes=True)

    assert names(plan) == [
        "unPublishDataset",
        "createFileResources",
        "updateFileResource",
        "publishDataset",
    ]
    assert plan.needs_draft is True


def test_a_new_period_of_a_draft_is_just_added_even_when_unpublishing_is_needed() -> None:
    plan = plan_dataset(SPEC, [FY24], DRAFT, unpublish_for_resource_changes=True)

    assert names(plan) == ["createFileResources", "updateFileResource"]


def test_a_changed_file_replaces_the_resource_file_and_dataspace_keeps_the_old_version() -> None:
    changed = replace(FY23, sha256="c" * 64)

    plan = plan_dataset(SPEC, [changed], PUBLISHED)

    assert names(plan) == ["updateFileResource"]
    assert plan.operations[0].file == changed.path
    assert plan.operations[0].variables["input"]["id"] == "r-23"
    assert_matches_snapshot(describe_operations(plan.operations), SNAPSHOTS / "changed_file.json")


def test_the_same_file_again_sends_nothing() -> None:
    plan = plan_dataset(SPEC, [FY23], PUBLISHED)

    assert plan.operations == []
    assert plan.unchanged == [FY23]
    assert_matches_snapshot(describe_operations(plan.operations), SNAPSHOTS / "unchanged_file.json")


def test_a_metadata_change_to_a_published_dataset_unpublishes_updates_and_republishes() -> None:
    new_title = replace(SPEC, title="Consumer Price Index (CPI), All India, monthly")

    plan = plan_dataset(new_title, [], PUBLISHED)

    assert names(plan) == [
        "unPublishDataset",
        "updateDataset",
        "addUpdateDatasetMetadata",
        "publishDataset",
    ]
    assert plan.needs_draft is True
    assert_matches_snapshot(describe_operations(plan.operations), SNAPSHOTS / "metadata_only.json")


def test_a_metadata_change_to_a_draft_edits_it_and_leaves_it_a_draft() -> None:
    new_title = replace(SPEC, title="Consumer Price Index (CPI), All India, monthly")

    plan = plan_dataset(new_title, [], DRAFT)

    assert names(plan) == ["updateDataset", "addUpdateDatasetMetadata"]
    assert plan.needs_draft is True


def test_a_new_resource_name_renames_the_resources_already_there() -> None:
    renamed = replace(SPEC, resource_name="CPI (All India) {period}")

    plan = plan_dataset(renamed, [], PUBLISHED)

    assert names(plan) == [
        "unPublishDataset",
        "updateDataset",
        "addUpdateDatasetMetadata",
        "updateFileResource",
        "publishDataset",
    ]
    rename = plan.operations[3]
    assert rename.file is None
    assert rename.variables["input"]["name"] == "CPI (All India) 2022-23"


def test_licence_access_type_and_preview_are_always_sent() -> None:
    plan = plan_dataset(SPEC, [FY24], DatasetState.new())

    update, metadata = plan.operations[1].variables["input"], plan.operations[2].variables["input"]
    assert (update["license"], update["accessType"]) == ("GOVERNMENT_OPEN_DATA_LICENSE", "PUBLIC")
    assert (metadata["license"], metadata["accessType"]) == (
        "GOVERNMENT_OPEN_DATA_LICENSE",
        "PUBLIC",
    )
    assert plan.operations[4].variables["input"]["previewEnabled"] is True


def test_the_complete_metadata_list_goes_in_every_metadata_update() -> None:
    plan = plan_dataset(SPEC, [FY24], DatasetState.new())

    sent = plan.operations[2].variables["input"]["metadata"]
    assert [item["id"] for item in sent] == ["1", "2", "3", "5", "4"]
    assert {"id": "4", "value": "dataspace-scrapers/cpi-monthly/cpi-all-india"} in sent


def test_files_over_the_upload_limit_wait_for_a_person() -> None:
    big = file_spec("FY2021-22", "2021-22", "d", size=60 * 1024 * 1024)

    plan = plan_dataset(SPEC, [FY24, big], DatasetState.new())

    assert plan.held == [big]
    assert names(plan).count("createFileResources") == 1


def test_a_new_dataset_with_nothing_to_upload_is_not_created() -> None:
    big = file_spec("FY2021-22", "2021-22", "d", size=60 * 1024 * 1024)

    plan = plan_dataset(SPEC, [big], DatasetState.new())

    assert plan.operations == []
    assert plan.held == [big]


def test_a_published_dataset_left_a_draft_by_a_crash_mid_edit_is_published_again() -> None:
    crashed = replace(PUBLISHED, published=False, republish=True)

    plan = plan_dataset(SPEC, [FY23], crashed)

    assert names(plan) == ["publishDataset"]


def test_a_draft_waiting_for_a_person_is_never_published() -> None:
    plan = plan_dataset(SPEC, [FY24, FY23], DRAFT)

    assert "publishDataset" not in names(plan)


def test_planning_is_the_same_every_time() -> None:
    first = describe_operations(plan_dataset(SPEC, [FY24, FY23], DatasetState.new()).operations)
    second = describe_operations(plan_dataset(SPEC, [FY24, FY23], DatasetState.new()).operations)

    assert first == second
