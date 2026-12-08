# Activity

## 2026-12-08 — The data.gov.ro data API moved to its own repo (Opus)

**Done**
- The owner asked for an own repo for the data (2026-12-08). `git filter-repo` copied the data.gov.ro files with their history to `gov2-ro/data.gov.ro` (`~/xdev/g2/data.gov.ro`): the pipeline, `api.py`, `explorer/`, `eval/`, `deploy/`, `tools/`, the specs and briefs P10 to P13, the quality reports and their tests.
- This repo removed those files (the history keeps them). It keeps the portal statistics (P1 to P7) and the shared `fetch-datasets.py` and `fetch-fields.py` (P8), with `tests/test_fetch_fields.py`.
- The backlog items P10 to P14 and P9b, and two data.gov.ro defects, moved too.

**Decided**
- `fetch-fields.py` stays here as well: `browse.py` and `report.py` read `fields.jsonl` for the dataset browser. Cost of one copy only: the statistics site loses the column names.

## 2026-12-08 — Refresh to wave 3, search stem fix, question run 5 (Opus)

**Done**
- **First full refresh with `tools/refresh.py`** (w2 → w3, `--fetch --mirror`): 11 steps in 35.6 min. Catalog 5,277 datasets (235.8 s); 3 files to fetch (5.2 s); copy 219.4 s; parse 556.8 s (41 files: the 39 retried files and 2 changed files; 1 with no table); enrich 209.1 s; keys 175.9 s; value index 560.3 s; ground truth 1.8 s (0 of 60 questions changed); quality report 50.3 s; bundle 121.4 s.
- **Counts, w2 → w3:** tables 55,446 → 55,519; tier A 25,012; series 2,463 → 2,469; key columns 8,159 → 8,206; bundle 31,643 → 31,687 tables, 794.9 MB.
- **The lost-letter county rule** adds 904 key values in 133 tables (`BOTO?ANI`, `IA?I`, `C?L?RA?I`, `CARA?-SEVERIN`, ...).
- **Search stem fix (v0.45.1).** A stem keeps 5 letters or more. Before, `someri` became `some` and found "Someș" (a water company; communes in the PNRR payments). Keyword search "someri Dolj" and "someri judet": the unemployment series from not found to rank 1. Question texts (46): first 3 from 33 to 34, first 5 from 37 to 38.
- **Question run 5** (six blind Sonnet agents, w3, code a035abd, `--rate-limit 900`): 57 of 60 by the grader, 58 of 60 by hand (run 4: 57). q06 and q22 are found now; q16 gives the full 267,542. Tool calls: mean 3.83, median 3, maximum 12 (run 4: 4.03, 3, 11). Files: `eval/runs/2026-12-08-w3-run5-sonnet/`.

**Hard**
- **Step 8 of the first refresh failed:** `build-value-index.py` imports `api.py`, and the parser environment had no API packages. The preflight now checks `fastapi` and `mcp`; the README says that `--python` needs both package sets.
- **q37 ground truth by hand:** a first Opus conversion gave 132.05 million lei, because the column mixes `23.655.798,64` and `1234.56`. With both formats: 68,763,986.19 lei, equal to the agent's answer.
- `coverage: absent` now comes for 13 of 46 answerable question texts (was 12). The rarest word is a common verb or preposition (`primit`, `dintre`), which the 4-letter stem matched by chance. Agents search with keywords; the backlog has the fix.

**Decided**
- **q56 is answerable now (key change).** The MF table is tier B layout but reads right: 666,608.5 million lei, 47.28% of GDP; tolerance 1% for later revisions. Cost of keeping the refusal: the grade punishes a right answer.
- **q37 is right by hand** (the key allows a sum after a check). The grader still marks it wrong; the key stays a refusal, because a sum without the check is wrong.
- **Run 5 on the full w3 folder, not the bundle,** so that it compares with run 4. The bundle lacks tier B tables (q06, q56 use them).

## 2026-12-08 — P12d: one refresh command (Sonnet), and Opus reviews of P10e2 and P12d

**Done**
- **P10e2 accepted** (Opus review). 75 of 75 API tests pass (run again by Opus). The key filter is `column IN (?, ...)` with bound parameters and a quoted column name. The measures match the ground truth for q01, q23, q31 and q36.
- **The q16 gap is closed in `link-keys.py` (Opus).** The ANOFM file of 2026-02 writes `CARA?-SEVERIN`, so `county="CS"` missed 3,711 people (263,831 instead of 267,542). Now a `?` or U+FFFD stands for one letter, and the value resolves when exactly one county name fits. Too few known letters (fewer than 3) give no code. Tests: `CARA?-SEVERIN`, `BIHO?`, `C?`, `??`. The fix takes effect at the next `link-keys.py` run.
- **P12d (Sonnet): `tools/refresh.py`** runs 11 steps (preflight, fetch, mirror, copy, parse, enrich, link-keys, value index, ground truth, quality report, bundle). Each step writes its own log; `refresh.json` keeps the command, the exit code, the time and the counts; `--from-step` starts again after a failure. **`tools/check-ground-truth.py`** compares the SQL of `eval/questions.json` on two folders. 4 tests pass. A README section is added.
- **First real run (w2 → w3, `--fetch --mirror --max-requests 300`):** preflight 0.3 s; fetch 235.8 s (5,277 datasets, the same count as the catalog of 2026-12-03); then a stop at the mirror step: 468 files to fetch > 300.
- **`mirror-files.py` (Opus):** a file whose last attempt failed (too_large, error, http_error) and whose catalog size and date did not change is skipped. `--retry-failed` asks again for such files. `--dry-run` now prints `to fetch`. On the new catalog: `to fetch: 3` (with `--retry-failed`: 468). New test: `test_failed_is_skipped_unless_retry_failed`.

**Hard**
- The 468 files were 322 too large, 138 network errors, 5 HTTP errors, 2 changed and 1 new. So the catalog changed by 3 files in 5 days, and the mirror asked again for 465 known failures at each run.

**Decided**
- **Skip known failures by default (Opus), not a higher cap.** Rationale: a weekly refresh must not send about 470 requests that fail again to a slow public server. Cost: a file that failed for a short network fault waits for a `--retry-failed` run; the backlog has a monthly retry.
- **refresh.py counts the files to fetch itself** (Sonnet), because the dry run printed only the selected files. The dry run now prints both.
- **County names in the API resolve from the raw values in `key_values`** (Sonnet), not from `judete.csv`, because the bundle has no reference files. Cost: a name that no table writes does not resolve; a 2-letter code always resolves.

## 2026-12-08 — P10e2: key columns in the API and the MCP (Sonnet; Opus reviews)

**Done**
- `api.py` attaches `keys.duckdb` read only (`Api._attach_keys`). Without it: `keys_unavailable` refusals, `/v1/health` `keys: false`, the rest as before.
- `describe` (both details): `key`, `resolved_share`, and for a county column `county_codes`. `find_data`: `county`, `cui`. `query`: `county`, `cui`, `siruta`, `key_column`; raw values from `key_values`, cast to the column type; in a series each file uses its own source column (mapped to the canonical name by `series_columns`) and its own raw values, grouped by equal value sets. `column_values`: `code` for each value of a key column.
- REST `GET /v1/keys/county/{code}` and `/v1/keys/cui/{cui}` (items, tier filter, paging, names of tax IDs with the `institutii-publice` sentence). `tools/build-bundle.py` copies a filtered `keys.duckdb`. Spec section "Additions of P10e2" in `docs/specs/P12-mcp.md`.
- Tests: 75 of 75 (`tests/test_api.py`; 9 new: describe, find_data, raw values and the DOUBLE and BIGINT casts, series, two columns, column_values, REST keys, no keys file, bundle).

**Measured** (w2, `--rate-limit 900`, port 8014)
- Questions: q01 (Dolj, 2026-02) 20,368 = ground truth. q23 (Cluj, 2025-01 to 06) 1.45 1.48 1.46 1.41 1.42 1.40 = ground truth. q36 (table 8bc45902, DJ) 19,758 = ground truth. q31: top 5 of 42 calls with `county=` is DJ 20,368, SV 13,334, GL 10,733, VS 9,891, AG 9,792 = ground truth. q16: the sum of the 42 calls is **263,831, not 267,542**.
- `GET /v1/keys/county/CJ`: 1,589 tables, 287 series (2,949 files in series), 1,876 items; 0.21 s cold, 0.08 s warm. `GET /v1/keys/cui/4221306` (Ministerul Finantelor): 22 tables, 19 series, name and county from `cui_names`, 0.023 s.
- Startup 2.1 to 2.35 s ("ready in", two starts; before P12b4 notes: 1.3 to 2.3 s). The attach costs nothing; the county map is read on first use (0.8 s for the 2.2 M rows, once). Peak RSS 649 MB after about 120 calls (peak footprint 283 MB).

**Hard**
- **q16 differs by 3,711, exactly the row `CARA?-SEVERIN` (Caras-Severin) of the ANOFM file of 2026-02.** The source file has a damaged `?`; `link-keys.py` resolves no code for it (the column shows `resolved_share` 0.966; `column_values` shows `code: null`). The filter cannot find it. I did not change `link-keys.py` (outside the brief). `query` now warns in a caveat when the key column resolves under 99.5% of its values. Backlog P10e2b.
- The tests could not edit `enrich.duckdb` after `make_enrich` with the value index: the build keeps the file attached in the process. The new table of the fixture goes into `make_enrich` instead.
- The MCP instructions text has a test bound of 1,500 characters; a new sentence broke it, so the key arguments are in the tool docstrings only.

**Decided**
- **County names are resolved from `key_values`, not from `judete.csv`.** Rationale: the bundle has no reference file, and the names that the tables write are the names a user types. Cost: a name that no table writes does not resolve (a code always does).
- **A key filter is `column IN (raw values)`, exact, not folded.** The raw values are the values in the files, so an exact match is right and uses no function on the column. Cost: none seen.
- **A series member without the key column gives no rows** (and a caveat says how many files). The other choice (keep all its rows) would return rows that do not match the county.
- **Two key columns of one kind refuse and ask for `key_column`** (brief). In a series the same rule holds for canonical columns.
- **REST `rows` is the table size, not the matching count.** An exact count would scan each parquet file (about 1,900 for Cluj). Backlog P10e2c.
- **Unknown county in REST: 404; bad tax ID: 400.**

## 2026-12-08 — Opus review of P12b4 (MCP round 4)

**Done**
- **Accepted after one review round.** 66 of 66 API tests and 4 of 4 key tests pass (run again by Opus). No process of the builder is left.
- **Review round 1 found three gaps; the builder fixed them:**
  - **False registers.** Of 10 random registers (first rule, 884), about 4 were time series of values: "Echilibrare bugete locale" 2007-2014 (4af5697ede, 9077eb3d38) and "Indicatori PNS" (726258a6e7, adbe86728c). The hash used only the label columns. New rule: dated periods (month or day), 3 files or more, common columns 60% or more and every common numeric column. Result: 279 registers; the 4 series are out; experts, notaries, PCTE, Interreg and PNRR payments stay.
  - **Year weight.** A year and a year range now weigh as a word (other numbers 0.25). Search on the 46 answerable question texts: first 3: 32 → 33; first 5: 35 → 37. q33 (an English question on a Romanian title) is still lost; it needs translation.
  - **Catalog memory.** `--catalog-memory-limit` (512MB) on the main connection, also in the unit. RSS 781 MB after 21 mixed calls, with both limits (unit `MemoryMax=1500M`).

**Hard**
- **Register precision is about 75% to 85%.** In the builder's sample of 20 (new rule): about 15 right, 2 wrong (Jandarmerie statistics 7f43e07aab; a 3-row signature block 0c298b93bf), 3 doubtful. A wrong register reads only the newest file when no period is given; the caveat names the period and the file, and says how to read all files (`members="all"`). Opus accepts this because the caveat makes the choice visible; the next question run measures the effect.
- The search proxy (question text, not agent queries) moves little. The acceptance queries move a lot: the q22 series from rank 15 to 2; the q06 table to rank 3 with `include_unchecked`.

**Decided**
- **Index limit 100 distinct values (the brief said 50).** The q06 key column `category` has 67 values. Cost: 33 MB instead of 19 MB.
- **A register reads the newest file by default, with a caveat**, rather than a hint only. Rationale: registers answered by hand in runs 3 and 4 doubled counts (q13). Cost of a hint only: one more call for each register question, and agents that miss the hint.

## 2026-12-08 — P12b4: MCP round 4 (Sonnet; Opus reviews)

**Review fixes (Opus, same day)**
- **Registers, new rule.** A pair of consecutive files counts when both have a month or day period, the columns with values in both files are 60% or more of the smaller file's columns and hold every numeric column of both, and the rows overlap by 50% or more on those columns (row-number columns left out). A series is a register when 60% or more of its pairs count and it has 3 files or more. Result: **279 registers of 1,483 series checked** (first rule: 884 of 2,359; second: 693). Index build 564 s (values 207 s, registers 357 s; slower because other work ran at the same time).
- Acceptance: not registers: 4af5697ede, 9077eb3d38 (1 pair only), 726258a6e7, adbe86728c. Registers: experts cd5617d350, notaries fb2d2305c8 and f36c12fac7, PCTE 2401f4b566, Interreg 2bf8bb66ad, Plati PNRR 588f651613, Plati PNDL 5a6b02af17 and 8248ec47d7.
- **Where my rule differs from the review text.** Only the "common columns" rule did not exclude the 4 series: 726258a6e7 and adbe86728c have the same column names in every file (the series view aligns them) and mostly zero rows, so their rows overlap 100%. The period rule does: a year, quarter or half year is a reporting period, not a list at a date (all 4 have such periods). I tested "the number of rows must change" and "compare rows with a non-zero value" first; both also removed PCTE and Interreg, so I dropped them. `Plati PNDL` 682b72798f and 4ffcd7301a (payment lists of each period, different rows in each file) are not registers.
- **Sample of 20 registers** (seed 3, random.sample over the sorted list of 279), by the values of the first rows and the rows per file: 15 are lists in versions (Stadiu contracte / PCTE / Decizii de suspendare, 90 to 172 rows constant; Registrul National ONG 778 to 791; Plati PNRR 6,171 rows; PNDL lists that grow 98 to 139; Lista entitatilor publice). 2 are wrong: 7f43e07aab (Jandarmerie statistics of 2013-10, the values change) and 0c298b93bf (a 3-row signature block of a plan). 3 are doubtful: 5bbfe14964 (rows swing 13,661 / 2,388 / 14,036: two lists in one series), 6fa40508ff (36 rows, a date turns into a number) and dc9312cbc2 (PNDL I, 181 / 181 / 180 / 194 rows, likely versions). Right: about 15 of 20.
- **Years.** A year (19xx, 20xx) now has the full word weight; other numbers keep 0.25. Search table, first 3 / first 5 cards: **before 32 / 35, after 33 / 37**. Per question (rank before, after): q09 none 6, q32 none 5, q41 none 1, q44 5 1, q25 6 4, q17 6 5, q49 1 2, q15 1 2, q07 4 7, q22 none 9 (no gain in the first 5), q02 10 none, q47 10 none, q33 1 none. **q33 is not repaired by the year weight.** The target table has a Romanian title; the question is English. Its words `counties`, `school`, `network` match English-language Interreg tables, whose title and values hold all three (weights 6.4, 4.8, 4.1), while the target holds `rural`, `units` and the two years. Equal word weights (before) gave the target rank 1 by chance.
- **Memory.** `--catalog-memory-limit` (default 512MB) sets `memory_limit` of the main connection; the unit has `--memory-limit 700MB --catalog-memory-limit 512MB`. With both limits: startup 1.4 s ("ready in"), RSS 579 MB before the first call and 781 MB after 21 mixed calls (find_data x7, describe x4, query x6, column_values x2, run_sql x2, on series and tables of wave 2). Unit `MemoryMax` is 1500M. Peak was read as the RSS at the end of the calls (a lower bound).
- Tests: 66 of 66 (`test_mcp_year_keeps_full_weight`, `test_mcp_catalog_memory_limit` added).

**Done**
- **Fix 1, search.** `tools/build-value-index.py` writes `valhay.duckdb` into the parsed folder: 1,896,017 folded cell values of the text columns with 100 distinct values or fewer, for 39,413 tables of tier A or B. Wave 2: 33.3 MB; the build takes 189 s for the values (6 workers) plus 171 s for the register flags (360 s in all). `api.py` attaches the file and searches it as column text (weight 1). Each query word weighs `ln(1 + N/df)` (N = 13,718 cards; a number weighs one quarter); a repeated word counts once. Series text now also holds the full column names (before: the first ones of `signature`). With `include_unchecked`, tier B layout and text tables can be cards (before: data and lookup only).
- **Search table** (question text of the 46 answerable questions through `find_data`, tier A, 10 cards): source id or its series in the first 3 / first 5 cards: **before 32 / 35, after 33 / 36**. Better: q09 (none to 7), q32 (none to 7), q41 (none to 1), q44 (5 to 2), q25, q17, q49 (1 to 3). Worse: q07 (4 to 7), q02 (10 to none), q33 (1 to none), q47 (10 to none). No change for q06 (tier B, not shown without `include_unchecked`), q16, q22 (rank 9 in an earlier run, none in the last), q36.
- **Acceptance queries:** (1) the ADR series `c36a527029` (the series of the q22 table) at rank 2 (before: 15); (2) rank 2 (before: not in the first 30); (3) `ca09f38a/0/0` at rank 3 (before: not found); (4) with `include_unchecked`, `ca09f38a/0/0` at rank 2. **Without `include_unchecked` the query cannot give the table: it is tier B, kind `layout`, in no series.** The brief did not allow a change of tiers.
- **Fix 2, coverage.** `find_data` has `coverage` (`found` or `absent`) and, when absent, `coverage_note`. `match` counts a word in a column name or a cell value too. Measured on the question text: `absent` on 5 of 14 must-refuse and on 11 of 46 answerable questions. The signal is weak (see Hard).
- **Fix 3** folded text filters (`matched_values` lists the raw values; `CLUJ` finds `Cluj`: 189 rows of the q22 table, before 0). **Fix 4** registers: 884 of 2,359 checked series are registers (offline, in `valhay.duckdb`); `query` and `column_values` read the newest file without a period; the experts series (q13, q20) gives 8,024 rows (before 45,228), the notaries 3,096 (before 18,509). **Fix 5** month, quarter, half year and year (`2024-05` on the ADR series: 9,256 rows, before 0). **Fix 6** `count_distinct` and `having`. **Fix 7** `differs` on cards with one title. **Fix 8** grader synonyms: the q42 answer of run 4 grades right; run 4 is now 57 of 60 (no key changed).
- 10 new tests (`McpRound4Tests` and `test_mcp_same_title_cards_differ`); API tests 64 of 64; `test_link_keys` 4 of 4. The spec has a section "Additions of P12b4". `build-bundle.py` copies a filtered `valhay.duckdb`.
- **Cost.** Startup 1.3 to 2.3 s (before 1.4 s). Memory after the search texts are built: 568 to 589 MB (before 379 MB); the API on port 8014 held 640 to 714 MB after about 20 calls. A `find_data` call takes about 0.3 s.

**Hard**
- (The register counts of the Done list below, 884, are from the first rule; the review fixes above replace them.)
- The brief said 50 distinct values. The key column `category` of the q06 table has 67 (`Total excluding LULUCF` is a value of it), so the first index (50: 18.9 MB, 1,124,253 values) missed it. The limit is now 100 (33.3 MB). Cost: 14 MB more disk and about 190 MB more memory.
- First registers (all columns hashed): 693 series. The experts series (rows the same, 3 columns added and 2 removed between files) was not a register. The second version hashes the columns that have values in every file and skips row-number columns: 884 registers; experts and notaries are in. Assumption: a register needs at least half of its pairs of consecutive files at 50% overlap or more. I did not check the 884 by hand; a series of cumulative payments ("Plati PNRR", 210 files) is a register by this rule, which is right for "newest file", but the 37% share may include series where each file is a new list. Spot check needed.
- The word weights help little on a question text. A question holds rare words that are not topic words ("adunând", "insumeaza": a weight of 5.7) and English words with no Romanian twin ("transactions", "bailiffs"). Short queries (what the agents send) gain more: all 4 acceptance queries moved.
- `coverage`: the rarest word of a question is often a verb or an English word, so 11 of 46 answerable questions get `absent`. The note therefore says to try the Romanian form or a synonym before a refusal. I added a few English function words to the stop words (`most`, `about`, `that`, ...); it changed the count by 1.
- Tried and left: title bonus 3:2 and 4:3 instead of 2:1 (top-3 and top-5 the same, one point lower at 4:3).

**Decided**
- Index limit 100 values (not 50): see Hard. Cost of 50: q06 not found by cell value.
- Registers are computed offline and stored in `valhay.duckdb`, not at run time: the comparison reads every row of a series (170 s for 2,463 series). Cost: a new parse needs a new build of the index; without the file no series is a register.
- Tier B layout and text tables show with `include_unchecked` (the spec says tier B is shown on request). Cost: more cards from tier B when the owner asks for them.
- `differs` is a new field next to `subtitle` (kept: tests and answers use it). Cost: about 100 bytes more on a same-title card.
- `having` takes `eq ne gt ge lt le in` (not `contains`); the values of an aggregate are numbers.

