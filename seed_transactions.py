#!/usr/bin/env python3
"""
Seed fake credit card transactions so the transaction pill + popover
can be tested across the same 60-day window as seed_events.py.

Creates one fake "import" simulating a Chase CSV export.
Run:  python3 seed_transactions.py
Idempotent — skips if seed already exists.
"""
import json
import os
import random
import sqlite3
from datetime import date, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')

# ── Transaction templates ──────────────────────────────────────────────────────
# (merchant, amount_range, category, days_of_week, frequency)
# frequency: 'daily', 'weekday', 'weekly', 'biweekly', 'monthly_ish', 'occasional'

TRANSACTIONS = [
    # ── Daily / near-daily ──────────────────────────────────────────────────
    dict(merchant="Blue Bottle Coffee",  lo=5.50,  hi=8.50,  cat="Coffee",
         days={0,1,2,3,4},  freq="daily"),
    dict(merchant="Whole Foods Market",  lo=18.00, hi=120.00, cat="Groceries",
         days={0,1,2,3,4,5,6}, freq="every_3_days"),
    # ── Weekday lunch ──────────────────────────────────────────────────────
    dict(merchant="Sweetgreen",          lo=14.00, hi=18.00, cat="Dining",
         days={0,2,4}, freq="weekday_alt"),
    dict(merchant="Chipotle",            lo=11.50, hi=14.00, cat="Dining",
         days={1,3},   freq="weekday_alt"),
    dict(merchant="Tartine Bakery",      lo=7.50,  hi=14.50, cat="Dining",
         days={5},     freq="weekly"),        # Saturday mornings
    # ── Dinner / evenings ──────────────────────────────────────────────────
    dict(merchant="Bouchon Bistro",      lo=85.00, hi=140.00, cat="Dining",
         days={4,5},   freq="biweekly"),
    dict(merchant="Nobu San Francisco",  lo=120.00, hi=220.00, cat="Dining",
         days={5},     freq="monthly_ish"),
    dict(merchant="The Slanted Door",    lo=60.00, hi=95.00, cat="Dining",
         days={4,6},   freq="monthly_ish"),
    # ── Transport ──────────────────────────────────────────────────────────
    dict(merchant="Lyft",                lo=12.00, hi=28.00, cat="Transport",
         days={0,1,2,3,4,5,6}, freq="every_3_days"),
    dict(merchant="BART",                lo=3.20,  hi=6.40,  cat="Transport",
         days={0,1,2,3,4}, freq="weekday_alt"),
    dict(merchant="Shell",               lo=45.00, hi=72.00, cat="Gas",
         days={0,5,6},  freq="biweekly"),
    # ── Subscriptions (recurring monthly dates) ────────────────────────────
    dict(merchant="Netflix",             lo=15.49, hi=15.49, cat="Entertainment",
         days=None,    freq="monthly", dom=3),
    dict(merchant="Spotify",             lo=9.99,  hi=9.99,  cat="Entertainment",
         days=None,    freq="monthly", dom=7),
    dict(merchant="New York Times",      lo=4.00,  hi=4.00,  cat="News",
         days=None,    freq="monthly", dom=15),
    dict(merchant="ChatGPT",             lo=20.00, hi=20.00, cat="Software",
         days=None,    freq="monthly", dom=22),
    dict(merchant="iCloud",              lo=2.99,  hi=2.99,  cat="Software",
         days=None,    freq="monthly", dom=12),
    # ── Shopping ───────────────────────────────────────────────────────────
    dict(merchant="Amazon",              lo=12.00, hi=180.00, cat="Shopping",
         days={0,1,2,3,4,5,6}, freq="every_5_days"),
    dict(merchant="Apple Store",         lo=29.00, hi=349.00, cat="Electronics",
         days=None,    freq="occasional"),
    dict(merchant="Target",              lo=22.00, hi=85.00, cat="Shopping",
         days={5,6},   freq="biweekly"),
    # ── Health / fitness ───────────────────────────────────────────────────
    dict(merchant="Planet Fitness",      lo=24.99, hi=24.99, cat="Health",
         days=None,    freq="monthly", dom=1),
    dict(merchant="Walgreens",           lo=8.50,  hi=35.00, cat="Health",
         days={0,1,2,3,4,5,6}, freq="every_10_days"),
    # ── Occasional refunds ─────────────────────────────────────────────────
    dict(merchant="Amazon Refund",       lo=-45.00, hi=-8.00, cat="Refund",
         days=None,    freq="occasional"),
    dict(merchant="Lyft Adjustment",     lo=-8.00,  hi=-2.00, cat="Refund",
         days=None,    freq="occasional"),
]


