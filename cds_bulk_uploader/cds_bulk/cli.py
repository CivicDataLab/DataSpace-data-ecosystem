"""
The cds-bulk command.

  cds-bulk template OUT.xlsx        a blank workbook to fill in
  cds-bulk scan WORKBOOK            list each dataset folder's files in the files sheet
  cds-bulk columns WORKBOOK         list the files' columns in the columns sheet
  cds-bulk check WORKBOOK           every problem, at its cell; nothing is sent
  cds-bulk preview WORKBOOK         what DataSpace will receive, and how long it takes
  cds-bulk upload WORKBOOK          send it, as drafts, after asking
  cds-bulk status WORKBOOK          what this machine has put on DataSpace
  cds-bulk reference refresh        re-read DataSpace's lists (sectors, geographies, licences…)
  cds-bulk dataspace check          sign in and check your account may upload

Only `upload`, `dataspace check` and `reference refresh` talk to DataSpace; `reference refresh`
reads public lists without signing in.
"""

import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import click
import structlog

from cds_bulk import fill
from cds_bulk.batch import Batch, build_batch
from cds_bulk.connection import (
    MissingSettingsError,
    account_name,
    check_account_settings,
    open_client,
    open_public_client,
)
from cds_bulk.flows import RunFolder, UploadLimits, batch_status, preview_batch, upload_batch
from cds_bulk.paths import POLICY_FILE, REFERENCE_FILE
from cds_bulk.pipeline import CheckedWorkbook, check_workbook
from cds_bulk.policy import Policy, load_policy
from cds_bulk.problems import Problem, errors, warnings
from cds_bulk.run_log import run_log
from cds_bulk.settings import Settings, get_settings
from cds_bulk.template import write_template
from cds_bulk.workbook import read_workbook
from cds_runner.ledger.connection import open_ledger
from cds_runner.ledger.dataspace import LedgerUploadStore
from cds_runner.ledger.meta import LedgerBoundElsewhereError, bound_elsewhere
from cds_runner.reference import Reference, load_reference, write_reference
from cds_runner.reference_fetch import describe_reference_changes, read_reference
from cds_uploader.auth import SignInError
from cds_uploader.graphql import DataSpaceRefusedError, DataSpaceUnavailableError
from cds_uploader.membership import is_member

WORKBOOK = click.argument("workbook", type=click.Path(path_type=Path, dir_okay=False))


@click.group()
@click.option("--verbose", is_flag=True, help="Show every call's log line.")
def main(verbose: bool) -> None:
    """Upload datasets to CivicDataSpace in bulk, from an Excel workbook."""
    level = logging.DEBUG if verbose else logging.INFO
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(sys.stderr),
    )


@main.command()
@click.argument("out", type=click.Path(path_type=Path, dir_okay=False))
@click.option("--force", is_flag=True, help="Replace the file if it exists.")
def template(out: Path, force: bool) -> None:
    """Write a blank workbook to fill in."""
    if out.suffix.lower() != ".xlsx":
        raise click.ClickException("the template is an .xlsx file; name it something.xlsx")
    if out.exists() and not force:
        raise click.ClickException(f"{out} exists; pass --force to replace it")
    write_template(out, _reference())
    click.echo(f"Wrote {out}. Fill in the batch, datasets, files and columns sheets, then run")
    click.echo(f"  cds-bulk check {out}")


@main.command()
@WORKBOOK
def scan(workbook: Path) -> None:
    """Add a files row for every file in each dataset's folder."""
    try:
        result = fill.scan(workbook)
    except fill.FillError as exc:
        raise click.ClickException(str(exc)) from exc
    if not result.datasets:
        click.echo("No dataset has a folder (datasets sheet, `folder` column) that exists.")
        return
    click.echo(f"Added {result.added} file(s) from {result.datasets} dataset folder(s).")
    if result.added:
        click.echo(f"The workbook as it was is in {workbook.name}.bak.")
        click.echo("Check every period scan filled in: it reads them from the file names.")
    if result.without_period:
        click.echo(f"{result.without_period} file(s) need their period written in by hand.")


