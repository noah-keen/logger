# Logger 🗒️

A local personal daily log app — your Google Sheets log as a proper web app,
running entirely on your MacBook Air at **http://localhost:8080**.

---

## First-time setup

### 1. Clone the repo
```bash
git clone https://github.com/YOUR_USERNAME/logger.git
cd logger
```

### 2. Install dependencies
```bash
bash setup.sh
```

### 3. Import your historical data (one-time)
```bash
python3 migrate.py /path/to/Log.xlsx
```
The migration is **idempotent** — safe to run again if needed.

### 4. Build the Mac launcher (one-time)
```bash
bash build_app.sh
```
Then drag **Logger.app** to your Desktop or Applications folder.

---

## Daily use

**Double-click Logger.app** — starts the server and opens the browser automatically.

Or from the terminal:
```bash
python3 app.py
```

Prod (your real data) runs at http://localhost:8080 on `logger_prod.db`;
the test server runs at http://localhost:8081 on `logger.db`.  Both start
automatically via launchd.

```bash
launchctl kickstart -k gui/$UID/com.noahkeen.logger       # restart prod
launchctl kickstart -k gui/$UID/com.noahkeen.logger.test  # restart test
```

---

## Working on it with Claude Code

```bash
cd logger && claude
```

All code lives in three files:
- `app.py` — Flask backend & API routes
- `templates/index.html` — full frontend (HTML/CSS/JS)
- `migrate.py` — Excel → SQLite importer

---

## Features

| Feature | Detail |
|---------|--------|
| 📝 Daily log | Long-form journal entry per day |
| 🍳 Food tracking | Breakfast / Lunch / Dinner fields |
| 📊 Stats | Alcohol, Weight, Calories |
| 💕 Sex | One-tap toggle |
| 🏃 Activity | Workout / Steps free-text |
| 😊 Wellness | Good / Meh / Bad toggle |
| 💊 Gerd | Free-text notes |
| 🔍 Search | Full-text search across all fields |
| ⬅️ Navigation | Prev/next between filled entries |
| 📅 Date picker | Jump to any date |

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `⌘ S` / `Ctrl S` | Save entry |
| `←` `→` | Navigate to previous / next entry |

---

## Data

All data lives in **`logger.db`** (SQLite, gitignored — stays local).  
Back it up like any other file.  
Server logs go to `~/Library/Logs/logger.log` when launched via Logger.app.
