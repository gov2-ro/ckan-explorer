# Brief P12b — MCP tools v2 and the question set

Author: Opus, 2026-12-07. Builder: Sonnet. Design: `docs/specs/P12-mcp.md` (sections "MCP tools, version 2" and "Measure: a question set").

## Why

The MCP endpoint `/mcp` of `api.py` has four tools today: `search_tables`, `describe_table`, `query_rows` and `run_sql`. They work, but an assistant gets raw tables of every quality, has no series, sums totals rows with data rows, and gets no citation.
P12b replaces them with tools that serve tier A and series by default. It also writes a set of real questions with checked answers, so that each release can measure the share of right answers.

## Read first

- `docs/specs/P12-mcp.md`.
- The ins.gov2.ro MCP, which runs in public (project `tempo-ins-dump`, read only; copy ideas, not files):
  - `/Users/pax/devbox/gov2/tempo-ins-dump/app/services/public_mcp.py`: tool shapes, refusals with a recovery hint, limits, the licence sentence.
  - `/Users/pax/devbox/gov2/tempo-ins-dump/docs/plans/ask-and-public-mcp/at-04-initial-mcp-eval.md`: how that project measured its MCP with a question set.
- `build_mcp` in `api.py` (the current tools), and the `/v1/series` routes.

## Scope

You may change `api.py`, `tests/test_api.py`, the docs files, and add `tools/mcp-call.py`, `tools/grade-eval.py` and `eval/`.
Do not change `parse-tables.py` or `enrich-catalog.py`: another agent (P12a3) edits them now.
Data: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v4/` (read only). Run your API on port 8011.

## Part 1 — Tools

Replace the four tools. Nothing outside this repo uses them yet.

| Tool | Arguments | Answer |
|---|---|---|
| `find_data` | `query`, `organization`, `period`, `kind`, `include_unchecked=false`, `limit=10` | Cards: id (series key or table id), type (`series` or `table`), title, organization, period range, rows, columns, kind, the first 8 column names, short caveats. Series come before single tables that they contain. Tier A only, unless `include_unchecked` is true; then tier B comes too, with a caveat. |
| `describe` | `id` | Columns: name, type, source header text, number format, share of empty cells, 3 example values. 5 sample rows without totals rows. For a series: periods with gaps, duplicates and `repeated_content`. Kind, tier, confidence, caveats, source, citation. |
| `column_values` | `id`, `column`, `q`, `limit=50` | Distinct values with counts, so that the assistant filters on exact values. |
| `query` | `id`, `filters` (column, op, value), `period_from`, `period_to`, `group_by`, `aggregates` (fn, column), `sort`, `limit=50`, `totals="exclude"` | Columns, rows (200 or fewer), the row count, a truncated flag, the filters as applied, caveats, source, citation. Ops: `eq ne contains gt ge lt le in`. Functions: `count sum avg min max`. |
| `run_sql` | `sql` | The current locked SQL. The description says that raw SQL includes totals rows (`where not _total`) and names the views `t_*` and `s_*`. |

Rules:
- **Refusals.** Refuse `sum` or `avg` on a text column or an `ambiguous_number` column. Refuse an unknown id, column or op. Each refusal has a code, a reason and a recovery hint (for example "call describe for the column names").
- **Totals rows.** They stay out by default in `query` and in the sample rows. Say so in the answer.
- **Citation.** Each data answer has a source block (dataset and file URLs, organization, licence) and one sentence:
  - RO: `Sursa: data.gov.ro, <organizație>, „<titlul setului de date>”, <URL fișier>. Licență: <licență>.`
  - EN: the same in English.
  - A series cites its datasets, up to 5, and the count.
  - Argument `lang` (`ro`, the default, or `en`) on every tool.
- **Size.** An answer is 20 KB of JSON or less. Cut the rows and set the truncated flag.
- **Server instructions.** Rewrite them: the order find_data → describe → column_values → query; tier A by default; how to cite; what a refusal means. Keep them under 1,500 characters.
- **Tests:**
  - `test_mcp_find_data_series_first`;
  - `test_mcp_find_data_hides_tier_b`;
  - `test_mcp_query_excludes_totals`;
  - `test_mcp_query_group_by_sum`;
  - `test_mcp_query_refuses_sum_on_text`;
  - `test_mcp_describe_series_periods`;
  - `test_mcp_answer_has_citation`;
  - `test_mcp_answer_size_cap`.

## Part 2 — Question set and harness

1. **`tools/mcp-call.py`.** A small CLI client that uses the `mcp` SDK over streamable HTTP. Usage: `mcp-call.py [--url URL] TOOL 'JSON_ARGS'`, or `mcp-call.py --list`. It prints the tool answer as JSON. The default URL is `http://127.0.0.1:8011/mcp`.
2. **`eval/questions.json`.** 40 questions. Write each one as a person would ask it, in Romanian (30) or English (10). Each entry has:
   - `id`, `lang`, `question`, `category`;
   - `expected`: a value, a list or a small table, with the unit and a tolerance;
   - `ground_truth_sql`: run directly on the Parquet with DuckDB, not through the tools;
   - `source`: the table id or series key;
   - `checked_in_file`: true when you compared the answer with the source file;
   - `expect_refusal`: true when the right answer is "no data" or a refusal.
3. **Categories:**

   | Category | Questions |
   |---|---|
   | One value from one table | 8 |
   | Filtered list | 6 |
   | Group by with a sum or a count, totals rows out | 8 |
   | Over time, from a series | 8 |
   | Top N | 4 |
   | Must refuse or say "no data" | 6 |

   Must-refuse examples: data not on data.gov.ro, a tier-C table only, a sum over an `ambiguous_number` column.
4. **Spread.** Use 15 organizations or more. No organization has more than 4 questions. Include the ANOFM series, the schools list (`280d52b6`), the procurement table (`34251237`), and one table that holds a totals row.
5. **Check in the file.** Compare 12 answers or more with the source file, in the mirror: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/<resource_id>/`.
6. **`tools/grade-eval.py`.** It reads `eval/questions.json` and an answers file. The answers file is a JSON list of `id`, `answer`, `refused` and `cited`. The script gives each question a score: `right`, `partly`, `wrong` or `refused` (right when a refusal is expected). It prints the share for each category and in total. Numbers compare within the tolerance.
7. **Do not run the questions through an assistant.** Opus starts fresh agents for that after your report, because you know the answers.

## Measure and report

- The tool list and the instructions text; one example answer for each tool.
- Timings: `find_data`, `describe` on a table and on the largest series, and `query` with a group by on the largest series.
- The question set: the count by category, by language and by organization; how many you checked in the file.
- A dry run of `grade-eval.py` with a hand-made answers file (some right, some wrong).
- All tests. Say what you measured and what you assumed.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`: a download writes there.
- Do not stop the owner's API on port 8010.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` right before you edit them; another agent edits them too. Add one activity entry, and insert only your own lines.
- Stop and ask if a step changes the spec, an ADR or a dependency.
- Write docs and the report in Simplified Technical English. The question texts are in Romanian or English, as a user would write them.
