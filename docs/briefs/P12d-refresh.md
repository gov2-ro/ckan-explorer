# Brief P12d — One refresh command: catalog, files, parse, enrich, keys, index, checks, bundle

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P12-mcp.md` (P12c: "weekly refresh"), `docs/specs/P10-data-api.md`.

## Why

The public bundle must follow data.gov.ro, so it needs a refresh. Now a refresh is 9 commands with long paths that only this session knows (see the wave-2 entry in `docs/ACTIVITY.md`).
Also, 39 files from the download retry are in the mirror and are not parsed yet.

## Scope

You may create `tools/refresh.py` and `tools/check-ground-truth.py`, and their tests in `tests/test_refresh.py`. You may add a section to the README.
Do not change the scripts that the refresh calls (`fetch-datasets.py`, `mirror-files.py`, `parse-tables.py`, `enrich-catalog.py`, `link-keys.py`, `tools/build-value-index.py`, `tools/quality-report.py`, `tools/quality-page.py`, `tools/build-bundle.py`). If one needs a change, describe it in your report.
Another agent changes `api.py`, `tests/test_api.py` and `tools/build-bundle.py` now (P10e2). Do not touch them.
**Do not edit `docs/ACTIVITY.md` or `docs/BACKLOG.md`.** Put your activity entry and backlog lines at the end of your report.

## Work

1. **`tools/refresh.py`.** One command that runs these steps in order, each one as a subprocess with its own log file in the output folder:
   1. Preflight: the disks are mounted; 10 GB or more free; the base parsed folder has `catalog.duckdb`, `enrich.duckdb` and `series-keys.csv`; the Python environments exist.
   2. `--fetch` (optional): `fetch-datasets.py https://data.gov.ro --out data/data.gov.ro-<date>/`. Never overwrite `data/data.gov.ro/datasets.jsonl`.
   3. `--mirror` (optional): `mirror-files.py --since 1900-01-01` into the mirror, first with `--dry-run`. Stop if the dry run counts more files to fetch than `--max-requests` (default 300).
   4. Copy the base parsed folder to the new one, without `keys.duckdb` and `valhay.duckdb`. The new folder must not exist.
   5. `parse-tables.py` (with `--fields data/data.gov.ro/fields.jsonl`).
   6. `enrich-catalog.py --keys-from <base>/series-keys.csv`.
   7. `link-keys.py` (core-assets and institutii-publice paths as options with the current defaults).
   8. `tools/build-value-index.py`.
   9. `tools/check-ground-truth.py`: the ground-truth SQL of `eval/questions.json` on the base and on the new folder. It lists each question whose result changed.
   10. `tools/quality-report.py` into the new folder (`quality.json`). Do not write `explorer/calitate/csv/`: that is a repo change, made by hand.
   11. `tools/build-bundle.py --out <bundle folder>`.
   - Options: `--base`, `--out`, `--bundle`, `--fetch`, `--mirror`, `--max-requests`, `--from-step N` (start again after a failure), `--dry-run` (print the commands only), `--debug`.
   - At the end, write `refresh.json` into the new folder: for each step the command, the exit code, the time, and the key counts (files, tables, tier A, series, key columns, questions changed, bundle bytes).
   - A failed step stops the run. It leaves the base folder and the current bundle unchanged.
2. **`tools/check-ground-truth.py --base DIR --new DIR [--questions eval/questions.json]`.** Rewrite `read_parquet('tables/...')` to the path in each folder; compare the results; print one line for each question and a total. The logic exists in the scratchpad script `/private/tmp/claude-501/s/093901662856/scratchpad/q-gtw2.py` (read it; do not import it).
3. **Tests** in `tests/test_refresh.py`: `test_dry_run_prints_all_steps`, `test_stops_when_out_exists`, `test_mirror_request_cap`, `test_ground_truth_compare` (a small fixture). No network in the tests.

## Run once

Run the refresh for real: base `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2`, out `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w3`, bundle `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-bundle-w3`, **with** `--fetch` and `--mirror --max-requests 300`.
- If the mirror dry run counts more than 300 files, stop there and report the count; do not raise the cap.
- The parse must pick up the 39 retried files (the manifest lines of 2026-12-08 after 10:00 UTC with status `ok`).
- Use `data/data.gov.ro/fields.jsonl` for `--fields`.

## Measure and report

- `refresh.json`: the time of each step and the counts, against w2.
- The questions whose ground truth changed, and why.
- How many of the 39 retried files gave tables.
- Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. Network requests only through `fetch-datasets.py` and `mirror-files.py`, as above.
- Do not write to the base parsed folder, to `data.gov.ro-bundle-a`, or to `data/data.gov.ro/`.
- Run long commands with `run_in_background` and wait for the notification. Never write a shell wait loop: `pgrep -f PATTERN` inside a loop matches the loop itself and never ends. Stop each background process that you started before you report.
