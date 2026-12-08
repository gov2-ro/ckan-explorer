# Data quality of data.gov.ro: findings

> This text covers wave 1 (771 datasets, parser v5). The numbers of waves 1 and 2 (4,479 datasets) are in `docs/quality/quality-w2.json` and on the page `explorer/calitate/` (served at `/calitate/`).

Date: 2026-12-08. Parser v5 (wave 1 only). All numbers come from `docs/quality/quality-v5.json`, made by `tools/quality-report.py`. Run the script again after each wave and each parser version, then update the numbers here.

A low score in this document is a fact about the files. It is not a judgement of the people who publish them.

## Scope: what the numbers describe

- The portal lists 5,277 datasets and 39,996 resources (`funnel`).
- 19,695 resources (49%) have a tabular label (CSV, XLS, XLSX, ODS). 18,222 have the label XML.
- The mirror holds only the files of datasets that got a new resource since 2025-01-01. This is 5,780 files from 771 datasets (15% of the datasets). 13,617 tabular resources belong to older datasets and are not downloaded yet. 283 more are known to be over 10 MB.
- **So the quality numbers below describe the recent part of the portal.** They do not describe the whole portal. Wave 2 will widen the scope.

## What is usable

- 5,753 of 5,780 files downloaded (99.5%). 27 failed: 21 over the size limit, 6 network or HTTP errors (`funnel`).
- 5,708 files (99.2% of the downloaded files) gave at least one table. The other 45 hold no table (42), HTML (2) or Word text (1).
- The parser found 16,530 tables. **8,851 (53.5%) are tier A**: a clean header, typed columns, ready for queries. They come from 3,730 files, 531 datasets (10% of all datasets) and 56 of 131 organizations.
- A hand check of tier-A tables (`usability.tier_a_labels`):
  - fresh sample (seed 19, 40 tables): 37 usable (92.5%), 3 partly;
  - hold-out sample (seed 17, 50 tables, after fixes): 36 usable (72%), 12 partly, 2 not usable.
  The samples are small. The hold-out sample was also used to tune the rules, so its figure is a low estimate.
- Licences are clear: 3,375 datasets use Creative Commons Attribution 4.0 and 1,704 use OGL-ROU-1.0. 131 have no licence and 62 say "License Not Specified" (`licences`).

## What is not usable, and why

7,679 tables are not tier A (`funnel.steps`, last step). The first reason of each table:

| Reason | Tables |
|---|---|
| Parser confidence under the limit (tier B and C) | 1,891 |
| Fragment with no header | 1,308 |
| Fragment of 1 or 2 data rows (notes, legends, signatures) | 1,255 |
| Layout: dates, years or periods as columns | 1,137 |
| Layout: transposed table | 358 |
| Code list with no measure (lookup, tier B) | 387 |
| A merged cell was not filled | 337 |
| Header taken from a data row | 298 |
| Columns with data and no header | 273 |
| Amounts left as text | 169 |
| Ambiguous number format | 105 |
| Lost letters in the header | 95 |

Of these, 1,355 tables are layouts made for print, not for data.

## Common defects

A table can have several defects (`defects.classes`). The parser repairs many of them; the count is the number of tables that show the defect, and "tier A" says how many still reached tier A.

| Defect | Tables | Share | In tier A |
|---|---|---|---|
| Title or note rows above the header | 10,615 | 64.2% | 6,333 |
| Blank header cells or no header | 6,197 | 37.5% | 1,592 |
| Sparse or empty columns | 3,787 | 22.9% | 1,211 |
| Merged or multi-row header | 4,033 | 24.4% | 1,052 |
| Notes below the data | 2,876 | 17.4% | 1,750 |
| Totals row inside the data | 2,917 | 17.6% | 1,659 |
| Category written once (merged cell) | 2,471 | 14.9% | 1,217 |
| Dash, n/a, IE or NE for an empty value | 2,109 | 12.8% | 1,158 |
| Code row near the header | 992 | 6.0% | 395 |
| Years as columns, or transposed | 773 | 4.7% | 0 |
| Romanian number format (`1.234,56`) | 381 | 2.3% | 184 |
| Header taken from a data row | 352 | 2.1% | 0 |
| Amounts left as text | 179 | 1.1% | 0 |
| Lost letters in the header | 95 | 0.6% | 0 |

