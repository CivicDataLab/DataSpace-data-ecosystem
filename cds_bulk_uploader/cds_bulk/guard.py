"""
no_publishing — the DataSpace client cds-bulk uploads through: every call goes through except
publishing and unpublishing a dataset, which raise PublishingRefusedError before anything is sent.

cds-bulk puts datasets on DataSpace for the first time, as drafts. Publishing is the data team's
job, and once a dataset is published they maintain it by hand on DataSpace. The upload skips a
published dataset before planning anything for it (cds_bulk.flows); this guard is the backstop
for a dataset a person publishes in the moment between that check and the uploader's own, when
the uploader would otherwise take it back to draft to edit it.
"""

import re
from typing import Any, cast

from cds_uploader.documents import PUBLISH_DATASET, UN_PUBLISH_DATASET
from cds_uploader.graphql import DataSpaceClient

REFUSED = (PUBLISH_DATASET, UN_PUBLISH_DATASET)
# The same mutations however a document spells them.
PUBLISHING = re.compile(r"\b(?:publishDataset|unPublishDataset)\s*\(")


class PublishingRefusedError(Exception):
    """The uploader tried to publish or unpublish a dataset; cds-bulk never does."""


class _NoPublishing:
    def __init__(self, client: DataSpaceClient) -> None:
        self._client = client

    def call(self, document: str, variables: dict[str, Any], **options: Any) -> dict[str, Any]:
        if document in REFUSED or PUBLISHING.search(document):
            raise PublishingRefusedError(
                "DataSpace says it is published (a person published it during the upload); "
                "cds-bulk never unpublishes, so it was left as it is"
            )
        return self._client.call(document, variables, **options)


def no_publishing(client: DataSpaceClient) -> DataSpaceClient:
    """`client`, refusing publishDataset and unPublishDataset (the uploader only calls `call`)."""
    return cast(DataSpaceClient, _NoPublishing(client))
