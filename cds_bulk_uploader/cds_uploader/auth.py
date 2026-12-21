"""
Signs in to DataSpace as one account (on the server, the Chief Data Officer's) and keeps the
DataSpace token fresh.

1. Gets a fresh Keycloak token for the account from `keycloak_token` — a KeycloakSession,
   which signs in with the account's email and password and renews while it can.
2. Exchanges it at DataSpace's POST /api/auth/keycloak/login/ for a DataSpace token.
3. Reuses that token until a minute before it expires — read from the token's own `exp`
   claim, or five minutes when it has none — or until forget() is called after a 401.

DataSpace finds the account by the Keycloak token's email: a token without one is refused,
and the error says so, along with DataSpace's own error text. A redirect from the login
means DATASPACE_URL points at the website rather than the API; that error says so too.
Tokens and the client secret are never logged or put in error messages.
"""

import base64
import binascii
import json
import time
from collections.abc import Callable

import httpx
import structlog

logger = structlog.get_logger(__name__)

RENEW_SECONDS_BEFORE_EXPIRY = 60
ASSUMED_LIFETIME_SECONDS = 300
SIGN_IN_TIMEOUT = httpx.Timeout(30.0)
ERROR_TEXT_LIMIT = 200  # characters of DataSpace's own error text kept in our message


class SignInError(Exception):
    """Signing in failed; the message says which step and never contains a secret."""


class DataSpaceAuth:
    """Hands out a valid DataSpace token, signing in again when it is about to expire."""

    def __init__(
        self,
        dataspace_url: str,
        keycloak_token: Callable[[], str],
        http: httpx.Client,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._dataspace_url = dataspace_url.rstrip("/")
        self._keycloak_token = keycloak_token
        self._http = http
        self._clock = clock
        self._token: str | None = None
        self._expires_at = 0.0

    def token(self) -> str:
        """A DataSpace token valid for at least another minute."""
        if self._token is None or self._clock() >= self._expires_at - RENEW_SECONDS_BEFORE_EXPIRY:
            self._token = self._sign_in()
            self._expires_at = _expiry(self._token) or self._clock() + ASSUMED_LIFETIME_SECONDS
        return self._token

    def forget(self) -> None:
        """Drops the cached token, so the next call signs in again (after a 401)."""
        self._token = None

    def _sign_in(self) -> str:
        keycloak_token = self._keycloak_token()
        response = post_for_sign_in(
            self._http,
            f"{self._dataspace_url}/api/auth/keycloak/login/",
            json={"token": keycloak_token},
        )
        if response.is_redirect:
            raise SignInError(
                f"DataSpace's login sent us elsewhere (HTTP {response.status_code} to "
                f"{response.headers.get('location')}). DATASPACE_URL={self._dataspace_url} is "
                "probably the website, not the DataSpace API."
            )
        if response.status_code != httpx.codes.OK:
            raise SignInError(_refusal(response, keycloak_token))
        access = json_field(response, "access")
        logger.info("signed in to DataSpace", dataspace_url=self._dataspace_url)
        return access


def post_for_sign_in(http: httpx.Client, url: str, **kwargs: object) -> httpx.Response:
    """A POST to Keycloak or DataSpace's login; an unreachable host is a SignInError."""
    try:
        return http.post(url, timeout=SIGN_IN_TIMEOUT, **kwargs)  # type: ignore[arg-type]
    except httpx.HTTPError as error:
        raise SignInError(
            f"could not reach {httpx.URL(url).host}: {type(error).__name__}"
        ) from error


def json_field(response: httpx.Response, name: str) -> str:
    """One text field of a sign-in answer, or a SignInError naming it."""
    try:
        value = response.json()[name]
    except (ValueError, KeyError, TypeError) as error:
        raise SignInError(f"the sign-in answer had no '{name}'") from error
    if not isinstance(value, str) or not value:
        raise SignInError(f"the sign-in answer had no '{name}'")
    return value


def _claims(token: str) -> dict[str, object]:
    """A JWT's claims, read without checking the signature; empty when it is not a JWT."""
    parts = token.split(".")
    if len(parts) != 3:  # header.payload.signature
        return {}
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError):
        return {}
    return claims if isinstance(claims, dict) else {}


def _refusal(response: httpx.Response, keycloak_token: str) -> str:
    """Why DataSpace turned the Keycloak token away: its own error text, and a missing email."""
    try:
        said = response.json().get("error")
    except (ValueError, AttributeError):
        said = None
    message = f"DataSpace refused the Keycloak token (HTTP {response.status_code})"
    message += f": {said[:ERROR_TEXT_LIMIT]}." if isinstance(said, str) and said else "."
    if not _claims(keycloak_token).get("email"):
        message += (
            " The Keycloak token carries no email, so DataSpace cannot find the account: keep "
            "the 'email' scope among the Keycloak client's default scopes."
        )
    return message


def _expiry(token: str) -> float | None:
    """The `exp` claim of a JWT (only for timing)."""
    expires = _claims(token).get("exp")
    return float(expires) if isinstance(expires, int | float) else None
