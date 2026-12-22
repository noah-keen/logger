"""
Logger API test suite.

Organisation
------------
Each test class is named after the bug or feature it guards.  The class
docstring describes *what* was broken and *why* the fix is correct.

Fixtures (db_path, client) live in conftest.py and are injected automatically.

Run:  pytest                         # uses pytest.ini defaults (tests/ dir, --tb=short)
      pytest tests/test_api.py -v    # verbose, same fixtures
      bash tests/run_tests.sh        # full suite: JS syntax + node + pytest
"""
import json
import re
import sqlite3
from datetime import date, timedelta

import pytest

# app is imported via conftest.py; tests access it through the `client` fixture.
import app as logger_app


# ── Test helpers ──────────────────────────────────────────────────────────────

def insert_entry(db_path, date_str, log=None, **fields):
    """Directly insert a row into the test DB, bypassing the API.

    Use this to set up state for tests that exercise read/search behaviour.
    Pass any entry column as a keyword argument (e.g. weight=170.0, alcohol="3").
    created_at / updated_at are set to a fixed sentinel so tests are deterministic.
    """
    conn = sqlite3.connect(db_path)
    cols = ["date", "log", "created_at", "updated_at"]
    vals = [date_str, log, "2024-01-01T00:00:00", "2024-01-01T00:00:00"]
    for k, v in fields.items():
        cols.append(k)
        vals.append(v)
    placeholders = ",".join("?" * len(cols))
    conn.execute(
        f"INSERT OR REPLACE INTO entries ({','.join(cols)}) VALUES ({placeholders})",
        vals,
    )
    conn.commit()
    conn.close()


def cal_from(r):
    """Extract the nested cal dict from a /api/calendar response.

    The endpoint returns {cal: {...}, min_date: "..."}.  This helper unwraps
    that so tests can write cal["2020"]["05"] without caring about the envelope.
    """
    j = r.json
    return j["cal"] if isinstance(j, dict) and "cal" in j else j


TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
TOMORROW = (date.today() + timedelta(days=1)).isoformat()
FUTURE = (date.today() + timedelta(days=10)).isoformat()
PAST = (date.today() - timedelta(days=10)).isoformat()


# ── /api/entries — ordering & date cap ────────────────────────────────────────

class TestEntriesOrdering:
    """Bug: initial DESC load must respect date <= today cap so future entries
    don't appear at the top of the feed on page load."""

    def test_no_params_excludes_future(self, client, db_path):
        insert_entry(db_path, PAST,     "past entry")
        insert_entry(db_path, TODAY,    "today entry")
        insert_entry(db_path, TOMORROW, "future entry")

        r = client.get("/api/entries")
        dates = [e["date"] for e in r.json["entries"]]

        assert TOMORROW not in dates, "Future entries must not appear in default load"
        assert TODAY in dates
        assert PAST in dates

    def test_no_params_returns_desc_order(self, client, db_path):
        for i in range(5):
            d = (date.today() - timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"entry {i}")

        r = client.get("/api/entries")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates == sorted(dates, reverse=True), "Default load must be DESC (newest first)"

    def test_after_param_returns_asc_order(self, client, db_path):
        for i in range(5):
            d = (date.today() - timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"entry {i}")

        r = client.get(f"/api/entries?after={PAST}")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates == sorted(dates), "after= load must be ASC (oldest first)"

    def test_before_param_excludes_target_date(self, client, db_path):
        insert_entry(db_path, PAST,      "old")
        insert_entry(db_path, YESTERDAY, "yesterday")
        insert_entry(db_path, TODAY,     "today")

        r = client.get(f"/api/entries?before={TODAY}")
        dates = [e["date"] for e in r.json["entries"]]
        assert TODAY not in dates
        assert YESTERDAY in dates


class TestFutureEntriesViaAfterParam:
    """The date <= today cap applies only to the default DESC load (no after, no q).
    Both after= and q= bypass the cap: after= for forward scrolling, q= for
    date-pattern searches (e.g. all Mondays, all Novembers) that may target future dates."""

    def test_after_param_includes_future(self, client, db_path):
        insert_entry(db_path, TODAY,   "today")
        insert_entry(db_path, TOMORROW, "tomorrow")
        insert_entry(db_path, FUTURE,  "future")

        r = client.get(f"/api/entries?after={TODAY}")
        dates = [e["date"] for e in r.json["entries"]]
        assert FUTURE in dates, "after= must include future entries"

    def test_q_search_includes_future(self, client, db_path):
        insert_entry(db_path, TOMORROW, "searchable future")

        r = client.get("/api/entries?q=searchable")
        dates = [e["date"] for e in r.json["entries"]]
        assert TOMORROW in dates, "Search (q=) must surface future entries (e.g. next Monday, next November)"


# ── /api/entries — search ─────────────────────────────────────────────────────

class TestSearch:
    """Bug: search was broken — routing through resetFeed inverted results
    and showed today's card incorrectly."""

    def test_search_filters_by_log(self, client, db_path):
        insert_entry(db_path, PAST,      "went hiking today")
        insert_entry(db_path, YESTERDAY, "stayed home")
        insert_entry(db_path, TODAY,     "hiking again")

        r = client.get("/api/entries?q=hiking")
        dates = [e["date"] for e in r.json["entries"]]
        assert PAST in dates
        assert TODAY in dates
        assert YESTERDAY not in dates

    def test_search_returns_asc_order(self, client, db_path):
        for i in range(5):
            d = (date.today() - timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"keyword entry {i}")

        r = client.get("/api/entries?q=keyword")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates == sorted(dates), "Search results must be ASC"

    def test_search_no_results(self, client, db_path):
        insert_entry(db_path, PAST, "something unrelated")
        r = client.get("/api/entries?q=zzznomatch")
        assert r.json["entries"] == []


# ── /api/calendar ─────────────────────────────────────────────────────────────

