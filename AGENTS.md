# AI Agent Guidance for Logger

## What this project is

A local, single-user personal daily journal.  Entries (one per calendar day)
live in a SQLite database (`logger.db`) and are served by a Flask backend to a
single-page frontend.

## Important files

| File | Role |
|------|------|
| `app.py` | Flask backend — all API routes, DB schema, search, validation |
| `templates/index.html` | Full frontend: HTML + all CSS + all JS in one file |
| `migrate.py` | One-time Excel → SQLite importer for historical data |
| `tests/test_api.py` | Python (pytest) — API contract tests |
| `tests/test_placeholder.js` | Node — log textarea placeholder text logic |
| `tests/test_map_arc.js` | Node — map arc geometry + home chronology helpers |
| `tests/test_show_empty.js` | Node — show-empty-days / phase coverage logic |
| `tests/run_tests.sh` | Canonical test runner (JS syntax check + node + pytest) |
| `tests/conftest.py` | Shared pytest fixtures (db_path, client) |
| `pytest.ini` | pytest config — testpaths, default flags |

## How to run

```bash
bash setup.sh          # first-time: install deps + install pre-push test hook
python3 app.py         # start server on port 8080 (uses logger.db)
bash tests/run_tests.sh  # run the full test suite
pytest                 # run Python tests only (uses pytest.ini defaults)
```

## Two servers: prod and test

Same code, two databases, two ports.  Both run as launchd agents (KeepAlive,
RunAtLoad) off this same directory, so any code change hits both after a
restart — Flask's reloader usually handles that on its own.

| | Prod | Test |
|---|---|---|
| URL | http://localhost:8080 | http://localhost:8081 |
| DB | `logger_prod.db` (real data, gitignored) | `logger.db` (seeded test data, tracked) |
| launchd label | `com.noahkeen.logger` | `com.noahkeen.logger.test` |
| Log | `logger_prod.log` | `logger_test.log` |
| Browser tab | "Logger" | "TEST — Logger" |

`DB_PATH` comes from the `LOGGER_DB` env var (default `logger.db`); port comes
from `PORT` or `--port`.  Seed scripts and tests hit `logger.db` / temp DBs
only — **never point them at `logger_prod.db`.**

```bash
LOGGER_DB=logger_prod.db PORT=8080 python3 app.py   # run prod by hand
launchctl kickstart -k gui/$UID/com.noahkeen.logger  # restart prod agent
```

## Data model

**entries** table — one row per calendar day (PK = `date TEXT` in `YYYY-MM-DD`).

| Column | Type | Notes |
|--------|------|-------|
| date | TEXT PK | YYYY-MM-DD |
| log | TEXT | Free-text journal entry |
| breakfast / lunch / dinner | TEXT | Meal notes |
| alcohol | TEXT | Number of drinks as a string ("0"–"10+") |
| weight | REAL | Body weight |
| calories | TEXT | Rating: "Good" / "Meh" / "Bad" |
| sex | INTEGER | 0 or 1 toggle |
| workout | TEXT | Free-text activity / steps |
| wellness | TEXT | Free-text ailments / notes |
| gerd | TEXT | Stored but **not surfaced in the UI or CONTENT_FILTER** — see below |
| created_at / updated_at | TEXT | ISO timestamps |

**phases** table — named life periods rendered as coloured vertical banners.

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| name | TEXT | Display label (e.g. "College") |
| start_date | TEXT | YYYY-MM-DD, required |
| end_date | TEXT | YYYY-MM-DD, optional (null = ongoing) |
| color | TEXT | Hex colour, defaults to #5B7FA6 |

**people / places** tables — the Map view.

| people | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| name | TEXT | Display name |
| color | TEXT | Hex colour; the person's pins and yarn lines |

| places | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| person_id | INTEGER | FK → people.id; deleting a person deletes their places |
| label | TEXT | Optional nickname ("The Brooklyn apartment") |
| address | TEXT | Geocoder's formatted address |
| lat / lng | REAL | Validated to ±90 / ±180 |
| start_date | TEXT | YYYY-MM-DD, required — the move-in date |
| end_date | TEXT | Optional.  **NULL means "until the next home starts"** |
| kind | TEXT | `home` or `trip`.  Only `home` rows get pins and yarn lines |

