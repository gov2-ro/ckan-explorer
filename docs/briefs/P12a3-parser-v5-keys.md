# Brief P12a3 — Parser v5, series keys that survive wave 2, repeated content

Author: Opus, 2026-12-07. Builder: Sonnet. Design: `docs/specs/P12-mcp.md`.
Inputs: the P12a2 entry and the Opus review above it in `docs/ACTIVITY.md`; the P12 block of `docs/BACKLOG.md`.

## Why

- Tier A is at 81% `yes` (strict labels) on the P12a2 hold-out; the target is 90%. The failures left are parser failures: subtotal rows that `_total` misses, amounts read as text, and category columns that are not filled down.
- The series key hashes the title words that all members share and the sheet name of the oldest member. Wave 2 adds older files to existing series, so both inputs can change, and the key with them. Keys must be stable before the first public deploy.
- `repeated_content` marks 2,750 members, because a member is compared with every earlier period. The quality analysis (P13) needs a count that means "the publisher posted the previous file again".

## Scope

You may change `parse-tables.py`, `enrich-catalog.py`, their tests, and the docs files. Do not change `api.py` or `explorer/`: another agent (P12b) edits them now.
Output folder: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v5/`. Read v4 for comparison; do not change it.

## Part 1 — Parser v5 (`PARSER_VERSION = 5`)

1. **Subtotal rows.** A row whose first text cell starts with the word `total` (`TOTAL CHELTUIELI`, `Total județ`) is a totals row. Case, diacritics and punctuation do not count. A word that only contains `total` (`totalizator`) does not count.
   - Report the `_total` rows and tables in v4 and v5. Check 20 new marks by eye.
   - Test: `test_subtotal_row_starting_with_total`.
2. **Amounts read as text.** P12a2 moved 553 tier-A tables to tier B for a text column of amounts. Sample 20 of them, find the common patterns, and fix the number reader for them.
   - Expected patterns: a no-break space or a space as the thousands separator, `-` or `—` for an empty cell, and a unit after the number (`lei`, `%`).
   - A column of dashes only is empty, not text.
   - Report the count before and after. Test: `test_number_patterns_space_dash_unit`.
3. **Category column without merged cells.** P12a2 moved 845 tables to tier B for a leading text column under 40% filled. Many are categories written once, with blank cells under them, and no merge in the file.
   - Rule: fill down the first or second column when all of these are true:
     - the column is text;
     - it has 50 distinct values or fewer;
     - each value is followed by blank cells;
     - the rows with a blank cell have data in other columns.
   - Mark the fill with the issue `implicit_fill_down`. Do not fill a totals row.
   - Label 20 filled tables by eye before you accept the rule. Report how many of the 845 the rule fixes.
   - Test: `test_implicit_fill_down_category_column`.
4. Run the full wave-1 parse into v5. Report v4 and v5 side by side, with the measures of the P12a2 report and the 4 label sets.

## Part 2 — Series keys that survive new members

- `enrich-catalog.py` writes `series-keys.csv` into the output folder: one row for each key and member table id.
- New flag: `--keys-from FILE`. It reads the `series-keys.csv` of an earlier run. A new series takes the old key with the most shared members, when they share 50% or more of the old members. Each old key goes to one series only; on a tie, the older key wins. A series with no match gets the hash key of P12a2.
- Run on v5 with `--keys-from` the v4 file. Report how many v4 keys survive, and why each lost key is lost.
- Tests: `test_series_key_kept_when_older_member_added`, `test_series_key_kept_when_title_word_changes`, `test_series_key_new_when_no_overlap`.

## Part 3 — Repeated content

- Set `repeated_content` only when a member has the same data rows as the member of the period just before it in the same series.
- Keep the count of "same rows as any earlier period" in the report, for P13. Do not store it.
- Report both counts on v5. The ANOFM case (2025-11 repeats 2025-10) must still be marked.
- Update `test_series_duplicate_and_repeated_content`.

## Part 4 — Tier-A precision (target: 90% `yes` on a fresh hold-out)

- Use the strict labels of P12a2: `yes` = header and every column right; `partly` = usable with one defect; `no` = unusable.
- Hold-out first: draw 50 tier-A tables from the v5 enrich output, seed 17. Label them before any rule change, and save them as `data/data.gov.ro/spike-p10a/labels-tierA-holdout-v5.csv`. Measure on them once, at the end.
- Tune on the P12a2 sets (104 tuning rows plus the 50 seed-13 rows). Report the tier sizes and the tuning `yes` tables that leave tier A.
- If tier A falls by more than 15% from v4 (8,008), stop and report before you go on.

## Measure and report

- Parser v4 and v5 side by side; the 4 label sets; `_total` rows; text amount columns; `implicit_fill_down` tables.
- Tier sizes on v4 and v5; precision on the v5 hold-out; the tuning `yes` tables that left tier A.
- Series: count, v4 keys kept, `repeated_content` (previous period and any period), duplicates.
- All tests. Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`: a download writes there.
- Do not run an API. Ports 8010 and 8011 are in use.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` right before you edit them; another agent edits them too. Add one activity entry, and insert only your own lines.
- Stop and ask if a step changes the spec, an ADR or a dependency.
- Write docs and the report in Simplified Technical English.