@main.command()
@WORKBOOK
def columns(workbook: Path) -> None:
    """Add a columns row for every column found in the files."""
    try:
        result = fill.columns(workbook)
    except fill.FillError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Added {result.added} column(s) for {result.datasets} dataset(s).")
    if result.added:
        click.echo(f"The workbook as it was is in {workbook.name}.bak.")
        click.echo("Describe each one: what it holds, its type, its unit, and key = yes")
        click.echo("on the column(s) that together identify a row.")
    for line in result.unreadable:
        click.echo(f"  could not read the columns of {line}")


@main.command()
@WORKBOOK
def check(workbook: Path) -> None:
    """Check the workbook and its files; nothing is sent."""
    result = _check(workbook, _settings())
    _report(result)
    if not result.ok:
        sys.exit(1)


@main.command()
@WORKBOOK
def preview(workbook: Path) -> None:
    """Write what DataSpace will receive; nothing is sent."""
    settings = _settings()
    result = _check(workbook, settings)
    _report(result)
    if not result.ok or result.batch is None:
        sys.exit(1)
    ledger = open_ledger(settings.ledger_path)
    if settings.dataspace_url and (other := bound_elsewhere(ledger, settings.dataspace_url)):
        click.echo(
            f"Note: this machine's store belongs to {other}, not DATASPACE_URL; the preview "
            "plans against what it uploaded there."
        )
    store = LedgerUploadStore(ledger, result.batch.project, {})
    run = RunFolder.new(result.batch.project, _now(), settings.runs_dir)
    limits = _limits(settings)
    outcome = preview_batch(
        result.batch, result.specs, result.file_specs, store, _policy(), limits, run
    )
    files = sum(len(plan.new) + len(plan.replaced) for _, plan in outcome.plans)
    busy = sum(1 for _, plan in outcome.plans if plan.operations)
    _report_published(outcome.published)
    click.echo(
        f"\n{busy} dataset(s), {files} file(s) to send in about {outcome.calls} "
        f"call(s): {_duration(outcome.hours(limits.posts_per_hour))} at "
        f"{limits.posts_per_hour} calls an hour."
    )
    click.echo(f"Read {run.preview} (and the calls in {run.operations.name}).")


