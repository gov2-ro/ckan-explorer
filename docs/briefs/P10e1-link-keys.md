# Brief P10e1 — Key columns: detection and `keys.duckdb`

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P10e-key-columns.md` (read it first; it is the source of truth).

## Goal

Build `link-keys.py`. It finds the county, tax-ID (CUI) and SIRUTA columns of the parsed tables, resolves their values, and writes `keys.duckdb` into the parsed folder. No API change in this phase (that is P10e2).

## Scope

You may create `link-keys.py` (repo root, next to `enrich-catalog.py`) and `tests/test_link_keys.py`.
Do not change any other code file. Another agent changes `api.py`, `tools/` and the docs now.
**Do not edit `docs/ACTIVITY.md` or `docs/BACKLOG.md`.** Put the text of your activity entry (Done / Hard / Decided, with the numbers) and your backlog lines at the end of your report. Opus adds them.

Inputs (all read only):
- Parsed output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2/` (`catalog.duckdb`, `enrich.duckdb`, `tables/`).
- `core-assets`: `/Users/pax/devbox/gov2/core-assets/data/geo/judete.csv`, `siruta-2026.csv`, `siruta-2025.csv` (semicolon separated, with a BOM).
- `institutii-publice`: `/Users/pax/devbox/gov2/institutii-publice/data/consolidated/institutii.csv` (column `cif`).
Do not edit the two projects.

Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2/keys.duckdb` (a new file; write it through a temporary name and rename it at the end). No other file in the parsed folder.

## Work

1. `link-keys.py --parsed DIR --core-assets DIR --institutii FILE [--tiers A,B,C] [--debug]`. Default tiers: all.
2. The detection, the thresholds and the four tables (`key_columns`, `key_values`, `cui_names`, `refs`) as the spec says.
3. County values: build the lookup from `judete.csv` (code, name, ASCII name) and the SIRUTA `JUD` numbers (the county rows of SIRUTA have `NIV=1`). Add `B` for Bucharest and its sectors. Fold case and diacritics, including the cedilla forms `ş` and `ţ`.
4. The tax-ID control digit: key `753217532`. Reverse the digits without the control digit, multiply with the reversed key, sum, multiply by 10, take the rest of division by 11; 10 gives 0. The result equals the control digit.
5. Leave out the rows of a table where `_total` is true.
6. A `--debug` flag logs each column that it tests, with the share that resolved.

## Tests (`tests/test_link_keys.py`)

- `test_county_values_resolve` (codes, names, `Jud. Cluj`, `CLUJ`, `Mun. Bucuresti`, `Sector 3`, cedilla forms).
- `test_cui_control_digit` (valid and invalid numbers, `RO` prefix, a float `12345674.0`).
- `test_detection_thresholds` (a small fixture: a county column at 95% passes; one at 80% does not).
- `test_output_tables` (the four tables exist, with the spec columns).

## Measure and report

- Run time and the size of `keys.duckdb`.
- Key columns and tables for each key and method (`name`, `values`), on tier A and on all tables.
- Precision: the samples of the spec (50 county columns and 30 tax-ID columns, 10 of them near the threshold). Write the sample to `/private/tmp/claude-501/s/093901662856/scratchpad/p10e1/sample.csv` with your label and a one-line reason for each. Opus checks 10 of them.
- 10 examples of county columns that only the `values` method found.
- The counties of the 60 questions: for q01, q16, q23, q31, q36, check that the table of the question has a county key, and that `key_values` maps its raw value to the right code.
- Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests.
- Run long commands in the foreground, or with `run_in_background` and wait for the notification. Do not write sleep or poll loops. Stop each background process that you started before you report.
