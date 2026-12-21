import json

import httpx
import pytest
import respx

from cds_uploader.auth import DataSpaceAuth, SignInError
from tests.uploader.conftest import DATASPACE, LOGIN_URL, FakeClock, fake_jwt


def test_exchanges_a_keycloak_token_for_a_dataspace_token(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth
) -> None:
    token = auth.token()

    [login_call] = mock_sign_in.calls
    assert json.loads(login_call.request.content) == {"token": "kc-token"}
    assert token.count(".") == 2


def test_reuses_the_token_until_a_minute_before_it_expires(
    mock_sign_in: respx.MockRouter, auth: DataSpaceAuth, clock: FakeClock
) -> None:
    first = auth.token()
    clock.now += 3600 - 61
    assert auth.token() == first
    assert len(mock_sign_in.calls) == 1

    clock.now += 2
    auth.token()

    assert len(mock_sign_in.calls) == 2


def test_asks_for_a_fresh_keycloak_token_at_every_sign_in(
    mock_sign_in: respx.MockRouter, clock: FakeClock
) -> None:
    asked: list[str] = []

    def keycloak_token() -> str:
        asked.append("asked")
        return "kc-token"

    auth = DataSpaceAuth(DATASPACE, keycloak_token, httpx.Client(), clock=clock)
    auth.token()
    auth.forget()
    auth.token()

    assert len(asked) == 2
    assert len(mock_sign_in.calls) == 2


def test_a_keycloak_sign_in_problem_reaches_the_caller_unchanged(clock: FakeClock) -> None:
    def expired() -> str:
        raise SignInError("check DATASPACE_USERNAME and DATASPACE_PASSWORD")

    auth = DataSpaceAuth(DATASPACE, expired, httpx.Client(), clock=clock)

    with pytest.raises(SignInError, match="DATASPACE_PASSWORD"):
        auth.token()


def test_a_dataspace_refusal_of_a_token_without_email_says_to_add_one(clock: FakeClock) -> None:
    keycloak_token = fake_jwt(clock.now + 300, preferred_username="cdo")
    with respx.mock() as router:
        router.post(LOGIN_URL).respond(
            500, json={"error": "Failed to synchronize user information"}
        )
        auth = DataSpaceAuth(DATASPACE, lambda: keycloak_token, httpx.Client(), clock=clock)

        with pytest.raises(SignInError) as error:
            auth.token()

    message = str(error.value)
    assert "(HTTP 500): Failed to synchronize user information." in message
    assert "The Keycloak token carries no email" in message
    assert keycloak_token not in message


def test_a_dataspace_refusal_of_a_token_with_email_shows_only_dataspace_reason(
    clock: FakeClock,
) -> None:
    keycloak_token = fake_jwt(clock.now + 300, email="cdo@example.org")
    with respx.mock() as router:
        router.post(LOGIN_URL).respond(401, json={"error": "Invalid or expired token"})
        auth = DataSpaceAuth(DATASPACE, lambda: keycloak_token, httpx.Client(), clock=clock)

        with pytest.raises(SignInError) as error:
            auth.token()

    assert str(error.value) == (
        "DataSpace refused the Keycloak token (HTTP 401): Invalid or expired token."
    )


def test_a_redirected_login_blames_the_dataspace_url_not_the_email(clock: FakeClock) -> None:
    with respx.mock() as router:
        router.post(LOGIN_URL).respond(308, headers={"location": "/api/auth/keycloak/login"})
        auth = DataSpaceAuth(DATASPACE, lambda: "kc", httpx.Client(), clock=clock)

        with pytest.raises(SignInError) as error:
            auth.token()

    message = str(error.value)
    assert "HTTP 308 to /api/auth/keycloak/login" in message
    assert f"DATASPACE_URL={DATASPACE}" in message
    assert "email" not in message


def test_a_token_without_an_expiry_is_kept_for_five_minutes(clock: FakeClock) -> None:
    with respx.mock() as router:
        login = router.post(LOGIN_URL).respond(json={"access": "opaque-token"})
        auth = DataSpaceAuth(DATASPACE, lambda: "kc", httpx.Client(), clock=clock)

        auth.token()
        clock.now += 299 - 60
        auth.token()
        assert login.call_count == 1
        clock.now += 2
        auth.token()

    assert login.call_count == 2
