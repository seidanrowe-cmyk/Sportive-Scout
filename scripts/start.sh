#!/bin/bash
# Sets up Sportive Scout the first time, then opens it in the web browser.
# Everything stays in this folder (in .venv). Nothing is installed system-wide.
# Set SPORTIVE_SCOUT_SETUP_ONLY=1 to set up and stop without opening the app.

cd "$(dirname "$0")/.." || exit 1

finish() {
  # Keep the window open so a message can be read before it closes.
  if [ -z "$SPORTIVE_SCOUT_SETUP_ONLY" ] && [ -t 0 ]; then
    echo
    read -r -p "Press Enter to close this window." _
  fi
  exit "$1"
}

fail() {
  echo
  echo "Sportive Scout couldn't start: $1"
  echo "See COACH_GUIDE.md (the 'If something goes wrong' part)."
  finish 1
}

python_ok() {
  "$1" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' >/dev/null 2>&1
}

echo "Sportive Scout"
echo "=============="

PY=""
for candidate in python3.13 python3.12 python3.14 python3.11 python3.10 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && python_ok "$candidate"; then
    PY="$candidate"
    break
  fi
done
[ -n "$PY" ] || fail "Python 3.10 to 3.14 isn't installed. Get it free from https://www.python.org/downloads/ and then double-click this file again."

VENV_PY=".venv/bin/python"
if [ ! -x "$VENV_PY" ] || ! python_ok "$VENV_PY"; then
  echo "First-time setup: making a private Python space in this folder..."
  rm -rf .venv
  "$PY" -m venv .venv || fail "Python couldn't make its private space (.venv)."
fi

STAMP=".venv/requirements.installed"
if ! cmp -s requirements.txt "$STAMP"; then
  echo "Installing what the app needs. The first time takes a few minutes and needs internet..."
  "$VENV_PY" -m pip install --upgrade pip --quiet --disable-pip-version-check \
    || fail "pip couldn't update. Check the internet connection and try again."
  "$VENV_PY" -m pip install -r requirements.txt --quiet --disable-pip-version-check \
    || fail "Installing the app's parts didn't finish. Check the internet connection and try again."
  cp requirements.txt "$STAMP"
fi

if [ -n "$SPORTIVE_SCOUT_SETUP_ONLY" ]; then
  "$VENV_PY" -c "import streamlit, onnxruntime, cv2, anthropic; print('Setup check passed.')" \
    || fail "The app's parts didn't load."
  finish 0
fi

echo
echo "Opening Sportive Scout in your web browser."
echo "Keep this window open while you use the app. Close it (or press Ctrl+C) to stop."
echo
"$VENV_PY" -m streamlit run app.py
finish $?
