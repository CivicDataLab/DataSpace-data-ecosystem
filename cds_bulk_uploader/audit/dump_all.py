"""Dump the metadata of every dataset on DataKeep (published and draft) from the Django admin, GET only.

Pages are kept as read in out/dump-<date>/raw/ (re-running skips pages already there, so an interrupted run
picks up where it stopped), then parsed into out/dump-<date>/dump.json:

  datasets   every dataset: all admin form fields (labels and ids), its metadata items, and its resources
             (every field of each resource's admin page, file links included)
  reference  metadata items (with their ids), sectors, organisations, tags, geographies (type, parent)

Signs in once (admin_client.ReadOnlyAdmin; the only POST), then GET only, one request a second (the platform
allows 5,000 GETs an hour per IP). User names and emails are left out of dump.json (user ids only).

    python dump_all.py            # today's folder
    python dump_all.py --parse    # parse the pages already read, no network
"""

from __future__ import annotations

import argparse
import html
import json
import re
import time
from collections import deque
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx

import admin_client
from admin_client import ReadOnlyAdmin, links

HERE = Path(__file__).resolve().parent
OLD_GEOGRAPHIES = HERE / "out" / "raw" / "geographies"
admin_client.PAUSE_SECONDS = 0.25
HOURLY_BUDGET = 4500  # the platform allows 5,000 GETs an hour per IP
PRIVATE = {"user", "created_by", "modified_by", "owner", "uploaded_by"}


class Budget:
    """Keeps reads under HOURLY_BUDGET in any hour, counting pages saved in the last hour by earlier runs."""

    def __init__(self, *folders: Path) -> None:
        cutoff = time.time() - 3600
        stamps = sorted(f.stat().st_mtime for folder in folders if folder.exists()
                        for f in folder.rglob("*") if f.is_file() and f.stat().st_mtime > cutoff)
        self.recent: deque[float] = deque(stamps)

    def spend(self) -> None:
        now = time.time()
        while self.recent and self.recent[0] < now - 3600:
            self.recent.popleft()
        if len(self.recent) >= HOURLY_BUDGET:
            wait = self.recent[0] + 3600 - now + 1
            print(f"  hourly budget reached; waiting {wait:.0f}s", flush=True)
            time.sleep(wait)
        self.recent.append(time.time())


class Reader:
    def __init__(self, raw: Path, offline: bool) -> None:
        self.raw, self.offline = raw, offline
        self.admin: ReadOnlyAdmin | None = None
        self.fetched = 0
        self.budget = Budget(raw)

    def page(self, name: str, path: str, **params: str) -> str:
        file = self.raw / name
        if file.exists():
            return file.read_text()
        if self.offline:
            raise SystemExit(f"--parse: {name} was never read")
        if self.admin is None:
            self.admin = ReadOnlyAdmin()
            self.admin.sign_in()
        for attempt in range(6):
            try:
                self.budget.spend()
                text = self.admin.get(path, **params).text
                break
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in (429, 502, 503, 504) or attempt == 5:
                    raise
                wait = int(error.response.headers.get("retry-after", "0") or 0) or 60 * (attempt + 1)
                print(f"  {error.response.status_code} on {path}; waiting {wait}s", flush=True)
                time.sleep(wait)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        self.fetched += 1
        return text


