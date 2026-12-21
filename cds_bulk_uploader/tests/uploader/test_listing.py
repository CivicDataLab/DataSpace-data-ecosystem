from typing import Any

import pytest

from cds_uploader import listing
from cds_uploader.graphql import DataSpaceUnavailableError
from cds_uploader.listing import ListingTooLongError, read_organization_datasets
from cds_uploader.queries import ORGANIZATION_DATASETS, PAGE_SIZE


class PagedDataSpace:
    """Answers OrganizationDatasets from fixed pages, recording the offsets asked for."""

    def __init__(self, pages: list[list[str]]) -> None:
        self.pages = pages
        self.offsets: list[int] = []

    def call(self, _document: str, variables: dict[str, Any], **_: Any) -> dict[str, Any]:
        offset = variables["pagination"]["offset"]
        self.offsets.append(offset)
        page = self.pages[offset // PAGE_SIZE] if offset // PAGE_SIZE < len(self.pages) else []
        return {"datasets": [{"id": dataset_id} for dataset_id in page]}


def full_page(prefix: str) -> list[str]:
    return [f"{prefix}-{n}" for n in range(PAGE_SIZE)]


def test_the_listing_is_read_oldest_first_so_new_datasets_land_on_the_last_page() -> None:
    assert "order: {created: ASC}" in ORGANIZATION_DATASETS


def test_a_dataset_on_two_pages_is_listed_once() -> None:
    first = full_page("a")
    dataspace = PagedDataSpace([first, [first[-1], "b-1"]])

    found = read_organization_datasets(dataspace, "civicdatalab")  # type: ignore[arg-type]

    assert [d["id"] for d in found] == [*first, "b-1"]


def test_reaching_the_page_limit_raises_rather_than_returning_part_of_the_organisation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(listing, "MAX_PAGES", 3)
    dataspace = PagedDataSpace([full_page(str(n)) for n in range(5)])

    with pytest.raises(ListingTooLongError, match="3 pages"):
        read_organization_datasets(dataspace, "civicdatalab")  # type: ignore[arg-type]

    assert len(dataspace.offsets) == 3


def test_a_listing_too_long_counts_as_dataspace_unreadable() -> None:
    assert issubclass(ListingTooLongError, DataSpaceUnavailableError)
