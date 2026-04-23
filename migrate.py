#!/usr/bin/env python3
"""
Logger Migration Script
=======================
Imports all yearly sheets from your Log.xlsx into logger.db.

Usage:
    python migrate.py /path/to/Log.xlsx
    python migrate.py /path/to/Log.xlsx /path/to/logger.db   # optional custom db path

The script is IDEMPOTENT — running it multiple times won't duplicate entries.
Entries already in the DB (by date) are left untouched.

Handled formats
---------------
  2022-2026 (recent)  : header=(None,'Log','Breakfast','Lunch','Dinner','Alcohol',
                                'Weight','Calories','Sex','Workout/Steps','Wellness','Gerd')
  2018-2021 (mid)     : header=('Date','Summary','Breakfast','Lunch','Dinner', ...)
                        columns vary by year — auto-detected from header
  2017 and older      : no header, just (datetime, log_text)
"""

import os
import sys
import sqlite3
from datetime import datetime, date, timedelta
from openpyxl import load_workbook

# ── Helpers ───────────────────────────────────────────────────────────────────

WELLNESS_VALUES = {'good', 'meh', 'bad'}

# Fuzzy column-name aliases for mid-format auto-detection
FIELD_ALIASES = {
    'date':      ['date'],
    'log':       ['summary', 'log', 'notes'],
    'breakfast': ['breakfast'],
    'lunch':     ['lunch'],
    'dinner':    ['dinner'],
    'alcohol':   ['alcohol', 'drinks'],
    'weight':    ['weight'],
    'calories':  ['calories', 'cals'],
    'sex':       ['sex'],
    'workout':   ['workout', 'workout/steps', 'steps'],
    'wellness':  ['wellness', 'wellbeing'],
    'gerd':      ['gerd', 'gurd'],
}


def excel_date_to_str(val):
    """Convert an Excel date value (datetime, date, or serial float) to 'YYYY-MM-DD'."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.strftime('%Y-%m-%d')
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, (int, float)):
        try:
            serial = int(val)
            if serial < 1:
                return None
            if serial >= 60:        # Excel 1900 leap-year bug
                serial -= 1
            d = date(1899, 12, 31) + timedelta(days=serial)
            if not (1990 <= d.year <= 2100):
                return None
            return d.isoformat()
        except (ValueError, OverflowError):
            return None
    return None


def safe_str(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s and s.lower() not in ('none', 'null', 'n/a', '-') else None


def safe_float(val):
    """Return float only if it's plausibly a body weight (50–500 lbs / kg)."""
    try:
        f = float(val)
        return f if 50 < f < 500 else None
    except (TypeError, ValueError):
        return None


def is_wellness(val):
    return val is not None and str(val).strip().lower() in WELLNESS_VALUES


def parse_sex(val):
    if not val:
        return 0
    return 1 if str(val).strip().lower() in ('yes', '1', 'true', 'x', 'y') else 0


def build_col_map(header_row):
    """Build {field: column_index} dict from a header row."""
    col_map = {}
    for i, cell in enumerate(header_row):
        if cell is None:
            continue
        s = str(cell).lower().strip()
        for field, aliases in FIELD_ALIASES.items():
            if s in aliases and field not in col_map:
                col_map[field] = i
                break
    return col_map


# ── Format parsers ────────────────────────────────────────────────────────────

def parse_recent(ws):
    """
    2022-2026 format.
    Row 0 = header (None, 'Log', 'Breakfast', 'Lunch', 'Dinner', 'Alcohol',
                    'Weight', 'Calories', 'Sex', 'Workout/Steps', 'Wellness', 'Gerd')
    Row 1+ = data with Excel serial date in col 0.
    """
    entries = []
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            continue                          # skip header
        if not row[0]:
            continue
        d = excel_date_to_str(row[0])
        if not d:
            continue

        # In some years (e.g. 2026) wellness values appear in the Calories column
        calories_raw = safe_str(row[7]  if len(row) > 7  else None)
        wellness_raw = safe_str(row[10] if len(row) > 10 else None)
        if not wellness_raw and is_wellness(calories_raw):
            wellness_raw = calories_raw
            calories_raw = None

        entries.append({
            'date':      d,
            'log':       safe_str(row[1]  if len(row) > 1  else None),
            'breakfast': safe_str(row[2]  if len(row) > 2  else None),
            'lunch':     safe_str(row[3]  if len(row) > 3  else None),
            'dinner':    safe_str(row[4]  if len(row) > 4  else None),
            'alcohol':   safe_str(row[5]  if len(row) > 5  else None),
            'weight':    safe_float(row[6] if len(row) > 6 else None),
            'calories':  calories_raw,
            'sex':       parse_sex(row[8] if len(row) > 8  else None),
            'workout':   safe_str(row[9]  if len(row) > 9  else None),
            'wellness':  wellness_raw,
            'gerd':      safe_str(row[11] if len(row) > 11 else None),
        })
    return entries


