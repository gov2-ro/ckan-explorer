# Brief — P10c round 2: parser fixes from the wave-1 run (for Sonnet)

Read first: `CLAUDE.md`, the P10c brief `docs/briefs/P10c-parse-tables.md`, the P10c and "wave-1 parse" entries in `docs/ACTIVITY.md`, and `parse-tables.py`.

**Goal:** fix the parser defects that the wave-1 run showed, and measure the gain against the v1 run. Set `PARSER_VERSION = 2`. This round sends no requests.

## You may create or change

- `parse-tables.py`, `tests/test_parse_tables.py`.
- `tools/compare-datapusher.py` (new; see "Measure").
- `data/data.gov.ro/spike-p10a/labels-wave1.csv` (new labels; see step 1).
- Output folder: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v2/` (new). Do **not** write to `data.gov.ro-parsed/`: the API reads it now.
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (the P10c lines).

## Inputs

- Mirror: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/` (5,753 files; read only).
- v1 output for comparison: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed/catalog.duckdb` (read only).
- Opus's comparison script: `/private/tmp/claude-501/s/093901662856/scratchpad/q-dp3.py`. Turn it into `tools/compare-datapusher.py --catalog FILE`.
- Venv: `/private/tmp/claude-501/s/093901662856/scratchpad/venv-p10a`. Run the parser with `python -I`; the files are untrusted.

## v1 baseline (wave 1, measured 2026-12-07)

- 5,753 files: `ok` 5,352 (93.0%), `no_table` 367, `error` 34. 14,580 tables; 11,460 (79%) with confidence 0.7 or more. Run time 18 min.
- Labels: 34 of 40 (tuning), 10 of 12 (hold-out).
- Against the DataPusher header (1,475 resources): same names 855. Ours better: DataPusher took a code row 85, DataPusher used the wrong code page 79. Ours worse: section row joined into the header 99, no table 123 (94 `no_table`, 16 `error`, 13 another table first). Other 233 (mixed).

## Step 1: label first, before you change the parser

Pick 60 wave-1 resources at random (seed 42), stratified by real format (xlsx 36, xls 14, csv 7, ods 3). For each file, record the right header rows (first, last) of the first table, or "no table". Write `labels-wave1.csv` (columns as in `labels.csv`). Use the first 40 rows for tuning. Do not look at the last 20 until the end; they are the hold-out.

## Fixes (in order of count)

1. **Section rows.** A row with one non-empty cell (or one merged cell across the table), directly below the header or inside the data, is a section label. Do not join it to the header. Example: MS payment files, header `articol / cheltuieli de personal` (26ec1788, 0773ef51, a24f5ccd). Put the label in a new text column `section`, filled down, and drop the row. Flag the issue `section_rows`.
2. **Code rows.** A row next to the header whose cells are all short codes (`c0`, `co`, `c4=c2+c3`, `1 2 3 …`, `col1`) is a code row. Drop it from the header and the data. Keep each code in `columns.notes` (add the column). Examples: 5ba8de2a, 4e9e71f5, 77da2239.
3. **No table where DataPusher found one** (123 files). Find the main causes in these files and fix them. Known case: a header row of years (`2019, 2020, …`) with a text cell first (84784ae1, 7a69809c). Report the causes with counts.
4. **CSV sniff errors** (32 files: "Error when sniffing file"; 2 conversion errors). Add a fallback: our own delimiter, `all_varchar=true`, `strict_mode=false`, `null_padding=true`; then the Python `csv` module.
5. **Duplicate names from the blank-cell fill.** Fill a blank header cell from the left only when the column has data. Drop a column that is blank in the header and empty in all data rows. Examples: f8536dce (`nr. crt, nr. crt, …`), a77e7c15 (two trailing blank columns).
6. **Title row as header.** A row with 2 or fewer non-empty cells is not the header of a table with 4 or more columns. Example: fe1168c8 (`anexa 3/13/01, mii lei`).
7. Backlog follow-ups:
   - Store a block with no header (names `col_<n>`, confidence 0.3 or less, issue `no_header`). Example: 5d6b1647.
   - Romanian numbers (`1.234,56`, `12,5`, `12,5%`): type the column as a number when 95% or more of its non-empty cells parse. Otherwise keep text. Record the format in `columns`.
   - The view `anpm_air_quality`: give paths relative to the output folder, or tell the API how to build the view. Do not edit `api.py`; describe the change in the report.

## Tests (names)

- `test_section_row_not_joined_to_header`
- `test_code_row_dropped`
- `test_year_header_row_found`
- `test_csv_sniff_failure_falls_back`
- `test_blank_header_fill_only_over_data`
- `test_title_row_with_two_cells_not_header`
- `test_headerless_block_stored`
- `test_romanian_numbers_typed`

All tests of round 1 must still pass.

## Measure (v1 against v2; give both numbers each time)

- Resources by status and by real format; tables; confidence classes; run time; Parquet bytes.
- Labels: `labels.csv`, `labels-holdout.csv`, and `labels-wave1.csv` (tuning 40, hold-out 20). No label set may get worse. If one does, say which file and why.
- `tools/compare-datapusher.py` classes. The "ours worse" classes must drop.
- Confidence: on the 60 wave-1 labels, is under 0.7 a good predictor of a wrong header? Propose new penalties only if the labels support them.
- Parquet is 39% of the source size in v1 (17% in the spike). Find out why in one paragraph (many small files? text columns?). Do not change it in this round.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, `api.py`, `mirror-files.py`, or the spike labels `labels.csv` and `labels-holdout.csv`.
- No network requests. Do not touch other folders on geana.
- Report what you measured and what you assumed.
