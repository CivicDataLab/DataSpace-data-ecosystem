"""
Signing in with a Keycloak access token copied from the browser, for when the password grant
can't be used (CDL's `dataspace` Keycloak client needs a secret we don't have).

1. Someone signs in on DataSpace's website, opens /api/auth/session and copies `access_token`
   into KEYCLOAK_ACCESS_TOKEN.
2. The first sign-in sends it to DataSpace's POST /api/auth/keycloak/login/ as {"token": ...},
   the way the password sign-in sends its own Keycloak token. DataSpace answers with its own
   access token and a refresh token.
3. From then on, DataSpace's own POST /api/auth/token/refresh/ with {"refresh": ...} gives a
   new access token, a minute before the last one expires or after a 401. The browser token is
   never sent again while the refresh token works: it lives only minutes.

DataSpace's tokens last simplejwt's defaults (it sets none): 5 minutes for the access token,
a day for the refresh token. When the refresh token is refused, the browser token is sent once
more only if it has not expired and was not refused before; otherwise the upload stops and
asks for a fresh one (running it again resumes where it stopped). Both paths are exempt from
DataSpace's rate limit. Tokens are never logged or put in error messages.

The copied uploader (cds_uploader/) is unchanged: this subclasses its DataSpaceAuth.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import structlog

from cds_uploader.auth import (
    DataSpaceAuth,
    SignInError,
    _claims,
    json_field,
    post_for_sign_in,
)

logger = structlog.get_logger(__name__)

SETTING = "KEYCLOAK_ACCESS_TOKEN"
ERROR_TEXT_LIMIT = 200  # characters of DataSpace's own error text kept in our message
GET_A_FRESH_ONE = (
    f"sign in on DataSpace's website again, open /api/auth/session, copy a fresh "
    f"access_token into {SETTING} in .env, and run the command again straight away"
)


class BrowserTokenAuth(DataSpaceAuth):
    """A DataSpace token from a browser's Keycloak token, renewed with DataSpace's refresh."""

    def __init__(
        self,
        dataspace_url: str,
        browser_token: str,
        http: httpx.Client,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(dataspace_url, _never_asked, http, clock=clock)
        self._browser_token = browser_token.strip()
        self._refresh: str | None = None
        self._refused: SignInError | None = None

    def _sign_in(self) -> str:
        if self._refresh:
            access = self._renew()
            if access:
                return access
        return self._exchange()

    def _renew(self) -> str | None:
        """A new access token from the refresh token, or None when DataSpace turns it down."""
        assert self._refresh
        response = post_for_sign_in(
            self._http,
            f"{self._dataspace_url}/api/auth/token/refresh/",
            json={"refresh": self._refresh},
        )
        if response.status_code != httpx.codes.OK:
            logger.info("DataSpace's refresh token was refused", status=response.status_code)
            self._refresh = None
            return None
        self._keep_refresh(response)  # only if DataSpace rotates it
        return json_field(response, "access")

    def _exchange(self) -> str:
        """DataSpace's tokens for the browser token; it is never sent after a refusal."""
        if self._refused is not None:
            raise self._refused
        expires = _claims(self._browser_token).get("exp")
        if isinstance(expires, int | float) and self._clock() >= expires:
            when = datetime.fromtimestamp(expires, UTC).strftime("%Y-%m-%d %H:%M UTC")
            self._refused = SignInError(f"{SETTING} expired at {when}: {GET_A_FRESH_ONE}.")
            raise self._refused
        response = post_for_sign_in(
            self._http,
            f"{self._dataspace_url}/api/auth/keycloak/login/",
            json={"token": self._browser_token},
        )
        if response.is_redirect:
            raise SignInError(
                f"DataSpace's login sent us elsewhere (HTTP {response.status_code} to "
                f"{response.headers.get('location')}). DATASPACE_URL={self._dataspace_url} is "
                "probably the website, not the DataSpace API."
            )
        if response.status_code != httpx.codes.OK:
            self._refused = SignInError(_refusal(response))
            raise self._refused
        access = json_field(response, "access")
        self._keep_refresh(response)
        logger.info(
            "signed in to DataSpace with a browser token", dataspace_url=self._dataspace_url
        )
        return access

    def _keep_refresh(self, response: httpx.Response) -> None:
        try:
            refresh = response.json().get("refresh")
        except (ValueError, AttributeError):
            return
        if isinstance(refresh, str) and refresh:
            self._refresh = refresh


def token_email(browser_token: str) -> str | None:
    """The email a browser token names (read without checking it), to say who signs in."""
    email = _claims(browser_token.strip()).get("email")
    return email if isinstance(email, str) and email else None


def _never_asked() -> str:  # the base class's Keycloak step; _sign_in replaces it
    raise AssertionError("BrowserTokenAuth signs in with the browser token")


def _refusal(response: httpx.Response) -> str:
    try:
        said = response.json().get("error")
    except (ValueError, AttributeError):
        said = None
    message = f"DataSpace refused {SETTING} (HTTP {response.status_code})"
    message += f": {said[:ERROR_TEXT_LIMIT]}" if isinstance(said, str) and said else ""
    return f"{message}. It has probably expired: {GET_A_FRESH_ONE}."
