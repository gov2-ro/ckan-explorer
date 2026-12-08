# Brief P12b4 — MCP round 4: search on wave 2, filters, registers

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P12-mcp.md`.
Inputs: `eval/runs/2026-12-08-w2-run4-sonnet/` (answers, grade and hand review), the friction notes of runs 3 and 4, `docs/BACKLOG.md` (P12 lines).
Start after P12c1 is accepted: both change `api.py`. Build on the P12c1 code (views on first use, rate limits).

## Why

Run 4 (six blind Sonnet agents, 60 questions, wave 2) gave 56 of 60 by the grader and 57 of 60 by hand. Run 3 on wave 1 gave 60 of 60 by hand.
Wave 2 tripled the tables (16,530 to 55,446). Two answers were lost to search, not to the data:

| Question | What happened |
|---|---|
| q22 (procurement, Cluj, "licitație deschisă", Q2 2024) | Many "Programul anual al achizițiilor publice" series fill the first cards. The ADR series is not in the first 5. The query words `licitatie`, `deschisa` are cell values; `valoare_estimata` is a column name. |
| q06 (INSPIRE, "Total excluding LULUCF", WEM, 2021) | Many "Climă INSPIRE" tables have the same title. `Total excluding LULUCF` and `WEM` are cell values. |

Cause: `find_data` gives each matched word the same weight (title 2; column, file or context 1). A common word ("achizitii", "publice") counts as much as a rare one ("lulucf"). Cell values are not searched.

The friction notes of runs 3 and 4 name more gaps:

| Gap | Seen in | Effect |
|---|---|---|
| A text filter is exact: `eq "CLUJ"` gives 0 rows where the table holds `Cluj` | q05 | A silent 0 |
| A register (a full list at each date: experts, notaries, labs) is a series; a query counts all files | q13, q20, q44 | Counts doubled; the agent must find `period_from` |
| A month period (`2024-05`) does not match a quarter member (`2024-Q2`) | q22 | An empty search |
| No `count_distinct`; no filter on an aggregate | q14, q13 | `run_sql`, or rows counted as persons |
| Cards with one title differ only in the subtitle | q25, q16, ANL, notaries | Extra `describe` calls; the wrong series first |
| "Not on data.gov.ro" looks like "not found by the words" | 6 agents of runs 3 and 4 | Many calls before a refusal |
| The grader does not match English labels (`female`) to the values (`Feminin`) | q42 | A right answer graded wrong |

## Scope

You may change `api.py`, `tests/test_api.py`, `tools/`, `tools/grade-eval.py`, `tools/build-bundle.py` (for the new index file only), and the docs files (`docs/specs/P12-mcp.md`: a section "Additions of P12b4").
Do not change `parse-tables.py`, `enrich-catalog.py`, `mirror-files.py` or `eval/questions.json`.
Data: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2/` (read only), except the new index file of fix 1, which you write there. Run your API on port 8014.

## Fixes

1. **Search with word weights and cell values.**
   - New tool `tools/build-value-index.py --parsed DIR`. It writes `valhay.duckdb` into the parsed folder: for each table of tier A or B, the distinct values of each text column with 50 distinct values or fewer, folded (lower case, no diacritics), as one text per table. Report the build time and the size.
   - `api.py` attaches `valhay.duckdb` when it exists, and searches it like the column text (weight 1).
   - Weight each query word by its rarity: an inverse document frequency over the search texts of all tables and series. A word in fewer cards weighs more. Keep the title bonus.
   - Acceptance: with the API on w2, these queries put the right card in the first 5:
     - `{"query":"proceduri achizitii licitatie deschisa valoare estimata judet","period":"2024"}` → the ADR series "Achiziții publice" (or the table `34251237-79c6-4af0-bfdf-a8bf30eae62a/0/0`).
     - `{"query":"licitatie deschisa judet Cluj valoare estimata","period":"2024-05","include_unchecked":true}` → the same.
     - `{"query":"Total excluding LULUCF","include_unchecked":true}` → the table `ca09f38a-5684-4acb-b3a8-e6961c97e5c0/0/0` or its series.
     - `{"query":"emisii CO2 INSPIRE WEM","organization":"Ministerul Mediului"}` → the same.
   - Run the question text of the 46 answerable questions of `eval/questions.json` through `find_data`. Report how many have the source id (or its series) in the first 3 and in the first 5 cards, before and after.
2. **A clearer "not covered" signal.** `match` counts a word as found when it is in the title, the context, the organization, a column name or a cell value of the card. When no card has the rarest content word of the query, add `coverage: "absent"` and a hint that says the topic may not be on data.gov.ro. Report `coverage` on the 14 must-refuse and the 46 answerable questions (question text only).
3. **Folded text filters.** `eq`, `in` and `contains` on a text column compare folded values (lower case, no diacritics, `ş`=`ș`, `ţ`=`ț`). The answer lists the raw values that matched. Test: `test_mcp_text_filter_is_folded`.
4. **Registers.** A series is a register when consecutive files share 50% or more of their rows (use the content comparison of P12b2). For a register:
   - `query` and `column_values` use the newest file when no period is given. A caveat says so and names the date.
   - The `describe` and card of the series say `register: true`.
   - Report the count of register series, and 10 examples with their titles.
   - Test: `test_mcp_register_uses_newest_file`.
5. **Month and quarter periods.** A `period` filter of `YYYY-MM` matches a member of `YYYY-Qn` that holds that month, and a `YYYY` member. Test: `test_mcp_month_matches_quarter`.
6. **Aggregates.** Add `count_distinct` to `query`. Add `having` (a list of filters on aggregate names, the same operators as `filters`). Tests: `test_mcp_count_distinct`, `test_mcp_having`.
7. **Cards with one title.** When two or more cards have the same title, each one gets `differs`: a short text with what is different (the file name, the period range, the first 3 column names that the others do not have). Test: `test_mcp_same_title_cards_differ`.
8. **Grader labels.** `tools/grade-eval.py` matches a label of an answer to a key label through a small map of synonyms (`female`/`feminin`, `male`/`masculin`, `urban`, `rural`). The q42 answer of run 4 must grade right. Do not change any key.

## Measure and report

- For each fix: one example answer before and after.
- The search table of fix 1 (first 3, first 5; before and after) and the coverage counts of fix 2.
- Startup time and peak RSS with `valhay.duckdb`.
- All tests. Say what you measured and what you assumed. Run no assistant agents.

## Rules

- Do not commit, tag or stage. No network requests outside 127.0.0.1.
- Do not write to the parsed folder, except `valhay.duckdb`. Do not write to the mirror.
- Run long commands in the foreground, or with `run_in_background` and wait for the notification. Do not write sleep or poll loops. Stop each background process that you started before you report.
- Add an entry to `docs/ACTIVITY.md` (newest first, Done / Hard / Decided) and update the P12 lines of `docs/BACKLOG.md`.
