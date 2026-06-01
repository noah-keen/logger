#!/usr/bin/env python3
"""
Seed fake calendar events so the events pill + popover can be tested.

Creates two fake "imports":
  1. "Work Calendar"    — recurring work events (standups, 1:1s, reviews)
  2. "Personal Calendar" — personal appointments, birthdays, social plans

Run:  python3 seed_events.py
Safe to re-run: skips if fake seed data already exists.
"""
import json
import os
import sqlite3
from datetime import date, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')

# ── Event templates ────────────────────────────────────────────────────────────
# Each entry: (title, start_time, end_time, location, calendar, day_offset_mod)
# day_offset_mod: only emit if date.weekday() % mod == 0  (None = any day)

WORK_EVENTS = [
    # Monday standups
    dict(title="Team standup",       start="09:00", end="09:15",
         loc="Zoom",                 cal="Work",  weekdays={0,1,2,3,4}),
    # Tuesday 1:1
    dict(title="1:1 with manager",   start="10:00", end="10:30",
         loc="Conference Room A",    cal="Work",  weekdays={1}),
    # Wednesday sprint planning (every other week handled by offset parity)
    dict(title="Sprint planning",    start="14:00", end="15:30",
         loc="Main Conference Room", cal="Work",  weekdays={2}, every_n=2),
    # Thursday product review
    dict(title="Product review",     start="15:00", end="16:00",
         loc="Conference Room B",    cal="Work",  weekdays={3}),
    # Friday retro (every 2 weeks)
    dict(title="Sprint retrospective", start="16:00", end="16:45",
         loc="Zoom",                 cal="Work",  weekdays={4}, every_n=2),
    # Lunch meetings (Tues / Thurs, not every week)
    dict(title="Lunch with Sarah",   start="12:00", end="13:00",
         loc="The Grill",            cal="Work",  weekdays={1}, every_n=3),
    dict(title="Lunch with Marcus",  start="12:30", end="13:30",
         loc="Café Noon",            cal="Work",  weekdays={3}, every_n=4),
    # Q4 planning block (once)
    dict(title="Q2 planning offsite", start="09:00", end="17:00",
         loc="Hyatt Regency",        cal="Work",  one_off_offset=14),
    # Performance reviews window
    dict(title="Performance review — Noah", start="11:00", end="11:45",
         loc="HR Suite",             cal="Work",  one_off_offset=-21),
    # Team happy hour
    dict(title="Team happy hour",    start="17:00", end="19:00",
         loc="The Tap Room",         cal="Work",  weekdays={4}, every_n=4),
]

PERSONAL_EVENTS = [
    # All-day events
    dict(title="Mom's Birthday 🎂",  start=None, end=None,
         loc=None,                   cal="Personal", one_off_offset=5),
    dict(title="Alex's Birthday 🎂", start=None, end=None,
         loc=None,                   cal="Personal", one_off_offset=-45),
    dict(title="Memorial Day",       start=None, end=None,
         loc=None,                   cal="Personal", one_off_offset=-11),
    dict(title="Independence Day 🎆", start=None, end=None,
         loc=None,                   cal="Personal", one_off_offset=34),
    # Doctor / dentist
    dict(title="Dentist appointment", start="14:00", end="15:00",
         loc="Downtown Dental",      cal="Personal", one_off_offset=8),
    dict(title="Annual physical",    start="09:30", end="10:30",
         loc="City Medical Center",  cal="Personal", one_off_offset=-30),
    dict(title="Optometrist",        start="11:00", end="11:45",
         loc="Pearle Vision",        cal="Personal", one_off_offset=22),
    # Social / food
    dict(title="Dinner with family", start="18:30", end="21:00",
         loc="Mom & Dad's",          cal="Personal", weekdays={6}),
    dict(title="Coffee with Alex",   start="10:00", end="11:00",
         loc="Blue Bottle Coffee",   cal="Personal", weekdays={5}, every_n=2),
    dict(title="Game night at Chris's", start="19:00", end="23:00",
         loc="Chris's place",        cal="Personal", weekdays={5}, every_n=3),
    # Gym / fitness (recurring M/W/F)
    dict(title="Gym",                start="07:00", end="08:00",
         loc="Planet Fitness",       cal="Personal", weekdays={0,2,4}),
    # Travel
    dict(title="✈ Flight to NYC",   start="07:45", end="11:30",
         loc="SFO → JFK",           cal="Personal", one_off_offset=-18),
    dict(title="✈ Flight home",     start="18:00", end="22:15",
         loc="JFK → SFO",           cal="Personal", one_off_offset=-15),
    # Weekend plans
    dict(title="Farmers market",     start="09:00", end="10:30",
         loc="Ferry Building",       cal="Personal", weekdays={5}, every_n=2),
    dict(title="Hike — Marin Headlands", start="08:00", end="13:00",
         loc="Marin Headlands",      cal="Personal", weekdays={6}, every_n=3),
    dict(title="Movie night",        start="19:30", end="22:00",
         loc="Alamo Drafthouse",     cal="Personal", weekdays={5}, every_n=4),
    # Misc
    dict(title="Haircut",            start="11:00", end="11:45",
         loc="UpperCuts",            cal="Personal", one_off_offset=-7),
    dict(title="Car service",        start="10:00", end="12:00",
         loc="Toyota of SF",         cal="Personal", one_off_offset=3),
    dict(title="Package delivery",   start=None, end=None,
         loc=None,                   cal="Personal", one_off_offset=2),
]


