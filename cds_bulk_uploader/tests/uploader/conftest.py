import base64
import json

import httpx
import pytest
import respx

from cds_uploader.auth import DataSpaceAuth
from cds_uploader.keycloak import KeycloakClient

DATASPACE = "https://dataspace.test"
KEYCLOAK = "https://keycloak.test"
TOKEN_URL = f"{KEYCLOAK}/realms/dataspace/protocol/openid-connect/token"
LOGIN_URL = f"{DATASPACE}/api/auth/keycloak/login/"
GRAPHQL_URL = f"{DATASPACE}/api/graphql"
KEYCLOAK_CLIENT = KeycloakClient(keycloak_url=KEYCLOAK, realm="dataspace", client_id="scrapers")


def fake_jwt(expires_at: float, **claims: object) -> str:
    def part(data: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part({'exp': expires_at, **claims})}.sig"


class FakeClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def mock_sign_in(clock: FakeClock):  # type: ignore[no-untyped-def]
    with respx.mock(assert_all_called=False) as router:
        router.post(LOGIN_URL).respond(
            json={"access": fake_jwt(clock.now + 3600), "refresh": "r", "user": {}}
        )
        yield router


@pytest.fixture
def auth(clock: FakeClock) -> DataSpaceAuth:
    return DataSpaceAuth(DATASPACE, lambda: "kc-token", httpx.Client(), clock=clock)
