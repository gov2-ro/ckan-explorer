# Brief P12c1 — Deploy readiness of the API and MCP (local work only)

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P12-mcp.md` (phase P12c), `docs/specs/P10-data-api.md`.

## Why

The first public version serves the API, the MCP endpoint and the explorer from the Hetzner VPS `gov2-1`.
The VPS is small: 2 vCPU, 3.7 GB RAM, and the root disk is near 80% full. Other services run there.
`api.py` is not ready for the public:

| Gap | Now | Needed |
|---|---|---|
| Data size | The parsed output of waves 1 and 2 is 1.2 GB with 55,446 tables. | A bundle with only the public tables. |
| Startup | All 55,446 views are made at startup: 46 s on the USB disk (measured 2026-12-08). | A view is made on first use. |
| Rate limit | One counter for all MCP clients. No limit on the REST API. | A limit for each client, and a global limit. |
| Hosts | The MCP accepts `127.0.0.1` and `localhost` only. There is no CLI option for a public name. | A public name for the MCP host and origin checks. |
| Install | No pinned dependencies. No service file. | A pinned requirements file, a systemd unit, and a deploy script. |

The owner still has to say yes to the deploy and give the name. This brief prepares the code only. **Nothing in this brief connects to the VPS.**

## Scope

You may change `api.py`, `tests/test_api.py`, `tools/`, a new folder `deploy/`, and the docs files (`docs/specs/P12-mcp.md` only in its P12c lines, the README).
Do not change `parse-tables.py`, `enrich-catalog.py` or `mirror-files.py`.
Data: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2/` (read only). Write the bundle to `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-bundle-a/`.
Run your API on port 8014. Ports 8010 and 8013 are in use. Do not stop them.

## Work

1. **Bundle builder** `tools/build-bundle.py --parsed DIR --out DIR`.
   - Opus decision: the bundle holds the tier-A tables **and** each table that is a member of a series, of any tier. Measured on w2: 24,968 tier-A tables, plus 6,675 tier-B series members. 691 MB of Parquet, plus the `series/` folder (99 MB). Rationale: without the tier-B members, 890 of 2,463 series lose files, and their answers change.
   - Copy the Parquet files with their relative paths. Copy `series/`.
   - Write a filtered `catalog.duckdb` (`tables`, `resources`, `columns` for the bundled tables only; leave out `datapusher`) and a filtered `enrich.duckdb` (all four tables, rows of the bundled tables and series only).
   - Write `bundle.json`: the source folder, the date, the counts of tables and series, the bytes, and the git commit of the code.
   - The output folder must not exist, or the script stops. No `--force`.
2. **Views on first use** in `api.py`.
   - Make the view of a table when a request first needs it: the REST row endpoints, the MCP tools, and `/sql` (find the view names in the statement with `VIEW_RE`, as the series views do now).
   - Keep the SQL safety of the module docstring. The tests of `/sql` safety must still pass.
   - A view name that has no table gives the same 404 or refusal as now.
   - `/sql` cannot list the views through `information_schema` any more. Say so in the `/docs` text, and point to `/v1/tables`.
   - Measure the startup time and the memory (peak RSS) before and after, on w2 and on the bundle.
3. **Rate limits.**
   - MCP: a window of calls per minute for each client, and a global window. Options `--rate-limit` (each client, default 60) and `--global-rate-limit` (default 300).
   - REST: the same per-client window on `/sql` and the row endpoints. One `/sql` statement at a time (a semaphore); a second one waits up to 5 s, then gets 429.
   - The client key is the peer address. Behind the Cloudflare tunnel, uvicorn gives the real visitor when it runs with `--proxy-headers --forwarded-allow-ips 127.0.0.1`. Read `tempo-ins-dump/scripts/deploy/hetzner/README.md`, section "Client identity", for why. Do not trust `X-Forwarded-For` in the app.
   - Read `tempo-ins-dump/app/services/public_mcp.py` (`ClientWindows`, `McpEndpoint`) for ideas. Copy ideas, not files. Do not edit `tempo-ins-dump`.
4. **Hosts and binding.** Options `--host` (default `127.0.0.1`), `--allowed-host NAME` (repeatable; adds `NAME` to the MCP allowed hosts and `https://NAME` to the allowed origins), `--proxy-headers` (passes `proxy_headers=True, forwarded_allow_ips='127.0.0.1'` to uvicorn), and `--memory-limit` (DuckDB, default `1GB`).
5. **Install files** in `deploy/hetzner/`, modeled on `tempo-ins-dump/scripts/deploy/hetzner/` (read it; do not copy it whole):
   - `requirements-api.txt` at the repo root: the versions in `/private/tmp/claude-501/s/093901662856/scratchpad/venv-api/` (`pip freeze`, only the packages that `api.py` needs, and their dependencies).
   - `datagovro-api.service`: a systemd unit with a venv, a system user, `MemoryMax=1500M`, read-only data, `--proxy-headers`, and the bundle path through a `current` symlink.
   - `deploy.sh`: run on the Mac. It copies the code and a bundle with `rsync` to `/opt/datagovro/releases/<date>/`, switches the `current` symlink, restarts the service, and checks `/v1/health`. It has a `--dry-run` mode. **Do not run it** except with `--dry-run` and a fake host.
   - `README.md`: the first-time setup on the VPS as a numbered list, for the owner. Use the `tempo-ins-dump` README as the model. Leave the public name as `NAME`.

## Tests

- `test_bundle_keeps_tier_a_and_series_members` (a small fixture made in the test).
- `test_view_made_on_first_use`, `test_sql_view_on_first_use`, `test_sql_unknown_view_is_404`.
- `test_rate_limit_per_client`, `test_rate_limit_global`, `test_sql_one_at_a_time`.
- `test_allowed_host_option`.
- All existing tests pass.

## Measure and report

- The bundle: tables, series, bytes, and the build time.
- Startup time and peak RSS: before and after (views on first use), on w2 and on the bundle.
- The 60 questions: run the ground-truth SQL of `eval/questions.json` on an API over the bundle, through `/sql`. Count the questions whose SQL fails because a table is missing from the bundle, and name them.
- The `deploy.sh --dry-run` output.
- Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests outside 127.0.0.1. No SSH.
- Do not write to the parsed folders or to the mirror.
- Run long commands in the foreground, or with `run_in_background` and wait for the notification. Do not write sleep or poll loops. Stop each background process that you started before you report.
- Add an entry to `docs/ACTIVITY.md` (newest first, Done / Hard / Decided) and update `docs/BACKLOG.md` (the P10d line "before any deploy", the rate-limit line).
