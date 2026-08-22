#!/bin/zsh
set -euo pipefail

SCRIPT_PATH="$0"
if [[ "$SCRIPT_PATH" != /* ]]; then
  SCRIPT_PATH="$PWD/$SCRIPT_PATH"
fi

ROOT_DIR="$(cd -P -- "$(dirname -- "$SCRIPT_PATH")" && pwd -P)"
APP_DIR="$ROOT_DIR/SMS2Desktop.app"
CONTENTS_DIR="$APP_DIR/Contents"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
APP_BINARY="$CONTENTS_DIR/MacOS/SMS2Desktop"
ARM_BINARY="$(mktemp /tmp/sms2desktop-arm64.XXXXXX)"
X86_BINARY="$(mktemp /tmp/sms2desktop-x86_64.XXXXXX)"

cleanup() {
  rm -f -- "$ARM_BINARY" "$X86_BINARY"
}
trap cleanup EXIT

mkdir -p -- "$RESOURCES_DIR" "$(dirname -- "$APP_BINARY")"
cp -- "$ROOT_DIR/sms2desktop.py" "$RESOURCES_DIR/sms2desktop.py"
cp -- "$ROOT_DIR/config.json" "$RESOURCES_DIR/config.json"

xcrun clang \
  -arch arm64 \
  -mmacosx-version-min=13.0 \
  -Os -Wall -Wextra -Werror \
  "$ROOT_DIR/app_launcher.c" \
  -o "$ARM_BINARY"

xcrun clang \
  -arch x86_64 \
  -mmacosx-version-min=13.0 \
  -Os -Wall -Wextra -Werror \
  "$ROOT_DIR/app_launcher.c" \
  -o "$X86_BINARY"

xcrun lipo -create "$ARM_BINARY" "$X86_BINARY" -output "$APP_BINARY"
chmod 755 "$APP_BINARY"

codesign \
  --force \
  --deep \
  --sign - \
  --identifier com.sms2desktop.receiver \
  "$APP_DIR"

codesign --verify --deep --strict --verbose=2 "$APP_DIR"
echo "[SMS2Desktop] 已生成可独立运行的 $APP_DIR"
