import json
from typing import Any

import pytest
from pydantic import ValidationError

from cds_runner.reference import Reference
from cds_runner.reference_fetch import describe_reference_changes, read_reference
from tests.conftest import FIXTURES


class FakeClient:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.queries: list[str] = []

    def call(self, document: str, variables: dict[str, Any], **_: Any) -> dict[str, Any]:
        self.queries.append(document)
        return self.response


def recorded() -> dict[str, Any]:
    raw = json.loads((FIXTURES / "dataspace" / "reference_query.json").read_text())
    data: dict[str, Any] = raw["data"]
    return data


def test_reads_every_list_into_a_sorted_live_snapshot() -> None:
    reference = read_reference(FakeClient(recorded()), "https://dataspace.test")

    assert reference.source == "live"
    assert reference.dataspace_url == "https://dataspace.test"
    assert [s.name for s in reference.sectors] == ["Economy", "Health"]
    assert [g.name for g in reference.geographies] == ["Asia Pacific", "India", "Kerala"]
    assert reference.geographies[2].parent == "India"
    assert [m.id for m in reference.metadata_items] == ["3", "7", "12"]
    assert reference.tags == ["cpi", "prices"]
    assert reference.licenses == [
        "CC_BY_4_0_ATTRIBUTION",
        "CC_BY_NC_4_0",
        "GOVERNMENT_OPEN_DATA_LICENSE",
    ]


def test_reads_the_licences_from_dataspaces_licence_type() -> None:
    client = FakeClient(recorded())

    read_reference(client, "https://dataspace.test")

    assert '__type(name: "DatasetLicense")' in client.queries[0]


def test_fails_when_dataspace_no_longer_has_the_licence_type() -> None:
    answer = recorded() | {"licenses": None}

    with pytest.raises(ValidationError):
        read_reference(FakeClient(answer), "https://dataspace.test")


def test_fails_when_dataspace_offers_no_licences() -> None:
    answer = recorded() | {"licenses": {"enumValues": []}}

    with pytest.raises(ValidationError):
        read_reference(FakeClient(answer), "https://dataspace.test")


def test_translates_validator_names_and_empty_options() -> None:
    reference = read_reference(FakeClient(recorded()), "https://dataspace.test")

    source = reference.dataset_metadata_items("Source")[0]
    assert source.validators == ["regex_validator"]
    assert source.options == []


def test_asks_only_for_the_lists_anyone_can_read() -> None:
    client = FakeClient(recorded())

    read_reference(client, "https://dataspace.test")

    assert "rganizations" not in client.queries[0]


def test_describes_what_changed_between_two_snapshots() -> None:
    old = read_reference(FakeClient(recorded()), "https://dataspace.test")
    changed = recorded()
    changed["sectors"].append({"id": "b1c7-new", "name": "Water", "slug": "water"})
    changed["metadata"][0]["options"] = ["Monthly", "Annual", "Weekly"]
    changed["tags"] = [{"value": "cpi"}, {"value": "rainfall"}, {"value": "schools"}]
    changed["licenses"]["enumValues"] = [
        {"name": "GOVERNMENT_OPEN_DATA_LICENSE"},
        {"name": "CC_BY_4_0_ATTRIBUTION"},
        {"name": "CC0_1_0"},
    ]
    new = read_reference(FakeClient(changed), "https://dataspace.test")

    assert describe_reference_changes(old, new) == [
        "added sector 'Water'",
        "changed metadata item 'Update Frequency'",
        "added licence 'CC0_1_0'",
        "removed licence 'CC_BY_NC_4_0'",
        "tags: 2 added, 1 removed",
    ]


def test_an_example_snapshot_is_reported_as_replaced() -> None:
    new = read_reference(FakeClient(recorded()), "https://dataspace.test")
    example = Reference.model_validate(new.model_dump() | {"source": "example"})

    assert describe_reference_changes(example, new)[0] == (
        "replaced the example snapshot with one read from https://dataspace.test"
    )
