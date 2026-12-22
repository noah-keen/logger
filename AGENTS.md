# Guidance for people and agents working on Logger

## What this is

A local, single-user daily journal. One card per calendar day, stored in SQLite, served by Flask to a single page, shown in a native window by `desktop.py`. See `README.md` for what it does and how to run and build it.

## Files

| File | Role |
|------|------|
| `app.py` | All routes, schema and migrations, search, statistics, backup, restore, demo switching |
| `templates/index.html` | The whole frontend: HTML, CSS and JS in one file |
| `templates/recovery.html` | Shown instead of the app when the journal is damaged, blocked or too new |
| `desktop.py` | Window, data folder, single instance, save dialogs, `--self-test` |
| `demo.py` | Deterministic sample journal (`fill(conn, today)`) |
| `integrations/` | `.ics` and bank `.csv` readers |
| `migrate.py` | One-time importer from a personal Excel log to a `.db` that Settings › Restore accepts |
| `static/` | Vendored fonts, Leaflet, Natural Earth map and town data, licenses |
| `packaging/` | Pinned versions, PyInstaller spec, build scripts, Inno Setup script, icon |
| `tests/` | `run_tests.sh` runs everything |

## Rules

- **Never point tests or experiments at a real journal.** Use `LOGGER_DB` (app.py) or `LOGGER_DATA_DIR` (desktop.py). `*.db` is ignored by git; keep it that way.
- Keep the single-file backend and single-file frontend, and no build step.
- Dates are `YYYY-MM-DD` strings everywhere. Never use `new Date(str)` without the `T12:00:00` suffix: UTC midnight parsing shifts the day in negative offsets. Use `App._dateAdd` and `App._daysBetween`.
- In `index.html`, never write `${{`, `{%` or `{#` in scripts. Jinja reads them first.
- No network requests unless `map_online` is set. New assets go in `static/`, with their license in `static/licenses/`.
- Everything from the journal goes through `App._esc` before it becomes HTML.
- `migrate.py` is tolerant of messy rows on purpose. Don't tighten it without a messy spreadsheet to test on.

## Data model

`PRAGMA user_version` holds the schema version (`SCHEMA_VERSION`, now 2). Databases from before 1.0 read as 0. To change the schema, add a function to `MIGRATIONS`, raise `SCHEMA_VERSION`, and add any new table to `_TABLES` so that restore copies it. All steps run in one transaction, after a verified `before-upgrade` backup.

| Table | Holds |
|-------|-------|
| `entries` | One row per day (primary key `date`): `log`, meals, `alcohol` ("0" to "10+"), `weight`, `calories` (Good/Meh/Bad), `sex`, `workout`, `wellness`, `gerd`, `quiet` |
| `activities`, `categories` | Names are unique, ignoring case. Deleting a category leaves its activities |
| `activity_log` | One row per thing done on a day: `activity_id`, optional `minutes`, `start_time`, `note` |
| `phases` | Named periods. `end_date` NULL means ongoing |
| `people`, `places` | The map. A `home` with no `end_date` lasts until that person's next home (`_mpChrono`) |
| `events`, `import_log`, `source_prefs` | Calendar events and transactions from files |
| `settings` | JSON values by key. `fields` says which day fields are shown |
| `unreadable_entries` | Only in upgraded journals that had rows whose date couldn't be read |

### Recorded, quiet, unknown

`CONTENT_FILTER` in `app.py` is the only definition of a recorded day, for the feed, calendar, search and statistics. Don't write a second one. `_entryIsEmpty` is its counterpart in the page. A day that fails it is **unknown**, never "nothing happened"; `quiet = 1` is how someone says nothing happened.

`gerd` is stored, exported and restored, but not shown and not part of `CONTENT_FILTER`. Merging therefore copies every stored row, not only days with content.

To add a day field: migration, `_TEXT_FIELDS` or its own check in `_entry_values`, `CONTENT_FILTER`, `_CSV_DAYS`, `FIELD_KEYS`, and in the page `_FIELDS`, `_entryIsEmpty` and `Day.render`.

## How saving works

- `Day` in `index.html` is the editor. It keeps changed fields in `dirty` and sends only those, one request at a time. What is typed during a save goes with the next one. A failed save stays on screen, says so, and retries.
- The server updates only the columns it is sent, so a field hidden in Settings survives.
- **Undo puts back only what the undone click changed**, never a snapshot of the day, because text may have been written since. Removed activities return under their old id.
- Every write carries `X-Logger-Mode`. The server answers 409 if the demo was entered or left in between, and a request keeps the journal it started on.

## Demo

The demo swaps the database path for a generated one in a temporary folder. It is a property of the running process and is never saved, so relaunching always opens the real journal. Backups, restore and imports are refused while it is on.

## Statistics

- The base is always recorded days up to today. Future days don't count.
- Minutes are only added where someone entered them, and shown with how many entries had them.
- A run is broken by a recorded day without the activity and by an unknown day. Time away reports how many of its days were unknown.
- Review sentences need enough days behind them and say nothing about ties.
- `TestStatisticsByRecount` recomputes everything slowly in plain Python on a generated journal. If you change a query, that is the test that matters.

## Tests

```bash
bash tests/run_tests.sh
```

- `test_frontend.js` and `test_map_arc.js` load the page's own script with a stubbed browser, so they can't drift from what ships.
- `test_api.py` covers routes, search and validation. `test_data.py` covers migration, statistics, backup and restore, demo isolation, imports and scale (50,000 records).
- `python desktop.py --self-test out.json` drives a real window with a throwaway journal: logging, saving, every view, export, and refusal of requests without the secret. The build workflow runs it on the packaged apps.