Real examples (table id, file in `defects.classes.<name>.examples`):

- Title rows: `af80101a-1617-4965-a2a6-5c51a83428f2/8/0` (Ministerul Sănătății): a title "Numar persoane spitalizate / spital / zi" sits above the header.
- Totals row: `13714836-f18a-44b6-977b-f0f6c678e756/1/1` (Secretariatul General al Guvernului, budget execution): a totals line sits among the programme rows. A sum over the column counts the total twice. The parser marks such rows `_total`, and the API leaves them out by default.
- Header taken from a data row: `bef77aaf-c0c5-4f36-8705-e4fa8ccb5c56/0/53` (Consiliul Județean Argeș, transport programme): the "header" is `AG 082 77.0 Curtea de Arges ...`, which is a data line.
- Lost letters: `78652af1-3ad2-4c57-b05b-007aa8948cb0/0/0` (ANPIS): `Legend?`, `reprezint?`. The file is not UTF-8, and the letters with diacritics are lost.
- Amounts as text: `f561d5c1-1862-4f98-9b3f-86c0fe72367a/0/0` (Ministerul Fondurilor Europene): 29 columns, 2,715 rows; the amounts are text and the parser could not convert them.
- CSV rows that DuckDB dropped: 5 tables, for example `575f4b92-d0f4-4ce9-a5e9-4ee6c7e39a71/0/0` (Direcția Regim Permise de Conducere și Înmatriculare a Vehiculelor, 184,584 rows). The parser read them again with the Python reader. In v5 no row is lost.

### Format labels and encodings

- 67 of 5,753 downloaded files (1.2%) carry a wrong format label (`formats`). The main kinds: XLSX label on an XLS file (35), XLS label on an XLSX file (17), XLSX label on an ODS file (4), CSV label on an XLSX file (4), XLS label on a text file (4). One XLSX label is on a Word file. 9 of the 67 gave no table.
- The labels are untidy: 64 spelling variants, 2,817 with a dot (`.xlsx`, `xml.`), 249 empty.
- Of 640 CSV files, **182 (28%) are not UTF-8** (a single-byte code page, likely cp1250), 86 have a BOM, 366 are plain ASCII, and 6 are UTF-8 (`formats.csv_encoding`; this is a full scan of the mirror files). A reader that assumes UTF-8 loses the Romanian letters in these files.

## Organizations

The ranking uses the share of tier-A tables, for the 35 organizations with 20 tables or more (`organizations.best_15`, `worst_15`).

Best 5: Oficiul Național al Registrului Comerțului (100%, 67 tables), Autoritatea Națională de Reglementare pentru Serviciile Comunitare de Utilități Publice (98.6%, 145), Administrația Fondului Cultural Național (93.5%, 232), Primăria Municipiului Călărași (93.2%, 103), Autoritatea pentru Digitalizarea României (90.8%, 65).

Worst 5: Direcția Generală de Pașapoarte (0%, 149 tables), Inspectoratul General pentru Imigrări (0%, 58), Consiliul Județean Argeș (1.0%, 197), Ministerul Sănătății (6.6%, 2,197), Ministerul Fondurilor Europene (9.0%, 310).

The largest publisher, Ministerul Dezvoltării Regionale și Administrației Publice, has 5,591 tables (34% of all) and 79.6% tier A. The Ministerul Justiției has 983 tables and 74.3%. The Ministerul Sănătății has 2,197 tables and 6.6%.

The low shares come mostly from print layouts (title rows, merged headers, blank header cells), not from errors in the values.

## Series and header drift