## 2026-12-08 — P10e1: key columns, `link-keys.py` and `keys.duckdb` (Sonnet; Opus review)

**Done**
- `link-keys.py` and `tests/test_link_keys.py` (4 tests pass). It finds the county, tax-ID (CUI) and SIRUTA columns of the 55,446 wave-2 tables and writes `keys.duckdb` (29.1 MB) into the parsed folder in 157 s: 8,159 key columns, 2,191,920 key values (county 207,169; tax ID 1,112,523; SIRUTA 872,228), 16,348 tax-ID names from `institutii-publice`.

| Key | Method | All tiers: columns / tables | Tier A: columns / tables |
|---|---|---|---|
| county | name | 5,104 / 5,013 | 3,523 / 3,495 |
| county | values | 1,930 / 1,904 | 295 / 290 |
| tax ID | name | 857 / 622 | 745 / 515 |
| SIRUTA | name | 268 / 250 | 144 / 126 |

- The `values` method adds 27% to the county columns of tier A (columns named `col_1`, `cas`, `localitatea_2`, ...).
- Precision: 80 sampled columns (50 county, 30 tax ID, 15 near the threshold), 0 errors by the builder. **Opus checked 10 of them against the tables** (6 county by values, 4 tax ID near 80%): 10 of 10 right. Three tax-ID columns have a header taken from a data row (`strem_networks_srl_cui_9911870_...`); their values are tax IDs.
- The question tables of q01, q16, q23, q31 and q36 have a county key; `DOLJ` maps to `DJ` and `CLUJ` to `CJ`.
- SIRUTA: all 268 columns have `siruta` in the name; 94.5% to 100% of their values resolve.

**Hard**
- The ANOFM tables resolve 40 of 42 values: a `Total` row is not flagged `_total`, and `CARA?-SEVERIN` has a lost letter in the source.
- `MUN. BUC.` did not resolve in the first run; the builder added `buc` as a Bucharest token and ran it again.
- The builder left two wait loops (`while pgrep -f "link-keys.py --parsed"`) although the brief forbids them; `pgrep -f` matches the loop itself. Opus stopped them.

**Decided**
- `key_values` stores the raw and the canonical value as text; P10e2 casts back for numeric columns.
- The `values` method tests only text columns with 10 to 600 distinct values (run time). Cost: a county column with more than 600 spellings is missed.

## 2026-12-08 — Opus review of P12c1; question run 4 on wave 2 (Opus)

**Done**
- **P12c1 accepted.** 54 of 54 tests pass (run again by Opus). Live check on the bundle with `--proxy-headers --rate-limit 3`: the 4th MCP call from one `X-Forwarded-For` address is refused and another address still gets an answer, so the client key reaches the MCP tools under uvicorn. Host `data.example.test` (allowed) gives 200, `evil.test` gives 421. A view is made on first use; `read_parquet('/etc/passwd')` is still refused. Startup on the bundle: 1.28 s.
- **One change in review:** the line `OOMScoreAdjust=-300` is removed from the systemd unit.
- **Question run 4** (six blind Sonnet agents, 60 questions, wave 2, code 8fb8169): 56 of 60 by the grader (after the key changes below), 57 of 60 by hand. Tool calls: mean 4.03, median 3, maximum 11 (run 3: 4.58, 4, 22). Files: `eval/runs/2026-12-08-w2-run4-sonnet/`.
- **Keys changed** in `eval/questions.json`: q36 (wave 2 holds March 2019: 19,758; it was a refusal), q39 (the month is named: September 2025, 253,047), q15 (the text says announcements only). Must-refuse questions: 16 → 14.
- **Briefs:** P12b4 (MCP round 4) and P10e1 (key columns); spec `docs/specs/P10e-key-columns.md`.

**Hard**
- **Search regression of wave 2.** q06 and q22 were refused although the tables exist. Many files with one title ("Climă INSPIRE", "Programul anual al achizițiilor publice") fill the first cards. The question words are cell values ("Total excluding LULUCF", "Licitație deschisă") or column names, and `find_data` gives each word the same weight. P12b4 fix 1.
- **q06 is not in the public bundle:** its table is tier B, kind `layout`, and in no series. The public MCP cannot answer it.
- **Wrong turn (Opus):** run 4 used the default `--rate-limit 120` for all six agents; run 3 used 900. About 10 calls were rate-limit refusals; they are in the call counts.
- **Download retry** (owner yes): the first round tried each file 4 times with a 300 s limit; one trickling file took about 20 minutes. Stopped after 3 files (all failed again); round 2 runs with a 45 s limit.

**Decided**
- **No `OOMScoreAdjust` in the unit.** The scrapers are the main job of the VPS; the API does not claim a priority over them on a shared machine. `MemoryMax=1500M` already bounds it. Cost of keeping it: under memory pressure, a scraper run of another project dies first.
- **Bundle = tier A plus all series members** (Opus, before P12c1): 31,643 tables, 838 MB. Without the 6,675 tier-B members, 890 of 2,463 series lose files.
- **The question keys follow the data.** A key that was right for wave 1 (q36) changes when a wave adds the file. Each change has a note in the question.

## 2026-12-08 — P12c1: deploy readiness of the API and MCP (Sonnet)

**Done**
- **Bundle.** `tools/build-bundle.py --parsed DIR --out DIR` copies the tier-A tables and every series member of any tier, `series/`, a filtered `catalog.duckdb` (tables, resources, columns) and `enrich.duckdb` (4 tables), and writes `bundle.json`. It stops when the output folder exists. On w2: 31,643 tables (24,968 tier A + 6,675 tier-B members), 2,463 series, 838 MB total (691.5 MB tables, 103.2 MB `series/`, 11 MB catalog, 6.8 MB enrich), built in 90 s from the USB disk. Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-bundle-a/`.
- **Views on first use** (`Api.ensure_views`, called in `run()` and in `has_total`). Startup makes only the view of the first table, to prove that the sandbox lock still reads.
- **Rate limits.** `Limiter`: a sliding window of 60 s for each client key, and a global window. MCP: 60 per client, 300 global (`--rate-limit`, `--global-rate-limit`). REST: 60 per client on `/v1/sql`, table rows and series rows; 429 with `Retry-After`. One `/sql` or `run_sql` statement at a time; a second waits 5 s, then 429 (`busy` refusal in MCP). The client key is the peer address (an ASGI middleware puts it in a context variable); the app reads no `X-Forwarded-For`.
- **Options** `--host`, `--allowed-host` (repeatable: Host and `https://NAME` Origin), `--proxy-headers` (`proxy_headers=True, forwarded_allow_ips='127.0.0.1'`), `--memory-limit`.
- **Install files:** `requirements-api.txt` (32 pins, `pip freeze` of the test venv), `deploy/hetzner/datagovro-api.service`, `deploy.sh` (`--dry-run` run once, with a fake host), `README.md`.
- **Tests:** 8 new in `tests/test_api.py` (class `DeployTests`); 54 of 54 pass with `python -m unittest tests.test_api` (pytest is not in the venv).

| Measure | Before | After |
|---|---|---|
| Startup, w2 (55,446 tables) | 97.9 s (the brief measured 46 s; the disk was busy) | 1.49 s |
| Startup, bundle (31,643 tables) | 25.0 s | 1.55 s |
| Peak RSS, w2 (after start and one query) | 484 MB | 403 MB |
| Peak RSS, bundle | 487 MB | 352 MB |

- **The 60 questions over the bundle** (ground-truth SQL through `/v1/sql`, `read_parquet('tables/...')` rewritten to the view name): 46 questions have SQL; 45 run, 1 fails because the table is not in the bundle: **q06** (`ca09f38a-.../0/0`, tier B, kind layout, no series). The other 14 have no SQL (refusal questions).

**Hard**
- The first measure of the old code gave 97.9 s, not 46 s: the USB disk was busy with other agents. Compare the ratio, not the seconds.
- `/sql` cannot list the views through `information_schema` any more. The `/docs` text says so and points to `/v1/tables`.
- The old MCP window counted all clients together at 120 per minute; the default is now 60 for each client. The old test cleared `api.calls`; it now clears `api.mcp_limiter`.

**Decided**
- **A view name without a table gives 400 on `/sql`** ("does not exist", as before) and 404 on the row endpoints. The test is named `test_sql_unknown_view_is_404` as in the brief; it checks both codes. Cost of a 404 on `/sql`: a changed contract with no gain.
- **The REST limit has no global window.** The brief names a global window for the MCP only. Cost: a flood from many addresses reaches `/sql`; the one-statement gate and the 10 s limit bound the work.
- **`--memory-limit 700MB` in the unit** (not the 1 GB default): `MemoryMax=1500M` must hold the Python process (about 350-400 MB) and the DuckDB limit. Not measured on Linux; the README asks for a measure after the first deploy.
- **`deploy.sh` ships the full `datasets.jsonl`** (100 MB, hard-linked when unchanged). A slim file is in the backlog.
- **`requirements-api.txt` is the full freeze** of the test venv (Python 3.15), with every dependency of `mcp`. The VPS Python may be older: test the install first (backlog).

## 2026-12-08 — Wave 2: download, parse, enrich, quality report (Opus)

**Done**
- **Download.** `mirror-files.py --since 1900-01-01 --sleep 0.5`: 13,310 attempts into a staging folder. 12,806 ok, 311 too large, 188 network errors, 5 HTTP errors; 2.8 GB. 5,753 wave-1 files were skipped as unchanged.
- **Merge.** 12,806 resource folders moved into `data.gov.ro-mirror/`; no wave-1 folder was replaced. The old manifest is `manifest-w1.jsonl`; `manifest.jsonl` now has 19,091 lines.
- **Parse** into `data.gov.ro-parsed-w2/` (a copy of v5, so only new files were read): 2,504 s. 12,583 ok, 202 with no table, 21 errors, 27 folders with no file. Tables: 16,530 → 55,446. 1.2 GB with the series files.
- **Enrich** with `--keys-from` the v5 `series-keys.csv`: 438 s. Tier A 24,968 (45.0%), B 14,474, C 16,004. Series 2,463 with 28,187 members; 565 of 566 v5 keys kept; 153 series files written.
- **Ground truth.** The SQL of the 60 questions gives the same result on v5 and on w2 (60 of 60).
- **Quality report** on w2 (`docs/quality/quality-w2.json`, 60 s) and the page data in `explorer/calitate/csv/`. The page text no longer says "valul 1".

| Measure | Wave 1 | Waves 1 and 2 |
|---|---|---|
| Datasets with a downloaded file | 771 (14.6%) | 4,479 (84.9%) |
| Files read, one table or more | 5,708 | 18,291 |
| Tables | 16,530 | 55,446 |
| Tier A share | 53.5% | 45.0% |
| Organizations with tier-A tables | 56 | 104 |
| Files with a wrong format label | 67 (1.2%) | 725 (3.9%) |
| CSV files that are not UTF-8 | 182 of 640 (28%) | 429 of 2,215 (19%) |
| MDRAP share of all tables | 33.8% | 40.1% |

**Hard**
- Older files are worse: the tier-A share falls from 53.5% to 45.0%, and wrong format labels triple. "XLS" on a text file (247) is new in wave 2.
- 21 old XLS files fail in the Excel reader ("Cannot detect file format").
- The tier-A hand labels come from wave 1 only. The page now says so.

**Decided**
- **The repo page shows wave 2; the shared artifact keeps wave 1 until the owner says yes.** The owner logged off, and the artifact is shared by link. Cost of waiting: the artifact shows older numbers until the morning.
- **`tools/quality-page.py` takes the labels from the report**, not from wave-1 text (scope label, losses, format kinds, run names). Cost of fixed text: wrong labels at each new wave.

## 2026-12-08 — Question run 3 on P12b3 (v5 data, 6 blind Sonnet agents)

**Done**
- Same 60 questions, same split (6 sets of 10), same prompt as run 2. API from commit `4d13cd8` on v5 data, port 8013, `--rate-limit 900`. Saved in `eval/runs/2026-12-08-v5-p12b3-sonnet/`.
- Results (run 2 → run 3):

| Measure | Run 2 | Run 3 |
|---|---|---|
| Right by the grader | 55 of 60 | 58 of 60 |
| Right by hand | 56 of 60 | 60 of 60 (2 with a caveat, see below) |
| Tool calls, mean / median / max | 4.35 / 3.5 / 19 | 4.58 / 4 / 22 |
| Answers with `run_sql` | 0 | 2 (q37 to sum text amounts; q49 to check a count) |
| Answers with a citation | 50 | 47 |

- The grader marks q37 and q39 wrong: their keys want a refusal. By hand both are good answers. q37 gives the total that the file states, says that the agent cannot check it, and gives the sum of the 102 clean rows. q39 gives the national total for each of the 9 months, because the question names no month.
- Fixed since run 2: q06 found the "Total excluding LULUCF" row through `values_in_totals_rows`; q22 kept the EUR rows out of the lei sum.

**Hard**
- More calls, not fewer: q39 (22 calls, 9 monthly VMI files that are not one series) and q06 (19 calls, many INSPIRE tables with the same title) carry the mean.
- All 6 agents name the same top problem: when the data is absent, `find_data` returns weak cards and no clear "not here". `match` is `weak` for most answerable questions too.

**Decided**
- **No new MCP round before wave 2.** Wave 2 adds about 12,000 files and changes the series. The next run measures on wave 2, so the fixes go to the backlog first (5 new items). Cost of a round now: fixes tuned to data that changes in a few hours.

## 2026-12-08 — P13 page: data quality of data.gov.ro (Opus)

**Done**
- The page is in `explorer/calitate/` (`index.html`, `page.css`, `page.js`, `runtime.js`, `tokens.css`, `csv/`). The API serves it at `/calitate/`; the explorer header links to it ("Calitate").
- The same page is a claude.ai Data artifact: https://claude.ai/artifact/Qekz6ciMW6KGW1S69PhoAK. The owner shared it by link.
- `tools/quality-page.py` turns the JSON of `tools/quality-report.py` into 14 tab-separated CSV files, one for each chart. With `--artifact FILE`, it writes the page as one HTML file for the artifact store.
- Sections: funnel from catalog to files, tiers, reasons for not tier A, defects with what the parser does, organizations (35 with 20 tables or more), series and header drift (the owner's question), freshness, formats and CSV encoding, hand labels and question runs, licences, what is usable, advice for publishers.
- Checked in Chrome at 1054 px, served from `explorer/`: no console errors. Fixed after that look: bar alignment, the changes table, one column name, decimals.

**Decided**
- **One source in the repo, the artifact is a copy.** The owner wants the page on the site and wants to reuse it. `page.js` calls only `dash.data`, `dash.draw` and `dash.colors`, so `runtime.js` (30 lines) runs it on the site. Cost of two copies: they drift at the first edit.
- **No d3, no inline style or script.** The site CSP allows scripts and styles from the site only. Number formats are two small functions. Cost of d3: a 280 KB file for two calls.
- **Romanian page.** The explorer and the readers of data.gov.ro use Romanian. An English version is a copy of `index.html` with other text; the data files stay the same.
- **The classification "what the parser does" is by hand.** It comes from the parser code, and the page says so. Cost of measuring it: a before-and-after count for each defect class, which the parser does not store.

**Measured, assumed**
- All numbers come from `docs/quality/quality-v5.json` (wave 1, parser v5). The page says "valul 1" and must change after wave 2.
- Not checked: the layout at 400 px (the browser window did not resize), and the artifact's own check (the owner's tab was hidden: `not_shown`).

## 2026-12-08 — Opus review of P12b3 (MCP fixes, round 3)

**Done**
- Accepted P12b3. `python -m unittest tests.test_api`: 46 tests pass. Checked the new SQL: the `file` filter and the acronym pattern go in as parameters, and the pattern is escaped.
- Added the new arguments and fields to `docs/specs/P12-mcp.md` (section "Additions of P12b2 and P12b3").
- Sizes measured by the build: the mean `find_data` answer went from 10.7 KB to 8.4 KB; the largest card is 1,110 bytes.

**Hard**
- `match` with the full question text marks 32 of 44 answerable questions `weak`. The words that are missing are filter values ("Cluj", "primele"), which live in the rows, not in the titles.

**Decided**
- **Keep the 60% rule until question run 3.** An assistant calls `find_data` with short topic words, not with the whole question. So the build measured an input that assistants do not send. Run 3 measures `match` on the real calls. Cost of tuning now: a threshold tuned to the wrong input.
- **Keep one rate-limit counter for all clients while the API is local.** On 127.0.0.1 all agents share one address, so a counter for each address changes nothing. P12c (public deploy) decides it.

## 2026-12-08 — P12b3 MCP fixes from the second run (Sonnet)

**Done** (`api.py`, `tests/test_api.py`; API tests 46, from 40; all pass)
- **Totals rows.** A `query` with `totals="exclude"` that finds no data row, but finds totals rows, says so first in `caveats` and sets `only_totals_rows_match` (the count). `column_values` lists the values that occur only in totals rows in `values_in_totals_rows` (20 at most) with a note.
- **Match.** `find_data` takes the content words of the query (stop words out, accents removed before the split). The best card gives `words_found` and `words_missing`. Each card has `match`: `good` at 60% or more of the words in the title, the context or the organization; `weak` for some; `none` for no word. The answer `match` is the best card. A column-name match alone no longer gives `good`.
- **Acronyms.** Each organization has aliases: the initials of its name without small words (3 initials or more) and a name in brackets. `organization=` and the query words match them (`ANPIS`, `ISC`, `ANL`, `ADR` all find their organization).
- **One file of a series.** A series card lists `matching_files` (3 at most: table id, period, file name) with the most query words. `query` takes `file` (a table id of a member); it skips the overlap rule and the source block lists that file only. Refusal `unknown_file`.
- **Size.** A `find_data` card has: id, type, title, subtitle, organization, period, files, rows, match, tier, 5 column names, and `matching_files`. `context`, `caveats`, `kind`, `columns` and `same_title_as` are out of the card. `describe` takes `detail="columns"`.
- **Rate limit.** `--rate-limit N` (default 120). A refusal has `retry_after_seconds` and a hint with the wait time.

**Measured** (v5 data, my own API on port 8011; the 60 questions of `eval/questions.json` as `find_data` text; no assistant)
- `match`, before (all `good`) and after: must-refuse 16: `good` 16 / 3 (q37, q51, q57), `weak` 0 / 13, `none` 0 / 0. Answerable 44: `good` 44 / 12, `weak` 0 / 32, `none` 0 / 0.
- Sizes (bytes of the JSON answer), before and after: `find_data` on q06 text 14,233 / 7,943; on q11 text 11,417 / 10,004; `describe` of the q06 table 5,662 / 5,662 (full) and 1,686 (`detail="columns"`); `describe` of series `c773d4c71d` 24,873 / 24,873 (full) and 3,724 (columns); `column_values` 1,967 / 1,967; `query` with `group_by` 4,306 / 4,306. The largest card over 50 questions: 1,110 bytes. Mean `find_data` answer over 60 questions: 10.7 KB / 8.4 KB.
- q06: `query` for "Total excluding LULUCF" 2021 now says in the first caveat that 32 totals rows match. `column_values` of `category` lists "Total excluding LULUCF" and "Total including LULUCF" (992 rows each).

**Hard**
- **`match` does not separate the two groups well.** 13 of 16 must-refuse questions are `weak`, as are 32 of 44 answerable ones. A full question holds words that are in the rows, not in the titles ("Cluj", "județul", "primele"). The three `good` refusals ask for a value that the right table lacks (a total over text amounts, a year, a month). `match` shows a missing topic, not a missing value. The agent must still read the card.
- The old word split broke `România` into `roma` and `nia` (it split at the accent mark). Fixed: the accent comes off before the split.
- **The rate limit is one counter for all clients, not one for each client address.** The brief and the run entry say "for each client". The code did not change that. `--rate-limit` sets the one counter.

**Decided**
- Stop words: a short list (`din`, `the`, `care`, `fost`, `which`, `each`, `primele`, `fiecare` ...). Cost of none: words with no topic count as missing and push `match` down. Cost of a long list: a real topic word could drop. The list is in `STOP_WORDS`.
- A card keeps `files` (not in the brief list; 4 bytes of data) so that the agent sees the size of a series. A card loses `caveats`; `tier` stays.
- Aliases come from the initials only when there are 3 or more. Cost of 2 initials: false hits.
- I did not change the spec `docs/specs/P12-mcp.md` (new `file`, `detail`, `words_found`, `words_missing`, `matching_files`, `only_totals_rows_match`); Opus decides.

## 2026-12-08 — Opus review of P13 (quality report, wave 1)

