"""
Turns checked workbook rows into what the uploader sends: one DatasetSpec per dataset and one
FileSpec per file.

  - The organisation is policy.yaml's (CivicDataLab's); access is PUBLIC.
  - The description is written from the workbook's columns (description.py).
  - Sector and geography names become DataSpace ids from dataspace/reference.json.
  - The metadata items: Source Website, Date of Creation of Dataset when given, and the
    Source identifier <prefix>/<project>/<dataset key> (dataspace-bulk/...), which is how a
    later upload, from this machine or another, finds the dataset again.
  - Described columns become what DataSpace shows beside each column (for the periods whose
    files have it) and the dataset's data dictionary.
  - Each file is uploaded under the name <dataset key>_<period>[_<part>].<ext>, whatever it
    is called on disk: crash recovery and adoption find a dataset's resources on DataSpace by
    that name (staging.py copies files to it just before sending).

rules.py has already refused unknown names, so meeting one here is a bug: SpecError.
"""

from cds_bulk.batch import Batch, DatasetRow
from cds_bulk.columns import column_text, described
from cds_bulk.description import render_description
from cds_bulk.file_checks import CheckedFile
from cds_bulk.policy import Policy
from cds_bulk.rules import DATE_OF_CREATION_LABEL, SOURCE_WEBSITE_LABEL, metadata_item
from cds_runner.dictionary import ColumnConfig, build_dictionaries
from cds_runner.reference import Reference
from cds_toolkit.periods import parse_canonical
from cds_uploader.specs import ColumnSpec, DatasetSpec, FileSpec, MetadataEntry, NamedId

ACCESS_TYPE = "PUBLIC"


class SpecError(Exception):
    """The workbook names something the reference snapshot does not know (run check)."""


def source_identifier(policy: Policy, project: str, dataset_key: str) -> str:
    return f"{policy.source_identifier_prefix}/{project}/{dataset_key}"


def upload_file_name(dataset_key: str, period: str, part: str | None, extension: str) -> str:
    """The name a file is uploaded under: <dataset key>_<period>[_<part>].<ext>."""
    return f"{dataset_key}_{period}{f'_{part}' if part else ''}.{extension.lower()}"


def build_specs(
    batch: Batch, checked: list[CheckedFile], reference: Reference, policy: Policy
) -> tuple[list[DatasetSpec], list[FileSpec]]:
    """Every dataset's spec, in workbook order, and the specs of the files that passed."""
    specs = [build_dataset_spec(batch, dataset, reference, policy) for dataset in batch.datasets]
    files = [file_spec(file) for file in checked]
    return specs, files


def build_dataset_spec(
    batch: Batch, dataset: DatasetRow, reference: Reference, policy: Policy
) -> DatasetSpec:
    description = render_description(dataset, reference, policy)
    entries = [_entry(reference, SOURCE_WEBSITE_LABEL, dataset.source_website)]
    if dataset.date_of_creation:
        entries.append(_entry(reference, DATE_OF_CREATION_LABEL, dataset.date_of_creation))
    entries.append(
        _entry(
            reference,
            policy.source_identifier_label,
            source_identifier(policy, batch.project, dataset.key),
        )
    )
    columns = described(batch.columns_of(dataset.key))
    return DatasetSpec(
        scraper_id=batch.project,
        key=dataset.key,
        organization=policy.organization,
        title=dataset.title.strip(),
        description=description.html,
        tags=dataset.tags,
        license=dataset.license,
        access_type=ACCESS_TYPE,
        sectors=[NamedId(name=name, id=_sector_id(reference, name)) for name in dataset.sectors],
        geographies=[
            NamedId(name=name, id=_geography_id(reference, name)) for name in dataset.geographies
        ],
        metadata=entries,
        resource_name=dataset.resource_name,
        description_preview=description.markdown,
        columns=[
            ColumnSpec(
                column.name,
                column_text(column),
                parse_canonical(column.first_period).start if column.first_period else None,
                parse_canonical(column.last_period).end if column.last_period else None,
            )
            for column in columns
        ],
        dictionaries=build_dictionaries(dataset.key, list[ColumnConfig](columns)),
    )


def file_spec(file: CheckedFile) -> FileSpec:
    row = file.row
    return FileSpec(
        dataset_key=row.dataset_key,
        period=row.period,
        period_label=parse_canonical(row.period).label,
        part=row.part,
        path=row.path,
        file_name=upload_file_name(row.dataset_key, row.period, row.part, file.extension),
        sha256=file.sha256,
        size=file.size,
        format=file.format,
        source_url=row.source_url,
    )


def _entry(reference: Reference, label: str, value: str) -> MetadataEntry:
    item = metadata_item(reference, label)
    if item is None:
        raise SpecError(f"metadata item '{label}' is unknown, switched off or ambiguous")
    return MetadataEntry(label=item.label, id=item.id, value=value)


def _sector_id(reference: Reference, name: str) -> str:
    sector = reference.sector(name)
    if sector is None:
        raise SpecError(f"unknown sector '{name}'")
    return sector.id


def _geography_id(reference: Reference, name: str) -> int:
    matches = reference.geographies_named(name)
    if len(matches) != 1:
        raise SpecError(f"geography '{name}' matches {len(matches)} DataSpace entries")
    return matches[0].id
