---
description: Help fill in a cds-bulk workbook for a folder of tables, ready for `cds-bulk check`
argument-hint: <folder of data files> [workbook.xlsx]
---

Help me prepare a cds-bulk workbook for the tables in: $ARGUMENTS

Read `docs/filling-the-sheet.md` first and follow it: it is the data team's guidelines for every column.

1. **Look at the files.** List the folder, and read the headers and a few rows of each table. Group them into
   datasets (one measure or record type from one publisher; its periods are its files). Show me the grouping,
   with a proposed `key` per dataset and the period of each file, and wait for my OK before writing anything.
2. **Write the workbook.** If none exists yet, run `uv run cds-bulk template <workbook>` (put it under
   `batches/`, which is git-ignored). Fill in the `batch` and `datasets` sheets with openpyxl, keeping the
   template's formatting. Set each dataset's `folder`, then run `uv run cds-bulk scan <workbook>` and
   `uv run cds-bulk columns <workbook>`.
3. **Describe what the files and the source show.** Draft titles, summaries, caveats, tags and column
   descriptions from the files and from any documentation I point you to. Then:
   - **Never invent a licence, a source website, a publisher or a date of creation.** Leave them blank and ask
     me.
   - **Never guess what a column means.** When neither the source nor the files make it plain, write
     `Not explained by the source.` and list those columns for me.
   - **Never infer a unit, a currency or a scale** (lakh, crore) from the values.
   - Use only sector, geography and licence names from `dataspace/reference.json` (the workbook's `lists`
     sheet).
4. **Check.** Run `uv run cds-bulk check <workbook>` and fix every error you can from what you know. Tell me
   about the rest, and about every warning you left.
5. **Preview.** Run `uv run cds-bulk preview <workbook>` and give me the path to `preview.md`.

Stop there. **Never run `cds-bulk upload`, `cds-bulk dataspace check` or `cds-bulk reference refresh`.** They
talk to DataSpace, and I run them myself. Never open, print or search `.env`.
