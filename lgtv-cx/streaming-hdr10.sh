#!/usr/bin/env bash
# Profil obrazu "streaming-hdr10" na LG OLED CX
cd "$(dirname "$0")" || exit 1
if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PY="python3"
else
    echo "Nie znalazlem Pythona. Zainstaluj go albo utworz .venv (patrz README)."
    read -r -p "Enter zamyka..." _
    exit 1
fi
"$PY" tv.py preset streaming-hdr10 "$@"
status=$?
if [ $status -ne 0 ]; then read -r -p "Blad. Enter zamyka..." _; fi
exit $status
