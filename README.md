# Logger

A page for every day. Say what you did, write as much or as little as you like, and let the years add up.

Logger is a free desktop app for macOS and Windows. It works offline, has no account, and keeps your journal in one file on your own computer.

![Today's page, with a quick entry being typed](docs/screenshots/today.png)

## Why

Most time trackers want timers and most journals want essays. Logger asks for neither. Type `reading 45m` or just `reading`, press Enter, and the day has a record. After a few months it can answer questions you couldn't: when you last saw a friend, how often you really ran last year, what filled your days before you moved.

Logger never guesses. A day you didn't record is shown as unknown, not as a day you did nothing, and it is left out of every average. If nothing in particular happened, you can say so and mark it as a quiet day.

## What it does

- **Log a day in seconds.** Start typing to find anything you have logged before, or press one of the suggestions. Add a duration, a time or a note if you want to: `cello 40m at 7pm - new piece`.
- **Write, if you feel like it.** Each day has a journal box, and you can turn on meals, drinks, weight, workouts and more in Settings.
- **Look back.** Scroll the timeline, or open a month or a year. The search box takes words, activities, or dates such as `last tuesday`, `mar 5 2023` and `june 2024`.
- **See patterns.** What fills your days, how it changes, and which weekdays things belong to. Choose any bar to read the days behind it. Every activity has its own page with its first day, longest run and longest time away.
- **Rings.** Your years drawn like the rings of a tree, with a written review of each one. Save it as an image, and choose what appears on it.
- **Phases and a map.** Name the chapters of your life, and mark where you have lived.
- **Bring things in.** Calendar files (.ics), bank or card statements (.csv), and your own spreadsheets.

| | |
|---|---|
| ![A month at a glance](docs/screenshots/month.png) | ![Patterns over the last 90 days](docs/screenshots/patterns.png) |
| ![Five years drawn as tree rings](docs/screenshots/rings.png) | Everyone in these pictures is invented. Choose **Look around a sample journal** in the app to explore the same five years. It is kept apart from your own journal and disappears when you leave it. |

## Install

Download the file for your computer from the [latest release](https://github.com/noah-keen/logger/releases/latest).

### macOS 13 or later, Apple silicon or Intel

1. Open `Logger-1.0.0-macOS-universal.dmg` and drag Logger to Applications.
2. Open Logger. This build isn't notarized by Apple, so macOS will refuse the first time. Go to **System Settings › Privacy & Security**, scroll down, and choose **Open Anyway**. You only do this once.

### Windows 10 or 11, 64-bit

1. Run `Logger-1.0.0-Windows-x64-Setup.exe`. It installs for your user only and doesn't need an administrator.
2. The installer isn't signed, so SmartScreen may warn you. Choose **More info**, then **Run anyway**.

Prefer not to install? Unzip the portable version and run `Logger.exe`. Logger uses the WebView2 runtime that comes with Windows 11 and current Windows 10. If it is missing, Logger tells you where to get it.

## Your data

| | Where the journal lives |
|---|---|
| macOS | `~/Library/Application Support/Logger/logger.db` |
| Windows | `%APPDATA%\Logger\logger.db` |

- **Private.** Logger has no telemetry and makes no network requests unless you turn on street maps in Settings. Then it asks OpenStreetMap for the area you look at and the addresses you search for, and nothing else.
- **Not encrypted.** Anyone who can use your account on the computer can read the file. Turn on FileVault or BitLocker if that matters to you.
- **Yours.** The journal is an ordinary SQLite file. **Settings › Export** writes everything as CSV files that open in any spreadsheet.
- **Upgrading or removing** the app leaves the journal alone. To erase it, delete the folder above.

### Backups

Logger makes a copy each day you use it and keeps the last 14 in a `Backups` folder beside the journal. It also makes one before every restore, import or upgrade. Those are on the same disk, so use **Settings › Save a backup** now and then and put the file somewhere else.

To go back, choose **Settings › Restore or import** and pick a backup. You see what is in it before anything changes, and you choose between adding only the days you are missing and replacing the whole journal.

If the journal file is ever damaged, Logger says so when it starts and offers your copies. The damaged file is set aside, not deleted.

## Building it yourself

You need Python 3.12 or later, and Node for one set of tests.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest
python desktop.py                # the app, in a window
python app.py --port 8080        # or in a browser, using ./logger.db
bash tests/run_tests.sh
```

`LOGGER_DATA_DIR` (for `desktop.py`) and `LOGGER_DB` (for `app.py`) point Logger at another folder or file. Use one of them while developing, so you never test on your own journal.

Release builds use the exact versions in `packaging/requirements.txt`:

```bash
bash packaging/build_mac.sh                                             # .dmg; needs a universal Python from python.org
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1    # .zip and installer; needs Inno Setup 6
```

The **Build apps** workflow does both on GitHub's own macOS and Windows machines. It starts when a `release/` branch is pushed, or from the Actions tab once it is on the default branch. It runs the tests, builds, installs the result, drives it through a self-test, and attaches the files to the run. It publishes nothing.

### How it is put together

One Flask file, one HTML page and SQLite, shown in the system's own web view.

| | |
|---|---|
| `app.py` | Storage, migrations, statistics, search, backup and restore |
| `templates/index.html` | The whole interface: markup, styles and scripts, no build step |
| `desktop.py` | The window: data folder, single instance, saving files, closing safely |
| `demo.py` | The sample journal, generated the same way each time |
| `integrations/` | Calendar and bank file readers |
| `packaging/` | Icon, build scripts, installer, licenses |

A few decisions worth knowing:

- **The system web view, not Electron.** It keeps the Mac download near 27 MB for both kinds of processor, and leaves the web engine to be updated by the system.
- **Local only, and locked.** The page is served on a random port of the loopback address, and each launch makes a secret that every request must carry, so other programs and websites can't read the journal through it.
- **Counting is explicit.** Every statistic uses recorded days as its base, and says so. The tests recount them all by a slower, separate method.
- **Migrations are transactions.** An upgrade makes a verified backup first, and then happens completely or not at all.

[AGENTS.md](AGENTS.md) covers the data model and conventions in more depth.

## Credits and license

Lora, Raleway and Great Vibes are under the SIL Open Font License. Leaflet is under BSD 2-Clause. The offline map and town list come from Natural Earth, in the public domain. The full list is in [THIRD-PARTY.txt](static/licenses/THIRD-PARTY.txt) and in the app under **Settings › Fonts, maps and licenses**.

Logger itself is under the [MIT License](LICENSE).
