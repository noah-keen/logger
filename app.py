#!/usr/bin/env python3
"""
Logger — Personal Daily Log App
================================
A local, single-user daily journal.  Entries live in a SQLite database
(logger.db) and are served by a Flask backend to a single-page frontend
(templates/index.html).

Run:   python app.py [--port PORT]   (defaults to 8080)
Open:  http://localhost:8080
"""
import os
import re
import ssl
import json
import time
import sqlite3
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, date, timedelta
from flask import Flask, render_template, request, jsonify

_DAY_NAMES = {
    'sunday': '0', 'monday': '1', 'tuesday': '2', 'wednesday': '3',
    'thursday': '4', 'friday': '5', 'saturday': '6',
    'sun': '0', 'mon': '1', 'tue': '2', 'wed': '3',
    'thu': '4', 'fri': '5', 'sat': '6',
}
_MONTH_NAMES = {
    'january': '01', 'february': '02', 'march': '03', 'april': '04',
    'may': '05', 'june': '06', 'july': '07', 'august': '08',
    'september': '09', 'october': '10', 'november': '11', 'december': '12',
    'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
    'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09',
    'oct': '10', 'nov': '11', 'dec': '12',
}

app = Flask(__name__)
DB_PATH = os.path.abspath(os.environ.get(
    'LOGGER_DB',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')))


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS entries (
            date        TEXT PRIMARY KEY,
            log         TEXT,
            breakfast   TEXT,
            lunch       TEXT,
            dinner      TEXT,
            alcohol     TEXT,
            weight      REAL,
            calories    TEXT,
            sex         INTEGER DEFAULT 0,
            workout     TEXT,
            wellness    TEXT,
            gerd        TEXT,
            created_at  TEXT,
            updated_at  TEXT
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS phases (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date   TEXT,
            color      TEXT DEFAULT '#5B7FA6'
        )
    ''')
    if not conn.execute("SELECT id FROM phases WHERE name = 'College'").fetchone():
        conn.execute(
            "INSERT INTO phases (name, start_date, end_date, color) VALUES (?,?,?,?)",
            ('College', '2012-09-08', '2016-08-01', '#5B7FA6')
        )
    conn.execute('''
        CREATE TABLE IF NOT EXISTS people (
            id    INTEGER PRIMARY KEY AUTOINCREMENT,
            name  TEXT NOT NULL,
            color TEXT DEFAULT '#5B7FA6'
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS places (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id  INTEGER NOT NULL,
            label      TEXT,
            address    TEXT NOT NULL,
            lat        REAL NOT NULL,
            lng        REAL NOT NULL,
            start_date TEXT NOT NULL,
            end_date   TEXT,
            kind       TEXT DEFAULT 'home',
            FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE CASCADE
        )
    ''')
    if not conn.execute('SELECT id FROM people LIMIT 1').fetchone():
        conn.execute("INSERT INTO people (name, color) VALUES ('Me', '#5B7FA6')")
    # ── Integration tables ──────────────────────────────────────────
    conn.execute('''
        CREATE TABLE IF NOT EXISTS import_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            source       TEXT    NOT NULL,
            filename     TEXT,
            imported_at  TEXT    NOT NULL,
            record_count INTEGER DEFAULT 0
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            import_id   INTEGER NOT NULL,
            date        TEXT    NOT NULL,
            source      TEXT    NOT NULL,
            event_type  TEXT    NOT NULL,
            title       TEXT,
            description TEXT,
            start_time  TEXT,
            end_time    TEXT,
            metadata    TEXT
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS source_prefs (
            source  TEXT PRIMARY KEY,
            visible INTEGER DEFAULT 1
        )
    ''')
    conn.commit()
    conn.close()


def _valid_date(s):
    try:
        datetime.strptime(str(s), '%Y-%m-%d')
        return True
    except (ValueError, TypeError):
        return False


def _validate_phase(d):
    name = (d.get('name') or '').strip()
    if not name:
        return False, 'name is required'
    start = d.get('start_date') or ''
    if not start:
        return False, 'start_date is required'
    if not _valid_date(start):
        return False, 'start_date must be a valid YYYY-MM-DD date'
    end = d.get('end_date') or None
    if end is not None:
        if not _valid_date(end):
            return False, 'end_date must be a valid YYYY-MM-DD date'
        if end <= start:
            return False, 'end_date must be after start_date'
    return True, None


def _validate_person(d):
    name = (d.get('name') or '').strip()
    if not name:
        return False, 'name is required'
    return True, None


def _validate_place(d, conn):
    if not conn.execute('SELECT id FROM people WHERE id = ?',
                        (d.get('person_id'),)).fetchone():
        return False, 'person_id must reference an existing person'
    address = (d.get('address') or '').strip()
    if not address:
        return False, 'address is required'
    for key, lo, hi in (('lat', -90, 90), ('lng', -180, 180)):
        try:
            v = float(d.get(key))
        except (TypeError, ValueError):
            return False, f'{key} must be a number'
        if not (lo <= v <= hi):
            return False, f'{key} must be between {lo} and {hi}'
    start = d.get('start_date') or ''
    if not start:
        return False, 'start_date is required'
    if not _valid_date(start):
        return False, 'start_date must be a valid YYYY-MM-DD date'
    end = d.get('end_date') or None
    if end is not None:
        if not _valid_date(end):
            return False, 'end_date must be a valid YYYY-MM-DD date'
        if end <= start:
            return False, 'end_date must be after start_date'
    if d.get('kind') not in (None, '', 'home', 'trip'):
        return False, "kind must be 'home' or 'trip'"
    return True, None


@app.route('/')
def index():
    return render_template('index.html', db_name=os.path.basename(DB_PATH))


@app.route('/api/entry/<date_str>', methods=['GET'])
def get_entry(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    conn = get_db()
    row = conn.execute('SELECT * FROM entries WHERE date = ?', (date_str,)).fetchone()
    conn.close()
    return jsonify(dict(row) if row else None)


_WS = "' '||char(9)||char(10)||char(13)"

CONTENT_FILTER = (
    f"(trim(log,{_WS}) != '' "
    f"OR trim(breakfast,{_WS}) != '' "
    f"OR trim(lunch,{_WS}) != '' "
    f"OR trim(dinner,{_WS}) != '' "
    "OR weight IS NOT NULL "
    "OR calories IS NOT NULL AND calories != '' "
    "OR sex = 1 "
    f"OR trim(workout,{_WS}) != '' "
    "OR wellness IS NOT NULL AND wellness != '' "
    "OR (alcohol IS NOT NULL AND alcohol != '' AND alcohol != '0'))"
)


def _is_pattern_query(q):
    q_lower = q.lower().strip()
    return (q_lower in _DAY_NAMES or q_lower in _MONTH_NAMES or
            bool(re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', q.strip())))


def _search_with_empty(q, limit, today_str, after=None, before=None):
    q_lower   = q.lower().strip()
    day_num   = _DAY_NAMES.get(q_lower)
    month_num = _MONTH_NAMES.get(q_lower)

    conn = get_db()
    db_rows = conn.execute(
        "SELECT date, wellness, breakfast, lunch, dinner, weight, calories, workout, sex, "
        "substr(coalesce(log,''),1,2000) as preview FROM entries ORDER BY date ASC"
    ).fetchall()
    min_row = conn.execute("SELECT MIN(date) FROM entries").fetchone()
    conn.close()

    db_by_date   = {r['date']: dict(r) for r in db_rows}
    min_date_str = min_row[0] if min_row and min_row[0] else today_str

    t = q.lower()
    text_match_dates = set()
    for ds, e in db_by_date.items():
        fields = [e.get('preview') or '', e.get('breakfast') or '', e.get('lunch') or '',
                  e.get('dinner') or '', e.get('workout') or '', str(e.get('alcohol') or '')]
        if any(t in f.lower() for f in fields):
            text_match_dates.add(ds)

    def day_matches(d):
        ds = d.isoformat()
        sqlite_w = str((d.weekday() + 1) % 7)
        return (
            (day_num   is not None and sqlite_w == day_num) or
            (month_num is not None and d.strftime('%m') == month_num) or
            (q in ds) or
            (ds in text_match_dates)
        )

    MAX_SCAN = 366 * 200

    if before:
        start = datetime.strptime(before, '%Y-%m-%d').date() - timedelta(days=1)
        results, d, n = [], start, 0
        while n < MAX_SCAN and len(results) < limit:
            if day_matches(d):
                results.append(d.isoformat())
            d -= timedelta(days=1)
            n += 1
    else:
        scan_from = (datetime.strptime(after, '%Y-%m-%d').date() + timedelta(days=1)
                     if after else datetime.strptime(min_date_str, '%Y-%m-%d').date())
        results, d, n = [], scan_from, 0
        while n < MAX_SCAN and len(results) < limit:
            if day_matches(d):
                results.append(d.isoformat())
            d += timedelta(days=1)
            n += 1

    has_more = len(results) == limit

    entries = []
    for ds in results:
        if ds in db_by_date:
            entries.append(db_by_date[ds])
        else:
            entries.append({'date': ds, 'wellness': None, 'breakfast': None,
                            'lunch': None, 'dinner': None, 'weight': None,
                            'calories': None, 'workout': None, 'sex': 0, 'preview': ''})

    return jsonify({'entries': entries, 'has_more': has_more})


@app.route('/api/entries', methods=['GET'])
def list_entries():
    q            = request.args.get('q', '').strip()
    before       = request.args.get('before', '').strip()
    after        = request.args.get('after',  '').strip()
    content_only = request.args.get('content_only', '').strip()
    show_empty   = request.args.get('show_empty', '').strip()
    today_str    = date.today().isoformat()

    if q and show_empty:
        lim = min(int(request.args.get('limit', 31)), 10000)
        return _search_with_empty(q, lim, today_str,
                                  after=after or None, before=before or None)

    limit        = 50000 if q else min(int(request.args.get('limit', 25)), 500)

    conditions = [] if (after or q) else ['date <= ?']
    params     = [] if (after or q) else [today_str]

    if content_only:
        conditions.append(CONTENT_FILTER)

    if q:
        q_lower = q.lower().strip()
        date_clauses, date_params = [], []

        if q_lower in _DAY_NAMES:
            date_clauses.append("strftime('%w', date) = ?")
            date_params.append(_DAY_NAMES[q_lower])
        if q_lower in _MONTH_NAMES:
            date_clauses.append("strftime('%m', date) = ?")
            date_params.append(_MONTH_NAMES[q_lower])
        date_clauses.append("date LIKE ?")
        date_params.append(f'%{q}%')

        text_clause = (
            "log LIKE ? OR breakfast LIKE ? OR lunch LIKE ? "
            "OR dinner LIKE ? OR workout LIKE ? OR alcohol LIKE ?"
        )
        t = f'%{q}%'
        conditions.append(f"({' OR '.join(date_clauses)} OR {text_clause})")
        params.extend(date_params + [t, t, t, t, t, t])

    if before:
        conditions.append('date < ?')
        params.append(before)
    if after:
        conditions.append('date >= ?')
        params.append(after)

    where = ('WHERE ' + ' AND '.join(conditions)) if conditions else ''
    order = 'ASC' if (after and not before) or (q and not before) else 'DESC'

    conn = get_db()
    rows = conn.execute(
        f'''SELECT date, wellness, breakfast, lunch, dinner,
               weight, calories, workout, sex,
               substr(coalesce(log,''), 1, 2000) as preview
            FROM entries {where}
            ORDER BY date {order} LIMIT ?''',
        params + [limit]
    ).fetchall()
    conn.close()

    entries = [dict(r) for r in rows]
    return jsonify({'entries': entries, 'has_more': len(entries) == limit})


@app.route('/api/calendar')
def get_calendar():
    conn = get_db()
    rows = conn.execute(
        f"SELECT substr(date,1,7) AS ym, COUNT(*) AS cnt "
        f"FROM entries WHERE {CONTENT_FILTER} "
        f"GROUP BY ym ORDER BY ym"
    ).fetchall()
    conn.close()

    cal = {}
    for row in rows:
        y, m = row['ym'].split('-')
        cal.setdefault(y, {})[m] = row['cnt']

    conn2 = get_db()
    min_row = conn2.execute("SELECT MIN(date) FROM entries").fetchone()
    conn2.close()
    min_date = min_row[0] if min_row and min_row[0] else date.today().isoformat()

    return jsonify({'cal': cal, 'min_date': min_date})


@app.route('/api/entries/bulk')
def bulk_entries():
    from_date = request.args.get('from', '')
    to_date   = request.args.get('to',   '')
    if not from_date or not to_date:
        return jsonify([])
    conn = get_db()
    rows = conn.execute(
        "SELECT date, wellness, breakfast, lunch, dinner, weight, calories, workout, sex, alcohol, "
        "substr(coalesce(log,''),1,2000) as preview FROM entries "
        "WHERE date >= ? AND date <= ? ORDER BY date ASC",
        [from_date, to_date]
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/entry/<date_str>', methods=['PUT', 'POST'])
def upsert_entry(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    d   = request.get_json() or {}
    now = datetime.now().isoformat()

    try:
        weight = float(d['weight']) if d.get('weight') else None
    except (ValueError, TypeError):
        return jsonify({'error': 'weight must be a number'}), 400

    conn = get_db()
    existing = conn.execute(
        'SELECT created_at FROM entries WHERE date = ?', (date_str,)
    ).fetchone()
    created_at = existing['created_at'] if existing else now

    conn.execute('''
        INSERT OR REPLACE INTO entries
        (date, log, breakfast, lunch, dinner, alcohol, weight,
         calories, sex, workout, wellness, gerd, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    ''', (
        date_str,
        d.get('log')       or None,
        d.get('breakfast') or None,
        d.get('lunch')     or None,
        d.get('dinner')    or None,
        d.get('alcohol')   or None,
        weight,
        d.get('calories')  or None,
        1 if d.get('sex') else 0,
        d.get('workout')   or None,
        d.get('wellness')  or None,
        d.get('gerd')      or None,
        created_at, now,
    ))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/entry/<date_str>', methods=['DELETE'])
def delete_entry(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    conn = get_db()
    conn.execute('DELETE FROM entries WHERE date = ?', (date_str,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/nearby')
def get_nearby():
    d = request.args.get('date', date.today().isoformat())
    conn = get_db()
    prev = conn.execute(
        "SELECT date FROM entries WHERE date < ? ORDER BY date DESC LIMIT 1", (d,)
    ).fetchone()
    nxt = conn.execute(
        "SELECT date FROM entries WHERE date > ? ORDER BY date ASC LIMIT 1", (d,)
    ).fetchone()
    conn.close()
    return jsonify({
        'prev': prev['date'] if prev else None,
        'next': nxt['date']  if nxt  else None,
    })


@app.route('/api/phases')
def list_phases():
    conn = get_db()
    rows = conn.execute('SELECT * FROM phases ORDER BY start_date').fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/phases', methods=['POST'])
def create_phase():
    d = request.get_json() or {}
    ok, err = _validate_phase(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    cur = conn.execute(
        'INSERT INTO phases (name, start_date, end_date, color) VALUES (?,?,?,?)',
        (d['name'].strip(), d['start_date'], d.get('end_date') or None, d.get('color', '#5B7FA6'))
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'id': new_id})


@app.route('/api/phases/<int:phase_id>', methods=['PUT'])
def update_phase(phase_id):
    d = request.get_json() or {}
    ok, err = _validate_phase(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    conn.execute(
        'UPDATE phases SET name=?, start_date=?, end_date=?, color=? WHERE id=?',
        (d['name'].strip(), d['start_date'], d.get('end_date') or None,
         d.get('color', '#5B7FA6'), phase_id)
    )
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/phases/<int:phase_id>', methods=['DELETE'])
def delete_phase(phase_id):
    conn = get_db()
    conn.execute('DELETE FROM phases WHERE id = ?', (phase_id,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


# ── People & places (map view) ─────────────────────────────────────────

@app.route('/api/people')
def list_people():
    conn = get_db()
    rows = conn.execute('SELECT * FROM people ORDER BY id').fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/people', methods=['POST'])
def create_person():
    d = request.get_json() or {}
    ok, err = _validate_person(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    cur = conn.execute('INSERT INTO people (name, color) VALUES (?,?)',
                       (d['name'].strip(), d.get('color', '#5B7FA6')))
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'id': new_id})


@app.route('/api/people/<int:person_id>', methods=['PUT'])
def update_person(person_id):
    d = request.get_json() or {}
    ok, err = _validate_person(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    conn.execute('UPDATE people SET name=?, color=? WHERE id=?',
                 (d['name'].strip(), d.get('color', '#5B7FA6'), person_id))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/people/<int:person_id>', methods=['DELETE'])
def delete_person(person_id):
    conn = get_db()
    conn.execute('DELETE FROM places WHERE person_id = ?', (person_id,))
    conn.execute('DELETE FROM people WHERE id = ?', (person_id,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/places')
def list_places():
    conn = get_db()
    rows = conn.execute(
        'SELECT * FROM places ORDER BY person_id, start_date'
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/places', methods=['POST'])
def create_place():
    d = request.get_json() or {}
    conn = get_db()
    ok, err = _validate_place(d, conn)
    if not ok:
        conn.close()
        return jsonify({'error': err}), 400
    cur = conn.execute(
        'INSERT INTO places (person_id, label, address, lat, lng, start_date, end_date, kind) '
        'VALUES (?,?,?,?,?,?,?,?)',
        (d['person_id'], (d.get('label') or '').strip(), d['address'].strip(),
         float(d['lat']), float(d['lng']), d['start_date'],
         d.get('end_date') or None, d.get('kind') or 'home')
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'id': new_id})


@app.route('/api/places/<int:place_id>', methods=['PUT'])
def update_place(place_id):
    d = request.get_json() or {}
    conn = get_db()
    ok, err = _validate_place(d, conn)
    if not ok:
        conn.close()
        return jsonify({'error': err}), 400
    conn.execute(
        'UPDATE places SET person_id=?, label=?, address=?, lat=?, lng=?, '
        'start_date=?, end_date=?, kind=? WHERE id=?',
        (d['person_id'], (d.get('label') or '').strip(), d['address'].strip(),
         float(d['lat']), float(d['lng']), d['start_date'],
         d.get('end_date') or None, d.get('kind') or 'home', place_id)
    )
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/places/<int:place_id>', methods=['DELETE'])
def delete_place(place_id):
    conn = get_db()
    conn.execute('DELETE FROM places WHERE id = ?', (place_id,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/entries/count')
def count_entries():
    """Number of days with real content in [start, end] — used by map pin popups."""
    start = request.args.get('start', '')
    end   = request.args.get('end', '')
    if not _valid_date(start) or not _valid_date(end):
        return jsonify({'error': 'start and end must be valid YYYY-MM-DD dates'}), 400
    conn = get_db()
    n = conn.execute(
        f'SELECT COUNT(*) FROM entries WHERE date >= ? AND date <= ? AND {CONTENT_FILTER}',
        (start, end)
    ).fetchone()[0]
    conn.close()
    return jsonify({'count': n})


_GEOCODE_LAST = [0.0]


def _ssl_ctx():
    """macOS python.org builds ship no CA store, so TLS verification fails out
    of the box.  Use certifi's bundle when it's importable, which it is on any
    machine that has ever run pip."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL_CTX = _ssl_ctx()


@app.route('/api/geocode')
def geocode():
    """Proxy to OpenStreetMap Nominatim so we can send a proper User-Agent."""
    q = (request.args.get('q') or '').strip()
    if len(q) < 3:
        return jsonify([])
    # ponytail: single global 1 req/s gate per Nominatim's usage policy.
    # Single-user app, so a process-wide sleep is enough; swap for a real
    # rate limiter if this ever serves more than one browser.
    wait = 1.0 - (time.monotonic() - _GEOCODE_LAST[0])
    if wait > 0:
        time.sleep(wait)
    _GEOCODE_LAST[0] = time.monotonic()
    url = 'https://nominatim.openstreetmap.org/search?' + urllib.parse.urlencode(
        {'q': q, 'format': 'json', 'limit': 5, 'addressdetails': 0})
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Logger personal journal (local single-user app)'})
    try:
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        return jsonify({'error': f'geocoding failed: {e}'}), 502
    return jsonify([
        {'address': d.get('display_name', ''),
         'lat': float(d['lat']), 'lng': float(d['lon'])}
        for d in data if d.get('lat') and d.get('lon')
    ])


@app.route('/api/stats')
def get_stats():
    conn = get_db()
    total = conn.execute(
        "SELECT COUNT(*) FROM entries WHERE log IS NOT NULL AND log != ''"
    ).fetchone()[0]
    years = [
        r[0] for r in conn.execute(
            "SELECT DISTINCT substr(date,1,4) AS y FROM entries "
            "WHERE y != '' ORDER BY y DESC"
        ).fetchall()
    ]
    conn.close()
    return jsonify({'total': total, 'years': years})


# ── Integration helpers ────────────────────────────────────────────────

def _get_importers():
    """Return a list of all registered importer instances."""
    from integrations.apple_calendar import ICSImporter
    from integrations.credit_card import CSVImporter
    return [ICSImporter(), CSVImporter()]


def _detect_and_import(tmp_path: str, original_filename: str) -> dict:
    """Run the first matching importer on tmp_path and persist results."""
    importers = _get_importers()
    importer  = next((i for i in importers if i.can_handle(original_filename)), None)
    if importer is None:
        return {'error': f'No importer found for {original_filename!r}'}

    evts = importer.run(tmp_path)

    now  = datetime.now().isoformat()
    conn = get_db()
    cur  = conn.execute(
        'INSERT INTO import_log (source, filename, imported_at, record_count) VALUES (?,?,?,?)',
        (importer.source_name, original_filename, now, len(evts))
    )
    import_id = cur.lastrowid

    conn.executemany(
        '''INSERT INTO events
           (import_id, date, source, event_type, title, description, start_time, end_time, metadata)
           VALUES (?,?,?,?,?,?,?,?,?)''',
        [
            (import_id, e.date, e.source, e.event_type, e.title,
             e.description, e.start_time, e.end_time,
             json.dumps(e.metadata) if e.metadata else '{}')
            for e in evts
        ]
    )
    # Ensure source_prefs row exists so it shows up in /api/sources
    conn.execute(
        'INSERT OR IGNORE INTO source_prefs (source, visible) VALUES (?,1)',
        (importer.source_name,)
    )
    conn.commit()
    conn.close()
    return {'ok': True, 'import_id': import_id, 'count': len(evts),
            'source': importer.source_name, 'filename': original_filename}


# ── Integration API routes ─────────────────────────────────────────────

@app.route('/api/events/<date_str>')
def get_events(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    conn   = get_db()
    hidden = {r[0] for r in conn.execute(
        "SELECT source FROM source_prefs WHERE visible = 0"
    ).fetchall()}
    rows   = conn.execute(
        '''SELECT e.id, e.date, e.source, e.event_type, e.title,
                  e.description, e.start_time, e.end_time, e.metadata
           FROM events e
           WHERE e.date = ?
           ORDER BY CASE WHEN e.start_time IS NULL THEN 0 ELSE 1 END,
                    e.start_time, e.title''',
        (date_str,)
    ).fetchall()
    conn.close()
    events = []
    for row in rows:
        ev = dict(row)
        if ev['source'] in hidden:
            continue
        try:
            ev['metadata'] = json.loads(ev['metadata'] or '{}')
        except Exception:
            ev['metadata'] = {}
        events.append(ev)
    sources = sorted({e['source'] for e in events})
    return jsonify({'events': events, 'sources': sources})


@app.route('/api/import', methods=['POST'])
def do_import():
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400
    f        = request.files['file']
    filename = f.filename or 'upload'
    suffix   = os.path.splitext(filename)[1] or '.tmp'
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        f.save(tmp.name)
        tmp_path = tmp.name
    try:
        result = _detect_and_import(tmp_path, filename)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


@app.route('/api/import/log')
def get_import_log():
    conn = get_db()
    rows = conn.execute(
        'SELECT * FROM import_log ORDER BY imported_at DESC'
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/import/<int:import_id>', methods=['DELETE'])
def delete_import(import_id):
    conn = get_db()
    conn.execute('DELETE FROM events    WHERE import_id = ?', (import_id,))
    conn.execute('DELETE FROM import_log WHERE id        = ?', (import_id,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/sources')
def get_sources():
    conn = get_db()
    rows = conn.execute(
        'SELECT source, visible FROM source_prefs ORDER BY source'
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/sources/<source>/toggle', methods=['POST'])
def toggle_source(source):
    conn = get_db()
    conn.execute(
        '''INSERT INTO source_prefs (source, visible) VALUES (?, 1)
           ON CONFLICT(source) DO UPDATE SET visible = 1 - visible''',
        (source,)
    )
    conn.commit()
    row = conn.execute(
        'SELECT visible FROM source_prefs WHERE source = ?', (source,)
    ).fetchone()
    conn.close()
    return jsonify({'source': source, 'visible': row['visible'] if row else 1})


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int,
                        default=int(__import__('os').environ.get('PORT', 8080)))
    args = parser.parse_args()
    init_db()
    print(f'\n\033[1;33m 🗒️  Logger\033[0m [{os.path.basename(DB_PATH)}] is running → \033[4mhttp://localhost:{args.port}\033[0m\n')
    app.run(debug=True, port=args.port)
