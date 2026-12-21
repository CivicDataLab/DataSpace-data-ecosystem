"""
Save an audit's results to reports/<YYYY-MM-DD>-<topic>/, the folder git keeps.

The audit scripts write into out/, which git ignores: dumps, downloaded files, raw pages, backups. When an
audit is done, this copies the files people read (its sheets, plans, decisions and the log of what was sent)
into the audit's own folder, and starts a README there for what was audited, found, decided and sent.

    python save_report.py 2026-12-18-metadata-fixes out/fix_dry_run.xlsx out/fix_plan.json
    python save_report.py 2026-12-18-metadata-fixes out/fix_log_2026-12-18.jsonl=fix_log.jsonl   # saved as fix_log.jsonl

The repository is public, so a file is refused, and nothing at all is copied, when it:
  - holds an email address, a token, a cookie or a password (an .xlsx is checked inside, sheet by sheet);
  - is larger than 5 MB (that is data, not a result: it stays in out/);
  - is not a .xlsx, .csv, .json, .jsonl, .md or .txt file (saved web pages carry tokens).
A refusal names the file and the kind of match, never the text matched. A file already in the folder is
replaced only with --replace.
"""

import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORTS = HERE / "reports"
FOLDER_NAME = re.compile(r"\d{4}-\d{2}-\d{2}-[a-z0-9]+(-[a-z0-9]+)*")
ALLOWED = {".xlsx", ".csv", ".json", ".jsonl", ".md", ".txt"}
MAX_BYTES = 5 * 1024 * 1024
NOT_PUBLIC = {
    "an email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    # A token, cookie or password counts where it is written with a value (key: value, key=value, value="…"),
    # so prose that only names one ("the form sends csrfmiddlewaretoken") passes.
    "a CSRF token": re.compile(r"csrf[a-z_]*[\"']?\s*(value=|[:=])", re.IGNORECASE),
    "a session cookie": re.compile(r"sessionid[\"']?\s*[:=]|set-cookie", re.IGNORECASE),
    "an authorization header": re.compile(
        r"authorization[\"']?\s*[:=]|\bbearer\s+[A-Za-z0-9._~+/-]{6,}", re.IGNORECASE
    ),
    "a JSON web token": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "a password": re.compile(r"(passw(or)?d|\w*_pass)[\"']?\s*[:=]", re.IGNORECASE),
}

README = """# {title}

<!-- Fill in each section; delete this line when done. -->

## What was audited

Which datasets (how many, published on which date), which fields, and against which rules.

## How

The commands, in order (see ../../README.md), and anything done by hand.

## What was found

Counts by kind of problem, and where each list is in this folder.

## Decisions

What the user decided, and when; what is held, and why.

## What was sent to the platform

Nothing, or: how many datasets changed, when, with whose go-ahead, and where the log is.

## Files

{files}
"""


def text_of(path: Path) -> str:
    """The file's text; for an .xlsx, the XML of every part inside it."""
    if path.suffix == ".xlsx":
        with zipfile.ZipFile(path) as book:
            return "\n".join(
                book.read(name).decode("utf-8", errors="replace")
                for name in book.namelist()
                if name.endswith(".xml")
            )
    return path.read_text(encoding="utf-8", errors="replace")


def refusal(path: Path) -> str | None:
    """Why the file can't go in the public repository, or None."""
    if not path.is_file():
        return "no such file"
    if path.suffix.lower() not in ALLOWED:
        return f"a {path.suffix or 'no-extension'} file; results are {', '.join(sorted(ALLOWED))}"
    if path.stat().st_size > MAX_BYTES:
        return f"{path.stat().st_size / 1024 / 1024:.1f} MB, over {MAX_BYTES // 1024 // 1024} MB: keep it in out/"
    text = text_of(path)
    found = [
        f"{kind} ({len(pattern.findall(text))}x)" for kind, pattern in NOT_PUBLIC.items() if pattern.search(text)
    ]
    return "holds " + ", ".join(found) if found else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="YYYY-MM-DD-topic, such as 2026-12-18-metadata-fixes")
    parser.add_argument("files", nargs="+", help="FILE, or FILE=NAME to save it under another name")
    parser.add_argument("--replace", action="store_true", help="replace files already in the folder")
    args = parser.parse_args()
    if not FOLDER_NAME.fullmatch(args.folder):
        parser.error("name the folder YYYY-MM-DD-topic, lowercase, words joined by hyphens")
    target = REPORTS / args.folder

    plan: list[tuple[Path, Path]] = []
    problems: list[str] = []
    for spec in args.files:
        source_text, _, name = spec.partition("=")
        source = Path(source_text)
        source = source if source.is_absolute() else Path.cwd() / source
        destination = target / (name or source.name)
        why = refusal(source)
        if why is None and destination.exists() and not args.replace:
            same = destination.read_bytes() == source.read_bytes()
            why = None if same else f"{destination.name} is already in the folder and differs (use --replace)"
        if why:
            problems.append(f"  {spec}: {why}")
        else:
            plan.append((source, destination))
    if problems:
        print("Nothing copied:", *problems, sep="\n", file=sys.stderr)
        return 1

    target.mkdir(parents=True, exist_ok=True)
    for source, destination in plan:
        shutil.copyfile(source, destination)
        print(f"{destination.relative_to(HERE)}  ({destination.stat().st_size:,} bytes)")
    readme = target / "README.md"
    if not readme.exists():
        files = "\n".join(
            f"- `{path.name}`: " for path in sorted(target.iterdir()) if path.name != "README.md"
        )
        title = f"{args.folder[11:].replace('-', ' ').capitalize()} ({args.folder[:10]})"
        readme.write_text(README.format(title=title, files=files), encoding="utf-8")
        print(f"{readme.relative_to(HERE)}  (started: fill it in)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