def parse_mid(ws):
    """
    2018-2021 format.
    Row 0 = header with column names (varies by year).
    Auto-detects column positions from header; also handles the 2021 quirk
    where wellness values ended up in the 'Calories' column.
    """
    entries = []
    col_map = None

    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            col_map = build_col_map(row)
            continue
        if not row or not row[0]:
            continue

        def get(field):
            idx = col_map.get(field)
            return row[idx] if idx is not None and idx < len(row) else None

        d = excel_date_to_str(get('date'))
        if not d:
            continue

        # Handle the 2021 quirk: wellness values stored in the 'Calories' column
        wellness   = safe_str(get('wellness'))
        calories   = safe_str(get('calories'))
        if not wellness and is_wellness(calories):
            wellness = calories
            calories = None

        entries.append({
            'date':      d,
            'log':       safe_str(get('log')),
            'breakfast': safe_str(get('breakfast')),
            'lunch':     safe_str(get('lunch')),
            'dinner':    safe_str(get('dinner')),
            'alcohol':   safe_str(get('alcohol')),
            'weight':    safe_float(get('weight')),
            'calories':  calories,
            'sex':       parse_sex(get('sex')),
            'workout':   safe_str(get('workout')),
            'wellness':  wellness,
            'gerd':      safe_str(get('gerd')),
        })
    return entries


def parse_old(ws):
    """
    2017 and older: no header, just (datetime, log_text, ...).
    Only date + log are reliable; all other fields are None.
    """
    entries = []
    for row in ws.iter_rows(values_only=True):
        if not row[0]:
            continue
        if isinstance(row[0], str):
            continue        # skip any stray header rows

        d = excel_date_to_str(row[0])
        if not d:
            continue

        log = safe_str(row[1]) if len(row) > 1 else None
        if not log:
            continue

        entries.append({
            'date': d, 'log': log,
            'breakfast': None, 'lunch': None, 'dinner': None,
            'alcohol': None,   'weight': None, 'calories': None,
            'sex': 0,          'workout': None, 'wellness': None, 'gerd': None,
        })
    return entries


def detect_format(first_row):
    """
    'recent' → 2022+ (col 0 is None, col 1 is 'Log')
    'mid'    → 2018-2021 (col 0 is the string 'Date')
    'old'    → 2017 and earlier (col 0 is a datetime)
    """
    if first_row[0] is None and isinstance(first_row[1], str):
        return 'recent'
    if isinstance(first_row[0], str):
        return 'mid'
    return 'old'


# ── DB ────────────────────────────────────────────────────────────────────────

def init_db(conn):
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
    conn.commit()


def insert_entries(conn, entries, now):
    count = 0
    for e in entries:
        if not e.get('date'):
            continue
        cur = conn.execute(
            'INSERT OR IGNORE INTO entries '
            '(date,log,breakfast,lunch,dinner,alcohol,weight,calories,'
            ' sex,workout,wellness,gerd,created_at,updated_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (e['date'], e['log'], e['breakfast'], e['lunch'], e['dinner'],
             e['alcohol'], e['weight'], e['calories'], e['sex'],
             e['workout'], e['wellness'], e['gerd'], now, now)
        )
        count += cur.rowcount
    conn.commit()
    return count


# ── Main ──────────────────────────────────────────────────────────────────────

SKIP_SHEETS = {'formatting', 'format', 'instructions', 'readme'}


def migrate(excel_path, db_path):
    if not os.path.exists(excel_path):
        print(f'✗ File not found: {excel_path}')
        sys.exit(1)

    print(f'Opening {os.path.basename(excel_path)} …')
    wb   = load_workbook(excel_path, read_only=True, data_only=True)
    conn = sqlite3.connect(db_path)
    init_db(conn)

    now   = datetime.now().isoformat()
    grand = 0

    for name in wb.sheetnames:
        if name.lower() in SKIP_SHEETS:
            continue
        if not name.strip().isdigit():
            continue

        ws = wb[name]

        # Peek at first row
        first_row = next(ws.iter_rows(max_row=1, values_only=True), None)
        if first_row is None:
            continue

        fmt = detect_format(first_row)
        print(f'  {name}  [{fmt:6s}] ', end='', flush=True)

        try:
            if fmt == 'recent':
                entries = parse_recent(ws)
            elif fmt == 'mid':
                entries = parse_mid(ws)
            else:
                entries = parse_old(ws)

            n = insert_entries(conn, entries, now)
            grand += n
            print(f'→ {n} new entries')

        except Exception as exc:
            print(f'→ ERROR: {exc}')
            import traceback; traceback.print_exc()

    conn.close()
    print(f'\n✓ Done — {grand} entries imported into {os.path.basename(db_path)}')


if __name__ == '__main__':
    xl  = sys.argv[1] if len(sys.argv) > 1 else 'Log.xlsx'
    db  = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
              os.path.dirname(os.path.abspath(__file__)), 'logger.db')
    migrate(xl, db)