def _week_number(d: date) -> int:
    """Return an integer 'week index' from a fixed epoch, for every_n checks."""
    return (d - date(2020, 1, 6)).days // 7   # Monday-anchored


def _should_emit(ev: dict, d: date, today: date) -> bool:
    """Return True if this event template fires on date d."""
    if 'one_off_offset' in ev:
        target = today + timedelta(days=ev['one_off_offset'])
        return d == target
    weekdays = ev.get('weekdays', set(range(7)))
    if d.weekday() not in weekdays:
        return False
    every_n = ev.get('every_n', 1)
    if every_n > 1:
        wk = _week_number(d)
        return (wk % every_n) == 0
    return True


def seed():
    conn = sqlite3.connect(DB_PATH)

    # Idempotency guard — skip if fake seed already exists
    existing = conn.execute(
        "SELECT id FROM import_log WHERE filename IN ('seed-work.ics','seed-personal.ics')"
    ).fetchone()
    if existing:
        print("Fake seed data already present — skipping.")
        conn.close()
        return

    today = date.today()
    # Emit events from 60 days ago through 60 days ahead
    window_start = today - timedelta(days=60)
    window_end   = today + timedelta(days=60)

    now_iso = today.isoformat() + "T12:00:00"

    # ── Create two fake import_log rows ───────────────────────────────────────
    cur = conn.execute(
        "INSERT INTO import_log (source, filename, imported_at, record_count) VALUES (?,?,?,?)",
        ('apple_calendar', 'seed-work.ics', now_iso, 0)
    )
    work_import_id = cur.lastrowid

    cur = conn.execute(
        "INSERT INTO import_log (source, filename, imported_at, record_count) VALUES (?,?,?,?)",
        ('apple_calendar', 'seed-personal.ics', now_iso, 0)
    )
    personal_import_id = cur.lastrowid

    # Ensure source_prefs row exists
    conn.execute(
        "INSERT OR IGNORE INTO source_prefs (source, visible) VALUES ('apple_calendar', 1)"
    )

    # ── Generate events ───────────────────────────────────────────────────────
    rows = []
    d = window_start
    while d <= window_end:
        for ev in WORK_EVENTS + PERSONAL_EVENTS:
            if not _should_emit(ev, d, today):
                continue
            import_id = work_import_id if ev['cal'] == 'Work' else personal_import_id
            meta = {'calendar': ev['cal']}
            if ev.get('loc'):
                meta['location'] = ev['loc']
            rows.append((
                import_id,
                d.isoformat(),
                'apple_calendar',
                'calendar_event',
                ev['title'],
                None,                         # description
                ev.get('start'),              # start_time
                ev.get('end'),                # end_time
                json.dumps(meta),
            ))
        d += timedelta(days=1)

    conn.executemany(
        '''INSERT INTO events
           (import_id, date, source, event_type, title, description,
            start_time, end_time, metadata)
           VALUES (?,?,?,?,?,?,?,?,?)''',
        rows
    )

    # Back-fill record counts
    conn.execute(
        "UPDATE import_log SET record_count = (SELECT COUNT(*) FROM events WHERE import_id = ?) WHERE id = ?",
        (work_import_id, work_import_id)
    )
    conn.execute(
        "UPDATE import_log SET record_count = (SELECT COUNT(*) FROM events WHERE import_id = ?) WHERE id = ?",
        (personal_import_id, personal_import_id)
    )

    conn.commit()

    # Summary
    work_count     = conn.execute("SELECT record_count FROM import_log WHERE id=?", (work_import_id,)).fetchone()[0]
    personal_count = conn.execute("SELECT record_count FROM import_log WHERE id=?", (personal_import_id,)).fetchone()[0]
    conn.close()

    print(f"✓ Seeded {work_count} Work Calendar events (import #{work_import_id})")
    print(f"✓ Seeded {personal_count} Personal Calendar events (import #{personal_import_id})")
    print(f"  Window: {window_start} → {window_end}")
    print(f"\nOpen the app and browse around — most weekdays should show the pill.")


if __name__ == "__main__":
    seed()