class TestCalendar:
    """Bug: calendar was capped at today, hiding future months that have
    pre-written entries."""

    def test_calendar_includes_future_months(self, client, db_path):
        insert_entry(db_path, TODAY,    "today")
        insert_entry(db_path, FUTURE,   "future entry")

        r = client.get("/api/calendar")
        cal = cal_from(r)
        future_ym = FUTURE[:7]
        y, m = future_ym.split("-")
        assert y in cal and m in cal[y], \
            "Calendar must include months that have future entries"

    def test_calendar_groups_by_year_and_month(self, client, db_path):
        insert_entry(db_path, "2020-03-15", "old entry")
        insert_entry(db_path, "2020-03-20", "another march")
        insert_entry(db_path, "2020-04-01", "april entry")

        r = client.get("/api/calendar")
        cal = cal_from(r)
        assert cal["2020"]["03"] == 2
        assert cal["2020"]["04"] == 1


# ── /api/entry CRUD ───────────────────────────────────────────────────────────

class TestEntryCRUD:
    def test_upsert_and_get(self, client, db_path):
        client.put(
            f"/api/entry/{TODAY}",
            data=json.dumps({"log": "test log", "weight": 175.5}),
            content_type="application/json",
        )
        r = client.get(f"/api/entry/{TODAY}")
        assert r.json["log"] == "test log"
        assert r.json["weight"] == 175.5

    def test_upsert_preserves_created_at(self, client, db_path):
        client.put(f"/api/entry/{TODAY}",
                   data=json.dumps({"log": "first"}),
                   content_type="application/json")
        r1 = client.get(f"/api/entry/{TODAY}")
        created = r1.json["created_at"]

        client.put(f"/api/entry/{TODAY}",
                   data=json.dumps({"log": "updated"}),
                   content_type="application/json")
        r2 = client.get(f"/api/entry/{TODAY}")
        assert r2.json["created_at"] == created, "created_at must not change on update"

    def test_get_nonexistent_returns_null(self, client):
        r = client.get("/api/entry/1900-01-01")
        assert r.json is None

    def test_delete_entry(self, client, db_path):
        insert_entry(db_path, TODAY, "to be deleted")
        client.delete(f"/api/entry/{TODAY}")
        r = client.get(f"/api/entry/{TODAY}")
        assert r.json is None


# ── /api/nearby (used by ← ↑ / → ↓ keyboard navigation between entries) ──────

class TestNearby:
    def test_returns_adjacent_entries(self, client, db_path):
        insert_entry(db_path, PAST,     "past log")
        insert_entry(db_path, TODAY,    "today log")
        insert_entry(db_path, TOMORROW, "tomorrow log")

        r = client.get(f"/api/nearby?date={TODAY}")
        assert r.json["prev"] == PAST
        assert r.json["next"] == TOMORROW

    def test_includes_entries_with_no_log(self, client, db_path):
        # Blank entries are still navigable — user may want to fill them in
        insert_entry(db_path, PAST,      None)
        insert_entry(db_path, YESTERDAY, "has content")
        insert_entry(db_path, TODAY,     "today")

        r = client.get(f"/api/nearby?date={TODAY}")
        assert r.json["prev"] == YESTERDAY  # PAST has no log but YESTERDAY is closer

    def test_no_neighbours_returns_nulls(self, client, db_path):
        insert_entry(db_path, TODAY, "lonely entry")
        r = client.get(f"/api/nearby?date={TODAY}")
        assert r.json["prev"] is None
        assert r.json["next"] is None


# ── has_more pagination flag ──────────────────────────────────────────────────

class TestPagination:
    """Bug: bottom sentinel gate used > today instead of != today, blocking
    entries from loading while scrolling forward from a past date."""

    def test_has_more_true_when_more_exist(self, client, db_path):
        for i in range(30):
            d = (date.today() - timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"entry {i}")

        r = client.get("/api/entries?limit=10")
        assert r.json["has_more"] is True

    def test_has_more_false_when_all_returned(self, client, db_path):
        for i in range(3):
            d = (date.today() - timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"entry {i}")

        r = client.get("/api/entries?limit=25")
        assert r.json["has_more"] is False

    def test_after_past_date_loads_forward_toward_today(self, client, db_path):
        """Regression: after= with a past date must load entries up to today,
        not just the first batch."""
        base = date.today() - timedelta(days=30)
        for i in range(30):
            d = (base + timedelta(days=i)).isoformat()
            insert_entry(db_path, d, f"entry {i}")

        start = (base + timedelta(days=5)).isoformat()
        r = client.get(f"/api/entries?after={start}&limit=10")
        dates = [e["date"] for e in r.json["entries"]]

        # All returned dates must be >= start and in ASC order
        assert all(d >= start for d in dates)
        assert dates == sorted(dates)
        assert r.json["has_more"] is True  # there are more between start and today


# ── /api/calendar — show-empty-days content filter ───────────────────────────