def _week(d: date) -> int:
    return (d - date(2020, 1, 6)).days // 7


def _should_emit(tmpl: dict, d: date, idx: int) -> bool:
    freq = tmpl['freq']
    days = tmpl.get('days')

    if freq == 'monthly':
        return d.day == tmpl.get('dom', 1)

    if freq == 'occasional':
        # ~once every 3 weeks, on a pseudo-random weekday
        return (idx % 21) == (hash(tmpl['merchant']) % 21)

    if days is not None and d.weekday() not in days:
        return False

    if freq == 'daily':
        return True
    if freq == 'weekday_alt':
        return (_week(d) % 2) == 0
    if freq == 'weekly':
        return True
    if freq == 'biweekly':
        return (_week(d) % 2) == 0
    if freq == 'every_3_days':
        return (idx % 3) == 0
    if freq == 'every_5_days':
        return (idx % 5) == 0
    if freq == 'every_10_days':
        return (idx % 10) == 0
    if freq == 'monthly_ish':
        return (idx % 28) < 3   # ~3-day window each month

    return False


def seed():
    conn = sqlite3.connect(DB_PATH)

    # Idempotency guard
    existing = conn.execute(
        "SELECT id FROM import_log WHERE filename = 'seed-chase.csv'"
    ).fetchone()
    if existing:
        print("Transaction seed data already present — skipping.")
        conn.close()
        return

    today        = date.today()
    window_start = today - timedelta(days=60)
    window_end   = today + timedelta(days=14)   # transactions slightly less far into future
    now_iso      = today.isoformat() + "T12:00:00"

    cur = conn.execute(
        "INSERT INTO import_log (source, filename, imported_at, record_count) VALUES (?,?,?,?)",
        ('credit_card', 'seed-chase.csv', now_iso, 0)
    )
    import_id = cur.lastrowid

    conn.execute(
        "INSERT OR IGNORE INTO source_prefs (source, visible) VALUES ('credit_card', 1)"
    )

    rows = []
    d    = window_start
    idx  = 0
    rng  = random.Random(42)   # deterministic seed

    while d <= window_end:
        for tmpl in TRANSACTIONS:
            if not _should_emit(tmpl, d, idx):
                continue
            lo, hi = tmpl['lo'], tmpl['hi']
            if lo == hi:
                amount = lo
            else:
                amount = round(rng.uniform(lo, hi), 2)
            meta = {
                'amount':   amount,
                'category': tmpl['cat'],
            }
            rows.append((
                import_id,
                d.isoformat(),
                'credit_card',
                'transaction',
                tmpl['merchant'],
                None,
                None,          # no start_time for card transactions
                None,
                json.dumps(meta),
            ))
        d   += timedelta(days=1)
        idx += 1

    conn.executemany(
        '''INSERT INTO events
           (import_id, date, source, event_type, title, description,
            start_time, end_time, metadata)
           VALUES (?,?,?,?,?,?,?,?,?)''',
        rows
    )
    conn.execute(
        "UPDATE import_log SET record_count = ? WHERE id = ?",
        (len(rows), import_id)
    )
    conn.commit()
    conn.close()

    print(f"✓ Seeded {len(rows)} transactions (import #{import_id})")
    print(f"  Window: {window_start} → {window_end}")
    print(f"\nOpen the app — every day in the window will show a 💳 pill.")


if __name__ == "__main__":
    seed()
