# Brief — P8 fetch resource fields (for Sonnet)

Read first: `CLAUDE.md` and the spec `docs/specs/P8-fetch-fields.md`. The spec is the contract.

## You may create or change

- `fetch-fields.py` (repo root).
- `tests/test_fetch_fields.py`. Tests use no network: mock `urllib`, or use a local `http.server` on 127.0.0.1 in a thread.
- `data/data.gov.ro/datasets.jsonl`, `data/data.gov.ro/fields.jsonl` and `data/*/stats/` (outputs; gitignored).
- `site/` (rebuilt by `report.py`).
- `docs/BACKLOG.md` (flip P8 to `[x]`), `docs/ACTIVITY.md` (one entry for this work).

## Steps

1. Write `fetch-fields.py` to the spec. Use the standard library only.
2. Tests (names):
   - `test_uuid_guard_sends_bad_id_to_method_b`
   - `test_sql_batch_parses_fields_total_sample`
   - `test_full_text_and_id_left_out`
   - `test_batch_failure_bisects_to_single_not_found`
   - `test_empty_table_falls_back_to_method_b`
   - `test_no_sql_endpoint_uses_method_b`
   - `test_resume_skips_ok_refetches_error`
   - `test_sample_values_cut_to_200_chars`
3. Fetch data.gov.ro again first, because `datasets.jsonl` is from 2026-10-27. `fetch-datasets.py` needs `requests` and `tqdm`. They are not installed. Make a venv in the session scratchpad, not in the repo. The fetch takes about 6 requests.
4. Run `fetch-fields.py https://data.gov.ro` with `--limit 2` first, and check the output. Then run it in full. Expect about 4,500 resources and about 90 requests with `--batch 50`. Stop and report if the count of requests goes over 400.
5. Run `org-stats.py --all` and `report.py`. Check that the field lists show in `site/data.gov.ro.html` (P7 fields UI).

## Report

- Run time; requests sent; resources by status and by method.
- The largest response size of one batch, in bytes.
- Header quality: the count of tables with a field name that looks bad. Bad means empty, `Unnamed…`, `Field…`, a float such as `2008.0`, or a name of more than 60 characters. Give 5 examples with the resource id.
- The count of tables with 0 rows.
- What you measured, and what you assumed.

## Rules

- Do **not** commit, tag, or stage anything. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `readme.md`, `org-stats.py`, `report.py`, or `browse.py`. If a change there is necessary, stop and report.
- All requests are read-only queries to a public API. Keep `--sleep` at 1.0 or more.