`init_db()` seeds a single person named `Me` when the table is empty, the
same way it seeds the `College` phase.

## CONTENT_FILTER — single source of truth for "non-empty day"

`CONTENT_FILTER` in `app.py` is a SQL boolean fragment used by every route
that distinguishes days with real content from empty placeholder rows:

- `GET /api/entries?content_only=1` — content-only feed mode
- `GET /api/calendar` — sidebar dot-counts

**Do not add a second inline WHERE clause for content checking.**  Both uses
import `CONTENT_FILTER` directly.  The whitespace-trim behaviour (entries with
only spaces/tabs are treated as empty) is tested in `TestCalendarContentFilter`.

## Feed modes (frontend)

The frontend renders the timeline in one of two modes depending on the
"Show empty days" checkbox:

| Mode | State | How it loads |
|------|-------|-------------|
| **Window mode** (show-empty ON) | `_windowStart` / `_windowEnd` set | `/api/entries/bulk` — loads a ±365-day window of every date; empty days get placeholder cards |
| **Content-only mode** (show-empty OFF) | `_contentStart` / `_contentEnd` set | `/api/entries?content_only=1` — loads only days with real content, paginated |

Infinite scroll in both modes extends the window/page via prepend (scrolling
up) and append (scrolling down).

## Search modes (frontend + backend)

| Query type | Detection | Backend route | Behaviour |
|-----------|-----------|---------------|-----------|
| **Pattern** (month name, day name, year, date fragment) | `_isPatternQuery()` + show_empty ON | `_search_with_empty()` | Cursor-paginated infinite scan — every matching date ever (past and future) |
| **Text** | everything else | `list_entries()` with q= | One-shot SQL LIKE — all matching DB rows returned at once |

Pattern queries bypass the `date <= today` cap so future Mondays / future
Novembers are reachable.

## Entry locking / unlocking

Past-year entries (year < current year) open in **locked** read-only mode.
The user must click the lock icon to edit them.  This is client-side only —
the API has no locked state; a PUT always succeeds.  The lock icon is an SVG
embedded inline in `_renderEditor()`.

## Validation (backend)

All write routes validate their input and return HTTP 400 on bad data:

- `date_str` on GET/PUT/DELETE `/api/entry/<date>` — must be a valid
  calendar date (e.g. `2020-02-30` is rejected).
- `weight` in upsert payload — must be numeric if present.
- Phase payloads (POST/PUT) — `name` required and non-empty; `start_date`
  required and valid; `end_date` if provided must be strictly after `start_date`.

See `TestInputValidation` in `tests/test_api.py`.

## gerd field — known gap

`gerd` is stored in the DB and returned by `GET /api/entry/<date>`, but it is
**not shown in the frontend editor** and **not included in CONTENT_FILTER**.
A gerd-only entry looks empty to the calendar, content-only feed, and the
show-empty toggle.  This is documented and tested in `TestGerdField`.  If you
implement gerd in the UI, also add it to `CONTENT_FILTER` and update
`_entryIsEmpty` / `_entryHasContent` in the frontend.

## Map view

A sixth view mode (`setViewMode('map')`) showing where each person has lived,
as pins labelled with the place's name and joined by a bowed "yarn" line in
the person's colour.

- **Leaflet + OpenStreetMap**, no API key and no billing account.  The library
  is lazy-loaded from unpkg the first time the tab is opened, so every other
  view still works offline; a load failure renders a message instead of
  throwing.
- **Geocoding** goes through `GET /api/geocode?q=`, which proxies OpenStreetMap
  Nominatim.  The proxy exists so we can send the User-Agent their usage policy
  requires, and it self-throttles to 1 request/second.  It uses certifi's CA
  bundle — macOS python.org builds ship no CA store and TLS verification fails
  without it.
