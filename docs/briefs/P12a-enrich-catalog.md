# Brief — P12a kinds, tiers and series (for Sonnet)

Read first: `CLAUDE.md`, the design `docs/specs/P12-mcp.md` (sections "Usable tables", "Series"), `api.py`, and the catalog schema in `parse-tables.py`.

**Goal:** a catalog step that gives each table a kind and a tier, links translations, and groups tables into series with periods. The API and the explorer show the result. This round sends no requests.

## You may create or change

- `enrich-catalog.py` (new, repo root), `tests/test_enrich_catalog.py` (new).
- `api.py`, `tests/test_api.py`, `explorer/` (small changes only; see below).
- `data/data.gov.ro/spike-p10a/labels-kinds.csv` (new labels; see step 1).
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (the P12a line). Another agent edits these two files now: re-read each file right before you edit it, and insert only your own lines.

## Interface

```sh
python enrich-catalog.py --parsed DIR --catalog data/data.gov.ro/datasets.jsonl [--debug]
```

- Reads `DIR/catalog.duckdb` (read only) and the Parquet files. Writes `DIR/enrich.duckdb` (replaced on each run) and `DIR/review-kinds.csv`.
- Dependencies: `duckdb` only. Use the venv `/private/tmp/claude-501/s/093901662856/scratchpad/venv-p10a`.
- Input for this round: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v2/`. A parser v3 comes later (P10c3); the step must run again on it with no change.

## Output (`enrich.duckdb`)

- `table_class`: table id, kind (`data`, `lookup`, `text`, `layout`, `fragment`), tier (`A`, `B`, `C`), reasons (list), `translation_of` (table id or null), language guess (`ro`, `en`, `mixed`).
- `series`: series id, organization, title (the dataset title with the period words removed), column signature, member count, first and last period, view name `s_<n>`.
- `series_columns`: series id, canonical column name, member table id, source column name (null when absent), match score.
- `series_members`: series id, table id, period (`YYYY`, `YYYY-MM`, `YYYY-Qn` or `YYYY-Sn`), period source (`resource_name`, `dataset_title`, `sheet_name`, `file_name`, `created`).

## Step 1: label first

Pick 100 tables at random (seed 7) from the v2 catalog, stratified by real format. For each table, open the file and record: kind, usable (`yes`, `partly`, `no`), and the period if one shows. Write `labels-kinds.csv`. Use rows 1-60 for tuning; keep rows 61-100 as a hold-out until the end.

## Rules (start here; tune on the labels)

- **Kinds.** Use the catalog (`columns.type`, `empty_share`, `issues`, rows, columns) and a sample of cell values from the Parquet.
  - `lookup`: a column with short unique values (code-like) and one or more text columns; few or no numeric measures.
  - `text`: median text length over 60 characters, few numbers.
  - `layout`: issues `transposed` or `years_as_columns`, or totals in many rows.
  - `fragment`: issue `no_header`, `single_row`, 2 rows or fewer, or 200 or more columns with mostly empty cells.
  - `data`: the rest.
- **Tiers** as in the spec. Write each reason, so that `review-kinds.csv` explains every tier-B and tier-C table.
- **Translations.** Two tables in one file with the same row count and column count, where one has mostly English header words, link the English one to the Romanian one.
- **Series.**
  - Group tables of one organization by the normalized column signature (names in order).
  - Split a group when the dataset titles, with the period words removed, differ a lot.
  - The group can span datasets; ANOFM monthly unemployment is the test case (`somajul-inregistrat-*` datasets).
  - Extract the period as the spec says. When two members get the same period, keep both and add the issue `duplicate_period`.
- **Header drift (added 2026-12-07, owner).** Publishers change the header wording between periods (MDRAP `proiecte ... din sume` against `proiectele ... din sumele`; ONRC `versiune_caen` against `id_versiune`). Exact signatures group 10,872 tables within an organization; a Jaccard of 0.6 or more groups 11,299, and column renames add more.
  - Column match: normalize names (case, diacritics, punctuation, Romanian article and plural endings such as -le, -ul, -ului, -lor, -ele, -ile). Match on equal names, or on high token overlap or string similarity (start at 0.85; tune). Position breaks ties.
  - Two tables of one organization join a series when 60% or more of their columns match (2 or more), and the dataset titles are similar without the period words. Never across organizations.
  - Output `series_columns`: series id, canonical name (most frequent form; the newest member breaks a tie), member table id, source column name (null when absent), match score. The series view maps member columns to canonical names; a missing column is NULL.
  - `review-series.csv`: joins with a match score under 0.95. Label 30 candidate joins (yes/no) before tuning; report the precision.
  - Report per series: columns added, removed and renamed over time.
  - Test: `test_series_tolerates_renamed_and_added_columns`.

## `api.py` and explorer changes

- If `DIR/enrich.duckdb` exists, attach it read only. If it does not exist, the API works as now.
- Table items and table details get `kind`, `tier`, `series_id`, `translation_of`. `/v1/tables` gets the filters `tier=` and `kind=`.
- New routes, with `/docs` text and examples like the others: `GET /v1/series?q=&org=`, `GET /v1/series/{id}` (members with periods, columns, view name), `GET /v1/series/{id}/rows` (the same filters as table rows, plus `period__gt` and `period__lt`).
- One SQL view per series, `s_<n>`, over the member Parquet files (`union_by_name`; a column whose type differs between members is cast to text). Create the views on first use, not at startup, and say how you did it. Keep the SQL lock rules.
- Explorer: the table page shows the kind and tier tags and a link "Seria: N fișiere, PERIOADA" to a series page (`series.html?id=`) with the member list and the grid over the series (reuse the table grid). The search page gets a tier filter that replaces "Doar tabele sigure" (default: A and B).

## Tests (names)

- `test_kind_lookup_code_list` (a transport-mode code list like the one in `anexa-1_2025.xls`)
- `test_kind_fragment_headerless`
- `test_translation_linked`
- `test_series_across_datasets_with_month_periods`
- `test_period_from_quarter_words` (`trimestrul II 2024`, `T II 2024`)
- `test_series_view_casts_conflicting_types`
- `test_api_series_rows_period_filter`
- `test_api_works_without_enrich_db`

## Measure and report

- Tables by kind and by tier; Parquet bytes of tier A.
- Labels: kind accuracy and tier precision on the tuning and hold-out sets. Target: 90% or more of tier-A tables are usable `yes` on the hold-out. Say if you miss it.
- Series: count, members, the largest 10, the cross-dataset series found, the share of members with a strong period (not `created`), and the `duplicate_period` count.
- The ANOFM unemployment series: members, period range, and one query over it (for example Dolj by month).
- API: the time of a series rows call and of the first use of a series view.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `parse-tables.py` (another agent changes it now), `mirror-files.py`, or the design system files.
- Run your API on port 8011. Do not stop the owner's API on port 8010.
- No network requests.