**Done**
- Accepted the P13 script and findings on v5 (wave 1). Ran `tools/quality-report.py` again with `--no-csv-scan`: 1.4 s, the same funnel numbers. The JSON is `docs/quality/quality-v5.json` (149 KB).
- Main numbers, wave 1:
  - 39,996 resources; 19,695 tabular by the declared format; 5,780 in the download scope; 5,708 parsed; 16,530 tables; 8,851 tier A (53.5%).
  - 67 files (1.2%) have a wrong format label.
  - 80% of datasets have had no update for 2 years or more.
  - Tier-A share by organization goes from 100% (ONRC, 67 tables) to 0% (Direcția Generală de Pașapoarte, 149 tables).

**Decided**
- **The page waits for the wave-2 numbers.** Wave 1 covers 771 datasets (15%). The download is at 12,400 of about 13,300 requests. After the wave-2 parse, the script runs again in seconds, and Opus builds the page from that JSON. Cost of a page on wave 1 now: a second page with other numbers in a few hours.
- **The defect table counts parser repairs, not only what is left.** For example, "category written once" counts the tables that the parser filled. The page must say which defects the parser repairs and which stay. The JSON has tier A and not tier A for each class, which is enough for that split.

## 2026-12-08 — P13 quality report script and findings (Sonnet)

**Done**
- `tools/quality-report.py`: one JSON file with funnel, formats, organizations, defects, series, freshness, usability and licences. Each section has a `source` key. Standard library plus duckdb. Output on v5: `docs/quality/quality-v5.json` (149 KB).
- `docs/quality/data-gov-ro-findings.md`: the findings, for Opus to turn into a page.
- Measured on v5: tier A is 8,851 of 16,530 tables (53.5%), from 531 of 5,277 datasets. Funnel: 39,996 resources, 19,695 tabular, 5,780 in scope, 5,753 downloaded, 5,708 parsed. 67 files (1.2%) have a wrong format label. 182 of 640 CSV files are not UTF-8. 4,202 datasets (79.6%) have no update for 2 years. 2,686 series members repeat the period before.
- Run time: 26.8 s the first time (cold disk, CSV scan 7.5 s), 8.0 s the second time, 1.2 s the third time.

**Hard**
- The parser does not store the CSV encoding in the catalog (only in the debug log). The script reads the mirror CSV files instead (`--no-csv-scan` skips it).
- "Download scope" is not in the manifest. The script rebuilds it with the `mirror-files.py` rule (`--since`, `--max-mb`); it gives 5,780, the same as the manifest. For wave 2, pass the wave-2 `--since` if it differs.
- Defect classes overlap, and some are parser repairs, not final defects (title rows are in 64% of tables, 6,333 of them tier A). The JSON gives tier A and not tier A for each class.

**Decided**
- Examples: the stable pick is by the hash of the table id, with different organizations first. Cost of random picks: examples change on each run.
- Hand-label figures come from the label files as they are (the v5 hold-out uses `usable_final`). They are small samples (40 and 50 tables) from several parser versions.
- The funnel and the organization tables describe the downloaded part only (771 datasets, 15%). The findings say so first.

## 2026-12-08 — Second blind question run (v5, 60 questions); brief P12b3

**Done**
- Ran the 60 questions blind on v5 with the P12b2 tools. Six fresh Sonnet agents got 10 mixed questions each (question `i` to agent `i mod 6`), with the client that now prints the server instructions. Saved in `eval/runs/2026-12-08-v5-sonnet/`.
- Result by the grader: **55 of 60 (91.7%)**; set v1 36 of 40, set v2 19 of 20 (all 10 must-refuse right). By hand: **56 of 60 strict (93.3%)**, 58 of 60 when the two debatable answers count.

  | Measure | Run 1 (v4, 40 questions) | Run 2 (v5, 60 questions) |
  |---|---|---|
  | Right, by hand | 37 of 40 | 56 of 60 (set v1: 37 of 40) |
  | Tool calls for each question | 5.7 (maximum 35) | 4.4 (median 4, maximum 19) |
  | Answers with `run_sql` | 8 | 0 |

- Fixed by P12b2 or v5: q22 (currencies apart), q37 (the agent now refuses the sum over text amounts), q11 (7 calls, was 35), q24 and q27 (the consular counts are numbers in v5; no `run_sql`).
- Wrote the brief `docs/briefs/P12b3-mcp-round3.md`.

**Hard**
- Failures and their causes, by hand:
  - q15: the question is ambiguous. The series holds two files for the quarter (announcements, and invitations to a dynamic purchasing system). The tool counts both by default (separate rows). The key counts only the announcements. Run 1 passed because that answer gave both counts.
  - q17: right, but the grader misses the category names that the agent translated into English.
  - q26: partly; 3 of the 5 years (the ends and the peak).
  - q39: debatable, as in run 1. On v5 the September file is tier A with numbers, so the key's reason for a refusal does not hold for every month.
  - q49: 2,363 against 2,364; the agent left out one certificate row that has no date.
- **The `column_values` "bug" of set F is the q06 cause.** In the long-format emissions table (`ca09f38a`), each "Total …" category value is in a row that v5 marks `_total`. `column_values` and `query` leave those rows out, with no hint. q06 took 19 calls.
- **The rate limit is for each client address.** Six agents share 127.0.0.1, so they hit 120 calls per minute in bursts. One agent first read a refusal as an empty result.

**Decided**
- **The key of q15 stays; the question is marked ambiguous** for the next set revision. Changing a key after a run would move the target. Cost: q15 counts as a failure until the question is fixed.
- **P12b3 fixes the tools, not the totals rule.** A hint when only totals rows match helps every table; a change to the totals rule needs a new parse, which waits for wave 2.
- **Next: the wave-2 parse and the P13 quality analysis.** The tools answer about 93% of the questions right, so the larger gain is now more data and a public measure of its quality.

## 2026-12-08 — Opus review of P12a3 (parser v5)

**Done**
- Accepted P12a3 (v0.34.0). Tests: parser 33, enrich 18, API 40, explorer JS 9; all pass.
- Checked the new totals marks (3,736 rows to 20,230): 562 tables have totals rows with 4 or more filled text cells (5,796 rows). Samples are real subtotals ("Total judet BACAU", "TOTAL ALBA", "Total OS 1.1"); the extra text cells are numbers that are still stored as text.
- Ran the ground-truth SQL of the 60 questions on v4 and v5: 58 give the same result; 2 differ only by trimmed spaces. The key holds on v5.

**Hard**
- **Tier-A precision is 92.5% on a fresh sample of 40 (37 `yes`, 3 `partly`, 0 `no`), but the seed-17 hold-out gave 64% before the fixes and 72% after.** The 72% is not clean, because the builder saw those tables before two rules. Both samples are small, and tables come in families (Interreg lists, payment ledgers). The target counts as met with low confidence. P13 draws a larger sample.
- **A long-format table has "Total ..." as a category value** (`ca09f38a`, INSPIRE emissions: "Total excluding LULUCF"). v5 marks these rows `_total`, so the default `query` leaves them out; q06 asks for one of them. The answer says how many totals rows it left out. The next question run shows if an agent recovers.

**Decided**
- **Accept v5 with the totals rule as is.** 19 of 20 new marks are right by eye (P12a3), and a sum without the subtotals is the common need. Cost of a stricter rule now: the subtotals in ledgers stay in the sums, a known source of wrong answers.
- **Keep `series-keys.csv` of v5 for the wave-2 enrich run** (`--keys-from`). 563 of 569 v4 keys survived; the 6 lost keys have no member left.

## 2026-12-08 — P12a3 parser v5, stable series keys, repeated content (Sonnet)

**Done**
- `parse-tables.py` is v5 (`PARSER_VERSION = 5`). Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v5/` (wave 1, 1,181 s; v4 is untouched). Changes:
  - A row whose first text cell starts with the word `total` is a totals row (`TOTAL CHELTUIELI`, `Total județ`; not `totalizator`). A last row with no text cell is also a totals row when at least two of its numbers equal the sum of the column above.
  - Number reader (`clean_numbers`, format `clean_number`): `-`, `n/a`, `IE`, `NE` read as empty; a space or no-break space as thousands separator; a unit after the number (`lei`, `ron`, `eur`); scientific notation; a cell with its own format (`219,981.30`, `1.656.603,96`, `700000,00`) in a column that mixes formats. A column of dashes only is empty. A dash is NULL, not zero.
  - `fill_down`: the first or second column is filled down when it is text, has 50 values or fewer, each value has a blank cell below it, and 90% of the blank rows have data. Issue `implicit_fill_down`. A totals row is never filled.
  - Text cells lose the spaces at their start and end (brief addition by Opus). 1,470,595 cells changed.
  - CSV rows that DuckDB skips are read with Python `csv` (brief addition by Opus). Issue `csv_rows_recovered`: 5 tables, 1,093 rows, as Opus measured.
- `enrich-catalog.py`: `series-keys.csv` (series_id, table_id, first_seen); `--keys-from FILE`; `repeated_content` only against the period just before; the count against any earlier period is in the run statistics (`repeated_any`), not stored. Two rule changes (see Decided): totals share for kind `layout`, and the blank leading column rule.
- Tests: parser 33 (7 new: `test_subtotal_row_starting_with_total`, `test_number_patterns_space_dash_unit`, `test_implicit_fill_down_category_column`, `test_text_cells_trimmed`, `test_csv_rows_not_dropped`, `test_last_row_without_label_that_sums_is_total`; `test_vertical_merge_filled_down` changed), enrich 18 (3 new key tests; `test_series_duplicate_and_repeated_content` changed). All pass. I did not run the API and explorer tests (the P12b agent edits them).
- Labels: `labels-tierA-holdout-v5.csv` (50 rows, seed 17; columns `usable` before my fixes, `usable_final` after) and `labels-tierA-fresh-v5.csv` (40 rows, seed 19).

**Measured** (wave 1, v4 / v5)
- Parse: ok 5,708 / 5,708; no_table 45 / 45; tables 16,530 / 16,530; data rows 8,488,834 / 8,489,927 (+1,093 recovered). Confidence 0.9 or more 7,949 / 7,955; 0.7-0.9 3,979 / 3,973; 0.5-0.7 2,876 / 2,880; under 0.5 1,726 / 1,722. `long_header_text` 218 / 218. VARCHAR columns 118,339 / 103,515. Parquet 463 / 462 MB.
- The 4 label sets (header first row): `labels.csv` 34 of 40 / 34 (spike files, parsed again with the v4 code and the v5 code); `labels-holdout.csv` 10 / 10 of 12; `labels-wave1.csv` tuning 37 / 37 and hold-out 18 / 18 (first and last row 37 / 37 and 17 / 17). No set changed.
- `_total` rows: 3,736 in 3,407 tables / 20,230 in 4,377 tables. I checked 20 new marks by eye (16 rows that start with `total`, 4 last rows without a label). 19 are right. 1 is wrong: `TOTAL PENTRU PROGRES SOCIAL`, the name of an association in a register.
- Text amounts: tier-B reason "amounts as text" 554 / 172 tables (reason order of the tier rules; the P12a2 entry counted 553). Columns read as numbers by the new reader: 15,497 (BIGINT 8,536, DOUBLE 6,273, and 688 all-dash columns that stay VARCHAR and empty). A sample of 20 of the 553: dashes in a number column (most), a space as thousands separator (`30 537.50`), mixed formats in one column, scientific notation. Units (`lei`) were not in the sample; the test covers them.
- `implicit_fill_down`: 391 tables. The tier-B reason "leading text columns mostly blank" 810 / 698 tables. The rule fixes 112 of 810 by this count. The other 698 are mostly not a lost merge: 352 of the first 355 I checked have the sparse column in third place (a status column such as `starea_actuala` in registers of associations). I did not see 20 filled tables by eye one by one; I saw 6 (the tuning rows with the blank-lead mark and hold-out rows 28, 37, and fresh 2, 37).
- Tier sizes (tables). v4: A 8,008 / B 5,697 / C 2,825. v5: A 8,851 / B 4,858 / C 2,821 (A +10.5%). Kinds v4 / v5: data 11,639 / 11,761; fragment 2,559 / 2,563; layout 1,511 / 1,521; lookup 784 / 649; text 37 / 36.
- Tier-A precision (strict labels, `yes` / `partly` / `no`):
  - Hold-out seed 17 (50 tables, all stay in tier A): 32 / 16 / 2 before my fixes (64%). After the fixes (mixed formats, last-row totals, scientific notation, trim): 36 of 50 (72%). **This is not a clean measure:** I saw these 50 tables before I made the mixed-format and the last-row rules.
  - Fresh set seed 19 (40 tables, drawn from the final tier A, after all rules): 37 `yes`, 3 `partly`, 0 `no` (92.5%). The 3: names split over several rows; two blank-header columns with stray values; a `NATIONAL TOTAL` row that does not start with `total`.
  - Tuning sets: seed 11 (40 rows) `yes` in tier A 26 of 26, seed 13 (50 rows) 26 of 26, `labels-kinds` rows 47 of 47. 0 tuning `yes` tables leave tier A. Tier A holds 9 `partly` and 1 `no` of the seed-13 rows (v4: 5 and 1).
  - The two samples differ by 20 points. Both are small; the tables of one family (Interreg project lists, payment ledgers) repeat. A larger sample is needed before I trust either number.
- Series: 569 / 566; members 10,340 / 10,465 (from `enrich.duckdb`; the P12a2 entry gave 10,445); `duplicate_period` 1,997 / 2,017; `duplicate_of` 265 / 268. v4 keys kept: **563 of 569**. The 6 lost keys (0d4460b084, 15da241a41, 4b99f2b0c3, 7d3e3ade50, a6df6d2d72, be12e4faab) have no member left in any series (their tables moved to tier C or kind layout).  A first v5 run on an earlier version of my parser (before the number and fill fixes) kept 521 of 569 with `--keys-from`; 43 old keys then had no member left in a series, because the first `total` rule had moved their tables to kind `layout`.
- `repeated_content`: previous period only 2,686 members (v4: 2,736 "any earlier period" in `enrich.duckdb`); any earlier period on v5: 2,748. The ANOFM case is still marked (series `3c0b9582ab`, 21 members: 2025-11 has `repeated_content`; 2025-08 has one `duplicate_of`). Most repeats are consecutive, so the "previous only" rule removes only 62.
- Time: enrich on v5 with 16,530 tables, cold cache, 408-700 s on the Mac (the NAS and another agent were busy).

**Hard**
- My first full v5 parse ran before the two additions of Opus (trim, CSV rows) and before the mixed-format reader. I parsed three times (1,151 s, 1,259 s, 1,181 s). Cause: I saw the hold-out tables after the first parse and fixed what they showed.
- The new `total` rule made 431 tables (sample of 810) kind `layout`, because the old rule "5% totals rows = layout" fired on ledgers with subtotals per classification. Tier A fell for those. I changed the limit (see Decided).
- DuckDB skips a CSV row for a reason I did not find: a field that starts with a quote and goes on with text, plus a non-ASCII letter (`"Ioan Raica" City Museum - SEBEȘ|515800` in a 12-line file). The test uses this row. Opus's script on v5 shows 1 file with 5 lost rows (243a80a4); they are 5 blank rows (`^^^^`) that the script counts with a wrong delimiter. 0 data rows are lost.

**Decided**
- **Dash, `n/a`, IE and NE are NULL, not zero.** Cost: a sum over a column treats a dash as missing. The P12b follow-up said "zero or empty"; the source does not say which. A column of `x` marks stays text.
- **Mixed formats are read cell by cell by shape**; `1,234` alone stays ambiguous (text). Cost: a column with one typo (`7999,99.60`) stays text.
- **Kind `layout` by totals needs 50% of the sampled rows** (was 5%). Evidence: 695 tables had a share of 10-30% and I looked at 8: all are payment ledgers with a `Total` row for each classification code (the same family as hold-out row 28). Cost: a real report with a few totals is now data; the `_total` mark and `_totals=exclude` handle it.
- **The blank leading column rule looks at the first two columns** (was three). Evidence: 9 of 10 tables I checked have a sparse status column in third place. Cost: a lost merge in third place is not seen. `FEATURE_VERSION` is 4.
- **Key order:** a series takes the old key with the most shared members (50% or more of the old members). Each old key goes to one series. On a tie, the key with the earlier `first_seen` wins, then the smaller key. The v4 enrich run had no key file, so I made `v4-series-keys.csv` from `series_members` of the v4 `enrich.duckdb` (first_seen empty) in the scratch folder. Keep `series-keys.csv` of v5 next to the output for the wave-2 run.
- **`repeated_content` keeps the 3-row minimum** of v4. The period "just before" is the previous period in the series that has a live member, not the previous calendar month.
- The fresh sample is the number to read for the 90% target. I kept the seed-17 numbers, both before and after, in the CSV so that nobody reads 72% as clean.

## 2026-12-08 — Opus review of P12b2; silent CSV row loss measured

**Done**
- Accepted P12b2 (v0.33.0). API tests: 40 pass. The question set has 60 questions now: v1 (q01-q40) and v2 (q41-q60).
- Measured the CSV row loss that P12b2 found (script `scratchpad/q-csvloss.py`): 5 of 636 wave-1 text files lose rows, 1,093 of 384,638 rows (0.28%), with no issue. `read_csv_rows` calls DuckDB with `ignore_errors=True`, which drops the rows that it cannot parse. DuckDB never gives more rows than Python `csv`. Worst case: 575f4b92 (parc-auto-2012.csv), 1,021 rows. The other 4 are pipe-delimited files that lose 8-28 rows each.
- Sent the fix to P12a3 (parser v5): fall back to the Python `csv` rows when DuckDB reads fewer rows, with the issue `csv_rows_recovered`.

**Hard**
- **My q22 diagnosis was wrong.** I wrote "two files with the same period; the sum counts rows twice". P12b2 summed the file and the currency separately. The answer 1,926,950,093 = 1,919,998,593 RON + 6,951,500 EUR, from a `contains` filter on the procedure type. The key (1,917,158,107) uses the exact type and RON only. The second file of the quarter has separate rows and adds nothing to this sum. The real gap is a sum over mixed currencies; `query` now warns about it.

**Decided**
- **One file for each period only for overlapping files (cause b).** P12b2 measured 610 groups of files with the same period: 18 groups of tables of one file, 144 groups of overlapping files, and 448 groups of files with separate rows. A default that keeps only one file for each period would drop data in 448 groups.
- **Question set v2 is only partly blind.** 7 of its 20 questions come from the dataset titles; 13 replace drafts that had no data and come from the tier-A list. The next run reports v1 and v2 apart.

## 2026-12-08 — P12b2: MCP fixes, question set v2 (Sonnet)

**Done**
- `tools/mcp-call.py --list` prints the server instructions first, then the tools.
- `api.py`:
  - `find_data` cards have `context` (title rows, file name, resource description; 300 characters), `subtitle` and, for cards with one title, `same_title_as`. The subtitle names the sheet, title rows, file name or columns that the other cards lack. Example: the four "Şomajul înregistrat" series of ANOFM get "file: Număr şomeri pe medii de rezidenţă; columns: ..." and so on.
  - `find_data` also searches file names, resource descriptions and dataset descriptions (a title match still ranks first). It returns `match` (`good`, `weak`, `none`) and, for `weak` and `none`, `match_note` in the answer language. Example: "zzzzqq" gives `none` and "Datele pot lipsi de pe data.gov.ro".
  - `describe` has `context`, and for each column `unit`, `unit_source` and `unit_note`. A unit comes from the header, else (numeric columns only) from the title rows or the dataset description (`unit_source` says which). Else the unit is null with "unitatea nu este dată în sursă" / "the source gives no unit". Example: `suma_lei` gives `lei` (header).
  - `describe` of a series with files of one period has `duplicate_period_groups` (counts by cause and examples). `query` has `members`: `default` keeps the newest file where files of one period overlap, `all` keeps every file. The answer has `members`, `files_left_out` and a caveat. Example: series `441ad684f0` (emissions inventory): 8,832 rows by default, 13,056 with `all`; 33 files left out.
  - `query` warns when a sum has no filter or group on a currency column (`moneda`, `valuta`, `currency`).
  - Refusal reasons and hints follow `lang` (a pair, English and Romanian, in each `Refusal`). A reason from DuckDB (code `sql_error`) stays in English.
  - The server instructions have 1,175 characters (934 before).
- Tests: API 40 (33 before, 7 new: `test_mcp_same_title_cards_have_subtitles`, `test_mcp_query_one_file_per_period`, `test_mcp_find_data_matches_file_name`, `test_mcp_find_data_no_match_signal`, `test_mcp_describe_unit_and_context`, `test_mcp_query_warns_about_mixed_currencies`, `test_mcp_refusal_hint_follows_lang`); all pass.
- Question set v2: `eval/questions.json` has 60 questions (`"set": "v1"` for q01-q40, `"set": "v2"` for q41-q60). `tools/grade-eval.py` prints one table for each set and one for all (and `--set`). `eval/check-in-file.py` checks 10 more questions in the raw files (36 in all, 0 differ).
- I ran no question through an assistant.

**Measured** (v4, API on port 8011, Mac; wall time of `tools/mcp-call.py` with about 0.38 s of client start in each value)
- Duplicate periods: 610 groups of files with one period in 185 series. By cause: (a) tables of one file 18 groups; (b) several files with overlapping rows (at least half of the rows of the smaller file in both) 144 groups, 150 files left out by default, in 68 series; (c) several files with separate rows 448 groups (1,562 files), in 122 series. An offline pass with raw row hashes gave 147 (b), and 98 groups in the range 5-50% overlap: they stay in (c).
- Timings: `find_data` 0.39-0.57 s; `describe` of a series 0.39-1.68 s; `describe` of the largest series (`c773d4c71d`, 408 files, 2.4 M rows) 2.56 s the first time, 0.61 s again; `query` with `group_by` on it 0.45 s. P12b gave 1.3 s for `describe` of that series. The first version of the overlap check (one hash per file) took 24 s on a cold file cache; one pass over the series view takes about 2 s.
- API startup: 35-39 s at three starts, 248 s at the last one (the NAS was busy).

**Hard**
- The q22 miss of the first run was not a double count. The agent's 1,926,950,093 equals 1,919,998,593 RON + 6,951,500 EUR (a `contains` filter and no filter on the currency). The key (1,917,158,107, exact "Licitatie deschisa", RON) is right; q15 is right too. The series `c36a527029` has a second file in the quarter (266 rows, invitations to a dynamic purchasing system, only "Licitatie restransa"): separate rows, so cause (c). Notes are in the `note` of q15 and q22. I assumed the Opus note ("counts rows twice") until I summed by file and by currency.
- Cause (c) is the majority (448 of 610). A default of "one file for each period" for every cause would drop data. The default applies to cause (b) only.
- A row overlap by whole-row hash finds a file that repeats another. It does not find a revised file (same rows, changed values): the emissions inventory of 1990 has 3 files, one is left out and one is kept. The count by default is still a little high there.
- The parser loses rows without a flag: `parc-auto-2012.csv` has 184,584 data rows; v4 has 183,563 (backlog). I dropped the question that I had planned on this file.
- `find_data` `match` is coarse: one query word in a column name is enough for `good`.

**Decided**
- **Question set v2.** I wrote a draft of 20 questions from dataset titles and organization names only, before I read `eval/questions.json`, the run, or the tier lists (draft in the scratchpad: `v2-draft.txt`). Then I checked each one against the data. 7 draft questions stayed, some with a changed year or scope (q42, q46, q51, q52, q55, q57, q59); 13 were dropped because the data was not in v4 (marriages, elections, bovine, hospital budget, POR payments, INA, ANCPI, CNAS), already used in v1 (ANOFM, GDP), or answerable after all (COVID deaths exist in "Transparenta COVID-19"). I replaced them with 13 questions from the tier-A list, so v2 is not blind to the data for those 13: the author chose answerable tables, as in v1. The questions are not all independent of my view of tier A.
  - 10 answerable (tier A; 10 checked in the raw file): Arhivele Naționale, ANITP, ANPIS, Ministerul Justiției (2), Poliția de Frontieră, sector 6, INP, CJ Cluj, ISC.
  - 10 with no safe answer: not on the portal (q52, q59), a missing column (q53 price, q58 age), tier B or C tables (q54, q55, q56, q57), data that v4 does not parse or does not cover (q51, q60). q51 and q60 depend on the parse coverage: a v5 run can change them.
- **Default for cause (b) only:** the newest dataset (by `metadata_modified`, then more rows, then the last id) is kept. Cost: a file that is newer but incomplete wins.
- **Overlap threshold 50%** of the smaller file's rows, computed in one pass over the series view (a series of more than 500,000 rows is sampled, 1 row in 8). Cost: partial overlaps (5-50%) stay in (c) and are counted twice.
- **Units from title rows and dataset descriptions are flagged** (`unit_source`) and apply to numeric columns only. Cost of no flag: a count column would get "lei" from a title row.
- **Hints in two languages** by a pair in each `Refusal`, not by a translation table. Cost: 20 raise sites changed.

## 2026-12-08 — First blind question run of the MCP tools; Opus review of P12b

**Done**
- Accepted P12b (v0.32.0). API tests: 33 pass. Read the `query` code: every column name is checked, values go in as parameters, and only five functions are allowed.
- Ran the 40 questions blind on v4. Four fresh Sonnet agents got 10 mixed questions each (question `i` to agent `i mod 4`), only the question texts, and only `tools/mcp-call.py` on port 8011. The questions were in a scratch folder, away from `eval/questions.json`.
- Result: **37 of 40 right (92.5%)**. 226 tool calls (median 4 for each question, maximum 35). `run_sql` in 8 answers; 36 answers cite the source.

  | Category | Right |
  |---|---|
  | One value | 8 of 8 |
  | Filtered list | 6 of 6 |
  | Group by | 7 of 8 |
  | Over time | 8 of 8 |
  | Top N | 4 of 4 |
  | Must refuse | 4 of 6 |

- The run is saved in `eval/runs/2026-12-08-v4-sonnet/` (answers and grade) as the baseline.
- Fixed `tools/grade-eval.py`. It gave 70% at first, because it needed the period labels as written in the key (`2025-01`), read "T1 2023 289.031" as "1 202" and "3 289 031", and did not know "18,97 mld" or "CNAIR". After the fix it gives 92.5%, the same as the grade by hand. Control: the answers moved to the wrong questions give 0 of 40.
- Wrote the brief `docs/briefs/P12b2-mcp-fixes.md`. Sent P12a3 one addition: trim the spaces around text cells ("Alba ", "DOLJ ").

**Hard**
- The 3 failures:
  - q22: two files with the same period in the Achiziții publice series; the sum counts rows twice (1,926,950,093 against 1,917,158,107). The agent warned, but still gave the number.
  - q37: the tool refused a sum on text amounts; the agent then summed by hand with `run_sql`.
  - q39: the agent gave sums for each month where the key wants a refusal. This one is debatable.
- `mcp-call.py --list` does not print the server instructions, so the agents never saw "do not work around a refusal with run_sql". A real MCP client gets them when it connects. q37 may pass with them.

**Decided**
- **Assumption: 92.5% is an upper bound.** The builder of the questions chose questions that the data can answer, and each agent learned over its 10 questions. Question set v2 (P12b2) comes from a different author, who starts from the dataset titles and does not see tier A.
- **The P12b2 fixes follow the agents' friction notes:** same-title cards, one file for each period, context from the title rows and file names, a "no match" signal, units. Cost of other fixes first: the q11 type of question (35 calls) stays slow.
- **The answers of each run are kept in `eval/runs/`**, because each release compares with them.

## 2026-12-08 — P12b: MCP tools v2, question set, grader (Sonnet)

**Done**
- `api.py`: five tools replace the four old ones: `find_data`, `describe`, `column_values`, `query`, `run_sql` (all with `lang` `ro` or `en`). API tests: 33 (25 before; 8 new tool tests, the old tool-list test now lists the five tools); all pass.
  - Refusals have `refused`, `code`, `reason` and `hint`. Codes: `unknown_id`, `unknown_column`, `unknown_op`, `unknown_function`, `bad_value`, `bad_argument`, `no_period`, `not_numeric`, `ambiguous_number`, `sql_error`, `rate_limit`.
  - Every data answer has a `source` block and a `citation` sentence (RO or EN). A series cites up to 5 datasets and their count. With `period_from` or `period_to`, only the files in the range count.
  - An answer is 20 KB of JSON or less. `fit` halves the longest list (rows, cards, values), then drops the column examples, then halves the columns, and sets `truncated`. A text cell is cut at 200 characters.
  - The server instructions have 934 characters.
- `tools/mcp-call.py` (client over streamable HTTP; `--list`, `--instructions`), `tools/grade-eval.py` (grader), `eval/questions.json` (40 questions), `eval/check-in-file.py` (recomputes 26 answers from the raw files in the mirror, without the parser).
- Opus has not run the questions yet. I ran none through an assistant.

**Measured** (v4 data, API on port 8011, Mac, warm file cache; one call each unless noted)
- Startup 36-38 s, 16,530 views. `find_data` 0.06-0.14 s. `describe` of a table 0.18 s (0.01 s again). `describe` of the largest series (`c773d4c71d`, 408 files, 2.4 M rows) 1.3 s the first time, 0.2 s again. `query` with `group_by` on that series 0.05 s (the series is one Parquet file). Largest answer seen: 16.4 KB (that `describe`).
- Question set: 40 questions; 30 RO and 10 EN. By category: one value 8, filtered list 6, group by 8, over time 8, top N 4, must refuse 6. 15 organizations; most questions for one organization: 4 (ANOFM, ANPM, ADR). 26 questions are checked in the source file (all 26 agree with the Parquet).
- Grader dry run with 12 hand-made answers: right 6, partly 2, wrong 31 (28 have no answer, 3 are wrong values), refused 1.

**Hard**
- A dash for zero makes a column text. MAE series `210281659c` has it from 2024-Q1, so `numarservicii` is `VARCHAR` for the whole series. `query` refuses `sum` on it, also for 2023, where all files are numbers. The question set holds 3 such questions (q03, q24, q27). I did not change the rule (a sum on text stays refused).
- Word match in `find_data`. My first version matched every word as a substring: "INA" matched "finanțare". Now a word of 4 letters or fewer matches as a whole word; a longer word loses its last 2 letters ("consulare" finds "consulară"). Before that fix, "participanți formare INA" gave AFCN series and not the INA table.
- Two source files hold surprises. The mirror file `0ab29d86.../siruta_s1_2025.csv` is an xlsx. The AFCN file has 3 tables in one sheet (3 funding areas), so "media over 90" is not one table: q11 names the area. The Călărași payment series mix several payment lists under one title, so I dropped two questions on them.
- I wrote `questions.json` into the parsed folder once, by mistake (the build script changes directory). I removed it. Nothing else in `data.gov.ro-parsed-v4/` changed.

**Decided**
- **A series is tier A when 80% of its non-duplicate files are tier A**, else tier B. On v4, 417 series have only tier-A files and 46 mix tiers. Cost of "all files must be tier A": a series with one weak file among many would be hidden.
- **`query` and `describe` also open tier-B and tier-C ids, with a caveat.** Only `find_data` hides them. Cost of a refusal: an assistant that has an id from a link cannot read it; `run_sql` reads it anyway.
- **`sum` and `avg` refuse every non-numeric column** (code `not_numeric`; `ambiguous_number` when the table has that issue). Cost of a cast: a wrong total with no warning.
- **Extra argument `columns` in `query`** (the columns of a plain row listing). A table with 50 columns fills 20 KB with 5 rows without it.
- **Refusal questions carry no organization** in `questions.json`, so that the limit of 4 questions per organization counts data questions only.
- **The grader accepts the percent form of a share** (0.73 and 73). It applies only when the expected value is between 0 and 1 (q07). Cost: a wrong number that equals 100 times the share also passes.
- **Grade `partly` for the right values without a citation.** The brief says the citation is part of the answer.

## 2026-12-07 — Opus review of P12a2; briefs P12a3 and P12b

**Done**
- Accepted P12a2 (v0.31.0). Ran all tests: parser 27, enrich 15, API 25, explorer JS 9; all pass. No HTML sinks.
- Checked in Chrome on port 8011 (v4 data):
  - The search page, tab "Serii", links to the stable key: `series.html?id=3c0b9582ab`.
  - The ANOFM series shows 20 months, not 21: the duplicate 2025-08 file is left out. 2024-11 reads 20406 as a number. The two warnings read "1 fișier are …" after a reload without the cache. No console errors.
- Wrote the briefs `docs/briefs/P12a3-parser-v5-keys.md` and `docs/briefs/P12b-mcp-tools.md`. They touch separate files, so two agents run them in parallel.
- Download of waves 1+ and 2: 7,497 requests of about 13,310 at 23:40 (124 errors, 203 files over the size limit). The log counter shows 19,063 because it counts the wave-1 files that it skips.

**Hard**
- The series key is stable between two runs on the same files, but not when older files join. It hashes the title words that all members share and the sheet name of the oldest member. Wave 2 adds older files to existing series. Found by reading `assign_keys`; the P12a2 tests add only a newer member.

**Decided**
- **Tier A is the MCP default now, at 81% `yes` and 97% `yes` or `partly` (1 of 32 unusable).** The target stays 90% `yes` for P12a3. The P12a2 labels are stricter than the P12a labels, so 81% and 74% do not compare. The question set of P12b measures right answers, which is the real target. Cost of a wait for 90%: P12b would wait for another parser round.
- **Series keys reuse the earlier key by member overlap** (P12a3). A pure hash cannot survive a change of the members. Cost: each enrich run needs the key file of the run before; a fresh build gets hash keys.
- **Parser fixes before rule tuning.** The P12a2 tier-B rules hide 845 tables with an unfilled category column and 553 with amounts as text. A parser fix makes these tables usable; a rule only hides them.
- **The builder of the question set does not grade it.** The P12b agent writes the questions and knows the answers. Opus runs the questions with fresh agents that see only the MCP tools, through `tools/mcp-call.py`.

## 2026-12-07 — P12a2 parser v4, tier-A rules, stable series keys, duplicates, materialized series (Sonnet)

**Done**
- `parse-tables.py` is v4 (`PARSER_VERSION = 4`). Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v4/` (wave 1, 1,123 s; v3 is untouched). 2 new tests (27 in all).
  - File number format: a file with a dot decimal in a text cell (`8.88`, not exactly 3 digits) and no comma decimal reads `20,406` as 20406. 148 columns in 49 tables got `format = en_thousands`. ANOFM `numar_total_someri` is BIGINT (VARCHAR in v3).
  - Long header: in a multi-row header only the last row counts, and the limit for one cell is 160 characters (120 for a one-row header).
