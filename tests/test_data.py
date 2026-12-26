"""Data integrity and statistics: the parts of Logger where a bug costs history.

Statistics are checked two ways: against small hand-worked fixtures, and
against a brute-force recount of the generated demo journal.
"""
import io
import json
import os
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date, timedelta

import pytest

import app as logger_app
import demo

TODAY = date.today()
iso = lambda d: d.isoformat()
ago = lambda n: iso(TODAY - timedelta(days=n))

LEGACY_SQL = """
CREATE TABLE entries (date TEXT PRIMARY KEY, log TEXT, breakfast TEXT, lunch TEXT, dinner TEXT,
  alcohol TEXT, weight REAL, calories TEXT, sex INTEGER DEFAULT 0, workout TEXT, wellness TEXT,
  gerd TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE phases (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, start_date TEXT NOT NULL,
  end_date TEXT, color TEXT DEFAULT '#5B7FA6');
"""


def legacy_db(path, days=40):
    """A database exactly as Logger wrote it before 1.0 (user_version 0)."""
    c = sqlite3.connect(path)
    c.executescript(LEGACY_SQL)
    c.executemany("INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (ago(i), f"Déjà vu, day {i} — ünïcödé 🌲\nsecond line", "eggs", None, "soup", "2", 150.5 + i, "Good",
         i % 2, "5k run", "cold", "mild", "2020-01-01T00:00:00", "2020-01-01T00:00:00") for i in range(days)])
    c.execute("INSERT INTO phases (name, start_date, end_date, color) VALUES ('Old phase','2012-09-08','2016-08-01','#5B7FA6')")
    c.commit()
    c.close()