@main.command()
@WORKBOOK
@click.option("--yes", is_flag=True, help="Don't ask before sending.")
@click.option("--only", multiple=True, metavar="KEY", help="Upload only this dataset (repeatable).")
def upload(workbook: Path, yes: bool, only: tuple[str, ...]) -> None:
    """Send the workbook's datasets to DataSpace as drafts."""
    settings, policy, reference = _settings(), _policy(), _reference()
    result = _check(workbook, settings)
    _report(result)
    if not result.ok or result.batch is None:
        raise click.ClickException("fix the errors above first; nothing was sent")
    _check_reference_for_upload(reference, settings)
    try:
        check_account_settings(settings)
    except MissingSettingsError as exc:
        raise click.ClickException(str(exc)) from exc
    specs, files = result.specs, result.file_specs
    if only:
        unknown = sorted(set(only) - {spec.key for spec in specs})
        if unknown:
            raise click.ClickException(f"no dataset with the key {', '.join(unknown)}")
        specs = [spec for spec in specs if spec.key in only]
        files = [file for file in files if file.dataset_key in only]
    ledger = open_ledger(settings.ledger_path)
    store = LedgerUploadStore(ledger, result.batch.project, {})
    limits = _limits(settings)
    run = RunFolder.new(result.batch.project, _now(), settings.runs_dir)
    with run_log(run.log, _now) as log:
        log.write(
            f"cds-bulk upload {workbook}: upload of {result.batch.project} to "
            f"{settings.dataspace_url}, as drafts in {policy.organization}"
        )
        if only:
            log.write(f"only: {', '.join(only)}")
        log.write(_summary(result.batch, result.problems))
        for problem in warnings(result.problems):
            log.write(f"  ! {problem}")
        planned = preview_batch(result.batch, specs, files, store, policy, limits, run)
        _report_published(planned.published, log.say)
        if planned.calls == 0:
            log.say("\nNothing to send: DataSpace already has everything this workbook lists.")
            return
        sending = sum(len(plan.new) + len(plan.replaced) for _, plan in planned.plans)
        busy = sum(1 for _, plan in planned.plans if plan.operations)
        duration = _duration(planned.hours(limits.posts_per_hour))
        log.write(
            f"sending {sending} file(s) for {busy} dataset(s) in about {planned.calls} call(s), "
            f"{duration}"
        )
        if yes:
            log.write("confirmed with --yes")
        else:
            question = (
                f"\nSend {sending} file(s) for {busy} dataset(s) of '{result.batch.project}' to "
                f"{settings.dataspace_url}, as drafts in {policy.organization}, as "
                f"{account_name(settings)}? About {planned.calls} call(s), {duration}."
            )
            if not click.confirm(question, default=False):
                log.say("Nothing was sent.")
                return
            log.write("confirmed at the prompt")
        assert settings.dataspace_url
        try:
            outcome = upload_batch(
                result.batch, specs, files, ledger, settings.dataspace_url,
                lambda before_post: open_client(settings, before_post), policy, limits, run,
                settings.ledger_path.parent / "upload.lock", _now,
            )  # fmt: skip
        except (MissingSettingsError, LedgerBoundElsewhereError) as exc:
            raise click.ClickException(str(exc)) from exc
        log.say("")
        for item in outcome.results:
            counts = (
                f"{item.new} new, {item.replaced} new version(s), {item.unchanged} unchanged, "
                f"{item.held} held for a person"
            )
            if item.outcome in ("sent", "nothing to send"):
                state = "published" if item.published else "draft"
                log.say(f"  {item.key}: {counts} ({state} {item.dataset_id})")
            elif item.outcome == "already published":
                log.say(f"  {item.key}: left as it is ({item.dataset_id}): {item.reason}")
            else:
                log.say(f"  {item.key}: not finished — {item.reason}")
        log.say(
            f"\nNew datasets are drafts in {policy.organization}'s organisation on DataSpace: the "
            "data team checks and publishes them. Results: " + str(run.results)
        )
        if outcome.stopped:
            log.say(f"\nThe upload stopped: {outcome.stopped}")
            log.say(
                "Fix the account in .env (`cds-bulk dataspace check` tries it), then upload again."
            )
            sys.exit(1)
        held = [item for item in outcome.failures if item.outcome == "held back"]
        unfinished = [item for item in outcome.failures if item.outcome != "held back"]
        if held:
            log.say(f"{len(held)} dataset(s) held back: fix what each one says, then upload again.")
        if unfinished:
            log.say(f"{len(unfinished)} dataset(s) not finished; run the same upload again.")
        if outcome.failures:
            sys.exit(1)


@main.command()
@WORKBOOK
def status(workbook: Path) -> None:
    """What this machine's store says DataSpace has, for this workbook."""
    settings = _settings()
    raw, problems = read_workbook(workbook)
    if raw is None:
        raise click.ClickException("; ".join(str(problem) for problem in problems))
    batch, _ = build_batch(raw)
    store = LedgerUploadStore(open_ledger(settings.ledger_path), batch.project, {})
    for item in batch_status(batch, store):
        if item.dataset_id is None:
            click.echo(f"  {item.key}: not on DataSpace yet ({item.listed} file(s) listed)")
            continue
        state = "published" if item.published else "draft"
        line = f"  {item.key}: {state} {item.dataset_id}, {item.on_dataspace}/{item.listed} files"
        if item.not_sent:
            line += f"; not sent: {', '.join(item.not_sent)}"
        click.echo(line)


@main.group()
def reference() -> None:
    """DataSpace's lists: sectors, geographies, metadata items, licences, tags."""


