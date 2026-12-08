# P12 — MCP server for data.gov.ro (design)

Status: draft, 2026-12-07. Owner (2026-12-07): "use what we built to create an MCP server for most of data.gov.ro data"; plan approved. On resources: "upgrade the server or, more likely, limit the number of available datasets in the first version".

## Problem

`api.py` already has an MCP endpoint with four tools (`search_tables`, `describe_table`, `query_rows`, `run_sql`). It works with a real MCP client (6-58 ms a call). But an AI assistant cannot use it well yet. Measured on the v2 parse of wave 1 (2026-12-07):

- **Series.** 10,219 of the 11,898 tables at confidence 0.7 or more (86%) belong to 1,201 series: the same dataset and the same columns, one file per month or quarter, up to 611 files. Other series cross datasets: ANOFM publishes each month as a new dataset. A trend question needs one query per file.
- **Totals rows.** 2,918 tables keep a totals row in the data. A query for "the county with the most unemployed" returns "Total" first. A sum counts everything twice.
- **Answer size.** 20 search hits take 26 KB (about 7,000 tokens).
- **Usable or not.** The parser keeps every table and grades it with a confidence score (header and edges). The score does not say what kind of table it is. Example: `anexa-1_2025.xls` (9 sheets) holds 6 good lookup tables, one half-right hierarchy ("Natura tranzacției": header `A | B`, merged cells not filled down), and English copies of the Romanian tables.

## Usable tables: kinds and tiers

A table gets a **kind** and a **tier**. Rules come first; labels measure them.

| Kind | Meaning | Example |
|---|---|---|
| `data` | Observations: rows of facts with numbers, dates or periods. | Unemployment by county; procurement notices. |
| `lookup` | A code list: a short unique code column and label columns. Useful for joins. | Transport modes, countries, NC8 codes. |
| `text` | Text-heavy rows (long cells, few numbers). Readable, not for analysis. | Contact lists; "Natura tranzacției". |
| `layout` | A report layout: transposed, years as columns, many totals. Usable after a reshape. | Budget annexes. |
| `fragment` | A headerless block, a single row, or 2 rows or fewer. | Notes, stray blocks. |

| Tier | Rule (first version) | Where it shows |
|---|---|---|
| A | Confidence 0.7 or more; kind `data` or `lookup`; 3 or more rows; fewer than 200 columns. | MCP by default; explorer; public API. |
| B | Confidence 0.5 to 0.7, or kind `text` or `layout`. | Explorer and API, with the tag "de verificat". MCP only on request. |
| C | Fragments, confidence under 0.5, wide sparse tables. | Catalog only. |

- Measured with confidence, width and rows only (kinds not yet built): 11,533 of 16,538 wave-1 tables, 409 MB of 760 MB Parquet. With wave 2, about 1 GB. This fits the current server, so the first public version serves tier A only.
- An English copy of a Romanian table (same shape, same sheet or file) is a `translation_of` link, not a second result.

## Series

- A **series** is a group of tables of one organization with the same columns, where each table covers one period. It can span datasets.
- The **period** comes from, in order: the resource name, the dataset title, the sheet name, the file name (Romanian month names and short forms, `trimestrul I-IV`, `T II 2024`, `S1`, years). The fallback is the resource `created` date, marked as weak.
- Each series gets one SQL view (`s_<n>`) with the columns `period`, `period_source`, `table_id`, then the data columns. Columns with types that differ between members become text.
- The API and MCP query a series as one table.

## Totals rows

The parser marks each totals row in a boolean column `_total`. MCP answers leave these rows out by default. The REST rows endpoint keeps them, with the column visible.

## MCP tools, version 2 (P12b)

Model: the public MCP of `tempo-ins-dump` (ins.gov2.ro): find, describe, look up values, query, with refusals and a licence sentence. Read its `app/services/public_mcp.py` for the limits; copy ideas, not files.

| Tool | Does |
|---|---|
| `find_data` | Search series and tier-A tables. Compact cards: title, organization, period range, rows, kind, key columns. |
| `describe` | Columns with types and units where known, sample rows, period coverage, kind, tier, caveats (totals, uncertain numbers). |
| `column_values` | Distinct values with counts, so that the assistant uses exact filter values. |
| `query` | Structured query: filters, period range, group by, aggregates, sort, limit. Totals rows out by default. Refuses arithmetic on `ambiguous_number` columns. |
| `run_sql` | Expert fallback over table and series views. |

Every answer carries the source URLs, the licence and a citation sentence.

### Additions of P12b2 and P12b3 (2026-12-08)

