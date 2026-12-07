# Brief P13 — Data-quality analysis of data.gov.ro (numbers and findings)

Author: Opus, 2026-12-08. Builder: Sonnet. Owner request (2026-12-07): "present an analysis, with data quality, what's usable, what's not".

## Goal

A script computes the numbers of the analysis from the catalogs, so that the analysis can run again after each wave and each parser version.
A findings document explains them with real examples.
Opus designs and publishes the page from your output. Do not build a web page.

## Inputs (read only)

- The portal catalog: `data/data.gov.ro/datasets.jsonl` (5,277 datasets, 131 organizations, 39,996 resources).
- The mirror manifest: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/manifest.jsonl`. Opus merges the wave-2 download into the mirror soon; until then the mirror holds wave 1 only.
- A parsed folder: `catalog.duckdb`, `enrich.duckdb`, `tables/`, `series/`. Use `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v5/` now. The script takes the folder as an argument, because Opus runs it again on the wave-2 folder.
- The question runs: `eval/runs/*/grade.txt` and `answers.json`.
- The label files in `data/data.gov.ro/spike-p10a/` (tier-A precision).
- The activity log `docs/ACTIVITY.md` holds the measured numbers of each step: P8 (DataStore), P10b (download), P10c (parser), P12a (tiers), and the question runs.

## Part 1 — `tools/quality-report.py`

Usage: `python tools/quality-report.py --catalog FILE --manifest FILE --parsed DIR [--evals eval/runs] --out FILE.json`.
Standard library plus duckdb. No network requests. It writes one JSON file with these sections:

1. **Funnel.** Datasets, then resources, then tabular resources (by declared format), then in download scope, then downloaded, then parsed with one table or more, then tables, then tier A. Give the count at each step, and the reason for each loss: format, size limit, HTTP error, wrong format label, no table, tier B or C.
2. **Formats.** Declared format against the detected format. Count the files that lie about their format (for example an XLSX named `.xls`, HTML named `.csv`).
3. **Organizations.** For each organization: datasets, resources, tabular resources, files parsed, tables, tier-A share, the most common defects, and the date of the last update. Rank the 15 best and the 15 worst by tier-A share, for organizations with 20 tables or more.
4. **Defects.** For each defect class: the count of tables, the share, and 3 real examples (table id, file URL, one line of what is wrong). Use the issues of the parser and the tier reasons of enrich. Classes:
   - title rows;
   - merged or multi-row headers;
   - code rows;
   - totals rows;
   - numbers stored as text;
   - Romanian and English number formats;
   - encodings;
   - wide sparse sheets;
   - lost header cells;
   - category columns written once;
   - CSV rows that DuckDB could not read.
5. **Series.** Series count and members; series across datasets; header drift (columns added, removed, renamed); duplicate files; repeated content (the same rows published as a new period). Give the counts and 5 examples each.
6. **Freshness.** Resources by year of `last_modified`. Datasets not updated for 2 years or more.
7. **Usability for an assistant.** Tier-A precision from the label files (each sample with its size). Question-run results (right share for each run, tool calls).
8. **Licences.** Datasets by licence.

Each number carries its source (the query or the file). The script prints a short summary.

## Part 2 — `docs/quality/data-gov-ro-findings.md`

- At most about 1,500 words, in Simplified Technical English.
- Sections:
  - what is usable;
  - what is not, and why;
  - the common defects, each with a real example;
  - series and header drift;
  - duplicates and repeated content;
  - freshness;
  - what an assistant can answer today;
  - advice to publishers (5 to 8 rules, each tied to a defect and its count).
- Each number comes from the JSON. Name the file that holds the number. Say where a number is a sample and give the sample size.
- Name organizations in the rankings, because the data is public. Write the findings neutrally: a low score is a fact about the files, not a judgement of the people.

## Measure and report

- The run time of the script on v5, and the JSON size.
- The funnel numbers, the defect counts and the rankings, in the report.
- What you could not compute, and why.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`. Do not write to the mirror or to a parsed folder.
- Do not change `api.py`, `parse-tables.py`, `enrich-catalog.py` or `explorer/`: other work uses them now.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` right before you edit them. Add one activity entry, and insert only your own lines.
- Stop and ask if a step changes the spec, an ADR or a dependency.