class TestCalendarContentFilter:
    """Bug: /api/calendar was counting all DB rows including blank ones, so
    years/months with no written content appeared active in the sidebar.
    Fix: only count rows where at least one content field is non-null/non-empty.

    Related feature: phases count as non-empty (handled client-side), but the
    server must not inflate counts with empty rows."""

    def test_empty_row_excluded_from_calendar(self, client, db_path):
        insert_entry(db_path, "2010-04-02")  # all fields null
        r = client.get("/api/calendar")
        cal = cal_from(r)
        assert "2010" not in cal, \
            "Year with only empty rows must not appear in calendar"

    def test_row_with_log_included(self, client, db_path):
        insert_entry(db_path, "2010-04-02", log="something")
        cal = cal_from(client.get("/api/calendar"))
        assert "2010" in cal and cal["2010"]["04"] == 1

    def test_row_with_only_weight_included(self, client, db_path):
        insert_entry(db_path, "2015-06-10", weight=180.0)
        cal = cal_from(client.get("/api/calendar"))
        assert "2015" in cal and "06" in cal["2015"]

    def test_row_with_only_sex_included(self, client, db_path):
        insert_entry(db_path, "2015-06-10", sex=1)
        cal = cal_from(client.get("/api/calendar"))
        assert "2015" in cal and "06" in cal["2015"]

    def test_row_with_only_workout_included(self, client, db_path):
        insert_entry(db_path, "2018-01-15", workout="ran 5k")
        cal = cal_from(client.get("/api/calendar"))
        assert "2018" in cal and "01" in cal["2018"]

    def test_row_with_zero_alcohol_excluded(self, client, db_path):
        insert_entry(db_path, "2019-03-01", alcohol="0")
        cal = cal_from(client.get("/api/calendar"))
        assert "2019" not in cal, \
            "alcohol='0' is the default and must not count as content"

    def test_row_with_nonzero_alcohol_included(self, client, db_path):
        insert_entry(db_path, "2019-03-01", alcohol="3")
        cal = cal_from(client.get("/api/calendar"))
        assert "2019" in cal

    def test_mixed_month_counts_only_content_rows(self, client, db_path):
        insert_entry(db_path, "2020-05-01")
        insert_entry(db_path, "2020-05-02", log="hi")
        insert_entry(db_path, "2020-05-03", log="yo")
        cal = cal_from(client.get("/api/calendar"))
        assert cal["2020"]["05"] == 2, \
            "Count must reflect only rows with content, not all rows in the month"

    def test_empty_rows_in_multiple_months_all_excluded(self, client, db_path):
        for month in ["01", "06", "12"]:
            insert_entry(db_path, f"2013-{month}-01")
        cal = cal_from(client.get("/api/calendar"))
        assert "2013" not in cal

    def test_content_in_one_month_shows_only_that_month(self, client, db_path):
        insert_entry(db_path, "2013-01-01")
        insert_entry(db_path, "2013-06-15", log="hey")
        insert_entry(db_path, "2013-12-31")
        cal = cal_from(client.get("/api/calendar"))
        assert "2013" in cal
        assert "06" in cal["2013"]
        assert "01" not in cal["2013"]
        assert "12" not in cal["2013"]

    def test_whitespace_only_log_excluded_from_calendar(self, client, db_path):
        """Regression: the old inline calendar WHERE used plain != '' which treated
        whitespace-only strings as content.  CONTENT_FILTER trims first, so a log
        of '   ' must NOT count as a content row."""
        insert_entry(db_path, "2021-08-10", log="   ")   # spaces only
        insert_entry(db_path, "2021-08-11", log="\t\n")  # tabs/newlines only
        cal = cal_from(client.get("/api/calendar"))
        assert "2021" not in cal, \
            "Whitespace-only log must not count as content (CONTENT_FILTER trims)"

    def test_calendar_count_matches_content_only_feed(self, client, db_path):
        """The calendar count for a month must equal the number of entries that
        content_only=1 returns for that same month — both use CONTENT_FILTER."""
        insert_entry(db_path, "2022-03-01", log="real entry")
        insert_entry(db_path, "2022-03-02")                    # empty — excluded
        insert_entry(db_path, "2022-03-03", weight=170.0)      # weight only — included
        insert_entry(db_path, "2022-03-04", log="  ")          # whitespace — excluded

        cal = cal_from(client.get("/api/calendar"))
        calendar_count = cal.get("2022", {}).get("03", 0)

        feed_r = client.get("/api/entries?content_only=1&after=2022-02-28&before=2022-04-01&limit=500")
        feed_count = len(feed_r.json["entries"])

        assert calendar_count == feed_count == 2, (
            f"Calendar count ({calendar_count}) must match content_only feed count "
            f"({feed_count}) — both must be 2 (real entry + weight entry)"
        )


# ── /api/entries?q=May&show_empty=1 — cursor-paginated pattern search ─────────

class TestSearchWithEmpty:
    """The timeline is infinite. 'May' is a predicate (month==5) that matches
    every May that has ever existed or will exist. The API returns matching dates
    in cursor-paginated chunks so the frontend can infinite-scroll through them.

    Key invariants:
    - Forward scan (after=) returns ASC matching dates from cursor+1
    - Backward scan (before=) returns DESC matching dates from cursor-1
    - Only matching dates are returned — no collateral gap-filling
    - has_more=True whenever the chunk was full (more dates exist)
    - Text-match DB entries appear in their chronological position
    """

    def test_initial_load_returns_first_matching_dates_in_asc(self, client, db_path):
        """No cursor → forward scan from earliest DB entry, ASC order."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=May&show_empty=1&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates == sorted(dates), "Must be ASC"
        assert all(d[5:7] == "05" for d in dates), "All dates must be in May"
        assert dates[0] == "2026-05-01", "First result is May 1 of the seed year"

    def test_forward_cursor_returns_next_occurrence(self, client, db_path):
        """after=2026-05-31 → next May starts 2027-05-01."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=May&show_empty=1&after=2026-05-31&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates[0] == "2027-05-01", "First result after May 2026 is May 2027"
        assert all(d[5:7] == "05" for d in dates)

    def test_backward_cursor_returns_previous_occurrence_in_desc(self, client, db_path):
        """before=2026-05-01 → previous May is 2025-05, returned DESC."""
        insert_entry(db_path, "2025-01-01", log="old seed")
        r = client.get("/api/entries?q=May&show_empty=1&before=2026-05-01&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert dates == sorted(dates, reverse=True), "Backward scan must be DESC"
        assert dates[0] == "2025-05-31", "First result going back is May 31 2025"
        assert all(d[5:7] == "05" for d in dates)

    def test_full_current_month_present_in_initial_load(self, client, db_path):
        """All 31 days of the current May must be in a limit=31 initial load."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=May&show_empty=1&limit=31")
        dates = [e["date"] for e in r.json["entries"]]
        assert "2026-05-30" in dates, "May 30 must be present"
        assert "2026-05-31" in dates, "May 31 must be present"
        assert "2026-06-01" not in dates, "June 1 must NOT be present"

    def test_has_more_true_when_chunk_full(self, client, db_path):
        """has_more=True when there are more matching dates beyond the chunk."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=May&show_empty=1&limit=5")
        assert r.json["has_more"] is True

    def test_text_match_appears_in_chronological_position(self, client, db_path):
        """A future entry with 'May' in the log must appear when scanning
        forward past the current May."""
        insert_entry(db_path, "2026-01-01", log="seed")
        insert_entry(db_path, "2026-10-02", log="I remember back in May it was warm")
        r = client.get("/api/entries?q=May&show_empty=1&after=2026-05-31&limit=31")
        dates = [e["date"] for e in r.json["entries"]]
        assert "2026-10-02" in dates, "Oct entry with 'May' in log must appear"

    def test_non_matching_dates_never_returned(self, client, db_path):
        """June dates and entries without 'May' must never appear."""
        insert_entry(db_path, "2026-01-01", log="seed")
        insert_entry(db_path, "2026-06-15", log="just a june day")
        r = client.get("/api/entries?q=May&show_empty=1&limit=31")
        dates = [e["date"] for e in r.json["entries"]]
        assert "2026-06-01" not in dates
        assert "2026-06-15" not in dates

    def test_entry_without_may_in_text_excluded(self, client, db_path):
        """An October entry whose log does NOT contain 'May' must not appear."""
        insert_entry(db_path, "2026-01-01", log="seed")
        insert_entry(db_path, "2026-10-02", log="just a regular october day")
        r = client.get("/api/entries?q=May&show_empty=1&after=2026-05-31&limit=31")
        dates = [e["date"] for e in r.json["entries"]]
        assert "2026-10-02" not in dates