def text_of(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def changelist(reader: Reader, folder: str, path: str, model: str, **params: str) -> list[dict]:
    """Every row of an admin list, all pages: {id, cells: {column: text}}. Checks the admin's own count."""
    rows, number = [], 1
    while True:
        extra = {"p": str(number)} if number > 1 else {}
        page = reader.page(f"{folder}/p{number}.html", path, **params, **extra)
        for tr in re.findall(r"<tr>([\s\S]*?)</tr>", page)[1:]:
            ident = re.search(rf'href="/admin/api/{model}/([^/]+)/change/', tr)
            cells = dict(re.findall(r'<t[hd] class="field-([a-z_]+)[^"]*"[^>]*>([\s\S]*?)</t[hd]>', tr))
            if ident:
                rows.append({"id": ident.group(1), "cells": {k: text_of(v) for k, v in cells.items()}})
        if f"p={number + 1}" not in page:
            break
        number += 1
    paginator = re.search(r'<p class="paginator">([\s\S]*?)</p>', page)
    counts = re.findall(r"(\d+)\s+[A-Za-z]", text_of(paginator.group(1))) if paginator else []
    if not counts or int(counts[-1]) != len(rows):
        raise SystemExit(f"{path} {params}: read {len(rows)} rows, the admin says {counts[-1] if counts else '?'}")
    return rows


def form_fields(page: str) -> dict:
    """Every field of the admin change form: name -> value, or [{value, label}] for selects. Files: {"file": url}."""
    form = re.search(r'<form[^>]*method="post"[^>]*id="[a-z_]+_form"[\s\S]*?</form>', page)
    if not form:
        raise SystemExit("no change form on the page")
    body = form.group(0)
    fields: dict[str, object] = {}
    for attrs in re.findall(r"<input\b([^>]*)>", body):
        name = re.search(r'name="([^"]*)"', attrs)
        kind_match = re.search(r'type="([^"]*)"', attrs)
        kind = kind_match.group(1) if kind_match else "text"
        if not name or name.group(1) == "csrfmiddlewaretoken" or kind in ("submit", "file"):
            continue
        if kind == "checkbox":
            fields[name.group(1)] = "checked" in attrs
            continue
        value = re.search(r'value="([^"]*)"', attrs)
        fields[name.group(1)] = html.unescape(value.group(1)) if value else ""
    for name, block in re.findall(r'<select[^>]*name="([^"]*)"[^>]*>([\s\S]*?)</select>', body):
        chosen = re.findall(r'<option value="([^"]*)"[^>]*\bselected\b[^>]*>([^<]*)', block)
        # People's names and emails stay out of the dump: user fields keep their id only.
        private = name.split("-")[-1] in PRIVATE
        fields[name] = [{"value": html.unescape(v), "label": "" if private else html.unescape(t)} for v, t in chosen]
    for name, content in re.findall(r'<textarea[^>]*name="([^"]*)"[^>]*>([\s\S]*?)</textarea>', body):
        fields[name] = html.unescape(content.lstrip("\n"))
    for url, label in re.findall(r'Currently:\s*<a href="([^"]*)"[^>]*>([^<]*)</a>', body):
        fields.setdefault("_files", []).append({"url": html.unescape(url), "name": html.unescape(label)})
    return fields


def options(page: str, name: str) -> dict[str, str]:
    block = re.search(rf'<select[^>]*name="{name}"[^>]*>([\s\S]*?)</select>', page)
    return {html.unescape(v): html.unescape(t) for v, t in re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)', block.group(1)) if v}


def single(fields: dict, name: str) -> dict | None:
    chosen = fields.get(name) or []
    return {"id": chosen[0]["value"], "name": chosen[0]["label"]} if chosen else None


def resource_record(r: dict) -> dict:
    """One resource: its own fields and its file (path, size, format, SHA-256). File links on the admin page are
    S3 links signed for 5 minutes with temporary AWS credentials: only the path is kept."""
    f = r["fields"]
    files = [{"path": urlsplit(x["url"])._replace(query="").geturl(), "name": x["name"]} for x in f.get("_files", [])]
    detail = {k.split("-", 2)[2]: v for k, v in f.items()
              if k.startswith("resourcefiledetails-0-") and k.split("-", 2)[2] in ("size", "sha256", "format", "id")}
    own = {k: v for k, v in f.items() if "-" not in k and not k.startswith("_") and k not in ("dataset", "preview_details")}
    return {
        "id": r["id"], "name": r["list"].get("name", ""), "type": r["list"].get("type", ""),
        "created": r["list"].get("created", ""), **{k: v for k, v in own.items() if k not in ("name", "type")},
        "file": {**({"path": files[0]["path"], "stored_as": files[0]["name"]} if files else {}),
                 **({"size": int(float(detail["size"]))} if detail.get("size") else {}),
                 **{k: detail[k] for k in ("format", "sha256") if detail.get(k)}},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parse", action="store_true", help="parse pages already read; no network")
    parser.add_argument("--day", default=date.today().isoformat(), help="dump folder date (default today)")
    args = parser.parse_args()
    out = HERE / "out" / f"dump-{args.day}"
    reader = Reader(out / "raw", offline=args.parse)
    started = time.monotonic()

    datasets = changelist(reader, "lists/datasets", "/admin/api/dataset/", "dataset")
    print(f"{len(datasets)} datasets on the platform", flush=True)
    items = changelist(reader, "lists/metadata_items", "/admin/api/metadata/", "metadata")
    sector_page = reader.page("lists/sectors.html", "/admin/api/sector/")
    sectors = {m.group(1): t for h, t in links(sector_page) if (m := re.fullmatch(r"/admin/api/sector/([^/]+)/change/", h))}

    records = []
    for n, row in enumerate(datasets, 1):
        did = row["id"]
        page = reader.page(f"datasets/{did}.html", f"/admin/api/dataset/{did}/change/")
        fields = form_fields(page)
        meta_rows = changelist(reader, f"metadata/{did}", "/admin/api/datasetmetadata/", "datasetmetadata",
                               dataset__id__exact=did)
        res_rows = changelist(reader, f"resources/{did}", "/admin/api/resource/", "resource", dataset__id__exact=did)
        resources = []
        for r in res_rows:
            rf = form_fields(reader.page(f"resource/{r['id']}.html", f"/admin/api/resource/{r['id']}/change/"))
            resources.append({"id": r["id"], "list": r["cells"], "fields": rf})
        records.append({"page": page, "fields": fields, "meta_rows": meta_rows, "resources": resources, "row": row})
        if n % 25 == 0 or n == len(datasets):
            minutes = (time.monotonic() - started) / 60
            print(f"datasets {n}/{len(datasets)}  pages read this run: {reader.fetched}  {minutes:.0f} min", flush=True)

    first = records[0]["page"]
    geo_names, tag_names, org_names = options(first, "geographies"), options(first, "tags"), options(first, "organization")
    geographies = {}
    for gid, name in geo_names.items():
        cached = OLD_GEOGRAPHIES / f"{gid}.html"
        page = cached.read_text() if cached.exists() else reader.page(f"geographies/{gid}.html", f"/admin/api/geography/{gid}/change/")
        g = form_fields(page)
        geographies[gid] = {"name": name, "type": (g.get("type") or [{"value": ""}])[0]["value"],
                            "parent": (g.get("parent_id") or g.get("parent") or [{"value": ""}])[0]["value"]}
    # The list shows types as "Date", "Url"; dataset metadata rows as "(DATE)", "(URL)": match on the label.
    item_by_label = {it["cells"].get("label", ""): it["id"] for it in items}

    dump = []
    for rec in records:
        f = rec["fields"]
        metadata = []
        for m in rec["meta_rows"]:
            label = m["cells"].get("metadata_item", "")
            name, kind = (re.fullmatch(r"(.*) \(([A-Z_]+)\)", label) or re.fullmatch("(.*)()", label)).groups()
            metadata.append({"item": name, "data_type": kind, "item_id": item_by_label.get(name),
                             "value": m["cells"].get("value", ""), "admin_row_id": m["id"]})
        dump.append({
            "id": rec["row"]["id"],
            "admin_url": f"{admin_client.BASE}/admin/api/dataset/{rec['row']['id']}/change/",
            "created": rec["row"]["cells"].get("created", ""),
            "title": f.get("title", ""),
            "description": f.get("description", ""),
            "slug": f.get("slug", ""),
            "status": (single(f, "status") or {}).get("id", ""),
            "organization": single(f, "organization"),
            "user_id": (single(f, "user") or {}).get("id"),
            "dataspace_id": (single(f, "dataspace") or {}).get("id"),
            "dataset_type": (single(f, "dataset_type") or {}).get("id", ""),
            "access_type": (single(f, "access_type") or {}).get("id", ""),
            "license": ({"value": single(f, "license")["id"], "label": single(f, "license")["name"]}
                        if single(f, "license") else None),
            "tags": [{"id": t["value"], "name": t["label"]} for t in f.get("tags", [])],
            "sectors": [{"id": s["value"], "name": sectors.get(s["value"], s["label"])} for s in f.get("sectors", [])],
            "geographies": [{"id": g["value"], **geographies.get(g["value"], {"name": g["label"]})}
                            for g in f.get("geographies", [])],
            "metadata": sorted(metadata, key=lambda m: m["item"]),
            "resources": [resource_record(r) for r in rec["resources"]],
            "form_fields": sorted(f),
        })
    result = {
        "read": args.day, "host": admin_client.BASE, "datasets": dump,
        "reference": {
            "metadata_items": [{"id": i["id"], **i["cells"]} for i in items],
            "sectors": sectors, "organizations": org_names, "tags": tag_names, "geographies": geographies,
        },
    }
    (out / "dump.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    statuses: dict[str, int] = {}
    for d in dump:
        statuses[d["status"]] = statuses.get(d["status"], 0) + 1
    print(f"{len(dump)} datasets {statuses}, {sum(len(d['resources']) for d in dump)} resources, "
          f"{len(items)} metadata items -> {out / 'dump.json'}  ({reader.fetched} pages read this run)")


if __name__ == "__main__":
    main()