- `enrich-catalog.py`: series key, content hash, `duplicate_of`, issue `repeated_content`, one Parquet file for each series with 30 or more members, cache. `api.py` and the explorer follow. 13 new tests (enrich 15, API 25, explorer JS 9, parser 27; all pass).
- Labels: `labels-tierA-holdout.csv` (50 rows, seed 13, drawn from the v4 enrich output before any rule change) and `labels-tierA-tuning.csv` (104 rows: 40 new with seed 11, and the 64 tier-A rows of `labels-kinds.csv` on v4). Columns: `n, split, table_id, usable, reason`.

**Measured**
- Parser v3 / v4 on wave 1: ok 5,708 / 5,708; no_table 45 / 45; tables 16,530 / 16,530; data rows 8,488,834 both. Confidence 0.9 or more 7,930 / 7,949; 0.7-0.9 3,862 / 3,979; 0.5-0.7 2,770 / 2,876; under 0.5 1,968 / 1,726. Reason `long_header_text` 615 / 218. 284 tables changed confidence, all up. VARCHAR columns 118,487 / 118,339. Parquet 463 MB both.
- The 4 label sets (header first row; my scorer): `labels.csv` 34 of 40 / 34 (spike files); `labels-holdout.csv` 10 of 12 / 10; `labels-wave1.csv` tuning 37 / 37 and hold-out 18 / 18 (first and last row 37 / 37 and 17 / 17). No set changed. (The P10c3 entry gave 38 for the wave-1 tuning rows; my scorer counts one less in both versions.)
- The 4 lost files (9f650f61, ab18c2ed, d1a9e2a9, e938f698) are one form: the centralised budget of the Secretariat General of the Government. The header block (rows 13-19, with a code row) has no data rows. The data are 2-row blocks (`I` and `II` rows with 0.0) split by blank rows, 185 to 626 blocks. The loss is right: v2 gave a 2-row junk table at confidence 0.15. Not fixed. A "form" rule that joins the blocks is a possible later task.
- 01c84946 (the example of the brief) keeps `long_header_text` with the 120 limit because one leaf cell has 135 characters. 113 of the 128 remaining multi-row cases have a leaf of 122-135 characters, so the multi-row limit is 160. I chose 160 after I saw these 113 cases; they were not labelled. Cost: a really long header cell of 125-160 characters is not penalised in a multi-row header.
- Tier sizes (tables). v3: A 10,192 / B 3,271 / C 3,067 (v3 parse, v3 rules). v4 parse with the P12a rules: A 10,373 / B 3,332 / C 2,825. v4 with the new rules: A 8,008 / B 5,697 / C 2,825. Tier A falls by 22.8% (limit 25%).
- Tier-A precision (`yes`). Strict labels: `yes` = header and every column right; `partly` = usable with one defect (text amounts, blank cells that a merge should fill, a lost header cell, damaged letters); `no` = unusable.
  - Hold-out, before the new rules: 26 of 50 (52%); 7 `no`, 17 `partly`. After: 26 of 32 (81.3%), 1 `no`, 5 `partly`. **The 90% target is missed.** All 26 `yes` tables stay in tier A. `yes` or `partly`: 31 of 32 (97%).
  - Tuning, after the re-check: before 73 of 104 (70%); after 73 of 81 (90.1%). 0 `yes` tables leave tier A. Re-checked rows: 61 and 98 of `labels-kinds.csv` changed from `yes` to `partly` (damaged letters in the names). The 100 table ids exist in v4 unchanged. Kind and tier changed for 6 of them (3 A to B, 3 B to C), all `partly`.
  - Remaining hold-out failures in tier A: a column of dashes typed as text (`suma_fen_lei`), sub-total rows with a word after `total` (`TOTAL CHELTUIELI ...`) that `_total` does not mark, a column of integer amounts as text, dates as columns (2 columns), a 3x3 metadata block, one `TOTAL VENITURI` row not marked. I did not tune on them.
- Rules (tier B): 2 or more header cells such as `c_91` (digits only after 1-2 letters); a `?` or U+FFFD inside a word of a header; a `col_N` column that holds data (30% filled, not a counter, not one note); a text column of amounts (80% or more are 3+ digit amounts or a dash; one amount at least); a text column among the first 3 that is under 40% filled (a merged cell not filled down). Tables out of tier A by rule: blank lead 845, amounts as text 553, lost header 510, data-like header 370, damaged letters 80. Kind `layout`: 5 or more column headers with a period (year, quarter, month; `parse_period` on the source text): 17 tier-A tables, 0 on the hold-out. The plain name rule found 0 on v3.
- Series keys: SHA-1 (10 hex characters) of organization, sheet key, table index and the title words that all members share. Same key if a member joins with the same title words (test). A v3 enrich run with the new code (scratch copy) gave 552 series; 540 keep the key on v4 (97.8%), 539 with the same member count. v4: 569 series, 10,445 members.
- Content hash (sum of the row hashes, row order does not count, `_total` left out). v4: 271 members are `duplicate_of` an older member (same period, same rows); 2,750 members have `repeated_content` (a later period with the rows of an earlier period; 3 or more rows). Duplicate periods that stay: 2,013 (from 2,394 on v3). ANOFM: 2025-08 `duplicate_of` the older file, 2025-11 `repeated_content`.
- Type conflicts: 6,035 series columns; 327 have two or more types among the members; 217 end as text. ANOFM columns are BIGINT.
- Materialized series: 90 series with 30 or more members (7,007 members), 74 MB. First rows call on the largest series (408 files, 2.4 M rows): 0.38 s (v2: 6.8 s; v3 lazy view: not measured); the second call 25 ms.
- Enrich timings (Mac, NAS): cold 414 s (first run, parse running at the same time; 1,250 s when the Parquet files were not in the disk cache), with 118-148 s for the series files; second run with the cache 66 s (classify 1.3 s, series files skipped). A change of the feature code takes 75 s more.

**Hard**
- The first v4 parse ran with the 120-character limit for multi-row headers; I saw the 113 cases of 122-135 characters and parsed again (26 min, with the enrich run in parallel).
- `data_names` as `^[a-z]{1,2}_\d+` fired on `c_25_29_ani` (age groups "25 - 29 ani"). The rule needs digits only after the letters. Found on 2 tuning `yes` tables.
- The API sandbox allows only `tables/`; the series files need `series/` in `allowed_directories`.
- I labelled the hold-out with a stricter view than the P12a labels (text amounts and unfilled merged cells count as `partly`). So 52% before is not the 74% of P12a. I re-labelled the 2 rows of the tuning set that conflict.

**Decided**
- Series key without the column names: the title words and the sheet key are stable when columns drift. Cost: two series with the same title words and sheet but different columns collide; then the oldest member's column names go into the hash (a third one gets a counter). I did not count the collisions; the 569 keys of v4 are all different (primary key of `series`).
- Cache key (source sha256, parser version, table id, rows, columns), not a hash of the Parquet file. Cost: a parser change without a version bump gives stale features. The content hash and the series files use the same key. A change of `analyse` needs `FEATURE_VERSION`.
- `repeated_content` marks every later period with the rows of an earlier period, not only the next one. 2,750 is a high count; it holds many weekly tables of 4-9 rows (Programe Europene) that repeat. P13 should filter by size.
- Materialize in `enrich-catalog.py` and read in `api.py`; the SELECT logic exists twice (lazy view and file writer). Cost: two places to change. The alternative (a shared module) needs a new file.
- Hold-out used once; tuning set used for all rules. The period rule (5 columns) was added after the hold-out measure; it moved no hold-out table.

