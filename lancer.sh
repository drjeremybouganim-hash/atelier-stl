#!/bin/sh
# macOS / Linux : ./lancer.sh
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
# moteur de rayons rapide, facultatif : ignoré s'il n'existe pas pour cette machine
.venv/bin/pip install -q embreex 2>/dev/null || true
(sleep 2; command -v open >/dev/null && open http://localhost:8765 || true) &
.venv/bin/python -m uvicorn server:app --app-dir app --port 8765
