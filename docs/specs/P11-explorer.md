# P11 — Data explorer for data.gov.ro (design)

Status: draft, 2026-12-07. Owner request (2026-12-07): "a dataset explorer, basically a UI that consumes this API".

## Problem

The P10 API (`api.py`) gives the cell values of 14,580 tables (wave 1), but only to people who read JSON or write SQL. The portal shows files and metadata, not data. P7 (the "Datasets" section of the stats site) lists datasets and their files, also without data.

The explorer lets a person find a table, see its rows, filter and sort them, check the source, and take the data away (CSV, API URL, SQL), in a browser, with no account.

## Users and tasks

| User | Task | Screen |
|---|---|---|
| Journalist, citizen | "Which schools are in my county?" Find a table by words; filter rows; download CSV. | Search, Table |
| Researcher, civil servant | Compare files of one dataset over time; check how much the parser trusts a table. | Dataset, Table |
| Developer, data person | Find all tables with a CUI or SIRUTA column; copy the API URL or the SQL; join tables. | Search (columns), Table (API tab), SQL |
| AI assistant (MCP) | Not a UI user. The explorer links to `/mcp` and `/docs`. | - |

## Principles

- **The source is always one click away.** Each table shows the file link on data.gov.ro, the licence, the parse date, and the confidence. A table under 0.7 shows a notice: "Check this table against the source file."
- **The header text of the file is the column label.** The SQL name is secondary (a tooltip and the Columns tab).
- **Every state is a URL.** Search words, filters, sort and page are in the query string. A person can share any view.
- **No build step, no framework, no CDN.** Static HTML, CSS and JavaScript modules, served by `api.py`. The gov2 design system is pinned at a tag and copied without edit.
- **Untrusted text.** All titles, notes and cells come from portal files. The UI writes them with `textContent`, never as HTML. Links to the portal are `https://` only.
- **Romanian first.** UI copy in Romanian, with short sentences, active voice, and one term for each concept. English is a later option (the INS navigator has `langs.js`).

## Screens

### 1. Search (`/`)

```
[ Caută în datele de pe data.gov.ro ......................... ] [Caută]
( Seturi de date | Tabele | Coloane )      Organizație [ toate      v ]
                                            [x] Doar tabele sigure (0.7+)
Repede: CUI  SIRUTA  județ  an  buget  achiziții

14,580 tabele din 689 seturi de date
--------------------------------------------------------------------
Rețea școlară 2025-2026                       Ministerul Educației
  Sheet 1 · 18,022 rânduri × 26 coloane · sigur
  an, județ PJ, localitate PJ, cod SIRUTA PJ, ...
--------------------------------------------------------------------
                         < 1 2 3 ... >
```

- Three result tabs: datasets, tables, columns. Columns group by name ("cod_siruta_unitate: 4 tabele").
- With no search words, the page shows the counts (`/v1/health`), the quick chips, and the organizations with the most tables.

### 2. Dataset (`/dataset.html?name=<slug>`)

- Breadcrumb: Acasă › organization › dataset.
- Title, organization, description (as plain text), licence, last change, link to data.gov.ro.
- Files: name, declared and real format, status in plain words ("are 3 tabele", "nu are tabel", "eroare la citire"), and the tables of each file (sheet, rows × columns, confidence) with links.

### 3. Table (`/table.html?id=<resource>/<sheet>/<table>&<filters>`)

- Breadcrumb: Acasă › organization › dataset › file › sheet.
- Header: rows × columns, confidence tag, issues in plain words (for example `title_rows`: "Fișierul are rânduri de titlu deasupra antetului"), notes from the file, source block with a "Citează" (copy the citation) button.
- Tabs:
  - **Date:** a grid with a sticky header, numbers aligned right, sort by a click on the header (`aria-sort`), one filter field per column (text: contains; number: =, >, <; a list of values for columns with few distinct values), the total count of matching rows, pages of 100, "Descarcă CSV" (the current filter), "Copiază URL-ul API".
  - **Coloane:** position, header text, SQL name, type, share of empty cells.
  - **API:** the URLs for this table (rows, filters, CSV), the SQL view name, a link to `/docs` and `/mcp`.
  - **SQL:** a link to the SQL page with `select * from <view> limit 100`.

### 4. SQL (`/sql.html?q=<sql>`)

- A text area, the examples from `/docs`, and a Run button (Ctrl+Enter). The query goes into the URL.
- The answer grid; the error text from the API; a notice when the answer stops at 1,000 rows.
- A side list of the tables that the user opened (local storage), with their view names.

## API additions

The UI needs four additions to `api.py`. They are small; they keep the same SQL safety.

| Addition | Why |
|---|---|
| `GET /v1/organizations`: slug, title, datasets with tables, tables | Filter list and the home page. |
| `column_names` (first 8) in each item of `/v1/tables` | Result cards show the columns. |
| Title matches first in `/v1/tables` and `/v1/datasets` (then confidence) | Now a column-name match can rank above a title match. |
| `GET /v1/tables/{rid}/{sheet}/{table}/columns/{name}/values?q=&limit=`: top values with counts, distinct count; `min` and `max` for numbers | Value lists in the filters; a quick profile of a column. |

## Decisions

| Decision | Rationale | Cost of the alternative |
|---|---|---|
| Static pages served by `api.py`, same origin as `/v1` | No CORS, one process, one deploy. The INS navigator (`tempo-ins-dump/app/static`) works the same way. | A separate SPA host needs CORS and a second deploy. |
| Vanilla JavaScript modules, no build | The project has no Node build; the INS navigator and P7 use plain JS. Less to maintain. | React or Svelte give components, but add a build chain and dependencies. |
| Several pages with query strings, not a single-page router | Each URL is a real page: back button, sharing and reload work with no router code. | A hash router is one page, but needs its own history and state code. |
| gov2 design system, pinned tag (v0.19.2 on 2026-12-07) | One look for the gov2 projects; tables, tags, breadcrumbs and pagination exist. | Own CSS: faster to start, but a second style to keep. |
| Romanian UI copy | The data and most users are Romanian. | English first would need a second pass for most users. |
| Content-Security-Policy `default-src 'self'` on explorer pages; no inline script | The pages show text from untrusted files. CSP stops script injection if an escape fails. | No CSP: one missed escape can run a script. |

## Phases

| Phase | Work | Needs the owner |
|---|---|---|
| P11a | Search, dataset, table (Date, Coloane, API tabs), SQL page; the four API additions; tests. Runs on the Mac. | no |
| P11b | Check in a real browser (360 px, dark theme, a wide table of 72 columns); copy fixes; a column profile view (values, empty share). | no |
| P11c | English copy; links between tables that share a key (CUI, SIRUTA, county; needs P10e). | no |
| P11d | Public deploy with the API (auth or rate limit, Origin allow-list, lazy views: see P10d). | yes |

## Open questions

- **Name and URL.** For example `date.gov2.ro`. The owner chooses at deploy time.
- **Search quality.** A text search over 1.26 million column rows takes 0.5 s. A full-text index (DuckDB `fts`) can come in P11b if users need it.
- **P7 and P8 follow-ups.** P7 lists all datasets of a portal; P11 lists only datasets with parsed tables. A link from P7 to P11 can come with the deploy.
