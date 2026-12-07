# Brief — P10c round 3: totals rows, merged cells, code-row headers, wide sparse tables (for Sonnet)

Read first: `CLAUDE.md`, the design `docs/specs/P12-mcp.md` (section "Totals rows"), the P10c2 entries in `docs/ACTIVITY.md` (yours and the Opus review), and `parse-tables.py`.

**Goal:** parser v3 (`PARSER_VERSION = 3`). Four fixes; measure v2 against v3 on wave 1. No requests.

## You may create or change

- `parse-tables.py`, `tests/test_parse_tables.py`, `tools/compare-datapusher.py`.
- Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v3/` (new). Do not write to the v1 or v2 folders: the API serves v2 now, and another agent reads it.
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (the P10c lines). Another agent edits these two files now: re-read each file right before you edit it, and insert only your own lines.

## Fixes

1. **Totals rows as a column.** Add a boolean Parquet column `_total` to every table: true on the rows that the totals rule finds (the rule that sets the issue `totals_row` now), false elsewhere. Also mark a row whose first non-empty text cell is a total word (`total`, `total general`, `totaluri`, `TOTAL:`), with case and diacritics ignored. Record the count of marked rows per table in the catalog. Do not remove any row.
2. **Vertical merged cells in the data.** A merged range that spans rows below the header fills its value down into each row of the range. Example: `anexa-1_2025.xls`, sheet "Natura Tranzactiei" (resource a48d3f4c-9774-45f1-99fa-02a22e0d71b4): column A must hold the category on all 21 rows; v2 leaves 15 of them empty. Flag the issue `merged_cells_filled`.
3. **A code row taken as the header.** v2 takes a code row as the header in 164 tables, all at confidence 0.7 or more (example 4e9e71f5-de27-4eca-82a3-4f07a855dd0d: header `C0, C1, … C4=C2+C3`; v1 took the real header above it). When the header candidate is a code row, use the header-like row above it, and keep the codes in `columns.notes`. A header of bare column letters in order (`A, B, C`) is a code row too. If no header-like row is above it, keep the table, with a confidence of 0.5 or less. Opus's count script: `/private/tmp/claude-501/s/093901662856/scratchpad/q-code.py`.
4. **Wide sparse tables.** 88 tables have 200 or more columns (up to 16,198); they hold 315 MB of the 760 MB. One stray row fills each column. Move the values of columns that have a blank header and at most one value into the table `notes` (with the column position), then drop those columns. Report the tables that still have 200 or more columns, and why.

## Tests (names)

- `test_total_column_marks_totals_rows`
- `test_vertical_merge_filled_down`
- `test_code_row_header_uses_row_above`
- `test_letter_header_is_code_row`
- `test_sparse_wide_columns_to_notes`

All tests of rounds 1 and 2 must still pass.

## Measure (v2 against v3; give both numbers each time)

- Status by real format; tables; data rows; confidence classes; Parquet bytes; run time.
- Labels: `labels.csv`, `labels-holdout.csv`, `labels-wave1.csv` (tuning 40, hold-out 20). No set may get worse. If one does, say which file and why.
- Code-row headers (Opus script): count in v2 and in v3.
- Tables with 200, 1,000 or more columns; the maximum.
- Rows marked `_total`, and tables with one or more.
- The "Natura Tranzactiei" table: rows with an empty first column in v2 and in v3.
- `tools/compare-datapusher.py` classes.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `api.py`, `explorer/`, `mirror-files.py`, or the labels of earlier rounds.
- Run the parser with `python -I` (the files are untrusted), in the venv `/private/tmp/claude-501/s/093901662856/scratchpad/venv-p10a`. A full run takes about 20 minutes; run it in the background.
- The mirror is `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/` (read only). Do not read `data.gov.ro-mirror-staging/`: a download writes there now.
- No network requests. Report what you measured and what you assumed.