| Tool | Argument or field | Meaning |
|---|---|---|
| `find_data` | `match`, `words_found`, `words_missing` | The content words of the query found in the card (title, organization, acronyms, column names). `weak` means that fewer than 60% were found. It shows a missing topic only; the assistant still reads the card. |
| `find_data` | `matching_files` | For a series: up to 3 member files whose file name or title rows match the query, with table id and period. |
| `find_data` | card size | A card has at most about 1.5 KB: id, type, title, subtitle, organization, period range, files, rows, match, tier and 5 column names. Context, caveats and all columns are in `describe`. |
| `describe` | `detail="columns"` | Names, types and units of the columns, with kind, tier, rows, caveats and citation; no sample rows. |
| `column_values` | `values_in_totals_rows` | Values that exist only in rows marked as totals, with a note to use `totals="include"`. |
| `query` | `file` | A table id of a member file: the query reads that file of the series only. Refusal `unknown_file` when the id is not a member. |
| `query` | `only_totals_rows_match` | No data row matches, but this number of totals rows does; the first caveat says to call again with `totals="include"`. |
| `find_data`, `query` | `organization` | The organization slug, a part of its title, or an acronym (initials without small words, or a name in brackets). |
| all | `retry_after_seconds` | Set on the `rate_limited` refusal. `api.py --rate-limit N` sets the limit. The counter is one for all clients (backlog item). |

### Additions of P12b4 (2026-12-08)

| Tool | Argument or field | Meaning |
|---|---|---|
| `find_data` | search texts | The search also reads the cell values of small text columns (100 distinct values or fewer; the brief said 50, but the key column of the q06 table has 67) from `valhay.duckdb` (`tools/build-value-index.py`). A word found there counts 1, as a column name does. |
| `find_data` | word weights | Each query word weighs `ln(1 + N / df)`: N is the number of cards (series and single tables), df the number of cards with the word. A year (19xx or 20xx) keeps this weight; another number weighs a quarter of it. A word in the title part of a card counts double. A common word weighs less than a rare one. |
| `find_data` | `match` | A word counts as found when it is in the title, the context, the organization, a column name or a cell value of the card. (Before: no column name.) |
| `find_data` | `coverage`, `coverage_note` | `absent` when no returned card has the rarest content word of the query (a number is not a content word); else `found`. The note says that the topic may not be on data.gov.ro. |
| `find_data`, `describe` | `register` | `true` for a series that is a register: a list at each date. Computed offline by `tools/build-value-index.py` (table `registers`). A pair of consecutive files counts when both have a day or month period (a year, quarter or half year names a reporting period), when the columns with values in both files are 60% or more of the columns of the smaller file and include every numeric column of both, and when the rows overlap by 50% or more of the smaller file (row-number columns left out). A series is a register when 60% or more of its pairs count, and it has 3 files or more. Wave 2: 279 of 1,483 series checked. |
| `find_data` | `differs` | A card with the same title as another card: the file name, the period range and the first 3 column names that the others lack. |
| `find_data`, `query` | `period` | A month (`2024-05`) matches a quarter (`2024-Q2`), a half year (`2024-S1`) and a year (`2024`) that hold it. A period of a series member covers months; a range matches a member that overlaps it. |
| `query` | text filters | `eq`, `ne`, `in` and `contains` on a text column compare folded values (lower case, no accents, no space at the ends). `filters_applied` lists up to 10 `matched_values` (raw) for `eq`, `in` and `contains`. |
| `query` | `count_distinct` | Aggregate function: the number of distinct values of a column. Name: `count_distinct_<column>`. |
| `query` | `having` | A list of filters on aggregate names and group columns (`eq ne gt ge lt le in`). It needs aggregates or `group_by`. |
| `query`, `column_values` | register | A register without a period, a `file` or `members="all"`: reads the newest file only. A caveat (`register_note`) names the period and the file. |

### Additions of P10e2 (2026-12-08)

`api.py` attaches `keys.duckdb` (from `link-keys.py`; see `docs/specs/P10e-key-columns.md`) read only when the file exists. Without it, the API works as before; the new arguments refuse with the code `keys_unavailable`, and `/v1/health` shows `keys: false`.

