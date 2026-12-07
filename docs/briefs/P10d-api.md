# Brief — P10d data API, first round (for Sonnet)

Read first: `CLAUDE.md`, the design `docs/specs/P10-data-api.md` (item 5 "Serve"), and the P10c entry in `docs/ACTIVITY.md`. Read `parse-tables.py` for the catalog schema.

**Goal:** a read-only HTTP API and a small MCP endpoint over the output of `parse-tables.py`. This round runs on the Mac, on the parsed spike output. No deploy.

## You may create or change

- `api.py` (repo root; the FastAPI app), `tests/test_api.py`.
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (P10d).

## Inputs

- `--parsed DIR`: the `parse-tables.py` output (`catalog.duckdb`, `tables/`). For this round: `/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/parsed/`. Parquet paths in the catalog are relative to this folder.
- `--catalog data/data.gov.ro/datasets.jsonl`: dataset titles, organizations, licence, notes and portal URLs. Load a slim copy into an in-memory DuckDB table at startup.
- Open `catalog.duckdb` read-only. The API writes nothing.

## Endpoints (all under `/v1`, JSON; OpenAPI docs at `/docs`)

- `GET /datasets?q=&org=&limit=&offset=`: datasets that have at least one table.
- `GET /datasets/{name}`: metadata, resources, and the tables of each resource.
- `GET /resources/{id}`: resource status, real format, tables.
- `GET /tables?q=&org=&column=&min_confidence=`: search tables by dataset title, sheet name or column name.
- `GET /tables/{resource_id}/{sheet}/{table}`: columns (source text, name, type, empty share), confidence, issues, notes, row count.
- `GET /tables/{resource_id}/{sheet}/{table}/rows`: filters `col=value`, `col__gt`, `col__lt`, `col__contains`; `_sort=col` or `-col`; `_limit` (default 100, max 1000); `_offset`; `_format=json|csv`. Build the SQL with parameters and with column names checked against the table's own columns.
- `GET /columns?q=`: columns across all tables (for example `cui`, `siruta`, `judet`), with their table ids.
- `POST /sql`: read-only DuckDB SQL over one view per table. View name: `t_` + resource id (dashes as underscores) + `_s<sheet>_t<table>`. List the view names in the table detail.
- `GET /health`: counts of datasets, resources and tables, and the parse date.

Every answer that holds data carries a `source` block: dataset URL and resource URL on data.gov.ro, licence title, `parsed_at`, `parser_version`, and the confidence of the table.

## SQL safety (`POST /sql`)

- One statement only; `SELECT` or `WITH` only.
- Use a separate DuckDB connection with the views made first, then `allowed_directories` set to the `tables/` folder, `enable_external_access=false`, and `lock_configuration=true`. Check that the views still read after the lock. If they do not, find the right DuckDB setting and say which one you chose.
- Row limit 1,000 and time limit 10 s; interrupt the query at the time limit.

## MCP

- Mount an MCP endpoint at `/mcp` with the `mcp` Python SDK (streamable HTTP). Four tools: `search_tables`, `describe_table`, `query_rows`, `run_sql`. Each tool calls the same functions as the REST routes.
- Read `/Users/pax/devbox/gov2/tempo-ins-dump/app/services/public_mcp.py` for its limits (answer size, rate, time). Copy the ideas you need, not the file. That file depends on its own project.
- Versions: align with `tempo-ins-dump` where you can (`fastapi==0.133.1`, `mcp==1.27.0`; tests with `httpx`). Use a venv in the session scratchpad.

## Tests (names; use FastAPI `TestClient` and a tiny parsed fixture made in a temp folder)

- `test_tables_search_by_column_name`
- `test_rows_filter_sort_limit`
- `test_rows_rejects_unknown_column`
- `test_rows_csv_format`
- `test_sql_select_on_view`
- `test_sql_rejects_write_and_multiple_statements`
- `test_sql_cannot_read_outside_tables` (for example `read_csv('/etc/passwd')` fails)
- `test_answer_has_source_block`
- `test_mcp_lists_four_tools`

Tests skip cleanly when `fastapi` or `duckdb` is missing.

## Run and report

- Start the API on 127.0.0.1 on the spike output. Call each endpoint once and paste one short example answer per endpoint into the report.
- Measure the startup time, and the time of `/tables?column=cui` and of one `rows` call.
- Report the test result, the files you changed, and what you measured and what you assumed.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, `parse-tables.py`, `mirror-files.py`, or the other main scripts. Another agent runs `mirror-files.py` now.
- Bind to 127.0.0.1 only. No deploy, no network requests to data.gov.ro.