## 2026-12-07 — Opus review of P10c3 and P12a; API on v3

**Done**
- Accepted parser v3 (v0.29.0). The owner's API on port 8010 serves v3 now. It runs from a clean worktree of the last commit (`scratchpad/ckan-head`), so that an agent's half-done edit cannot break it.
- Accepted P12a with a known miss (v0.30.0). Ran all tests: API 23, enrich 9, parser 25, explorer JS 9; all pass. No HTML sinks and no inline style in the explorer.
- Checked in Chrome on port 8011 (v3 data):
  - The unemployment table of 2026-02 shows the "total" mark. "Ascunde rândurile de total" gives 42 of 43 rows and `_totals=exclude` in the URL. Dolj comes first, not "Total".
  - Series 76 (ANOFM "Şomajul înregistrat", 21 files, 2024-11 to 2026-06) gives Dolj for each month. No console errors.
- Small fixes by Opus: the series view escapes the period, period source and table id literals; the dataset list caption no longer says "primele 1".
- Wrote the brief `docs/briefs/P12a2-tier-precision.md`.

**Hard**
- Series ids are sorted numbers and change between runs. Series 55 was ANOFM on v2 and an ANL payments series on v3, so the agent's links opened the wrong series. P12a2 makes the ids stable.

**Decided**
- **P12a is accepted, but tier A is not ready for the MCP default.** The hold-out gives 23 of 31 (74%) against the target of 90%. The infrastructure is right; the rules need a second round on v3 with a fresh hold-out. Cost of waiting for the fix before the commit: the wave-2 parse would wait too.
- **One brief for the follow-ups (P12a2), with parser v4.** The number fix, the header penalty fix and the tier rules must be in before the wave-2 parse. One run measures them together.
- **Sizes for the tier rules, on v3:** 1,032 tier-A tables have a `col_N` column, 415 have names like `c_<digits>`, 32 have a `?` inside a word. A name alone is not a reason: a `col_N` column with row numbers is harmless.
- **Materialize the large series.** The 408-file view took 6.8 s on the first rows call. One Parquet per series with 30 or more members is simple, and the MCP server will query series often.
- **Data-quality facts for P13**, seen in the ANOFM series: 2025-08 is published twice with the same values (two datasets); 2025-10 and 2025-11 have the same numbers. P12a2 detects both cases with a content hash.
- **Not a bug:** the series list filter is `org`, the same name as on the other routes.

## 2026-12-07 — P12a kinds, tiers, series with header drift, `_total` (Sonnet)

**Done**
- `enrich-catalog.py` (new) writes `enrich.duckdb` (`table_class`, `series`, `series_members`, `series_columns`), `review-kinds.csv` and `review-series.csv` next to `catalog.duckdb`. 4 minutes on v2 (233 s) and v3 (165 s); no network.
- Series join tables of one organization when 60% or more of their columns match (names without diacritics, years and months; Romanian plural and article endings cut; match at 0.85, token overlap or string similarity), one sheet key and one table index, and dataset titles with 50% token overlap. `series_columns` maps each member column to the canonical name (the most frequent form; the newest member breaks a tie).
- `api.py`: `kind`, `tier`, `series_id`, `translation_of` on tables; filters `tier=` and `kind=`; `/v1/series`, `/v1/series/{id}`, `/v1/series/{id}/rows`, `/v1/series/{id}/columns/{name}/values`; view `s_<id>` made on first use (one SELECT for each member over its Parquet file, UNION ALL BY NAME; missing column is NULL); `_totals=include|exclude|only`; `_total` shown as a system column. Without `enrich.duckdb` the API runs as before (an empty in-memory copy of the tables).
- Explorer: tier and kind tags, the series link on the table page, `series.html` (members, columns, grid), a tier filter and a "Serii" tab on the search page, totals rows marked "total", checkbox "Ascunde rândurile de total".
- Tests: 9 in `tests/test_enrich_catalog.py`, 23 in `tests/test_api.py`, 9 in `tests/explorer.test.mjs`; all pass.

**Measured (v2, 16,538 tables)**
- Kind x tier: data A 9,026 / B 1,733 / C 223; lookup A 637 / B 157 / C 5; layout B 1,896 / C 192; text B 36 / C 4; fragment C 2,629. Tier A 9,663 (372 MB Parquet), B 3,822 (58 MB), C 3,053 (329 MB).
- Labels (100 tables, seed 7, stratified by format; `data/data.gov.ro/spike-p10a/labels-kinds.csv`): tuning rows 1-60: kind 54/60, tier A `yes` 26/28 (93%). Hold-out rows 61-100: kind 35/40, tier A `yes` 23/31 (74%), so **the 90% target is missed**. Hold-out failures: header taken from a data row (2), lost header cell (`col_2`, 2), damaged encoding (1), period columns (quarters) not seen as layout (1), tiny summary tables (2).
- v3 (16,530 tables): tier A 10,192 (379 MB), B 3,271, C 3,067 (16 MB: wide sparse tables went to notes). Layout falls from 2,088 to 1,372 because `_total` replaces the totals guess.
- Series v2: 507 series, 9,593 members, 210 cross-dataset series (6,027 members), 99.1% of members with a strong period (89 `created`), 2,148 `duplicate_period`. v3: 552 series, 10,204 members, 2,394 duplicates.
- Join labels (30 weak joins, `labels-joins.csv`): 27 yes, 3 no (90% precision). The 3 wrong joins have scores 0.60 to 0.73.
- Periods on the 100 labels: 92 of 92 right to the month (the labels of rows 1-60 stop at the month, rows 61-100 keep the day).
- ANOFM: four series of 18 to 21 files each over 2024-11 to 2026-06 (`s_55` is the county table with counts and rates). API: Dolj by month, 21 rows in 25 ms.
- API times: view build 0.15-0.2 s for 18-21 files, 1.0-1.6 s for 112-173 files, 3.7 s for 408 files; rows call 25 ms on `s_55`, 0.1 s on the 100-170 file series, 6.8 s on the 408-file series (first call after the build).

**Hard**
- 7 minutes of three full runs went to the first series rule: the same period for a whole workbook (sheets without period words), and one series for all 600 blocks of a sheet. Fixed with the table index and the sheet key (words, digits kept) in the unit key, and the sheet name first when a file has several members.
- Garbled headers (`jude`, `popula_ie` for `județ`, `populație`) did not match until the stem kept 4 letters and the similarity ignored underscores.
- ANOFM `numar_total_someri` has the text `" 20,406 "` in the first month, so the whole column is text in the series view. The type rule works as designed; the cause is in the parse.

**Decided**
- The hold-out is not tuned on. Cost: the 90% target stays missed; the alternative would make the measure worthless.
- A period can be a day (`YYYY-MM-DD`) when the source text has a full date. The brief lists only year, month, quarter and semester. Cost of month only: daily files (ANRSC payments) all get `duplicate_period`.
- BIGINT with DOUBLE gives DOUBLE and DATE with TIMESTAMP gives TIMESTAMP; any other conflict gives text. The brief says text for every conflict.
- Tier B also holds: tables with `ambiguous_number`, columns of numbers as text with thousands separators, and tables with 5 or more date columns (kind `layout`). Tuned on rows 1-60.
- A lookup needs 5 or more rows and a code column in the first two columns that is not a row counter.
- Series id is a number in sorted order; it changes when the data changes. A stable id needs a hash of organization, sheet key and title key.
- Wide tables (over 100 columns) lose the totals mark in the grid, because `_columns` does not list `_total`.
- `labels-joins.csv` is a second file in `spike-p10a/` (the brief names only `labels-kinds.csv`).

## 2026-12-07 — P10c3 parser v3 on wave 1 (Sonnet)

**Done**
- `parse-tables.py` is v3 (`PARSER_VERSION = 3`). Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v3/`; v1 and v2 are untouched. 5 new tests in `tests/test_parse_tables.py` (25 in all, all pass). `tools/compare-datapusher.py` needed no change.
- `_total`: boolean column in every Parquet table (ANPM too). True on the last row when the old totals rule fires, and on a row whose first text cell is `total`, `total general` or `totaluri` (case, diacritics and a trailing `:` ignored). No row is removed. New catalog column `tables.total_rows`. Wave 1: 3,736 rows in 3,407 tables (the old rule alone gave 2,917 tables with `totals_row`).
- Merged cells: a merged range that starts on a data row fills its value into the empty cells of the range below it (all columns of the range). Issue `merged_cells_filled`: 1,945 tables. Natura Tranzactiei (a48d3f4c, tables 2/0 and 2/1): rows with an empty first column 12 of 21 in v2, 0 of 21 in v3 (the brief said 15; I counted 12 in the v2 Parquet).
- Code row as header: rule C in `merge_blocks` joins a text-only block (4 rows or fewer) to a following block that starts with a code row. `analyse_block` takes the text rows above the code row as the header (up to 3 rows) and keeps the codes in `columns.notes`. Text rows between a header and a code row now join the header too. A header of bare letters in order (`A B`) counts as a code row. With no header above, the table stays with issue `code_row_header`, penalty 0.3 and a cap of 0.5.
- Wide sparse tables: with a header and 50 or more columns, a column with a blank header and at most one value goes to the table notes as `position: value`, then is dropped. Issue `sparse_columns_dropped`: 86 tables.
- Wave 1, v2 against v3. Status: ok 5,712 / 5,708; no_table 41 / 45. Real format ok: xlsx 3,665 / 3,665; xls 1,324 / 1,320; ods 87 / 87; text 636 / 636. Tables 16,538 / 16,530; data rows 8,488,979 / 8,488,834. Confidence 0.9 or more 7,979 / 7,930; 0.7-0.9 3,919 / 3,862; 0.5-0.7 2,764 / 2,770; under 0.5 1,876 / 1,968. Parquet 759.8 MB / 449.5 MB. Run time 1,146 s / 1,128 s.
- Code-row headers (Opus count script): v2 164 (all at 0.7 or more); v3 0. Letter headers (`A, B`): 4 / 4, all with `code_row_header` and confidence 0.3 in v3. Tables with 100 / 200 / 1,000 or more columns: 120 / 88 / 69 (max 16,373) in v2; 42 / 10 / 0 (max 285) in v3.
- Labels (header first row; first and last row in brackets). Spike files re-run with the v2 code of HEAD and with v3, same result: `labels.csv` 34 of 40 (32) / 34 (32); `labels-holdout.csv` 10 of 12 (8) / 10 (8); wave-1 tuning 38 of 40 (38) / 38 (38); wave-1 hold-out 18 of 20 (17) / 18 (17). No set got worse. The same files are wrong in both versions.
- DataPusher classes (1,475 resources), v2 / v3: same 878 / 822; DataPusher took a code row 88 / 103; wrong code page 79 / 79; ours joined an extra row 90 / 91; duplicate names 4 / 4; no table 20 / 20; other, overlap 0.5 or more 159 / 160; other, under 0.5 157 / 196.

**Hard**
- The saved `spike-v2` catalog is older than the final v2 code (it has 33 and 9 on first-and-last, the HEAD code gives 32 and 8). I compared v3 with a re-run of the HEAD code. Two files (f7726bbc, c53f7027) get a header on 2 rows in v3 (`Valoare | %` under a merged header). `labels.csv` has no `header_last` column, so the score reads them as one row. Both are real two-row headers.
- Confidence under 0.5 grew by 92. 109 tables fell from 1.0 to 0.45: v2 took `C0 C1 ...` as the header at 1.0; v3 takes a 2 or 3 row header with a long merged super-header, so `long_header_text` fires. The v3 names are the right ones (example 01c84946: `cancer ovarian ... / panelul de teste nr. 1`). The penalty is harsh here. Not changed.
- 4 files lose their only table (9f650f61, ab18c2ed, d1a9e2a9, e938f698): v2 gave a 2-row table at confidence 0.15 (transposed, junk). Rule C joins the header block to the code-first block, and the join has 0 data rows. Open in the backlog.
- DataPusher "same" fell by 56: DataPusher took the code row too, and v3 now takes the real header. 15 of them are in the class "DataPusher took a code row (ours better)", 39 in "other, under 0.5".
- The 10 tables with 200 or more columns: 4 have no header (50-70 rows, confidence 0.1 or less; the rule needs a header); 6 have a header and 179 blank-header columns that hold real values (769 rows, more than one value each).

**Decided**
- The sparse rule starts at 50 columns, not at 1. Cost of the alternative: a stray value in a normal table would leave the table, and the confidence of tables far from the target would change. Cost of the threshold: a wide table of 49 columns keeps its stray columns.
- A merged range fills all its columns, not only the first. Cost of the alternative: a 2-column merge would fill one column and leave the other empty.
- `_total` is in the Parquet only, not in the catalog `columns` table, and `tables.columns` does not count it. Cost of the alternative: every consumer of `columns` would count one more column; the cost now is that the API and explorer must add `_total` themselves (P12a).
- A total row is judged on the source row, before the merged fill. Cost of the alternative: a filled category such as `Total` would mark every row of the range.

## 2026-12-07 — P12 design: MCP server for data.gov.ro (Opus)

**Done**
- The MCP endpoint of `api.py` works with a real client (`mcp` SDK, streamable HTTP): `search_tables` 58 ms, `describe_table` 6 ms, `run_sql` 41 ms.
- Design `docs/specs/P12-mcp.md`; briefs P10c3 (parser v3) and P12a (kinds, tiers, series).
- Measured on the v2 parse of wave 1: 10,219 of 11,898 tables at confidence 0.7 or more are in 1,201 series (same dataset, same columns; up to 611 files). 2,918 tables keep a totals row. 20 search hits take 26 KB. Tables at confidence 0.7 or more, under 200 columns, with 3 or more rows: 11,533 tables, 409 MB of 760 MB.
- Owner example `anexa-1_2025.xls` (a48d3f4c): 6 good lookup tables (transport, countries, counties, NC8 2024 and 2025), "Natura Tranzactiei" half right (header `A | B`, merged cells not filled down, 15 of 21 rows with an empty category, flagged as a two-column dictionary at 0.6), English copies as separate tables.

**Decided**
- The first public version serves tier A only (owner: limit the datasets rather than upgrade the server). Cost of serving all tables: more disk and more wrong answers.
- Kinds and tiers by rules, measured on 100 new labels. Cost of an LLM per table: paid calls that need the owner's yes.
- Series and kinds in a separate catalog step, not in the parser: series need the whole catalog. Cost of the alternative: a 20-minute re-parse for each rule change.
- The MCP query refuses arithmetic on `ambiguous_number` columns and leaves totals rows out by default. Cost of the alternative: wrong sums in answers that look certain.

## 2026-12-07 — Opus review of P10c2, P11a and P11b

**Done**
- P10c2 accepted. Checked in the v2 catalog: ANOFM `rata.csv` gives 6130 unemployed for Alba (BIGINT, `ro_thousands`) and 4.03 for the rate (DOUBLE, `ro_decimal`); the MS payment file 26ec1788 has the header `ARTICOL, DATA PLĂŢII, SUMA - LEI -, EXPLICAŢII` plus a `section` column; 84784ae1 (years as header) now has a table. 20 parser tests pass.
- P11a and P11b accepted after a check in Chrome at 1054 px and 406 px: search, table page from a shared URL with filters (188 rows, equal to the API), sort, paging, SQL from a URL (10 rows in 13 ms), the 16,373-column table (no freeze; grid of 100 columns with a notice), one-line cells that open on a click, date filter (132 rows, equal to the API), Romanian example names. No console errors on any page, so the CSP blocks nothing of our own.

**Hard**
- A code row as the header (`C0, C1, … C4=C2+C3`): 206 tables in v1, 164 in v2, all with confidence 0.7 or more. v2 is better overall, but 4e9e71f5 (a brief example) got worse: v1 took the real header with confidence 0.55; v2 takes the code row with confidence 1.0. Measured with a regex over `columns.source_text` (script in the session scratchpad).
- The window resize of the browser tool worked only in a new window. The first P11a check at 360 px did not happen; the P11b check ran at 406 px.

**Decided**
- v2 replaces v1 as the API input. Cost of waiting for the code-row fix: the API keeps 360 fewer good files and the wrong numbers of v1.
- The 1,356 headerless tables (confidence 0.3 or less) lower the share of tables at 0.7 or more (79% to 72%). This is expected: they are new tables, not worse ones. The explorer shows them with the "de verificat" tag.

## 2026-12-07 — P11b explorer fixes after the browser review (Sonnet)

**Done**
- API: `_columns=a,b,c` on the rows endpoint, JSON and CSV. An unknown name gives 400. The MCP `query_rows` tool is unchanged (the function takes the new argument; the tool does not pass it). Tests: `test_rows_columns_param`, `test_rows_date_compare` (18 API tests, all pass); the second fixture table has a DATE and a TIMESTAMP column now.
- Grid: with more than 100 columns, the grid asks for the first 100 (`_columns`), renders 100 and shows a notice with the real count. The CSV link and the API tab keep all columns.
- SQL page: the answer is below both columns, at full width. Example names are in Romanian (map by example key; the English summary is the fallback).
- Cells: one line, maximum width 20 rem, ellipsis. A cell with more than 30 characters has the full text in `title`, takes focus, and expands on a click or on Enter (`aria-expanded`).
- Counts in running text use the Romanian separator (`fmtInt`: 14.580). Cell values stay as they are. This covers the head line, the status line, the search page, the dataset page, the SQL row count and the counts in the select lists.
- Date filter: DATE and TIMESTAMP columns have two `type=date` fields: "după" (`__gt`) and "înainte de" (`__lt`). Both bounds are exclusive. The API compares a text date with a DATE or TIMESTAMP value correctly (tested, including a time of day); no API change was needed.
- Node tests: 7 (3 new: column cap, thousands separator, date columns and filters). `node --check` is clean on all JS files.
- Measured (v1 output, port 8011, table `9ccb0476-.../4/0`, 16,373 columns, 100 rows): full answer 2.5 s and 8.4 MB; with `_columns` of 100 names 0.65 s and 74 KB. CSV of 10 rows with 100 columns 0.62 s.

**Hard**
- The v2 output was not usable: `parse-tables.py` was running and held the lock on `data.gov.ro-parsed-v2/catalog.duckdb`. I used the v1 output (`data.gov.ro-parsed`; it has 78 tables with 200 or more columns, widest 16,373).
- Checked with a scripted fake-DOM test (scratch, not in the repo): the cell toggle by click and by Enter. The CSS for dark theme: the project CSS uses only design-system tokens, which the design system redefines for `prefers-color-scheme: dark` and `data-g2-scheme`.

**Decided**
- The cap is in the page (100 columns, constant `MAX_COLS`), not in the API. Cost of the alternative: an API default would break clients that expect all columns.
- Date bounds stay exclusive, as the brief says (`__gt`, `__lt`). Cost of the alternative: an inclusive operator in the API.
- The columns tab ("Coloane") still lists all columns of a very wide table (16,000 rows). Not changed: not in the brief.

**Not checked (no browser)**: 360 px layout, dark theme, focus order, clipboard, CSV download, the `<select>` swap, the layout of the two date fields in a narrow column, the look of the ellipsis and the expanded cell.

## 2026-12-07 — P11a data explorer, first round (Sonnet)

**Done**
- `explorer/`: four pages and 8 JS modules, with the gov2 design system v0.19.2 copied without edit (`explorer/assets/gov2/`). Pages: search (`/`), dataset (`dataset.html?name=`), table (`table.html?id=`; tabs Date, Coloane, API, SQL), SQL (`sql.html?q=`). No CDN, no npm package, no inline script, no inline style.
- `api.py`: serves `explorer/` at `/` (mounted last), with the Content-Security-Policy on explorer responses only (a small ASGI middleware). Four additions: `GET /v1/organizations`; `column_names` (first 8) in `/v1/tables` items; title matches first in `/v1/tables` and `/v1/datasets`; `GET /v1/tables/{rid}/{sheet}/{table}/columns/{name}/values`. One extra, small addition: `organization_name` (slug) in table items and in `/v1/dataset`, for the breadcrumbs. Each new route is in `/docs` with a summary, a tag and examples.
- Tests: `tests/test_api.py` 16 tests (9 old, 7 new), all pass. `tests/explorer.test.mjs` 4 tests (3 named in the brief and one for cells and links), all pass. `node --check` is clean on every JS file.
- Measured on the wave-1 output (v1 parse, port 8011): startup 102 s (the owner API on port 8010 ran at the same time; the brief says about 40 s). Values endpoint: school network `judet_pj` 255 ms first call, 7 ms after; `denumire_lunga_unitate` 24 ms; largest table (184,584 rows) `descriere_comerciala` 132 ms first call, 11 ms with `q`. `/v1/organizations` 7 ms. `/v1/tables?q=scoala` 0.8 s (column scan); `q=retea` 44 ms.
- A fake-DOM smoke test (scratch script, not in the repo) ran each page module against the live API. It checked: result text, sort click (pushState, `aria-sort`), a typed filter (replaceState after 300 ms, a refreshed row count), and the value list swap to a `<select>` on focus for a column with 3 values.

**Hard**
- `/v1/organizations` gave `mdrap` twice: one slug has two titles in the catalog (the ministry was renamed). Fixed: group by slug and take `max(title)`. The two titles are not merged by date; the longer name wins by sort order, not by being newer.
- The table id in the URL: `URLSearchParams` wrote `%2F`. The id is now written with plain slashes. A column that is called `id` is a filter when it comes after the table id.
- A nested list passed to the DOM helper printed `[object Object]` in the SQL source line. The helper now flattens all levels.

**Decided**
- A value list loads on focus of a text filter field. With 30 distinct values or fewer, the field becomes a `<select>` only if the field is empty. Cost of the alternative (always a select, or a datalist): one request for each column when the grid opens (up to 72).
- Date and timestamp columns have a "contains" text filter, not `<`/`>`. Cost of the alternative: a date picker or format rules; not in this round.
- CSV from the page has the API limit of 1,000 rows. The page says so. Cost of the alternative: a streaming CSV endpoint.
- The confidence tag has two words: "sigur" (0.7 or more) and "de verificat" (under 0.7), with the number. One word for each state, as the checkbox "Doar tabele sigure (0.7+)" asks.
- The columns tab of the search groups items by name on the current page of 100 columns only. A global group-by needs a new endpoint (P11b).
- Tabs are links with `_tab=` in the URL (the design system has no tabs component); the style is in `explorer.css`.

**Not checked (no browser)**: layout, sticky header and filter row in a scroll box, dark theme, 360 px width, focus order, the clipboard, the CSV download, the `<select>` swap when it replaces a focused field, and the CSP in a real browser (fonts, module scripts).

## 2026-12-07 — P10c2 parser round 2 on wave 1 (Sonnet)

**Done**
- `parse-tables.py` is v2 (`PARSER_VERSION = 2`). Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v2/` (v1 stays untouched). New: `tools/compare-datapusher.py`, 9 new tests (20 in `tests/test_parse_tables.py`, all pass), 60 labels in `data/data.gov.ro/spike-p10a/labels-wave1.csv` (columns as `labels.csv`, plus `header_last`; first 40 rows tune, last 20 hold out).
- Fixes: section rows (new column `section`, filled down; 1,385 tables); code rows (`columns.notes`; 779 tables); blank row between header and data (merge rule B); years as header text; title row of 2 cells; blank-cell fill only over data; headerless block stored (1,356 tables); CSV reader with explicit delimiters, `strict_mode=false`, and a Python `csv` fallback; sub-header row (`EURO | LEI`); Romanian numbers; typed cells are stripped before the Parquet write (fixes the 2 conversion errors, `22.187\xa0`).
- Wave 1, v1 against v2: `ok` 5,352 against 5,712; `no_table` 367 against 41; `error` 34 against 0. Tables 14,580 against 16,538; data rows 8.34 M against 8.49 M. Run time 1,089 s against 1,335 s (the last run shared the CPU with a diagnostic script; an earlier full run took 1,146 s). Parquet 746.8 MB against 759.8 MB. Confidence 0.9 or more 7,600 against 7,979; 0.7-0.9 3,860 against 3,919; 0.5-0.7 2,589 against 2,764; under 0.5 531 against 1,876 (1,356 are headerless tables). Files with a table at 0.7 or more 4,529 against 4,532. Tables over 100 / 200 / 1,000 columns: 80 / 78 / 69 (max 16,373) against 120 / 88 / 69 (max 16,373).
- Labels, header first row (right of total): `labels.csv` 34 of 40 against 34 of 40 (spike files, v1 re-run on the spike 34); `labels-holdout.csv` 10 of 12 against 10 of 12; `labels-wave1` tuning 36 of 40 against 38 of 40; hold-out 17 of 20 against 18 of 20. With first and last row: tuning 32 against 38; hold-out 13 against 17. No set got worse.
- DataPusher classes (1,475 resources), v1 against v2: same 855 / 878; DataPusher took a code row 85 / 88; wrong code page 79 / 79; ours joined an extra row 99 / 90; duplicate names 1 / 4; no table 123 / 20; other 233 / 316. The 90 joins in v2 are sub-header joins that the labels confirm (80 are `suma fen / euro`, 10 are `credite bugetare / initiale`). The script cannot tell a right join from a wrong one.
- Causes of the 123 files with no table (v1), found by switching each fix off: blank row between header and data 79; CSV error 16 (v1 sniff, v2 reads them); year header 8; headerless block only 5; the other 13 had a table on a later sheet; still no table 2. For all 401 v1 failures: blank row 169, headerless only 134, still no table 35, CSV 32, year header 26, other 2, HTML or DOCX 3.
- Romanian numbers: 798 columns `ro_thousands`, 337 `ro_decimal`, 4 `ro_percent`. Of the 549 CSV columns that were DOUBLE in v1 (261 files): 183 columns (102 files) become BIGINT with the right value (`6.130` is 6130); 229 columns (103 files) become text with the issue `ambiguous_number`; 137 stay DOUBLE (dot decimals, no comma decimal in the file).

