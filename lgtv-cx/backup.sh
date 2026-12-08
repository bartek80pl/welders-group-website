#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; else PY="python3"; fi
"$PY" tv.py backup "$@"
read -r -p "Enter zamyka..." _
