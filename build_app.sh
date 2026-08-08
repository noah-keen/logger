#!/bin/bash
# Builds Logger.app in the current directory.
# Run once after cloning: bash build_app.sh

set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP="$SCRIPT_DIR/Logger.app"

echo "Building Logger.app..."

# Compile the AppleScript into an app bundle
osacompile -o "$APP" "$SCRIPT_DIR/Logger.applescript"

# Give it a nicer icon by borrowing the Script Editor icon (optional, harmless if missing)
ICON_SRC="/System/Library/CoreServices/Script Editor.app/Contents/Resources/AppIcon.icns"
if [ -f "$ICON_SRC" ]; then
  cp "$ICON_SRC" "$APP/Contents/Resources/droplet.icns"
fi

echo "✓  Logger.app created at:"
echo "   $APP"
echo ""
echo "Drag Logger.app to your Desktop or Applications folder."
echo "Double-click to start Logger and open http://localhost:8080"