**Hard**
- Confidence: under 0.7, 3 of 15 files have a wrong header (first and last row); at 0.7 or more, 1 of 44 (86c196fe). v1 on the same labels: 4 of 12 and 8 of 44. The 0.7 line still works as a flag, but the review list is long (4,642 tables). No new penalty: 60 labels do not support one.
- Parquet is 39% of the source (v1 and v2). Cause: 88 tables with 200 or more columns (up to 16,373; 69 have over 1,000) hold 315 MB of the 760 MB, from 39 MB of source. One stray row fills each column of a sheet, so the blank-header columns are not empty (rule 5 drops only columns that are empty). The other 16,450 tables: 445 MB from 1,887 MB (24%). The median table is 3.7 KB and 14,639 tables are under 20 KB (69 MB), so small files are not the cause. By format: xlsx 63% (the 88 tables), xls 9%, CSV 23%, ods 49%. Not changed in this round.
- The wide tables stay in v2 (69 over 1,000 columns, as in v1). Rule 5 drops a column that is blank in the header and empty in all data rows. In these sheets one stray row has a value in every column, so no column is empty (943,342 columns have a blank header and one value or none). The rule needs "at most one value" to remove them; the brief did not say so. Not changed.
- The sub-header rule came after the first full run, and I read the hold-out files before it. Its origin is two tuning files (b563990d, 269e7ae3). First version: it joined a stray 2-cell row in the hold-out file 4fc55c5c; a lower limit of 20% of the table width fixed that. Hold-out result with the rule: 18 of 20 on the first row, 17 of 20 on first and last row; the hold-out gain of the rule is one file (aa53cc01), so treat it as tuned.
- 1e352eb7 and c7ab531f stay wrong (hold-out). 86c196fe and 9a3a94b5 stay wrong (tuning).

**Decided**
- The cap is in the page (100 columns, constant `MAX_COLS`), not in the API. Cost of the alternative: an API default would break clients that expect all columns.
- Date bounds stay exclusive, as the brief says (`__gt`, `__lt`). Cost of the alternative: an inclusive operator in the API.
- The columns tab ("Coloane") still lists all columns of a very wide table (16,000 rows). Not changed: not in the brief.

**Not checked (no browser)**: 360 px layout, dark theme, focus order, clipboard, CSV download, the `<select>` swap, the layout of the two date fields in a narrow column, the look of the ellipsis and the expanded cell.

## 2026-12-07 — P11a data explorer, first round (Sonnet)

**Done**
- `explorer/`: four pages and 8 JS modules, with the gov2 design system v0.19.2 copied without edit (`explorer/assets/gov2/`). Pages: search (`/`), dataset (`dataset.html?name=`), table (`table.html?id=`; tabs Date, Coloane, API, SQL), SQL (`sql.html?q=`). No CDN, no npm package, no inline script, no inline style.
- `api.py`: serves `explorer/` at `/` (mounted last), with the Content-Security-Policy on explorer responses only (a small ASGI middleware). Four additions: `GET /v1/organizations`; `column_names` (first 8) in `/v1/tables` items; title matches first in `/v1/tables` and `/v1/datasets`; `GET /v1/tables/{rid}/{sheet}/{table}/columns/{name}/values`. One extra, small addition: `organization_name` (slug) in table items and in `/v1/dataset`, for the breadcrumbs. Each new route is in `/docs` with a summary, a tag and examples.
- Tests: `tests/test_api.py` 16 tests (9 old, 7 new), all pass. `tests/explorer.test.mjs` 4 tests (3 named in the brief and one for cells and links), all pass. `node --check` is clean on every JS file.
- Measured on the wave-1 output (v1 parse, port 8011): startup 102 s (the owner API on port 8010 ran at the same time; the brief says about 40 s). Values endpoint: school network `judet_pj` 255 ms first call, 7 ms after; `denumire_lunga_unitate` 24 ms; largest table (184,584 rows) `descriere_comerciala` 132 ms first call, 11 ms with `q`. `/v1/organizations` 7 ms. `/v1/tables?q=scoala` 0.8 s (column scan); `q=retea` 44 ms.
- A fake-DOM smoke test (scratch script, not in the repo) ran each page module against the live API. It checked: result text, sort click (pushState, `aria-sort`), a typed filter (replaceState after 300 ms, a refreshed row count), and the value list swap to a `<select>` on focus for a column with 3 values.

**Hard**
- `/v1/organizations` gave `mdrap` twice: one slug has two titles in the catalog (the ministry was renamed). Fixed: group by slug and take `max(title)`. The two titles are not merged by date; the longer name wins by sort order, not by being newer.
- The table id in the URL: `URLSearchParams` wrote `%2F`. The id is now written with plain slashes. A column that is called `id` is a filter when it comes after the table id.
- A nested list passed to the DOM helper printed `[object Object]` in the SQL source line. The helper now flattens all levels.

**Decided**
- A value list loads on focus of a text filter field. With 30 distinct values or fewer, the field becomes a `<select>` only if the field is empty. Cost of the alternative (always a select, or a datalist): one request for each column when the grid opens (up to 72).
- Date and timestamp columns have a "contains" text filter, not `<`/`>`. Cost of the alternative: a date picker or format rules; not in this round.
- CSV from the page has the API limit of 1,000 rows. The page says so. Cost of the alternative: a streaming CSV endpoint.
- The confidence tag has two words: "sigur" (0.7 or more) and "de verificat" (under 0.7), with the number. One word for each state, as the checkbox "Doar tabele sigure (0.7+)" asks.
- The columns tab of the search groups items by name on the current page of 100 columns only. A global group-by needs a new endpoint (P11b).
- Tabs are links with `_tab=` in the URL (the design system has no tabs component); the style is in `explorer.css`.

**Not checked (no browser)**: layout, sticky header and filter row in a scroll box, dark theme, 360 px width, focus order, the clipboard, the CSV download, the `<select>` swap when it replaces a focused field, and the CSP in a real browser (fonts, module scripts).

## 2026-12-07 — P10c2 parser round 2 on wave 1 (Sonnet)

**Done**
- `parse-tables.py` is v2 (`PARSER_VERSION = 2`). Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v2/` (v1 stays untouched). New: `tools/compare-datapusher.py`, 9 new tests (20 in `tests/test_parse_tables.py`, all pass), 60 labels in `data/data.gov.ro/spike-p10a/labels-wave1.csv` (columns as `labels.csv`, plus `header_last`; first 40 rows tune, last 20 hold out).
- Fixes: section rows (new column `section`, filled down; 1,385 tables); code rows (`columns.notes`; 779 tables); blank row between header and data (merge rule B); years as header text; title row of 2 cells; blank-cell fill only over data; headerless block stored (1,356 tables); CSV reader with explicit delimiters, `strict_mode=false`, and a Python `csv` fallback; sub-header row (`EURO | LEI`); Romanian numbers; typed cells are stripped before the Parquet write (fixes the 2 conversion errors, `22.187\xa0`).
- Wave 1, v1 against v2: `ok` 5,352 against 5,712; `no_table` 367 against 41; `error` 34 against 0. Tables 14,580 against 16,538; data rows 8.34 M against 8.49 M. Run time 1,089 s against 1,335 s (the last run shared the CPU with a diagnostic script; an earlier full run took 1,146 s). Parquet 746.8 MB against 759.8 MB. Confidence 0.9 or more 7,600 against 7,979; 0.7-0.9 3,860 against 3,919; 0.5-0.7 2,589 against 2,764; under 0.5 531 against 1,876 (1,356 are headerless tables). Files with a table at 0.7 or more 4,529 against 4,532. Tables over 100 / 200 / 1,000 columns: 80 / 78 / 69 (max 16,373) against 120 / 88 / 69 (max 16,373).
- Labels, header first row (right of total): `labels.csv` 34 of 40 against 34 of 40 (spike files, v1 re-run on the spike 34); `labels-holdout.csv` 10 of 12 against 10 of 12; `labels-wave1` tuning 36 of 40 against 38 of 40; hold-out 17 of 20 against 18 of 20. With first and last row: tuning 32 against 38; hold-out 13 against 17. No set got worse.
- DataPusher classes (1,475 resources), v1 against v2: same 855 / 878; DataPusher took a code row 85 / 88; wrong code page 79 / 79; ours joined an extra row 99 / 90; duplicate names 1 / 4; no table 123 / 20; other 233 / 316. The 90 joins in v2 are sub-header joins that the labels confirm (80 are `suma fen / euro`, 10 are `credite bugetare / initiale`). The script cannot tell a right join from a wrong one.
- Causes of the 123 files with no table (v1), found by switching each fix off: blank row between header and data 79; CSV error 16 (v1 sniff, v2 reads them); year header 8; headerless block only 5; the other 13 had a table on a later sheet; still no table 2. For all 401 v1 failures: blank row 169, headerless only 134, still no table 35, CSV 32, year header 26, other 2, HTML or DOCX 3.
- Romanian numbers: 798 columns `ro_thousands`, 337 `ro_decimal`, 4 `ro_percent`. Of the 549 CSV columns that were DOUBLE in v1 (261 files): 183 columns (102 files) become BIGINT with the right value (`6.130` is 6130); 229 columns (103 files) become text with the issue `ambiguous_number`; 137 stay DOUBLE (dot decimals, no comma decimal in the file).

**Hard**
- Confidence: under 0.7, 3 of 15 files have a wrong header (first and last row); at 0.7 or more, 1 of 44 (86c196fe). v1 on the same labels: 4 of 12 and 8 of 44. The 0.7 line still works as a flag, but the review list is long (4,642 tables). No new penalty: 60 labels do not support one.
- Parquet is 39% of the source (v1 and v2). Cause: 88 tables with 200 or more columns (up to 16,373; 69 have over 1,000) hold 315 MB of the 760 MB, from 39 MB of source. One stray row fills each column of a sheet, so the blank-header columns are not empty (rule 5 drops only columns that are empty). The other 16,450 tables: 445 MB from 1,887 MB (24%). The median table is 3.7 KB and 14,639 tables are under 20 KB (69 MB), so small files are not the cause. By format: xlsx 63% (the 88 tables), xls 9%, CSV 23%, ods 49%. Not changed in this round.
- I made the sub-header rule after the first full run. The hold-out file aa53cc01 was visible then. The two tuning files b563990d and 269e7ae3 have the same pattern, so the rule has a tuning origin. Before the rule, hold-out was 18 of 20 on the first row and 16 of 20 on the last row too; with the rule 18 and 16 (hold-out first and last: 13 against 16 is v1 against v2; aa53cc01 went from wrong to right on the last row, so the hold-out shows a gain of at most one file).
- 1e352eb7 and c7ab531f stay wrong (hold-out). 86c196fe and 9a3a94b5 stay wrong (tuning).

**Decided**
- A wrong number is worse than text (Opus must-fix): the dot decision is per sheet. A sheet with a comma decimal whose fraction is not 3 digits is a comma-decimal sheet: there `6.130` is 6130, and a column with a plain dot decimal stays text. Without comma decimals, a column that holds only `d.ddd` values stays text (`ambiguous_number`), unless one value has 2 dot groups. I excluded `1,234` (3 fraction digits) from the flag: it can be English thousands. Cost: a sheet with only `x,xxx` decimals is not flagged.
- A cell that does not parse in a Romanian number column becomes NULL when 95% of the cells parse. `-`, `n/a`, `x` are NULL and not counted. The source text of the cell is not kept; `columns.format` records the format. Cost of the alternative (keep every source text): double the column count.
- A headerless block needs 5 data rows and 2 columns. Confidence 0.3 or less. Cost: a 3-row headerless block still goes to the notes.
- The view `anpm_air_quality` stays with an absolute path, because the test of round 1 reads it from another directory. `api.py` does not use this view: it makes one view per table from `tables.parquet_path`. For a typed ANPM view, `api.py` should, in `_make_views`, create `anpm_air_quality` from the `anpm-0.parquet` paths of `cat.tables` (join the list with `read_parquet([...], union_by_name=true)`, cast `date` to timestamp and `value` to double, as `finish()` does). I did not edit `api.py`.
- Code cell rule: one letter, `c`, `co`, `col`, `field` with up to 3 digits, `a=b+c` forms, or numbers up to 3 digits that rise left to right. At least half the table width must be filled.
- A first table with a header and one data row is not a table when the sheet has another good table (86c196fe). Not changed.

## 2026-12-07 — API docs walkthrough and search without diacritics (Opus)

**Done**
- `/docs` starts with a walkthrough "From a search to the cell values": 5 steps with live links (find, describe, rows, SQL, MCP). Routes are in groups (1. Find, 2. Describe, 3. Data, Service), with a summary each. Each "Try it out" form has examples: search words, the school network and procurement ids, sort columns, and 4 SQL queries (schools by county, top buyers with CUI, procedures by type, columns of a view).
- Search folds diacritics (`strip_accents(lower(...))`) in `/datasets`, `/tables`, `/columns` and the `__contains` row filter. `q=scoala` and `q=școală` give the same 9 tables.
- Measured on wave 1: every example link answers 200; `/tables?q=scoala` 0.54 s (the fold runs over 1.26 million column rows); other searches 15-80 ms; startup 41 s (31 s before; the round-2 parser reads the same disk now). 9 API tests pass.

**Hard**
- The unemployment table (ANOFM, `rata.csv`) gives 6.13 unemployed for Alba; the file says `6.130`, with `4,03` in the same row. Parser v1 reads a dot thousands separator as a decimal point. Sent to the round-2 agent as a must-fix, with the rule: a wrong number is worse than text.

**Decided**
- The examples use fixed ids from the wave-1 output (constants at the top of `api.py`). Cost of the alternative: examples picked at startup are less clear, and a test cannot pin them.
- The unemployment table is not an example until round 2 fixes the numbers.
- Filters on rows are free query parameters, so the form cannot show them. The walkthrough and the route text give them as links.

## 2026-12-07 — Wave-1 parse and the API on real data (Opus)

**Done**
- `parse-tables.py` (v1) on the wave-1 mirror: 5,753 files in 18 min (1,089 s). `ok` 5,352 (93.0%), `no_table` 367, `error` 34 (32 DuckDB "Error when sniffing file", 2 CSV conversion errors). 27 resource folders hold no file (failed downloads); they are not in the catalog. Output: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed/`.
- `ok` share by real format: xlsx 94.4% (3,488 of 3,693), xls 88.4% (1,176 of 1,330), CSV 93.9% (601 of 640), ods 100% (87). Spike forecast for wave 1: 89%.
- 14,580 tables, 8.3 million data rows, from 689 datasets of 60 organizations. Median table: 7 columns, 40 rows. Parquet 747 MB, 39% of the 1.93 GB source (spike: 17%).
- Confidence: 0.9 or more 7,600 tables; 0.7-0.9 3,860; 0.5-0.7 2,589; under 0.5 531. So 79% of tables are 0.7 or more. 4,529 of 5,352 `ok` files have a table at 0.7 or more.
- Issues: title rows 9,963 tables, blank header cells 4,559, merged header 3,069, notes below 2,791, totals row 2,718, multi-row header 1,324.
- `api.py` on this output: startup 30.9 s for 14,580 views (USB disk). `/health` 11 ms; `/tables?q=buget` 26 ms; `/columns?q=siruta` 67 ms (33 columns); `/tables?column=cui` 0.6 s (28 tables); one `rows` call 36 ms; an SQL group-by on the school network 2025-2026 (18,022 rows) 7 ms. The SQL lock still refuses `/etc/passwd` and the catalog file.

**Hard**
- Our header equals the DataPusher header in only 44% of the 1,475 DataStore files (strict list equality); the spike gave 77%. The strict test counts trailing blank columns and "nr. crt." against "nr. crt" as different. After normalizing names, 855 are the same (58%).
- The rest cuts both ways. Ours is better in at least 164: DataPusher took a code row (`c0, c1, …`) in 85, and it used the wrong code page (`judeþ`) in 79. Ours is worse in at least 222: we joined a section row into the header in 99 (`articol / cheltuieli de personal`, MS payments), and we gave no table in 123. 233 are mixed. Script: `q-dp3.py` in the session scratchpad; round 2 makes it `tools/compare-datapusher.py`.

