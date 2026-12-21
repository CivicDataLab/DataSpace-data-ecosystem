"""The cds-bulk command: what each command prints, refuses and writes."""

import re
from pathlib import Path

import httpx
import pytest
import respx
from click.testing import CliRunner, Result
from pydantic import SecretStr

from cds_bulk import cli, connection
from cds_bulk.settings import Settings
from cds_runner.reference import Reference
from tests.bulk.helpers import POLICY, REFERENCE, Batch, FakeDataSpace, two_datasets

URL = "https://dataspace.test"
LIVE = REFERENCE.model_copy(update={"source": "live", "dataspace_url": URL})


class Env:
    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder = folder
        self.monkeypatch = monkeypatch
        self.settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            DATASPACE_URL=URL,
            KEYCLOAK_URL="https://keycloak.test",
            KEYCLOAK_REALM="DataSpace",
            KEYCLOAK_CLIENT_ID="dataspace",
            DATASPACE_USERNAME="someone@example.org",
            DATASPACE_PASSWORD=SecretStr("not-a-real-password"),
            CDS_LEDGER_PATH=folder / "store" / "ledger.db",
            CDS_RUNS_DIR=folder / "runs",
        )
        self.dataspace = FakeDataSpace()
        self.use(LIVE)
        monkeypatch.setattr(cli, "_settings", lambda: self.settings)
        monkeypatch.setattr(cli, "_policy", lambda: POLICY)
        monkeypatch.setattr(cli, "open_client", self._open_client)

    def use(self, reference: Reference) -> None:
        self.monkeypatch.setattr(cli, "_reference", lambda: reference)

    def _open_client(self, settings: Settings, before_post: object = None) -> FakeDataSpace:
        cli.check_account_settings(settings)
        return self.dataspace

    def run(self, *args: str, answer: str | None = None) -> Result:
        return CliRunner().invoke(cli.main, list(args), input=answer, catch_exceptions=False)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    return Env(tmp_path, monkeypatch)


def test_template(env: Env) -> None:
    out = env.folder / "new.xlsx"
    result = env.run("template", str(out))
    assert result.exit_code == 0 and out.is_file()
    assert env.run("template", str(out)).exit_code != 0  # never overwritten by surprise
    assert env.run("template", str(out), "--force").exit_code == 0
    assert "an .xlsx file" in env.run("template", str(env.folder / "x.xls")).output


def test_check_passes_a_good_workbook(env: Env) -> None:
    result = env.run("check", str(Batch().write(env.folder)))
    assert result.exit_code == 0, result.output
    assert "1 dataset(s), 2 file(s), 2 column(s) described: 0 error(s), 0 warning(s)." in (
        result.output
    )


def test_check_lists_every_problem_and_fails(env: Env) -> None:
    batch = Batch()
    batch.files[0]["period"] = "22"
    batch.datasets[0]["tags"] = "rainfall"
    result = env.run("check", str(batch.write(env.folder)))
    assert result.exit_code == 1
    assert "✗ files!C2: '22' is not a period" in result.output
    assert "✗ datasets!M2: 1 tags; 3 to 8 are needed" in result.output


def test_preview_writes_the_run_folder(env: Env) -> None:
    result = env.run("preview", str(Batch().write(env.folder)))
    assert result.exit_code == 0, result.output
    assert "1 dataset(s), 2 file(s) to send in about 15 call(s)" in result.output
    [preview] = list((env.folder / "runs" / "test-project").glob("*/preview.md"))
    assert "Rainfall by district" in preview.read_text(encoding="utf-8")
    assert env.dataspace.calls == []


def test_upload_refuses_an_example_reference(env: Env) -> None:
    env.use(REFERENCE)
    result = env.run("upload", str(Batch().write(env.folder)), "--yes")
    assert result.exit_code != 0
    assert "is an example; run `cds-bulk reference refresh` first" in result.output
    assert env.dataspace.calls == []


def test_upload_refuses_a_reference_from_another_dataspace(env: Env) -> None:
    env.use(LIVE.model_copy(update={"dataspace_url": "https://dev.api.example.test"}))
    result = env.run("upload", str(Batch().write(env.folder)), "--yes")
    assert result.exit_code != 0
    assert "was read from https://dev.api.example.test, not https://dataspace.test" in (
        result.output
    )
    assert env.dataspace.calls == []


def test_upload_names_missing_settings_without_showing_secrets(env: Env) -> None:
    env.settings = env.settings.model_copy(update={"dataspace_username": None})
    result = env.run("upload", str(Batch().write(env.folder)), "--yes")
    assert result.exit_code != 0
    assert "set DATASPACE_USERNAME in .env" in result.output
    assert "not-a-real-password" not in result.output
    assert env.dataspace.calls == []


