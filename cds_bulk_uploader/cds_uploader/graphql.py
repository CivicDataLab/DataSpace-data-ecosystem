"""
DataSpaceClient — sends one GraphQL operation to DataSpace's /api/graphql, its only write
path, and returns the `data` part of the answer.

Every call carries `Authorization: Bearer <token>` and, when given, `organization: <slug>`.
A file goes up as a GraphQL multipart request (one file per call), with the file part
mapped onto one variable such as `variables.fileResourceInput.files.0`.

What it retries — 3 times, waiting 2, 4 and 8 seconds (or what Retry-After asks, up to
5 minutes):
  - a request that never reached DataSpace (connection refused, DNS, connect timeout) or
    was turned away before it ran (429 rate limit, 503) — always safe to repeat;
  - a read timeout, 502, 504 or other 5xx — only for calls marked repeatable. For a call
    that creates something (addDataset, createFileResources) it raises UnsureWriteError
    instead, because DataSpace may have done the work; the uploader looks before retrying.
A 401 signs in again once. GraphQL `errors` in the answer raise DataSpaceRefusedError and
are never retried: the same request gets the same answer.

`before_post` runs before every POST so the uploader can pace itself: DataSpace counts every
POST from one IP address, reads included, against 1,000 an hour.
Variables, files and tokens are never logged — only the operation name, status and timing.
"""

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import structlog

from cds_uploader.auth import DataSpaceAuth

logger = structlog.get_logger(__name__)

MAX_RETRIES = 3
BACKOFF_SECONDS = (2, 4, 8)
MAX_RETRY_AFTER_SECONDS = 300
CALL_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
TURNED_AWAY = {429, 503}


class DataSpaceRefusedError(Exception):
    """DataSpace answered and said no; sending the same request again will not help."""


class DataSpaceUnavailableError(Exception):
    """DataSpace could not be reached or kept failing after every retry."""


class UnsureWriteError(Exception):
    """A create may or may not have landed; look on DataSpace before trying again."""


class DataSpaceClient:
    """Sends GraphQL to one DataSpace, with sign-in, pacing and the retry rules above."""

    def __init__(
        self,
        dataspace_url: str,
        auth: DataSpaceAuth | None,
        http: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
        before_post: Callable[[], None] | None = None,
    ) -> None:
        self._url = f"{dataspace_url.rstrip('/')}/api/graphql"
        self._auth = auth
        self._http = http
        self._sleep = sleep
        self._before_post = before_post or (lambda: None)

    def call(
        self,
        document: str,
        variables: dict[str, Any],
        *,
        organization: str | None = None,
        repeatable: bool = True,
        file: Path | None = None,
        file_variable: str | None = None,
    ) -> dict[str, Any]:
        """Runs one operation and returns its `data`; see the module comment for errors."""
        operation = _operation_name(document)
        signed_in_again = False
        attempt = 0
        while True:
            self._before_post()
            started = time.monotonic()
            response: httpx.Response | None = None
            try:
                response = self._send(document, variables, organization, file, file_variable)
            except httpx.TransportError as error:
                reached = not isinstance(error, httpx.ConnectError | httpx.ConnectTimeout)
                failure = type(error).__name__
                status = None
            else:
                reached, failure, status = (
                    True,
                    f"HTTP {response.status_code}",
                    response.status_code,
                )
                logger.info(
                    "dataspace call",
                    operation=operation,
                    status=status,
                    attempt=attempt + 1,
                    seconds=round(time.monotonic() - started, 2),
                )
                if status == httpx.codes.UNAUTHORIZED and self._auth and not signed_in_again:
                    self._auth.forget()
                    signed_in_again = True
                    continue
                if status == httpx.codes.OK:
                    return _data_or_refusal(response, operation)
                if httpx.codes.is_client_error(status) and status not in TURNED_AWAY:
                    raise DataSpaceRefusedError(f"{operation}: DataSpace answered HTTP {status}")
            safe_to_repeat = repeatable or not reached or status in TURNED_AWAY
            if not safe_to_repeat:
                raise UnsureWriteError(f"{operation}: {failure}; it may or may not have landed")
            if attempt >= MAX_RETRIES:
                raise DataSpaceUnavailableError(
                    f"{operation}: {failure} after {MAX_RETRIES} retries"
                )
            self._sleep(_wait_seconds(attempt, response))
            attempt += 1

    def _send(
        self,
        document: str,
        variables: dict[str, Any],
        organization: str | None,
        file: Path | None,
        file_variable: str | None,
    ) -> httpx.Response:
        headers = {}
        if self._auth is not None:
            headers["Authorization"] = f"Bearer {self._auth.token()}"
        if organization:
            headers["organization"] = organization
        payload = {"query": document, "variables": variables}
        if file is None:
            return self._http.post(self._url, json=payload, headers=headers, timeout=CALL_TIMEOUT)
        with file.open("rb") as handle:
            return self._http.post(
                self._url,
                data={"operations": json.dumps(payload), "map": json.dumps({"0": [file_variable]})},
                files={"0": (file.name, handle, "application/octet-stream")},
                headers=headers,
                timeout=CALL_TIMEOUT,
            )


def _data_or_refusal(response: httpx.Response, operation: str) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as error:
        raise DataSpaceUnavailableError(f"{operation}: the answer was not JSON") from error
    errors = body.get("errors") if isinstance(body, dict) else None
    if errors:
        messages = "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))
        raise DataSpaceRefusedError(f"{operation}: {messages or errors}")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise DataSpaceRefusedError(f"{operation}: the answer had no data")
    return data


def _wait_seconds(attempt: int, response: httpx.Response | None) -> float:
    retry_after = response.headers.get("Retry-After") if response is not None else None
    if retry_after and retry_after.isdigit():
        return min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
    return BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]


def _operation_name(document: str) -> str:
    match = re.search(r"\b(?:query|mutation)\s+(\w+)", document)
    if match:
        return match.group(1)
    field = re.search(r"{\s*(\w+)", document)
    return field.group(1) if field else "graphql"
