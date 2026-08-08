#!/bin/bash
# Logger — first-time setup
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "🗒️  Logger — Setup"
echo "────────────────────"

# Check Python 3
if ! command -v python3 &>/dev/null; then
  echo "❌  Python 3 not found. Install it from https://python.org"
  exit 1
fi

# Install dependencies
echo "→ Installing dependencies..."
pip3 install flask openpyxl --quiet

# Install pre-push hook so tests run automatically before every git push
echo "→ Installing pre-push test hook..."
chmod +x "$SCRIPT_DIR/.git/hooks/pre-push"

echo ""
echo "✓ Setup complete!"
echo ""
echo "To import your historical data:"
echo "  python3 migrate.py /path/to/Log.xlsx"
echo ""
echo "To start Logger:"
echo "  python3 app.py"
echo "  then open http://localhost:8080"
echo ""
