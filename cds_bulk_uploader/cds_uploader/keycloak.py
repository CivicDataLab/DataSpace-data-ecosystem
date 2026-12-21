"""
KeycloakSession — Keycloak tokens for one DataSpace account, from its email and password.

It signs in with the password (Keycloak's password grant, the way DataSpace's own SDK signs
in), then renews with the refresh token Keycloak handed back for as long as that session
lives. When Keycloak ends the session (CDL's idle and maximum limits, the 15 to 20 minutes after
which the website signs people out), it signs in with the password again, so nothing expires
for good and nobody has to approve anything. The refresh token lives only in memory, for the
life of the process.

A password Keycloak refuses is not tried again by the same process: a run with many datasets
would otherwise send it once per dataset, and repeated failures can make Keycloak lock the
account. The caller can hear of it (on_refused, once) and of every sign-in with the password
that works (on_signed_in): the server keeps a sign-in stop from one to the other. Refusals
say what a person should check and repeat Keycloak's own reason; they never carry the
password, a token or the client secret.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from cds_uploader.auth import SignInError, json_field, post_for_sign_in

SCOPE = "openid"
REASON_LIMIT = 200  # characters of Keycloak's own reason kept in our message


@dataclass(frozen=True)
class KeycloakClient:
    """The Keycloak client the account signs in through; a public client has no secret."""

    keycloak_url: str
    realm: str
    client_id: str
    client_secret: str | None = field(default=None, repr=False)

    @property
    def token_url(self) -> str:
        base = self.keycloak_url.rstrip("/")
        return f"{base}/realms/{self.realm}/protocol/openid-connect/token"

    def credentials(self) -> dict[str, str]:
        if self.client_secret:
            return {"client_id": self.client_id, "client_secret": self.client_secret}
        return {"client_id": self.client_id}


@dataclass(frozen=True)
class Credentials:
    """The DataSpace account uploads run as: its email (or username) and password."""

    username: str
    password: str = field(repr=False)


class KeycloakSession:
    """Hands out fresh Keycloak access tokens for one account."""

    def __init__(
        self,
        keycloak: KeycloakClient,
        credentials: Credentials,
        http: httpx.Client,
        on_refused: Callable[[], None] | None = None,
        on_signed_in: Callable[[], None] | None = None,
    ) -> None:
        self._keycloak = keycloak
        self._credentials = credentials
        self._http = http
        self._on_refused = on_refused or (lambda: None)
        self._on_signed_in = on_signed_in or (lambda: None)
        self._refresh_token: str | None = None
        self._refused: SignInError | None = None

    def access_token(self) -> str:
        """Renewed while Keycloak's session lives, else from a new sign-in with the password."""
        if self._refused is not None:
            raise self._refused
        if self._refresh_token:
            response = self._post(
                {"grant_type": "refresh_token", "refresh_token": self._refresh_token}
            )
            if response.status_code == httpx.codes.OK:
                return self._keep(response)
            self._refresh_token = None  # the session ended: sign in with the password again
        response = self._post(
            {
                "grant_type": "password",
                "username": self._credentials.username,
                "password": self._credentials.password,
                "scope": SCOPE,
            }
        )
        if response.status_code != httpx.codes.OK:
            error = SignInError(_refusal(response, self._keycloak.client_id))
            if _error_code(response) in ("invalid_grant", "unauthorized_client", "invalid_client"):
                self._refused = error  # never send a refused password twice
                self._on_refused()
            raise error
        token = self._keep(response)
        self._on_signed_in()
        return token

    def _post(self, form: dict[str, str]) -> httpx.Response:
        return post_for_sign_in(
            self._http, self._keycloak.token_url, data={**form, **self._keycloak.credentials()}
        )

    def _keep(self, response: httpx.Response) -> str:
        refresh = _answer(response).get("refresh_token")
        self._refresh_token = refresh if isinstance(refresh, str) and refresh else None
        return json_field(response, "access_token")


def _refusal(response: httpx.Response, client_id: str) -> str:
    """What to check when Keycloak turns the sign-in away, with Keycloak's own reason."""
    reason = str(_answer(response).get("error_description") or "")[:REASON_LIMIT]
    said = f" Keycloak said: {reason}." if reason else ""
    match _error_code(response):
        case "invalid_grant":
            return (
                "Keycloak refused the sign-in: check DATASPACE_USERNAME and DATASPACE_PASSWORD "
                "(the email and password the account uses on DataSpace's website), and that the "
                f"account can sign in there.{said}"
            )
        case "unauthorized_client":
            return (
                f"Keycloak's client '{client_id}' does not allow signing in with a password: ask "
                f"the Keycloak admins to switch on 'Direct access grants' for it.{said}"
            )
        case "invalid_client":
            return (
                f"Keycloak does not accept the client '{client_id}': check KEYCLOAK_CLIENT_ID, and "
                f"KEYCLOAK_CLIENT_SECRET if the client is confidential.{said}"
            )
        case code:
            detail = f": {code}" if code else ""
            return f"Keycloak refused the sign-in (HTTP {response.status_code}{detail}).{said}"


def _answer(response: httpx.Response) -> dict[str, Any]:
    """Keycloak's JSON answer, or an empty one when it is not JSON."""
    try:
        answer = response.json()
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _error_code(response: httpx.Response) -> str | None:
    code = _answer(response).get("error")
    return code if isinstance(code, str) else None