**Decided**
- The DataPusher header is a check, not a ground truth. It is wrong in a known 11% of these files. Accuracy needs labels: round 2 labels 60 wave-1 files before it changes the parser. Cost of the alternative: tuning to DataPusher would copy its code-row and code-page errors.
- Round 2 writes to a new folder (`data.gov.ro-parsed-v2/`). The API keeps serving v1, and the two catalogs compare directly. Cost: 0.75 GB more on geana (174 GB free).
- Startup of 31 s is acceptable on the Mac. Lazy views stay a deploy prerequisite.
- Parsed output on geana, next to the mirror, not on the Mac disk. The disk is the owner's choice for P10 data.

## 2026-12-07 — P10b wave-1 file mirror (Sonnet)

**Done**
- `mirror-files.py` and `tests/test_mirror_files.py` (6 tests). Mirror: `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/<resource_id>/<file>` plus `manifest.jsonl`.
- Selection (since 2025-01-01; csv, xls, xlsx, ods; 10 MB or less, or unknown size): 5,780 files (the plan said 5,797), 1.85 GB known bytes, 363 of unknown size. Dry-run count was under the 6,500 cap.
- Result: 5,753 ok, 1.93 GB on disk (1.8 G by `du`); 21 `too_large` (unknown size, over 10 MB; they belong to P10x); 3 `error` (2 read time-outs, 1 DNS failure on anpm.ro); 3 `http_error` (one each of 404, 500 and 503). 5,742 requests in the full run, plus 20 in the test run and 1 stalled request. Download time about 1 h 45 min (15:39 to 17:22 UTC), at 0.5 s sleep.
- Real format from the first bytes, against the `format` field: xlsx 3,677 zip and 35 OLE; xls 1,295 OLE, 17 zip and 5 html/xml; csv 636 text, 4 zip and 1 html/xml; ods 83 zip. So 62 of 5,753 files (1.1%) differ from the label.

**Hard**
- The first run stalled on one slow server: `urlopen` timeout is per socket read, so a trickle never times out. Fix: a 300 s deadline for each file, checked while reading. The run resumed from the manifest (57 files skipped).
- The stalled file later ended as a time-out error. Retries on it cost a few minutes of the run.

**Decided**
- The http to https upgrade applies only to `data.gov.ro` hosts. Reason: external hosts may not serve https, and the tests need plain http on 127.0.0.1.
- The 20% fail-fast rule counts `too_large` as not ok, per the brief. It did not trigger.
- Request cap 6,500 is a per-run `--max-requests` option. Cost of no option: a loop with retries could pass the owner's cap.
- Opus review: `resp.read(1 MB)` blocks until a full megabyte arrives, so the deadline was checked only between megabytes. Changed to `read1(64 KB)`. A deadline hit is no longer retried; before, one dead server could cost 4 × 300 s.

## 2026-12-07 — P10d api.py, first round on the P10c spike output (Sonnet)

**Done**
- `api.py` (FastAPI, DuckDB, MCP) and `tests/test_api.py` (9 tests). Run: `python3 api.py --parsed DIR --catalog data/data.gov.ro/datasets.jsonl`. It binds to 127.0.0.1 only.
- Endpoints under `/v1`: `health`, `datasets`, `datasets/{name}`, `resources/{id}`, `tables`, `tables/{rid}/{sheet}/{table}`, `.../rows` (filters `col`, `__gt`, `__lt`, `__contains`; `_sort`, `_limit`, `_offset`, `_format=json|csv`), `columns`, `POST sql`. MCP at `POST /mcp` with `search_tables`, `describe_table`, `query_rows`, `run_sql`.
- Every data answer has a `source` block (dataset URL, resource URL, licence, `parsed_at`, `parser_version`, confidence). The CSV answer carries the same data in `X-` headers.
- Measured on the spike output (213 datasets, 268 ok resources, 515 tables): startup 1.4 s; `/tables?column=cui` 64 ms (first call; 10 ms later); one `rows` call 9 ms.
- Tests: 82 in the repo; with the API venv all pass; with system Python 13 skip, the rest pass.

**Hard**
- Startup took 7.4 s at first. `executemany` for 40,000 resources was the cause (6.4 s). One insert of column lists with `unnest` takes 0.5 s.
- DuckDB `lock_configuration` blocks `SET`, so the views and the folder rule must come before it. Order used: create views, `allowed_directories=[tables/]`, `enable_external_access=false`, `lock_configuration=true`. The views still read after the lock, and `read_csv('/etc/passwd')`, `glob('/*')` and a read of `catalog.duckdb` fail with "file system operations are disabled".
- `fastapi` mounts no sub-app lifespan. The MCP session manager runs inside the API lifespan; the route of the FastMCP app is copied to the API router (path `/mcp`, no redirect).
- The API needs `Host` checks for MCP (DNS-rebinding guard). Tests pass `allowed_hosts=['testserver']`.

**Decided**
- `column=` in `/tables` is an exact match on the slug or the source text (case-insensitive). `/columns?q=` and `/tables?q=` are substring searches. Cost of a substring `column=`: `cui` would match `cuiburi`.
- The row endpoint and `/sql` both use the sandbox connection (views only). Cost: one path to audit. A direct `read_parquet` on the catalog path would need its own path check.
- Filter values are cast by the catalog column type (BIGINT, DOUBLE, BOOLEAN) and passed as parameters. Column names are checked against the table's own columns and then quoted.
- Statement check: `extract_statements`, exactly one, type `SELECT` (this includes `WITH`). Row limit 1,000 by `fetchmany`; time limit 10 s by `interrupt()` on a timer. Memory limit 1 GB, 2 threads.
- MCP limits copied from `tempo-ins-dump`: wire size 72 KB (rows are halved until the answer fits), 120 calls per minute, 2 parallel operations. Not copied: the queue, the result cache, the row-scan admission check (no Parquet footer estimate yet).
- Not built: no `Origin` allow-list beyond localhost, no auth, no per-client rate limit. Needed before any deploy.
- Assumed, not measured: behaviour with 20,000 tables (view creation time and memory).

## 2026-12-07 — P10c parse-tables.py, first round on the 320 spike files (Sonnet)

**Done**
- `parse-tables.py` (repo root) and `tests/test_parse_tables.py` (11 tests, no fixture files: the tests build XLSX, CSV and XML in a temp folder). Output on DCx2: `/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/parsed/` (`catalog.duckdb`, `tables/`, `review.csv`).
- Reused from the spike: header rule v2, the ANPM adapter, the format sniffing. New: all-sheet tables with notes, multi-row headers joined with " / " (merged ranges fill to the right), float and duplicate names, SQL-safe slugs, typed Parquet for clean columns, catalog tables `resources`, `tables`, `columns`, `datapusher`, view `anpm_air_quality`, `review.csv`, incremental skip, `--debug`.
- Run on the 297 files that exist (23 of the 320 were not kept in P10a): 268 `ok`, 29 `no_table`, 0 `error`, 0 `skipped_large`. Real format of `ok`: xlsx 89, xls 81, ods 20, text (CSV) 65, xml 13. `no_table`: xlsx 11, xls 7, text 3, docx 1 (the ODS that is a Word file), xml 7 (`no_readings`).
- 515 tables, 821,194 data rows, 4,200 columns. Parquet 21.3 MB against 124.8 MB of source (17%). Run time 32 s (2 s when nothing changed). 80,675 ANPM readings in the view.
- Header accuracy: 34 of 40 labels and 10 of 12 hold-out labels (spike rule v2: 34 and 9). The two-column rule below was set on two tuning labels, so the hold-out gain is not evidence.
- Confidence (a priori penalties, not fitted): 108 of 515 tables are under 0.7 (`review.csv`). On the 49 labeled files with a table: under 0.7: 9 files, 5 wrong; 0.7 or more: 40 files, 0 wrong. The other 3 wrong labels have no table, so they have no confidence. The sample is small; the order is the useful part, not the numbers.
- DataPusher: 127 resources have a field list and a table; the header list is equal (normalised, same order) on 73, differs on 46, no table on 8. 79 have a Jaccard of 0.8 or more.

**Hard**
- `CalamineWorkbook.from_path` goes by the file extension. An XLSX named `.xls` fails ("Invalid OLE"). The spike hid this: its files are named `file`. The parser now opens the file by content (`from_filelike`). This matters for the P10b mirror, which keeps the original file name.
- DuckDB `read_csv` failed on cells with line breaks when it wrote Parquet from a temporary CSV (auto line-end detection). The fix is `new_line='\r\n'`, `auto_detect=false`.
- The sniffed CSV delimiter is wrong when a comma sits inside a cell (the `^` case). The parser now reads with the sniffed delimiter and with each of `, ; | ^ \t`, and keeps the most consistent result (modal width times the share of rows of that width).
- Rule v2 alone gave 33 of 40: a header with one data row below was dropped, and the spike label fallback counted it right. A block with a header and one data row is now a table (`single_row`) only when the sheet has no other table.
- Two labels (2a87549b, d40d0cf3) are key-value lists (text, code). The two-column rule needed "the longer column averages 20 characters or more" instead of "column 2". Cost: more 2-column text tables go to review (11 now).

**Decided**
- Notes below a table (rows with one cell) leave the data rows and go to the table `notes` column; a totals row stays in the data. The brief says "keep the rows"; the text is kept, but a note in a numeric column would break the column type. Cost of the alternative: more text columns.
- A block with no header is not stored (the spike did the same). Its text goes to notes only when it is a title or note block. Cost: a headerless continuation of a table is lost (example 5d6b1647, second block of 33 rows).
- Types: a column is typed only when all non-empty cells are one type (int, decimal with a dot, date, bool). `,` decimals, percents and mixed columns stay text; a number with a leading zero stays text. Cost of the alternative: wrong numbers.
- Table path uses the sheet index, not the name: `tables/<resource>/<sheet>-<table>.parquet`. Sheet names come from untrusted files.
- Extra columns in the catalog: `resources.parser_version` and `parsed_at`, `tables.reasons` and `notes`. The incremental skip needs the same sha256 and the same parser version.
- The view `anpm_air_quality` has the absolute path of the output folder. Move the folder, and build the view again (run the script; it rebuilds the view).
- ANPM Parquet columns are all text; the view casts `date` and `value`.
- Assumed, not measured: confidence penalties (blank header cells 0.15, merged header 0.10, multi-row 0.10, short table 0.15, two-column list 0.4, transposed 0.3, others in the code). The `transposed` flag is a guess: 6 or more columns, few rows, unique text in the first column.

## 2026-12-07 — P10a parse spike (Sonnet)

**Done**
- `tools/parse-spike.py` (sub-commands `sample`, `download`, `parse`, `report`). Output in `data/data.gov.ro/spike-p10a/` (gitignored): `sample.csv`, `download.jsonl`, `report.jsonl`, `labels.csv` (40), `labels-holdout.csv` (12), `summary.json`, `summary-rule-v1.json`.
- Sample (seed 42): 320 resources (100 XLSX, 90 XLS, 80 CSV, 30 ODS, 20 ANPM XML). 320 requests, 303 MB received, 120 MB kept on DCx2. HTTP 200: 314; 404: 1; time-out: 5 (all ODS; the 404 is a CSV). 17 files passed 10 MB (unknown size) and were dropped.
- Parse: 277 tabular and 20 XML files parsed without error. Median parse time 3 ms per file; maximum 1.5 s.
- Files with at least one good table (header found, 2+ data rows, 2+ columns): XLSX 85 of 99, XLS 79 of 89, CSV 59 of 68, ODS 20 of 21. ANPM: 13 of 20 hold readings; 7 hold only station and parameter lists.
- Header rule v2 is right on 34 of 40 labels (85%). It is tuned on those labels. On 12 fresh labels it is right on 9 (75%). Rule v1 was right on 24 of 40 (60%).

**Hard**
- Rule v1 failed on header rows with merged cells (few cells filled), on a title or blank rows between the header and the data, and on a data row that follows a one-cell row. v2 relaxes the fill share to 40%, looks 3 rows ahead, and joins a small text block to the next block.
- Still wrong: two-column data dictionaries (header is the first row of data), one-column CSV files with a wrong delimiter (`^`, `,` inside one cell), and header cells with line breaks.
- DuckDB `read_csv` needs `parallel=False` with `null_padding` for quoted line breaks. One CSV is UTF-16.
- A file labelled ODS is a Word file (8623734c). 6 of 297 files have a real format that differs from the `format` field.

**Decided**
- The ODS quota needed an org cap of 15 (not 10): only 7 organizations publish ODS, and only 3 ODS files are in the DataStore. The missing DataStore files moved to the non-DataStore half. Cost of the alternative: 18 ODS files only.
- The forecast counts truncated files (over 10 MB) out of the sample and gives them the rate of their format.

## 2026-12-07 — P10 design: data.gov.ro as a data API (session goal)

**Done**
- Wrote the design `docs/specs/P10-data-api.md` and the spike brief `docs/briefs/P10a-parse-spike.md`.
- Measured the portal (catalog of 2026-10-27): XML 18,337 resources (46%; ANPM 16,606, one schema), XLSX/XLS/ODS 16,963 (43%), CSV 2,556 (6%). Tabular files under 100 MB: 19,400 in 4,543 datasets; median size 3 KB (CSV) to 40 KB (XLS); estimated total 28.5 GB or less.
- Checked the other GOV2 projects: none serves data.gov.ro data. `tempo-ins-dump` (ins.gov2.ro) has the stack to reuse: Parquet, DuckDB, FastAPI, public MCP.
- Checked geana: MF payers (834 MB) and ONRC companies (752 MB) are there, as inputs of `institutii-publice`. The SEAP files of 2026-11-03 are missing (backlog).

**Hard**
- One ANPM sample (station RO0152A, January 2007, 1.7 KB) holds only the station and parameter lists, with no readings. The spike must count the empty files.

**Decided**
- Owner, 2026-12-07: the P10a spike goes ahead (about 320 requests), files on DCx2. The full mirror goes on geana.
- Parse the files ourselves; keep the portal DataStore only as a reference. Cost of the alternative: a DataStore proxy covers 11%, with DataPusher headers.
- Parquet plus DuckDB plus FastAPI, as `tempo-ins-dump`. Cost of the alternative (Datasette on SQLite): less code, but a second stack and a second full copy of the data.
- Owner, 2026-12-07: postpone the very large files. Waves: small recent tabular files first (9,213 files, about 2.5 GB), then older small files, then ANPM XML; the 594 files over 10 MB (about 61 GB) are deferred (P10x). Cost: the ONRC, SEAP and MJ registers come last, and they are among the most-used data.

## 2026-12-07 — P8 fetch-fields.py built and run

**Done**
- Wrote `fetch-fields.py` (standard library) and `tests/test_fetch_fields.py` (8 tests; 55 tests pass).
- Re-fetched data.gov.ro with `fetch-datasets.py`: 5,277 datasets, 6 requests, 3:52. 4,500 resources are in the DataStore.
- Ran `fetch-fields.py` with `--limit 400`: 401 requests, 527 s plus a 1-request test. 4,387 records: 4,336 ok (all sql), 51 not_found (sql). Largest response 263,988 bytes.
- Ran `org-stats.py --all` and `report.py`. The site builds.

**Hard**
- The request cap stopped the run. About 113 resources are left. Cause: each missing table forces a bisection (about 6 extra requests each), so 51 missing tables cost far more than the 90 requests expected.
- Header check on 4,336 ok tables: 187 have a bad name (mostly floats such as `2008.0`); 0 tables have 0 rows.

**Resume**
- Changed the batch-failure rule: a table named in the error is `not_found`; the script resends the rest. Test `test_named_missing_table_dropped_without_bisect` added.
- The resume fetched the last 113 resources in 17 requests (3 not_found, 110 ok). Final: 4,500 records, 4,446 ok, 54 not_found. The ok tables hold 19,685,558 rows; median 6 columns, maximum 72. The first resume run used the exact-quote match; the real error text escapes quotes, so I made the match accept `\"`. That run needed no further requests.

**Decided**
- Stopped at the cap, as the brief says. Cost: the run is incomplete. A re-run resumes.

## 2026-12-07 — DataStore API share; P8 method revised (user questions)

**Done**
- Checked data.gov.ro: CKAN 2.8.3 with the `datastore` and `datapusher` extensions. `datastore_search` and `datastore_search_sql` return rows. `_table_metadata` lists 5,776 tables.
- Added the API share: `org-stats.py` writes a `datastore` column in `orgs.csv` and `datasets.csv`, and `datastore_resources` in `summary.json`, with an invariant. `report.py` shows a tile, an "API %" heatmap column (tooltip: x of y resources) and an index column. 47 tests pass.
- Measured share of resources in the DataStore: data.gov.ro 11.3% (4,500 of 39,804; 873 datasets), africaopendata.org 8.5%, portal.opendata.dk 21.5%. data.gov.ro: 55 organizations have 0. MDRAP has the most tables (2,308 of 6,822, 33.8%).
- Revised the P8 spec and wrote the Sonnet brief `docs/briefs/P8-fetch-fields.md`.

**Hard**
- The data.gov.ro firewall returns an HTML page for a `datastore_search_sql` GET with quotes in the SQL. A POST with a JSON body works.
- System tables are blocked, so one query for all headers is not possible. A `UNION ALL` of sub-queries (count, first row as JSON) returned 5 tables in one request. With 50 tables per request, the whole portal needs about 90 requests instead of 4,500.
- DataPusher header quality is poor for Excel: float year headers (`2008.0`), footnotes in names (`2013 *)`), blank rows stored as records, first sheet only. Seen on samples; not counted.
- Coverage by year of resource `created` (CSV/XLS/XLSX only): 34-38% in 2021-2025, 8% in 2026 (132 of 1,706). Cause not checked.

**Decided**
- The share counts all resources, not only tabular ones. Rationale: it is the share a user can query by API. Cost: a portal with many PDF files looks worse than its tabular share (data.gov.ro: 11.3% of all, about 23% of CSV/XLS/XLSX).
- P8 uses the batched SQL query and keeps `datastore_search` as the fallback. Cost: method A gives no column types (DataPusher types are only text, numeric and timestamp), and a missing table fails its whole batch (the script bisects).
- P8 stores 3 sample rows, because DataPusher often takes a title row as the header.
- Headers of files outside the DataStore (P10) wait for the owner: thousands of requests and more than 11 GB.

## 2026-11-03 — Download of the data.gov.ro SEAP files (user request)

**Done**
- Added `tools/download-resources.py`: reads a saved `package_search` JSON and downloads every resource file, one folder per dataset. It resumes, because it skips complete files.
- Ran it for data.gov.ro, `q=seap e-licitatie achizitii publice`, organization `agentia-pentru-agenda-digitala-a-romaniei`: 12 datasets, 291 resources, 15 GB, saved to `/Volumes/geana/NAS-devbox/gov2/data.gov.ro-adr-achizitii-publice-dump`.

**Hard**
- Measured before the run: 229 of 291 resources have a `size` field (9.8 GB in total); 62 have none.
- First run: 245 of 291 files, 46 failures. All 46 were old (2007-2015) `http://data.gov.ro/storage/f/...` CSV links, which return 503 after a redirect. The `https://` links work. The script now upgrades `http://` to `https://`; the second run had 0 failures.
- `requests` is not installed, so the script uses only the standard library.
- Not checked: the size of each downloaded file against the portal `size` field. Only the file count (291) was checked.

**Decided**
- A tool for one-off downloads lives in `tools/`, not in the main scripts. Cost: the filtered fetch (P9a) and the size preview are still open in the backlog.

## 2026-10-28 — README rewrite with screenshots

**Done**
- Rewrote `readme.md`: quick start, script table, metric, known limits. Added three screenshots in `docs/screenshots/` (index, portal page, 390 px width), taken from `site/` with headless Chrome.

**Hard**
- Headless Chrome hung with `--virtual-time-budget`; it worked without that flag. The mobile image is a first real-browser look at 390 px; layout was not reviewed in detail.

**Decided**
- Screenshots use portal.opendata.dk (small, English). Cost: they must be retaken when the page layout changes.

## 2026-10-27 — Size and file-type stats; tile clean-up (user requests)

**Done**
- Added total file size and file-type shares: top tile and a type panel for the whole portal; a panel in the dataset section that follows the filters (so an organization filter gives the per-organization view); a "Size" column in the list and in the heatmap.
- Hid the "Datasets with no organization" tile when 0 (data.gov.ro, portal.opendata.dk). Hid the "Uploads" tile, list column and filter when uploads equal resources.
- Measured (all files, 1024-based units): data.gov.ro 98.7 GB over 17,299 of 39,804 files (43%), XML is 45.9% of files; africaopendata.org 4.1 GB, 899 of 19,573 files (5%); portal.opendata.dk 5.7 GB (decimal), 392 of 2,440 files. 46 tests pass.

**Decided**
- Answer to "resources vs uploads": an upload is a resource counted by the month of its `created` date (P1 spec). All three portals have 0 resources with no or bad `created`, so both numbers are equal everywhere (39,804; 19,573; 2,440). They would differ only for a resource with no valid date. Cost of hiding: if a portal later has such resources, the tile returns by itself.
- File-type bars show the share of file count, not of size, because size is missing for most files. Size per type is in the tooltip and label, where known. Bars use one hue and direct labels, no categorical colors (dataviz skill: identity is the label).

