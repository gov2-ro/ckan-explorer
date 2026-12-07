# Brief P12b3 — MCP fixes from the second question run

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P12-mcp.md`.
Inputs: the Opus review entry "Second blind question run" in `docs/ACTIVITY.md`; the run in `eval/runs/2026-12-08-v5-sonnet/` (answers and grade).

## Why

The second blind run (six Sonnet agents, 60 questions, v5) gave 55 of 60 by the grader and 56 of 60 by hand. It made 261 tool calls (median 4, maximum 19) and no `run_sql` calls.
The answers are mostly right. The friction notes show where the agents lose time or nearly go wrong:

| Gap | Seen in | Effect |
|---|---|---|
| In a long-format table, a category value "Total …" is a totals row (v5), and `query` and `column_values` hide it with no hint | q06 (19 calls), the `column_values` "bug" of set F | An empty answer that looks like "no data" |
| `match` is `good` when one query word is in a column name | q35, q36, q52, q54, q56, q60 | Unrelated cards look relevant; the agent must judge from the titles |
| An organization acronym does not match (`ANPIS`, `ISC`, `ANL`, `ADR`) | set C | An empty search |
| A series of many separate files has no filter for one file | q11 (AFCN, 79 files) | The agent reads the member list in `describe`, then queries a table id |
| Answers are long: `find_data` about 30 KB, `describe` with no short form | sets B, E | Context cost for each call |
| 120 calls per minute for each client address; six agents share one address in a test | sets A, B, D, F | Refusals that one agent first read as an empty result |

## Scope

You may change `api.py`, `tests/test_api.py`, `tools/` and the docs files.
Do not change `parse-tables.py` or `enrich-catalog.py`: Opus runs the wave-2 parse and enrich with them now. If a fix needs them, describe it in your report.
Data: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v5/` (read only). Run your API on port 8011.

## Fixes

1. **Hidden totals rows.**
   - When a `query` with `totals="exclude"` returns 0 rows, run it again with the totals rows. If that finds rows, say so in a caveat with the count and the hint `totals="include"`.
   - When `column_values` leaves out values that occur only in totals rows, list them apart (`values_in_totals_rows`, up to 20) and say so.
   - Test: `test_mcp_hint_when_only_totals_rows_match`.
2. **Match quality.** Measure the share of the content words of the query (without stop words such as `de`, `din`, `in`, `the`, `of`) found in the title, the context or the organization of the best card.
   - `good`: 60% or more of the content words.
   - `weak`: some, but under 60%.
   - `none`: no content word.
   - Add `words_found` and `words_missing` to the answer.
   - Test: `test_mcp_match_needs_most_content_words`. Use "rata inflatiei 2025" and "salariul mediu net judete" as cases that must not be `good`.
3. **Organization acronyms.** Build an alias for each organization from the initials of its name (`Agenția Națională pentru Plăți și Inspecție Socială` → `ANPIS`) and from the name in brackets when the name has one. `organization=` and the query words match the aliases.
   - Test: `test_mcp_organization_acronym`.
4. **One file of a series.**
   - `find_data` cards of a series list up to 3 member files whose file name or context matches the query words (`matching_files`, with the table id and the period).
   - `query` takes `file` (a table id of a member) to query one member through the series columns.
   - Test: `test_mcp_series_matching_files`.
5. **Answer size.**
   - `find_data` cuts each card to the fields that the agent needs to choose: id, type, title, subtitle, organization, period, rows, match, tier, and 5 column names. A card is 1.5 KB or less.
   - `describe` takes `detail="columns"` (names, types, units only) or `detail="full"` (the default).
   - Report the sizes before and after for the 6 example calls of the P12b report.
6. **Rate limit in tests.** Add the option `--rate-limit N` (calls per minute for each client; default 120). The answer of a rate-limit refusal says how many seconds to wait.

## Measure and report

- For each fix: one example answer before and after.
- `match` on the 16 must-refuse questions and on the 44 answerable questions of `eval/questions.json`. Run `find_data` with the question text, and count `good`, `weak` and `none` in each group. Run no assistant.
- The answer sizes.
- All tests. Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`, and do not write to the parsed folders.
- Do not stop the owner's API on port 8010.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` right before you edit them. Add one activity entry, and insert only your own lines.
- Stop and ask if a step changes the spec, an ADR or a dependency.
- Write docs and the report in Simplified Technical English.