def test_upload_refuses_a_workbook_with_errors(env: Env) -> None:
    batch = Batch()
    batch.datasets[0]["license"] = "NOPE"
    result = env.run("upload", str(batch.write(env.folder)), "--yes")
    assert result.exit_code != 0
    assert "fix the errors above first; nothing was sent" in result.output
    assert env.dataspace.calls == []


def test_upload_asks_first_and_no_sends_nothing(env: Env) -> None:
    result = env.run("upload", str(Batch().write(env.folder)), answer="n\n")
    assert "Send 2 file(s) for 1 dataset(s) of 'test-project' to https://dataspace.test" in (
        result.output
    )
    assert "as someone@example.org?" in result.output
    assert "Nothing was sent." in result.output
    assert env.dataspace.calls == []


def test_upload_then_status(env: Env) -> None:
    workbook = str(Batch().write(env.folder))
    result = env.run("upload", workbook, answer="y\n")
    assert result.exit_code == 0, result.output
    assert "rainfall: 2 new, 0 new version(s), 0 unchanged, 0 held for a person (draft d-" in (
        result.output
    )
    assert len(env.dataspace.datasets) == 1
    status = env.run("status", workbook)
    assert "rainfall: draft d-" in status.output and "2/2 files" in status.output
    again = env.run("upload", workbook, "--yes")
    assert again.exit_code == 0
    assert "Nothing to send: DataSpace already has everything this workbook lists." in again.output


def upload_log(env: Env) -> str:
    newest = sorted((env.folder / "runs" / "test-project").glob("*/upload.log"))[-1]
    return newest.read_text(encoding="utf-8")


TIMESTAMPED = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00 ")


def test_upload_writes_a_log_in_its_run_folder(env: Env) -> None:
    result = env.run("upload", str(Batch().write(env.folder)), answer="y\n")
    assert result.exit_code == 0, result.output
    log = upload_log(env)
    assert "upload of test-project to https://dataspace.test, as drafts in civicdatalab" in log
    assert "1 dataset(s), 2 file(s), 2 column(s) described: 0 error(s), 0 warning(s)" in log
    assert "sending 2 file(s) for 1 dataset(s) in about 15 call(s)" in log
    assert "confirmed at the prompt" in log
    assert "rainfall: 2 new, 0 new version(s), 0 unchanged, 0 held for a person (draft d-" in log
    assert "finished: exit status 0" in log
    assert all(TIMESTAMPED.match(line) for line in log.splitlines())
    assert "someone@example.org" not in log and "not-a-real-password" not in log


def test_the_upload_log_keeps_the_uploaders_log_lines(env: Env) -> None:
    batch = Batch()
    workbook = batch.write(env.folder)
    assert env.run("upload", str(workbook), "--yes").exit_code == 0
    env.dataspace.titled("Rainfall by district").status = "PUBLISHED"
    batch.datasets[0]["title"] = "Rainfall in each district"
    batch.write(env.folder)
    assert env.run("upload", str(workbook), "--yes").exit_code == 0
    log = upload_log(env)
    assert "confirmed with --yes" in log
    assert "info left a published dataset as it is dataset=rainfall" in log
    assert "rainfall: left as it is (d-1)" in log


def test_the_upload_log_says_when_nothing_was_sent(env: Env) -> None:
    workbook = str(Batch().write(env.folder))
    env.run("upload", workbook, answer="n\n")
    assert "Nothing was sent." in upload_log(env)
    assert env.run("upload", workbook, "--yes").exit_code == 0
    env.run("upload", workbook, "--yes")
    assert "Nothing to send: DataSpace already has everything" in upload_log(env)


def test_upload_only_unknown_key(env: Env) -> None:
    result = env.run("upload", str(Batch().write(env.folder)), "--yes", "--only", "nope")
    assert result.exit_code != 0
    assert "no dataset with the key nope" in result.output


def test_dataspace_check(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "is_member", lambda client, org: org == "civicdatalab")
    result = env.run("dataspace", "check")
    assert result.exit_code == 0
    who = "Signed in as someone@example.org on https://dataspace.test"
    assert f"{who}: a member of civicdatalab" in result.output
    monkeypatch.setattr(cli, "is_member", lambda client, org: False)
    result = env.run("dataspace", "check")
    assert result.exit_code != 0
    assert "not a member of civicdatalab" in result.output


TOKEN_URL = "https://keycloak.test/realms/DataSpace/protocol/openid-connect/token"
REFUSED = httpx.Response(
    401, json={"error": "invalid_grant", "error_description": "Invalid user credentials"}
)


