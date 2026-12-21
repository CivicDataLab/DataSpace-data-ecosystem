"""DataSpace's limits and CDL's policy block an upload; the data team's guidelines warn."""

from pathlib import Path

from tests.bulk.helpers import Batch, check, messages


def errors_of(tmp_path: Path, batch: Batch) -> list[str]:
    return messages(check(batch.write(tmp_path)), "error")


def warnings_of(tmp_path: Path, batch: Batch) -> list[str]:
    return messages(check(batch.write(tmp_path)), "warning")


def test_names_must_be_dataspace_names(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0].update(
        license="CC_BY_4_0", sector_1="Enviroment", sector_2="Health", geographies="Keral"
    )
    found = errors_of(tmp_path, batch)
    assert (
        "datasets!H2: DataSpace has no licence 'CC_BY_4_0' (did you mean 'CC_BY_4_0_ATTRIBUTION'?)"
        in found
    )
    assert any(m.startswith("datasets!I2:") and "Enviroment" in m for m in found)
    assert "datasets!L2: unknown geography 'Keral' (did you mean 'Kerala'?)" in found


def test_a_sector_given_twice(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0].update(sector_1="Health", sector_2="Health")
    assert "datasets!I2: a sector is named twice" in errors_of(tmp_path, batch)


def test_tags_three_to_eight_each_at_most_fifty_characters(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["tags"] = "rainfall; weather"
    assert "datasets!M2: 2 tags; 3 to 8 are needed" in errors_of(tmp_path, batch)
    batch.datasets[0]["tags"] = "rainfall; weather; " + "x" * 51
    assert any("is 51 characters; DataSpace keeps 50" in m for m in errors_of(tmp_path, batch))


def test_tag_style_warns(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["tags"] = "Rainfall; monsoon; monsoon; environment"
    found = warnings_of(tmp_path, batch)
    assert "datasets!M2: a tag is given twice" in found
    assert "datasets!M2: 'Rainfall': tags are lowercase" in found
    assert "datasets!M2: 'environment' is a sector; tags name narrower topics" in found


def test_web_addresses_and_dates(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0].update(source_website="example.org", date_of_creation="05-03-2024")
    batch.files[0]["source_url"] = "ftp://example.org/a.csv"
    found = errors_of(tmp_path, batch)
    assert "datasets!G2: 'example.org' is not a web address (start it with https://)" in found
    assert "datasets!U2: '05-03-2024' is not a date like 2024-01-31" in found
    assert "files!E2: 'ftp://example.org/a.csv' is not a web address (start it with https://)" in (
        found
    )
    # A blank source_url takes the dataset's website, whose problem is reported once.
    assert not any(m.startswith("files!E3") for m in found)


def test_resource_names_need_the_period_and_nothing_unknown(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["resource_name"] = "Rainfall"
    assert "datasets!V2: must contain {period}" in errors_of(tmp_path, batch)
    batch.datasets[0]["resource_name"] = "Rainfall {period} {year}"
    assert "datasets!V2: unknown placeholder {year}; use {period} and {part}" in errors_of(
        tmp_path, batch
    )


def test_title_limits(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["title"] = "Rainfall by district in Kerala, every year since records began"
    assert any(m.startswith("datasets!B2: 62 characters;") for m in warnings_of(tmp_path, batch))
    batch.datasets[0]["title"] = "R" * 301
    assert any(m.startswith("datasets!B2: 301 characters") for m in errors_of(tmp_path, batch))


def test_style_guidelines_only_warn(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0].update(
        title="Rainfall by district 2022.", summary="Too short.", method="m" * 401,
        caveats="\n".join(["A caveat."] * 6), frequency="yearly", smallest_unit="taluk",
        coverage_end="2023",
    )  # fmt: skip
    result = check(batch.write(tmp_path))
    assert result.ok, messages(result, "error")
    found = messages(result, "warning")
    assert "datasets!B2: no full stop at the end" in found
    assert any(m.startswith("datasets!B2: names a year") for m in found)
    assert "datasets!C2: 10 characters; the guidelines ask for 50 to 400" in found
    assert "datasets!D2: 401 characters; the guidelines ask for 400" in found
    assert any(m.startswith("datasets!E2: 6 caveats") for m in found)
    assert any(m.startswith("datasets!P2: 'yearly' is not one of") for m in found)
    assert any(m.startswith("datasets!N2: 'taluk'") for m in found)
    assert any(m.startswith("datasets!R2: only for a dataset that is not updated") for m in found)


def test_the_description_dataspace_keeps_is_at_most_1000_characters(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0].update(
        summary="A summary that is long enough. " * 12, method="M" * 390,
        caveats="\n".join(["C" * 190] * 5),
    )  # fmt: skip
    found = errors_of(tmp_path, batch)
    assert any(m.startswith("datasets!C2:") and "1,000" in m for m in found), found


def test_a_column_description_is_at_most_1000_characters_with_its_unit(tmp_path: Path) -> None:
    batch = Batch()
    batch.columns[1].update(description="d" * 995, unit="mm")
    found = errors_of(tmp_path, batch)
    assert "columns!C3: 1,005 characters with its unit; DataSpace keeps 1,000" in found


def test_undescribed_and_untyped_columns_warn(tmp_path: Path) -> None:
    batch = Batch()
    batch.columns[0].update(description=None, key=None, type=None)
    found = warnings_of(tmp_path, batch)
    assert any(m.startswith("columns!C2: no description yet") for m in found)