- The enrichment found 566 series with 10,465 members. The median series has 7 members; 200 series have 10 or more; the largest has 408 (`series`).
- 238 series run across several datasets. For example, Administrația Fondului Cultural Național publishes "Rezultate sesiune de finanțare proiecte culturale" in 8 datasets (79 members).
- **Header drift:** 177 of 566 series (31%) change their columns over time. In total 252 columns were added, 230 removed and 214 renamed. For example, the Ministerul Sănătății series "Achiziții derulate de unitățile sanitare publice" (64 members) loses `castigator` and `cui_castigator` and gains `data_anulare_lot` and `motiv_anulare_lot`. The Ministerul Fondurilor Europene series "Proiecte contractate" changes its payment columns between 2018 and 2025.
- A series is a guess of the parser from titles, periods and column overlap. Some series mix report types under one title.

## Duplicates and repeated content

- 136 groups of byte-identical files (same SHA-256), 200 surplus files. 49 groups lie across datasets. The ONRC code lists `n_caen.csv` and `n_versiune_caen.csv` exist in 15 datasets each.
- 2,017 series members share a period with another member (`duplicate_period`), often because one file holds several tables or each county has a file.
- 268 members have the same data rows as another member of the same period.
- **2,686 members repeat the content of the period before** (`repeated_content`), in 110 series. A publisher posted the old file again as a new period. Examples: "Registrul Național ONG" (Ministerul Justiției): 145 of 408 members repeat; "Stadiu contracte Programe Europene" (MDRAP): 106 of 109 members repeat. A trend over time from such a series shows a flat line that is not real.

## Freshness

- By last-modified year (`freshness`), 18,060 resources (45% of all) date from 2016. This is one bulk upload. Counts for 2017 to 2024 are between 583 and 2,468 a year. 2025 has 2,813 and 2026 has 2,511.
- **4,202 datasets (79.6%) have no update for 2 years or more** (cut-off 2024-12-08), counting both the metadata date and the dates of the resources. 3,694 of them hold a tabular resource.
- 10 organizations with 10 datasets or more have every dataset in this state, for example Autoritatea Națională pentru Cetățenie (38 of 38) and Autoritatea Electorală Permanentă (24 of 24).

## What an assistant can answer today

- Two blind question runs (`usability.question_runs`; the grader result, not the hand check):
  - v4, 40 questions: 37 right (92.5%), 5.65 tool calls on average;
  - v5, 60 questions: 55 right (91.7%), 4.35 tool calls on average, no `run_sql`.
  The by-hand check in `docs/ACTIVITY.md` gives 37 of 40 and 56 of 60.
- The questions were written from tier-A tables, so these figures hold for the usable part. They do not show the share of all possible questions that the portal can answer. Of the datasets, 10% have a tier-A table.
- Questions that need a totals row, a sum across currencies or a period missing from a series are the weak points. The assistant answered 15 of 16 must-refuse questions right (a refusal was the right answer).

## Advice to publishers

1. **Put the header in the first row and use one header row** (merged or multi-row headers: 4,033 tables; blank header cells: 6,197).
2. **Keep titles and notes outside the table**, for example in a second sheet (title rows: 10,615 tables; notes below the data: 2,876).
3. **Do not put totals rows among the data** (2,917 tables). Give totals in a separate file or a separate sheet.
4. **Write each category in every row.** Do not use a merged cell for it (2,471 tables).
5. **Store numbers as numbers.** No `1.234,56` text and no dash for zero (2,109 tables use a dash, n/a, IE or NE; 381 use Romanian number text; 179 amount columns stay text).
6. **Save CSV as UTF-8** (182 of 640 CSV files are not) and name the format correctly (67 files have a wrong label, 2,817 labels have a dot).
7. **Use one table for each sheet, with one row for each record.** Do not use a print layout, and do not put years as columns (773 tables) or transpose the table (358).
8. **Publish a new file only when the data changes**, and keep the column names stable between periods (2,686 repeated files; 177 series with a drift in the columns). Use one file for each period and avoid copies of the same file (200 surplus files).

## Limits of this analysis

- Wave 1 only. See the scope section.
- Tier A is a rule-based estimate. The hand-label samples hold 40 and 50 tables.
- The report does not measure whether the values are correct. It measures the structure of the files.
- Encoding is measured for CSV files only. Excel files hold text in Unicode.
