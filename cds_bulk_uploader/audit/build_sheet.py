"""Build out/dataset_audit.xlsx (titles and metadata) from out/title_audit.json and out/metadata_audit.json.

Upload it to Google Drive, converted to a Google Sheet.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

import check_metadata
import check_titles

HERE = Path(__file__).resolve().parent
OUT = HERE / "out" / "dataset_audit.xlsx"
TITLES = json.loads((HERE / "out" / "title_audit.json").read_text())
META = json.loads((HERE / "out" / "metadata_audit.json").read_text())
FONT = "Arial"
HEAD_FONT = Font(name=FONT, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
LINK_FONT = Font(name=FONT, color="0563C1", underline="single")

TITLE_LABELS = {
    "placeholder": "Placeholder title", "duplicate": "Duplicate", "too_long": "Over 60 characters",
    "full_stop": "Ends with full stop", "forbidden_chars": "Forbidden characters", "spacing": "Spacing",
    "year": "Year in title (review)", "abbreviation": "Abbreviation (review)", "case": "Not sentence case (review)",
}
META_LABELS = {
    "geo_missing": "No geography", "geo_too_broad": "Geography too broad", "geo_all_states": "States listed, not country",
    "geo_mismatch": "Geography doesn't match title", "geo_too_narrow": "Geography too narrow (review)",
    "geo_not_in_title": "Place not in title (review)", "geo_language": "Language vs geography (review)",
    "geo_parent_and_child": "Place and its parent (review)", "geo_description": "Description names other places (review)",
    "description": "Description problem", "sector_mismatch": "Sector doesn't fit (review)", "description_copy": "Copied description (review)", "sectors": "No sector",
    "tags": "No tags", "few_tags": "One or two tags (review)", "license": "No licence", "organization": "No organisation",
    "resources": "No files", "date_of_creation": "Date of creation problem", "date_is_upload": "Date = upload day (review)",
    "source_website": "Source website problem",
}


def new_sheet(wb: Workbook, title: str, header: list[str], widths: list[int], freeze: str = "B2") -> Worksheet:
    ws = wb.create_sheet(title)
    ws.append(header)
    for col, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = width
        cell = ws.cell(1, col)
        cell.font, cell.fill = HEAD_FONT, HEAD_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = freeze
    return ws


def finish(ws: Worksheet, wrap_from: int = 1, link_col: int | None = None, text_cols: tuple[int, ...] = ()) -> None:
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.font = LINK_FONT if cell.column == link_col and cell.value else Font(name=FONT)
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column >= wrap_from)
            if cell.column in text_cols:
                cell.number_format = "@"


def audit_tab(wb: Workbook, name: str, rows: list[dict], checks: dict, labels: dict,
              lead: list[tuple[str, str, int]], tail: list[tuple[str, str, int]],
              prefix: str = "") -> tuple[Worksheet, dict[str, str]]:
    """lead/tail: (key, header, width). Layout: lead, Rule problems, Review flags, Admin link, checks, tail."""
    rules = [k for k, (kind, _) in checks.items() if kind == "rule"]
    reviews = [k for k, (kind, _) in checks.items() if kind == "review"]
    first = len(lead) + 4
    cols = {k: get_column_letter(first + i) for i, k in enumerate(rules + reviews)}
    header = [h for _, h, _ in lead] + ["Rule problems", "Review flags", "Admin link"] + [labels[k] for k in rules + reviews] + [h for _, h, _ in tail]
    widths = [w for _, _, w in lead] + [9, 9, 14] + [24] * len(rules) + [26] * len(reviews) + [w for _, _, w in tail]
    ws = new_sheet(wb, name, header, widths)
    rule_span = f"{cols[rules[0]]}{{i}}:{cols[rules[-1]]}{{i}}"
    review_span = f"{cols[reviews[0]]}{{i}}:{cols[reviews[-1]]}{{i}}"
    for i, r in enumerate(rows, 2):
        ws.append([r[k] for k, _, _ in lead]
                  + [f'=COUNTIF({rule_span.format(i=i)},"?*")', f'=COUNTIF({review_span.format(i=i)},"?*")', "Open in admin"]
                  + [r[prefix + k] for k in rules + reviews] + [r[k] for k, _, _ in tail])
        ws.cell(i, len(lead) + 3).hyperlink = r["admin_url"]
    last_col = get_column_letter(len(header))
    ws.auto_filter.ref = f"A1:{last_col}{len(rows) + 1}"
    text_cols = tuple(c for c in range(1, len(header) + 1) if c not in (len(lead) + 1, len(lead) + 2, len(lead) + 3))
    finish(ws, link_col=len(lead) + 3, text_cols=text_cols)
    return ws, cols


def main() -> None:
    wb = Workbook()
    wb.remove(wb.active)
    summary = new_sheet(wb, "Summary", ["Area", "Check", "Kind", "What it means", "Datasets"], [12, 34, 9, 72, 10], freeze="A2")

    meta_rows = META["rows"]
    for r in meta_rows:
        r["description"] = r["description"][:500] + ("..." if len(r["description"]) > 500 else "")
    meta_ws, meta_cols = audit_tab(
        wb, "Metadata", meta_rows, check_metadata.CHECKS, META_LABELS,
        lead=[("title", "Title", 48), ("organization", "Organisation", 24), ("geographies", "Geography", 30)],
        tail=[("sectors", "Sectors", 22), ("tags", "Tags", 30), ("license", "Licence", 24), ("files", "Files", 7),
              ("date_of_creation", "Date of creation", 14), ("source_website", "Source website", 36),
              ("description", "Description (first 500 characters)", 70)],
        prefix="check_",
    )
    title_ws, title_cols = audit_tab(
        wb, "Titles", TITLES["rows"], check_titles.CHECKS, TITLE_LABELS,
        lead=[("title", "Title", 60), ("organization", "Organisation", 26), ("length", "Characters", 11)],
        tail=[],
    )
    meta_last, title_last = len(meta_rows) + 1, len(TITLES["rows"]) + 1

    summary.append(["", "Published datasets", "", "Every published dataset on the platform", f"=COUNTA(Metadata!A2:A{meta_last})"])
    summary.append(["", "No rule problems in metadata", "", "Review flags allowed", f"=COUNTIF(Metadata!D2:D{meta_last},0)"])
    summary.append(["", "No rule problems in title", "", "Review flags allowed", f"=COUNTIF(Titles!D2:D{title_last},0)"])
    summary.append([])
    for area, tab, checks, labels, cols, last in (
        ("Metadata", "Metadata", check_metadata.CHECKS, META_LABELS, meta_cols, meta_last),
        ("Title", "Titles", check_titles.CHECKS, TITLE_LABELS, title_cols, title_last),
    ):
        for key, (kind, meaning) in checks.items():
            col = cols[key]
            summary.append([area, labels[key], kind, meaning, f'=COUNTIF({tab}!{col}2:{col}{last},"?*")'])
        summary.append([])
    summary.append(["", "Rules mean the field is missing or wrong. Review flags are heuristics a person decides on: a "
                        "name or an accepted acronym can trip them."])
    summary.append(["", "The platform's places go down to state level only (India, the Philippines, Thailand, Indonesia, "
                        "and Asia Pacific), so district- and city-level data can only be tagged with its state."])
    finish(summary, wrap_from=4)
    for row in summary.iter_rows(min_row=2, max_row=4):
        for cell in row:
            cell.font = Font(name=FONT, bold=True)

    dup = new_sheet(wb, "Title duplicates", ["Title", "Copies", "Organisations", "Admin links"], [44, 8, 50, 96])
    for d in sorted(TITLES["duplicates"], key=lambda x: -x["count"]):
        n = dup.max_row + 1
        dup.append([d["title"], f"=COUNTIF(Titles!$A$2:$A${title_last},A{n})", d["organizations"], d["admin_urls"].replace(" ", "\n")])
    finish(dup, text_cols=(1, 3, 4))

    tags = new_sheet(wb, "Tag spellings", ["Tag", "Spellings on the platform"], [30, 60])
    for t in META["tags"]:
        tags.append([t["tag"], " / ".join(f'"{x}"' for x in t["spellings"].split(" | "))])
    finish(tags, text_cols=(1, 2))

    src = new_sheet(wb, "Data Sources",
                    ["Written to", "Source", "Object", "Obtained via", "Query or request", "Parameters", "Run at",
                     "Row count", "Changes after retrieval", "Notes"],
                    [22, 22, 40, 30, 44, 24, 12, 9, 44, 54], freeze="A2")
    run = date.today().isoformat()
    src.append([f"Metadata!A1:{get_column_letter(meta_ws.max_column)}{meta_last}", "DataKeep Django admin",
                "admin/api/dataset, datasetmetadata, resource, geography, sector", "Read-only admin pages, run by Claude",
                "Check geography and other metadata of published datasets against the dataset (user request)",
                "status = PUBLISHED", run, len(meta_rows),
                "Checks computed by audit/check_metadata.py; descriptions cut to 500 characters; sorted worst first",
                "Organisation '-' means none is set. Geography matches use the platform's place names plus Indian "
                "cities and languages mapped to their states."])
    src.append([f"Titles!A1:{get_column_letter(title_ws.max_column)}{title_last}", "DataKeep Django admin",
                "https://api.datakeep.civicdays.in/admin/api/dataset/", "Read-only admin pages, run by Claude",
                "Title audit of datasets already on the platform (user request)", "status = PUBLISHED", run,
                len(TITLES["rows"]), "Checks computed by audit/check_titles.py; sorted worst first", ""])
    finish(src)
    wb.save(OUT)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
