"""The client cds-bulk uploads through never publishes or unpublishes."""

from typing import Any

import pytest

from cds_bulk.guard import PublishingRefusedError, no_publishing
from cds_uploader.documents import DOCUMENTS


class Recorder:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def call(self, document: str, variables: dict[str, Any], **options: Any) -> dict[str, Any]:
        self.sent.append(document)
        return {"ok": True}


@pytest.mark.parametrize("operation", ["publishDataset", "unPublishDataset"])
def test_publishing_is_refused_before_anything_is_sent(operation: str) -> None:
    recorder = Recorder()
    client = no_publishing(recorder)  # type: ignore[arg-type]
    with pytest.raises(PublishingRefusedError, match="never unpublishes"):
        client.call(DOCUMENTS[operation], {"datasetId": "d-1"}, organization="civicdatalab")
    assert recorder.sent == []


def test_every_other_call_goes_through() -> None:
    recorder = Recorder()
    client = no_publishing(recorder)  # type: ignore[arg-type]
    others = [d for name, d in DOCUMENTS.items() if "ublish" not in name]
    for document in others:
        assert client.call(document, {}, organization="civicdatalab") == {"ok": True}
    assert recorder.sent == others
