"""
Reads every dataset of one DataSpace organisation, page by page, with its metadata and
resources — for adoption before an upload, `cds ledger rebuild` and `cds progress`.

Pages are read oldest dataset first, so a dataset created while the listing runs lands on
the last page instead of pushing another one onto a page already read; a dataset that still
shows up on two pages is listed once. An organisation longer than MAX_PAGES pages raises
ListingTooLongError — a kind of DataSpaceUnavailableError, so every caller treats it as
"DataSpace can't be read" — rather than returning part of the organisation as if it were all.
"""

from typing import Any

from cds_uploader.graphql import DataSpaceClient, DataSpaceUnavailableError
from cds_uploader.queries import ORGANIZATION_DATASETS, PAGE_SIZE

MAX_PAGES = 1000


class ListingTooLongError(DataSpaceUnavailableError):
    """The organisation has more datasets than the listing reads."""


def read_organization_datasets(client: DataSpaceClient, organization: str) -> list[dict[str, Any]]:
    datasets: dict[str, dict[str, Any]] = {}
    for page in range(MAX_PAGES):
        variables = {"pagination": {"offset": page * PAGE_SIZE, "limit": PAGE_SIZE}}
        batch = (
            client.call(ORGANIZATION_DATASETS, variables, organization=organization).get("datasets")
            or []
        )
        for dataset in batch:
            datasets.setdefault(str(dataset["id"]), dataset)
        if len(batch) < PAGE_SIZE:
            return list(datasets.values())
    raise ListingTooLongError(
        f"the organisation {organization} has more than {MAX_PAGES} pages of {PAGE_SIZE} datasets, "
        "more than the listing reads; raise MAX_PAGES in cds_uploader/listing.py"
    )
