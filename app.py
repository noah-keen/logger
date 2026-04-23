#!/usr/bin/env python3
"""
Logger — Personal Daily Log App
Run:  python app.py
Open: http://localhost:5000
"""
import os
import sqlite3
from datetime import datetime, date
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')


# ── Database ──────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS entries (
            date        TEXT PRIMARY KEY,   -- YYYY-MM-DD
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
    conn.commit()
    conn.close()


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/entry/<date_str>', methods=['GET'])
def get_entry(date_str):
    conn = get_db()
    row = conn.execute('SELECT * FROM entries WHERE date = ?', (date_str,)).fetchone()
    conn.close()
    return jsonify(dict(row) if row else None)


@app.route('/api/entries', methods=['GET'])
def list_entries():
    q     = request.args.get('q', '').strip()
    page  = max(1, int(request.args.get('page', 1)))
    year  = request.args.get('year', '').strip()
    limit = 30
    offset = (page - 1) * limit

    conditions, params = [], []

    if q:
        conditions.append(
            "(log LIKE ? OR breakfast LIKE ? OR lunch LIKE ? "
            "OR dinner LIKE ? OR workout LIKE ? OR alcohol LIKE ?)"
        )
        t = f'%{q}%'
        params.extend([t, t, t, t, t, t])

    if year:
        conditions.append("substr(date,1,4) = ?")
        params.append(year)

    where = ('WHERE ' + ' AND '.join(conditions)) if conditions else ''

    conn = get_db()
    total = conn.execute(f'SELECT COUNT(*) FROM entries {where}', params).fetchone()[0]
    rows  = conn.execute(
        f'''SELECT date, wellness,
               substr(coalesce(log,''), 1, 120) as preview
            FROM entries {where}
            ORDER BY date DESC LIMIT ? OFFSET ?''',
        params + [limit, offset]
    ).fetchall()
    conn.close()

    return jsonify({
        'entries': [dict(r) for r in rows],
        'total':   total,
        'page':    page,
        'pages':   max(1, (total + limit - 1) // limit),
    })


@app.route('/api/entry/<date_str>', methods=['PUT', 'POST'])
def upsert_entry(date_str):
    d   = request.get_json() or {}
    now = datetime.now().isoformat()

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
        float(d['weight']) if d.get('weight') else None,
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
    conn = get_db()
    conn.execute('DELETE FROM entries WHERE date = ?', (date_str,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})


@app.route('/api/nearby')
def get_nearby():
    """Return the nearest filled entries before and after a given date."""
    d = request.args.get('date', date.today().isoformat())
    conn = get_db()
    prev = conn.execute(
        "SELECT date FROM entries WHERE date < ? AND log IS NOT NULL AND log != '' "
        "ORDER BY date DESC LIMIT 1", (d,)
    ).fetchone()
    nxt = conn.execute(
        "SELECT date FROM entries WHERE date > ? AND log IS NOT NULL AND log != '' "
        "ORDER BY date ASC LIMIT 1", (d,)
    ).fetchone()
    conn.close()
    return jsonify({
        'prev': prev['date'] if prev else None,
        'next': nxt['date']  if nxt  else None,
    })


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


# ── Run ───────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    init_db()
    print('\n\033[1;33m 🗒️  Logger\033[0m is running → \033[4mhttp://localhost:8080\033[0m\n')
    app.run(debug=True, port=8080)
