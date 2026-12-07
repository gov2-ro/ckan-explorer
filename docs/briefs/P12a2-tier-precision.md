# Brief P12a2 — Tier-A precision, parser v4, stable series ids, series speed

Author: Opus, 2026-12-07. Builder: Sonnet. Design: `docs/specs/P12-mcp.md`.
Inputs: the P10c3 and P12a reports in `docs/ACTIVITY.md` (2026-12-07), and the Opus review entry above them.

## Why

P12a works end to end, but tier A misses its target. On the hold-out, 23 of 31 tier-A tables are fully usable (74%); the target is 90%.
The MCP server (P12b) serves tier A by default, so tier A must be right first.
Series ids also change between runs, so a link or an MCP answer that names a series breaks after the next run.
The wave-2 parse comes in a few hours. These fixes must be in before it.

## Scope

You may change `parse-tables.py`, `enrich-catalog.py`, `api.py`, `explorer/`, the tests, and the docs files.
Output folder: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v4/`. Read the v3 folder for comparison; do not change it.

## Part 1 — Parser v4 (`PARSER_VERSION = 4`)

1. **Number format for each file.** A file that writes decimals with a dot (`8.88`, digits after the dot not exactly 3) uses the comma as a thousands separator.
   - Read `20,406` in such a file as 20406. Trim the spaces around a number.
   - Example: ANOFM 2024-11, `4d7f0910-d5f8-4166-9f4f-0e8f0ba020cd`. In v3, `numar_total_someri` is VARCHAR; it must be BIGINT.
   - The rule works for each file, not for each column. Keep the Romanian rules of v2 for the other files.
   - Test: `test_file_number_format_comma_thousands`.
2. **Long header penalty.** 109 tables fell from confidence 1.0 to 0.45 in v3. They have a correct two-row header with a long merged super-header (example `01c84946`).
   - Do not apply `long_header_text` to the merged super-header row of a multi-row header.
   - Test: `test_merged_super_header_not_long_text`.
3. **The 4 lost files** (9f650f61, ab18c2ed, d1a9e2a9, e938f698). Open each file. Say if the loss is right. Fix it if not.
4. Run the full wave-1 parse into the v4 folder. Report v3 and v4 side by side, with the measures of the P10c3 report and the 4 label sets.

## Part 2 — Tier-A precision (target: 90% `yes` or more on a fresh hold-out)

Failure classes on the P12a hold-out, and what Opus measured on v3 (tier A = 10,192 tables):

| Class | Example | Tier-A tables on v3 |
|---|---|---|
| Header taken from a data row | `c_73`, `bot_c_vasile` | 415 with names like `c_<digits>` |
| Lost header cells | `col_2`, `col_5` | 1,032 with one `col_N` or more |
| Damaged encoding | `?` inside a word | 32 |
| Quarters or years as columns, not seen as layout | — | 0 by a simple name rule; find a better rule |

Do the work in this order:
1. **Hold-out first.** Draw 50 tier-A tables from the v4 enrich output, seed 13. Label each one `yes`, `partly` or `no` from the source file and the Parquet. Save them in `data/data.gov.ro/spike-p10a/labels-tierA-holdout.csv`. Do not look at them again until step 4.
2. **Tuning set.** Re-check the 100 rows of `labels-kinds.csv` on v4 (table ids can change; note each change). Draw 40 more tier-A tables, seed 11, as more tuning rows.
3. **Rules.** Tune on the tuning rows only. A column name is not a reason by itself: a `col_N` column that holds row numbers or one note is harmless. Look at what the column holds.
4. **Measure once** on the hold-out. Report the precision, and the tier sizes before and after.
5. **Cost.** Report how many tuning `yes` tables leave tier A. If tier A falls by more than 25%, stop and report before you go on.

## Part 3 — Stable series ids

- A series id is a short text key, not a sorted number. It must stay the same when enrich runs again, and when a new period file joins the series.
- Proposal: the first 10 hex characters of a SHA-1 of the organization slug and the grouping key of the series (the sheet key, the table index and the title words without the period words). You may choose another rule if it is stable. Say why.
- The view name is `s_<key>`. API paths take the key. Explorer URLs use `?id=<key>`.
- Tests: `test_series_id_stable_across_runs`, `test_series_id_stable_when_member_added`.
- Report how many v3 series keep their key on v4.

## Part 4 — Duplicates and repeated content

- For each series member, compute a hash of its data rows.
- **Same period and same content** (ANOFM 2025-08 is in two datasets): set `duplicate_of` on the newer member. The series view leaves it out. The file list in the explorer shows it as a duplicate.
- **Different period and same content** (ANOFM 2025-10 and 2025-11 have the same numbers): keep both, and set the issue `repeated_content` on the later member. The explorer shows a warning on the series page.
- Report the counts of both cases. The P13 quality analysis uses them.
- Test: `test_series_duplicate_and_repeated_content`.

## Part 5 — Series speed

- Write each series with 30 or more members to `DIR/series/s_<key>.parquet`, sorted by period, at enrich time.
- The API reads that file when it exists. Otherwise it keeps the lazy view.
- Measure the disk size, the extra enrich time, and the first rows call on the largest series (408 files; 6.8 s on v2). Target: under 1 s.
- Cache the Parquet features by file hash, so that a second enrich run is fast. Report both run times.

## Measure and report

- Parser v3 and v4 side by side, the 4 label sets, and the 4 lost files.
- Tier-A precision on the hold-out. Tier sizes on v3 and v4. The tuning `yes` tables that left tier A.
- Series: count, keys kept from v3, duplicates, repeated content, columns still text after a type conflict (ANOFM `numar_total_someri` must be BIGINT).
- Materialized size and the timings.
- All tests. Check the explorer in a browser if you have one; else say what you did not check.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`: a download writes there.
- Run your API on port 8011. Do not stop the owner's API on port 8010.
- Explorer rules of P11: `textContent` only, no inline script or style, no CDN, Romanian UI copy.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` before you edit them. Add one activity entry, and update the P12a follow-up lines that you close.
- Stop and ask if a step changes the spec, an ADR or a dependency.
- Write docs and the report in Simplified Technical English. Say what you measured and what you assumed.
