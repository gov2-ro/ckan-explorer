# Brief — P10c parse files to tables (for Sonnet)

Read first: `CLAUDE.md`, the design `docs/specs/P10-data-api.md` (sections "Architecture", "P10a results", "Decisions"), and the P10a entry in `docs/ACTIVITY.md`. Start from the spike code `tools/parse-spike.py` (rule v2, the ANPM adapter, the format sniffing).

**Goal:** a parser that turns downloaded resource files into Parquet tables and one catalog DuckDB. The API (P10d) reads only this output. This round runs on the 320 spike files. It sends no requests.

## You may create or change

- `parse-tables.py` (repo root).
- `tests/test_parse_tables.py` and small synthetic fixtures in `tests/fixtures/parse/`. Do not put downloaded portal files in the repo.
- Output folder: `/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/parsed/` (check the mount first).
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (P10c).

## Interface

```sh
python parse-tables.py --files DIR --catalog data/data.gov.ro/datasets.jsonl --out DIR \
    [--fields data/data.gov.ro/fields.jsonl] [--only RESOURCE_ID ...] [--debug]
```

- `--files`: one folder per resource id (the layout of the spike and of the P10b mirror).
- Incremental: skip a resource when its source `sha256` equals the one in the catalog.
- `--debug`: verbose log of each decision (format, blocks, header row, confidence).
- Dependencies: `python-calamine` and `duckdb` only. Use a venv in the session scratchpad. Run with `python3 -I`; the input files are untrusted.

## Output

- `<out>/tables/<resource_id>/<sheet>-<table>.parquet`. Columns get SQL-safe unique names (slug of the source text; `col_<n>` for a blank cell). Keep values as text when a column mixes types. DuckDB infers types only for clean columns.
- `<out>/catalog.duckdb`, tables:
  - `resources`: resource id, package id, organization, declared format, real format, bytes, sha256, status (`ok`, `no_table`, `error`, `skipped_large`), error.
  - `tables`: table id (`<resource>/<sheet>/<table>`), resource id, sheet name, header rows (first and last), data rows, columns, confidence (0-1), issues (list), Parquet path.
  - `columns`: table id, position, source text (the joined header rows), name, type, share of empty cells.
  - `datapusher`: for DataStore resources, whether the DataPusher field list equals our header (from `fields.jsonl`).
- `<out>/review.csv`: tables with confidence under 0.7, worst first, with the reason.
- An ANPM view: `anpm_air_quality` as a union of all ANPM Parquet files (long table, as in the spike). A file with no readings gets status `no_table` and issue `no_readings`, not `error`.

## What the parser must handle (from P10a)

1. Real format by magic bytes; `format` is wrong in about 2% of files. A Word or PDF file gets `no_table`.
2. CSV: UTF-8, cp1250, UTF-16; delimiters `,` `;` `|` `^` `\t`, with a fallback list when the sniff gives one column. DuckDB with `parallel=False`.
3. All sheets; several blocks per sheet. Drop title and note blocks, but record their text as table notes.
4. Header rule v2, plus: a header on 2 or more rows becomes one name per column (join the parts with " / "); merged cells fill to the right.
5. Totals rows and notes below the table: flag them as issues, keep the rows.
6. Float header names (`2008.0` becomes `2008`); duplicate names get a suffix.
7. Two-column data dictionaries and transposed tables: detect them and flag them; store them as they are.
8. A file over 10 MB: status `skipped_large` (P10x).

## Tests (names)

- `test_sniff_xlsx_named_xls`
- `test_csv_cp1250_semicolon`
- `test_csv_caret_delimiter_fallback`
- `test_title_rows_skipped_header_found`
- `test_two_row_header_joined`
- `test_two_tables_in_one_sheet`
- `test_totals_row_flagged_not_dropped`
- `test_float_and_duplicate_names`
- `test_anpm_no_readings_is_no_table`
- `test_incremental_skips_same_sha256`

## Run and report

Run on the 320 spike files. Report:
- Resources by status and by real format; tables in total; Parquet size against source size; run time.
- Header accuracy against `data/data.gov.ro/spike-p10a/labels.csv` and `labels-holdout.csv`. It must not be lower than rule v2 in the spike (34 of 40, 9 of 12).
- Confidence distribution, and the size of `review.csv`. Is confidence under 0.7 a good predictor of a wrong header on the labeled files?
- DataPusher agreement.
- What you measured, and what you assumed.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, or the other main scripts. Do not change the spike labels.
- No network requests in this round.
