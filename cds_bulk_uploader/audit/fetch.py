"""Fetch every published dataset's title from the DataKeep admin (GET only) into out/datasets_published.json."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from admin_client import ReadOnlyAdmin

OUT = Path(__file__).resolve().parent / "out" / "datasets_published.json"
ROW = re.compile(
    r'<th class="field-title"><a href="/admin/api/dataset/([0-9a-f-]+)/change/[^"]*">([\s\S]*?)</a></th>'
    r'<td class="field-organization[^"]*">([\s\S]*?)</td><td class="field-created[^"]*">([\s\S]*?)</td>'
)


def field(page: str, name: str) -> str:
    tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', page)
    value = re.search(r'value="([^"]*)"', tag.group(0)) if tag else None
    return html.unescape(value.group(1)) if value else ""


def selected(page: str, name: str) -> str:
    block = re.search(rf'<select[^>]*name="{name}"[\s\S]*?</select>', page)
    choice = re.search(r'<option value="([^"]*)" selected', block.group(0)) if block else None
    return choice.group(1) if choice else ""


def main() -> None:
    admin = ReadOnlyAdmin()
    admin.sign_in()
    first = admin.get("/admin/api/dataset/", status__exact="PUBLISHED")
    total = int(re.search(r"(\d+)\s+Datasets?", first.text).group(1))
    datasets, page_no, page = [], 1, first
    while True:
        for dataset_id, title, org, created in ROW.findall(page.text):
            datasets.append({
                "id": dataset_id,
                "title": html.unescape(title),
                "organization": html.unescape(org).strip(),
                "created": created.strip(),
            })
        if len(datasets) >= total or f'href="?p={page_no + 1}' not in page.text and f"p={page_no + 1}" not in page.text:
            break
        page_no += 1
        page = admin.get("/admin/api/dataset/", status__exact="PUBLISHED", p=str(page_no))
    if len(datasets) != total:
        raise SystemExit(f"read {len(datasets)} rows but the admin says {total}")
    for n, dataset in enumerate(datasets, 1):
        change = admin.get(f"/admin/api/dataset/{dataset['id']}/change/").text
        dataset["slug"] = field(change, "slug")
        dataset["status"] = selected(change, "status")
        dataset["access_type"] = selected(change, "access_type")
        if n % 50 == 0:
            print(f"  {n}/{total}")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(datasets, ensure_ascii=False, indent=1))
    print(f"{len(datasets)} published datasets -> {OUT}")


if __name__ == "__main__":
    main()
