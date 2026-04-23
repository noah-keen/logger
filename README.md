# Logger 🗒️

A local personal daily log app — your Google Sheets log as a proper web app,
running entirely on your MacBook Air.

## Quick start

### 1. Install dependencies
```bash
cd logger
pip3 install flask openpyxl
```

### 2. Import your historical data (one-time)
```bash
python migrate.py /path/to/Log.xlsx
```

The migration is **idempotent** — running it again won't duplicate anything.
It handles all sheet formats from 2000–2026 automatically.

### 3. Run the app
```bash
python app.py
```

### 4. Open in your browser
```
http://localhost:8080
```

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
| `←` `→` | Navigate to previous/next entry |

## Data

All data lives in **`logger.db`** (SQLite, in the same folder as `app.py`).
No cloud, no internet required. Back it up like any other file.

## Autostart on Mac (optional)

To have Logger start automatically when you log in, create a Launch Agent:

```bash
cat > ~/Library/LaunchAgents/com.logger.app.plist << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>         <string>com.logger.app</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>/FULL/PATH/TO/logger/app.py</string>
  </array>
  <key>RunAtLoad</key>     <true/>
  <key>KeepAlive</key>     <true/>
</dict>
</plist>
EOF

launchctl load ~/Library/LaunchAgents/com.logger.app.plist
```

Replace `/FULL/PATH/TO/logger/` with the actual path.
Then Logger will always be available at http://localhost:5000.
