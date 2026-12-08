# P10e — Key columns: county, tax ID (CUI), SIRUTA

Status: draft, 2026-12-08 (Opus). Owner request (2026-12-08): "continue with the rest", after the plan "key columns, linked to `core-assets`, so that tables from different publishers can be joined".
Related: `docs/specs/P10-data-api.md` (P10e line), `docs/specs/P12-mcp.md`.

## Problem

The tables of data.gov.ro come from 111 organizations. Each one writes a county, a tax ID or a locality in its own way: `CLUJ`, `Cluj`, `Jud. Cluj`, `CJ`, `12`; `RO 4305857`, `4305857`; `Municipiul Cluj-Napoca`.
An agent or a user cannot filter many tables by one county, or find all tables that name one institution.
The blind question runs show the cost: a filter `eq "CLUJ"` gives a silent 0 in a table that holds `Cluj` (run 4, q05). County codes such as `jud=12` have no legend (run 4, set B).

## Measured (wave 2, tier A, 2026-12-08)

| Key | Tier-A tables with a column named like the key | Values |
|---|---|---|
| County | 3,703 of 24,968 (15%) | not measured |
| Tax ID (CUI) | 585 (834 columns) | 741 of the 834 columns hold 80% or more valid tax IDs (control digit). 736,340 of 749,721 distinct values are valid; 517,303 (69%) are in `institutii-publice` (16,918 tax IDs). |
| SIRUTA | 130 (149 columns) | not measured |
| Locality name | 1,089 (1,127 columns) | not measured |

The name patterns are a lower bound. A county column can have another name (`denumire`, `unitate`).

## Design

### Keys of the first version

| Key | Canonical value | Reference | How a value resolves |
|---|---|---|---|
| `county` | The 2-letter code of `judete.csv` (`CJ`, `B`) | `core-assets/data/geo/judete.csv` | Code, name or ASCII name, after case and diacritics are folded (`ş`/`ș`, `ţ`/`ț`). Prefixes `judetul`, `jud.` are removed. `Municipiul Bucuresti`, `Bucuresti`, `Sector 1`-`Sector 6` give `B`. A number 1-52 resolves only through the `JUD` field of SIRUTA, and only in a column whose name is a county name. |
| `cui` | The tax ID as an integer, without `RO` | none (the control digit); names from `institutii-publice/data/consolidated/institutii.csv` | `RO` and spaces removed; `.0` of a float removed; 2-10 digits; the control digit (key `753217532`) is right. |
| `siruta` | The SIRUTA code (integer) | `core-assets/data/geo/siruta-2026.csv`, then `siruta-2025.csv` | The code is in one of the two files. |

Not in the first version: a locality name to SIRUTA (it needs the county of the same row, and names repeat: 1,089 tables), and the year (the series already give a period). These are P10e3.

### Detection

A column is a key column when both tests pass:

1. **Name or values.** The name matches the key pattern, **or** (county only) the column is text with 10 or more distinct values, and 95% or more of them resolve.
2. **Values.** Of the distinct non-empty values, without the totals rows (`_total`):
   - `county`: 90% or more resolve.
   - `cui`: 80% or more have a valid control digit.
   - `siruta`: 80% or more are in SIRUTA.

Rationale for the thresholds: the tax-ID columns measured above have a clear split (741 columns at 80% or more). The county threshold is higher because a column of 42 county names has few values, and a few bad values are a large share. The builder measures the precision on a sample (see Measure) before the thresholds are final.

### Storage: `keys.duckdb` in the parsed folder

A new script `link-keys.py --parsed DIR --core-assets DIR --institutii FILE` writes it. It reads the parsed output and the two reference projects, and writes nothing else.

| Table | Columns | Note |
|---|---|---|
| `key_columns` | `table_id, column, key, method, resolved_share, distinct_values` | `method`: `name` or `values`. |
| `key_values` | `table_id, column, raw, key, value` | One row for each distinct raw value that resolves. It lets a filter `county = "CJ"` become `judet IN ('CLUJ', 'Cluj')` in each table. |
| `cui_names` | `cui, institutie_id, name, county` | From `institutii.csv`, for the tax IDs found in `key_values`. |
| `refs` | `source, path, sha1, rows, read_at` | Provenance of each reference file. |

Decision: a separate script, not a step of `enrich-catalog.py`. Rationale: the inputs are other projects, the run is short, and it can run again when `core-assets` changes, without the 7-minute enrich. Cost of the alternative: one fewer file, but each change of a reference file reruns the whole enrich.

Decision: read the reference files from their projects, by path, and record their SHA-1 in `refs`. Do not copy them into this repo. Rationale: the gov2 rule ("use `core-assets` for common reference data") and the list of stale copies in `core-assets/docs/projects.md`. The public bundle holds only the derived tables.

### API and MCP use (P10e2)

- `describe`: each key column shows `key` and `resolved_share`. A county column shows the codes found.
- `find_data`: new arguments `county` (a code or a name) and `cui`. A card stays when its table, or a member of its series, has rows for that value.
- `query`: a new argument `county` (and `cui`, `siruta`). The API turns it into a filter on the key column with the raw values of `key_values`. In a series, each member uses its own raw values.
- `column_values`: a key column shows the canonical value next to each raw value.
- REST: `GET /v1/keys/county/{code}` and `GET /v1/keys/cui/{cui}`: the tables and series that have rows for this value, with the row counts. For a tax ID, also the name and the `institutii-publice` id when the list has it.
- The citation of a tax-ID name adds: "Institution names: institutii-publice (org.gov2.ro)".

### Bundle

`tools/build-bundle.py` (P12c1) copies `keys.duckdb` filtered to the bundled tables.

## Measure

- The count of key columns and tables for each key and method, on tier A and on all tables.
- Precision: a sample of 50 county columns and 30 tax-ID columns, 10 of them near the threshold. Label each one by hand (is it really a county or tax-ID column of the table?). Report the errors.
- The `values` method: how many county columns it adds to the `name` method, and 10 examples.
- The 60 questions: the county questions (q01, q16, q23, q31, q36 and others) give the same answer with `county=` as with the ground-truth SQL (P10e2).

## Phases

| Phase | What | Needs |
|---|---|---|
| P10e1 | `link-keys.py`, `keys.duckdb`, tests, the measures above. No API change. | — |
| P10e2 | API and MCP use; bundle; docs. After P12c1 and P12b4, because all three change `api.py`. | — |
| P10e3 | Locality name to SIRUTA (with the county of the row); the year. | — |
| — | A public link to an `institutii-publice` record. | The owner of `institutii-publice`: a stable record URL. |

## Decisions

| Decision | Rationale | Cost of the alternative |
|---|---|---|
| P10e does not wait for the SEAP agreement with `institutii-publice`. | P10e reads `institutii.csv` only, and serves no SEAP data beyond the small files of data.gov.ro. The SEAP owner question stays with P10x (the files over 10 MB). | Waiting blocks the county key, which needs no other project. |
| County, tax ID and SIRUTA first; locality names later. | The three have a reference and a strict test. A locality name is ambiguous without the county. | Names first: more tables, but wrong links that are hard to see. |
| Filters on keys go through `key_values` (raw to canonical), not a new normalized column in the Parquet files. | No new parse; the Parquet files stay as the parser wrote them. | A normalized column needs a new parse of 55,446 tables and changes each table schema. |