def upload_with_a_refused_password(env: Env, workbook: Path) -> tuple[Result, respx.Route]:
    """The real client, with Keycloak refusing the password and DataSpace never reached."""
    env.monkeypatch.setattr(cli, "open_client", connection.open_client)
    with respx.mock(assert_all_called=False) as router:
        token = router.post(TOKEN_URL).mock(return_value=REFUSED)
        graphql = router.post(f"{URL}/api/graphql")
        result = CliRunner().invoke(cli.main, ["upload", str(workbook), "--yes"])
        assert not graphql.called
    return result, token


def results_of(env: Env) -> list[tuple[str, str]]:
    import csv

    newest = sorted((env.folder / "runs" / "test-project").glob("*/results.csv"))[-1]
    rows = csv.DictReader(newest.open(encoding="utf-8"))
    return [(row["dataset_key"], row["outcome"]) for row in rows]


def test_a_refused_password_stops_the_upload_at_once(env: Env) -> None:
    result, token = upload_with_a_refused_password(env, two_datasets().write(env.folder))
    assert token.call_count == 1  # never sent twice
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "Traceback" not in result.output
    assert "The upload stopped:" in result.output
    assert "not-a-real-password" not in result.output
    assert results_of(env) == [("rainfall", "not started"), ("rainfall-monthly", "not started")]
    log = upload_log(env)
    assert "The upload stopped:" in log and "finished: exit status 1" in log
    assert "not-a-real-password" not in log


def test_a_refused_password_stops_an_upload_that_resumes(env: Env) -> None:
    workbook = two_datasets().write(env.folder)
    assert env.run("upload", str(workbook), "--yes").exit_code == 0  # both in the store now
    (env.folder / "data" / "rainfall" / "2023.csv").write_text("district,rainfall_mm\nA,1\n")
    result, token = upload_with_a_refused_password(env, workbook)
    assert token.call_count == 1
    assert result.exit_code == 1
    assert "The upload stopped:" in result.output
    assert "not-a-real-password" not in result.output
    assert results_of(env) == [("rainfall", "failed"), ("rainfall-monthly", "not started")]


def test_a_refused_browser_token_stops_the_upload_at_once(env: Env) -> None:
    browser = "header.eyJlbWFpbCI6ICJ0b2tlbkBleGFtcGxlLm9yZyJ9.sig"  # {"email": "token@..."}
    env.settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        DATASPACE_URL=URL,
        KEYCLOAK_ACCESS_TOKEN=SecretStr(browser),
        CDS_LEDGER_PATH=env.folder / "store" / "ledger.db",
        CDS_RUNS_DIR=env.folder / "runs",
    )
    workbook = two_datasets().write(env.folder)
    env.monkeypatch.setattr(cli, "open_client", connection.open_client)
    with respx.mock(assert_all_called=False) as router:
        login = router.post(f"{URL}/api/auth/keycloak/login/").respond(
            401, json={"error": "Invalid or expired token"}
        )
        graphql = router.post(f"{URL}/api/graphql")
        result = CliRunner().invoke(cli.main, ["upload", str(workbook)], input="y\n")
        assert not graphql.called
    assert "as token@example.org?" in result.output
    assert login.call_count == 1  # never sent twice
    assert result.exit_code == 1
    assert "The upload stopped: DataSpace refused KEYCLOAK_ACCESS_TOKEN" in result.output
    assert browser not in result.output
    assert results_of(env) == [("rainfall", "not started"), ("rainfall-monthly", "not started")]


def test_a_published_dataset_is_reported_and_left_alone(env: Env) -> None:
    batch = Batch()
    workbook = batch.write(env.folder)
    assert env.run("upload", str(workbook), "--yes").exit_code == 0
    env.dataspace.titled("Rainfall by district").status = "PUBLISHED"
    batch.datasets[0]["title"] = "Rainfall in each district"
    batch.write(env.folder)
    result = env.run("upload", str(workbook), "--yes")
    assert result.exit_code == 0, result.output
    assert "rainfall: left as it is (d-1): published on DataSpace, so the data team" in (
        result.output
    )
    preview = env.run("preview", str(workbook))
    assert "1 dataset(s) already published, left to the data team: rainfall" in preview.output
    assert "0 dataset(s), 0 file(s) to send" in preview.output
    assert env.dataspace.publishing_calls() == []


def test_a_held_back_dataset_says_what_to_fix(env: Env) -> None:
    env.dataspace.made_by_hand("Rainfall by district")
    result = env.run("upload", str(Batch().write(env.folder)), "--yes")
    assert result.exit_code == 1
    assert "rainfall: not finished — DataSpace already has a dataset titled" in result.output
    assert "1 dataset(s) held back: fix what each one says, then upload again." in result.output
    assert "run the same upload again" not in result.output
    assert len(env.dataspace.datasets) == 1  # only the one made by hand
