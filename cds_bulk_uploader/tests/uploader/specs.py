"""A fixed dataset and its files, as the runner would hand them to the mapper."""

from dataclasses import replace
from datetime import date
from pathlib import Path

from cds_uploader.specs import (
    ColumnSpec,
    DatasetSpec,
    DictionarySpec,
    FileSpec,
    MetadataEntry,
    NamedId,
)

SPEC = DatasetSpec(
    scraper_id="cpi-monthly",
    key="cpi-all-india",
    organization="civicdatalab",
    title="Consumer Price Index, All India (monthly)",
    description="Monthly Consumer Price Index for rural, urban and combined India, by item group.",
    tags=["prices", "inflation", "cpi"],
    license="GOVERNMENT_OPEN_DATA_LICENSE",
    access_type="PUBLIC",
    sectors=[NamedId(name="Economy", id="00000000-0000-4000-8000-000000000002")],
    geographies=[NamedId(name="India", id=1)],
    metadata=[
        MetadataEntry(label="Contact", id="1", value="Chief Data Officer, MoSPI"),
        MetadataEntry(
            label="Source", id="2", value="Ministry of Statistics and Programme Implementation"
        ),
        MetadataEntry(label="Source URL", id="3", value="https://example.gov.in/cpi"),
        MetadataEntry(label="Update Frequency", id="5", value="Monthly"),
        MetadataEntry(
            label="Source identifier", id="4", value="dataspace-scrapers/cpi-monthly/cpi-all-india"
        ),
    ],
    resource_name="CPI All India, {period}",
)


def file_spec(period: str, label: str, sha: str, size: int = 12_345, fmt: str = "XLSX") -> FileSpec:
    name = f"cpi-all-india_{period}.{fmt.lower()}"
    return FileSpec(
        dataset_key="cpi-all-india",
        period=period,
        period_label=label,
        part=None,
        path=Path("/runs/1/files") / name,
        file_name=name,
        sha256=sha * 64,
        size=size,
        format=fmt,
        source_url=f"https://example.gov.in/cpi/files/CPI_{label}.xlsx",
    )


FY24 = file_spec("FY2023-24", "2023-24", "a")
FY23 = file_spec("FY2022-23", "2022-23", "b")


# The same dataset with its columns described: Combined only from 2023-24, and a dictionary.
DICTIONARY = DictionarySpec(
    "cpi-all-india_dictionary.csv",
    "Data dictionary",
    "column_name,description,data_type,unit,allowed_values,is_key,notes\n"
    "Group,The item group.,text,,,true,\n",
    {"column_name": "The column's name.", "description": "What it holds."},
)
DESCRIBED = replace(
    SPEC,
    columns=[
        ColumnSpec("Group", "The item group."),
        ColumnSpec("Rural", "Index for rural India. Unit: index points."),
        ColumnSpec("Urban", "Index for urban India. Unit: index points."),
        ColumnSpec("Combined", "Index for India. Unit: index points.", date(2023, 4, 1)),
    ],
    dictionaries=[DICTIONARY],
)
