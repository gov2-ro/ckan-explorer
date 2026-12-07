# Brief — P10a parse spike (for Sonnet)

Read first: `CLAUDE.md` and the design `docs/specs/P10-data-api.md`. This spike measures. It builds no API.

**Question to answer:** what share of the data.gov.ro tabular files and ANPM XML files can a simple parser turn into clean tables, with the right header?

## You may create or change

- `tools/parse-spike.py` (one script; sub-commands `sample`, `download`, `parse`, `report` are fine).
- `data/data.gov.ro/spike-p10a/` (gitignored): `sample.csv`, `report.jsonl`, `labels.csv`, `summary.json`.
- `/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/files/`: the downloaded files (owner, 2026-12-07). Check that `/Volumes/DCx2` is mounted before the download; stop if it is not. DCx2 had 5.2 GB free.
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (flip P10a).

## Steps

1. **Sample** (seed 42). Read `data/data.gov.ro/datasets.jsonl`. Take tabular resources (format CSV, XLS, XLSX, ODS) with a known size under 10 MB, or an unknown size.
   - 300 files: 100 XLSX, 90 XLS, 80 CSV, 30 ODS.
   - Half of each format with `datastore_active` true, so that a DataPusher header exists for comparison.
   - At most 10 files from one organization. Spread the files over the years of `created`.
   - Add 20 ANPM XML files (organization `agentia-nationala-pentru-protectia-mediului`): different stations, years and months.
2. **Download** to `/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/files/<resource_id>/`. Use the standard library (see `tools/download-resources.py`, which upgrades `http://` to `https://`). Sleep 0.5 s between requests. Stop a file at 10 MB. Record the HTTP status, bytes, content type and the first 8 bytes (the real format can differ from the `format` field).
   - Downloaded files are untrusted. Run every parser with `python3 -I`, from outside the files folder.
3. **Parse.** Use a venv in the session scratchpad with `python-calamine` and `duckdb`, not in the repo.
   - Spreadsheets: `python-calamine`, all sheets.
   - CSV: decode as UTF-8; if that fails, as cp1250. Use DuckDB `read_csv` with auto-detection. Record the encoding and the delimiter.
   - In each sheet, find the tables (blocks of rows with a blank row or a width change between them). For each table, find the header row with a simple rule, and write down the rule.
   - ANPM XML: write a small adapter to one long table (station, parameter, time, value, plus the attributes you find). List the schema variants.
4. **Labels.** Open 40 sample files yourself (look at the top 25 rows of each sheet). Write the true header row and the issues in `labels.csv`: `resource_id, sheet, table, header_row, issues`.
5. **Compare.** Compare the detected header with the labels, and with the DataPusher header for the DataStore files. The DataPusher header is in `data/data.gov.ro/fields.jsonl` (P8) if it exists. Otherwise, use `datastore_search?limit=0` for those files only (at most 150 requests).

## Measures (in `summary.json` and the report)

- By format: downloaded, real format differs from `format`, parsed with no error, sheets per file, tables per sheet.
- Header detection: share right against the 40 labels; agreement with DataPusher.
- Issue counts: title rows above the header, header on 2 or more rows, merged cells, totals rows, notes below the table, years as columns, empty columns.
- Encodings and delimiters found in the CSV files.
- Parse time per file (median, maximum).
- ANPM: rows per file, schema variants, files with no readings.
- **Forecast:** the share of all 39,804 resources that would give at least one good table. Show the calculation.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, or the main scripts.
- Stay under 500 requests in total. Stop and report if you go over.
- Report what you measured and what you assumed, separately.