@reference.command("refresh")
def reference_refresh() -> None:
    """Re-read the lists from DATASPACE_URL into dataspace/reference.json (no sign-in)."""
    settings = _settings()
    try:
        client = open_public_client(settings)
        assert settings.dataspace_url
        new = read_reference(client, settings.dataspace_url)
    except (MissingSettingsError, DataSpaceRefusedError, DataSpaceUnavailableError) as exc:
        raise click.ClickException(str(exc)) from exc
    old = load_reference(REFERENCE_FILE) if REFERENCE_FILE.is_file() else None
    write_reference(new, REFERENCE_FILE)
    changes = describe_reference_changes(old, new) if old else ["written for the first time"]
    click.echo(f"dataspace/reference.json read from {settings.dataspace_url}:")
    for line in changes or ["no changes"]:
        click.echo(f"  {line}")


@main.group()
def dataspace() -> None:
    """Your DataSpace account."""


@dataspace.command("check")
def dataspace_check() -> None:
    """Sign in and check your account may upload to the organisation (creates nothing)."""
    settings, policy = _settings(), _policy()
    try:
        client = open_client(settings)
        member = is_member(client, policy.organization)
    except (
        MissingSettingsError, SignInError, DataSpaceRefusedError, DataSpaceUnavailableError,
    ) as exc:  # fmt: skip
        raise click.ClickException(str(exc)) from exc
    who = f"{account_name(settings)} on {settings.dataspace_url}"
    if not member:
        raise click.ClickException(
            f"signed in as {who}, but the account is not a member of {policy.organization}; "
            "ask the organisation's admin to add you"
        )
    click.echo(f"Signed in as {who}: a member of {policy.organization}, so you can upload.")


def _check(workbook: Path, settings: Settings) -> CheckedWorkbook:
    return check_workbook(workbook, _reference(), _policy(), settings.max_upload_mb * 1024 * 1024)


def _report(result: CheckedWorkbook) -> None:
    found_errors, found_warnings = errors(result.problems), warnings(result.problems)
    for problem in found_errors:
        click.echo(f"  ✗ {problem}")
    for problem in found_warnings:
        click.echo(f"  ! {problem}")
    if result.batch is not None:
        click.echo("\n" + _summary(result.batch, result.problems))
    if found_errors:
        click.echo("Errors (✗) stop the upload. Warnings (!) are the data team's guidelines.")


def _summary(batch: Batch, problems: list[Problem]) -> str:
    return (
        f"{len(batch.datasets)} dataset(s), {len(batch.files)} file(s), "
        f"{len(batch.columns)} column(s) described: {len(errors(problems))} error(s), "
        f"{len(warnings(problems))} warning(s)."
    )


def _report_published(keys: list[str], echo: Callable[[str], None] = click.echo) -> None:
    if keys:
        echo(
            f"\n{len(keys)} dataset(s) already published, left to the data team: {', '.join(keys)}"
        )


def _check_reference_for_upload(reference: Reference, settings: Settings) -> None:
    if not settings.dataspace_url:
        raise click.ClickException("set DATASPACE_URL in .env (.env.example lists the settings)")
    if reference.source != "live":
        raise click.ClickException(
            "dataspace/reference.json is an example; run `cds-bulk reference refresh` first"
        )
    wanted = settings.dataspace_url.rstrip("/")
    if (reference.dataspace_url or "").rstrip("/") != wanted:
        raise click.ClickException(
            f"dataspace/reference.json was read from {reference.dataspace_url}, not {wanted}: "
            "its ids would point at the wrong sectors. Run `cds-bulk reference refresh`."
        )


def _settings() -> Settings:
    return get_settings()


def _policy() -> Policy:
    return load_policy(POLICY_FILE)


def _reference() -> Reference:
    if not REFERENCE_FILE.is_file():
        raise click.ClickException("no dataspace/reference.json; run `cds-bulk reference refresh`")
    return load_reference(REFERENCE_FILE)


def _limits(settings: Settings) -> UploadLimits:
    return UploadLimits(settings.posts_per_hour, settings.max_upload_mb)


def _now() -> datetime:
    return datetime.now(UTC)


def _duration(hours: float) -> str:
    if hours < 1 / 60:
        return "under a minute"
    if hours < 1:
        return f"about {round(hours * 60)} minutes"
    return f"about {hours:.1f} hours"
