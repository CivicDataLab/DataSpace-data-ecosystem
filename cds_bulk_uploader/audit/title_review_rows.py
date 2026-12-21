"""New "Before & After" rows from the 2026-12-21 title-vs-description review (offline).

Reads out/sheet-<day>/review/titles_result_01.json (the Haiku review), the batch it reviewed, and today's
published list. Applies the decisions below, written after checking each finding against the description and
the files. Writes out/sheet-<day>/new_rows.json: rows A to J for the bottom of the tab.

    python title_review_rows.py [--day 2026-12-21]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINK = "https://civicdataspace.in/datasets/{}"
REVIEW = "Title vs description review"

# dataset id prefix -> decision. "title": the After to use (None keeps the review's proposal);
# "found"/"status" override the defaults; "note" is added to the row's Note; "reject" drops the finding.
DECISIONS: dict[str, dict] = {
    "2e97e3e2": {"title": "Dogri-Hindi Parallel Text Corpus", "found": "Sheet edit 2026-12-21 + " + REVIEW,
                 "status": "To apply",
                 "what": "Named the corpus and its language pair",
                 "note": "Title written in the sheet on 2026-12-21, in the After of the Geography row for this "
                         "dataset; the review agrees. The geography question (Himachal Pradesh, while Dogri is "
                         "spoken mainly in Jammu and Kashmir) is still open in that row"},
    "44669ce4": {"title": "Pali Buddhist Verses", "found": "Sheet edit 2026-12-21 + " + REVIEW,
                 "status": "To apply",
                 "what": "Said what the texts are",
                 "note": "Title written in the sheet on 2026-12-21, in the After of the Geography row for this "
                         "dataset; the review agrees. The geography question (Bihar and India both listed) is "
                         "still open in that row"},
    "f03bd4b0": {"title": "Kangri-Hindi Parallel Text Corpus", "found": "Requested 2026-12-21 + " + REVIEW,
                 "status": "To apply",
                 "what": "Called it the parallel corpus its description says it is, worded like the Dogri title",
                 "note": "Its file is a registry row named 'Hindi-Kangri Parallel Corpus' (Mendeley Data). Not "
                         "the same as 'Kangri-Hindi Dataset' (NIT Hamirpur, about 26,000 parallel sentences plus "
                         "monolingual text, a dictionary and folk songs), but the two parallel corpora may overlap"},
    "38dd6319": {"title": "Kangri Monolingual and Kangri-Hindi Parallel Corpora",
                 "what": "Said it holds monolingual text and a parallel corpus",
                 "note": "Its file is a registry row named 'Kangri Monolingual and Hindi-Kangri Parllel Corpora' "
                         "(NIT Hamirpur). The title leaves out the dictionary and folk songs, poems and ghazals "
                         "the description also lists. Today its title 'Kangri-Hindi Dataset' sits next to the "
                         "parallel corpus 'Kangri Dataset', which invites mix-ups"},
    "4c387b40": {"title": "BHRAM-IL: Gujarati Health Hallucination Questions",
                 "what": "Said what the questions are, and that this is the health part"},
    "4c7598be": {"title": "BHRAM-IL: Marathi Health Hallucination Questions",
                 "what": "Said what the questions are, and that this is the health part"},
    "9d50ff35": {"title": "BHRAM-IL: Odia Health Hallucination Questions",
                 "what": "Said what the questions are, and that this is the health part"},
    "1c1d7e48": {"title": "IndicSafe: Multilingual AI Safety Benchmark Prompts",
                 "what": "Said what IndicSafe is",
                 "note": "The file holds 6,000 translated prompts"},
    "61e361a7": {"title": None, "what": "Said what odia-arc is"},
    "0681f7e5": {"title": None, "what": "Said what XL-Sum is",
                 "note": "Also check the geography: it is India, but the data covers 44 languages from BBC News, "
                         "most of them not Indian"},
    "ba4edec4": {"title": "Assamese Poetry Text Corpus",
                 "what": "Called it a collection of poems, not one poem",
                 "note": "Poems scraped from arambhani.com to train a poem generator; the bracketed কবিতা "
                         "('poem') is dropped"},
    "080356e2": {"reject": "The file's appointment dates run 1950 to 2019, so the title's period is the "
                           "appointment years; the later dates the review cited are retirement dates"},
}
BHRAM_NOTE = ("Check: the file holds 48 Medicine and Health questions in {lang}, while the description describes "
              "the whole BHRAM-IL benchmark (36,047 questions in five languages); the description should say "
              "this is the health part, or the full set should be uploaded")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-21")
    args = parser.parse_args()
    base = HERE / "out" / f"sheet-{args.day}"
    results = json.loads((base / "review" / "titles_result_01.json").read_text())
    published = {r["id"]: r for r in json.loads((base / "published_list.json").read_text())}
    rows, rejected, unhandled = [], [], []
    for r in results:
        if not r["problem"]:
            continue
        did = r["dataset_id"]
        decision = next((v for k, v in DECISIONS.items() if did.startswith(k)), None)
        if decision is None:
            unhandled.append(did)
            continue
        if "reject" in decision:
            rejected.append({"dataset_id": did, "title": r["title"], "proposal": r["proposed_title"],
                             "why": decision["reject"]})
            continue
        after = decision["title"] or r["proposed_title"]
        notes = [f"The review found: {r['what_is_wrong']}"]
        if decision.get("title") and decision["title"] != r["proposed_title"] and r["proposed_title"]:
            notes.append(f"The review proposed \"{r['proposed_title']}\"")
        if decision.get("note"):
            notes.append(decision["note"])
        if did.startswith(("4c387b40", "4c7598be", "9d50ff35")):
            lang = r["title"].split("(")[-1].rstrip(")")
            notes.append(BHRAM_NOTE.format(lang=lang))
        org = published[did]["organization"]
        rows.append([
            published[did]["title"], "-" if not org or set(org) == {"-"} else org, "Title", published[did]["title"],
            after, decision["what"], decision.get("found", REVIEW), decision.get("status", "To decide"),
            "; ".join(n.strip().rstrip(".") for n in notes), LINK.format(did),
        ])
    order = {"To apply": 0, "To decide": 1}
    rows.sort(key=lambda row: (order.get(row[7], 9), row[0].casefold()))
    (base / "new_rows.json").write_text(json.dumps({"rows": rows, "rejected": rejected}, ensure_ascii=False, indent=1))
    print(f"{len(rows)} new rows; {len(rejected)} findings rejected; unhandled: {unhandled}")
    for row in rows:
        print(f"  {row[7]:9} | {row[3]} -> {row[4]} ({len(row[4])})")


if __name__ == "__main__":
    main()
