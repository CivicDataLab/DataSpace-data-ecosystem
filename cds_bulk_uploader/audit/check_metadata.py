"""Check published datasets' metadata (offline): geography against title and description, and the other fields.

Reads out/metadata.json (fetch_metadata.py). Writes out/metadata_audit.json: {"rows", "summary", "tags"}.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "out" / "metadata.json"
OUT = HERE / "out" / "metadata_audit.json"
ADMIN = "https://api.datakeep.civicdays.in/admin/api/dataset/{id}/change/"

MIN_DESCRIPTION = 50  # cds_bulk/rules.py: summary 50 to 400 (guideline); DataSpace keeps 1,000
MAX_DESCRIPTION = 1000
MANY_STATES = 10
# Other spellings of names the platform keeps one way. Key: spelling in titles; value: platform name.
ALIASES = {
    "Orissa": "Odisha", "Pondicherry": "Puducherry", "NCT of Delhi": "Delhi", "Bengaluru": "Bangalore",
    "J&K": "Jammu and Kashmir", "Jammu & Kashmir": "Jammu and Kashmir", "Andaman & Nicobar": "Andaman and Nicobar Islands",
}
# Cities and other names in titles that stand for a state the platform has (it has no districts or cities).
CITIES = {
    "Chennai": "Tamil Nadu", "Madras": "Tamil Nadu", "Cochin": "Kerala", "Kochi": "Kerala",
    "Thiruvananthapuram": "Kerala", "Guwahati": "Assam", "Bhubaneswar": "Odisha", "Cuttack": "Odisha",
    "Kendrapara": "Odisha", "Puri": "Odisha", "Vijayawada": "Andhra Pradesh", "Visakhapatnam": "Andhra Pradesh",
    "Gandhinagar": "Gujarat", "Ahmedabad": "Gujarat", "Surat": "Gujarat", "Imphal": "Manipur", "Mumbai": "Maharashtra",
    "Pune": "Maharashtra", "Kolkata": "West Bengal", "Bengaluru": "Karnataka", "Bangalore": "Karnataka",
    "Hyderabad": "Telangana", "Shimla": "Himachal Pradesh", "Patna": "Bihar", "Lucknow": "Uttar Pradesh",
    "Jaipur": "Rajasthan", "Bhopal": "Madhya Pradesh", "Raipur": "Chhattisgarh", "Ranchi": "Jharkhand",
    "Dehradun": "Uttarakhand", "Shillong": "Meghalaya", "Aizawl": "Mizoram", "Kohima": "Nagaland",
    "Agartala": "Tripura", "Gangtok": "Sikkim", "Itanagar": "Arunachal Pradesh", "Srinagar": "Jammu and Kashmir",
    "Panaji": "Goa",
}
# Languages and the states where they are mainly spoken (review only: a language dataset may be tagged to India).
LANGUAGES = {
    "Assamese": ["Assam"], "Odia": ["Odisha"], "Oriya": ["Odisha"], "Tamil": ["Tamil Nadu"],
    "Marathi": ["Maharashtra"], "Gujarati": ["Gujarat"], "Meitei": ["Manipur"], "Manipuri": ["Manipur"],
    "Kokborok": ["Tripura"], "Bangla": ["West Bengal", "Tripura"], "Bengali": ["West Bengal", "Tripura"],
    "Dogri": ["Jammu and Kashmir"], "Kangri": ["Himachal Pradesh"], "Mandeali": ["Himachal Pradesh"],
    "Kinnauri": ["Himachal Pradesh"], "Pahari": ["Himachal Pradesh", "Jammu and Kashmir", "Uttarakhand"],
    "Telugu": ["Andhra Pradesh", "Telangana"], "Kannada": ["Karnataka"], "Malayalam": ["Kerala"],
    "Punjabi": ["Punjab"], "Mizo": ["Mizoram"], "Konkani": ["Goa"], "Kashmiri": ["Jammu and Kashmir"],
    "Maithili": ["Bihar"], "Bhojpuri": ["Bihar", "Uttar Pradesh"], "Santali": ["Jharkhand", "Odisha", "West Bengal"],
}
NATIONAL = re.compile(r"\b(indian|state[s/ -]*(?:/\s*UTs?)?[- ]wise|all[- ]india|national|across india|india|states? and uts?)\b", re.I)
PLACEHOLDER_TEXT = re.compile(r"^(lorem ipsum|test|description|na|n/a|tbd|-+)$", re.I)

# Words in a title or tag that point to a sector (the platform's 8). Review only: a heuristic.
SECTOR_WORDS = {
    "Public Finance": r"budget|expenditure|revenue(?! circle)|receipts|tender|procurement|fiscal|finance|outlay|funds?|grant|tax|spending",
    "Law And Justice": r"court|judge|justice|judicial|police|crime|fir|legal|petition|prison|victim|pocso|ipc",
    "Child Rights": r"child|children|juvenile|anganwadi|infant|imr|school|students?|enrolment|poshan|nutrition",
    "Gender": r"gender|women|woman|girls?|maternal|mch|antenatal|sex ratio|female|beti",
    "Disaster Risk Reduction": r"flood|disaster|cyclon\w*|tsunami|calamit\w*|loss and damage|inundation|hazard|relief|landslide|embankment|drims|sdma",
    "Climate Action": r"climate|rainfall|temperature|lst|ndvi|ndbi|emission|heat|air quality|soil moisture|drought|mangrove|runoff|green",
    "Urban Development": r"urban|municipal|city|cities|ward|hospital|museum|parks?|housing|sanitation|water supply",
    "Coastal": r"coast\w*|sea level|tsunami|mangrove|fisheries|aquapark|sagar|marine",
}
SECTOR_PATTERNS = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in SECTOR_WORDS.items()}

# check -> (kind, meaning). "rule": wrong or missing; "review": a person should look.
CHECKS = {
    "geo_missing": ("rule", "No geography"),
    "geo_too_broad": ("rule", "Title names a place inside the geography (e.g. one state, geography India)"),
    "geo_all_states": ("rule", f"Lists {MANY_STATES} or more states of a country instead of the country"),
    "geo_mismatch": ("rule", "Title names a place the geography doesn't cover"),
    "geo_too_narrow": ("review", "Title reads national (India, State-wise) but the geography is narrower"),
    "geo_not_in_title": ("review", "Geography is a state or region but the title doesn't say where"),
    "geo_language": ("review", "Title names a language spoken outside the geography"),
    "geo_parent_and_child": ("review", "Lists a place and also places inside it"),
    "geo_description": ("review", "Description names places the geography doesn't cover"),
    "description": ("rule", f"Missing, placeholder, under {MIN_DESCRIPTION} or over {MAX_DESCRIPTION} characters, or same as title"),
    "description_copy": ("review", "Same description as another dataset"),
    "sectors": ("rule", "No sector"),
    "sector_mismatch": ("review", "Title and tags point to a different sector from the ones set"),
    "tags": ("rule", "No tags"),
    "few_tags": ("review", "Only one or two tags"),
    "license": ("rule", "No licence"),
    "organization": ("rule", "No organisation"),
    "resources": ("rule", "Published with no files"),
    "date_of_creation": ("rule", "Date of creation (required on the platform) missing, unreadable or in the future"),
    "date_is_upload": ("review", "Date of creation is the day the dataset was made on the platform"),
    "source_website": ("rule", "Source website (required on the platform) missing or not a web address"),
}


def parse_created(text: str) -> date | None:
    """Admin display dates: 'Nov. 16, 2026, 10:49 a.m.', 'June 30, 2025, 5:50 p.m.'."""
    m = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2}),\s+(\d{4})", text)
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
    except ValueError:
        return None


def parse_date(text: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text.strip()[:10], fmt).date()
        except ValueError:
            pass
    return parse_created(text)


INDIA = "2"


class Places:
    def __init__(self, geographies: dict[str, dict]) -> None:
        self.geo = geographies
        self.by_name: dict[str, list[str]] = defaultdict(list)
        for gid, g in geographies.items():
            self.by_name[g["name"]].append(gid)
        for city, state in CITIES.items():
            ALIASES.setdefault(city, state)
        names = sorted(list(self.by_name) + list(ALIASES), key=len, reverse=True)
        self.languages = re.compile(r"(?<![A-Za-z])(" + "|".join(LANGUAGES) + r")(?![a-z])", re.I)
        self.pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(n) for n in names if len(n) >= 3) + r")(?![a-z])")
        self.children: dict[str, list[str]] = defaultdict(list)
        for gid, g in geographies.items():
            if g["parent"]:
                self.children[g["parent"]].append(gid)

    def name(self, gid: str) -> str:
        g = self.geo.get(gid)
        return f"{g['name']} ({g['type'].title()})" if g else gid

    def ancestors(self, gid: str) -> list[str]:
        out, seen = [], set()
        while (parent := self.geo.get(gid, {}).get("parent")) and parent not in seen:
            out.append(parent)
            seen.add(parent)
            gid = parent
        return out

    def mentioned(self, text: str) -> set[str]:
        """Geography ids named in the text; a name the platform has twice counts as all of them."""
        found: set[str] = set()
        for m in self.pattern.finditer(text):
            found.update(self.by_name.get(ALIASES.get(m.group(1), m.group(1)), []))
        # "Andhra Pradesh" also contains no shorter state name, but "West Bengal" etc. are matched longest-first;
        # drop a place whose name sits inside another found place's name ("Delhi" in "New Delhi").
        names = {self.geo[g]["name"] for g in found}
        return {g for g in found if not any(self.geo[g]["name"] != n and self.geo[g]["name"] in n for n in names)}

    def language_states(self, text: str) -> dict[str, list[str]]:
        """Language named in the text -> ids of the states where it is mainly spoken."""
        out: dict[str, list[str]] = {}
        for m in self.languages.finditer(text):
            name = next(k for k in LANGUAGES if k.casefold() == m.group(1).casefold())
            ids = [g for st in LANGUAGES[name] for g in self.by_name.get(st, []) if self.geo[g]["parent"] == INDIA]
            out.setdefault(name, ids)
        return out

    def covers(self, selected: set[str], place: str) -> str:
        """How the selected geographies relate to a place: exact, broader, narrower or none."""
        if place in selected:
            return "exact"
        if selected & set(self.ancestors(place)):
            return "broader"
        if any(place in self.ancestors(s) for s in selected):
            return "narrower"
        return "none"


def check_geography(d: dict, places: Places) -> dict[str, str]:
    found: dict[str, str] = {}
    selected = set(d["geographies"])
    if not selected:
        hint = sorted({places.name(p) for p in places.mentioned(d["title"])})
        found["geo_missing"] = "none set" + (f"; title names {', '.join(hint)}" if hint else "")
        return found
    title_places = places.mentioned(d["title"])
    broad, mismatch = [], []
    for p in sorted(title_places, key=places.name):
        relation = places.covers(selected, p)
        # A place counts as covered if any same-named geography is covered (names can repeat across types).
        same = [g for g in places.by_name[places.geo[p]["name"]] if places.covers(selected, g) == "exact"]
        if same:
            continue
        if relation == "broader":
            broad.append(places.name(p))
        elif relation == "none":
            mismatch.append(places.name(p))
    title_names_parent = any(places.covers({p}, s) == "exact" for p in title_places for s in selected)
    if broad and not title_names_parent:
        found["geo_too_broad"] = f"title: {', '.join(broad)}; geography: {', '.join(places.name(s) for s in selected)}"
    if mismatch:
        found["geo_mismatch"] = f"title: {', '.join(mismatch)}; geography: {', '.join(sorted(places.name(s) for s in selected))}"
    # Many states of one country listed instead of the country.
    by_country: dict[str, list[str]] = defaultdict(list)
    for s in selected:
        if places.geo.get(s, {}).get("type") == "STATE" and places.geo[s]["parent"]:
            by_country[places.geo[s]["parent"]].append(s)
    for country, states in by_country.items():
        total = len([c for c in places.children[country] if places.geo[c]["type"] == "STATE"])
        if len(states) >= MANY_STATES:
            also = " (the country is listed too)" if country in selected else ""
            found["geo_all_states"] = f"{len(states)} of {total} states of {places.geo[country]['name']}{also}"
    # Parent and child both listed (skip when already reported as many states).
    pairs = [(s, a) for s in selected for a in places.ancestors(s) if a in selected]
    if pairs and "geo_all_states" not in found:
        parents = sorted({places.name(a) for _, a in pairs})
        found["geo_parent_and_child"] = f"{', '.join(parents)} and {len(pairs)} place(s) inside"
    # Title reads national but geography is narrower than a country.
    countries = {s for s in selected if places.geo.get(s, {}).get("type") == "COUNTRY"}
    if NATIONAL.search(d["title"]) and not countries and "geo_all_states" not in found:
        india_parts = [s for s in selected if places.geo.get(s, {}).get("name") != "India"]
        if india_parts and not (title_places - {g for g in title_places if places.geo[g]["name"] == "India"}):
            found["geo_too_narrow"] = f"title: '{NATIONAL.search(d['title']).group(0)}'; geography: " + ", ".join(
                sorted(places.name(s) for s in selected))
    # Geography is narrower than a country, but the title names no place or language at all.
    languages = places.language_states(d["title"])
    if not countries and not title_places and not languages and not NATIONAL.search(d["title"]):
        found["geo_not_in_title"] = "geography: " + ", ".join(sorted(places.name(x) for x in selected))
    # Title names a language spoken in states the geography doesn't cover (and the geography isn't India).
    wrong = []
    for language, states in languages.items():
        if states and all(places.covers(selected, st) in ("none", "narrower") for st in states):
            wrong.append(f"{language} ({' / '.join(places.geo[st]['name'] for st in states)})")
    if wrong:
        found["geo_language"] = f"title: {', '.join(wrong)}; geography: " + ", ".join(sorted(places.name(x) for x in selected))
    # Description names places outside the geography (review: descriptions mention neighbours, comparisons).
    outside = sorted(
        {places.name(p) for p in places.mentioned(d["description"]) - title_places
         if places.covers(selected, p) == "none"
         and not any(places.covers(selected, g) != "none" for g in places.by_name[places.geo[p]["name"]])}
    )
    if outside:
        found["geo_description"] = ", ".join(outside[:8]) + (f" and {len(outside) - 8} more" if len(outside) > 8 else "")
    return found


def check_other(d: dict, today: date) -> dict[str, str]:
    found: dict[str, str] = {}
    desc = d["description"]
    if not desc or PLACEHOLDER_TEXT.match(desc):
        found["description"] = "missing" if not desc else f"placeholder: {desc!r}"
    elif " ".join(desc.casefold().split()) == " ".join(d["title"].casefold().split()):
        found["description"] = "same as title"
    elif len(desc) < MIN_DESCRIPTION:
        found["description"] = f"{len(desc)} characters"
    elif len(d["description_html"]) > MAX_DESCRIPTION:
        found["description"] = f"{len(d['description_html'])} characters stored (with HTML)"
    if not d["sectors"]:
        found["sectors"] = "none"
    else:
        text = " ".join([d["title"], *d["tags"]])
        hits = {k: sorted({m.group(0).lower() for m in pat.finditer(text)}) for k, pat in SECTOR_PATTERNS.items()}
        wider = " ".join([text, d["description"]])
        others = {k: v for k, v in hits.items() if v and k not in d["sectors"]}
        best = sorted(others.items(), key=lambda kv: -len(kv[1]))[:2]
        suggestion = "; suggests " + "; ".join(f"{k} ({', '.join(v[:3])})" for k, v in best) if best else ""
        if d["description"] and not any(SECTOR_PATTERNS[sec].search(wider) for sec in d["sectors"] if sec in SECTOR_PATTERNS):
            found["sector_mismatch"] = f"set: {', '.join(d['sectors'])}; nothing in title, tags or description relates to it{suggestion}"
        elif not any(hits.get(sec) for sec in d["sectors"]) and suggestion:
            found["sector_mismatch"] = f"set: {', '.join(d['sectors'])}{suggestion}"
    if not d["tags"]:
        found["tags"] = "none"
    elif len(d["tags"]) < 3:
        found["few_tags"] = ", ".join(d["tags"])
    if not d["license"]:
        found["license"] = "none"
    if d["organization"] in ("", "-"):
        found["organization"] = "none"
    if not d["resources"]:
        found["resources"] = "no files"
    meta = d["metadata"]
    created_raw = next((v for k, v in meta.items() if k.startswith("Date of Creation")), "")
    created = parse_date(created_raw) if created_raw else None
    if not created_raw:
        found["date_of_creation"] = "missing"
    elif not created:
        found["date_of_creation"] = f"unreadable: {created_raw!r}"
    elif created > today:
        found["date_of_creation"] = f"{created} is in the future"
    elif created == parse_created(d["created"]):
        found["date_is_upload"] = f"{created}"
    website = next((v for k, v in meta.items() if k.startswith("Source Website")), "").strip()
    if not website:
        found["source_website"] = "missing"
    elif not re.match(r"https?://\S+\.\S+", website):
        found["source_website"] = f"not a web address: {website[:60]!r}"
    return found


def main() -> None:
    data = json.loads(SOURCE.read_text())
    places = Places(data["geographies"])
    today = date.today()
    datasets = data["datasets"]
    copies: dict[str, list[dict]] = defaultdict(list)
    for d in datasets:
        if len(d["description"]) >= MIN_DESCRIPTION:
            copies[" ".join(d["description"].casefold().split())].append(d)
    rows = []
    for d in datasets:
        found = {**check_geography(d, places), **check_other(d, today)}
        twins = [x for x in copies.get(" ".join(d["description"].casefold().split()), []) if x is not d]
        if twins:
            found["description_copy"] = "; ".join(x["title"] for x in twins[:3]) + (" ..." if len(twins) > 3 else "")
        rows.append({
            "id": d["id"], "title": d["title"], "organization": d["organization"],
            "geographies": ", ".join(sorted(places.name(g) for g in d["geographies"])),
            "sectors": ", ".join(d["sectors"]), "tags": ", ".join(d["tags"]), "license": d["license"],
            "files": len(d["resources"]),
            "date_of_creation": next((v for k, v in d["metadata"].items() if k.startswith("Date of Creation")), ""),
            "source_website": next((v for k, v in d["metadata"].items() if k.startswith("Source Website")), ""),
            "description": d["description"],
            "admin_url": ADMIN.format(id=d["id"]),
            "rule_problems": sum(1 for k in found if CHECKS[k][0] == "rule"),
            "review_flags": sum(1 for k in found if CHECKS[k][0] == "review"),
            **{f"check_{k}": found.get(k, "") for k in CHECKS},
        })
    rows.sort(key=lambda r: (-r["rule_problems"], -r["review_flags"], r["organization"], r["title"].casefold()))
    counts = Counter(k for r in rows for k in CHECKS if r[f"check_{k}"])
    summary = [{"check": k, "kind": kind, "meaning": text, "datasets": counts[k]} for k, (kind, text) in CHECKS.items()]
    # Tags that differ only by case or spacing, across the platform.
    spellings: dict[str, set[str]] = defaultdict(set)
    for d in datasets:
        for t in d["tags"]:
            spellings[" ".join(t.casefold().replace("-", " ").split())].add(t)
    tags = [{"tag": k, "spellings": " | ".join(sorted(v))} for k, v in sorted(spellings.items()) if len(v) > 1]
    OUT.write_text(json.dumps({"rows": rows, "summary": summary, "tags": tags}, ensure_ascii=False, indent=1))
    print(f"{len(rows)} datasets; no rule problems: {sum(1 for r in rows if not r['rule_problems'])}")
    for s in summary:
        print(f"  {s['datasets']:4}  {s['kind']:6} {s['check']}")
    print(f"  tags spelt more than one way: {len(tags)}")


if __name__ == "__main__":
    main()
