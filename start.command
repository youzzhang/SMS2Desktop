#!/bin/zsh
set -euo pipefail

SCRIPT_PATH="$0"
if [[ "$SCRIPT_PATH" != /* ]]; then
  case "$SCRIPT_PATH" in
    Users/*|private/*|Volumes/*)
      SCRIPT_PATH="/$SCRIPT_PATH"
      ;;
    *)
      SCRIPT_PATH="$PWD/$SCRIPT_PATH"
      ;;
  esac
fi

ROOT_DIR="$(cd -P -- "$(dirname -- "$SCRIPT_PATH")" && pwd -P)"
exec "$ROOT_DIR/SMS2Desktop.app/Contents/MacOS/SMS2Desktop" --foreground "$@"
