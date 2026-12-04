#!/bin/bash
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

if [ ! -f ".venv/.ready" ]; then
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
  touch .venv/.ready
fi

exec .venv/bin/python app.py
