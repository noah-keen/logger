#!/usr/bin/env python3
"""
Logger: a private daily journal of what you did.

One SQLite file holds everything; this Flask app serves it to a single-page
frontend (templates/index.html).  desktop.py wraps both in a native window.

Run for development:  python app.py [--port PORT]   then open http://localhost:8080
"""
import os
import re
import csv
import functools
import hmac
import io
import json
import math
import sqlite3
import shutil
import ssl
import sys
import tempfile
import time
import unicodedata
import hashlib
import urllib.parse
import urllib.request
import uuid
import zipfile
import zlib
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, date, timedelta

from flask import (Flask, abort, g, has_app_context, jsonify, make_response, render_template,
                   request, send_file)
from werkzeug.exceptions import HTTPException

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

APP_VERSION    = '1.0.0'
SCHEMA_VERSION = 2

_HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
app = Flask(__name__, template_folder=os.path.join(_HERE, 'templates'),
            static_folder=os.path.join(_HERE, 'static'))
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.config['DESKTOP'] = False      # desktop.py turns this on
app.config['TOKEN']   = None       # desktop.py sets a per-launch secret

DB_PATH = os.path.abspath(os.environ.get(
    'LOGGER_DB',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')))

# Demo mode swaps the whole database for a generated one.  It is a property of
# the running process, never saved: relaunching always opens the real journal.
_DEMO = {'path': None}
# Set at start-up when the journal can't be opened; the UI becomes a repair page.
_PROBLEM = {'kind': None, 'detail': ''}


class NewerDatabase(Exception):
    """The journal was written by a later version of Logger."""


def _connect(path):
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    # One definition of a word, shared by SQL and Python.
    conn.create_function('words', 1, lambda s: len(str(s).split()) if s is not None else 0, deterministic=True)
    return conn


def get_db():
    # A request stays with the journal it started on, even if someone enters
    # or leaves the demo while it runs.
    pinned = g.get('journal') if has_app_context() else None
    return _connect(pinned or _DEMO['path'] or DB_PATH)


@contextmanager
def db():
    """One connection, one transaction: commits on success, rolls back on error."""
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


# ── Schema ─────────────────────────────────────────────────────────────
#
# PRAGMA user_version holds the schema version.  Databases from before 1.0
# never set it, so they read as 0 and run every step; each step therefore has
# to be safe on a database that already has some of the tables.

DEFAULT_CATEGORIES = [
    ('Work', '#2F6FBE'), ('Making', '#D9920A'), ('Learning', '#7A4FBF'),
    ('Movement', '#6BA02A'), ('People', '#B23A2E'), ('Play', '#0A9C93'),
    ('Home', '#9C5A1E'), ('Out and about', '#C4408A'),
]
FIELD_KEYS = ('log', 'breakfast', 'lunch', 'dinner', 'alcohol', 'calories',
              'weight', 'workout', 'wellness', 'sex')


def _migrate_1(conn, fresh):
    """The pre-1.0 tables."""
    for sql in ("""
        CREATE TABLE IF NOT EXISTS entries (
            date TEXT PRIMARY KEY, log TEXT, breakfast TEXT, lunch TEXT, dinner TEXT,
            alcohol TEXT, weight REAL, calories TEXT, sex INTEGER DEFAULT 0,
            workout TEXT, wellness TEXT, gerd TEXT, created_at TEXT, updated_at TEXT)""", """
        CREATE TABLE IF NOT EXISTS phases (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            start_date TEXT NOT NULL, end_date TEXT, color TEXT DEFAULT '#5B7FA6')""", """
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            color TEXT DEFAULT '#5B7FA6')""", """
        CREATE TABLE IF NOT EXISTS places (
            id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL,
            label TEXT, address TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
            start_date TEXT NOT NULL, end_date TEXT, kind TEXT DEFAULT 'home',
            FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE CASCADE)""", """
        CREATE TABLE IF NOT EXISTS import_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, filename TEXT,
            imported_at TEXT NOT NULL, record_count INTEGER DEFAULT 0)""", """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, import_id INTEGER NOT NULL,
            date TEXT NOT NULL, source TEXT NOT NULL, event_type TEXT NOT NULL,
            title TEXT, description TEXT, start_time TEXT, end_time TEXT, metadata TEXT)""", """
        CREATE TABLE IF NOT EXISTS source_prefs (
            source TEXT PRIMARY KEY, visible INTEGER DEFAULT 1)"""):
        conn.execute(sql)
    if not conn.execute('SELECT 1 FROM people LIMIT 1').fetchone():
        conn.execute("INSERT INTO people (name, color) VALUES ('Me', '#5B7FA6')")


def _pad(ds):
    """'2020-1-5' → '2020-01-05'.  Before 1.0, such dates were let through."""
    m = re.fullmatch(r'\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?\s*', str(ds or ''))
    out = f'{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}' if m else None
    return out if _valid_date(out) else None


def _fill_day(conn, ds, values):
    """Write `values` into the day's blanks.  Never changes what is there."""
    row = conn.execute('SELECT * FROM entries WHERE date = ?', (ds,)).fetchone()
    if row is None:
        cols = {'date': ds, **values}
        conn.execute(f"INSERT INTO entries ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
        return True
    new = {k: v for k, v in values.items() if v not in (None, '', 0) and row[k] in (None, '', 0)}
    if new:
        conn.execute(f"UPDATE entries SET {', '.join(k + ' = ?' for k in new)} WHERE date = ?", (*new.values(), ds))
    return bool(new)


def _repair_dates(conn):
    """Give every record a proper date.  Two rows for one day become one, with
    both texts.  Rows whose date can't be read are moved aside, not deleted."""
    text = ('log', 'breakfast', 'lunch', 'dinner', 'workout', 'wellness', 'gerd')
    for row in conn.execute('SELECT rowid AS _rowid, * FROM entries').fetchall():
        if _valid_date(row['date']):
            continue
        d = dict(row)
        rowid, good = d.pop('_rowid'), _pad(d.pop('date'))
        if not good:
            conn.execute('CREATE TABLE IF NOT EXISTS unreadable_entries AS SELECT * FROM entries WHERE 0')
            conn.execute('INSERT INTO unreadable_entries SELECT * FROM entries WHERE rowid = ?', (rowid,))
        else:
            there = conn.execute('SELECT * FROM entries WHERE date = ?', (good,)).fetchone()
            _fill_day(conn, good, d)
            for k in text if there else ():
                if d[k] and there[k] and d[k] != there[k]:
                    conn.execute(f'UPDATE entries SET {k} = ? WHERE date = ?', (f'{there[k]}\n\n{d[k]}', good))
        conn.execute('DELETE FROM entries WHERE rowid = ?', (rowid,))
    for table in ('phases', 'places'):
        for r in conn.execute(f'SELECT id, start_date, end_date FROM {table}').fetchall():
            fixed = [_pad(r[k]) or r[k] for k in ('start_date', 'end_date')]
            if fixed != [r['start_date'], r['end_date']]:
                conn.execute(f'UPDATE {table} SET start_date = ?, end_date = ? WHERE id = ?', (*fixed, r['id']))


def _migrate_2(conn, fresh):
    """Activities, categories, settings, and confirmed quiet days."""
    _repair_dates(conn)
    if 'quiet' not in {r['name'] for r in conn.execute('PRAGMA table_info(entries)')}:
        conn.execute('ALTER TABLE entries ADD COLUMN quiet INTEGER DEFAULT 0')
    for sql in ("""
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            color TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0)""", """
        CREATE TABLE activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            archived INTEGER NOT NULL DEFAULT 0, created_at TEXT)""", """
        CREATE TABLE activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
            minutes INTEGER, start_time TEXT, note TEXT,
            created_at TEXT, updated_at TEXT)""",
        'CREATE INDEX idx_activity_log_date ON activity_log(date)',
        'CREATE INDEX idx_activity_log_activity ON activity_log(activity_id, date)',
        'CREATE INDEX IF NOT EXISTS idx_events_date ON events(date)', """
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"""):
        conn.execute(sql)
    conn.executemany('INSERT INTO categories (name, color, position) VALUES (?,?,?)',
                     [(n, c, i) for i, (n, c) in enumerate(DEFAULT_CATEGORIES)])
    if fresh:
        # New journals start with activities and a journal box.  People coming
        # from an older Logger keep every field they were already using.
        conn.execute("INSERT INTO settings VALUES ('fields', ?)",
                     (json.dumps({k: k == 'log' for k in FIELD_KEYS}),))


MIGRATIONS = [_migrate_1, _migrate_2]


def _migrate(conn):
    """Bring `conn` up to SCHEMA_VERSION in a single transaction."""
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    if version > SCHEMA_VERSION:
        raise NewerDatabase(version)
    fresh = not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'entries'").fetchone()
    previous, conn.isolation_level = conn.isolation_level, None
    try:
        conn.execute('BEGIN IMMEDIATE')
        for step in MIGRATIONS[version:]:
            step(conn, fresh)
        conn.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
        conn.execute('COMMIT')
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise
    finally:
        conn.isolation_level = previous


def init_db():
    """Create or upgrade the journal at DB_PATH, backing it up before any upgrade."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = _connect(DB_PATH)
    try:
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        has_data = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'entries'").fetchone()
        if has_data and version < SCHEMA_VERSION:
            create_backup('before-upgrade')
        if version != SCHEMA_VERSION:
            _migrate(conn)
    finally:
        conn.close()


def startup():
    """init_db for real launches: never crashes on a bad file, reports it instead."""
    _PROBLEM.update(kind=None, detail='')
    try:
        if os.path.exists(DB_PATH) and os.path.getsize(DB_PATH):
            conn = _connect(DB_PATH)
            try:
                result = conn.execute('PRAGMA quick_check').fetchone()[0]
            finally:
                conn.close()
            if result != 'ok':
                raise sqlite3.DatabaseError(result)
        init_db()
    except NewerDatabase:
        _PROBLEM.update(kind='newer')
    except (sqlite3.OperationalError, OSError) as e:
        # Locked, read-only, disk full: nothing is wrong with the journal itself.
        _PROBLEM.update(kind='blocked', detail=str(e)[:200])
    except sqlite3.DatabaseError as e:
        _PROBLEM.update(kind='damaged', detail=str(e)[:200])
    else:
        auto_backup()


# ── Backups ────────────────────────────────────────────────────────────
#
# A backup is a .zip holding `logger.db` (a complete, consistent copy) and a
# readable `manifest.json`.  Restore also accepts a bare logger.db, which is
# how a pre-1.0 journal moves into the desktop app.

AUTO_BACKUPS_KEPT = 14


def backup_dir():
    # Two journals in one folder (a real one and a test one) must not share copies.
    stem = os.path.splitext(os.path.basename(DB_PATH))[0]
    return os.path.join(os.path.dirname(DB_PATH), 'Backups' if stem == 'logger' else f'Backups {stem}')


def _counts(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    n = lambda t: conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] if t in tables else 0
    first, last = conn.execute('SELECT MIN(date), MAX(date) FROM entries').fetchone()
    return {'days': n('entries'), 'activities': n('activities'), 'activity_entries': n('activity_log'),
            'phases': n('phases'), 'places': n('places'), 'events': n('events'),
            'first_day': first, 'last_day': last}


def write_backup(target, source=None):
    """Write a verified backup of `source` (default: the open journal) to `target`."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = os.path.join(tmp, 'logger.db')
        src, dst = _connect(source or _DEMO['path'] or DB_PATH), _connect(copy)
        try:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise sqlite3.DatabaseError('backup copy failed its integrity check')
            manifest = {
                'format': 'logger-backup', 'format_version': 1, 'app_version': APP_VERSION,
                'schema_version': dst.execute('PRAGMA user_version').fetchone()[0],
                'created_at': datetime.now().isoformat(timespec='seconds'),
                'contents': _counts(dst),
            }
        finally:
            src.close()
            dst.close()
        with open(copy, 'rb') as fh:
            manifest['sha256'] = hashlib.file_digest(fh, 'sha256').hexdigest()
        part = target + '.part'
        with zipfile.ZipFile(part, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json', json.dumps(manifest, indent=2))
            z.write(copy, 'logger.db')
        os.replace(part, target)
    return manifest


def create_backup(kind):
    os.makedirs(backup_dir(), exist_ok=True)
    stem = f'logger-{kind}-{datetime.now():%Y-%m-%d-%H%M%S}'
    path, n = os.path.join(backup_dir(), stem + '.zip'), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(backup_dir(), f'{stem}-{n}.zip')
    write_backup(path, DB_PATH)
    return path


_BACKUP_NAME = re.compile(r'^logger-(auto|manual|before-[a-z]+)-(\d{4}-\d\d-\d\d)-(\d{6})(?:-\d+)?\.zip$')


def list_backups():
    out = []
    for name in (os.listdir(backup_dir()) if os.path.isdir(backup_dir()) else []):
        m = _BACKUP_NAME.match(name)
        if m:
            t = m[3]
            out.append({'name': name, 'kind': m[1], 'created': f'{m[2]}T{t[:2]}:{t[2:4]}:{t[4:]}',
                        'size': os.path.getsize(os.path.join(backup_dir(), name))})
    return sorted(out, key=lambda b: (b['created'], b['name']), reverse=True)


def auto_backup():
    """At most one automatic backup a day, once there is something to protect."""
    # ponytail: keeps the newest 14 automatic copies only; add monthly keepers
    # if someone needs to reach back further than two weeks of use.
    try:
        today = date.today().isoformat()       # look at all of them: a clock can jump back
        if any(b['kind'] == 'auto' and b['created'][:10] == today for b in list_backups()):
            return
        conn = _connect(DB_PATH)
        try:
            c = _counts(conn)
        finally:
            conn.close()
        if not (c['days'] or c['places']):
            return
        create_backup('auto')
        for old in [b for b in list_backups() if b['kind'] == 'auto'][AUTO_BACKUPS_KEPT:]:
            os.unlink(os.path.join(backup_dir(), old['name']))
    except (OSError, sqlite3.Error) as e:
        app.logger.warning('automatic backup failed: %s', e)


# ── Request guards ─────────────────────────────────────────────────────

_LOCAL_HOSTS = {'127.0.0.1', 'localhost'}


@app.before_request
def _guard():
    """Only this machine's own Logger window may talk to the journal.

    Other web pages can send requests to localhost, so check the Host header
    (DNS rebinding), the Origin of anything that writes, and, in the desktop
    app, a secret that only the app's window was given.
    """
    if request.host.rsplit(':', 1)[0] not in _LOCAL_HOSTS:
        return jsonify({'error': 'forbidden'}), 403
    demo_path = _DEMO['path']
    g.journal = demo_path or DB_PATH
    origin = request.headers.get('Origin')
    if request.method != 'GET' and origin and origin != f'http://{request.host}':
        return jsonify({'error': 'forbidden'}), 403
    token = app.config['TOKEN']
    if token and request.endpoint != 'static':
        given = request.args.get('k') if request.path == '/' else None
        if not hmac.compare_digest((given or request.cookies.get('logger_key', '')).encode(), token.encode()):
            return jsonify({'error': 'forbidden'}), 403
    # A page opened on the demo must never write to the real journal, or the
    # other way round, even if an autosave was still in flight at the switch.
    mode = request.headers.get('X-Logger-Mode')
    if request.method != 'GET' and mode and mode != ('demo' if demo_path else 'personal'):
        return jsonify({'error': 'Logger switched journals. Reload and try again.', 'reload': True}), 409
    if _PROBLEM['kind'] and request.path.startswith('/api/') and not request.path.startswith('/api/recovery'):
        return jsonify({'error': 'The journal could not be opened.'}), 503


@app.after_request
def _headers(resp):
    # The page can only ever talk to Logger itself.  Street-map tiles are the
    # single exception, and only once someone has turned them on.
    tiles = ' https://tile.openstreetmap.org' if g.get('map_online') else ''
    resp.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
        f"style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:{tiles}; "
        "connect-src 'self'; frame-ancestors 'none'")
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    if request.path.startswith('/api/'):
        resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.errorhandler(HTTPException)
def _http_error(e):
    if request.path.startswith('/api/'):
        return jsonify({'error': e.description}), e.code
    return e


@app.errorhandler(sqlite3.Error)
def _db_error(e):
    app.logger.error('database error: %s', e)
    return jsonify({'error': f'Logger could not write to its data file ({e}).'}), 500


def _body():
    d = request.get_json(silent=True)
    if d is None:
        d = {}
    if not isinstance(d, dict):
        abort(400, 'expected a JSON object')
    return d


_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')


def _color(value, default='#5B7FA6'):
    return value if isinstance(value, str) and _COLOR.match(value) else default


def _valid_date(s):
    # strptime alone accepts "2020-1-5", which would file one day under two keys.
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', str(s)):
        return False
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
    if _PROBLEM['kind'] == 'blocked':
        startup()                       # it may have cleared by now
    if _PROBLEM['kind']:
        resp = make_response(render_template('recovery.html', problem=_PROBLEM,
                                             backups=list_backups(), folder=os.path.dirname(DB_PATH)))
    else:
        if not _DEMO['path']:
            auto_backup()
        settings = _settings()
        g.map_online = settings.get('map_online')
        resp = make_response(render_template(
            'index.html', settings=settings, demo=bool(_DEMO['path']), version=APP_VERSION,
            desktop=app.config['DESKTOP'], data_dir=os.path.dirname(DB_PATH),
            is_test=not app.config['DESKTOP'] and 'prod' not in os.path.basename(DB_PATH)))
    if app.config['TOKEN']:
        resp.set_cookie('logger_key', app.config['TOKEN'], httponly=True, samesite='Strict')
    resp.headers['Cache-Control'] = 'no-store'
    return resp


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
    "OR (alcohol IS NOT NULL AND alcohol != '' AND alcohol != '0') "
    "OR quiet = 1 "
    "OR EXISTS (SELECT 1 FROM activity_log al WHERE al.date = entries.date))"
)


def _is_pattern_query(q):
    q_lower = q.lower().strip()
    return (q_lower in _DAY_NAMES or q_lower in _MONTH_NAMES or
            bool(re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', q.strip())))



_FEED_COLS = ("date, wellness, breakfast, lunch, dinner, weight, calories, workout, sex, "
              "alcohol, quiet")


def _like(q):
    """LIKE pattern matching `q` literally (use with ESCAPE '\')."""
    return '%' + re.sub(r'([\\%_])', r'\\\1', q) + '%'


_TEXT_MATCH = '(' + ' OR '.join(
    [f"{c} LIKE :q ESCAPE '\\'" for c in
     ('log', 'breakfast', 'lunch', 'dinner', 'workout', 'alcohol', 'wellness')] +
    ["""EXISTS (SELECT 1 FROM activity_log al JOIN activities a ON a.id = al.activity_id
                WHERE al.date = entries.date
                  AND (a.name LIKE :q ESCAPE '\\' OR al.note LIKE :q ESCAPE '\\'))"""]) + ')'


def _attach_activities(conn, rows):
    """Give each feed row its `acts`: what was logged that day, in logged order."""
    days = {r['date']: r for r in rows}
    for r in rows:
        r['acts'] = []
    if days:
        for a in conn.execute(
                """SELECT al.date, a.name, al.minutes, al.note, c.color
                   FROM activity_log al JOIN activities a ON a.id = al.activity_id
                   LEFT JOIN categories c ON c.id = a.category_id
                   WHERE al.date BETWEEN ? AND ? ORDER BY al.id""", (min(days), max(days))):
            if a['date'] in days:
                days[a['date']]['acts'].append(
                    {'name': a['name'], 'minutes': a['minutes'], 'note': a['note'], 'color': a['color']})
    return rows


def _search_with_empty(q, limit, today_str, after=None, before=None):
    q_lower   = q.lower().strip()
    day_num   = _DAY_NAMES.get(q_lower)
    month_num = _MONTH_NAMES.get(q_lower)

    conn = get_db()
    db_by_date = {r['date']: dict(r) for r in conn.execute(
        f"SELECT {_FEED_COLS}, substr(coalesce(log,''),1,2000) AS preview FROM entries")}
    text_match_dates = {r[0] for r in conn.execute(
        f'SELECT date FROM entries WHERE {_TEXT_MATCH}', {'q': _like(q)})}
    min_date_str = min(db_by_date, default=today_str)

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
        d, step = date.fromisoformat(before) - timedelta(days=1), -1
    else:
        d, step = (date.fromisoformat(after) + timedelta(days=1) if after
                   else date.fromisoformat(min_date_str)), 1
    results, n = [], 0
    while n < MAX_SCAN and len(results) < limit:
        if day_matches(d):
            results.append(d.isoformat())
        d += timedelta(days=step)
        n += 1

    blank = {'wellness': None, 'breakfast': None, 'lunch': None, 'dinner': None, 'weight': None,
             'calories': None, 'workout': None, 'sex': 0, 'alcohol': None, 'quiet': 0, 'preview': ''}
    entries = [db_by_date.get(ds) or {'date': ds, **blank} for ds in results]
    _attach_activities(conn, entries)
    conn.close()
    return jsonify({'entries': entries, 'has_more': len(results) == limit})


def _filter_sql(args):
    """WHERE clause for the feed's text query and drill-down filters.

    Everything a chart or statistic can be clicked through to is expressible
    here, so "show me the days behind this number" is always the same query.
    """
    cond, p = [], {}
    q = args.get('q', '').strip()
    if q:
        ql, parts = q.lower(), [_TEXT_MATCH, "date LIKE :q ESCAPE '\\'"]
        p['q'] = _like(q)
        if ql in _DAY_NAMES:
            parts.append("strftime('%w', date) = :qdow")
            p['qdow'] = _DAY_NAMES[ql]
        if ql in _MONTH_NAMES:
            parts.append("strftime('%m', date) = :qmon")
            p['qmon'] = _MONTH_NAMES[ql]
        cond.append('(' + ' OR '.join(parts) + ')')
    for key, col in (('activity', 'al.activity_id'), ('category', 'a.category_id')):
        v = args.get(key, type=int)
        if v is not None:
            # category 0 means "no category"
            test = f'{col} IS NULL' if key == 'category' and v == 0 else f'{col} = :{key}'
            p[key] = v
            cond.append('EXISTS (SELECT 1 FROM activity_log al JOIN activities a ON a.id = al.activity_id '
                        f'WHERE al.date = entries.date AND {test})')
    for key, op in (('from', '>='), ('to', '<=')):
        if _valid_date(args.get(key, '')):
            cond.append(f'date {op} :{key}')
            p[key] = args[key]
    if args.get('dow', type=int) in range(7):
        cond.append("strftime('%w', date) = :dow")
        p['dow'] = str(args.get('dow', type=int))
    return cond, p


@app.route('/api/entries', methods=['GET'])
def list_entries():
    q            = request.args.get('q', '').strip()
    before       = request.args.get('before', '').strip()
    after        = request.args.get('after',  '').strip()
    limit        = request.args.get('limit', type=int)
    today_str    = date.today().isoformat()
    for d in (before, after):
        if d and not _valid_date(d):
            return jsonify({'error': f'Invalid date: {d!r}'}), 400

    if q and request.args.get('show_empty', '').strip():
        return _search_with_empty(q, max(1, min(limit or 31, 100000)), today_str,
                                  after=after or None, before=before or None)

    cond, p = _filter_sql(request.args)
    filtered = bool(cond)
    limit = max(1, min(limit or (50000 if filtered else 25), 50000 if filtered else 500))
    if not (after or filtered):
        cond.append('date <= :today')
        p['today'] = today_str
    if request.args.get('content_only', '').strip():
        cond.append(CONTENT_FILTER)
    if before:
        cond.append('date < :before')
        p['before'] = before
    if after:
        cond.append('date >= :after')
        p['after'] = after

    order = request.args.get('order', '').upper()
    if order not in ('ASC', 'DESC'):
        order = 'ASC' if (after or filtered) and not before else 'DESC'
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    # Show the part of a long entry that matched, not always its beginning.
    preview = ("CASE WHEN :raw != '' AND instr(lower(log), :raw) > 1500 "
               "THEN '…' || substr(log, instr(lower(log), :raw) - 200, 1800) "
               "ELSE substr(coalesce(log,''), 1, 2000) END AS preview")
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            f'SELECT {_FEED_COLS}, {preview} FROM entries {where} ORDER BY date {order} LIMIT :limit',
            {**p, 'limit': limit, 'raw': q.lower()})]
        _attach_activities(conn, rows)
    return jsonify({'entries': rows, 'has_more': len(rows) == limit})


@app.route('/api/entries/summary')
def summarize_entries():
    """How many days match a search or filter, when, and how they spread out."""
    cond, p = _filter_sql(request.args)
    cond.append(CONTENT_FILTER)
    with db() as conn:
        dates = [r[0] for r in conn.execute(
            f"SELECT date FROM entries WHERE {' AND '.join(cond)} ORDER BY date", p)]
        first = _first_day(conn)
    months = Counter(d[:7] for d in dates)
    return jsonify({'count': len(dates), 'first': dates[0] if dates else None,
                    'last': dates[-1] if dates else None, 'months': months, 'history_start': first})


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
        f"SELECT {_FEED_COLS}, substr(coalesce(log,''),1,2000) AS preview FROM entries "
        "WHERE date >= ? AND date <= ? ORDER BY date ASC",
        [from_date, to_date]
    ).fetchall()
    rows = _attach_activities(conn, [dict(r) for r in rows])
    conn.close()
    return jsonify(rows)


_TEXT_FIELDS = ('log', 'breakfast', 'lunch', 'dinner', 'alcohol', 'calories', 'workout', 'wellness', 'gerd')


def _entry_values(d):
    """Validated column values for the keys present in `d`, and only those."""
    out = {}
    for k in _TEXT_FIELDS:
        if k in d:
            if d[k] is not None and not isinstance(d[k], (str, int, float)):
                abort(400, f'{k} must be text')
            out[k] = str(d[k]) if d[k] not in (None, '') else None
    if 'weight' in d:
        try:
            out['weight'] = float(d['weight']) if d['weight'] else None
        except (ValueError, TypeError):
            abort(400, 'weight must be a number')
        if out['weight'] is not None and not (math.isfinite(out['weight']) and out['weight'] > 0):
            abort(400, 'weight must be a positive number')
    for k in ('sex', 'quiet'):
        if k in d:
            out[k] = 1 if d[k] else 0
    return out


def _save_entry(conn, date_str, values):
    """Create or update one day.  Columns not in `values` keep what they had.

    That matters: the editor only sends the fields it is showing, so a field
    someone has hidden in Settings must survive every save untouched.
    """
    now = datetime.now().isoformat()
    conn.execute('INSERT OR IGNORE INTO entries (date, created_at, updated_at) VALUES (?,?,?)',
                 (date_str, now, now))
    sets = ''.join(f', {k} = :{k}' for k in values)
    conn.execute(f'UPDATE entries SET updated_at = :_now{sets} WHERE date = :_date',
                 {**values, '_now': now, '_date': date_str})


@app.route('/api/entry/<date_str>', methods=['PUT', 'POST'])
def upsert_entry(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    values = _entry_values(_body())
    with db() as conn:
        _save_entry(conn, date_str, values)
    return jsonify({'ok': True})


@app.route('/api/entry/<date_str>', methods=['DELETE'])
def delete_entry(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    conn = get_db()
    conn.execute('DELETE FROM activity_log WHERE date = ?', (date_str,))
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
    d = _body()
    ok, err = _validate_phase(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    cur = conn.execute(
        'INSERT INTO phases (name, start_date, end_date, color) VALUES (?,?,?,?)',
        (d['name'].strip(), d['start_date'], d.get('end_date') or None, _color(d.get('color')))
    )
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'id': new_id})


@app.route('/api/phases/<int:phase_id>', methods=['PUT'])
def update_phase(phase_id):
    d = _body()
    ok, err = _validate_phase(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    conn.execute(
        'UPDATE phases SET name=?, start_date=?, end_date=?, color=? WHERE id=?',
        (d['name'].strip(), d['start_date'], d.get('end_date') or None,
         _color(d.get('color')), phase_id)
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
    d = _body()
    ok, err = _validate_person(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    cur = conn.execute('INSERT INTO people (name, color) VALUES (?,?)',
                       (d['name'].strip(), _color(d.get('color'))))
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'id': new_id})


@app.route('/api/people/<int:person_id>', methods=['PUT'])
def update_person(person_id):
    d = _body()
    ok, err = _validate_person(d)
    if not ok:
        return jsonify({'error': err}), 400
    conn = get_db()
    conn.execute('UPDATE people SET name=?, color=? WHERE id=?',
                 (d['name'].strip(), _color(d.get('color')), person_id))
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
    d = _body()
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
    d = _body()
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


@functools.lru_cache(maxsize=1)
def _cities():
    with open(os.path.join(app.static_folder, 'map', 'cities.json'), encoding='utf-8') as f:
        return [(_plain(' '.join((n, a, c))), _plain(n), n, a, c, lat, lng)
                for n, a, c, lat, lng in json.load(f)]


def _plain(s):
    """Lower case without accents or punctuation, so 'Sao Paulo' finds São Paulo."""
    s = ''.join(c for c in unicodedata.normalize('NFKD', s or '') if not unicodedata.combining(c))
    return re.sub(r'[^\w]+', ' ', s.lower()).strip()


def _find_city(q):
    words = _plain(q).split()
    if not words:
        return []
    full = ' '.join(words)
    # Every word must start a word of "city region country"; the list is in
    # order of population, so the best known of several namesakes comes first.
    hits = [c for c in _cities() if all(re.search(r'\b' + re.escape(w), c[0]) for w in words)]
    hits.sort(key=lambda c: (c[1] != full, not c[1].startswith(words[0])))
    return [{'address': ', '.join(dict.fromkeys(x for x in (n, a, c) if x)), 'lat': lat, 'lng': lng}
            for _, _, n, a, c, lat, lng in hits[:6]]


@app.route('/api/geocode')
def geocode():
    """Find a place by name.

    Offline by default: a list of about 7,300 towns and cities ships with the
    app.  Only when the user turns on street maps does the search go to
    OpenStreetMap Nominatim, proxied so we can send a proper User-Agent.
    """
    q = (request.args.get('q') or '').strip()
    if len(q) < 3:
        return jsonify([])
    if not _settings()['map_online']:
        return jsonify(_find_city(q))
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
    except Exception:
        return jsonify(_find_city(q))      # no connection: the built-in list still works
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

    calendar = importer.source_name == 'apple_calendar'
    try:
        evts = importer.run(tmp_path)
    except Exception as e:              # third-party parsers fail in many ways
        app.logger.warning('import failed: %s', e)
        return {'error': f'This file can’t be read as {"a calendar" if calendar else "a bank statement"}.'}
    if not evts:
        return {'error': 'No events were found in this file.' if calendar else
                'No transactions were found. Logger looks for columns called date, description and amount (or debit and credit).'}
    stem = lambda path: os.path.splitext(os.path.basename(path))[0]
    for e in evts:                      # a calendar with no name of its own is named after its file
        if e.metadata.get('calendar') == stem(tmp_path):
            e.metadata = {**e.metadata, 'calendar': stem(original_filename)}

    now  = datetime.now().isoformat()
    conn = get_db()
    # Statements and calendars overlap from one export to the next.  Skip what
    # is already here one for one, so two equal coffees in a day still count.
    key  = lambda e: (e['date'], e['title'], e['start_time'], e['end_time'], json.loads(e['metadata'] or '{}').get('amount'))
    have = Counter(key(r) for r in conn.execute('SELECT * FROM events WHERE source = ?', (importer.source_name,)))
    new  = []
    for e in evts:
        k = (e.date, e.title, e.start_time, e.end_time, e.metadata.get('amount'))
        if have[k]:
            have[k] -= 1
        else:
            new.append(e)
    evts = new
    if not evts:
        conn.close()
        return {'ok': True, 'count': 0, 'source': importer.source_name, 'filename': original_filename}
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


# ── Settings ───────────────────────────────────────────────────────────

def _is_int(lo, hi):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


_SETTINGS = {
    'week_start':  (1, _is_int(0, 6)),
    'show_empty':  (True, lambda v: isinstance(v, bool)),
    'theme':       ('auto', lambda v: v in ('auto', 'light', 'dark')),
    'weight_unit': ('lb', lambda v: v in ('lb', 'kg')),
    'map_online':  (False, lambda v: isinstance(v, bool)),
    'fields':      ({k: True for k in FIELD_KEYS},
                    lambda v: isinstance(v, dict) and all(isinstance(x, bool) for x in v.values())),
}


def _settings():
    with db() as conn:
        stored = {r['key']: r['value'] for r in conn.execute('SELECT key, value FROM settings')}
    out = {}
    for key, (default, ok) in _SETTINGS.items():
        out[key] = default
        try:
            v = json.loads(stored[key])
            if ok(v):
                out[key] = v
        except (KeyError, ValueError):
            pass
    out['fields'] = {k: out['fields'].get(k, True) for k in FIELD_KEYS}
    return out


@app.route('/api/settings', methods=['GET', 'PUT'])
def settings_route():
    if request.method == 'PUT':
        d = _body()
        for k, v in d.items():
            if k not in _SETTINGS or not _SETTINGS[k][1](v):
                return jsonify({'error': f'Invalid setting: {k}'}), 400
        with db() as conn:
            conn.executemany('INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                             [(k, json.dumps(v)) for k, v in d.items()])
    return jsonify(_settings())


# ── Activities ─────────────────────────────────────────────────────────

def _clean_name(value, what):
    name = ' '.join(str(value or '').split())
    if not name:
        abort(400, f'{what} needs a name')
    if len(name) > 80:
        abort(400, f'{what} names can be up to 80 characters')
    return name


def _category_id(conn, value):
    if value in (None, '', 0):
        return None
    if not isinstance(value, int) or not conn.execute('SELECT 1 FROM categories WHERE id = ?', (value,)).fetchone():
        abort(400, 'that category does not exist')
    return value


def _log_values(d):
    """Validated optional details of one logged activity."""
    out = {}
    if 'minutes' in d:
        m = d['minutes']
        if m in (None, ''):
            out['minutes'] = None
        else:
            try:
                m = int(m)
            except (TypeError, ValueError, OverflowError):
                abort(400, 'duration must be a whole number of minutes')
            if not 1 <= m <= 1440:
                abort(400, 'duration must be between 1 minute and 24 hours')
            out['minutes'] = m
    if 'start_time' in d:
        t = d['start_time'] or None
        if t is not None and not re.match(r'^([01]\d|2[0-3]):[0-5]\d$', str(t)):
            abort(400, 'start time must look like 07:30')
        out['start_time'] = t
    if 'note' in d:
        out['note'] = (str(d['note']).strip() or None) if d['note'] is not None else None
    return out


_LOG_SELECT = """SELECT al.id, al.date, al.activity_id, al.minutes, al.start_time, al.note,
                        a.name, a.category_id, c.name AS category, c.color
                 FROM activity_log al JOIN activities a ON a.id = al.activity_id
                 LEFT JOIN categories c ON c.id = a.category_id"""


def _day_log(conn, date_str):
    return [dict(r) for r in conn.execute(f'{_LOG_SELECT} WHERE al.date = ? ORDER BY al.id', (date_str,))]


def _find_or_create_activity(conn, name, category_id=None):
    row = conn.execute('SELECT id, archived FROM activities WHERE name = ?', (name,)).fetchone()
    if row:
        if row['archived']:
            conn.execute('UPDATE activities SET archived = 0 WHERE id = ?', (row['id'],))
        return row['id'], False
    cur = conn.execute('INSERT INTO activities (name, category_id, created_at) VALUES (?,?,?)',
                       (name, category_id, datetime.now().isoformat()))
    return cur.lastrowid, True


def _add_log(conn, date_str, activity_id, values, log_id=None):
    """`log_id` puts a removed record back under its old id (undo), so it returns
    to its place in the day and earlier undo steps still find it."""
    now = datetime.now().isoformat()
    if log_id is not None:
        used = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'activity_log'").fetchone()
        if not isinstance(log_id, int) or not used or not 0 < log_id <= used[0] \
                or conn.execute('SELECT 1 FROM activity_log WHERE id = ?', (log_id,)).fetchone():
            log_id = None
    _save_entry(conn, date_str, {'quiet': 0})
    v = {'minutes': None, 'start_time': None, 'note': None, **values}
    return conn.execute(
        'INSERT INTO activity_log (id, date, activity_id, minutes, start_time, note, created_at, updated_at) '
        'VALUES (?,?,?,?,?,?,?,?)',
        (log_id, date_str, activity_id, v['minutes'], v['start_time'], v['note'], now, now)).lastrowid


@app.route('/api/day/<date_str>')
def get_day(date_str):
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    with db() as conn:
        row = conn.execute('SELECT * FROM entries WHERE date = ?', (date_str,)).fetchone()
        return jsonify({'entry': dict(row) if row else None, 'log': _day_log(conn, date_str)})


@app.route('/api/day/<date_str>', methods=['PUT'])
def restore_day(date_str):
    """Put a whole day back exactly as an earlier GET returned it (undo)."""
    if not _valid_date(date_str):
        return jsonify({'error': f'Invalid date: {date_str!r}'}), 400
    d = _body()
    entry, log = d.get('entry'), d.get('log') or []
    with db() as conn:
        conn.execute('DELETE FROM activity_log WHERE date = ?', (date_str,))
        if entry is None:
            conn.execute('DELETE FROM entries WHERE date = ?', (date_str,))
        else:
            _save_entry(conn, date_str, _entry_values(entry))
        for item in log:
            # By id first: the activity may have been renamed since.
            known = conn.execute('SELECT id FROM activities WHERE id = ?', (item.get('activity_id'),)).fetchone()
            aid = known['id'] if known else _find_or_create_activity(conn, _clean_name(item.get('name'), 'An activity'))[0]
            _add_log(conn, date_str, aid, _log_values(item), item.get('id'))
        return jsonify({'ok': True, 'log': _day_log(conn, date_str)})


@app.route('/api/log', methods=['POST'])
def add_log():
    d = _body()
    if not _valid_date(d.get('date')):
        return jsonify({'error': 'date must be a valid YYYY-MM-DD date'}), 400
    values = _log_values(d)
    with db() as conn:
        if d.get('activity_id'):
            row = conn.execute('SELECT id FROM activities WHERE id = ?', (d['activity_id'],)).fetchone()
            if not row and not d.get('name'):
                return jsonify({'error': 'that activity does not exist'}), 404
        else:
            row = None
        if row:
            aid, created = row['id'], False
        else:
            aid, created = _find_or_create_activity(
                conn, _clean_name(d.get('name'), 'An activity'), _category_id(conn, d.get('category_id')))
        log_id = _add_log(conn, d['date'], aid, values, d.get('id'))
        row = dict(conn.execute(f'{_LOG_SELECT} WHERE al.id = ?', (log_id,)).fetchone())
        times = conn.execute('SELECT COUNT(*) FROM activity_log WHERE date = ? AND activity_id = ?',
                             (d['date'], aid)).fetchone()[0]
    return jsonify({'ok': True, 'item': row, 'created': created, 'times_today': times})


@app.route('/api/log/<int:log_id>', methods=['PUT', 'DELETE'])
def edit_log(log_id):
    with db() as conn:
        if not conn.execute('SELECT 1 FROM activity_log WHERE id = ?', (log_id,)).fetchone():
            return jsonify({'error': 'that activity is no longer on this day'}), 404
        if request.method == 'DELETE':
            conn.execute('DELETE FROM activity_log WHERE id = ?', (log_id,))
            return jsonify({'ok': True})
        values = _log_values(_body())
        sets = ''.join(f', {k} = :{k}' for k in values)
        conn.execute(f'UPDATE activity_log SET updated_at = :_now{sets} WHERE id = :_id',
                     {**values, '_now': datetime.now().isoformat(), '_id': log_id})
        return jsonify({'ok': True, 'item': dict(conn.execute(f'{_LOG_SELECT} WHERE al.id = ?', (log_id,)).fetchone())})


@app.route('/api/suggestions')
def suggestions():
    """Activities worth offering as one-tap buttons for a day.

    Recent use counts most, with a nudge for things usually done on that
    weekday.  Anything already logged that day is left out.
    """
    d = request.args.get('date', '')
    if not _valid_date(d):
        return jsonify({'error': 'date must be a valid YYYY-MM-DD date'}), 400
    with db() as conn:
        rows = conn.execute("""
            SELECT a.id, a.name, c.color,
                   SUM(CASE WHEN julianday(:d) - julianday(al.date) <= 30  THEN 3.0
                            WHEN julianday(:d) - julianday(al.date) <= 120 THEN 1.0 ELSE 0.1 END
                     + CASE WHEN strftime('%w', al.date) = strftime('%w', :d)
                             AND julianday(:d) - julianday(al.date) <= 120 THEN 2.0 ELSE 0 END) AS score
            FROM activities a JOIN activity_log al ON al.activity_id = a.id
            LEFT JOIN categories c ON c.id = a.category_id
            WHERE a.archived = 0 AND al.date <= :d
              AND a.id NOT IN (SELECT activity_id FROM activity_log WHERE date = :d)
            GROUP BY a.id ORDER BY score DESC, a.name LIMIT 12""", {'d': d}).fetchall()
    return jsonify([{'id': r['id'], 'name': r['name'], 'color': r['color']} for r in rows])


@app.route('/api/activities')
def list_activities():
    with db() as conn:
        return jsonify([dict(r) for r in conn.execute("""
            SELECT a.id, a.name, a.category_id, a.archived, c.name AS category, c.color,
                   COUNT(al.id) AS times, COUNT(DISTINCT al.date) AS days,
                   MIN(al.date) AS first, MAX(al.date) AS last
            FROM activities a LEFT JOIN categories c ON c.id = a.category_id
            LEFT JOIN activity_log al ON al.activity_id = a.id
            GROUP BY a.id ORDER BY days DESC, a.name""")])


@app.route('/api/activities/<int:aid>', methods=['PUT', 'DELETE'])
def edit_activity(aid):
    with db() as conn:
        row = conn.execute('SELECT * FROM activities WHERE id = ?', (aid,)).fetchone()
        if not row:
            return jsonify({'error': 'that activity does not exist'}), 404
        if request.method == 'DELETE':
            n = conn.execute('SELECT COUNT(*) FROM activity_log WHERE activity_id = ?', (aid,)).fetchone()[0]
            if n and request.args.get('entries') != str(n):
                # The caller has to state how much history goes with it.
                return jsonify({'error': f'{row["name"]} is logged {n} times', 'entries': n}), 409
            conn.execute('DELETE FROM activities WHERE id = ?', (aid,))
            return jsonify({'ok': True})
        d = _body()
        name = _clean_name(d['name'], 'An activity') if 'name' in d else row['name']
        clash = conn.execute('SELECT id, name FROM activities WHERE name = ? AND id != ?', (name, aid)).fetchone()
        if clash:
            return jsonify({'error': f'You already have an activity called {clash["name"]}',
                            'merge_into': clash['id']}), 409
        conn.execute('UPDATE activities SET name = ?, category_id = ?, archived = ? WHERE id = ?', (
            name, _category_id(conn, d['category_id']) if 'category_id' in d else row['category_id'],
            int(bool(d['archived'])) if 'archived' in d else row['archived'], aid))
    return jsonify({'ok': True})


@app.route('/api/activities/<int:aid>/merge', methods=['POST'])
def merge_activity(aid):
    into = _body().get('into')
    with db() as conn:
        ids = {r[0] for r in conn.execute('SELECT id FROM activities WHERE id IN (?,?)', (aid, into))}
        if ids != {aid, into} or aid == into:
            return jsonify({'error': 'choose two different activities to merge'}), 400
        moved = conn.execute('UPDATE activity_log SET activity_id = ? WHERE activity_id = ?', (into, aid)).rowcount
        conn.execute('DELETE FROM activities WHERE id = ?', (aid,))
    return jsonify({'ok': True, 'moved': moved})


@app.route('/api/categories')
def list_categories():
    with db() as conn:
        return jsonify([dict(r) for r in conn.execute("""
            SELECT c.*, COUNT(a.id) AS activities FROM categories c
            LEFT JOIN activities a ON a.category_id = c.id GROUP BY c.id ORDER BY c.position, c.id""")])


@app.route('/api/categories', methods=['POST'])
def create_category():
    d = _body()
    name = _clean_name(d.get('name'), 'A category')
    with db() as conn:
        if conn.execute('SELECT 1 FROM categories WHERE name = ?', (name,)).fetchone():
            return jsonify({'error': f'You already have a category called {name}'}), 409
        pos = conn.execute('SELECT COALESCE(MAX(position), -1) + 1 FROM categories').fetchone()[0]
        cur = conn.execute('INSERT INTO categories (name, color, position) VALUES (?,?,?)',
                           (name, _color(d.get('color')), pos))
    return jsonify({'ok': True, 'id': cur.lastrowid})


@app.route('/api/categories/<int:cid>', methods=['PUT', 'DELETE'])
def edit_category(cid):
    with db() as conn:
        row = conn.execute('SELECT * FROM categories WHERE id = ?', (cid,)).fetchone()
        if not row:
            return jsonify({'error': 'that category does not exist'}), 404
        if request.method == 'DELETE':
            conn.execute('DELETE FROM categories WHERE id = ?', (cid,))   # its activities become uncategorised
            return jsonify({'ok': True})
        d = _body()
        name = _clean_name(d['name'], 'A category') if 'name' in d else row['name']
        if conn.execute('SELECT 1 FROM categories WHERE name = ? AND id != ?', (name, cid)).fetchone():
            return jsonify({'error': f'You already have a category called {name}'}), 409
        conn.execute('UPDATE categories SET name = ?, color = ? WHERE id = ?',
                     (name, _color(d.get('color'), row['color']), cid))
    return jsonify({'ok': True})


# ── Statistics ─────────────────────────────────────────────────────────
#
# Rules every number below follows:
#   * A day is "tracked" when it passes CONTENT_FILTER.  Days that don't are
#     unknown, never "did nothing"; a confirmed quiet day is tracked.
#   * Counting is by distinct day unless a figure says "times".
#   * Time totals only ever add up durations someone typed in, and always
#     travel with how many entries had one.
#   * Future-dated entries are plans, so statistics stop at today.

_DAY = timedelta(days=1)


def _first_day(conn):
    return conn.execute(f'SELECT MIN(date) FROM entries WHERE {CONTENT_FILTER} AND date <= ?',
                        (date.today().isoformat(),)).fetchone()[0]


def _tracked(conn, start, end):
    return [r[0] for r in conn.execute(
        f'SELECT date FROM entries WHERE {CONTENT_FILTER} AND date BETWEEN ? AND ? ORDER BY date', (start, end))]


def _span(start, end):
    """Number of calendar days from start to end, inclusive."""
    return max(0, (date.fromisoformat(end) - date.fromisoformat(start)).days + 1)


def longest_run(days):
    """Longest run of consecutive dates in a sorted, distinct list."""
    best, run_start, prev = None, None, None
    for ds in days:
        d = date.fromisoformat(ds)
        if prev is None or d - prev != _DAY:
            run_start = d
        n = (d - run_start).days + 1
        if best is None or n > best['days']:
            best = {'days': n, 'start': run_start.isoformat(), 'end': ds}
        prev = d
    return best


def current_run(days, today):
    """Length of the run still going: it may end today or yesterday, since
    today usually isn't written up yet."""
    if not days:
        return 0
    last = date.fromisoformat(days[-1])
    if (date.fromisoformat(today) - last).days > 1:
        return 0
    n, d, have = 0, last, set(days)
    while d.isoformat() in have:
        n, d = n + 1, d - _DAY
    return n


def longest_gap(days, tracked):
    """Longest stretch between two consecutive occurrences, and how much of it
    was simply not tracked (so it can't be read as "didn't do it")."""
    best = None
    for a, b in zip(days, days[1:]):
        n = _span(a, b) - 2
        if n > 0 and (best is None or n > best['days']):
            best = {'days': n, 'after': a, 'before': b}
    if best:
        seen = sum(1 for t in tracked if best['after'] < t < best['before'])
        best['untracked'] = best['days'] - seen
    return best


def _shift_year(ds, years):
    d = date.fromisoformat(ds)
    try:
        return d.replace(year=d.year + years).isoformat()
    except ValueError:                       # Feb 29 in a common year
        return d.replace(year=d.year + years, day=28).isoformat()


def _range_for(preset, first, today):
    """(start, end, prev_start, prev_end) for a named range; prev is None if
    there is no equivalent earlier period."""
    t = date.fromisoformat(today)
    m = re.match(r'^(\d{1,3})d$', preset)
    if m and int(m[1]) >= 1:
        n = int(m[1])
        start = t - timedelta(days=n - 1)
        return start.isoformat(), today, (start - timedelta(days=n)).isoformat(), (start - _DAY).isoformat()
    if re.match(r'^[1-9]\d{3}$', preset):
        start, end = f'{preset}-01-01', min(f'{preset}-12-31', today)
        if end < start:
            end = f'{preset}-12-31'
        return start, end, _shift_year(start, -1), _shift_year(end, -1)
    return first or today, today, None, None


def _bucketer(start, end):
    """Weeks for short ranges, months for longer, years for a decade or more."""
    n = _span(start, end)
    if n <= 100:
        return 'week', lambda ds: (lambda d: (d - timedelta(days=d.weekday())).isoformat())(date.fromisoformat(ds))
    if n <= 366 * 8:
        return 'month', lambda ds: ds[:7]
    return 'year', lambda ds: ds[:4]


def _buckets(start, end, key):
    out, d, last = [], date.fromisoformat(start), date.fromisoformat(end)
    while d <= last:
        k = key(d.isoformat())
        if not out or out[-1] != k:
            out.append(k)
        d += _DAY
    return out


@app.route('/api/patterns')
def patterns():
    today = date.today().isoformat()
    with db() as conn:
        first = _first_day(conn)
        if not first:
            return jsonify({'empty': True})
        start, end, p_start, p_end = _range_for(request.args.get('range', '90d'), first, today)
        tracked = _tracked(conn, start, end)
        prev_tracked = _tracked(conn, p_start, p_end) if p_start else []
        rows = conn.execute("""
            SELECT al.date, al.activity_id, al.minutes, a.name, a.category_id
            FROM activity_log al JOIN activities a ON a.id = al.activity_id
            WHERE al.date BETWEEN ? AND ?""", (min(p_start or start, start), end)).fetchall()
        cats = {r['id']: dict(r) for r in conn.execute('SELECT id, name, color FROM categories')}
        fields = [dict(r) for r in conn.execute(
            'SELECT date, weight, alcohol FROM entries WHERE date BETWEEN ? AND ? ORDER BY date', (start, end))]
        words = conn.execute(
            f'SELECT COUNT(*) AS days, COALESCE(SUM(words(log)), 0) AS words FROM entries '
            f"WHERE date BETWEEN ? AND ? AND trim(coalesce(log,''),{_WS}) != ''", (start, end)).fetchone()

    unit, key = _bucketer(start, end)
    buckets = _buckets(start, end, key)
    pos = {b: i for i, b in enumerate(buckets)}
    acts, by_cat = {}, defaultdict(lambda: [0] * len(buckets))
    dow_items, minutes, timed, times = [0] * 7, 0, 0, 0
    for r in rows:
        a = acts.setdefault(r['activity_id'], {
            'id': r['activity_id'], 'name': r['name'], 'category_id': r['category_id'],
            'color': cats.get(r['category_id'], {}).get('color'),
            '_days': set(), '_prev': set(), 'times': 0, 'minutes': 0, 'timed': 0})
        if r['date'] < start:
            if p_end and r['date'] <= p_end:
                a['_prev'].add(r['date'])
            continue
        a['_days'].add(r['date'])
        a['times'] += 1
        times += 1
        if r['minutes']:
            a['minutes'] += r['minutes']
            a['timed'] += 1
            minutes += r['minutes']
            timed += 1
        by_cat[r['category_id'] or 0][pos[key(r['date'])]] += 1
        dow_items[(date.fromisoformat(r['date']).weekday() + 1) % 7] += 1

    out = []
    for a in acts.values():
        days, prev = a.pop('_days'), a.pop('_prev')
        if not days:
            continue
        spark = [0] * len(buckets)
        for d in days:
            spark[pos[key(d)]] += 1
        out.append({**a, 'days': len(days), 'prev_days': len(prev), 'last': max(days), 'spark': spark})
    out.sort(key=lambda a: (-a['days'], -a['times'], a['name'].lower()))

    # Only offer a comparison when the earlier period was tracked about as
    # well; otherwise a "drop" may only mean the journal wasn't being kept.
    comparable = bool(prev_tracked and p_start >= first and
                      len(prev_tracked) >= 0.5 * max(1, len(tracked)))
    dow_days, bucket_tracked = [0] * 7, [0] * len(buckets)
    for d in tracked:
        dow_days[(date.fromisoformat(d).weekday() + 1) % 7] += 1
        bucket_tracked[pos[key(d)]] += 1
    drinks = Counter()
    for f in fields:
        if f['alcohol'] not in (None, ''):
            m = re.match(r'\d+', f['alcohol'])
            if m:
                drinks[key(f['date'])] += int(m[0])
    return jsonify({
        'from': start, 'to': end, 'first_day': first,
        'days': _span(start, end), 'tracked': len(tracked),
        # days that could have been tracked: nothing before the journal began
        'possible': _span(max(start, first), end) if end >= first else 0,
        'prev': {'from': p_start, 'to': p_end, 'tracked': len(prev_tracked), 'comparable': comparable} if p_start else None,
        'times': times, 'minutes': minutes, 'timed': timed,
        'words': words['words'], 'written_days': words['days'],
        'unit': unit, 'buckets': buckets, 'bucket_tracked': bucket_tracked, 'activities': out,
        'categories': [{'id': c, 'name': cats[c]['name'] if c else 'No category',
                        'color': cats[c]['color'] if c else None, 'counts': v, 'total': sum(v)}
                       for c, v in sorted(by_cat.items(), key=lambda kv: -sum(kv[1]))],
        'dow': [{'items': dow_items[i], 'tracked': dow_days[i]} for i in range(7)],
        'weight': [[f['date'], f['weight']] for f in fields if f['weight'] is not None],
        'drinks': [drinks[b] for b in buckets] if sum(drinks.values()) else None,
    })


@app.route('/api/activities/<int:aid>/history')
def activity_history(aid):
    today = date.today().isoformat()
    with db() as conn:
        a = conn.execute("""SELECT a.*, c.name AS category, c.color FROM activities a
                            LEFT JOIN categories c ON c.id = a.category_id WHERE a.id = ?""", (aid,)).fetchone()
        if not a:
            return jsonify({'error': 'that activity does not exist'}), 404
        rows = conn.execute('SELECT date, minutes, note FROM activity_log WHERE activity_id = ? AND date <= ? '
                            'ORDER BY date, id', (aid, today)).fetchall()
        first = _first_day(conn)
        tracked = _tracked(conn, first, today) if first else []
        together = conn.execute("""
            SELECT b.id, b.name, c.color, COUNT(DISTINCT o.date) AS days
            FROM activity_log m JOIN activity_log o ON o.date = m.date AND o.activity_id != m.activity_id
            JOIN activities b ON b.id = o.activity_id LEFT JOIN categories c ON c.id = b.category_id
            WHERE m.activity_id = ? AND m.date <= ? GROUP BY b.id ORDER BY days DESC, b.name LIMIT 5""",
            (aid, today)).fetchall()
    per_day = {}
    for r in rows:
        d = per_day.setdefault(r['date'], [0, 0])
        d[0] += 1
        d[1] += r['minutes'] or 0
    days = sorted(per_day)
    dow = [0] * 7
    for d in days:
        dow[(date.fromisoformat(d).weekday() + 1) % 7] += 1
    timed = [r['minutes'] for r in rows if r['minutes']]
    tracked_dow = [0] * 7
    since = [t for t in tracked if days and t >= days[0]]
    for d in since:
        tracked_dow[(date.fromisoformat(d).weekday() + 1) % 7] += 1
    return jsonify({
        'activity': dict(a), 'history_start': first,
        'days': [[d, *per_day[d]] for d in days], 'times': len(rows),
        'first': days[0] if days else None, 'last': days[-1] if days else None,
        'minutes': sum(timed), 'timed': len(timed), 'longest_minutes': max(timed, default=None),
        'run': longest_run(days), 'current_run': current_run(days, today),
        'gap': longest_gap(days, tracked), 'dow': dow, 'tracked_dow': tracked_dow,
        'tracked_since_first': len(since),
        'tracked_days': [t for t in tracked if days and t >= days[0][:4]], 'together': [dict(r) for r in together],
        'notes': [{'date': r['date'], 'note': r['note'], 'minutes': r['minutes']}
                  for r in reversed(rows) if r['note']][:12],
    })


# ── Rings and Year in Review ───────────────────────────────────────────

# Word count of `log` in SQL: collapse is approximate for runs of blanks, so
# newlines count as separators and doubled spaces are squeezed once.
@app.route('/api/rings')
def rings():
    """Every tracked day up to today: [date, words written, [[category, things logged], …]]."""
    today = date.today().isoformat()
    with db() as conn:
        cats = [dict(r) for r in conn.execute('SELECT id, name, color FROM categories ORDER BY position, id')]
        per_day = defaultdict(Counter)
        for r in conn.execute("""SELECT al.date, a.category_id AS c, COUNT(*) AS n FROM activity_log al
                                 JOIN activities a ON a.id = al.activity_id
                                 WHERE al.date <= ? GROUP BY al.date, a.category_id""", (today,)):
            per_day[r['date']][r['c'] or 0] += r['n']
        days = []
        for r in conn.execute(f'SELECT date, words(log) AS w FROM entries WHERE {CONTENT_FILTER} AND date <= ? '
                              'ORDER BY date', (today,)):
            c = per_day.get(r['date'], Counter())
            days.append([r['date'], r['w'], c.most_common()])
    return jsonify({'today': today, 'categories': cats, 'days': days})


_STOPWORDS = set("""about above after again against almost alone along already also although always among another any
anybody anyone anything around away back because been before being below best better between bit both but came can
cannot could couldn't day days did didn't does doesn't doing done don't down during each early either else end enough
even ever every everyone everything far feel feeling feels felt few finally first for from full gave get gets getting
give given goes going gone good got gotten great had hadn't half happened hard has hasn't have haven't having he'd
here hers herself him himself his hour hours how however i'd i'll i'm i've into isn't it'd it's its itself just keep
kind knew know last late later least left less let like little long look looked looking lot lots made make makes
making many maybe mean might more morning most mostly much must myself near nearly need needed never new next nice
night none nothing now off often okay old once one only onto other others our ours out over own part people place
pretty probably put quite rather really right said same saw say says second see seem seemed seems seen several shall
she she'd should shouldn't since small some someone something sometimes somewhere soon started still stuff such sure
take taken takes taking tell than that that's the their theirs them themselves then there there's these they thing
things think third this those though thought three through till time times today together told tomorrow tonight too
took toward tried try trying turned two under until upon use used very want wanted was wasn't way week weekend weeks
well went were weren't what what's when where which while who whole whom whose why will with within without won't
work worked working would wouldn't year years yesterday yet you your yours yourself afternoon evening minutes couple
spent able actually""".split())
_WORD = re.compile(r"[^\W\d_][^\W\d_'’]*[^\W\d_]")


def _distinctive_words(logs, year, limit=8):
    """Words written much more often in `year` than in the rest of the journal."""
    here, elsewhere, on_days = Counter(), Counter(), Counter()
    for ds, text in logs:
        ws = [w.replace('’', "'") for w in _WORD.findall(text.lower())]
        ws = [w for w in ws if len(w) > 3 and w not in _STOPWORDS]
        if ds[:4] == year:
            here.update(ws)
            on_days.update(set(ws))
        else:
            elsewhere.update(ws)
    n_here, n_else = sum(here.values()) or 1, sum(elsewhere.values())
    if not n_else:
        return []
    scored = []
    for w, days in on_days.items():
        if days >= 4:
            ratio = (here[w] / n_here) / ((elsewhere[w] + 1) / (n_else + 1))
            if ratio >= 2:
                scored.append((ratio * math.log(1 + days), w, days))
    return [{'word': w, 'days': d} for _, w, d in sorted(scored, key=lambda t: (-t[0], t[1]))[:limit]]


_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
           'August', 'September', 'October', 'November', 'December']
_WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']


def _nice(ds, dow=False):
    d = date.fromisoformat(ds)
    return (f'{_WEEKDAYS[(d.weekday() + 1) % 7]}, ' if dow else '') + f'{_MONTHS[d.month - 1]} {d.day}'


def _n(count, one, many=None):
    return f'{count:,} {one if count == 1 else many or one + "s"}'


@app.route('/api/review/<int:year>')
def review(year):
    today = date.today().isoformat()
    y, prev = f'{year:04d}', f'{year - 1:04d}'
    if not 1 <= year <= 9999 or f'{y}-01-01' > today:
        return jsonify({'error': 'that year has not happened yet'}), 400
    start, end = f'{y}-01-01', min(f'{y}-12-31', today)
    with db() as conn:
        first = _first_day(conn)
        tracked = _tracked(conn, start, end)
        prev_tracked = _tracked(conn, f'{prev}-01-01', f'{prev}-12-31') if year > 1 else []
        rows = [dict(r) for r in conn.execute("""
            SELECT al.date, al.activity_id AS id, al.minutes, a.name, a.category_id, c.color
            FROM activity_log al JOIN activities a ON a.id = al.activity_id
            LEFT JOIN categories c ON c.id = a.category_id
            WHERE al.date <= ? ORDER BY al.date, al.id""", (end,))]
        cats = [dict(r) for r in conn.execute('SELECT id, name, color FROM categories ORDER BY position, id')]
        logs = [(r[0], r[1]) for r in conn.execute(
            f"SELECT date, log FROM entries WHERE trim(coalesce(log,''),{_WS}) != '' AND date <= ?", (today,))]
        quiet = conn.execute('SELECT COUNT(*) FROM entries WHERE quiet = 1 AND date BETWEEN ? AND ?',
                             (start, end)).fetchone()[0]
        phases = [dict(r) for r in conn.execute(
            'SELECT * FROM phases WHERE start_date <= ? AND (end_date IS NULL OR end_date >= ?) ORDER BY start_date',
            (end, start))]
        moves = [dict(r) for r in conn.execute(
            """SELECT p.*, q.name AS person FROM places p JOIN people q ON q.id = p.person_id
               WHERE p.start_date BETWEEN ? AND ? ORDER BY p.start_date""", (start, end))]
    if not tracked:
        return jsonify({'year': year, 'empty': True, 'first_day': first})

    this = [r for r in rows if r['date'][:4] == y]
    acts, per_day, week_cat = {}, Counter(), defaultdict(lambda: [0] * 53)
    first_ever, prev_days = {}, defaultdict(set)
    for r in rows:
        first_ever.setdefault(r['id'], r['date'])
        if r['date'][:4] == prev:
            prev_days[r['id']].add(r['date'])
    for r in this:
        a = acts.setdefault(r['id'], {'id': r['id'], 'name': r['name'], 'color': r['color'],
                                      'category_id': r['category_id'], '_d': set(), 'times': 0, 'minutes': 0,
                                      'timed': 0, 'months': [0] * 12})
        if r['date'] not in a['_d']:
            a['months'][int(r['date'][5:7]) - 1] += 1
        a['_d'].add(r['date'])
        a['times'] += 1
        a['minutes'] += r['minutes'] or 0
        a['timed'] += bool(r['minutes'])
        per_day[r['date']] += 1
        week_cat[r['category_id'] or 0][(date.fromisoformat(r['date']).timetuple().tm_yday - 1) // 7] += 1
    ranked = sorted(acts.values(), key=lambda a: (-len(a['_d']), -a['times'], a['name'].lower()))

    words = {ds: len(t.split()) for ds, t in logs if ds[:4] == y}
    months = [{'tracked': 0, 'items': 0, 'words': 0} for _ in range(12)]
    for d in tracked:
        months[int(d[5:7]) - 1]['tracked'] += 1
    for r in this:
        months[int(r['date'][5:7]) - 1]['items'] += 1
    for d, w in words.items():
        months[int(d[5:7]) - 1]['words'] += w

    # ── Observations: each is one checkable fact with the days behind it ──
    # A handful of days supports no claims about a year, and a tie has no winner.
    notes = []
    note = lambda text, **link: notes.append({'text': text, 'link': link or None})
    if ranked and len(tracked) >= 10:
        top = ranked[0]
        n, share = len(top['_d']), len(top['_d']) / len(tracked)
        frac = ('nearly every recorded day' if share >= .9 else 'more than three days in four' if share > .75
                else 'more than half of recorded days' if share > .5 else 'more than one recorded day in three' if share > 1 / 3
                else 'more than one recorded day in five' if share > .2 else '')
        if len(ranked) == 1 or n > len(ranked[1]['_d']):
            note(f"{top['name']} was the thing you logged most: {_n(n, 'day')}" + (f', {frac}.' if frac else '.'), activity=top['id'])
        by_month = sorted((m['items'] for m in months), reverse=True)
        if by_month[1] and by_month[0] > by_month[1]:
            best = max(range(12), key=lambda m: months[m]['items'])
            note(f"{_MONTHS[best]} was your fullest month, with {_n(months[best]['items'], 'thing')} logged over "
                 f"{_n(months[best]['tracked'], 'recorded day')}.",
                 **{'from': f'{y}-{best + 1:02d}-01', 'to': (date(year + best // 11, (best + 1) % 12 + 1, 1) - _DAY).isoformat()
                    if (year < 9999 or best < 11) else f'{y}-12-31'})
        # Year-on-year movement needs two properly tracked, finished-enough years.
        if len(tracked) >= 60 and len(prev_tracked) >= 60:
            rate = lambda a: len(a['_d']) / len(tracked) - len(prev_days[a['id']]) / len(prev_tracked)
            both = [a for a in ranked if 0 < len(prev_days[a['id']]) < len(a['_d'])]
            up = max(both, key=rate, default=None)
            if up and rate(up) > .03 and len(up['_d']) >= 10:
                note(f"{up['name']} grew the most: {_n(len(prev_days[up['id']]), 'day')} in {prev}, "
                     f"{len(up['_d']):,} in {y}.", activity=up['id'])
            names = {r['id']: r['name'] for r in rows}
            fade = [(len(prev_days[i]) / len(prev_tracked) - len(acts.get(i, {'_d': ()})['_d']) / len(tracked), i) for i in prev_days
                    if len(acts.get(i, {'_d': ()})['_d']) < len(prev_days[i])]
            drop, i = max(fade, default=(0, None))
            if drop > .03 and len(prev_days[i]) >= 10:
                now = len(acts[i]['_d']) if i in acts else 0
                note(f"{names[i]} faded: {_n(len(prev_days[i]), 'day')} in {prev}, "
                     f"{f'{now:,} in {y}' if now else f'none logged in {y}'}.", activity=i)
        new = [a for a in ranked if first_ever[a['id']][:4] == y and len(a['_d']) >= 5] if first and first < start else []
        if new:
            a = new[0]
            note(f"{a['name']} was new. You first logged it on {_nice(first_ever[a['id']])} and came back "
                 f"to it on {_n(len(a['_d']) - 1, 'more day', 'more days')}.", activity=a['id'])
        habit = None
        for a in ranked:
            c = Counter((date.fromisoformat(d).weekday() + 1) % 7 for d in a['_d'])
            dow, k = c.most_common(1)[0]
            if len(a['_d']) >= 12 and k / len(a['_d']) >= .5 and (habit is None or k / len(a['_d']) > habit[0]):
                habit = (k / len(a['_d']), a, dow, k)
        if habit:
            _, a, dow, k = habit
            note(f"{a['name']} belongs to {_WEEKDAYS[dow]}s: {k} of {len(a['_d'])} days.", activity=a['id'])
        runs = [(longest_run(sorted(a['_d'])), a) for a in ranked]
        run, a = max(runs, key=lambda t: t[0]['days'])
        if run['days'] >= 4:
            tied = sum(t[0]['days'] == run['days'] for t in runs) > 1
            note(f"{'Nothing ran longer than' if tied else 'Your longest run was'} {a['name']}: {run['days']} days in a row, "
                 f"{_nice(run['start'])} to {_nice(run['end'])}.", activity=a['id'])
        big, n = max(per_day.items(), key=lambda t: (t[1], t[0]))
        if n >= 4:
            tied = sum(v == n for v in per_day.values()) > 1
            note(f"The most you logged in one day was {n} things, {'most recently ' if tied else ''}on {_nice(big, dow=True)}.", date=big)
    if len(words) >= 5:
        total, longest = sum(words.values()), max(words, key=words.get)
        note(f"You wrote {_n(total, 'word')} over {_n(len(words), 'day')}. The longest entry, "
             f"{_n(words[longest], 'word')}, is from {_nice(longest, dow=True)}.", date=longest)
    stretch = longest_run(tracked)
    if stretch['days'] >= 7:
        note(f"Your longest unbroken stretch of keeping this journal ran {stretch['days']} days, "
             f"{_nice(stretch['start'])} to {_nice(stretch['end'])}.", date=stretch['start'])

    names = {c['id']: c for c in cats}
    return jsonify({
        'year': year, 'from': start, 'to': end, 'complete': end == f'{y}-12-31', 'first_day': first,
        'possible': _span(max(start, first), end), 'tracked': len(tracked), 'quiet': quiet,
        'prev_tracked': len(prev_tracked), 'items': len(this), 'distinct': len(ranked),
        'words': sum(words.values()), 'written_days': len(words),
        'minutes': sum(r['minutes'] or 0 for r in this), 'timed': sum(bool(r['minutes']) for r in this),
        'months': months,
        'activities': [{**{k: v for k, v in a.items() if k != '_d'}, 'days': len(a['_d']),
                        'prev_days': len(prev_days[a['id']]), 'new': first_ever[a['id']][:4] == y and first < start}
                       for a in ranked],
        'weeks': [{'id': c, 'name': names[c]['name'] if c else 'No category',
                   'color': names[c]['color'] if c else None, 'counts': v}
                  for c, v in sorted(week_cat.items(), key=lambda kv: -sum(kv[1]))],
        'observations': notes, 'phases': phases, 'moves': moves,
        'words_of_year': _distinctive_words(logs, y),
    })


# ── Your data: export, backup, restore, import ─────────────────────────

_CSV_DAYS = ['date', 'log', 'breakfast', 'lunch', 'dinner', 'alcohol', 'weight', 'calories',
             'sex', 'workout', 'wellness', 'gerd', 'quiet']
_CSV_ACTS = ['date', 'activity', 'category', 'minutes', 'start_time', 'note']


def write_csv_export(target):
    """A zip of plain spreadsheets, one per kind of record."""
    def sheet(header, rows):
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\r\n')
        w.writerow(header)
        w.writerows(rows)
        return '﻿' + buf.getvalue()      # BOM, so Excel reads accents correctly
    with db() as conn, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
        q = lambda sql: [tuple(r) for r in conn.execute(sql)]
        z.writestr('days.csv', sheet(_CSV_DAYS, q(f"SELECT {', '.join(_CSV_DAYS)} FROM entries ORDER BY date")))
        z.writestr('activities.csv', sheet(_CSV_ACTS, q(
            """SELECT al.date, a.name, c.name, al.minutes, al.start_time, al.note FROM activity_log al
               JOIN activities a ON a.id = al.activity_id LEFT JOIN categories c ON c.id = a.category_id
               ORDER BY al.date, al.id""")))
        z.writestr('phases.csv', sheet(['name', 'start_date', 'end_date', 'color'],
                                       q('SELECT name, start_date, end_date, color FROM phases ORDER BY start_date')))
        z.writestr('places.csv', sheet(
            ['person', 'label', 'address', 'lat', 'lng', 'start_date', 'end_date', 'kind'],
            q("""SELECT q.name, p.label, p.address, p.lat, p.lng, p.start_date, p.end_date, p.kind
                 FROM places p JOIN people q ON q.id = p.person_id ORDER BY q.id, p.start_date""")))


def default_filename(kind):
    stem = {'backup': 'Logger backup', 'csv': 'Logger export'}[kind]
    return f"{stem}{' (demo)' if _DEMO['path'] else ''} {date.today().isoformat()}.zip"


def write_download(kind, target):
    (write_backup if kind == 'backup' else write_csv_export)(target)


@app.route('/api/download/<any(backup, csv):kind>')
def download(kind):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = os.path.join(tmp, 'out.zip')
        write_download(kind, path)
        with open(path, 'rb') as fh:
            data = io.BytesIO(fh.read())
    return send_file(data, as_attachment=True, download_name=default_filename(kind), mimetype='application/zip')


@app.route('/api/backups', methods=['GET', 'POST'])
def backups_route():
    if request.method == 'POST':
        if _DEMO['path']:
            return jsonify({'error': 'Leave the demo first; the demo is not backed up.'}), 409
        create_backup('manual')
    return jsonify({'folder': backup_dir(), 'backups': list_backups()})


@app.route('/api/backups/<name>')
def backup_file(name):
    if name not in {b['name'] for b in list_backups()}:
        return jsonify({'error': 'that copy is no longer there'}), 404
    return send_file(os.path.join(backup_dir(), name), as_attachment=True)


# Tables copied by a restore, parents before children.  Anything else found in
# the file (unknown tables, triggers, views) is ignored.
_TABLES = ['entries', 'phases', 'people', 'places', 'import_log', 'events', 'source_prefs',
           'categories', 'activities', 'activity_log', 'settings']
csv.field_size_limit(2 ** 31 - 1)       # the default refuses a very long journal entry
_STAGED = {}     # token → {'dir': TemporaryDirectory, 'kind': …, 'db' or 'rows': …}


class BadFile(Exception):
    """A file the user picked can't be used; the message is shown to them."""


def _normalise(src_path, out_path):
    """Rebuild an untrusted database file as a clean, current-schema one."""
    src, out = sqlite3.connect(src_path), None      # closed below on every path
    try:
        src.row_factory = sqlite3.Row
        try:
            src.execute('PRAGMA query_only = ON')
            if src.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise BadFile('This file is damaged and can’t be read completely.')
            version = src.execute('PRAGMA user_version').fetchone()[0]
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        except sqlite3.DatabaseError:
            raise BadFile('This isn’t a Logger backup.')
        if 'entries' not in tables:
            raise BadFile('This is a database, but not one of Logger’s.')
        if version > SCHEMA_VERSION:
            raise BadFile('This backup was made by a newer version of Logger. Update Logger, then try again.')
        out = _connect(out_path)
        _migrate(out)
        out.execute('PRAGMA foreign_keys = OFF')
        for t in _TABLES:
            if t not in tables:
                continue
            have = {r['name'] for r in src.execute(f'PRAGMA table_info({t})')}
            cols = [r['name'] for r in out.execute(f'PRAGMA table_info({t})') if r['name'] in have]
            out.execute(f'DELETE FROM {t}')
            out.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                            (tuple(r) for r in src.execute(f"SELECT {', '.join(cols)} FROM {t}")))
        if version < 2:
            out.execute('DELETE FROM settings')      # an old journal keeps all of its fields on show
        _repair_dates(out)
        bad = [r[0] for r in out.execute('SELECT date FROM unreadable_entries')] \
            if out.execute("SELECT 1 FROM sqlite_master WHERE name = 'unreadable_entries'").fetchone() else []
        if bad:
            raise BadFile(f'This file has {_n(len(bad), "entry", "entries")} with an unreadable date (first: {bad[0]!r}).')
        for t in ('phases', 'people', 'categories'):
            for r in out.execute(f'SELECT id, color FROM {t}').fetchall():
                if _color(r['color'], None) is None:
                    out.execute(f'UPDATE {t} SET color = ? WHERE id = ?', ('#5B7FA6', r['id']))
        if out.execute('PRAGMA foreign_key_check').fetchone():
            raise BadFile('This file is inconsistent: some records point at others that are missing.')
        out.commit()
    except sqlite3.DatabaseError as e:
        raise BadFile(f'This file could not be read ({e}).')
    finally:
        src.close()
        if out:
            out.close()


def _stage_database(path, work):
    """Turn a backup .zip or a bare .db into a clean staged database."""
    raw = path
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if 'logger.db' not in names:
                hint = ' To bring back an exported spreadsheet, unzip it and import days.csv or activities.csv.' \
                    if 'days.csv' in names else ''
                raise BadFile('This zip isn’t a Logger backup.' + hint)
            raw = os.path.join(work, 'raw.db')
            try:
                manifest = json.loads(z.read('manifest.json')) if 'manifest.json' in names else {}
                with z.open('logger.db') as src, open(raw, 'wb') as dst:
                    while chunk := src.read(1 << 20):
                        dst.write(chunk)
            except (zipfile.BadZipFile, ValueError, OSError, zlib.error):
                raise BadFile('This backup is damaged and can’t be unpacked.')
        with open(raw, 'rb') as fh:
            digest = hashlib.file_digest(fh, 'sha256').hexdigest()
        if isinstance(manifest, dict) and manifest.get('sha256') not in (None, digest):
            raise BadFile('This backup doesn’t match its own checksum, so it may be damaged.')
    clean = os.path.join(work, 'clean.db')
    _normalise(raw, clean)
    return clean


def _content_dates(conn):
    return {r[0] for r in conn.execute(f'SELECT date FROM entries WHERE {CONTENT_FILTER}')}


def _whole_day(conn, ds):
    """Everything on a day, in a form that can be compared between journals."""
    row = conn.execute(f"SELECT {', '.join(_CSV_DAYS)} FROM entries WHERE date = ?", (ds,)).fetchone()
    return ([v or None for v in row], sorted(map(repr, (_log_key(r)[1:] for r in _day_log(conn, ds)))))


def _parse_csv(path):
    """Read a days.csv or activities.csv; returns (kind, good rows, problems)."""
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise BadFile('This file’s text encoding isn’t readable. Save it as “CSV UTF-8” and try again.')
    reader = csv.DictReader(io.StringIO(text, newline=''))
    try:
        header = [(h or '').strip().lower().replace(' ', '_') for h in (reader.fieldnames or [])]
        reader.fieldnames = header
        kind = 'activities' if 'activity' in header else 'days' if set(header) & set(_CSV_DAYS[1:]) else None
        if 'date' not in header or not kind:
            raise BadFile('Logger needs a “date” column plus either “activity” (with optional category, minutes, '
                          'start_time, note) or day fields such as “log”. Found: ' + (', '.join(filter(None, header)) or 'no columns') + '.')
        good, problems, seen = [], [], set()
        for r in reader:
            line = reader.line_num
            extra = r.get(None)
            r = {k: (v or '').strip() if isinstance(v, str) else v for k, v in r.items() if k}
            if not any(v for v in r.values()):
                continue
            try:
                if extra:
                    raise ValueError('has more columns than the header. Text with a comma in it needs “quotes” around it')
                if not _valid_date(r['date']):
                    raise ValueError(f'“{r["date"]}” isn’t a date like 2026-01-31')
                if kind == 'days' and r['date'] in seen:
                    raise ValueError(f'{r["date"]} is in this file more than once. Only the first is used')
                seen.add(r['date'])
                if kind == 'activities':
                    name = _clean_name(r.get('activity'), 'An activity')
                    details = _log_values({k: r[k] for k in ('minutes', 'start_time', 'note') if k in r})
                    good.append({'date': r['date'], 'name': name, 'category': r.get('category') or None, **details})
                else:
                    d = {k: r[k] for k in _CSV_DAYS[1:] if k in r}
                    for k in ('sex', 'quiet'):
                        if k in d:
                            d[k] = str(d[k]).lower() in ('1', 'true', 'yes', 'y', 'x')
                    good.append({'date': r['date'], 'values': _entry_values(d)})
            except HTTPException as e:
                problems.append(f'Line {line}: {e.description}')
            except ValueError as e:
                problems.append(f'Line {line}: {e}')
    except csv.Error as e:
        raise BadFile(f'This CSV could not be read ({e}).')
    if not good and not problems:
        raise BadFile('This file has a header but no rows.')
    return kind, good, problems


def _log_key(r):
    return (r['date'], r['name'].lower(), r.get('minutes'), r.get('start_time'), r.get('note'))


def _merge_activities(conn, rows, cat_ids):
    """Add logged activities that aren't already there; exact repeats are skipped
    one for one, so importing the same file twice changes nothing."""
    have = Counter(_log_key(dict(r)) for r in conn.execute(_LOG_SELECT))
    added = 0
    for r in rows:
        if have[_log_key(r)] > 0:
            have[_log_key(r)] -= 1
            continue
        cid = None
        if r.get('category'):
            key = r['category'].lower()
            if key not in cat_ids:
                pos = conn.execute('SELECT COALESCE(MAX(position), -1) + 1 FROM categories').fetchone()[0]
                cat_ids[key] = conn.execute('INSERT INTO categories (name, color, position) VALUES (?,?,?)',
                                            (r['category'][:80], _color(r.get('color')), pos)).lastrowid
            cid = cat_ids[key]
        aid, _ = _find_or_create_activity(conn, r['name'], cid)
        _add_log(conn, r['date'], aid, {k: r.get(k) for k in ('minutes', 'start_time', 'note')})
        added += 1
    return added


def _cat_ids(conn):
    return {r['name'].lower(): r['id'] for r in conn.execute('SELECT id, name FROM categories')}


def _merge_database(path):
    """Add what's missing from a staged database.  Never overwrites a day."""
    src = _connect(path)
    out = Counter()
    with db() as conn:
        mine, theirs = _content_dates(conn), _content_dates(src)
        for ds in mine & theirs:
            out['days_kept'] += _whole_day(src, ds) != _whole_day(conn, ds)
        # Every stored row, not just days with content: some hold only a field
        # this version doesn't show.
        for row in src.execute('SELECT * FROM entries').fetchall():
            if row['date'] not in mine:
                _fill_day(conn, row['date'], {k: row[k] for k in row.keys() if k != 'date'})
        out['days_added'] = len(theirs - mine)
        # Activities come along only with the days that do.  On a day both have,
        # an activity renamed or edited since the backup would come back twice.
        new = [dict(r) for r in src.execute(_LOG_SELECT + ' ORDER BY al.id') if r['date'] not in mine]
        out['activities_added'] = _merge_activities(conn, new, _cat_ids(conn))
        for r in src.execute('SELECT * FROM phases'):
            if not conn.execute('SELECT 1 FROM phases WHERE name = ? AND start_date = ?', (r['name'], r['start_date'])).fetchone():
                conn.execute('INSERT INTO phases (name, start_date, end_date, color) VALUES (?,?,?,?)',
                             (r['name'], r['start_date'], r['end_date'], r['color']))
                out['phases_added'] += 1
        for r in src.execute('SELECT p.*, q.name AS person, q.color FROM places p JOIN people q ON q.id = p.person_id'):
            who = conn.execute('SELECT id FROM people WHERE name = ?', (r['person'],)).fetchone()
            pid = who['id'] if who else conn.execute('INSERT INTO people (name, color) VALUES (?,?)', (r['person'], r['color'])).lastrowid
            if not conn.execute('SELECT 1 FROM places WHERE person_id = ? AND start_date = ? AND lat = ? AND lng = ?',
                                (pid, r['start_date'], r['lat'], r['lng'])).fetchone():
                conn.execute('INSERT INTO places (person_id, label, address, lat, lng, start_date, end_date, kind) VALUES (?,?,?,?,?,?,?,?)',
                             (pid, r['label'], r['address'], r['lat'], r['lng'], r['start_date'], r['end_date'], r['kind']))
                out['places_added'] += 1
        for imp in src.execute('SELECT * FROM import_log').fetchall():
            same = conn.execute('SELECT 1 FROM import_log WHERE source = ? AND filename IS ? AND imported_at = ?',
                                (imp['source'], imp['filename'], imp['imported_at'])).fetchone()
            if same:
                continue
            new = conn.execute('INSERT INTO import_log (source, filename, imported_at, record_count) VALUES (?,?,?,?)',
                               (imp['source'], imp['filename'], imp['imported_at'], imp['record_count'])).lastrowid
            evs = [(new, e['date'], e['source'], e['event_type'], e['title'], e['description'], e['start_time'],
                    e['end_time'], e['metadata']) for e in src.execute('SELECT * FROM events WHERE import_id = ?', (imp['id'],))]
            conn.executemany('INSERT INTO events (import_id, date, source, event_type, title, description, start_time, '
                             'end_time, metadata) VALUES (?,?,?,?,?,?,?,?,?)', evs)
            conn.execute('INSERT OR IGNORE INTO source_prefs (source, visible) VALUES (?, 1)', (imp['source'],))
            out['events_added'] += len(evs)
    src.close()
    return dict(out)


def _merge_days(rows):
    """Add days from a spreadsheet.  On a day that is already there, only its
    blanks are filled, so activities.csv and days.csv work in either order."""
    out = Counter()
    with db() as conn:
        mine = _content_dates(conn)
        for r in rows:
            ds, now = r['date'], datetime.now().isoformat()
            if ds in mine:
                values = {k: v for k, v in r['values'].items() if k != 'quiet'}
                out['days_filled' if _fill_day(conn, ds, values) else 'days_kept'] += 1
            else:
                _fill_day(conn, ds, {**r['values'], 'created_at': now, 'updated_at': now})
                out['days_added'] += 1
    return dict(out)


def replace_journal(clean_path):
    """Swap the whole journal for a staged database, in one transaction."""
    src, dst = _connect(clean_path), _connect(DB_PATH)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


@app.route('/api/data/inspect', methods=['POST'])
def inspect_data():
    """Read a chosen file and say what it holds.  Changes nothing."""
    if _DEMO['path']:
        return jsonify({'error': 'Leave the demo first, so this goes into your own journal.'}), 409
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'No file was chosen.'}), 400
    for old in list(_STAGED):
        _STAGED.pop(old)['dir'].cleanup()
    work = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    path = os.path.join(work.name, 'upload')
    f.save(path)
    token = uuid.uuid4().hex
    try:
        if (f.filename or '').lower().endswith('.csv'):
            kind, rows, problems = _parse_csv(path)
            dates = sorted(r['date'] for r in rows)
            _STAGED[token] = {'dir': work, 'kind': kind, 'rows': rows}
            return jsonify({'token': token, 'kind': kind, 'filename': f.filename, 'rows': len(rows),
                            'first_day': dates[0] if dates else None, 'last_day': dates[-1] if dates else None,
                            'problem_count': len(problems), 'problems': problems[:12]})
        clean = _stage_database(path, work.name)
        with db() as conn:
            current, mine = _counts(conn), _content_dates(conn)
            current['days'] = len(mine)
        src = _connect(clean)
        counts, theirs = _counts(src), _content_dates(src)
        src.close()
        counts['days'] = len(theirs)
        _STAGED[token] = {'dir': work, 'kind': 'backup', 'db': clean}
        return jsonify({'token': token, 'kind': 'backup', 'filename': f.filename, 'contents': counts,
                        'current': current, 'overlap': len(mine & theirs)})
    except BadFile as e:
        work.cleanup()
        return jsonify({'error': str(e)}), 400


@app.route('/api/data/apply', methods=['POST'])
def apply_data():
    """Carry out a restore or import that was just inspected, after a safety backup."""
    d = _body()
    if _DEMO['path']:
        return jsonify({'error': 'Leave the demo first, so this goes into your own journal.'}), 409
    staged = _STAGED.pop(d.get('token'), None)
    if not staged:
        return jsonify({'error': 'Choose the file again.'}), 400
    try:
        mode = d.get('mode')
        if staged['kind'] == 'backup' and mode not in ('merge', 'replace'):
            return jsonify({'error': 'Choose whether to merge or replace.'}), 400
        safety = create_backup('before-restore' if staged['kind'] == 'backup' else 'before-import')
        if staged['kind'] == 'days':
            result = _merge_days(staged['rows'])
        elif staged['kind'] == 'activities':
            with db() as conn:
                result = {'activities_added': _merge_activities(conn, staged['rows'], _cat_ids(conn))}
            result['already_there'] = len(staged['rows']) - result['activities_added']
        elif mode == 'merge':
            result = _merge_database(staged['db'])
        else:
            replace_journal(staged['db'])
            result = {'replaced': True}
        return jsonify({'ok': True, 'result': result, 'safety_backup': os.path.basename(safety)})
    finally:
        staged['dir'].cleanup()


# ── Recovery ───────────────────────────────────────────────────────────

@app.route('/api/recovery', methods=['POST'])
def recover():
    """Start again from a backup, or empty.  The damaged file is kept, renamed."""
    if _PROBLEM['kind'] != 'damaged':
        return jsonify({'error': 'Nothing needs repairing.'}), 409
    name = _body().get('backup')
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        clean = None
        if name:
            if name not in {b['name'] for b in list_backups()}:
                return jsonify({'error': 'That backup is no longer there.'}), 404
            try:
                clean = _stage_database(os.path.join(backup_dir(), name), work)
            except BadFile as e:
                return jsonify({'error': str(e)}), 400
        stamp = datetime.now().strftime('%Y-%m-%d-%H%M%S')
        for suffix in ('', '-journal', '-wal', '-shm'):
            if os.path.exists(DB_PATH + suffix):
                os.replace(DB_PATH + suffix, f'{DB_PATH}.damaged-{stamp}{suffix}')
        if clean:
            replace_journal(clean)
        startup()
    return jsonify({'ok': not _PROBLEM['kind']})


# ── Demo ───────────────────────────────────────────────────────────────

@app.route('/api/demo', methods=['POST', 'DELETE'])
def demo_route():
    """Swap in a generated sample journal, or go back to the real one."""
    if request.method == 'DELETE':
        end_demo()
        return jsonify({'ok': True})
    if not _DEMO['path']:
        import demo
        folder = tempfile.mkdtemp(prefix='logger-demo-')
        path = os.path.join(folder, 'demo.db')
        conn = _connect(path)
        try:
            _migrate(conn)
            demo.fill(conn, date.today())
            conn.commit()
        finally:
            conn.close()
        _DEMO['path'] = path
    return jsonify({'ok': True})


def end_demo():
    path, _DEMO['path'] = _DEMO['path'], None
    if path:
        shutil.rmtree(os.path.dirname(path), ignore_errors=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Run Logger as a local web page (development).')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8080)))
    args = parser.parse_args()
    startup()
    print(f'Logger [{os.path.basename(DB_PATH)}] is running at http://localhost:{args.port}')
    app.run(debug=True, port=args.port)
