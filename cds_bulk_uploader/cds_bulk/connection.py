"""
DataSpace clients built from the settings, or a plain list of the settings still missing.

The signed-in client acts as the account in DATASPACE_USERNAME and DATASPACE_PASSWORD (your
own), signing in through Keycloak and again whenever Keycloak ends the session. When
KEYCLOAK_ACCESS_TOKEN is set it signs in with that browser token instead
(cds_bulk/browser_sign_in.py), and the Keycloak and password settings are not needed. The public
client never signs in: it reads what DataSpace shows anyone (the reference lists).
Adapted from DataSpace-Scrapers' cds_runner/dataspace_connection.py.
"""

from collections.abc import Callable

import httpx

from cds_bulk.browser_sign_in import BrowserTokenAuth, token_email
from cds_bulk.settings import Settings
from cds_uploader.auth import DataSpaceAuth
from cds_uploader.graphql import DataSpaceClient
from cds_uploader.keycloak import Credentials, KeycloakClient, KeycloakSession


class MissingSettingsError(Exception):
    """A setting needed to reach DataSpace is not set."""


def check_account_settings(settings: Settings) -> None:
    """Raises MissingSettingsError naming every setting signing in still needs."""
    required: dict[str, object]
    if _browser_token(settings):
        required = {"DATASPACE_URL": settings.dataspace_url}
    else:
        required = {
            "DATASPACE_URL": settings.dataspace_url,
            "KEYCLOAK_URL": settings.keycloak_url,
            "KEYCLOAK_REALM": settings.keycloak_realm,
            "KEYCLOAK_CLIENT_ID": settings.keycloak_client_id,
            "DATASPACE_USERNAME": settings.dataspace_username,
            "DATASPACE_PASSWORD": settings.dataspace_password,
        }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise MissingSettingsError(
            f"set {', '.join(missing)} in .env to reach DataSpace (.env.example lists them)"
        )


def open_client(
    settings: Settings, before_post: Callable[[], None] | None = None
) -> DataSpaceClient:
    """A DataSpace client signed in as the configured account."""
    check_account_settings(settings)
    browser_token = _browser_token(settings)
    if browser_token:
        assert settings.dataspace_url
        http = httpx.Client(follow_redirects=False)
        browser_auth = BrowserTokenAuth(settings.dataspace_url, browser_token, http)
        return DataSpaceClient(settings.dataspace_url, browser_auth, http, before_post=before_post)
    assert settings.dataspace_url and settings.keycloak_url and settings.keycloak_realm
    assert settings.keycloak_client_id and settings.dataspace_username
    assert settings.dataspace_password
    secret = settings.keycloak_client_secret
    keycloak = KeycloakClient(
        keycloak_url=settings.keycloak_url,
        realm=settings.keycloak_realm,
        client_id=settings.keycloak_client_id,
        client_secret=secret.get_secret_value() if secret else None,
    )
    account = Credentials(
        settings.dataspace_username, settings.dataspace_password.get_secret_value()
    )
    http = httpx.Client(follow_redirects=False)
    session = KeycloakSession(keycloak, account, http)
    auth = DataSpaceAuth(settings.dataspace_url, session.access_token, http)
    return DataSpaceClient(settings.dataspace_url, auth, http, before_post=before_post)


def account_name(settings: Settings) -> str:
    """Who the upload signs in as, for messages: the browser token's email, or the username."""
    browser_token = _browser_token(settings)
    if browser_token:
        return token_email(browser_token) or "the account in KEYCLOAK_ACCESS_TOKEN"
    return settings.dataspace_username or "(no DATASPACE_USERNAME)"


def _browser_token(settings: Settings) -> str | None:
    token = settings.keycloak_access_token
    value = token.get_secret_value().strip() if token else ""
    return value or None


def open_public_client(settings: Settings) -> DataSpaceClient:
    """A DataSpace client that never signs in."""
    if not settings.dataspace_url:
        raise MissingSettingsError("set DATASPACE_URL in .env to reach DataSpace")
    return DataSpaceClient(settings.dataspace_url, None, httpx.Client(follow_redirects=False))
