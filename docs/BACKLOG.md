# Backlog

Statuses: `[ ]` open, `[~]` in progress, `[x]` done, `[-]` dropped.

## Roadmap

- [x] Extract the 2023 notes into `docs/ANALYSIS.md` and `docs/reference/ckan-instances.csv`.
- [x] Set priorities from `docs/ANALYSIS.md` (sections 8 and 9).
- [x] **P1 — Org stats.** Spec: `docs/specs/P1-org-stats.md`. Brief for Sonnet: `docs/briefs/P1-org-stats.md`. Done 2026-10-27: `org-stats.py`, tests in `tests/`. For every working portal, read `datasets.jsonl` and write per-org and per-dataset tables: datasets, resources, uploads per month (resource `created`), first and last activity.
- [x] **P2 — Report.** `report.py` writes `site/`. Spec: `docs/specs/P2-report.md`. Static HTML in the repo: top-orgs heatmap (uploads per period; last 5 years, last year; top 50 = union of top by uploads and by datasets) and most active datasets (longest timespan, most uploads).
- [x] **P3a — Snapshots and diff, local part.** `snapshot.py`, `diff-snapshots.py`. Spec: `docs/specs/P3-snapshots.md`.
- [ ] **P3b — Weekly snapshots on GitHub Actions, release assets.** Spec: `docs/specs/P3b-snapshot-schedule.md`; brief ready. **Blocked:** `fetch-datasets.py` must be committed first (ingest work).
- [ ] P3c: retention of snapshot releases (about 900 MB a year expected). Scheduled, dated fetches; list new, changed and deleted datasets.
- [x] **P4 — Portal registry.** `portal-probe.py` → `docs/reference/portal-probe.csv`. Spec: `docs/specs/P4-portal-registry.md`.
- [x] **P5 — Choose portals to add.** Rule (user): Romania + EU national portals. List: `docs/reference/portals-selected.csv` (12 portals: 3 current, 1 RO, 8 EU national).
- [ ] **P6 — Fetch the active new portals** (ingest work) and run P1 and P2 on them: data.primariatm.ro, podatki.gov.si, avoindata.fi, data.gov.lv. (portal.opendata.dk is done.)
- [x] **P7 — Dataset browser.** `browse.py` (a module used by `report.py`) adds a "Datasets" section to `site/<host>.html` and writes `site/<host>-datasets.js` (gitignored). Spec: `docs/specs/P7-dataset-browser.md`. Done 2026-10-27. The fields UI is built but hidden until `fields.jsonl` exists. Tests: `tests/test_browse.py`.
- [x] **API share per organization.** `org-stats.py` counts `datastore_active` resources (`datastore` column, `datastore_resources` in the summary). `report.py` shows a tile, an "API %" heatmap column and an index column. Done 2026-12-07.
- [x] **P8 — Fetch resource fields.** Done: 4,500 of 4,500 resources have a record (4,446 ok, 54 not_found). `fetch-fields.py`: batched `datastore_search_sql` (names, row count, 3 sample rows); `datastore_search` per resource as the fallback. Spec: `docs/specs/P8-fetch-fields.md` (revised 2026-12-07). Brief: `docs/briefs/P8-fetch-fields.md`.
- [ ] P8 follow-up: show the `sample` rows in the P7 fields UI, so that a reader sees when DataPusher took a title row as the header.
- [~] **P10 — data.gov.ro as a data API** (session goal, 2026-12-07). Design: `docs/specs/P10-data-api.md`. Pipeline: file mirror, parse to Parquet tables, FastAPI + DuckDB + MCP (the `tempo-ins-dump` stack).
  - [x] **P10a — Parse spike.** Done 2026-12-07. Brief: `docs/briefs/P10a-parse-spike.md`. 320 requests, 120 MB kept on DCx2. Result: 89% of wave-1 files give a good table; header rule right on 85% (tuned) and 75% (hold-out). Numbers: `data/data.gov.ro/spike-p10a/summary.json`; entry in `docs/ACTIVITY.md`. Script: `tools/parse-spike.py`.
  - [x] **P10b1 — Wave 1 mirror.** Tabular files of 10 MB or less, in datasets with a resource created since 2025 (owner chose 2025 over 2023, 2026-12-07): 5,797 requests, about 1.7 GB, on geana. Brief: `docs/briefs/P10b-mirror-files.md`. Done 2026-12-07 with `mirror-files.py`: 5,780 files selected; 5,753 ok (1.93 GB); 21 over 10 MB (to P10x); 6 errors. Mirror: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/`.
  - [~] **P10b1+ and P10b2** (owner yes, 2026-12-07): all other tabular files of 10 MB or less, 13,310 files, into `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror-staging/` (moved into the mirror when the parser does not read it). Started 17:57 UTC.
  - [ ] `mirror-files.py`: skip a host after 5 refused connections in a row (status `host_down`). Measured 2026-12-07: `discutii.mfinante.ro` refuses all connections; each of its 90 files costs about 23 s of retries.
  - [~] P10b1+ (datasets active in 2023-2024, 3,416 files): part of the combined P10b1+ and P10b2 download above.
  - [~] **P10c — Parse files to tables.** Brief: `docs/briefs/P10c-parse-tables.md`. First round on the 320 spike files: done 2026-12-07 (`parse-tables.py`; 268 ok, 29 no_table, 515 tables). Run on the wave-1 mirror: done 2026-12-07 (5,352 of 5,753 files ok, 14,580 tables; output `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed/`).
  - [x] **P10c2 — Parser round 2.** Brief: `docs/briefs/P10c2-parse-round2.md`. Section rows, code rows, year headers, CSV sniff fallback, blank-cell fill, title rows, headerless blocks, Romanian numbers; 60 new wave-1 labels. Output `data.gov.ro-parsed-v2/`. Done 2026-12-07 (Sonnet; Opus reviews): `parse-tables.py` v2. Wave 1: 5,712 ok, 41 no_table, 0 error; 16,538 tables; output `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v2/`. Labels wave-1: 38 of 40 (tuning), 18 of 20 (hold-out). Entry in `docs/ACTIVITY.md`.
  - [x] P10c follow-up (in P10c2): store blocks with no header row (generated names `col_<n>`, low confidence) instead of dropping them. Example: the second block of 5d6b1647 (33 rows) is lost now. Done in v2: 1,356 headerless tables (names `col_<n>`, confidence 0.3 or less, issue `no_header`).
  - [x] P10c follow-up (in P10c2): read Romanian number formats (`1.234,56`, `12,5%`) as numbers, and keep the source text. Now these columns stay text, so the API cannot filter or sort them as numbers. Done in v2 (`columns.format`; the source text is not kept). A dot thousands separator is decided per file; an ambiguous column stays text with the issue `ambiguous_number`.
  - [ ] P10c follow-up: calibrate the confidence score on wave-1 tables (now a priori; on 49 labeled files, 5 of 9 under 0.7 were wrong, 0 of 40 at 0.7 or more). Wave-1 labels (v2): under 0.7, 3 of 15 files have a wrong header (first and last row); at 0.7 or more, 1 of 44. No new penalty proposed: 60 labels are too few.
  - [ ] P10c follow-up (in P10c2): the view `anpm_air_quality` stores absolute paths; the API needs paths relative to the output folder. Decision in v2: the view stays absolute (test of round 1 reads it). `api.py` ignores it and builds its own view per table from `tables.parquet_path`. Open: the API makes a typed ANPM view in `_make_views` (see `docs/ACTIVITY.md`).
  - [x] P10c follow-up: wide sparse tables. Done in v3 (P10c3): with a header and 50 or more columns, a column with a blank header and one value or none goes to the table notes (column position and value), then is dropped. 86 tables; tables with 200 or more columns 88 to 10 (max 16,373 to 285); Parquet 760 MB to 449 MB. The 10 left: 4 headerless (50-70 rows) and 6 with 179 blank-header columns that hold real values (769 rows).
  - [ ] P10c follow-up: a first table with a header and one data row, followed by a second table with the same header (86c196fe, header row 8 of the label; v2 gives row 13). Merge or keep the first one.
  - [ ] P10c follow-up: sub-header rows with no clear rule (c7ab531f, 1e352eb7 in the wave-1 hold-out): header on 2 rows, the first row is sparse; a section row with 2 cells (`II Credie ... | mii lei`).
  - [x] P10c follow-up: a code row taken as the header. Done in v3: the text rows above the code row are the header (rule C joins a header block to a code-first block; the codes go to `columns.notes`). v2 164 tables, v3 0 by the count script; 4 tables keep a code or letter header with no header above (issue `code_row_header`, confidence 0.5 or less). 109 tables fall from 1.0 to 0.45 (`long_header_text` on a merged super-header).
  - [ ] P10c follow-up: review the 131 tables with `ambiguous_number` (229 CSV columns that were DOUBLE in v1 are text in v2). A file-level locale flag in the catalog could type them.
  - [ ] P10b2 — Wave 2: the other small tabular files (9,890 requests, about 1 GB). P10b3 — Wave 3: ANPM XML (16,606 requests).
  - [ ] P10x — Deferred (owner, 2026-12-07): 594 tabular files over 10 MB, about 61 GB (ONRC, SEAP, MJ, MS, MFP, education). Streaming parse; agree on an owner with `institutii-publice` for ONRC, MF and SEAP.
  - [~] **P10d — API and MCP on the Mac.** Brief: `docs/briefs/P10d-api.md`. First round on the parsed spike output; then a deploy decision (Hetzner is small).
    - First round built 2026-12-07: `api.py`, `tests/test_api.py` (9 tests). Accepted (v0.20.0). Runs on the wave-1 output: startup 31 s for 14,580 views; queries 7-600 ms. Open: deploy decision. `/docs` walkthrough with live examples, and search without diacritics: done 2026-12-07 (v0.23.0). Follow-ups: typed numbers for Romanian formats (P10c); views are made at startup (0.7 s for 515 tables; make them lazy at 20,000+); no result cache.
  - [ ] P10d before any deploy: authentication or a per-client rate limit, an Origin allow-list, and lazy views for about 20,000 tables (now all views are made at startup: 31 s for 14,580 on the USB disk).
  - [ ] P10e — Key columns (CUI, SIRUTA, county, year); links to `core-assets` and `institutii-publice`. Agree on the SEAP owner with `institutii-publice` first.
- [~] **P11 — Data explorer** (owner, 2026-12-07: "a UI that consumes this API"). Design: `docs/specs/P11-explorer.md`. Static pages served by `api.py`, vanilla JS, gov2 design system v0.19.2, Romanian copy.
  - [~] P11a — Search, dataset, table grid, SQL page, and four API additions. Brief: `docs/briefs/P11a-explorer.md`. Built 2026-12-07 (Sonnet; Opus reviews): `explorer/`, `api.py`, 16 API tests and 4 node tests pass. Entry in `docs/ACTIVITY.md`. Not checked in a browser.
  - [ ] P11 fixes from the Opus check at 406 px: the breadcrumb puts each "/" on its own line (needs a compact form); on the SQL page the answer comes after the "Tabele deschise" list; the Coloane tab lists all columns of a very wide table (up to 16,373). Not checked yet: dark theme, clipboard, CSV download.
  - [ ] P11a follow-up: a global group-by of columns by name (the columns tab groups one page of 100 now); a CSV over 1,000 rows. (Date filter: done in P11b.)
  - [~] P11b — Fixes after the Opus browser review (Sonnet, 2026-12-07): `_columns` in the API, 100-column cap in the grid, full-width SQL answer, Romanian example names, one-line cells, thousands separator in counts, date filter. 18 API tests and 7 node tests pass. Brief: `docs/briefs/P11b-explorer-fixes.md`. Not checked in a browser; Opus reviews. The columns tab ("Coloane") still renders all columns of a very wide table.
  - [ ] P11b2 — Browser check (360 px, dark theme, focus order, clipboard, CSV download); column profile view.
  - [ ] P11c — English copy; links between tables that share a key (needs P10e).
  - [ ] P11d — Public deploy with the API. Needs the owner's yes.
- [~] **P12 — MCP server for data.gov.ro** (owner, 2026-12-07: plan approved; "limit the number of available datasets in the first version" rather than upgrade the server). Design: `docs/specs/P12-mcp.md`.
  - [x] P10c3 — Parser v3: `_total` column (3,736 rows in 3,407 tables; `tables.total_rows`), vertical merged cells filled down (1,945 tables, issue `merged_cells_filled`), code-row headers, wide sparse tables. Brief: `docs/briefs/P10c3-parse-round3.md`. Done 2026-12-07 (Sonnet; Opus reviews). Output `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v3/`. Entry in `docs/ACTIVITY.md`.
  - [ ] P10c3 follow-up: 4 files (9f650f61, ab18c2ed, d1a9e2a9, e938f698) had a 2-row table at confidence 0.15 in v2 and have no table in v3 (rule C joins a header block to a code-first block, then finds 0 data rows). Check if the join is right.
  - [x] P10c3 follow-up: `_total` is not in the catalog table `columns`; the Parquet has it. Done in P12a: the API lists it as a system column, with `_totals=include|exclude|only`; the explorer marks totals rows.
  - [x] P12a — Kinds, tiers, translations and series (`enrich-catalog.py`); API and explorer show them. Brief: `docs/briefs/P12a-enrich-catalog.md`. Built by Sonnet, waits for the review of Opus. Hold-out miss: tier A is 74% `yes` (target 90%); see ACTIVITY.
  - [x] P12a2 — Tier-A precision, parser v4 (file number format, header penalty), stable series ids, duplicates and repeated content, materialized series. Brief: `docs/briefs/P12a2-tier-precision.md`. Done 2026-12-07 (Sonnet; Opus reviews). **Tier-A target missed:** hold-out 26 of 32 `yes` (81%; 97% `yes` or `partly`), tier A 8,008 tables. Output `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v4/`. Entry in `docs/ACTIVITY.md`.
  - [x] P12a follow-up: tier A lets through tables with a header taken from a data row, lost header cells and damaged encoding. Done in P12a2 as tier-B rules (370 + 510 + 80 tables). The 90% target is still missed; see the next line.
  - [x] P12a follow-up: a column with `" 20,406 "` made the series column text. Done in parser v4 (`en_thousands`); ANOFM `numar_total_someri` is BIGINT. 217 of 6,035 series columns still end as text after a type conflict.
  - [x] P12a follow-up: first rows call on the largest series. Done: 90 series with 30 or more members are one Parquet file each (74 MB); first rows call 0.38 s on 408 files (was 6.8 s).
  - [x] P12a follow-up: enrich cache. Done: `enrich-cache.json` by (sha256, parser version, table id); second run 66 s.
  - [~] P12a3 — Brief: `docs/briefs/P12a3-parser-v5-keys.md` (parser v5: subtotal rows, number patterns, implicit fill-down; series keys kept by member overlap; `repeated_content` against the previous period only). Tier-A precision, round 3 (hold-out 81% against 90%). Failures left in tier A: totals rows with words after `total` (`TOTAL CHELTUIELI ...`, 2 of 6); a text column of dashes or integer amounts; dates as columns (fewer than 5); 3x3 metadata blocks and other tables of 3 rows or fewer. Label a fresh hold-out first; the 50 rows of seed 13 are now tuning rows.
  - [~] P12a follow-up (in P12a3): the series key hashes the title words that all members share and the sheet name of the oldest member. Wave 2 adds older members, so keys can change. Fix: reuse the earlier key by member overlap (`--keys-from`). Needed before P12c.
  - [~] P12a follow-up (in P12a3): `repeated_content` marks 2,750 members, many of them small weekly tables (4-9 rows). Add a size limit, or compare with the previous period only. P13 uses the count.
  - [ ] Parser follow-up: 4 files of the budget of the Secretariat General of the Government (9f650f61, ab18c2ed, d1a9e2a9, e938f698) give no table. The form has a header block, a code row and 185-626 two-row blocks (`I`, `II`). A rule that joins the blocks to the header would make one table for each file.
  - [ ] P12a follow-up: the series view SQL exists in `api.py` (lazy view) and in `enrich-catalog.py` (file writer). Move it to one module when a second user needs it.
  - [ ] P12a follow-up: 2,148 series members get `duplicate_period` (several tables of one file, or a file for each county). Add a series split by another key (the county, the sheet) when this matters.
  - [~] P12b — MCP tools v2 (on the ins.gov2.ro pattern) and a question set of 40 checked questions. Brief: `docs/briefs/P12b-mcp-tools.md`. Opus runs the questions with fresh agents after the build.
  - [ ] P12c — First public deploy: tier A of waves 1-2 (about 1 GB Parquet), views made on first use, rate limit, host allow-list, weekly refresh. Needs the owner's yes and a name.
- [ ] **P13 — Data-quality analysis of data.gov.ro** (owner, 2026-12-07: "present an analysis, with data quality, what's usable, what's not"). After P12a, P10c3 and the wave-2 parse. A script computes the numbers from the catalogs, so the page can be built again after each wave; publish it as a page. Content: coverage funnel (catalog, downloaded, parsed, table, tier A); quality by format and by organization; the common defects with real examples (wrong format label, encodings, title rows, merged headers, code rows, totals rows, number formats, wide sparse sheets); series and header drift; what is not usable and why; advice to publishers.
- [ ] **P14 — Other CKAN portals** (owner question, 2026-12-07). The pipeline is CKAN-generic; these parts are specific to data.gov.ro or to Romanian: `api.py` `PORTAL` and the docs text; `mirror-files.py` http-to-https upgrade for `data.gov.ro` hosts; `parse-tables.py` cp1250 fallback, Romanian number formats, total words and the ANPM adapter; P12a month names; the explorer copy and brand. Plan: a portal setting (URL, name) and a locale profile (encodings, number format, total words, month names) chosen per portal. Do it before a second portal, not now.
- [ ] **P9a — Filtered fetch.** `fetch-datasets.py` accepts `--q` and `--fq` (passed to `package_search`), so that the user can fetch one search or one organization.
- [~] **P9b — Download resource files.** `tools/download-resources.py` (a first version takes a saved `package_search` JSON; the size preview and `HEAD` fallback are not done). A script reads `datasets.jsonl` and saves each resource file into one folder per dataset. It prints the total known size first (from the `size` field; HEAD request when `size` is missing). First use case: data.gov.ro, `q=seap e-licitatie achizitii publice`, organization `agentia-pentru-agenda-digitala-a-romaniei`.
- [ ] Later: activate the large portals (ckan.govdata.de, data.gov.gr, data.gov.ie, data.overheid.nl, data.humdata.org) when development is stable. Check the URLs in `docs/reference/ckan-instances.csv` (API works, dataset count, CKAN version); choose portals to add.
- [ ] katalog.data.go.id: the host does not resolve (DNS error, 2026-10-27). Check again before P1 runs.

- [x] Add one small sample portal: portal.opendata.dk (user chose it; English). Done 2026-10-27: 631 datasets, 2,440 resources, 20 organizations.
- [ ] Non-CKAN portals (checked 2026-10-27): data.europa.eu (own search API, 2.04 million datasets), data.gov.sg (own v2 API), data.gov.my (own API). `fetch-datasets.py` does not work on them. They need a fetcher and an adapter to the CKAN package format.

## Bugs and defects

- [ ] Waits for owner: the SEAP files of 2026-11-03 (291 resources, 15 GB) are missing. `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-adr-achizitii-publice-dump/` holds only `packages.json`. No copy on DCx2, `~/devbox`, `~/xdev` or `~/Downloads` (2026-12-07). `institutii-publice/scripts/extract_seap.py` reads that folder. Download again (291 requests, 15 GB), or confirm that the deletion was on purpose.
- [ ] Legacy `package-stats.csv` files have duplicate rows (data.gov.ro: 4766 rows, 3961 ids; data.humdata.org: 18350 rows, 17500 ids). See ANALYSIS.md section 2.
- [ ] Legacy data.humdata.org CSV: 3738 rows have empty `num_resources` and `org_name`. Cause not checked.

- [ ] `datasets.jsonl` is too large for GitHub: data.gov.ro 104 MB, data.humdata.org 965 MB (limit 100 MB per file). The ingest work must gitignore or compress it before anyone commits `data/`.
- [ ] data.humdata.org resource dates: 58156 of 191615 resources have `last_modified` before `created`. HDX probably resets `created` when a file is replaced. Study before HDX numbers are compared with other portals.
- [x] P1 spec ambiguity: "more than 1 day" for an update. The spec's measured counts (data.gov.ro 2033, africaopendata.org 1019) match a rule of 2 or more full days (`timedelta.days > 1`). The script uses strict "more than 24 hours" and gets 2045 and 1038. Resolved 2026-10-27: the script is right (strict, more than 24 hours); the spec table had a measurement error and is corrected.
- [x] `org-stats.py`: the `orgs` count in `summary.json` excludes `_none`; Confirmed 2026-10-27 and written into the spec.

- [ ] P3 later: compare resource `created` and `size` in the diff; stream the sort if a portal needs too much memory (HDX: 260 MB now).

- [x] P7 round 2 (user, 2026-10-27): one filtered list with the most-active columns, organization links, portal links secondary, RSS of recent updates.
- [x] P7 round 3 (user, 2026-10-27): total file size and file-type shares, global and per organization (the panel follows the filters); heatmap size column; hide the no-organization tile at 0; hide the uploads tile and column when uploads equal resources.
- [ ] data.gov.ro DataPusher coverage dropped in 2026: 132 of 1,706 new CSV/XLS/XLSX resources are in the DataStore (8%), against 34-38% in 2021-2025. Check whether DataPusher still runs, or rejects new files.
- [ ] P7: resource sizes are missing for many files (data.gov.ro 57%, africaopendata.org 95%). Totals are lower bounds. Study whether `size` is empty or `0`, and whether a HEAD request is worth it.
- [ ] P7: check the "Datasets" section of `site/*.html` in a real browser (360 px, dark theme, large lists). Only a syntax check and a stub-DOM run were done; the browser extension was not connected.
- [ ] P7: the `*-datasets.js` data files are large (data.gov.ro 6.6 MB, africaopendata.org 5.0 MB; HDX was 38 MB). They are gitignored. A later publish step (GitHub Pages) must build them.
- [ ] P2: check the pages in a real browser (360 px width, dark theme, tooltips, vertical month headers). Not done yet: the browser extension was not connected on 2026-10-27.
- [ ] P2: run the dataviz palette validator on the two heatmap ramps.
- [ ] P1/P2: add distinct datasets per org per year to P1 output, so the All-years tooltip is exact (now a sum of monthly counts).
- [ ] P2: accessibility — a table view or a texture for the heatmap.
- [ ] P2: test the portal base URL map (for example `data.gov.md` → `/ckan`).

- [ ] P4: deduplicate host aliases (data.qld.gov.au / www.data.qld.gov.au / geoscience; govdata.de / ckan.govdata.de; data.gov.uk / www.data.gov.uk) before portals are chosen.
- [ ] P4: probe again the 65 `timeout` and 54 `http_error` portals; some failures can be temporary.
- [ ] P4: examine the 1 `no_search` portal, and the `ok` portals with no `ckan_version`.

## Verified limits

- [-] One SQL query for all DataStore headers (`information_schema.columns`, `pg_attribute`) on data.gov.ro. Reason: `datastore_search_sql` answers "Not authorized to access system tables" (2026-12-07). The batched query of P8 is the workaround.

- [-] data.gov.md CKAN API. Reason: `/ckan/api/3/action/status_show` and `/api/3/action/status_show` both return HTTP 404 (curl, 2026-10-27, also in the P4 probe). The portal does not expose the CKAN API now.

- [-] Add `private` and `state` to the slim snapshot record. Reason: `package_search` returns only public, active datasets, so these fields do not change between snapshots. A deletion shows as a missing dataset.

- [-] Backfill history from the legacy `package-stats.csv` files. Reason: duplicate rows, empty fields, no resource dates (ANALYSIS.md section 2). Decided 2026-10-27.
- [-] "One resource = one version" as the main metric. Reason: spike 2026-10-27; most multi-resource datasets got all files on the same day (ANALYSIS.md section 2).