# ── Pattern search spans past AND future (month, weekday, year, fragment) ─────

class TestPatternSearchSpansTime:
    """Pattern queries (month names, day names, year/date fragments) must return
    matching dates on BOTH sides of today — past occurrences via backward scan
    (before=) and future occurrences via forward scan (after=).

    This test class exists specifically to prevent regressions where the date<=today
    cap was accidentally applied to show_empty searches, or where the scan anchoring
    logic caused only future or only past dates to appear.
    """

    def test_month_backward_scan_reaches_past_year(self, client, db_path):
        """before=2026-11-01 → backward scan must find November 2025 (past)."""
        insert_entry(db_path, "2025-01-01", log="seed")
        r = client.get("/api/entries?q=november&show_empty=1&before=2026-11-01&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert all(d[5:7] == "11" for d in dates), "All results must be in November"
        assert any(d.startswith("2025-11") for d in dates), \
            "Backward scan from 2026-11-01 must include November 2025 (past)"

    def test_month_forward_scan_reaches_future_year(self, client, db_path):
        """after=2026-11-30 → forward scan must find November 2027 (future)."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=november&show_empty=1&after=2026-11-30&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert all(d[5:7] == "11" for d in dates), "All results must be in November"
        assert any(d.startswith("2027-11") for d in dates), \
            "Forward scan past Nov 2026 must include November 2027 (future)"

    def test_weekday_backward_scan_reaches_past(self, client, db_path):
        """before=today → backward scan for 'monday' must find a Monday in the past."""
        insert_entry(db_path, "2025-01-01", log="seed")
        r = client.get(f"/api/entries?q=monday&show_empty=1&before={TODAY}&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        from datetime import datetime
        assert len(dates) > 0, "Must return results"
        assert all(datetime.strptime(d, "%Y-%m-%d").weekday() == 0 for d in dates), \
            "All results must be Mondays"
        assert all(d < TODAY for d in dates), \
            "Backward scan before today must only return past dates"

    def test_weekday_forward_scan_reaches_future(self, client, db_path):
        """after=today → forward scan for 'monday' must find a Monday in the future."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get(f"/api/entries?q=monday&show_empty=1&after={TODAY}&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        from datetime import datetime
        assert len(dates) > 0, "Must return results"
        assert all(datetime.strptime(d, "%Y-%m-%d").weekday() == 0 for d in dates), \
            "All results must be Mondays"
        assert all(d > TODAY for d in dates), \
            "Forward scan after today must only return future dates"

    def test_year_fragment_backward_scan_reaches_past(self, client, db_path):
        """before=2026-06-01 → searching '2025' must return 2025 dates (past)."""
        insert_entry(db_path, "2025-03-15", log="seed")
        r = client.get("/api/entries?q=2025&show_empty=1&before=2026-06-01&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert len(dates) > 0, "Must return results"
        assert all(d.startswith("2025") for d in dates), \
            "Year fragment '2025' must only match 2025 dates"

    def test_year_fragment_forward_scan_reaches_future(self, client, db_path):
        """after=2026-12-31 → searching '2027' must return 2027 dates (future)."""
        insert_entry(db_path, "2026-01-01", log="seed")
        r = client.get("/api/entries?q=2027&show_empty=1&after=2026-12-31&limit=5")
        dates = [e["date"] for e in r.json["entries"]]
        assert len(dates) > 0, "Must return results"
        assert all(d.startswith("2027") for d in dates), \
            "Year fragment '2027' must only match 2027 dates"

    def test_no_today_cap_applied_to_pattern_search(self, client, db_path):
        """With no cursor, forward scan from earliest entry must cross today and
        include future matching dates — the date<=today cap must NOT apply."""
        insert_entry(db_path, "2025-11-15", log="past november")
        r = client.get("/api/entries?q=november&show_empty=1&limit=62")
        dates = [e["date"] for e in r.json["entries"]]
        assert all(d[5:7] == "11" for d in dates), "All results must be in November"
        past_dates   = [d for d in dates if d < TODAY]
        future_dates = [d for d in dates if d > TODAY]
        assert len(past_dates)   > 0, "Must include past November dates (date<=today cap must NOT block them)"
        assert len(future_dates) > 0, "Must include future November dates"


# ── Today card auto-expands on load and on go-home ───────────────────────────

def _js_func_body(js, func_name):
    """Extract body of a JS method from the App object literal.
    Methods are indented at 2 spaces; their closing }, is also at 2 spaces."""
    m = re.search(
        rf'^  [^\n]*\b{re.escape(func_name)}\b[^\n{{]*\{{(.+?)^  \}},',
        js, re.DOTALL | re.MULTILINE,
    )
    return m.group(1) if m else ''


class TestTodayAutoExpand:
    """Today's card must open in edit mode both on initial page load and
    when the user navigates home via the Logo button (goHome → resetFeed).

    _loadFeed handles the first case; resetFeed(null) handles the second.
    Both must call expandCard(this.today())."""

    def _js(self, client):
        html = client.get('/').data.decode()
        m = re.search(r'<script>(.*?)</script>', html, re.DOTALL)
        return m.group(1) if m else ''

    def test_load_feed_expands_today(self, client):
        body = _js_func_body(self._js(client), '_loadFeed')
        assert 'expandCard(' in body, \
            "_loadFeed must call expandCard() so today's card opens on page load"

    def test_reset_feed_expands_today(self, client):
        body = _js_func_body(self._js(client), 'resetFeed')
        assert 'expandCard(this.today())' in body, \
            "resetFeed must call expandCard(this.today()) so goHome re-opens today's card"


# ── /api/phases CRUD ──────────────────────────────────────────────────────────

class TestPhasesCRUD:
    """Phases mark named life periods (e.g. College, Job) that appear as coloured
    vertical banners alongside the feed.

    The DB is seeded with a 'College' phase on init_db.  All CRUD routes must
    work correctly and the list must always be sorted by start_date ASC."""

    def test_seeded_college_phase_exists(self, client):
        r = client.get("/api/phases")
        names = [p["name"] for p in r.json]
        assert "College" in names, "init_db must seed a College phase"

    def test_seeded_college_phase_fields(self, client):
        r = client.get("/api/phases")
        college = next(p for p in r.json if p["name"] == "College")
        assert college["start_date"] == "2012-09-08"
        assert college["end_date"]   == "2016-08-01"
        assert college["color"]      == "#5B7FA6"

    def test_create_phase_minimal(self, client):
        """POST with only name + start_date (no end_date, no color) must succeed."""
        r = client.post(
            "/api/phases",
            data=json.dumps({"name": "Grad School", "start_date": "2016-09-01"}),
            content_type="application/json",
        )
        assert r.json["ok"] is True
        phases = client.get("/api/phases").json
        assert any(p["name"] == "Grad School" for p in phases)

    def test_create_phase_all_fields(self, client):
        r = client.post(
            "/api/phases",
            data=json.dumps({
                "name": "First Job",
                "start_date": "2018-06-01",
                "end_date": "2021-12-31",
                "color": "#7A5C9E",
            }),
            content_type="application/json",
        )
        assert r.json["ok"] is True
        phases = client.get("/api/phases").json
        created = next(p for p in phases if p["name"] == "First Job")
        assert created["start_date"] == "2018-06-01"
        assert created["end_date"]   == "2021-12-31"
        assert created["color"]      == "#7A5C9E"

    def test_create_phase_default_color(self, client):
        """color must default to '#5B7FA6' when omitted."""
        client.post(
            "/api/phases",
            data=json.dumps({"name": "Gap Year", "start_date": "2016-08-01"}),
            content_type="application/json",
        )
        phases = client.get("/api/phases").json
        gap = next(p for p in phases if p["name"] == "Gap Year")
        assert gap["color"] == "#5B7FA6", "Default color must be #5B7FA6"

    def test_list_phases_ordered_by_start_date(self, client):
        """Multiple phases must be returned sorted by start_date ASC."""
        client.post("/api/phases",
                    data=json.dumps({"name": "Z Phase", "start_date": "2022-01-01"}),
                    content_type="application/json")
        client.post("/api/phases",
                    data=json.dumps({"name": "A Phase", "start_date": "2017-01-01"}),
                    content_type="application/json")
        phases = client.get("/api/phases").json
        dates = [p["start_date"] for p in phases]
        assert dates == sorted(dates), "Phases must be sorted by start_date ASC"

    def test_update_phase(self, client):
        """PUT must overwrite all mutable fields."""
        client.post("/api/phases",
                    data=json.dumps({"name": "Old Name", "start_date": "2019-01-01"}),
                    content_type="application/json")
        phase_id = next(
            p["id"] for p in client.get("/api/phases").json if p["name"] == "Old Name"
        )
        client.put(
            f"/api/phases/{phase_id}",
            data=json.dumps({
                "name": "New Name",
                "start_date": "2019-03-01",
                "end_date": "2020-12-31",
                "color": "#6B9E6B",
            }),
            content_type="application/json",
        )
        updated = next(p for p in client.get("/api/phases").json if p["id"] == phase_id)
        assert updated["name"]       == "New Name"
        assert updated["start_date"] == "2019-03-01"
        assert updated["end_date"]   == "2020-12-31"
        assert updated["color"]      == "#6B9E6B"

    def test_delete_phase(self, client):
        """DELETE must remove the phase from the list."""
        client.post("/api/phases",
                    data=json.dumps({"name": "Temp Phase", "start_date": "2023-01-01"}),
                    content_type="application/json")
        phase_id = next(
            p["id"] for p in client.get("/api/phases").json if p["name"] == "Temp Phase"
        )
        r = client.delete(f"/api/phases/{phase_id}")
        assert r.json["ok"] is True
        remaining_ids = [p["id"] for p in client.get("/api/phases").json]
        assert phase_id not in remaining_ids, "Deleted phase must not appear in list"

    def test_delete_nonexistent_phase_is_safe(self, client):
        """DELETE on an ID that doesn't exist must not raise an error."""
        r = client.delete("/api/phases/99999")
        assert r.status_code == 200 and r.json["ok"] is True


# ── /api/entries/bulk ─────────────────────────────────────────────────────────

class TestBulkEntries:
    """Bulk is used by the fixed-window feed to load every entry in a date range
    at once.  It must return only entries inside [from, to], always ASC, and
    include all fields the feed needs (including alcohol, which the list endpoint
    omits for bandwidth reasons)."""

    def test_returns_only_entries_in_range(self, client, db_path):
        insert_entry(db_path, "2020-03-10", log="in range")
        insert_entry(db_path, "2020-03-20", log="also in range")
        insert_entry(db_path, "2020-02-28", log="before range")
        insert_entry(db_path, "2020-04-01", log="after range")

        r = client.get("/api/entries/bulk?from=2020-03-01&to=2020-03-31")
        dates = [e["date"] for e in r.json]
        assert "2020-03-10" in dates
        assert "2020-03-20" in dates
        assert "2020-02-28" not in dates, "Entries before from= must be excluded"
        assert "2020-04-01" not in dates, "Entries after to= must be excluded"

    def test_returns_asc_order(self, client, db_path):
        for day in ["15", "05", "25"]:
            insert_entry(db_path, f"2021-06-{day}", log="entry")
        r = client.get("/api/entries/bulk?from=2021-06-01&to=2021-06-30")
        dates = [e["date"] for e in r.json]
        assert dates == sorted(dates), "Bulk must return ASC order"

    def test_range_boundaries_are_inclusive(self, client, db_path):
        insert_entry(db_path, "2022-01-01", log="first day of range")
        insert_entry(db_path, "2022-01-31", log="last day of range")
        r = client.get("/api/entries/bulk?from=2022-01-01&to=2022-01-31")
        dates = [e["date"] for e in r.json]
        assert "2022-01-01" in dates, "from= boundary must be inclusive"
        assert "2022-01-31" in dates, "to= boundary must be inclusive"

    def test_empty_range_returns_empty_list(self, client, db_path):
        insert_entry(db_path, "2023-06-15", log="outside window")
        r = client.get("/api/entries/bulk?from=2023-01-01&to=2023-01-31")
        assert r.json == []

    def test_missing_params_returns_empty_list(self, client):
        """Missing from= or to= must return [] not an error."""
        assert client.get("/api/entries/bulk").json          == []
        assert client.get("/api/entries/bulk?from=2020-01-01").json == []
        assert client.get("/api/entries/bulk?to=2020-01-31").json   == []

    def test_includes_alcohol_field(self, client, db_path):
        """Bulk returns alcohol so the feed can render drink counts inline."""
        insert_entry(db_path, "2024-02-14", alcohol="3")
        r = client.get("/api/entries/bulk?from=2024-02-01&to=2024-02-28")
        entry = next(e for e in r.json if e["date"] == "2024-02-14")
        assert "alcohol" in entry, "Bulk response must include the alcohol field"
        assert entry["alcohol"] == "3"


# ── /api/stats ────────────────────────────────────────────────────────────────

class TestStats:
    """Stats exposes two metrics:
      - total: count of entries that have a non-empty log (journal-written days).
               Health-data-only entries (weight, workout, etc.) do NOT count.
      - years: distinct years where any entry exists, ordered DESC (newest first).
    """

    def test_empty_db_returns_zeros(self, client):
        r = client.get("/api/stats")
        assert r.json["total"] == 0
        assert r.json["years"] == []

    def test_total_counts_only_entries_with_log(self, client, db_path):
        insert_entry(db_path, "2020-01-01", log="wrote something")
        insert_entry(db_path, "2020-01-02", weight=170.0)   # health data only, no log
        insert_entry(db_path, "2020-01-03", log="wrote again")
        r = client.get("/api/stats")
        assert r.json["total"] == 2, \
            "total must count only entries with a non-empty log (not health-data-only rows)"

    def test_total_excludes_null_log(self, client, db_path):
        insert_entry(db_path, "2021-05-01")   # log=None (default)
        r = client.get("/api/stats")
        assert r.json["total"] == 0

    def test_years_ordered_desc(self, client, db_path):
        insert_entry(db_path, "2018-06-01", log="old entry")
        insert_entry(db_path, "2022-03-15", log="newest entry")
        insert_entry(db_path, "2020-11-30", log="middle entry")
        r = client.get("/api/stats")
        assert r.json["years"] == ["2022", "2020", "2018"], \
            "years must be sorted DESC (newest first)"

    def test_years_are_deduplicated(self, client, db_path):
        """Multiple entries in the same year must produce only one year entry."""
        for day in range(1, 6):
            insert_entry(db_path, f"2019-07-{day:02d}", log=f"entry {day}")
        r = client.get("/api/stats")
        assert r.json["years"].count("2019") == 1, "Each year must appear only once"


# ── gerd field — known state documentation ────────────────────────────────────

class TestGerdField:
    """gerd is persisted in the DB and returned by GET /api/entry, but it is
    intentionally absent from the frontend editor and CONTENT_FILTER.

    These tests document the current state so future work on gerd has a clear
    baseline and any accidental change is immediately visible."""

    def test_gerd_is_saved_and_returned_by_entry_endpoint(self, client, db_path):
        insert_entry(db_path, TODAY, gerd="acid reflux last night")
        r = client.get(f"/api/entry/{TODAY}")
        assert "gerd" in r.json, "gerd must be present in GET /api/entry response"
        assert r.json["gerd"] == "acid reflux last night"

    def test_gerd_only_entry_excluded_from_calendar(self, client, db_path):
        """A row with only gerd filled is treated as 'empty' by the calendar and
        content feed because gerd is not in CONTENT_FILTER.  This is intentional:
        gerd is not currently a first-class content field in the UI."""
        insert_entry(db_path, "2015-07-04", gerd="bad night")
        cal = cal_from(client.get("/api/calendar"))
        assert "2015" not in cal, \
            "gerd-only entry must not appear in calendar (gerd excluded from CONTENT_FILTER)"

    def test_gerd_only_entry_excluded_from_content_feed(self, client, db_path):
        insert_entry(db_path, "2015-07-04", gerd="bad night")
        r = client.get("/api/entries?content_only=1")
        dates = [e["date"] for e in r.json["entries"]]
        assert "2015-07-04" not in dates, \
            "gerd-only entry must not appear in content_only feed"


# ── Input validation — 400 on bad date strings and malformed phase payloads ───

class TestInputValidation:
    """Every write route must reject malformed input with HTTP 400 rather than
    returning 200 with garbage data or raising an unhandled 500.

    Covered:
    - date_str on GET / PUT / DELETE /api/entry must be YYYY-MM-DD
    - POST /api/phases: name and start_date are required; end_date > start_date
    - PUT  /api/phases: same constraints as POST
    - weight in upsert payload must be numeric if provided
    """

    # ── date_str validation ───────────────────────────────────────────────────

    def test_invalid_date_on_get_entry_returns_400(self, client):
        assert client.get("/api/entry/not-a-date").status_code == 400

    def test_invalid_date_on_upsert_returns_400(self, client):
        r = client.put("/api/entry/2020-13-01",
                       data=json.dumps({"log": "bad date"}),
                       content_type="application/json")
        assert r.status_code == 400, "Month 13 is not a valid date"

    def test_invalid_date_on_delete_returns_400(self, client):
        assert client.delete("/api/entry/hello").status_code == 400

    def test_valid_date_is_accepted(self, client):
        """Smoke-test: a correct YYYY-MM-DD string must not be rejected."""
        r = client.put(f"/api/entry/{TODAY}",
                       data=json.dumps({"log": "valid"}),
                       content_type="application/json")
        assert r.status_code == 200

    def test_date_with_valid_format_but_impossible_day_returns_400(self, client):
        """2020-02-30 looks like YYYY-MM-DD but is not a real date."""
        assert client.get("/api/entry/2020-02-30").status_code == 400

    # ── Phase payload validation ──────────────────────────────────────────────

    def test_create_phase_missing_name_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({"start_date": "2020-01-01"}),
                        content_type="application/json")
        assert r.status_code == 400

    def test_create_phase_empty_name_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({"name": "  ", "start_date": "2020-01-01"}),
                        content_type="application/json")
        assert r.status_code == 400, "Whitespace-only name must be rejected"

    def test_create_phase_missing_start_date_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({"name": "Some Phase"}),
                        content_type="application/json")
        assert r.status_code == 400

    def test_create_phase_invalid_start_date_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({"name": "X", "start_date": "not-a-date"}),
                        content_type="application/json")
        assert r.status_code == 400

    def test_create_phase_end_before_start_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({
                            "name": "X",
                            "start_date": "2020-06-01",
                            "end_date": "2020-01-01",
                        }),
                        content_type="application/json")
        assert r.status_code == 400, "end_date before start_date must be rejected"

    def test_create_phase_end_equal_to_start_returns_400(self, client):
        r = client.post("/api/phases",
                        data=json.dumps({
                            "name": "X",
                            "start_date": "2020-06-01",
                            "end_date": "2020-06-01",
                        }),
                        content_type="application/json")
        assert r.status_code == 400, "end_date equal to start_date must be rejected"

    def test_update_phase_missing_name_returns_400(self, client):
        # Create a valid phase first, then try to update it with bad data
        client.post("/api/phases",
                    data=json.dumps({"name": "Valid", "start_date": "2021-01-01"}),
                    content_type="application/json")
        phase_id = next(
            p["id"] for p in client.get("/api/phases").json if p["name"] == "Valid"
        )
        r = client.put(f"/api/phases/{phase_id}",
                       data=json.dumps({"start_date": "2021-01-01"}),
                       content_type="application/json")
        assert r.status_code == 400

    def test_update_phase_end_before_start_returns_400(self, client):
        client.post("/api/phases",
                    data=json.dumps({"name": "Valid", "start_date": "2021-01-01"}),
                    content_type="application/json")
        phase_id = next(
            p["id"] for p in client.get("/api/phases").json if p["name"] == "Valid"
        )
        r = client.put(f"/api/phases/{phase_id}",
                       data=json.dumps({
                           "name": "Valid",
                           "start_date": "2021-06-01",
                           "end_date": "2021-01-01",
                       }),
                       content_type="application/json")
        assert r.status_code == 400

    # ── Weight validation ─────────────────────────────────────────────────────

    def test_non_numeric_weight_returns_400(self, client):
        r = client.put(f"/api/entry/{TODAY}",
                       data=json.dumps({"log": "fine", "weight": "abc"}),
                       content_type="application/json")
        assert r.status_code == 400, "Non-numeric weight must return 400"

    def test_numeric_string_weight_is_accepted(self, client):
        """The frontend sends weight as a number, but '175.5' as a string must
        also be accepted since JSON allows both forms."""
        r = client.put(f"/api/entry/{TODAY}",
                       data=json.dumps({"weight": "175.5"}),
                       content_type="application/json")
        assert r.status_code == 200


