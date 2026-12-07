# Brief P12b2 — MCP fixes from the first question run, and question set v2

Author: Opus, 2026-12-08. Builder: Sonnet. Design: `docs/specs/P12-mcp.md`.
Inputs: the P12b entry and the Opus review above it in `docs/ACTIVITY.md`; the run in `eval/runs/2026-12-08-v4-sonnet/` (answers, grade).

## Why

Four blind Sonnet agents answered the 40 questions with the MCP tools only: 37 of 40 right (92.5%), 226 tool calls, median 4 for each question, maximum 35.
The 3 failures and the agents' friction notes point at the same gaps:

| Gap | Seen in | Effect |
|---|---|---|
| The test client hides the server instructions | all 4 agents | q37: the tool refused a sum on text amounts; the agent then summed by hand with `run_sql`, which the instructions forbid |
| Several series or tables with the same title | Şomajul înregistrat (3 series), Mesaje RO-ALERT (4), Achiziții publice, the INSPIRE climate tables | The agents had to `describe` each one and guess |
| Two files with the same period in a series | q22, Achiziții publice | The sum counts rows twice: 1,926,950,093 against 1,917,158,107 |
| The session, area or month is only in the title rows or the URL | q11 (AFCN, 24 `describe` calls), q39 (VMI months) | 35 calls for one question |
| `find_data` searches titles only, and gives no "no match" signal | q38 (the file name "PATURI IN SPITALE"), q35, q40 | A miss looks the same as data that is not there |
| No unit | the ETS emissions | The agents wrote "the unit is not stated" |

The question set has a bias: its builder chose questions that the data can answer. Question set v2 adds questions from a different author.

## Scope

You may change `api.py`, `tests/test_api.py`, `tools/`, `eval/` and the docs files.
Do not change `parse-tables.py` or `enrich-catalog.py`: P12a3 changes them now. If a fix needs them, describe the change in your report.
Data: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v4/` (read only); P12a3 writes v5. Run your API on port 8011.

## Part 1 — Fixes

1. **Client.** `tools/mcp-call.py --list` prints the server instructions first, then the tools.
2. **Same title.** Each card of `find_data` gets a `subtitle`: what makes it different from the cards with the same title.
   - Use the sheet name, the title rows above the header, and the columns that the others do not have.
   - Cards with the same title get `same_title_as` with the other ids.
   - Test: `test_mcp_same_title_cards_have_subtitles`.
3. **Same period, two files.** Measure the series members with `duplicate_period` by cause. Then set a default for each cause.
   - Causes:
     - (a) several tables of one file;
     - (b) several files with the same period and overlapping rows;
     - (c) several files with the same period and separate rows.
   - Find out from the source files what the q22 files are. Do not assume. The q15 key may count the same files; check it too.
   - For cause (b), `query` uses one file for each period by default (the newest) and says how many files it left out. The argument `members="all"` keeps all files.
   - Fix the keys of q15 and q22 if the files show that a key is wrong. Write why in the question's `note`.
   - Test: `test_mcp_query_one_file_per_period`.
4. **Context.** Cards and `describe` get a `context` field.
   - It holds the title rows above the header, the file name and the resource description, cut to 300 characters.
   - `find_data` searches the file names, the resource descriptions and the dataset descriptions too. A title match still ranks first.
   - Test: `test_mcp_find_data_matches_file_name`.
5. **Match quality.** `find_data` returns `match`: `good`, `weak` or `none`.
   - `weak`: no query word is in a title or a column name.
   - With `weak` or `none`, a note says in the answer language that the data may not be on data.gov.ro.
   - Test: `test_mcp_find_data_no_match_signal`.
6. **Units.** `describe` gives a `unit` for a column when the header text or the dataset description names one (lei, %, tone, kt, mii, persoane, euro). Else the unit is null, with the caveat "unitatea nu este dată în sursă" or "the source gives no unit".
7. **Hints in the answer language.** Refusal hints follow `lang`, like the reasons.

## Part 2 — Question set v2

1. **Do not read** `eval/questions.json`, the answers in `eval/runs/`, or the tier lists before you write the new questions.
2. **Start from the catalog**, as a user would: read only the dataset titles and the organization names in `data/data.gov.ro/datasets.jsonl`. Write 20 questions that a journalist, a civil servant or a student could ask.
   - 10 must be answerable from tier A.
   - 10 must look plausible but have no safe answer: not on the portal, only tier B or C, or a column with unsafe numbers.
3. **Then find the answers** with SQL on the Parquet, and check 10 or more in the source files.
4. Add them to `eval/questions.json` as `q41` to `q60`, with `"set": "v2"`. Mark the first 40 `"set": "v1"`.
5. `tools/grade-eval.py` reports each set apart and the total.

## Measure and report

- For each fix: what changed, with one example answer.
- The `duplicate_period` causes with counts, the files of q22 and q15, and the key changes.
- The timings of P12b again: `find_data`, `describe`, and `query` on the largest series.
- Question set v2: questions by category, language and organization; how many are checked in the file.
- All tests. Say what you measured and what you assumed.
- Do not run the questions through an assistant. Opus does that after your report, on v5 if it is ready.

## Rules

- Do not commit, tag or stage. No network requests.
- Do not read `data.gov.ro-mirror-staging/`: a download writes there.
- Do not stop the owner's API on port 8010.
- Re-read `docs/ACTIVITY.md` and `docs/BACKLOG.md` right before you edit them; P12a3 edits them too. Add one activity entry, and insert only your own lines.
- Stop and ask if a step changes the spec, an ADR or a dependency.
- Write docs and the report in Simplified Technical English. Question texts are in Romanian or English, as a user would write them.