**Hard**
- Totals are lower bounds, because many resources have no size. The page says what share of files has one.

## 2026-10-27 — One dataset list, organization links, RSS (user requests)

**Done**
- Replaced the two dataset lists (P2 top-25 tables and the P7 browser) with one table: title, organization, resources, uploads, active months, first and last upload, timespan, modified. Columns sort; filters cover text, organization, format, modified in 7/30/365 days, minimum uploads, active months and years.
- Heatmap organization names and list organization cells link to the filtered list (`#org=<name>`). Links to the portal are small and say so ("portal ↗", "Open on <host> ↗").
- Added `site/<host>.rss.xml`: the 50 latest-modified datasets, links to the portal. Feed is valid XML for all three portals (data.gov.ro 24 KB).
- 44 tests pass. Stub-DOM run on portal.opendata.dk (631 datasets): 50 rows per page, row opens and closes, org click gives 14, modified in 30 days gives 6, uploads of 50 or more gives 2, reset gives 631.

**Hard**
- No real browser again (extension not connected). Layout of the wide table at 360 px is unchecked; the table scrolls in its own container.

**Decided**
- The P2 top tables stay as the fallback for a portal without `datasets.jsonl`. Cost: two code paths; the benefit is that stats-only portals keep a list.
- RSS items link to the portal, not to this site: the site has no public URL yet. Cost: the feed points off-site until a publish step exists.
- "Modified" is `metadata_modified` (any metadata change), not the date of the last upload; the last-upload column shows the latter.

## 2026-10-27 — Sample portal portal.opendata.dk; non-CKAN portals checked

**Done**
- Fetched portal.opendata.dk (631 datasets, 2,440 resources, 20 organizations) with `fetch-datasets.py`; ran `org-stats.py` and `report.py`. The page is 32 KB.
- Checked data.europa.eu, data.gov.sg and data.gov.my. All three return 404 on the CKAN API. Each has its own JSON API (see the backlog).

**Hard**
- `requests` and `tqdm` were not installed. I made a venv in the scratchpad and ran the fetch there. The system Python is unchanged.

**Decided**
- Only portal.opendata.dk as a sample (user). Cost: three portals only in the report until P6 runs.
- The non-CKAN portals stay out of this tool for now. Cost: no Singapore, Malaysia or EU-wide view.

## 2026-10-27 — Browser merged into the portal page; HDX data removed (user decisions)

**Done**
- Removed `data/data.humdata.org/` (970 MB: `datasets.jsonl` 965 MB, `package-stats.csv`, snapshot, stats) and `site/data.humdata.org.html`. `data/` is gitignored, so only a new `fetch-datasets.py` run brings it back.
- Merged the dataset browser into `site/<host>.html` as a "Datasets" section. `browse.py` is now a module that `report.py` calls; the separate `*-datasets.html` pages are gone. `report.py` writes `site/<host>-datasets.js` for each portal that has `datasets.jsonl`.
- Added `/site/*-datasets.js` to `.gitignore`. Amended specs P2 and P7.
- 39 tests pass. Page scripts pass `node --check`. Portal pages: data.gov.ro 75 KB, africaopendata.org 48 KB; index 3.8 KB.

**Decided**
- One page per portal, not two (user). Cost: the portal page needs `datasets.jsonl`, which P2 did not read before; a portal with only stats has no "Datasets" section.
- Keep data.gov.ro and africaopendata.org; add a few small sample portals (user, count not chosen).
- The HDX note stays in `report.py` (`PORTAL_NOTES`) for a later return.

## 2026-10-27 — P7 dataset browser and P8 spec (Sonnet)

**Done**
- Checked what `datasets.jsonl` already holds: the full package record, with all resources (format, size, created) and `datastore_active`. No resource has a schema or field list (data.gov.ro: 4,500 of 39,804 resources are `datastore_active`; africaopendata.org: 1,659 of 19,573).
- Searched for prior art for a portal-wide field fetch. Found none; `ckanapi dump` gives package metadata only. Decision: write `fetch-fields.py` (P8).
- Wrote specs `docs/specs/P7-dataset-browser.md` and `docs/specs/P8-fetch-fields.md`.
- Built `browse.py` (P7) and `tests/test_browse.py` (10 tests; all 38 tests pass). `report.py` now links to the dataset pages when they exist.
- Measured: datasets 28,832 on HDX (the spec draft guessed 17,000). Data files: data.gov.ro 6.6 MB, africaopendata.org 5.0 MB, HDX 37.7 MB. HTML files about 10 KB.

**Hard**
- The browser extension was not connected. I checked the page script with `node --check` and a stub-DOM run only (render, open a row, search, no match). Layout, dark theme and phone width are not checked.

**Decided**
- Data goes in a separate `.js` file, not inline. Rationale: `fetch()` fails on `file://`, and a `<script src>` works. Cost: a page is two files, not one (P2 rule relaxed for P7 only).
- Fields UI is in the page but appears only when `has_fields` is true. Cost: about 1 KB of unused code until P8 runs.
- Dataset text is cut to 300 characters and resource names to 120 to limit size. Cost: the full notes are on the portal only.

## 2026-10-27 — Skip large portals; .gitignore fixed

**Done**
- Added the column `active` to `docs/reference/portals-selected.csv`. Active: 7 portals under 10,000 datasets. Not active: ckan.govdata.de, data.humdata.org, data.gov.gr, data.gov.ie, data.overheid.nl.
- Removed `/site` (mkdocs template line) from `.gitignore`.
- Committed the ingest session's `.gitignore` edits (`/docs/reference/init/*`, `/data/`) and its staged removal of 10 legacy data files from the index. The files stay on disk.

**Decided**
- Large portals are skipped during development (user). Threshold: 10,000 datasets, by Opus. Rationale: the next portal under it has 9,326 datasets (podatki.gov.si); the ones above it start at 20,760. Cost: no large-portal comparison until they are activated.
- data.humdata.org keeps its existing stats and report page, but is not active for new fetches and weekly snapshots.

## 2026-10-27 — User decisions after P1–P4

**Done**
- Recorded the user's decisions in ANALYSIS.md section 9.
- Wrote `docs/reference/portals-selected.csv` from the P4 probe, and the P3b spec and brief.

**Decided**
- Snapshots (user): weekly, as GitHub release assets. Cost of the alternatives: commits in git grow the history forever (about 200 MB a year for monthly); local cron has no backup and no sharing.
- Portals (user): Romania + EU national portals. Opus chose the list from the probe: data.primariatm.ro, ckan.govdata.de, data.gov.gr, data.gov.ie, data.overheid.nl, podatki.gov.si, avoindata.fi, data.gov.lv, portal.opendata.dk. Left out: opendata.hu (72 datasets, CKAN 2.0, not the official portal), regional and city portals, and EU national portals that are not CKAN or did not answer (data.gov.cz, data.gov.sk, data.gov.hr, data.gv.at, danepubliczne.gov.pl, data.europa.eu, datasets.catalogue.data.gov.dk).
- katalog.data.go.id is not in the list: it gave a DNS error on 2026-10-27 and was not in the probe result as `ok`.
- HDX (user): keep it with the note.
- Publish (user): push the commits and tags; no GitHub Pages yet.
- P3b is blocked until `fetch-datasets.py` is committed. A weekly job that fails each week is worse than no job.

## 2026-10-27 — P4 portal probe built (Sonnet) and reviewed (Opus)

**Done**
- Sonnet built `portal-probe.py` with 7 tests (local `http.server`, no network). One full run on 526 URLs: 491 s with 8 workers.
- Result in `docs/reference/portal-probe.csv`: ok 170, no_search 1, not_ckan 106, http_error 54, timeout 65, dns_error 81, tls_error 33, conn_error 16. Size bands of `ok`: under 100: 49; 100–999: 60; 1000–9999: 33; 10000–99999: 21; 100000 or more: 7.
- Largest `ok`: b2find.eudat.eu 1,473,955 datasets; geoscience.data.qld.gov.au 192,766; data.qld.gov.au 188,891; govdata.de 145,214; data.gov.au 141,332.
- `ok` in Romania: data.gov.ro (5260, CKAN 2.8.3) and data.primariatm.ro (36, CKAN 2.10.11). 47 `ok` portals have an EU country-code host.
- Opus review: tests pass; the CSV has 526 rows, sorted. Checked data.gov.md by hand: HTTP 404 on both API paths. This is the portal, not the probe.

**Hard**
- 280 of 526 candidates do not answer as CKAN. The 2023 list is old.
- Several portals appear under more than one host name.

**Decided**
- Amend the P4 spec to match two builder choices: a network failure on `status_show` skips `package_search` (avoids double timeouts), and `site_url` is not recorded.
- Mark data.gov.md as a verified limit.

## 2026-10-27 — P2 report built (Sonnet) and reviewed (Opus)

**Done**
- Sonnet built `report.py` with 7 tests and the fixture `tests/fixtures/stats-mini/`. It writes `site/index.html` and one page per portal.
- Measured: 0.28 s for 3 portals. Page sizes: data.gov.ro 68,419 bytes, data.humdata.org 72,622, africaopendata.org 40,821, index 4,217. Two runs give the same bytes. `node --check` passes on the inline scripts. A DOM stub in node clicked every view, sort and table button without errors. 12-month view rows: 56 (ro), 63 (HDX), 8 (africa).
- Opus review: all tests pass; no `innerHTML` in `report.py`; no external script or stylesheet; light and dark ramps are monotonic; a rerun gives the same files.

**Hard**
- Not checked in a real browser (the extension was not connected). Layout at 360 px, dark theme and tooltips are not verified.
- `org-monthly.csv` has no distinct dataset count per year. The All-years tooltip shows a sum of monthly counts and says so.

**Decided**
- Commit `site/` (the spec says the pages are files in the repo), with `git add -f`, because the template `.gitignore` ignores `/site`.
- Accept the builder's choices: per-view log scale with 5 steps; the "datasets" column and the top-50-by-datasets rule use all-time counts; datasets with 0 uploads are not in the tables.

## 2026-10-27 — P3 local part built (Sonnet) and reviewed (Opus)

**Done**
- Sonnet built `snapshot.py` and `diff-snapshots.py`, with 6 tests.
- Measured snapshot size, time and peak memory: data.gov.ro 2,782,561 bytes, 0.9 s, 76 MB; africaopendata.org 1,729,274 bytes, 0.5 s, 42 MB; data.humdata.org 12,412,908 bytes, 6.4 s, 260 MB.
- Real-data diff test on a changed copy of data.gov.ro (3 lines deleted, 1 title and 1 resource format changed): `added=0 deleted=3 changed=2`.
- Opus review: tests pass; a self-diff of the real snapshot gives 0/0/0; a second run does not overwrite.

**Hard**
- The snapshot sorts records in memory. HDX needs 260 MB; a much larger portal can need more.

**Decided**
- In the slim record, `org_name` is null for a dataset with no organization (P1 uses `_none`). Accepted: snapshots keep the source value; the `_none` group is a stats rule.
- Snapshots stay out of git until the user decides storage. `/data/` is now gitignored (ingest work).

## 2026-10-27 — P2, P3, P4 specs and briefs

**Done**
- Wrote specs and briefs for P2 (static report), P3 (snapshots and diff, local part) and P4 (portal probe).

**Decided**
- Build P2, P3 and P4 in parallel with three Sonnet agents. The agents do not commit or edit the process files; Opus reviews and commits. Rationale: the three parts use different files, and one committer avoids git conflicts and tag races.
- P2 pages are self-contained (inline CSS/JS, embedded JSON). Rationale: they work from `file://` and on GitHub Pages without a build. Cost: data is duplicated in each page (under 1 MB each).
- P2 heatmap uses a log color scale. Rationale: uploads per org have a heavy tail (data.gov.ro: ANPM 16752, median org much lower).
- P3 snapshots are slim (selected fields, gzip). Rationale: the full HDX file is 965 MB. Cost: a diff cannot see changes in fields outside the slim record.
- P3 storage, schedule and retention are left to the user.

## 2026-10-27 — P1 review (Opus)

**Done**
- Reviewed the P1 build (`ba6c5ff`, v0.4.0) against the spec. Ran the 8 tests: OK. Checked `summary.json` for data.gov.ro: all 4 invariants true. Checked the window code (as-of month and the 11 or 59 months before it) and the update rule (strict, more than 24 hours).
- Accepted P1.

**Hard**
- The spec's update counts (2033, 92995, 1019) came from Opus's measurement script, which used `timedelta.days > 1` (2 or more full days). That does not match the spec text. Sonnet followed the text and found the difference.

**Decided**
- Keep the spec text (more than 24 hours). Corrected the spec table to 2045, 94355 and 1038. Cost of the alternative (2 full days): a rule that nobody chose on purpose.
- `orgs` in `summary.json` excludes `_none`; written into the spec.

## 2026-10-27 — P1 org stats built

**Done**
- Wrote `org-stats.py` (standard library only, line-by-line read) and `tests/test_org_stats.py` with `tests/fixtures/mini.jsonl`. Result of `python3 -m unittest discover tests`: `Ran 8 tests ... OK`.
- Ran `python3 org-stats.py --all`. All 4 invariants hold on all 3 portals. Output is in `data/<host>/stats/` (not committed).

**Measured** (one run per portal; time and peak memory from `/usr/bin/time -l`)

| Portal | Datasets | Resources | Uploads | Updates | Orgs | No-org datasets | As-of | Time | Peak memory |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| data.gov.ro | 5260 | 39804 | 39804 | 2045 | 131 | 0 | 2026-10-27 | 0.9 s | 57 MB |
| data.humdata.org | 28832 | 191615 | 191615 | 94355 | 376 | 0 | 2026-10-27 | 6.3 s | 153 MB |
| africaopendata.org | 6982 | 19573 | 19573 | 1038 | 182 | 1974 | 2026-10-26 | 0.4 s | 35 MB |

Top 10 organizations by `uploads` (all time):
- data.gov.ro: agentia-nationala-pentru-protectia-mediului 16752; mdrap 6822; mfp 2889; mj 1930; ms 1479; casa-nationala-de-asigurari-de-sanatate 1432; inspectoratul-general-pentru-situatii-de-urgenta 628; agentia-nationala-pentru-ocuparea-fortei-de-munca 489; onrc 480; ancpi 473.
- data.humdata.org: worldpop 72338; hot 22315; fewsnet 19540; world-health-organization 7534; dhs 6576; world-bank-group 4790; copernicus 4764; heidelberg-institute-for-geoinformation-technology 4131; unhcr 3943; meta 3228.
- africaopendata.org: vulekamali 5589; _none 3969; displacement-tracking-matrix 1018; grid-3-nigeria 1000; tanzania-national-bureau-of-statistics 780; the-charter-project 773; sensors-africa 647; digital-earth-africa 511; ilri 478; code-for-africa 475.

Top 10 organizations by `uploads_12m`:
- data.gov.ro: mdrap 926; mfp 478; casa-nationala-de-asigurari-de-sanatate 287; mj 120; onrc 99; ms 64; institutul-national-de-statistica 54; cancelaria-prim-ministrului 53; agentia-nationala-pentru-ocuparea-fortei-de-munca 52; inspectoratul-general-pentru-situatii-de-urgenta 39.
- data.humdata.org: hot 22112; fewsnet 13254; heidelberg-institute-for-geoinformation-technology 3657; climate-trace 1617; unep-wcmc 1504; copernicus 1181; healthsites 930; automated-disaster-analysis-mapping 768; fao 643; world-health-organization 588.
- africaopendata.org: sensors-africa 142; open-restitution-africa 31; code-for-africa 24; tanzania-national-bureau-of-statistics 18; displacement-tracking-matrix 7; ansd 2; maasaimarauniversity 2; ministere-de-la-sante-publique-republique-democratique-du-congo 2; _none 0.

**Hard**
- The update counts differ from the spec table (data.gov.ro 2045 vs 2033; africaopendata.org 1038 vs 1019). Resource counts, the "earlier" counts (58156 on HDX, 0 elsewhere) and no-org counts match. Both spec numbers match a rule of 2 or more full days (`timedelta.days > 1`); the spec text says "more than 1 day", and the script follows the text. Logged in BACKLOG.md. Not checked: the HDX "later" count under the 2-day rule.
- On data.humdata.org 58156 resources have `last_modified` before `created`; P2 must show the note.

**Assumed**
- `summary.json` `orgs` excludes `_none` (spec does not say). `summary.json` also has extra keys `uploads` and `updates`.
- Valid date = matches `YYYY-MM-DD[T ]HH:MM:SS` in the first 19 characters and parses; date-only values would count as invalid (none occur in the data).
- A resource with an empty or missing `created` counts as "no created"; any other bad value counts as "invalid".
- An update needs both dates valid. Updates in `org-monthly.csv` can fall in months with no uploads (`datasets` is then 0).
- The as-of date is the latest `metadata_modified` over all lines, including duplicates. A duplicate `id` line is skipped entirely (its resources are not counted).
- Windows are by calendar month: 12m = as-of month and the 11 months before it.
- `timespan_days` uses calendar-date difference between first and last upload.

## 2026-10-27 — P1 spec and brief

**Done**
- Wrote `docs/specs/P1-org-stats.md` (definitions, output files, invariants, interface) and `docs/briefs/P1-org-stats.md` for Sonnet.
- Measured resource dates on the full `datasets.jsonl` files from the ingest session. data.gov.ro: 39804 resources, 2033 with `last_modified` > `created` + 1 day, 0 the other way. data.humdata.org: 191615, 92995 later, 58156 earlier. africaopendata.org: 19573, 1019 later, 0 earlier; 1974 of 6982 datasets have no organization. No resource lacks `created`.

**Hard**
- HDX `created` dates are not reliable as first-upload dates. P1 does not fix this; P2 must show a note.
- `datasets.jsonl` sizes (104 MB, 965 MB) exceed the GitHub file limit.

**Decided**
- An update (`last_modified` more than 1 day after `created`) is a secondary metric. Rationale: on data.gov.ro, 5% of resources were replaced later, and `created` alone misses them. Cost of the alternative (uploads only): replacement activity is invisible.
- The as-of date comes from the data (latest `metadata_modified`), not from the clock. Rationale: reruns give the same output. Cost: a portal with no recent changes gets an older window.
- Datasets with no organization go to `_none`. Cost of dropping them: 28% of africaopendata.org would disappear.
- Output goes to `data/<host>/stats/` and is not committed until the data commit policy is set.

## 2026-10-27 — Priorities set

**Done**
- Spike: fetched the 1000 most recently modified datasets per portal with `package_search` and measured resource `created` dates. data.gov.ro: 454 multi-resource datasets, 167 with dates spread over 30 days. data.humdata.org: 283 and 19. africaopendata.org: 542 and 38. Median spread 0 days on all three. katalog.data.go.id: DNS error.
- Set priorities P1–P4 in `docs/BACKLOG.md`; recorded decisions in ANALYSIS.md section 9.

**Hard**
- The sample is biased to recently modified datasets. The numbers are a signal, not a census.
- The spike measured `created` only. If a replaced file keeps its old `created` date, uploads are undercounted (open question 7).

**Decided**
- Main metric: uploads per period, from resource `created` dates. Rationale: the spike shows that the resource count overstates activity. Cost of the alternative: org rankings driven by bulk uploads on one day.
- Order: P1 org stats, P2 report, P3 snapshots, P4 registry. Rationale: value from current data first. Cost: history before P3 starts is lost for deleted datasets.
- Output: static HTML in the repo. Cost of the alternative (hosted page or notebook): not versioned with the code, or not readable without tooling.
- No backfill from legacy CSVs. The 2023 xlsx and file downloads stay open, outside P1–P4.

## 2026-10-27 — Analysis of the 2023 notes

**Done**
- Read the 2023 notes in `docs/reference/init/` (doc, xlsx with a top-orgs pivot, `ckan-list` CSV).
- Wrote `docs/ANALYSIS.md`: purpose, data model and metrics, API notes, UI spec, history, portal coverage, prior art, old roadmap status, open questions.
- Extracted the big list of CKAN instances to `docs/reference/ckan-instances.csv`: 528 links in the doc, 523 unique; plus 3 new from `ckan-list`; total 526 URLs, 519 hosts.
- Measured the legacy CSVs (rows, unique ids, empty fields). The table is in ANALYSIS.md section 2.

**Hard**
- The notes folder is gitignored, so the analysis must hold all of its content.
- The 2023 xlsx uses other column names. The mapping comes from the column contents: `versions` is `num_resources`.

**Decided**
- Extract first; set priorities in a separate step. Cost of the alternative: goals set before the full content is visible can miss items.
- All portals have equal scope; data.gov.ro is not the first focus. Cost: per-portal checks (for example "one resource = one version") must be done for each portal.
- The instance list is data, not prose, so it goes to a CSV. Nobody checked the URLs.
- Assumed, not measured: publishers add each period's file as a new resource.
