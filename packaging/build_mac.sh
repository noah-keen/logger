#!/bin/bash
# Build Logger.app and a .dmg that run on Apple Silicon and Intel Macs.
#
#   bash packaging/build_mac.sh
#
# Needs a universal2 Python from python.org (Homebrew's covers one processor
# only; the build then does too).  PYTHON=/path/to/python3 picks another one.
#
# Signing is optional.  With a Developer ID certificate in the keychain:
#   SIGN_ID="Developer ID Application: Name (TEAMID)" \
#   NOTARY_PROFILE=name-saved-with-notarytool bash packaging/build_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-python3}
VENV=build/venv

"$PYTHON" -m venv "$VENV"
"$VENV/bin/pip" install -q --disable-pip-version-check -r packaging/requirements.txt

if lipo -archs "$("$VENV/bin/python" -c 'import sys; print(sys.executable)')" | grep -q x86_64.*arm64; then
  export LOGGER_ARCH=universal2
  # Its wheels cover one processor each, so compile this one for both.
  ARCHFLAGS="-arch arm64 -arch x86_64" "$VENV/bin/pip" install -q --disable-pip-version-check \
    --force-reinstall --no-deps --no-cache-dir --no-binary MarkupSafe "$(grep MarkupSafe packaging/requirements.txt)"
fi

rm -rf build/pyi dist/Logger dist/Logger.app
"$VENV/bin/pyinstaller" --noconfirm --log-level WARN --workpath build/pyi --distpath dist packaging/logger.spec
rm -rf dist/Logger                       # the same files as inside the .app

APP=dist/Logger.app
VERSION=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$APP/Contents/Info.plist")
ARCH=$(lipo -archs "$APP/Contents/MacOS/Logger" | tr ' ' '-')
[ "$ARCH" = x86_64-arm64 ] && ARCH=universal

if [ -n "${SIGN_ID:-}" ]; then
  codesign --force --deep --options runtime --timestamp --entitlements packaging/entitlements.plist --sign "$SIGN_ID" "$APP"
fi
codesign --verify --deep --strict "$APP"

# Nothing private may ship: no databases, no paths from this computer.
if find "$APP" dist -name '*.db' -o -name '*.sqlite*' | grep -q .; then echo "A database is in the build" >&2; exit 1; fi

DMG="dist/Logger-$VERSION-macOS-$ARCH.dmg"
STAGE=$(mktemp -d)
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -quiet -volname "Logger $VERSION" -srcfolder "$STAGE" -format UDZO -fs HFS+ "$DMG"
rm -rf "$STAGE"

if [ -n "${SIGN_ID:-}" ]; then codesign --timestamp --sign "$SIGN_ID" "$DMG"; fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
(cd dist && shasum -a 256 "$(basename "$DMG")" | tee "$(basename "$DMG").sha256")
