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

if [[ -x /opt/homebrew/bin/python3 ]]; then
  PYTHON_BIN=/opt/homebrew/bin/python3
elif [[ -x /usr/local/bin/python3 ]]; then
  PYTHON_BIN=/usr/local/bin/python3
elif command -v brew >/dev/null 2>&1; then
  echo "[SMS2Desktop] 未找到 Python 3，尝试通过 Homebrew 安装。"
  brew install python
  PYTHON_BIN="$(command -v python3)"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  echo "[SMS2Desktop] 未找到 Python 3 或 Homebrew。"
  echo "请先安装 Python 3 或 Homebrew。"
  exit 1
fi

exec "$PYTHON_BIN" "$ROOT_DIR/install.py"
