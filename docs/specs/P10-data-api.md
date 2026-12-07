# P10 — data.gov.ro as a data API (design)

Status: draft, 2026-12-07. Owner goal (2026-12-07): "transform data.gov.ro data into an API, as much as possible", down to cell values.

## Problem

data.gov.ro publishes files, not data. The portal API (CKAN 2.8.3) gives cell values only for resources in its DataStore: 4,500 of 39,804 (11.3%). DataPusher made those tables from the first sheet and the first row, so many headers are wrong. For the other 89%, a user must download a file and parse it by hand.

## What the portal holds (measured 2026-12-07, catalog of 2026-10-27)

| Group | Resources | Share | Note |
|---|---|---|---|
| XML | 18,337 | 46% | ANPM has 16,606 of them: one schema (`nepa.anpm.ro/air-quality`), monthly station readings 2007-2014, uploaded in 2016. MFP has 1,119. |
| XLSX, XLS, ODS | 16,963 | 43% | Median size 24-40 KB. |
| CSV | 2,556 | 6% | Median 3 KB; 119 tabular files are 100 MB or more (mostly SEAP). |
| TXT, JSON | 586 | 1.5% | Not checked. |
| PDF, DOC, ODT, and other | about 1,000 | 2.5% | Out of scope. |
| Geo (KMZ, SHP, NetCDF) | 342 | 1% | Later; GeoParquet. |

- Tabular files under 100 MB: 19,400 files in 4,543 datasets of 113 organizations. Estimated size: 28.5 GB or less (sizes are unknown for 4,551 files; the estimate uses the mean).
- Upper bound of the API coverage: about 95% of resources (XML plus tabular), if the parsers work.

## Architecture

```
catalog (fetch-datasets.py, weekly)  ->  file mirror (download, incremental)
   ->  parse (one adapter per format or family)  ->  tables (Parquet) + catalog (DuckDB)
   ->  serve (FastAPI + DuckDB: REST, read-only SQL, MCP)
```

1. **Catalog.** `datasets.jsonl` as now. Weekly fetch (P3b) gives the changed resources.
2. **File mirror.** One file per resource, under `<mirror>/<resource_id>/<file name>`, with `sha256` and the HTTP date. Mirror: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/` (owner, 2026-12-07). A resource is downloaded again only when `last_modified` or the size changes. The mirror lives on an external disk, not in the repo.
3. **Parse.** One reader for spreadsheets (`python-calamine`: XLS, XLSX and ODS, all sheets). DuckDB `read_csv` for CSV, after a decode to UTF-8 (try UTF-8, then cp1250). Family adapters for large uniform groups: ANPM air quality first, SEAP later.
   - A sheet can hold more than one table. The parser finds the header row, the data rows, and the notes below the table.
   - Each table gets a quality record: header row, column count, row count, empty-cell share, issues (title rows, merged header, totals row, years as columns).
4. **Tables.** One Parquet file per table. Table id: `<resource_id>/<sheet index>/<table index>`. Column names keep the source text; a slug column name is added for SQL. The catalog DuckDB holds datasets, resources, tables, columns and quality.
5. **Serve.** FastAPI over DuckDB, the same stack as `tempo-ins-dump` (ins.gov2.ro). Reuse its public MCP service pattern (`app/services/public_mcp.py`) and its deploy templates.
   - `GET /datasets`, `/datasets/{name}`, `/resources/{id}`: metadata, tables, columns, quality, licence, source URL.
   - `GET /tables/{id}/rows`: filters on columns, sort, limit and offset; JSON or CSV.
   - `GET /columns?q=`: find tables by column name (for example "CUI", "SIRUTA", "judet").
   - `POST /sql`: read-only DuckDB, with a row limit and a time limit.
   - MCP: search, describe, query.
6. **Keys (later).** Detect columns with CUI, SIRUTA, county and year values. Link them to `core-assets` (SIRUTA, counties) and `institutii-publice` (CUI). This makes joins across datasets possible.

## Decisions

| Decision | Rationale | Cost of the alternative |
|---|---|---|
| Parse the files ourselves; do not depend on the portal DataStore. | The DataStore covers 11%, and DataPusher reads only the first sheet and the first row. | A proxy to `datastore_search` is a few lines, but it covers 11% with poor headers. We keep the DataStore as a reference to measure our parser (P8 output). |
| Parquet per table plus DuckDB, served by FastAPI. | It is the stack of `tempo-ins-dump`: the MCP service and the deploy templates exist. Parquet files are compact and can also be a bulk download. | Datasette on SQLite gives a full JSON API and a UI with no code. But it is a second stack, and SQLite holds a second full copy of the data. |
| `python-calamine` for all spreadsheet formats. | One fast reader for XLS, XLSX and ODS. It reads all sheets. | `openpyxl` plus `xlrd` plus `odfpy`: three readers, slower. |
| Heuristic header detection first; an LLM only for the failures, and only if the spike shows a need. | No paid calls for 19,000 files. | An LLM for each file gives better headers, but it costs money and needs the owner's yes. |
| A family adapter for ANPM air-quality XML. | One schema covers 42% of all resources. | A generic XML flattener gives poor tables for nested XML. |
| Licence and source URL on every API answer. | Most datasets use OGL-ROU-1.0 or CC BY. Both need attribution. | None. |

## Phases

| Phase | Work | Requests and size | Needs the owner |
|---|---|---|---|
| P8 | DataStore headers and sample rows (running) | about 96 requests | no |
| P10a | Parse spike on a sample: measure what we can parse, by format. Files on DCx2. | about 320 requests, under 300 MB | approved 2026-12-07 |
| P10b | Full mirror of the tabular files under 100 MB, plus the ANPM XML. Disk: geana. | about 36,000 requests, up to 30 GB | **yes**, after the P10a numbers |
| P10c | Parse all; Parquet and the catalog DuckDB | local | no |
| P10d | API and MCP on the Mac; then a deploy decision | local | deploy needs a yes |
| P10e | Key columns and links to `core-assets` and `institutii-publice` | local | no |

## Open questions

- **Files already on geana** (`/Volumes/geana/NAS-devbox/gov2/`, checked 2026-12-07). Each folder is an input of `institutii-publice`, by a fixed path:
  - `data.gov.ro-mf-platitori-2026-07/`: MF payer identification, 2 TXT files, 834 MB, with `package.json` and `SHA256SUMS`.
  - `data.gov.ro-onrc-firme-2026-10-19/`: ONRC company register, 3 CSV files, 752 MB, with package JSON and `SHA256SUMS`.
  - `data.gov.ro-adr-achizitii-publice-dump/`: only `packages.json` (12 datasets, 291 resources). The 15 GB of SEAP files (activity log, 2026-11-03) are not on geana, DCx2, `~/devbox`, `~/xdev` or `~/Downloads`.
  - P10 can read these big files (more than 100 MB) as they are. It must not move them.
- **Hosting.** The Hetzner VPS is small (3.7 GB RAM, root disk near 80%). The Parquet size is not known before P10c. A static Parquet bulk download on DreamHost is a possible extra channel.
- **SEAP.** `institutii-publice` already reads the SEAP dump. Agree on one owner for the SEAP tables before P10e.
- **Freshness.** New uploads slowed in 2026, and DataPusher seems stopped (8% of new tabular files). This does not block us, because we parse the files ourselves.
