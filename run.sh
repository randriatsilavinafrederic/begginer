#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
VENV_DIR=".venv"

if [ ! -x "$VENV_DIR/bin/python" ]; then
    "$PYTHON" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install -r requirements.txt
if [ "${1:-}" = "--build-only" ]; then
    exec "$VENV_DIR/bin/pyinstaller" --noconfirm --clean --windowed \
        --name AfreeSmart --collect-all uiautomator2 \
        --add-data "afree_smart.py:." afree_smart_gui.py
fi
exec "$VENV_DIR/bin/python" afree_smart_gui.py