def dump(path, tables=None):
    """Every row of every table, for whole-database equality."""
    c = sqlite3.connect(path)
    tables = tables or [r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    out = {t: c.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tables}
    c.close()
    return out


def fill_demo(path, end=TODAY):
    c = logger_app._connect(path)
    logger_app._migrate(c) if c.execute("PRAGMA user_version").fetchone()[0] == 0 else None
    demo.fill(c, end)
    c.commit()
    c.close()


def log(client, name, day, **kw):
    r = client.post("/api/log", json={"date": day, "name": name, **kw})
    assert r.status_code == 200, r.json
    return r.json["item"]


def upload(client, data, name):
    return client.post("/api/data/inspect", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")


@pytest.fixture(autouse=True)
def _reset():
    yield
    logger_app.end_demo()
    logger_app._PROBLEM.update(kind=None, detail="")
    logger_app.app.config["TOKEN"] = None


class TestMigration:
    def test_legacy_upgrade_keeps_every_value_and_makes_a_backup(self, tmp_path):
        logger_app.DB_PATH = str(tmp_path / "logger.db")
        legacy_db(logger_app.DB_PATH)
        cols = "date, log, breakfast, lunch, dinner, alcohol, weight, calories, sex, workout, wellness, gerd, created_at, updated_at"
        q = f"SELECT {cols} FROM entries ORDER BY date"
        before = sqlite3.connect(logger_app.DB_PATH).execute(q).fetchall()
        logger_app.startup()
        c = sqlite3.connect(logger_app.DB_PATH)
        assert c.execute(q).fetchall() == before
        assert c.execute("PRAGMA user_version").fetchone()[0] == logger_app.SCHEMA_VERSION
        assert c.execute("SELECT name FROM phases").fetchall() == [("Old phase",)]
        kinds = [b["kind"] for b in logger_app.list_backups()]
        assert "before-upgrade" in kinds

    def test_upgraded_journal_keeps_all_fields_visible_but_new_one_starts_simple(self, client, tmp_path):
        assert client.get("/api/settings").json["fields"]["weight"] is False
        logger_app.DB_PATH = str(tmp_path / "old" / "logger.db")
        os.makedirs(tmp_path / "old")
        legacy_db(logger_app.DB_PATH)
        logger_app.init_db()
        assert all(client.get("/api/settings").json["fields"].values())

    def test_reopening_changes_nothing(self, client, db_path):
        fill_demo(db_path)
        before = dump(db_path)
        logger_app.startup()
        logger_app.startup()
        assert dump(db_path) == before

    def test_failed_migration_rolls_back_completely(self, tmp_path, monkeypatch):
        logger_app.DB_PATH = str(tmp_path / "logger.db")
        legacy_db(logger_app.DB_PATH)
        before = dump(logger_app.DB_PATH)

        def boom(conn, fresh):
            conn.execute("CREATE TABLE half_done (x)")
            raise RuntimeError("power cut")
        monkeypatch.setattr(logger_app, "MIGRATIONS", [logger_app._migrate_1, boom])
        with pytest.raises(RuntimeError):
            logger_app.init_db()
        assert dump(logger_app.DB_PATH) == before

    def test_newer_database_is_refused_untouched(self, client, db_path):
        c = sqlite3.connect(db_path)
        c.execute("PRAGMA user_version = 99")
        c.commit(); c.close()
        raw = open(db_path, "rb").read()
        logger_app.startup()
        assert logger_app._PROBLEM["kind"] == "newer"
        assert b"newer version" in client.get("/").data
        assert client.put(f"/api/entry/{ago(0)}", json={"log": "x"}).status_code == 503
        assert open(db_path, "rb").read() == raw


class TestPartialSave:
    """The editor used to send '' for hidden fields, wiping them on every save."""

    def test_missing_keys_are_left_alone(self, client):
        client.put("/api/entry/2024-02-29", json={"log": "leap", "weight": 150, "gerd": "bad", "sex": True, "dinner": "soup"})
        client.put("/api/entry/2024-02-29", json={"log": "edited"})
        e = client.get("/api/entry/2024-02-29").json
        assert (e["log"], e["weight"], e["gerd"], e["sex"], e["dinner"]) == ("edited", 150, "bad", 1, "soup")

    def test_explicit_empty_still_clears(self, client):
        client.put("/api/entry/2024-03-01", json={"log": "a", "weight": 150})
        client.put("/api/entry/2024-03-01", json={"log": "", "weight": None})
        e = client.get("/api/entry/2024-03-01").json
        assert e["log"] is None and e["weight"] is None

    @pytest.mark.parametrize("w", ["nan", "inf", -4, "abc"])
    def test_impossible_weight_is_refused(self, client, w):
        assert client.put("/api/entry/2024-03-01", json={"weight": w}).status_code == 400

    def test_unpadded_dates_are_refused(self, client):
        assert client.put("/api/entry/2024-3-1", json={"log": "x"}).status_code == 400


class TestLogging:
    def test_first_activity_creates_activity_and_day(self, client):
        r = client.post("/api/log", json={"date": ago(0), "name": "  Reading  "}).json
        assert r["created"] and r["item"]["name"] == "Reading" and r["times_today"] == 1
        assert client.get("/api/calendar").json["cal"][ago(0)[:4]][ago(0)[5:7]] == 1

    def test_same_name_in_any_case_is_one_activity(self, client):
        a, b = log(client, "Reading", ago(1)), log(client, "READING", ago(0))
        assert a["activity_id"] == b["activity_id"]

    def test_logging_twice_in_a_day_is_allowed_and_reported(self, client):
        log(client, "Walk", ago(0))
        assert client.post("/api/log", json={"date": ago(0), "name": "Walk"}).json["times_today"] == 2

    def test_edit_and_delete(self, client):
        i = log(client, "Run", ago(0), minutes=30)["id"]
        assert client.put(f"/api/log/{i}", json={"minutes": 45, "note": " hills "}).json["item"]["note"] == "hills"
        assert client.get(f"/api/day/{ago(0)}").json["log"][0]["minutes"] == 45
        client.delete(f"/api/log/{i}")
        assert client.get(f"/api/day/{ago(0)}").json["log"] == []
        assert client.delete(f"/api/log/{i}").status_code == 404

    @pytest.mark.parametrize("bad", [{"minutes": 0}, {"minutes": 1441}, {"minutes": "x"}, {"start_time": "25:00"}, {"name": ""}, {"name": "x" * 81}, {"date": "2023-02-29"}])
    def test_bad_input_is_refused(self, client, bad):
        assert client.post("/api/log", json={"date": ago(0), "name": "Run", **bad}).status_code == 400
        assert client.get("/api/activities").json == []

    def test_undo_restores_the_whole_day(self, client):
        client.put(f"/api/entry/{ago(2)}", json={"log": "text", "weight": 150})
        log(client, "Run", ago(2), minutes=30, note="hills")
        snap = client.get(f"/api/day/{ago(2)}").json
        client.put(f"/api/day/{ago(2)}", json={"entry": None, "log": []})
        assert client.get(f"/api/day/{ago(2)}").json == {"entry": None, "log": []}
        client.put(f"/api/day/{ago(2)}", json=snap)
        back = client.get(f"/api/day/{ago(2)}").json
        strip = lambda rows: [{k: v for k, v in r.items() if k != "id"} for r in rows]
        assert strip(back["log"]) == strip(snap["log"])
        assert back["entry"]["log"] == "text" and back["entry"]["weight"] == 150

    def test_quiet_day_counts_as_tracked_until_something_is_logged(self, client):
        client.put(f"/api/entry/{ago(3)}", json={"quiet": True})
        assert client.get("/api/entries?content_only=1").json["entries"][0]["date"] == ago(3)
        log(client, "Walk", ago(3))
        assert client.get(f"/api/entry/{ago(3)}").json["quiet"] == 0

    def test_suggestions_favour_recent_and_skip_what_is_logged(self, client):
        for i in range(1, 6):
            log(client, "Reading", ago(i))
        log(client, "Chess", ago(200))
        log(client, "Walk", ago(0))
        assert [s["name"] for s in client.get(f"/api/suggestions?date={ago(0)}").json] == ["Reading", "Chess"]


class TestOrganising:
    def test_rename_clash_offers_merge_and_merge_moves_history(self, client):
        a, b = log(client, "Jog", ago(1)), log(client, "Running", ago(0))
        r = client.put(f"/api/activities/{a['activity_id']}", json={"name": "running"})
        assert r.status_code == 409 and r.json["merge_into"] == b["activity_id"]
        assert client.post(f"/api/activities/{a['activity_id']}/merge", json={"into": b["activity_id"]}).json["moved"] == 1
        acts = client.get("/api/activities").json
        assert [(x["name"], x["days"]) for x in acts] == [("Running", 2)]

    def test_deleting_an_activity_with_history_needs_the_count(self, client):
        a = log(client, "Jog", ago(1))["activity_id"]
        assert client.delete(f"/api/activities/{a}").status_code == 409
        assert client.delete(f"/api/activities/{a}?entries=1").status_code == 200
        assert client.get(f"/api/day/{ago(1)}").json["log"] == []

    def test_category_lifecycle(self, client):
        cid = client.post("/api/categories", json={"name": "Music", "color": "#112233"}).json["id"]
        a = log(client, "Cello", ago(0), category_id=cid)
        assert a["color"] == "#112233"
        client.put(f"/api/categories/{cid}", json={"name": "Sound", "color": "javascript:1"})
        cat = next(c for c in client.get("/api/categories").json if c["id"] == cid)
        assert cat["name"] == "Sound" and cat["color"] == "#112233"
        client.delete(f"/api/categories/{cid}")
        assert client.get(f"/api/day/{ago(0)}").json["log"][0]["category_id"] is None


class TestSearchAndFilters:
    def test_text_search_covers_activities_notes_and_long_entries(self, client):
        client.put(f"/api/entry/{ago(9)}", json={"log": "x " * 2000 + "needle at the end"})
        log(client, "Needlepoint", ago(5))
        log(client, "Walk", ago(3), note="found a needle")
        r = client.get("/api/entries?q=needle&order=desc").json["entries"]
        assert [e["date"] for e in r] == [ago(3), ago(5), ago(9)]
        assert "needle at the end" in r[-1]["preview"]

    def test_wildcards_are_literal(self, client):
        client.put(f"/api/entry/{ago(1)}", json={"log": "gave 100% today"})
        client.put(f"/api/entry/{ago(2)}", json={"log": "gave 1000 today"})
        assert [e["date"] for e in client.get("/api/entries?q=100%25").json["entries"]] == [ago(1)]

    def test_filter_pages_backwards_and_summary_agrees(self, client, db_path):
        fill_demo(db_path)
        aid = next(a for a in client.get("/api/activities").json if a["name"] == "Reading")
        seen, before = [], ""
        while True:
            r = client.get(f"/api/entries?activity={aid['id']}&order=desc&limit=100&before={before}").json
            seen += [e["date"] for e in r["entries"]]
            if not r["has_more"]:
                break
            before = seen[-1]
        s = client.get(f"/api/entries/summary?activity={aid['id']}").json
        assert len(seen) == len(set(seen)) == s["count"] == aid["days"]
        assert (s["first"], s["last"]) == (seen[-1], seen[0]) and sum(s["months"].values()) == s["count"]


class TestStatisticsByHand:
    def test_runs(self):
        run = logger_app.longest_run
        assert run([]) is None
        assert run(["2024-02-28", "2024-02-29", "2024-03-01"]) == {"days": 3, "start": "2024-02-28", "end": "2024-03-01"}
        assert run(["2023-02-28", "2023-03-01", "2023-03-03"])["days"] == 2
        assert run(["2023-12-31", "2024-01-01"])["days"] == 2
        # US clocks change on these dates; a day is still a day
        assert run(["2024-03-09", "2024-03-10", "2024-03-11"])["days"] == 3
        assert run(["2024-11-02", "2024-11-03", "2024-11-04"])["days"] == 3

    def test_current_run_survives_an_unwritten_today(self):
        cur = logger_app.current_run
        days = ["2024-05-01", "2024-05-02", "2024-05-03"]
        assert cur(days, "2024-05-03") == cur(days, "2024-05-04") == 3
        assert cur(days, "2024-05-05") == 0

    def test_gap_reports_how_much_was_untracked(self):
        days = ["2024-01-01", "2024-01-11"]
        tracked = ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-11"]
        assert logger_app.longest_gap(days, tracked) == {"days": 9, "after": "2024-01-01", "before": "2024-01-11", "untracked": 7}
        assert logger_app.longest_gap(["2024-01-01", "2024-01-02"], days) is None

    def test_ranges(self):
        r = logger_app._range_for
        assert r("30d", "2020-01-01", "2024-03-30") == ("2024-03-01", "2024-03-30", "2024-01-31", "2024-02-29")
        assert r("2024", "2020-01-01", "2024-02-29") == ("2024-01-01", "2024-02-29", "2023-01-01", "2023-02-28")
        assert r("2023", "2020-01-01", "2024-02-29") == ("2023-01-01", "2023-12-31", "2022-01-01", "2022-12-31")
        assert r("all", "2020-01-05", "2024-02-29") == ("2020-01-05", "2024-02-29", None, None)

    def test_untracked_days_are_not_zeros_and_untimed_entries_add_no_time(self, client):
        log(client, "Reading", ago(9), minutes=30)
        log(client, "Reading", ago(9))
        log(client, "Reading", ago(1))
        client.put(f"/api/entry/{ago(4)}", json={"quiet": True})
        log(client, "Plan", iso(TODAY + timedelta(days=2)))
        p = client.get("/api/patterns?range=30d").json
        assert (p["days"], p["possible"], p["tracked"]) == (30, 10, 3)
        a = p["activities"][0]
        assert len(p["activities"]) == 1
        assert (a["days"], a["times"], a["minutes"], a["timed"], sum(a["spark"])) == (2, 3, 30, 1, 2)
        assert p["prev"]["comparable"] is False

    def test_history(self, client):
        for i in (20, 19, 18, 10, 1, 0):
            log(client, "Run", ago(i), minutes=20)
        client.put(f"/api/entry/{ago(5)}", json={"log": "no run"})
        h = client.get(f"/api/activities/{client.get('/api/activities').json[0]['id']}/history").json
        assert (h["times"], len(h["days"]), h["minutes"], h["current_run"]) == (6, 6, 120, 2)
        assert h["run"] == {"days": 3, "start": ago(20), "end": ago(18)}
        assert h["gap"] == {"days": 8, "after": ago(10), "before": ago(1), "untracked": 7}
        assert sum(h["dow"]) == 6

    def test_word_count(self, client):
        client.put(f"/api/entry/{ago(1)}", json={"log": "  one two\nthree  four\n\nfive "})
        assert client.get("/api/rings").json["days"][0][1] == 5

    def test_no_claims_about_a_year_from_a_few_days(self, client):
        for n in range(3):
            client.post("/api/log", json={"date": ago(n), "name": "Reading"})
        assert all(r["text"].startswith("You wrote") for r in client.get(f"/api/review/{TODAY.year}").json["observations"])


class TestPlaceSearch:
    """Address search must work with no connection and send nothing unless asked."""

    @pytest.fixture(autouse=True)
    def no_network(self, monkeypatch):
        def refuse(*a, **k):
            raise AssertionError("tried to use the network")
        monkeypatch.setattr(logger_app.urllib.request, "urlopen", refuse)

    @pytest.mark.parametrize("q, want", [
        ("duluth", "Duluth, Minnesota"), ("portland maine", "Portland, Maine"), ("Portland, Oregon", "Portland, Oregon"),
        ("sao paulo", "São Paulo"), ("REYKJAV", "Reykjav"), ("tokyo", "Tokyo")])
    def test_offline(self, client, q, want):
        first = client.get("/api/geocode", query_string={"q": q}).json[0]
        assert first["address"].startswith(want), first
        assert -90 <= first["lat"] <= 90 and -180 <= first["lng"] <= 180

    def test_nonsense_finds_nothing(self, client):
        assert client.get("/api/geocode?q=zzqx").json == []
        assert client.get("/api/geocode?q=%2B%2B%2B").json == []

    def test_lost_connection_falls_back(self, client, monkeypatch):
        client.put("/api/settings", json={"map_online": True})
        def down(*a, **k):
            raise OSError("offline")
        monkeypatch.setattr(logger_app.urllib.request, "urlopen", down)
        assert client.get("/api/geocode?q=lisbon").json[0]["address"].startswith("Lisbon")


class TestStatisticsByRecount:
    """Recount the demo journal the slow, obvious way and compare."""

    @pytest.fixture
    def g(self, client, db_path):
        fill_demo(db_path)
        return demo.generate(TODAY)

    @pytest.mark.parametrize("rng", ["30d", "90d", "365d", str(TODAY.year), str(TODAY.year - 1), "all"])
    def test_patterns(self, client, g, rng):
        p = client.get(f"/api/patterns?range={rng}").json
        lo, hi = p["from"], p["to"]
        days, times, mins = defaultdict(set), Counter(), Counter()
        for r in g["log"]:
            if lo <= iso(r["date"]) <= hi:
                days[r["name"]].add(r["date"]); times[r["name"]] += 1; mins[r["name"]] += r["minutes"] or 0
        assert {a["name"]: (a["days"], a["times"], a["minutes"]) for a in p["activities"]} == \
               {n: (len(days[n]), times[n], mins[n]) for n in days}
        assert p["tracked"] == sum(lo <= iso(d["date"]) <= hi for d in g["days"])
        assert sum(c["total"] for c in p["categories"]) == p["times"] == sum(times.values())
        assert sum(d["items"] for d in p["dow"]) == p["times"] and sum(d["tracked"] for d in p["dow"]) == p["tracked"]
        for c in p["categories"]:
            assert sum(c["counts"]) == c["total"]

    def test_review(self, client, g):
        y = TODAY.year - 1
        r = client.get(f"/api/review/{y}").json
        rows = [x for x in g["log"] if x["date"].year == y]
        days = defaultdict(set)
        for x in rows:
            days[x["name"]].add(x["date"])
        assert r["tracked"] == sum(d["date"].year == y for d in g["days"])
        assert {a["name"]: a["days"] for a in r["activities"]} == {n: len(v) for n, v in days.items()}
        assert sum(m["items"] for m in r["months"]) == r["items"] == len(rows) == sum(sum(w["counts"]) for w in r["weeks"])
        assert r["words"] == sum(len((d["log"] or "").split()) for d in g["days"] if d["date"].year == y)
        top = max(days, key=lambda n: len(days[n]))
        assert r["observations"][0]["text"].startswith(f"{top} was the thing you logged most: {len(days[top])} days")

    def test_review_of_empty_and_future_years(self, client, g):
        assert client.get("/api/review/1999").json["empty"] is True
        assert client.get(f"/api/review/{TODAY.year + 1}").status_code == 400

    def test_every_review_year_works_on_leap_and_partial_years(self, client, g):
        for y in range(TODAY.year - 4, TODAY.year + 1):
            r = client.get(f"/api/review/{y}")
            assert r.status_code == 200 and r.json["tracked"] <= r.json["possible"] <= 366


class TestBackupRestore:
    def test_backup_then_replace_is_identical(self, client, db_path):
        fill_demo(db_path)
        client.put("/api/entry/2024-02-29", json={"log": "Ünïcödé 🌲 \"quotes\", commas\nand lines", "sex": True, "alcohol": "10+"})
        client.put("/api/settings", json={"week_start": 0, "theme": "dark"})
        before = dump(db_path)
        z = client.get("/api/download/backup").data
        for d in list(client.get("/api/entries?limit=500").json["entries"])[:50]:
            client.delete(f"/api/entry/{d['date']}")
        client.post("/api/phases", json={"name": "Later", "start_date": "2024-01-01"})
        assert dump(db_path) != before
        r = upload(client, z, "backup.zip").json
        assert r["contents"]["activity_entries"] == len(before["activity_log"])
        assert client.post("/api/data/apply", json={"token": r["token"]}).status_code == 400
        r = upload(client, z, "backup.zip").json
        done = client.post("/api/data/apply", json={"token": r["token"], "mode": "replace"}).json
        assert done["ok"] and dump(db_path) == before
        assert done["safety_backup"].startswith("logger-before-restore-")

    def test_inspecting_changes_nothing(self, client, db_path):
        fill_demo(db_path)
        z = client.get("/api/download/backup").data
        before = dump(db_path)
        upload(client, z, "b.zip")
        assert dump(db_path) == before

    def test_merge_adds_missing_days_and_never_overwrites(self, client, db_path):
        client.put("/api/entry/2024-01-01", json={"log": "from backup"})
        client.put("/api/entry/2024-01-02", json={"log": "only in backup"})
        log(client, "Reading", "2024-01-01", minutes=20)
        z = client.get("/api/download/backup").data
        client.delete("/api/entry/2024-01-02")
        client.put("/api/entry/2024-01-01", json={"log": "mine, newer"})
        for expected in (1, 0):          # a second identical merge adds nothing
            t = upload(client, z, "b.zip").json["token"]
            res = client.post("/api/data/apply", json={"token": t, "mode": "merge"}).json["result"]
            assert res["days_added"] == expected and res["days_kept"] == 1 and res["activities_added"] == 0
        assert client.get("/api/entry/2024-01-01").json["log"] == "mine, newer"
        assert client.get("/api/entry/2024-01-02").json["log"] == "only in backup"

    def test_bare_legacy_database_can_be_restored(self, client, tmp_path):
        legacy_db(str(tmp_path / "old.db"))
        r = upload(client, open(tmp_path / "old.db", "rb").read(), "logger.db").json
        assert r["contents"]["days"] == 40
        client.post("/api/data/apply", json={"token": r["token"], "mode": "replace"})
        e = client.get(f"/api/entry/{ago(3)}").json
        assert e["gerd"] == "mild" and "🌲" in e["log"]
        assert all(client.get("/api/settings").json["fields"].values())

    def test_bad_files_are_explained_and_refused(self, client, db_path):
        client.put("/api/entry/2024-01-01", json={"log": "safe"})
        before = dump(db_path)
        z = client.get("/api/download/backup").data
        other = io.BytesIO(); zipfile.ZipFile(other, "w").writestr("x.txt", "hi")
        src = zipfile.ZipFile(io.BytesIO(z)); tampered = io.BytesIO()
        with zipfile.ZipFile(tampered, "w") as t:
            t.writestr("manifest.json", src.read("manifest.json"))
            db = bytearray(src.read("logger.db")); db[-1] ^= 1
            t.writestr("logger.db", bytes(db))
        for data, name in ((b"garbage", "a.db"), (b"", "a.zip"), (z[:len(z) // 2], "half.zip"),
                           (other.getvalue(), "o.zip"), (tampered.getvalue(), "t.zip")):
            r = upload(client, data, name)
            assert r.status_code == 400 and r.json["error"], name
        assert dump(db_path) == before

    def test_csv_round_trip(self, client, db_path, tmp_path):
        fill_demo(db_path)
        client.put("/api/entry/2024-02-29", json={"log": "Ünï, \"q\"\nline", "weight": 151.5, "sex": True, "quiet": False})
        z = zipfile.ZipFile(io.BytesIO(client.get("/api/download/csv").data))
        assert set(z.namelist()) == {"days.csv", "activities.csv", "phases.csv", "places.csv"}
        q = {"entries": "date, log, breakfast, weight, sex, quiet"}
        want = sqlite3.connect(db_path).execute(f"SELECT {q['entries']} FROM entries ORDER BY date").fetchall()
        acts = "SELECT l.date, a.name, c.name, l.minutes, l.note FROM activity_log l JOIN activities a ON a.id=l.activity_id LEFT JOIN categories c ON c.id=a.category_id ORDER BY l.date, a.name, l.minutes, l.note"
        want_acts = sqlite3.connect(db_path).execute(acts).fetchall()
        logger_app.DB_PATH = str(tmp_path / "second.db")
        logger_app.init_db()
        for f in ("days.csv", "activities.csv", "activities.csv"):
            r = upload(client, z.read(f), f).json
            assert r["problem_count"] == 0
            client.post("/api/data/apply", json={"token": r["token"]})
        c = sqlite3.connect(logger_app.DB_PATH)
        assert c.execute(f"SELECT {q['entries']} FROM entries ORDER BY date").fetchall() == want
        assert c.execute(acts).fetchall() == want_acts

    def test_csv_problems_name_the_line(self, client):
        r = upload(client, b"date,activity,minutes\n2024-01-01,Run,30\n01/02/2024,Run,30\n2024-01-03,,5\n2024-01-04,Run,lots\n", "a.csv").json
        assert (r["rows"], r["problem_count"]) == (1, 3)
        assert r["problems"][0].startswith("Line 3:") and "01/02/2024" in r["problems"][0]
        assert upload(client, b"when,what\n1,2\n", "a.csv").status_code == 400

    def test_automatic_backups_are_daily_and_pruned(self, client, db_path):
        logger_app.auto_backup()
        assert logger_app.list_backups() == []                # nothing worth keeping yet
        client.put("/api/entry/2024-01-01", json={"log": "x"})
        logger_app.auto_backup(); logger_app.auto_backup()
        autos = [b for b in logger_app.list_backups() if b["kind"] == "auto"]
        assert len(autos) == 1
        src = os.path.join(logger_app.backup_dir(), autos[0]["name"])
        for i in range(1, 25):
            os.link(src, os.path.join(logger_app.backup_dir(), f"logger-auto-{ago(i)}-090000.zip"))
        os.unlink(src)
        logger_app.create_backup("manual"); logger_app.auto_backup()
        names = [b["kind"] for b in logger_app.list_backups()]
        assert names.count("auto") == logger_app.AUTO_BACKUPS_KEPT and names.count("manual") == 1


class TestRecovery:
    def test_damaged_file_is_set_aside_and_backup_restored(self, client, db_path):
        fill_demo(db_path)
        good = dump(db_path)
        name = os.path.basename(logger_app.create_backup("manual"))
        with open(db_path, "r+b") as fh:
            fh.seek(0); fh.write(b"\x00" * 6000)
        damaged = open(db_path, "rb").read()
        logger_app.startup()
        assert logger_app._PROBLEM["kind"] == "damaged"
        page = client.get("/")
        assert page.status_code == 200 and name.encode() in page.data
        assert client.post("/api/recovery", json={"backup": "../../etc/passwd"}).status_code == 404
        assert client.post("/api/recovery", json={"backup": name}).json["ok"]
        assert dump(db_path) == good
        kept = [f for f in os.listdir(os.path.dirname(db_path)) if ".damaged-" in f]
        assert len(kept) == 1 and open(os.path.join(os.path.dirname(db_path), kept[0]), "rb").read() == damaged

    def test_recovery_is_refused_when_healthy(self, client):
        assert client.post("/api/recovery", json={}).status_code == 409


class TestIndependentReview:
    """Defects found by an adversarial review before 1.0.  Each test is the
    reviewer's reproduction, so none of them can come back unnoticed."""

    def restore(self, client, z, mode):
        t = upload(client, z, "b.zip").json
        assert "token" in t, t
        return client.post("/api/data/apply", json={"token": t["token"], "mode": mode}).json["result"]

    def test_merging_after_a_rename_does_not_double_history(self, client, db_path):
        items = [log(client, "Run", ago(i), minutes=30) for i in range(30)]
        z = client.get("/api/download/backup").data
        client.put(f"/api/activities/{items[0]['activity_id']}", json={"name": "Running"})
        client.put(f"/api/log/{items[0]['id']}", json={"minutes": 45})
        client.put(f"/api/entry/{ago(1)}", json={"log": "rested instead"})
        client.delete(f"/api/log/{items[1]['id']}")
        before = dump(db_path, ["entries", "activities", "activity_log"])
        res = self.restore(client, z, "merge")
        assert (res["days_added"], res["activities_added"]) == (0, 0) and res["days_kept"] == 30
        after = dump(db_path, ["entries", "activities", "activity_log"])
        assert after["activity_log"][:29] == before["activity_log"] and after["activities"] == before["activities"]

    def test_legacy_dates_without_zeros_are_repaired(self, tmp_path, client, db_path):
        old = str(tmp_path / "old.db")
        legacy_db(old, days=1)
        c = sqlite3.connect(old)
        c.executemany("INSERT INTO entries (date, log, dinner) VALUES (?,?,?)", [
            ("2020-1-5", "loose", "rice"), ("2020-01-05", "strict", None), ("2020-3-1", "alone", None)])
        c.execute("INSERT INTO phases (name, start_date, end_date) VALUES ('Odd', '2020-2-1', '2020-3-1')")
        c.commit()
        c.close()
        raw = open(old, "rb").read()
        logger_app.DB_PATH = old
        logger_app.startup()
        assert not logger_app._PROBLEM["kind"]
        one = client.get("/api/entry/2020-01-05").json
        assert one["log"] == "strict\n\nloose" and one["dinner"] == "rice"
        assert client.get("/api/entry/2020-03-01").json["log"] == "alone"
        assert [p["start_date"] for p in client.get("/api/phases").json if p["name"] == "Odd"] == ["2020-02-01"]
        for url in ("/api/calendar", "/api/patterns?range=all", "/api/review/2020", "/api/rings"):
            assert client.get(url).status_code == 200, url
        # The copy made before the upgrade still holds the old spelling; it must open too.
        name = next(b["name"] for b in logger_app.list_backups() if b["kind"] == "before-upgrade")
        z = open(os.path.join(logger_app.backup_dir(), name), "rb").read()
        logger_app.DB_PATH = db_path
        for data in (z, raw):
            t = upload(client, data, "b.zip").json
            client.post("/api/data/apply", json={"token": t["token"], "mode": "replace"})
            assert client.get("/api/entry/2020-01-05").json["log"] == "strict\n\nloose"

    def test_unreadable_dates_are_set_aside_not_lost(self, tmp_path, client):
        old = str(tmp_path / "old.db")
        legacy_db(old, days=2)
        c = sqlite3.connect(old)
        c.execute("INSERT INTO entries (date, log) VALUES ('sometime', 'keep me')")
        c.commit()
        c.close()
        logger_app.DB_PATH = old
        logger_app.startup()
        assert not logger_app._PROBLEM["kind"] and client.get("/api/calendar").status_code == 200
        assert [r[1] for r in dump(old, ["unreadable_entries"])["unreadable_entries"]] == ["keep me"]
        z = client.get("/api/download/backup").data
        assert upload(client, z, "b.zip").json["contents"]["days"] == 2

    def test_two_journals_in_one_folder_keep_separate_copies(self, tmp_path, client):
        dirs = set()
        for name in ("logger.db", "logger_prod.db"):
            logger_app.DB_PATH = str(tmp_path / name)
            logger_app.init_db()
            log(client, "Reading", ago(0))
            logger_app.auto_backup()
            assert [b["kind"] for b in logger_app.list_backups()] == ["auto"]
            dirs.add(logger_app.backup_dir())
        assert len(dirs) == 2

    def test_a_copy_from_the_future_does_not_push_out_the_others(self, client):
        log(client, "Reading", ago(0))
        os.makedirs(logger_app.backup_dir(), exist_ok=True)
        names = [f"logger-auto-{ago(n)}-120000.zip" for n in [-1, *range(1, 12)]]
        for n in names:
            open(os.path.join(logger_app.backup_dir(), n), "wb").close()
        for _ in range(16):
            logger_app.auto_backup()
        have = [b["name"] for b in logger_app.list_backups()]
        assert len(have) == 13 and set(names) < set(have)

    @pytest.mark.parametrize("error", [sqlite3.OperationalError("database or disk is full"),
                                       sqlite3.OperationalError("database is locked"), OSError(28, "No space left on device")])
    def test_a_full_disk_is_not_reported_as_damage(self, tmp_path, client, monkeypatch, error):
        old = str(tmp_path / "old.db")
        legacy_db(old, days=3)
        before = open(old, "rb").read()
        logger_app.DB_PATH = old
        with monkeypatch.context() as m:
            def full(*a, **k):
                raise error
            m.setattr(logger_app, "write_backup", full)
            logger_app.startup()
            page = client.get("/").data.decode()
            assert "Try again" in page and "Start empty" not in page and "damaged" not in page
            assert client.post("/api/recovery", json={}).status_code == 409
            assert open(old, "rb").read() == before
        assert b"Try again" not in client.get("/").data          # cleared: opens by itself
        assert client.get(f"/api/entry/{ago(0)}").json["log"].startswith("Déjà vu")

    def test_csv_rows_that_would_lose_text_are_reported(self, client):
        r = upload(client, "date,log\n2024-01-01,Went to the shop, then home\n2024-01-02,one\n2024-01-02,two\n".encode(), "d.csv").json
        assert r["rows"] == 1 and r["problem_count"] == 2
        assert "columns" in r["problems"][0] and "more than once" in r["problems"][1]

    def test_own_export_comes_back_in_either_order(self, client, db_path):
        client.put("/api/entry/2024-01-01", json={"log": "x" * 200_000, "gerd": "mild", "alcohol": "0"})
        client.put("/api/entry/2024-01-02", json={"gerd": "only this"})
        log(client, "Reading", "2024-01-01", minutes=20)
        z = zipfile.ZipFile(io.BytesIO(client.get("/api/download/csv").data))
        want = client.get("/api/entry/2024-01-01").json, client.get("/api/entry/2024-01-02").json
        for order in (("activities.csv", "days.csv"), ("days.csv", "activities.csv")):
            client.delete("/api/entry/2024-01-01"), client.delete("/api/entry/2024-01-02")
            for name in order:
                r = upload(client, z.read(name), name).json
                assert r["problem_count"] == 0
                client.post("/api/data/apply", json={"token": r["token"], "mode": "import"})
            got = client.get("/api/entry/2024-01-01").json, client.get("/api/entry/2024-01-02").json
            for a, b in zip(want, got):
                assert {k: v for k, v in a.items() if not k.endswith("_at")} == {k: v for k, v in b.items() if not k.endswith("_at")}
            assert [x["minutes"] for x in client.get("/api/day/2024-01-01").json["log"]] == [20]

    def test_filling_blanks_never_changes_what_is_there(self, client):
        client.put("/api/entry/2024-01-01", json={"log": "mine", "gerd": "hidden", "alcohol": "0"})
        client.put("/api/entry/2024-01-02", json={"gerd": "hidden too"})
        rows = "date,log,dinner,alcohol,gerd,quiet\n2024-01-01,theirs,soup,3,bad,1\n2024-01-02,theirs,,,bad,\n"
        t = upload(client, rows.encode(), "d.csv").json["token"]
        client.post("/api/data/apply", json={"token": t, "mode": "import"})
        a, b = client.get("/api/entry/2024-01-01").json, client.get("/api/entry/2024-01-02").json
        assert (a["log"], a["dinner"], a["alcohol"], a["gerd"], a["quiet"]) == ("mine", "soup", "0", "hidden", 0)
        assert (b["log"], b["gerd"]) == ("theirs", "hidden too")

    def test_review_never_says_grew_when_the_count_fell(self, client):
        y = TODAY.year - 1
        day = lambda yr, n: iso(date(yr, 1, 1) + timedelta(days=n))
        for n in range(300):
            client.put(f"/api/entry/{day(y - 1, n)}", json={"log": "x"})
        for n in range(80):
            client.put(f"/api/entry/{day(y, n)}", json={"log": "x"})
        for n in range(60):
            log(client, "Running", day(y - 1, n))
        for n in range(40):
            log(client, "Running", day(y, n))
        text = " ".join(o["text"] for o in client.get(f"/api/review/{y}").json["observations"])
        assert "grew" not in text and "faded" not in text

    def test_every_view_counts_words_the_same_way(self, client):
        text = "one\ttwo\r\nthree\n\n\nfour   five \u00a0 six"
        client.put(f"/api/entry/{ago(0)}", json={"log": text})
        n = len(text.split())
        assert client.get("/api/rings").json["days"][0][1] == n
        assert client.get("/api/patterns?range=all").json["words"] == n
        assert client.get(f"/api/review/{TODAY.year}").json["words"] == n

    def test_undoing_a_removal_restores_the_same_record(self, client):
        a, b = log(client, "Run", ago(0), minutes=30, note="hills"), log(client, "Reading", ago(0))
        client.put(f"/api/entry/{ago(0)}", json={"log": "written before"})
        client.delete(f"/api/log/{a['id']}")
        client.put(f"/api/activities/{a['activity_id']}", json={"name": "Running"})
        client.put(f"/api/entry/{ago(0)}", json={"log": "written after"})
        client.post("/api/log", json={k: a[k] for k in ("id", "date", "activity_id", "name", "minutes", "start_time", "note")})
        d = client.get(f"/api/day/{ago(0)}").json
        assert [(x["id"], x["name"], x["note"]) for x in d["log"]] == [(a["id"], "Running", "hills"), (b["id"], "Reading", None)]
        assert d["entry"]["log"] == "written after"
        again = client.post("/api/log", json={"id": b["id"], "date": ago(0), "name": "Reading"}).json["item"]
        assert again["id"] not in (a["id"], b["id"])              # an id in use is never taken over
        far = client.post("/api/log", json={"id": 10 ** 15, "date": ago(0), "name": "Reading"}).json["item"]
        assert far["id"] < 100

    def test_a_request_finishes_in_the_journal_it_started_on(self, client, db_path, monkeypatch):
        client.post("/api/demo", json={})
        real = logger_app._entry_values
        def leave_first(d):
            logger_app.end_demo()
            return real(d)
        monkeypatch.setattr(logger_app, "_entry_values", leave_first)
        logger_app.app.config["TESTING"] = False
        client.put(f"/api/entry/{ago(0)}", json={"log": "meant for the demo"}, headers={"X-Logger-Mode": "demo"})
        assert dump(db_path, ["entries"])["entries"] == []


class TestCalendarAndBankFiles:
    ICS = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20240203T180000\r\n"
           "DTEND:20240203T190000\r\nSUMMARY:Choir\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")

    def send(self, client, text, name):
        return client.post("/api/import", data={"file": (io.BytesIO(text.encode()), name)}, content_type="multipart/form-data")

    def day(self, client, ds):
        return client.get(f"/api/events/{ds}").json["events"]

    @pytest.mark.parametrize("name, text", [("a.csv", "a,b\n1,2\n"), ("a.csv", ""), ("a.ics", "hello"), ("a.ics", ""),
                                            ("a.ics", "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"), ("a.pdf", "x")])
    def test_useless_files_are_explained_and_leave_no_trace(self, client, name, text):
        r = self.send(client, text, name)
        assert r.status_code == 400 and len(r.json["error"]) > 20 and "internal" not in r.json["error"]
        assert client.get("/api/import/log").json == []

    def test_same_file_twice_adds_nothing(self, client):
        card = "Date,Description,Amount\n02/03/2024,CAFE,4.50\n02/03/2024,CAFE,4.50\n"
        assert [self.send(client, self.ICS, "Work.ics").json["count"] for _ in range(2)] == [1, 0]
        assert [self.send(client, card, "card.csv").json["count"] for _ in range(2)] == [2, 0]
        assert self.send(client, card + "02/04/2024,BOOKS,12\n", "card.csv").json["count"] == 1
        evs = self.day(client, "2024-02-03")
        assert sorted(e["title"] for e in evs) == ["Cafe", "Cafe", "Choir"]
        assert next(e for e in evs if e["title"] == "Choir")["metadata"]["calendar"] == "Work"

    @pytest.mark.parametrize("sign", [1, -1])
    def test_purchases_are_spending_whichever_sign_the_bank_uses(self, client, sign):
        rows = [("02/03/2024", "CAFE", 4.5), ("02/03/2024", "BOOKS", 20), ("02/03/2024", "GROCER", 31), ("02/03/2024", "BOOKS", -20),
                ("02/03/2024", "AUTOMATIC PAYMENT - THANK YOU", -900)]
        self.send(client, "Transaction Date,Description,Amount\n" + "".join(f"{d},{t},{a * sign}\n" for d, t, a in rows), "card.csv")
        assert sorted(e["metadata"]["amount"] for e in self.day(client, "2024-02-03")) == [-20, 4.5, 20, 31]


class TestDemoIsolation:
    def test_demo_never_touches_the_journal(self, client, db_path):
        client.put(f"/api/entry/{ago(0)}", json={"log": "mine"})
        before = open(db_path, "rb").read()
        client.post("/api/demo")
        h = {"X-Logger-Mode": "demo"}
        assert client.get("/api/activities").json
        client.put(f"/api/entry/{ago(0)}", json={"log": "demo edit"}, headers=h)
        log(client, "Demo thing", ago(0))
        client.put("/api/settings", json={"theme": "dark"}, headers=h)
        assert upload(client, b"date,activity\n2024-01-01,x\n", "a.csv").status_code == 409
        assert client.post("/api/backups").status_code == 409
        client.delete("/api/demo")
        assert open(db_path, "rb").read() == before
        assert client.get(f"/api/entry/{ago(0)}").json["log"] == "mine"

    def test_late_autosave_from_the_other_journal_is_refused(self, client):
        client.post("/api/demo")
        client.delete("/api/demo")
        r = client.put(f"/api/entry/{ago(0)}", json={"log": "demo"}, headers={"X-Logger-Mode": "demo"})
        assert r.status_code == 409 and client.get(f"/api/entry/{ago(0)}").json is None

    def test_demo_is_deterministic_and_current(self):
        a = demo.generate(TODAY)
        assert a == demo.generate(TODAY)
        assert a["days"][-1]["date"] == TODAY and len(a["days"]) > 1200

    def test_demo_always_has_an_open_today(self):
        """Whether today was skipped or quiet used to depend on the date the demo was opened."""
        for end in (date(2026, 12, 1) + timedelta(days=i) for i in range(60)):
            last = demo.generate(end)["days"][-1]
            assert last["date"] == end and not last["quiet"], end


class TestGuards:
    def test_foreign_host_and_origin_are_refused(self, client):
        assert client.get("/api/entries", headers={"Host": "evil.example"}).status_code == 403
        assert client.post("/api/log", json={}, headers={"Origin": "https://evil.example"}).status_code == 403

    def test_desktop_token(self, client):
        logger_app.app.config["TOKEN"] = "s3cret"
        assert client.get("/").status_code == 403
        assert client.get("/api/phases").status_code == 403
        assert client.get("/?k=s3cret").status_code == 200
        assert client.get("/api/phases").status_code == 200       # cookie now set

    def test_page_may_only_reach_the_network_after_opting_in(self, client):
        assert "openstreetmap" not in client.get("/").headers["Content-Security-Policy"]
        client.put("/api/settings", json={"map_online": True})
        assert "tile.openstreetmap.org" in client.get("/").headers["Content-Security-Policy"]


class TestScale:
    def test_fifty_thousand_activity_entries_stay_quick(self, client, db_path):
        """15 years, 50,000+ logged activities, a journal entry on every day."""
        import random, time
        rng = random.Random(1)
        c = logger_app._connect(db_path)
        ids = [c.execute("INSERT INTO activities (name, category_id) VALUES (?,?)", (f"Activity {i}", i % 8 + 1)).lastrowid for i in range(120)]
        days = [ago(i) for i in range(15 * 365)]
        c.executemany("INSERT INTO entries (date, log) VALUES (?,?)", [(d, " ".join(rng.choices(["river", "slowly", "machine", "lantern", "of", "the", "copper"], k=70))) for d in days])
        rows = [(d, rng.choice(ids), rng.choice([None, 30, 60])) for d in days for _ in range(10)]
        c.executemany("INSERT INTO activity_log (date, activity_id, minutes) VALUES (?,?,?)", rows)
        c.commit(); c.close()
        assert len(rows) >= 50000
        slow = {}
        for url in ("/api/patterns?range=all", "/api/patterns?range=90d", "/api/rings", f"/api/review/{TODAY.year - 1}",
                    f"/api/activities/{ids[0]}/history", f"/api/suggestions?date={ago(0)}", "/api/activities",
                    "/api/entries?q=lantern&order=desc&limit=100", "/api/entries/summary?q=lantern",
                    f"/api/entries/bulk?from={ago(365)}&to={ago(0)}", "/api/calendar"):
            t = time.perf_counter()
            assert client.get(url).status_code == 200
            slow[url] = round(time.perf_counter() - t, 3)
        print(json.dumps(slow, indent=1))
        assert max(slow.values()) < 2.5, slow
