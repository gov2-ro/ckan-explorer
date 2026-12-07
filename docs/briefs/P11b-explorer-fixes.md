# Brief — P11b explorer fixes after the browser review (for Sonnet)

Read first: `CLAUDE.md`, `docs/specs/P11-explorer.md`, the P11a entry in `docs/ACTIVITY.md`, and the `explorer/` code.

**Goal:** fix what the Opus browser review of P11a found (2026-12-07, Chrome, 1054 px wide). Same rules as P11a: no CDN, no npm, `textContent` only, CSP unchanged.

## You may create or change

- `explorer/` (pages, `css/explorer.css`, `js/*.js`), `api.py` (item 1 only), `tests/test_api.py`, `tests/explorer.test.mjs`.
- `docs/ACTIVITY.md` (one entry), `docs/BACKLOG.md` (the P11 lines). Re-read each file right before you edit it.

## What the review found (fix each)

1. **Wide tables freeze the page.** 88 tables have 200 or more columns (up to 16,198; a parser defect, P10c follow-up). The grid renders all of them, and the rows answer carries all of them.
   - API: add `_columns=a,b,c` to the rows endpoint (and to `_format=csv`). Check each name against the table columns; 400 for an unknown name.
   - UI: over 100 columns, request and render the first 100 only. Show a notice: the table has N columns, the grid shows 100, use SQL or CSV for the rest.
   - Test: `test_rows_columns_param`, and a node test for the column cap.
2. **SQL answer is too narrow.** The answer grid stays in the left column beside "Tabele deschise", so a 4-column answer scrolls sideways. Put the answer below both columns, at full width.
3. **SQL examples in English.** The example names come from `/openapi.json` in English. Show Romanian names in the explorer (a map from the example key to a Romanian name; fall back to the English summary).
4. **Uneven row heights.** A long text cell wraps and makes some rows two or three times taller. Keep cells on one line with a maximum width and an ellipsis. Show the full text in the `title` attribute, and on a click, in a panel or an expanded row.
5. **Counts in running text.** "14580 tabele", "18022 rânduri": write counts in sentences with the Romanian thousands separator (`14.580`). Keep cell values as they are (no separators), as in P11a.
6. **Not checked by Opus:** 360 px width (the window did not resize), the dark theme, the focus order, the clipboard, the CSV download, the select swap. Check them with a scripted check if you can (for example, the CSS rules for narrow widths and `prefers-color-scheme`). Report what stays unchecked.

## Also (from the P11a follow-ups)

- A date filter for DATE and TIMESTAMP columns: `from` and `to` fields that give `__gt` and `__lt`. Check that the API compares dates correctly; add a test if it does not.

## Run and report

- Run on port 8011 (the owner's API is on 8010; do not stop it). Use the parsed output that Opus names when it starts you.
- Report the test results, the files you changed, and what you measured against what you assumed.

## Rules

- Do **not** commit, tag, or stage. Opus reviews and commits.
- Do not edit a spec, `CLAUDE.md`, `parse-tables.py`, `mirror-files.py`, or the design system files.
