# Brief — P11a data explorer, first round (for Sonnet)

Read first: `CLAUDE.md`, the design `docs/specs/P11-explorer.md`, and `api.py`. Read the gov2 design system: `/Users/pax/devbox/gov2/gov2ro-design-system/README.md`, `COMPONENTS.md` and `GUIDELINES.md`. For patterns only (do not copy files), look at the INS navigator: `/Users/pax/devbox/gov2/tempo-ins-dump/app/static/js/api.js` and `data-table.js`.

**Goal:** a browser UI over the P10 API: search, dataset page, table page with a data grid, and an SQL page. It runs on the Mac, on the wave-1 output. No deploy.

## You may create or change

- `explorer/` (new folder at the repo root): `index.html`, `dataset.html`, `table.html`, `sql.html`, `css/explorer.css`, `js/*.js` (ES modules), `assets/gov2/` (the design system copy).
- `api.py`: the static mount, the CSP header, and the four API additions of the spec.
- `tests/test_api.py` (new tests), `tests/explorer.test.mjs` (new; `node --test`, no packages).
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (a P11 line). Another agent edits these two files now: re-read each file right before you edit it, and insert only your own lines.

## Design system

Copy the files from tag `v0.19.2`, without edit:

```sh
DS=/Users/pax/devbox/gov2/gov2ro-design-system
mkdir -p explorer/assets/gov2 && git -C "$DS" archive v0.19.2 gov2.css fonts.css fonts | tar -x -C explorer/assets/gov2
```

Put project styles in `explorer/css/explorer.css`. Use the DS components: header, breadcrumbs, fields, buttons, tags (confidence and status), data table, pagination, summary list, notice.

## Pages (see the spec for the layout)

1. `/` search: tabs Seturi de date, Tabele, Coloane; organization filter; "Doar tabele sigure (0.7+)"; quick chips (CUI, SIRUTA, județ, an, buget, achiziții). With no search words: counts from `/v1/health` and the organizations with the most tables.
2. `/dataset.html?name=`: breadcrumb, metadata, description as plain text, licence, link to data.gov.ro, files with status in plain words and their tables.
3. `/table.html?id=<rid>/<sheet>/<table>&<filters>&_sort=&_offset=`: header (rows × columns, confidence tag, issues in plain words, notes, source block, "Citează" button). Tabs Date, Coloane, API, SQL.
   - Date: the grid with a sticky header. The column label is the header text of the file; the SQL name is in the `title` attribute. Sort by a click on the header, with `aria-sort`. One filter field per column: text gives `__contains`; a number gives a choice of `=`, `>`, `<`. Load the value list of a column (the new values endpoint) only when its filter field gets focus. Show a `<select>` when the column has 30 distinct values or fewer. Pages of 100. "Descarcă CSV" uses the current filters. "Copiază URL-ul API".
   - A notice "Verifică tabelul în fișierul sursă" when the confidence is under 0.7.
4. `/sql.html?q=`: text area, the examples of `/docs`, Run (Ctrl+Enter), the answer grid, the API error text, a notice at 1,000 rows. A side list of opened tables (local storage) with view names.

Rules for the UI:
- Write all portal text with `textContent` or `createTextNode`. Never put data into `innerHTML`. A link to the portal must start with `https://`.
- Every state goes into the URL: `pushState` for a committed change, `replaceState` while the user types (debounce 300 ms). Back and reload must restore the view.
- Show cell values as the API gives them. Do not add thousands separators: codes (CUI, SIRUTA) and years are integers too. Show a timestamp as `YYYY-MM-DD HH:MM:SS`.
- A wide table (up to 72 columns) scrolls sideways; the header stays visible.
- Copy in Romanian: short sentences, active voice, one term for each concept (for example "tabel", "set de date", "fișier", "coloană", "rând"). Give each issue code a plain sentence: `title_rows`, `blank_header_cells`, `merged_header`, `notes_below`, `totals_row`, `empty_columns`, `multi_row_header`, `single_row`, `transposed`, `two_column_dictionary`, `float_header_names`, `years_as_columns`, and the round-2 codes `no_header`, `section_rows`, `ambiguous_number`. An unknown code shows the code itself.
- Resource status words: `ok` "are tabele", `no_table` "nu are tabel", `error` "eroare la citire", `skipped_large` "fișier prea mare (amânat)".

## `api.py` changes

- Serve `explorer/` (next to `api.py`) at `/` with `StaticFiles(html=True)`. Mount it after all routes and after `/mcp`, so that it does not hide them.
- On explorer responses only (not `/v1`, `/docs`, `/openapi.json`, `/mcp`; Swagger UI loads from a CDN), send: `Content-Security-Policy: default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`. So no inline script and no inline style attribute in the pages.
- The four API additions of the spec: `/v1/organizations`; `column_names` (first 8) in `/v1/tables` items; title matches first; the column values endpoint. The values endpoint runs on the locked SQL connection, with the column name checked against the table columns and the 10 s limit.
- Add each new route to `/docs` with a summary, a group (tag) and an example, like the other routes.

## Tests (names)

Python (`tests/test_api.py`, with the existing fixture):
- `test_explorer_pages_served_with_csp`
- `test_docs_has_no_csp`
- `test_organizations_endpoint`
- `test_tables_items_have_column_names`
- `test_title_match_ranks_first`
- `test_column_values_top_counts_and_range`
- `test_column_values_rejects_unknown_column`

Node (`tests/explorer.test.mjs`; put the pure helpers in `explorer/js/state.js` so that node can import them):
- `query state round trip` (filters, sort and offset to a URL and back)
- `filters to API parameters` (`=`, `>`, `<`, contains)
- `issue codes have Romanian text, unknown code falls back`

All 9 existing API tests must still pass. Run `node --check` on each JS file.

## Run and report

- Start the API on port **8011** on `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed/`. Do **not** stop the API on port 8010; the owner uses it.
- Fetch each page, each JS and CSS file, and each new endpoint once with `curl`. Check the CSP header. Measure the values endpoint on the school network table (`280d52b6-4c5e-489d-9b48-3dd8961f56e0/0/0`, column `judet_pj`) and on a large text column.
- You have no browser. Say which behaviors you could not check; Opus checks them in a browser at review.
- Report the test results, the files you changed, what you measured, and what you assumed.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, `parse-tables.py` (another agent changes it now), `mirror-files.py`, or the design system files.
- No CDN and no npm packages. No network requests except the local `git archive`.