| Tool | Argument or field | Meaning |
|---|---|---|
| `describe` | `key`, `resolved_share` | A key column shows its kind (`county`, `cui`, `siruta`) and the share of its distinct values that resolve to a code. In a series, `resolved_share` is the mean over the member files, and `key_files` is the number of files with the key column. |
| `describe` | `county_codes` | A county column shows the codes found, up to 42 (full detail only). |
| `find_data` | `county`, `cui` | A county code or name (`CJ`, `Cluj`, `Jud. Cluj`; folded), or a tax ID (`4305857`, `RO 4305857`). A card stays when its table, or a file of its series, has the value in `key_values`. The answer has `key_filters`. Two arguments both must hold. |
| `query` | `county`, `cui`, `siruta` | The API turns each one into `column IN (raw values)` on the key column, with the raw values of `key_values`, cast to the column type (a DOUBLE column holds `12.0`). In a series, each file uses its own key column and raw values. `filters_applied` shows `raw_values` (up to 10) and, for a series, `files_with_value`. |
| `query` | `key_column` | Names the column when the table has two key columns of one kind (for example `judet` and `judet_autoritate`). |
| `query` | refusals | `no_key_column`: the table has no column of that kind (the hint names its columns). `key_column_needed`: two or more columns of that kind. `unknown_county`, `bad_value`: the value does not resolve. |
| `query` | caveats | A series: the number of files without the key column (they give no rows). A key column that resolves less than 99.5% of its values: rows with an unresolved value are not in the filter. |
| `column_values` | `code`, `key` | On a key column, each value shows its code (`null` when it does not resolve). |

REST: `GET /v1/keys/county/{code}` and `GET /v1/keys/cui/{cui}` list the tables and series that have the value (`tables`, `series`, `files_in_series`, `items` with `type`, `id`, `title`, `organization`, `rows`, `tier`, `link`, `rows_link`; paged by `limit` and `offset`, `tier=A,B` filter). `rows` is the size of the table (for a series, of the files with the value), not the count of rows with the value. For a tax ID the answer also has `institution` (name, county, `institutii-publice` id) when `cui_names` has it, and `names_source`: "Institution names: institutii-publice (org.gov2.ro)". Both endpoints count in the per-client rate limit.

The county name map (folded raw value to code) is read from `key_values` on first use, not from `core-assets`: the bundle then needs no reference file. A name that no table writes does not resolve; a code always does.

Bundle: `tools/build-bundle.py` copies `keys.duckdb` filtered to the bundled tables (all four tables; `cui_names` only for the tax IDs that remain).

`--catalog-memory-limit` (default 512MB) bounds the DuckDB connection of the catalog and the search texts; `--memory-limit` bounds the SQL connection.

Without `valhay.duckdb` the search has no cell values and no series is a register. The file is a new input of the bundle (`tools/build-bundle.py` copies it).

## Measure: a question set (P12b)

About 40 real questions with checked answers (for example "rural schools in Cluj", "unemployment rate in Dolj, February 2026", "top buyers, Q2 2024"). Run them through an assistant on each release; report the share answered right. Claude Code agents run them on session tokens; no paid API.

## Decisions

| Decision | Rationale | Cost of the alternative |
|---|---|---|
| The first public version serves tier A only. | Owner: limit the datasets rather than upgrade. Tier A is about 1 GB with wave 2. | Serving all tables: more disk, and more wrong answers from fragments and half-read tables. |
| Kinds and tiers by rules, checked by labels. | Cheap, explainable, no paid calls. | An LLM per table gives better kinds, but it costs money and needs the owner's yes. |
| Series and kinds in a separate catalog step (`enrich-catalog.py`), not in the parser. | Series need the whole catalog; the parser works file by file. The step takes seconds and runs after each parse. | Inside the parser: every catalog change needs a full re-parse (20 minutes). |
| Totals rows marked in the Parquet (`_total`), not removed. | Some users want the totals; the source stays complete. | Removing them loses data and breaks the comparison with the file. |
| MCP tools modeled on ins.gov2.ro. | That design already runs in public, with tests and limits. | A new tool design: more work, and two styles for one owner. |

## Phases

| Phase | Work | Needs the owner |
|---|---|---|
| P10c3 | Parser v3: `_total` column, vertical merged cells filled down, code row as header, stray values of wide sparse tables to notes. | no |
| P12a | `enrich-catalog.py`: kinds, tiers, translations, series with periods; API and explorer show them; labels. | no |
| P12b | MCP tools v2 and the question set. | no |
| P12c | First public deploy: tier A of waves 1-2 and the series members (bundle), views made on first use, rate limit, host allow-list, weekly refresh. | yes (deploy, name). Code ready (P12c1): `tools/build-bundle.py`, `deploy/hetzner/` |
| Later | P10b3 (ANPM XML), P10e (keys: CUI, SIRUTA, county), P10x (large files). | P10b3: yes (owner chose "later") |
