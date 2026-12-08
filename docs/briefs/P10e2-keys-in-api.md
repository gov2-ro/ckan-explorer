# Brief P10e2 — Key columns in the API and the MCP

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P10e-key-columns.md`, section "API and MCP use (P10e2)". Read the spec first.
Start after P12b4 is accepted: both change `api.py`. Build on the P12b4 code.

## Why

`keys.duckdb` (P10e1) knows the county, tax-ID and SIRUTA columns of 8,159 columns in the wave-2 tables, and how each raw value maps to a code.
The API does not use it yet. An agent still filters `judet = "CLUJ"` table by table, and cannot ask "which tables have data for Cluj" or "which tables name this institution".

## Scope

You may change `api.py`, `tests/test_api.py`, `tools/build-bundle.py`, and the docs (`docs/specs/P12-mcp.md`: a section "Additions of P10e2"; the `/docs` text in `api.py`).
Do not change `link-keys.py`, `parse-tables.py`, `enrich-catalog.py` or `eval/questions.json`.
Data (read only): `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2/` with `keys.duckdb`. Run your API on port 8014.

## Work

1. `api.py` attaches `keys.duckdb` read only when it exists. Without it, the API works as now, and the new arguments say that the keys are not available.
2. `describe`: each key column shows `key` and `resolved_share`. A county column also shows the codes found (up to 42).
3. `find_data`: new arguments `county` (a code such as `CJ`, or a name such as `Cluj`; folded) and `cui`. A card stays when its table, or a member of its series, has that value in `key_values`.
4. `query`: new arguments `county`, `cui` and `siruta`. The API turns each one into a filter `column IN (raw values)` on the key column of the table, from `key_values`. In a series, each member uses its own key column and raw values. Cast the raw text back to the column type (a DOUBLE column has `12.0`).
   - When the table has no key column of that kind, refuse with a hint that names the columns of the table.
   - When the table has two key columns of one kind (for example `judet` and `judet_autoritate`), refuse and ask for `key_column`.
5. `column_values` on a key column: each value shows its code.
6. REST: `GET /v1/keys/county/{code}` and `GET /v1/keys/cui/{cui}`. The answer lists the tables and series that have rows for the value, with the row counts, the tier and the link to the table. For a tax ID it also gives the name, the county and the `institutii-publice` id when `cui_names` has them, and the sentence "Institution names: institutii-publice (org.gov2.ro)".
7. `tools/build-bundle.py` copies `keys.duckdb` filtered to the bundled tables (all four tables; `cui_names` only for the tax IDs that remain).

## Tests

- `test_describe_shows_keys`, `test_find_data_county`, `test_query_county_filter_raw_values` (a table that writes `CLUJ` and one that writes `Cluj` give the same rows for `county="CJ"`), `test_query_county_in_series`, `test_query_two_county_columns_refused`, `test_keys_cui_endpoint`, `test_api_without_keys_file`, `test_bundle_copies_keys`.
- All existing tests pass.

## Measure and report

- For q01, q16, q23, q31 and q36 of `eval/questions.json`: the answer of `query` with `county=` equals the ground-truth value.
- `GET /v1/keys/county/CJ`: the count of tables and series, and the time.
- `GET /v1/keys/cui/<a tax ID of a ministry>`: the answer and the time.
- Startup time and peak RSS with `keys.duckdb`.
- Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests outside 127.0.0.1.
- Do not write to the parsed folder or to the mirror.
- Run long commands in the foreground, or with `run_in_background` and wait for the notification. Do not write sleep or poll loops. In particular, `pgrep -f PATTERN` inside a shell loop matches the loop itself and never ends. Stop each background process that you started before you report.
- Add an entry to `docs/ACTIVITY.md` (newest first, Done / Hard / Decided) and update the P10e lines of `docs/BACKLOG.md`.
