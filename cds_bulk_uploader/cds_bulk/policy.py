"""
dataspace/policy.yaml — what CDL requires on every dataset, and the organisation it goes to.
The same file as DataSpace-Scrapers', plus the prefix of our source identifiers.
"""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

KEBAB_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
AccessType = Literal["PUBLIC", "PRIVATE", "RESTRICTED"]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    organization: Annotated[str, Field(pattern=KEBAB_PATTERN)]
    required_metadata: list[str]
    min_sectors: int = Field(1, ge=0)
    max_sectors: int = Field(3, ge=1)
    min_geographies: int = Field(1, ge=0)
    min_tags: int = Field(1, ge=0)
    max_tags: int = Field(8, ge=1)
    contact_email: Annotated[str, Field(pattern=EMAIL_PATTERN)] | None = None
    access_types: list[AccessType] = Field(default_factory=lambda: list[AccessType](["PUBLIC"]))
    source_identifier_label: str = "Source identifier"
    source_identifier_prefix: Annotated[str, Field(pattern=KEBAB_PATTERN)] = "dataspace-bulk"


def load_policy(path: Path) -> Policy:
    return Policy.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
