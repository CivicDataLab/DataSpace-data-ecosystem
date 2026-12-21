import json
from pathlib import Path

import httpx
import pytest
import respx

from cds_uploader.auth import DataSpaceAuth
from cds_uploader.graphql import (
    DataSpaceClient,
    DataSpaceRefusedError,
    DataSpaceUnavailableError,
    UnsureWriteError,
)
from tests.uploader.conftest import DATASPACE, GRAPHQL_URL, FakeClock


def make_client(
    auth: DataSpaceAuth, clock: FakeClock, posts: list[str] | None = None
) -> DataSpaceClient:
    return DataSpaceClient(
        DATASPACE,
        auth,
        httpx.Client(),
        sleep=clock.sleep,
        before_post=(lambda: posts.append("post")) if posts is not None else None,
    )


def test_sends_bearer_token_and_organisation_header(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL).respond(json={"data": {"sectors": []}})

    data = make_client(auth, clock).call("query { sectors { id } }", {}, organization="mospi")

    request = route.calls.last.request
    assert request.headers["authorization"].startswith("Bearer ")
    assert request.headers["organization"] == "mospi"
    assert json.loads(request.content) == {"query": "query { sectors { id } }", "variables": {}}
    assert data == {"sectors": []}


def test_retries_a_server_error_three_times_with_backoff(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(502),
        httpx.Response(503),
        httpx.Response(500),
        httpx.Response(200, json={"data": {"ok": True}}),
    ]

    data = make_client(auth, clock).call("query { ok }", {})

    assert data == {"ok": True}
    assert clock.slept == [2, 4, 8]


def test_gives_up_after_three_retries(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    mock_sign_in.post(GRAPHQL_URL).respond(503)

    with pytest.raises(DataSpaceUnavailableError, match="HTTP 503"):
        make_client(auth, clock).call("query { ok }", {})

    assert len(clock.slept) == 3


def test_does_not_repeat_a_create_that_may_have_landed(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL)
    route.side_effect = httpx.ReadTimeout("slow")

    with pytest.raises(UnsureWriteError):
        make_client(auth, clock).call("mutation { addDataset { success } }", {}, repeatable=False)

    assert route.call_count == 1


def test_repeats_a_create_turned_away_before_it_ran(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(429, headers={"Retry-After": "30"}),
        httpx.Response(200, json={"data": {"addDataset": {"success": True}}}),
    ]

    make_client(auth, clock).call("mutation { addDataset { success } }", {}, repeatable=False)

    assert route.call_count == 2
    assert clock.slept == [30]


def test_signs_in_again_once_on_401(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL)
    route.side_effect = [httpx.Response(401), httpx.Response(200, json={"data": {"ok": 1}})]

    make_client(auth, clock).call("query { ok }", {})

    sign_ins = [c for c in mock_sign_in.calls if c.request.url.path.endswith("/login/")]
    assert len(sign_ins) == 2


def test_graphql_errors_are_refusals_and_never_retried(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    route = mock_sign_in.post(GRAPHQL_URL).respond(
        json={"data": None, "errors": [{"message": "Dataset with ID x is not in draft status."}]}
    )

    with pytest.raises(DataSpaceRefusedError, match="not in draft status"):
        make_client(auth, clock).call("mutation { publishDataset }", {})

    assert route.call_count == 1


def test_uploads_one_file_as_a_graphql_multipart_request(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock, tmp_path: Path
) -> None:
    path = tmp_path / "cpi-all-india_FY2023-24.csv"
    path.write_text("a,b\n1,2\n")
    route = mock_sign_in.post(GRAPHQL_URL).respond(json={"data": {"createFileResources": []}})
    variables = {"fileResourceInput": {"dataset": "d1", "files": [None]}}

    make_client(auth, clock).call(
        "mutation M($fileResourceInput: X!) { createFileResources }",
        variables,
        file=path,
        file_variable="variables.fileResourceInput.files.0",
    )

    body = route.calls.last.request.content
    assert b'name="operations"' in body
    assert b'{"0": ["variables.fileResourceInput.files.0"]}' in body
    assert b'filename="cpi-all-india_FY2023-24.csv"' in body
    assert b"a,b\n1,2\n" in body


def test_paces_every_post(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    mock_sign_in.post(GRAPHQL_URL).respond(json={"data": {}})
    posts: list[str] = []
    client = make_client(auth, clock, posts)

    client.call("query { a }", {})
    client.call("query { b }", {})

    assert posts == ["post", "post"]
