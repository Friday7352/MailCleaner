#!/usr/bin/env bash
# Builds dist/Mail Cleaner Setup <version>.exe with NSIS (makensis). Run from anywhere.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
rm -rf build dist
mkdir -p build/app dist
cp -r mailcleaner pyproject.toml README.md requirements.txt build/app/
find build/app -name "__pycache__" -type d -prune -exec rm -rf {} +
python3 -c "import sys; sys.path.insert(0, '.'); from mailcleaner.icons import write_ico; write_ico('installer/icon.ico')"
makensis -V2 -WX installer/MailCleaner.nsi
ls -la dist
