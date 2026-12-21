"""
Signing in to Keycloak with an account's email and password, against a mocked Keycloak: the
requests carry exactly what Keycloak needs, a session is renewed while it lives and replaced
with a new sign-in when it ends, and every refusal says what a person should check — never
with the password, a token or the client secret in it.
"""

import urllib.parse
from dataclasses import replace

import httpx
import pytest
import respx

from cds_uploader.auth import SignInError
from cds_uploader.keycloak import Credentials, KeycloakSession
from tests.uploader.conftest import KEYCLOAK_CLIENT, TOKEN_URL

CDO = Credentials(username="cdo@civicdatalab.in", password="pa55word")
SIGNED_IN = httpx.Response(200, json={"access_token": "kc-1", "refresh_token": "refresh-1"})


def form(request: httpx.Request) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(request.content.decode()))


def session(**changes: object) -> KeycloakSession:
    return KeycloakSession(replace(KEYCLOAK_CLIENT, **changes), CDO, httpx.Client())  # type: ignore[arg-type]


def refusal(status: int, error: str, description: str = "") -> httpx.Response:
    return httpx.Response(status, json={"error": error, "error_description": description})


def test_signs_in_with_the_email_and_password() -> None:
    with respx.mock() as router:
        route = router.post(TOKEN_URL).mock(return_value=SIGNED_IN)
        token = session().access_token()

    assert token == "kc-1"
    assert form(route.calls.last.request) == {
        "grant_type": "password",
        "username": "cdo@civicdatalab.in",
        "password": "pa55word",
        "client_id": "scrapers",
        "scope": "openid",
    }


def test_renews_while_the_session_lives_and_signs_in_again_when_it_ends() -> None:
    with respx.mock() as router:
        route = router.post(TOKEN_URL)
        route.side_effect = [
            SIGNED_IN,
            httpx.Response(200, json={"access_token": "kc-2", "refresh_token": "refresh-2"}),
            refusal(400, "invalid_grant", "Session not active"),
            httpx.Response(200, json={"access_token": "kc-3", "refresh_token": "refresh-3"}),
        ]
        keycloak = session()
        tokens = [keycloak.access_token(), keycloak.access_token(), keycloak.access_token()]

    assert tokens == ["kc-1", "kc-2", "kc-3"]
    sent = [form(call.request) for call in route.calls]
    assert [s["grant_type"] for s in sent] == [
        "password",
        "refresh_token",
        "refresh_token",
        "password",
    ]
    assert sent[1]["refresh_token"] == "refresh-1"


def test_a_refused_password_names_the_settings_and_keycloaks_reason_but_not_the_password() -> None:
    with respx.mock() as router:
        router.post(TOKEN_URL).mock(
            return_value=refusal(401, "invalid_grant", "Invalid user credentials")
        )

        with pytest.raises(SignInError) as error:
            session().access_token()

    message = str(error.value)
    assert "DATASPACE_USERNAME and DATASPACE_PASSWORD" in message
    assert "Invalid user credentials" in message
    assert "pa55word" not in message


def test_a_refused_password_is_not_tried_again_in_the_same_process() -> None:
    with respx.mock() as router:
        route = router.post(TOKEN_URL).mock(return_value=refusal(401, "invalid_grant"))
        keycloak = session()
        for _ in range(3):
            with pytest.raises(SignInError):
                keycloak.access_token()

    assert route.call_count == 1


def test_a_client_without_password_sign_in_says_what_the_keycloak_admins_must_switch_on() -> None:
    with respx.mock() as router:
        router.post(TOKEN_URL).mock(return_value=refusal(400, "unauthorized_client"))

        with pytest.raises(SignInError) as error:
            session().access_token()

    assert "'scrapers'" in str(error.value)
    assert "Direct access grants" in str(error.value)


def test_an_unknown_client_or_wrong_secret_points_at_the_client_settings() -> None:
    with respx.mock() as router:
        router.post(TOKEN_URL).mock(return_value=refusal(401, "invalid_client"))

        with pytest.raises(SignInError, match="KEYCLOAK_CLIENT_ID"):
            session(client_secret="s3cret").access_token()


def test_a_confidential_client_also_sends_its_secret() -> None:
    with respx.mock() as router:
        route = router.post(TOKEN_URL).mock(return_value=SIGNED_IN)
        session(client_secret="s3cret").access_token()

    assert form(route.calls.last.request)["client_secret"] == "s3cret"


def test_a_keycloak_outage_is_tried_again_next_time_and_names_the_status() -> None:
    with respx.mock() as router:
        route = router.post(TOKEN_URL)
        route.side_effect = [httpx.Response(503), SIGNED_IN]
        keycloak = session(client_secret="s3cret")

        with pytest.raises(SignInError) as error:
            keycloak.access_token()
        assert keycloak.access_token() == "kc-1"

    assert "HTTP 503" in str(error.value)
    assert "s3cret" not in str(error.value)


def test_secrets_never_show_when_printed() -> None:
    assert "pa55word" not in repr(CDO)
    assert "s3cret" not in repr(replace(KEYCLOAK_CLIENT, client_secret="s3cret"))


def test_the_caller_hears_of_a_refused_password_once_and_of_a_sign_in() -> None:
    heard: list[str] = []
    with respx.mock() as router:
        router.post(TOKEN_URL).mock(return_value=refusal(401, "invalid_grant", "Invalid user"))
        refused = KeycloakSession(
            KEYCLOAK_CLIENT, CDO, httpx.Client(),
            on_refused=lambda: heard.append("refused"), on_signed_in=lambda: heard.append("in"),
        )  # fmt: skip
        for _ in range(2):
            with pytest.raises(SignInError):
                refused.access_token()

    with respx.mock() as router:
        router.post(TOKEN_URL).mock(return_value=SIGNED_IN)
        KeycloakSession(
            KEYCLOAK_CLIENT, CDO, httpx.Client(), on_signed_in=lambda: heard.append("in")
        ).access_token()

    assert heard == ["refused", "in"]


def test_a_keycloak_outage_is_not_a_refused_password() -> None:
    heard: list[str] = []
    with respx.mock() as router:
        router.post(TOKEN_URL).mock(return_value=httpx.Response(503))
        keycloak = KeycloakSession(
            KEYCLOAK_CLIENT, CDO, httpx.Client(), on_refused=lambda: heard.append("refused")
        )
        with pytest.raises(SignInError):
            keycloak.access_token()

    assert heard == []