# ── Map view: people & places ─────────────────────────────────────────────────

def _post_json(client, url, payload):
    return client.post(url, data=json.dumps(payload),
                       content_type="application/json")


def _put_json(client, url, payload):
    return client.put(url, data=json.dumps(payload),
                      content_type="application/json")


def _default_person(client):
    """init_db seeds exactly one person ('Me'); return its id."""
    return client.get("/api/people").json[0]["id"]


def _place(person_id, **over):
    payload = {
        "person_id": person_id,
        "address": "123 Main St, Brooklyn, NY",
        "lat": 40.6782,
        "lng": -73.9442,
        "start_date": "2016-08-01",
    }
    payload.update(over)
    return payload


class TestPeopleAPI:
    """The map view draws one coloured track per person, so a person row is the
    parent of every place.  Deleting a person must take their places with it —
    orphaned places would be invisible in the UI but still counted by
    /api/places, and would fail to render because no colour resolves for them.
    """

    def test_init_db_seeds_one_person(self, client):
        people = client.get("/api/people").json
        assert len(people) == 1
        assert people[0]["name"] == "Me"

    def test_seed_person_is_not_duplicated_on_reinit(self, client, db_path):
        logger_app.init_db()
        assert len(client.get("/api/people").json) == 1

    def test_create_read_update_person(self, client):
        r = _post_json(client, "/api/people", {"name": "Sam", "color": "#7A5C9E"})
        assert r.status_code == 200
        new_id = r.json["id"]

        assert _put_json(client, f"/api/people/{new_id}",
                         {"name": "Samantha", "color": "#6B9E6B"}).status_code == 200
        person = next(p for p in client.get("/api/people").json if p["id"] == new_id)
        assert person["name"] == "Samantha"
        assert person["color"] == "#6B9E6B"

    def test_blank_name_returns_400(self, client):
        assert _post_json(client, "/api/people", {"name": "   "}).status_code == 400
        assert _post_json(client, "/api/people", {}).status_code == 400

    def test_deleting_a_person_deletes_their_places(self, client):
        pid = _post_json(client, "/api/people", {"name": "Sam"}).json["id"]
        _post_json(client, "/api/places", _place(pid))
        assert len(client.get("/api/places").json) == 1

        client.delete(f"/api/people/{pid}")
        assert client.get("/api/places").json == []


