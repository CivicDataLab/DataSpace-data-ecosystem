"""Check published titles (offline) against the data team's title rules and some style heuristics.

The rules are copied from the bulk uploader's cds_bulk/rules.py (so this folder stands alone); keep them in step.
Writes out/title_audit.json: {"rows": [...], "summary": [...], "duplicates": [...]}.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "out" / "datasets_published.json"
OUT = HERE / "out" / "title_audit.json"
ADMIN = "https://api.datakeep.civicdays.in/admin/api/dataset/{id}/change/"

# Copied from cds_bulk/rules.py.
MAX_TITLE_CHARS = 60
MAX_DATASPACE_TITLE_CHARS = 300
TITLE_FORBIDDEN = set(':;/\\|_*#@!?"+=<>[]{}&%$^~`')
YEAR_IN_TITLE = re.compile(r"\b(19|20)\d{2}\b")

PLACEHOLDER = re.compile(r"^\s*(new dataset\b|untitled|test\b|dataset\s*\d*$)", re.I)
ABBREVIATION = re.compile(r"\b[A-Z][A-Z0-9&]{1,}[a-z]?\b")
ROMAN = re.compile(r"^[IVXLC]+$")
SMALL_WORDS = {"and", "or", "of", "the", "in", "on", "at", "for", "to", "by", "from", "with", "a", "an", "vs"}

# Column name -> (kind, description). "rule" = the uploader's guidelines; "review" = a person should look.
CHECKS = {
    "placeholder": ("rule", "Placeholder title, never renamed"),
    "duplicate": ("rule", "Same title as another published dataset (case and spacing aside)"),
    "too_long": ("rule", f"Longer than {MAX_TITLE_CHARS} characters"),
    "full_stop": ("rule", "Ends with a full stop"),
    "forbidden_chars": ("rule", "Contains characters the guidelines rule out"),
    "spacing": ("rule", "Leading/trailing/double spaces, no space before a bracket or after a comma"),
    "year": ("review", "Names a year: fine for a finished series, not for one that keeps updating"),
    "abbreviation": ("review", "Abbreviation that may need spelling out (put it in the tags)"),
    "case": ("review", "ALL CAPS or Title Case, where the guidelines ask for sentence case"),
}


def norm(title: str) -> str:
    return " ".join(title.casefold().split())


def check(title: str) -> dict[str, str]:
    found: dict[str, str] = {}
    stripped = title.strip()
    if PLACEHOLDER.search(stripped):
        found["placeholder"] = "placeholder"
    if len(stripped) > MAX_DATASPACE_TITLE_CHARS:
        found["too_long"] = f"{len(stripped)} chars (over DataSpace's {MAX_DATASPACE_TITLE_CHARS})"
    elif len(stripped) > MAX_TITLE_CHARS:
        found["too_long"] = f"{len(stripped)} chars"
    if stripped.endswith("."):
        found["full_stop"] = "ends with ."
    chars = "".join(sorted({c for c in stripped if c in TITLE_FORBIDDEN}))
    if chars:
        found["forbidden_chars"] = " ".join(chars)
    spacing = []
    if title != stripped:
        spacing.append("leading/trailing space")
    if "  " in stripped:
        spacing.append("double space")
    if re.search(r"\w\(", stripped):
        spacing.append("no space before (")
    if re.search(r"(?<!\d),(?=\S)|,(?=[A-Za-z])", stripped):
        spacing.append("no space after ,")
    if spacing:
        found["spacing"] = ", ".join(spacing)
    years = sorted(set(m.group(0) for m in YEAR_IN_TITLE.finditer(stripped)))
    if years:
        found["year"] = ", ".join(years)
    abbreviations = sorted({
        m.group(0) for m in ABBREVIATION.finditer(stripped)
        if not ROMAN.match(m.group(0)) and not m.group(0).isdigit()
    })
    if abbreviations:
        found["abbreviation"] = ", ".join(abbreviations)
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", stripped)
    letters = [c for c in stripped if c.isalpha()]
    if len(letters) >= 8 and all(c.isupper() for c in letters):
        found["case"] = "ALL CAPS"
    else:
        later = [w for w in words[1:] if w.lower() not in SMALL_WORDS and len(w) >= 4 and not w.isupper()]
        capped = [w for w in later if w[0].isupper()]
        if len(later) >= 2 and len(capped) / len(later) > 0.5:
            found["case"] = f"Title Case ({len(capped)}/{len(later)} words capitalised; names are fine)"
    return found


def main() -> None:
    datasets = json.loads(SOURCE.read_text())
    groups: dict[str, list[dict]] = defaultdict(list)
    for d in datasets:
        groups[norm(d["title"])].append(d)
    rows = []
    for d in datasets:
        found = check(d["title"])
        twins = [x for x in groups[norm(d["title"])] if x is not d]
        if twins:
            found["duplicate"] = f"{len(twins)} other(s): " + ", ".join(x["organization"] for x in twins)
        rules = sum(1 for k in found if CHECKS[k][0] == "rule")
        reviews = sum(1 for k in found if CHECKS[k][0] == "review")
        rows.append({**d, "length": len(d["title"].strip()), "admin_url": ADMIN.format(id=d["id"]),
                     "rule_problems": rules, "review_flags": reviews, **{k: found.get(k, "") for k in CHECKS}})
    rows.sort(key=lambda r: (-r["rule_problems"], -r["review_flags"], r["organization"], r["title"].casefold()))
    counts = Counter(k for r in rows for k in CHECKS if r[k])
    summary = [{"check": k, "kind": kind, "meaning": text, "datasets": counts[k]} for k, (kind, text) in CHECKS.items()]
    duplicates = [
        {"title": g[0]["title"], "count": len(g),
         "organizations": "; ".join(x["organization"] for x in g),
         "admin_urls": " ".join(ADMIN.format(id=x["id"]) for x in g)}
        for g in groups.values() if len(g) > 1
    ]
    OUT.write_text(json.dumps({"rows": rows, "summary": summary, "duplicates": duplicates}, ensure_ascii=False, indent=1))
    print(f"{len(rows)} titles; clean on the rules: {sum(1 for r in rows if not r['rule_problems'])}; "
          f"clean on everything: {sum(1 for r in rows if not r['rule_problems'] and not r['review_flags'])}")
    for s in summary:
        print(f"  {s['datasets']:4}  {s['kind']:6} {s['check']}")
    print(f"  duplicate groups: {len(duplicates)}")


if __name__ == "__main__":
    main()
