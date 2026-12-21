"""Cache the admin pages the metadata checks need (GET only) under out/raw/, then parse them to out/metadata.json.

Re-running skips pages already cached; delete out/raw/ to start fresh.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from admin_client import ReadOnlyAdmin, links

HERE = Path(__file__).resolve().parent
RAW = HERE / "out" / "raw"
DATASETS = json.loads((HERE / "out" / "datasets_published.json").read_text())
OUT = HERE / "out" / "metadata.json"


def cached(admin: ReadOnlyAdmin, name: str, path: str, **params: str) -> str:
    file = RAW / name
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(admin.get(path, **params).text)
    return file.read_text()


def select(page: str, name: str) -> list[tuple[str, str]]:
    block = re.search(rf'<select[^>]*name="{name}"[\s\S]*?</select>', page)
    if not block:
        return []
    return [(v, html.unescape(t)) for v, s, t in
            re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)', block.group(0)) if s and v]


def options(page: str, name: str) -> list[tuple[str, str]]:
    block = re.search(rf'<select[^>]*name="{name}"[\s\S]*?</select>', page)
    return [(v, html.unescape(t)) for v, t in re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)', block.group(0)) if v]


def input_value(page: str, name: str) -> str:
    tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', page)
    value = re.search(r'value="([^"]*)"', tag.group(0)) if tag else None
    return html.unescape(value.group(1)) if value else ""


def plain(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html)
    return " ".join(html.unescape(text).replace("\xa0", " ").split())


def changelist_rows(page: str) -> list[list[str]]:
    rows = []
    for tr in re.findall(r"<tr>([\s\S]*?)</tr>", page)[1:]:
        cells = re.findall(r"<t[hd] class=\"field-[^\"]*\"[^>]*>([\s\S]*?)</t[hd]>", tr)
        rows.append([html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells])
    return rows


def main() -> None:
    admin = ReadOnlyAdmin()
    admin.sign_in()
    total = len(DATASETS)
    for n, d in enumerate(DATASETS, 1):
        cached(admin, f"datasets/{d['id']}.html", f"/admin/api/dataset/{d['id']}/change/")
        cached(admin, f"metadata/{d['id']}.html", "/admin/api/datasetmetadata/", dataset__id__exact=d["id"])
        cached(admin, f"resources/{d['id']}.html", "/admin/api/resource/", dataset__id__exact=d["id"])
        if n % 25 == 0:
            print(f"datasets {n}/{total}", flush=True)

    sample = (RAW / f"datasets/{DATASETS[0]['id']}.html").read_text()
    geo_ids = [v for v, _ in options(sample, "geographies")]
    geographies = {}
    for n, gid in enumerate(geo_ids, 1):
        page = cached(admin, f"geographies/{gid}.html", f"/admin/api/geography/{gid}/change/")
        name = re.search(r'name="name"[^>]*value="([^"]*)"', page)
        code = re.search(r'name="code"[^>]*value="([^"]*)"', page)
        geo_type = select(page, "type")
        parent = select(page, "parent_id")
        geographies[gid] = {
            "name": html.unescape(name.group(1)) if name else "",
            "code": html.unescape(code.group(1)) if code else "",
            "type": geo_type[0][0] if geo_type else "",
            "parent": parent[0][0] if parent else "",
        }
        if n % 50 == 0:
            print(f"geographies {n}/{len(geo_ids)}", flush=True)
    sector_page = cached(admin, "sectors.html", "/admin/api/sector/")
    sectors = {m.group(1): t for h, t in links(sector_page)
               if (m := re.fullmatch(r"/admin/api/sector/([^/]+)/change/", h))}

    datasets = []
    for d in DATASETS:
        page = (RAW / f"datasets/{d['id']}.html").read_text()
        meta = changelist_rows((RAW / f"metadata/{d['id']}.html").read_text())
        res = changelist_rows((RAW / f"resources/{d['id']}.html").read_text())
        datasets.append({
            **d,
            "description_html": input_value(page, "description"),
            "description": plain(input_value(page, "description")),
            "geographies": [g for g, _ in select(page, "geographies")],
            "sectors": [sectors.get(s, s) for s, _ in select(page, "sectors")],
            "tags": [t for _, t in select(page, "tags")],
            "license": (select(page, "license") or [("", "")])[0][1],
            "dataset_type": (select(page, "dataset_type") or [("", "")])[0][0],
            "metadata": {r[1]: r[2] for r in meta if len(r) >= 3},
            "resources": [{"name": r[0], "type": r[2], "created": r[3]} for r in res if len(r) >= 4],
        })
    OUT.write_text(json.dumps({"geographies": geographies, "datasets": datasets}, ensure_ascii=False, indent=1))
    print(f"{len(datasets)} datasets, {len(geographies)} geographies, {len(sectors)} sectors -> {OUT}")


if __name__ == "__main__":
    main()