class TestPlacesAPI:
    """A place is an address + a move-in date.  end_date is optional because
    the frontend derives it from the next place's start_date; when it *is*
    supplied it must be strictly after start_date, matching phase semantics.

    lat/lng are validated because they come from a geocoder response the
    frontend puts in a data- attribute — a missing pick would otherwise write
    NaN into the DB and silently drop the pin off the map.
    """

    def test_create_and_list(self, client):
        pid = _default_person(client)
        assert _post_json(client, "/api/places", _place(pid)).status_code == 200
        rows = client.get("/api/places").json
        assert len(rows) == 1
        assert rows[0]["address"] == "123 Main St, Brooklyn, NY"
        assert rows[0]["kind"] == "home", "kind defaults to home"
        assert rows[0]["end_date"] is None

    def test_places_are_ordered_by_person_then_start_date(self, client):
        pid = _default_person(client)
        for d in ("2019-06-01", "2012-09-08", "2016-08-01"):
            _post_json(client, "/api/places", _place(pid, start_date=d))
        dates = [p["start_date"] for p in client.get("/api/places").json]
        assert dates == sorted(dates)

    def test_update_and_delete(self, client):
        pid = _default_person(client)
        place_id = _post_json(client, "/api/places", _place(pid)).json["id"]

        r = _put_json(client, f"/api/places/{place_id}",
                      _place(pid, label="The Brooklyn apartment",
                             end_date="2019-05-20", kind="trip"))
        assert r.status_code == 200
        row = client.get("/api/places").json[0]
        assert row["label"] == "The Brooklyn apartment"
        assert row["end_date"] == "2019-05-20"
        assert row["kind"] == "trip"

        client.delete(f"/api/places/{place_id}")
        assert client.get("/api/places").json == []

    def test_unknown_person_id_returns_400(self, client):
        assert _post_json(client, "/api/places", _place(9999)).status_code == 400
        assert _post_json(client, "/api/places", _place(None)).status_code == 400

    def test_blank_address_returns_400(self, client):
        pid = _default_person(client)
        assert _post_json(client, "/api/places",
                          _place(pid, address="   ")).status_code == 400

    @pytest.mark.parametrize("lat,lng", [
        ("abc", -73.9),      # geocode never ran
        (None, -73.9),       # no result picked
        (91.0, -73.9),       # out of range
        (40.6, 181.0),
        (-91.0, 0),
        (0, -181.0),
    ])
    def test_bad_coordinates_return_400(self, client, lat, lng):
        pid = _default_person(client)
        r = _post_json(client, "/api/places", _place(pid, lat=lat, lng=lng))
        assert r.status_code == 400

    def test_boundary_coordinates_are_accepted(self, client):
        pid = _default_person(client)
        for lat, lng in ((90, 180), (-90, -180), (0, 0)):
            r = _post_json(client, "/api/places", _place(pid, lat=lat, lng=lng))
            assert r.status_code == 200, f"{lat},{lng} is a valid coordinate"

    def test_numeric_string_coordinates_are_accepted(self, client):
        """JSON allows both forms and the frontend reads lat/lng out of a
        data- attribute, where everything is a string."""
        pid = _default_person(client)
        r = _post_json(client, "/api/places", _place(pid, lat="40.6782", lng="-73.9442"))
        assert r.status_code == 200

    def test_missing_or_invalid_start_date_returns_400(self, client):
        pid = _default_person(client)
        assert _post_json(client, "/api/places",
                          _place(pid, start_date="")).status_code == 400
        assert _post_json(client, "/api/places",
                          _place(pid, start_date="2020-02-30")).status_code == 400

    def test_end_date_must_be_after_start_date(self, client):
        pid = _default_person(client)
        assert _post_json(client, "/api/places",
                          _place(pid, end_date="2015-01-01")).status_code == 400
        assert _post_json(client, "/api/places",
                          _place(pid, end_date="2016-08-01")).status_code == 400, \
            "equal dates are a zero-length stay"
        assert _post_json(client, "/api/places",
                          _place(pid, end_date="2016-08-02")).status_code == 200

    def test_unknown_kind_returns_400(self, client):
        pid = _default_person(client)
        assert _post_json(client, "/api/places",
                          _place(pid, kind="spaceship")).status_code == 400

    def test_update_validates_the_same_way_as_create(self, client):
        pid = _default_person(client)
        place_id = _post_json(client, "/api/places", _place(pid)).json["id"]
        assert _put_json(client, f"/api/places/{place_id}",
                         _place(pid, lat="nope")).status_code == 400
        assert _put_json(client, f"/api/places/{place_id}",
                         _place(pid, end_date="2015-01-01")).status_code == 400
        # the rejected updates must not have been partially applied
        assert client.get("/api/places").json[0]["lat"] == 40.6782