- **`end_date` is derived, not required.**  `_mpChrono()` sorts a person's homes
  by `start_date`, numbers them, and fills `effective_end` from the next home's
  start.  Anything reading a stay's date range must go through it.
- **`_mpArc()`** builds the connector as a quadratic bezier bowed perpendicular
  to the chord.
- **The map always renders one date**, `_mpDate` (today until the scrubber
  moves).  `_mpSnapshot(people, places, date)` returns one pin per distinct
  address anyone had reached by then; `_mpMoves()` returns the moves that have
  already happened.  Homes sharing coordinates share a pin, whether that is one
  person who moved back or two people who moved in together — the pin is filled
  with one colour stripe per person living there right now, and none at all
  once everyone has moved out.
- **Pin names de-collide in screen space.**  `_mpPickLabels()` walks the name
  chips lived-in-first, then top to bottom, and returns the ones that would
  land on a chip already kept; `_mpDeclutter()` hides those with
  `visibility` (not `display`, so the boxes stay measurable) and re-runs on
  `zoomend`.  A crowded-out name comes back on hover, via `riseOnHover`.
- All five helpers are pure and are extracted out of `index.html` by
  `tests/test_map_arc.js`, so that test cannot drift from the shipped code.
- **Timeline scrubber** (`_mpTl*`): play/pause, a day-resolution range input
  from the first logged `start_date` to today, and three speeds in years per
  second.  Playback advances the date every frame but `_mpRenderMap()` compares
  a signature first and repaints only when the world actually changed —
  repainting otherwise would restart every animation mid-flight.
- New yarn is drawn on with a `stroke-dashoffset` transition (`_mpPullYarn`),
  and a pin that gains a second resident bounces (`_mpCelebrate`).  Both are
  driven off "was this on the map at the previous repaint?", so scrubbing
  backwards and forwards replays them.
- Hiding a person re-renders rather than toggling a Leaflet layer, because a
  shared pin has no single owning person.
- Pin popups call `GET /api/entries/count?start=&end=`, which uses
  `CONTENT_FILTER` — do not add a second inline content check.
- Jumping to the timeline sets `_mvReturnTarget` and switches mode, reusing the
  month/year path.  `resetFeed()` only scrolls within the already-loaded window,
  so it cannot reach a date years in the past.
- Leaflet's stylesheet is appended to `<head>` *after* the page's own `<style>`,
  so the popup/pin overrides are scoped to `#mp-map` to win on specificity.

## Tests

The test suite has three layers:

1. **JS syntax check** — `node --check` on the embedded `<script>` block in
   `templates/index.html`.
2. **Node unit tests** — `test_placeholder.js`, `test_show_empty.js`,
   `test_map_arc.js`: test
   pure JS helpers extracted from the frontend.
3. **Pytest API tests** — `tests/test_api.py`: 117 tests covering every route,
   edge case, and regression.  Each test class has a docstring explaining
   *what* was broken and *why* the fix is correct.

Run all three: `bash tests/run_tests.sh`

A **pre-push git hook** (`.git/hooks/pre-push`) blocks pushes when any test
fails.  Install it once per clone:

```bash
cp .git/hooks/pre-push .git/hooks/pre-push   # already there after first clone
chmod +x .git/hooks/pre-push                  # make executable if needed
```

`bash setup.sh` installs the hook automatically on first-time setup.

## Agent guidance

- Keep changes small and focused; this repo is intentionally compact.
- Preserve the single-file backend + frontend structure.
- All dates are `YYYY-MM-DD` strings throughout the stack.  Never use
  JavaScript `new Date(str)` without the `T12:00:00` suffix — UTC midnight
  parsing shifts the date by one day in negative-offset timezones.
- The `migrate.py` importer is intentionally tolerant of messy rows; do not
  tighten it without testing against a real messy spreadsheet.
- When adding a new content field: add it to `CONTENT_FILTER`, the upsert
  route, the bulk/list SELECT, `_entryIsEmpty`, and `_entryHasContent`.
- Link to this file and `README.md` rather than duplicating descriptions.
