# Brief — P10b mirror resource files (for Sonnet)

Read first: `CLAUDE.md` and the design `docs/specs/P10-data-api.md` (sections "Architecture" item 2, "Waves", "Phases"). Reuse the download code of `tools/parse-spike.py` (sub-command `download`) and the `http://` to `https://` upgrade of `tools/download-resources.py`.

**Goal:** a mirror script for resource files, and the wave-1 run. The owner approved wave 1 on 2026-12-07: tabular files of 10 MB or less, in datasets with a resource created since 2025-01-01. That is about 5,797 files and 1.7 GB.

## You may create or change

- `mirror-files.py` (repo root), `tests/test_mirror_files.py`.
- `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/` (the mirror).
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (P10b1).

## Interface

```sh
python mirror-files.py --catalog data/data.gov.ro/datasets.jsonl --out DIR \
    [--since YYYY-MM-DD] [--formats csv,xls,xlsx,ods] [--max-mb 10] [--sleep 0.5] [--limit N] [--dry-run]
```

- **Selection.** A dataset qualifies when one of its resources has `created` on or after `--since`. Take all its resources in `--formats` whose `size` is `--max-mb` or less, or unknown. The format test uses the `format` field, lower case, without a leading dot.
- `--dry-run`: print the count of files and the known bytes, and send no requests.
- Standard library only.

## Output

- `<out>/<resource_id>/<file name>`: the layout that `parse-tables.py` (P10c) reads. The file name comes from the URL path; use the resource id if the path has none.
- `<out>/manifest.jsonl`: one line per attempt, with resource id, package id, URL, status (`ok`, `too_large`, `http_error`, `error`), HTTP status, bytes, `sha256`, content type, first 8 bytes in hex, fetch time (UTC), and the catalog `last_modified` and `size`.

## Behavior

- Check that the parent of `--out` exists (the disk is mounted). Stop if it does not.
- Write to `<file>.part`, then rename. A stop leaves no half file under the real name.
- Stop reading a file at `--max-mb`: status `too_large`; delete the part file. Such a resource belongs to P10x.
- **Incremental:** skip a resource when its newest manifest line is `ok`, and the catalog `last_modified` and `size` are the same as in that line.
- Retry 3 times with backoff on 429, 5xx and network errors. Do not retry other 4xx.
- **Fail fast:** stop if more than 20% of the first 200 attempts are not `ok`.
- User agent: `ckan-explorer/1.0`.

## Tests (no network; use a local `http.server` on 127.0.0.1 in a thread)

- `test_selection_by_dataset_since`
- `test_unknown_size_included_large_excluded`
- `test_too_large_stops_and_removes_part`
- `test_http_upgraded_to_https` (check the URL change only)
- `test_incremental_skips_unchanged`
- `test_manifest_record_fields`

## Run

1. `--dry-run` with `--since 2025-01-01`. Report the count and the known bytes. Stop and report if the count is over 6,500.
2. `--limit 20`, and check the files and the manifest.
3. Full run, in the background. Request cap: 6,500 in total. At 0.5 s sleep, expect about 1 to 1.5 hours.

## Report

- Files by status; bytes; time; requests; the 5 most common errors with an example each.
- Real format against the `format` field (first 8 bytes), in counts.
- What you measured, and what you assumed.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, `parse-tables.py`, or the other main scripts. Another agent builds `parse-tables.py` at the same time.
- Do not touch the other folders on geana. `institutii-publice` reads them.