class TestEntriesCount:
    """The map pin popup shows "N entries logged here" for the stay's date
    range.  It must reuse CONTENT_FILTER rather than a second inline
    content check (see AGENTS.md) so whitespace-only entries stay uncounted
    and the number matches the calendar dots.
    """

    def test_counts_only_days_with_content_in_range(self, client, db_path):
        insert_entry(db_path, "2016-09-01", log="moved in")
        insert_entry(db_path, "2016-09-02", log="   ")     # whitespace only
        insert_entry(db_path, "2016-09-03", log="")        # empty
        insert_entry(db_path, "2016-09-04", log="settled")
        insert_entry(db_path, "2020-01-01", log="later")   # outside the range

        r = client.get("/api/entries/count?start=2016-08-01&end=2019-05-20")
        assert r.status_code == 200
        assert r.json["count"] == 2

    def test_range_is_inclusive_on_both_ends(self, client, db_path):
        insert_entry(db_path, "2016-08-01", log="first day")
        insert_entry(db_path, "2019-05-20", log="last day")
        r = client.get("/api/entries/count?start=2016-08-01&end=2019-05-20")
        assert r.json["count"] == 2

    def test_non_content_field_alone_still_counts(self, client, db_path):
        """CONTENT_FILTER treats diet/health data as content even with no log."""
        insert_entry(db_path, "2016-09-01", log=None, weight=175.5)
        assert client.get(
            "/api/entries/count?start=2016-01-01&end=2016-12-31").json["count"] == 1

    @pytest.mark.parametrize("qs", [
        "start=nope&end=2019-05-20",
        "start=2016-08-01&end=2020-02-30",
        "start=2016-08-01",
        "",
    ])
    def test_invalid_dates_return_400(self, client, qs):
        assert client.get(f"/api/entries/count?{qs}").status_code == 400
