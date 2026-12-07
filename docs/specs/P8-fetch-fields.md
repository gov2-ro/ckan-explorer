# P8 — Fetch resource fields (spec)

Status: revised 2026-12-07 (batched SQL method). First draft 2026-10-27. Input: `data/<host>/datasets.jsonl`. Output feeds P7.

## Goal

For each resource that is in the CKAN DataStore, record its fields (column names), its row count and the first rows as a sample. The script fetches no other rows.

The sample is necessary. DataPusher reads only the first sheet, and it guesses the header row. Many Excel files have title rows above the real header. When the guess is wrong, the real header is in the sample. (P10a measured: the DataPusher header equals the spike header in 89 of 115 files, and it is right in 17 of 19 labeled files.)

## Prior art (checked 2026-10-27, 2026-12-07)

No tool found that does this for a whole portal. `ckanapi dump` and `fetch-datasets.py` give package and resource metadata only. Neither gives DataStore fields.

Measured on data.gov.ro (CKAN 2.8.3), 2026-12-07:
- `datastore_search_sql` works. A POST with a JSON body is necessary: the site firewall returns an HTML page for a GET with quotes in the SQL.
- `information_schema` and `pg_*` tables are blocked ("Not authorized to access system tables"). So one query for all headers is not possible.
- A `UNION ALL` of sub-queries, one per table, works. One request returned the names, the row count and the first row of 5 tables.
- `datastore_search?resource_id=<id>&limit=0` returns `fields` (with types) and `total` for one table.

## Interface

```sh
python fetch-fields.py <ckan_instance_url> [--data DIR] [--batch N] [--sleep SECONDS] [--limit N] [--per-resource]
```

- Default `--data`: `data/<hostname>/`. The script reads `<DIR>/datasets.jsonl` and writes `<DIR>/fields.jsonl`.
- `--batch`: tables per SQL request; default 50.
- `--sleep`: pause between requests; default 1.0.
- `--limit`: stop after N requests (for a test run).
- `--per-resource`: use method B only.
- Standard library only (`requests` is not installed on the Mac; see `tools/download-resources.py`).

## Which resources

A resource qualifies when `datastore_active` is true. The script skips the others and writes no record for them.

## Method A: batched SQL (default)

For each batch of resource ids, send one `datastore_search_sql` POST:

```sql
SELECT '<id>' AS r,
       (SELECT count(*) FROM "<id>") AS n,
       (SELECT json_agg(t)::text FROM (SELECT * FROM "<id>" ORDER BY _id LIMIT 3) t) AS s
UNION ALL ...
```

- **Injection guard:** the script puts an id into SQL only if the id matches the UUID pattern. Other ids go to method B.
- The field names are the keys of the first sample row, in table order. Leave out `_id` and `_full_text`.
- **Batch failure:** if one table in a batch does not exist, the whole query fails.
  - If the error text names the table (`relation "<id>" does not exist`), record that id as `not_found`. Then send the rest of the batch again.
  - If the error names no table in the batch, split the batch in two halves and try each half again, down to one table. A single table that fails gets status `error`.
  - Revised 2026-12-07. The first run bisected: 51 missing tables cost about 300 extra requests.
- **Empty table** (`s` is null): fetch that resource with method B.
- **No SQL endpoint:** if the first SQL request fails with HTTP 403, 404, or a CKAN "not authorized" error, use method B for all resources.

## Method B: one request per resource

`datastore_search?resource_id=<id>&limit=3`. It gives `fields` with types, `total` and 3 sample rows.

## Output record

One JSON line per qualifying resource:

```
{"resource_id": "...", "package_id": "...", "status": "ok", "method": "sql",
 "fields": [{"id": "col"}, ...], "total": 123, "sample": [["v1", "v2"], ...]}
```

- `status` is `ok`, `not_found`, `forbidden` (401 or 403), or `error` (other failure after retries; include `"error": "<text>"`).
- `method` is `sql` or `search`. Method B adds `"type"` to each field. Method A gives no types.
- `sample` holds up to 3 rows, as lists in field order. The script cuts each value to 200 characters.
- For `ok`, `fields`, `total` and `sample` are present. For the other statuses they are absent.

## Behavior

- **Resume:** records already in `fields.jsonl` with status `ok`, `not_found` or `forbidden` are kept and skipped. `error` records are fetched again. The script appends each record and flushes at once, so a stop loses no finished work.
- **Retry:** 4 tries with backoff. HTTP 429 and 5xx retry; other 4xx do not, and give a status as above.
- **Fail fast:** if the first 20 requests all fail with `error`, stop and print the reason.
- **Report:** at the end, print resources that qualify, fetched now, already done, requests sent, and counts by status and by method.
- User agent: `ckan-explorer/1.0`.

## Out of scope

- Resources not in the DataStore. Their headers need the file. See backlog item P10.
- HDX by default (about 190,000 resources). Run it only on purpose.
- Merging into the page: P7 reads `fields.jsonl` already (`browse.read_fields`). P7 must accept fields with no `type`.
