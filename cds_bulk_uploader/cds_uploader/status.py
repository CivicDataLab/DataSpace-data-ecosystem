"""
dataset_is_published — asks DataSpace whether it shows one dataset publicly right now.

The uploader leaves new datasets as drafts; a person checks each one on DataSpace and
publishes it there, so the ledger cannot know which are public. Before edits DataSpace
allows only on drafts, the uploader asks: a published dataset is taken back to draft and
published again afterwards, and a draft no one has published yet stays a draft. A dataset
DataSpace no longer has is a refusal (DataSpaceRefusedError) that stops this dataset.
"""

from cds_uploader.graphql import DataSpaceClient
from cds_uploader.queries import DATASET_STATUS
from cds_uploader.responses import dataset_status
from cds_uploader.specs import DatasetSpec


def dataset_is_published(client: DataSpaceClient, spec: DatasetSpec, dataset_id: str) -> bool:
    answer = client.call(DATASET_STATUS, {"datasetId": dataset_id}, organization=spec.organization)
    return dataset_status(answer, dataset_id) == "PUBLISHED"
