"""
The one place settings are read: the environment, then the repository's gitignored .env.

The names are DataSpace-Scrapers' own, so the same .env works in both repositories.
.env.example lists every setting. Secrets (the password, a Keycloak client secret, a browser's
Keycloak access token) are held as
SecretStr, so printing the settings never shows them.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from cds_bulk.paths import DEFAULT_STORE, ENV_FILE, REPO_ROOT, RUNS_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    # DataSpace's API (not its website), the Keycloak client people sign in through (CDL's:
    # https://auth.civicdatalab.in, realm DataSpace, client dataspace), and your own account.
    dataspace_url: str | None = Field(None, validation_alias="DATASPACE_URL")
    keycloak_url: str | None = Field(None, validation_alias="KEYCLOAK_URL")
    keycloak_realm: str | None = Field(None, validation_alias="KEYCLOAK_REALM")
    keycloak_client_id: str | None = Field(None, validation_alias="KEYCLOAK_CLIENT_ID")
    keycloak_client_secret: SecretStr | None = Field(
        None, validation_alias="KEYCLOAK_CLIENT_SECRET"
    )
    dataspace_username: str | None = Field(None, validation_alias="DATASPACE_USERNAME")
    dataspace_password: SecretStr | None = Field(None, validation_alias="DATASPACE_PASSWORD")
    # Instead of the password: a Keycloak access token copied from the browser after signing in
    # on DataSpace's website (/api/auth/session). When set, it is used and the password is not.
    keycloak_access_token: SecretStr | None = Field(None, validation_alias="KEYCLOAK_ACCESS_TOKEN")

    # What this machine put on DataSpace: dataset and resource ids, file fingerprints, and the
    # record of calls that keeps it under DataSpace's hourly limit.
    ledger_path: Path = Field(DEFAULT_STORE, validation_alias="CDS_LEDGER_PATH")
    # Where each preview and upload writes its folder (preview.md, the calls, results.csv).
    runs_dir: Path = Field(RUNS_DIR, validation_alias="CDS_RUNS_DIR")
    # DataSpace allows 1,000 POSTs an hour per IP address (reads included); stay under it.
    posts_per_hour: int = Field(900, ge=1, validation_alias="DATASPACE_POSTS_PER_HOUR")
    # Larger files are checked but held for a person to upload on DataSpace's website.
    max_upload_mb: int = Field(50, ge=1, validation_alias="DATASPACE_MAX_UPLOAD_MB")

    @field_validator("ledger_path", "runs_dir")
    @classmethod
    def _from_the_repository(cls, value: Path) -> Path:
        """A relative path is taken from the repository, wherever cds-bulk is run from."""
        return value if value.is_absolute() else REPO_ROOT / value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Reads the settings once per process."""
    env_file = ENV_FILE if ENV_FILE.is_file() else None
    return Settings(_env_file=env_file)
