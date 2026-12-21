"""Signing in with a Keycloak access token copied from the browser (KEYCLOAK_ACCESS_TOKEN)."""

import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from cds_bulk import connection
from cds_bulk.browser_sign_in import BrowserTokenAuth, token_email
from cds_bulk.connection import MissingSettingsError, account_name, check_account_settings
from cds_bulk.settings import Settings
from cds_uploader.auth import SignInError
from tests.uploader.conftest import FakeClock, fake_jwt

URL = "https://dataspace.test"
LOGIN = f"{URL}/api/auth/keycloak/login/"
REFRESH = f"{URL}/api/auth/token/refresh/"
NOW = 1_000_000.0
BROWSER = fake_jwt(NOW + 300, email="someone@example.org")


def access(expires_in: float, clock: FakeClock) -> str:
    return fake_jwt(clock.now + expires_in, user_id=1)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def router():  # type: ignore[no-untyped-def]
    with respx.mock(assert_all_called=False) as mocked:
        yield mocked


def make_auth(clock: FakeClock, token: str = BROWSER) -> BrowserTokenAuth:
    return BrowserTokenAuth(URL, token, httpx.Client(), clock=clock)


def test_exchanges_the_browser_token_and_uses_dataspaces_access_token(
    router: respx.MockRouter, clock: FakeClock
) -> None:
    first = access(300, clock)
    login = router.post(LOGIN).respond(json={"access": first, "refresh": "r1", "user": {}})
    auth = make_auth(clock)

    assert auth.token() == first
    assert auth.token() == first  # reused while it is fresh
    assert login.call_count == 1
    assert json.loads(login.calls[0].request.content) == {"token": BROWSER}


def test_renews_with_the_refresh_token_and_never_resends_the_browser_token(
    router: respx.MockRouter, clock: FakeClock
) -> None:
    login = router.post(LOGIN).respond(
        json={"access": access(300, clock), "refresh": "r1", "user": {}}
    )
    second = access(600, clock)
    refresh = router.post(REFRESH).respond(json={"access": second})
    auth = make_auth(clock)
    auth.token()

    clock.now += 300 - 59  # within a minute of expiry
    assert auth.token() == second
    auth.forget()  # after a 401
    auth.token()
    clock.now += 3600  # long after the browser token itself expired

    auth.token()
    assert login.call_count == 1
    assert refresh.call_count == 3
    assert all(json.loads(c.request.content) == {"refresh": "r1"} for c in refresh.calls)


def test_keeps_a_rotated_refresh_token(router: respx.MockRouter, clock: FakeClock) -> None:
    router.post(LOGIN).respond(json={"access": access(300, clock), "refresh": "r1"})
    refresh = router.post(REFRESH).respond(json={"access": access(300, clock), "refresh": "r2"})
    auth = make_auth(clock)
    auth.token()
    auth.forget()
    auth.token()
    auth.forget()
    auth.token()

    sent = [json.loads(c.request.content)["refresh"] for c in refresh.calls]
    assert sent == ["r1", "r2"]


def test_a_refused_refresh_falls_back_to_a_still_valid_browser_token(
    router: respx.MockRouter, clock: FakeClock
) -> None:
    login = router.post(LOGIN).respond(json={"access": access(300, clock), "refresh": "r1"})
    router.post(REFRESH).respond(401, json={"detail": "Token is invalid or expired"})
    auth = make_auth(clock)
    auth.token()
    auth.forget()

    auth.token()
    assert login.call_count == 2


def test_an_ended_session_with_an_expired_browser_token_asks_for_a_fresh_one(
    router: respx.MockRouter, clock: FakeClock
) -> None:
    login = router.post(LOGIN).respond(json={"access": access(300, clock), "refresh": "r1"})
    router.post(REFRESH).respond(401, json={"detail": "Token is invalid or expired"})
    auth = make_auth(clock)
    auth.token()
    clock.now += 86_400

    with pytest.raises(SignInError, match="KEYCLOAK_ACCESS_TOKEN expired at") as refused:
        auth.token()
    assert "/api/auth/session" in str(refused.value)
    assert login.call_count == 1  # an expired token is not sent


def test_a_refused_browser_token_is_never_sent_twice(
    router: respx.MockRouter, clock: FakeClock
) -> None:
    login = router.post(LOGIN).respond(401, json={"error": "Invalid or expired token"})
    auth = make_auth(clock)

    for _ in range(3):
        with pytest.raises(SignInError) as refused:
            auth.token()
    message = str(refused.value)
    assert "DataSpace refused KEYCLOAK_ACCESS_TOKEN (HTTP 401): Invalid or expired token" in (
        message
    )
    assert "copy a fresh access_token" in message
    assert BROWSER not in message
    assert login.call_count == 1


def test_a_redirect_means_the_website_address(router: respx.MockRouter, clock: FakeClock) -> None:
    router.post(LOGIN).respond(302, headers={"location": "https://site.test/login"})
    with pytest.raises(SignInError, match="probably the website"):
        make_auth(clock).token()


def test_the_token_never_shows_in_the_settings() -> None:
    settings = Settings(_env_file=None, KEYCLOAK_ACCESS_TOKEN=SecretStr(BROWSER))  # type: ignore[call-arg]
    assert BROWSER not in repr(settings)


def test_only_the_dataspace_url_is_needed_with_a_browser_token() -> None:
    settings = Settings(_env_file=None, KEYCLOAK_ACCESS_TOKEN=SecretStr(f" {BROWSER}\n"))  # type: ignore[call-arg]
    with pytest.raises(MissingSettingsError) as missing:
        check_account_settings(settings)
    assert str(missing.value).startswith("set DATASPACE_URL in .env")
    check_account_settings(settings.model_copy(update={"dataspace_url": URL}))
    assert account_name(settings) == "someone@example.org"


def test_without_a_browser_token_the_password_settings_are_needed() -> None:
    settings = Settings(_env_file=None, DATASPACE_URL=URL, KEYCLOAK_ACCESS_TOKEN=SecretStr(" "))  # type: ignore[call-arg]
    with pytest.raises(MissingSettingsError, match="DATASPACE_PASSWORD"):
        check_account_settings(settings)
    assert token_email("not-a-jwt") is None


def test_open_client_signs_in_with_the_browser_token_over_the_password(
    router: respx.MockRouter,
) -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        DATASPACE_URL=URL,
        KEYCLOAK_URL="https://keycloak.test",
        KEYCLOAK_REALM="DataSpace",
        KEYCLOAK_CLIENT_ID="dataspace",
        DATASPACE_USERNAME="someone@example.org",
        DATASPACE_PASSWORD=SecretStr("not-a-real-password"),
        KEYCLOAK_ACCESS_TOKEN=SecretStr(fake_jwt(4_000_000_000, email="someone@example.org")),
    )
    keycloak = router.post(url__startswith="https://keycloak.test")
    login = router.post(LOGIN).respond(json={"access": fake_jwt(4_000_000_000), "refresh": "r"})
    graphql = router.post(f"{URL}/api/graphql").respond(json={"data": {"ok": True}})

    client = connection.open_client(settings)
    assert client.call("query Ok { ok }", {}) == {"ok": True}
    assert login.call_count == 1 and not keycloak.called
    assert graphql.calls[0].request.headers["authorization"].startswith("Bearer ")
