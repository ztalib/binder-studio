#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ ! -x .venv/bin/python ]]; then
  setup_python=""
  for candidate in python3.11 python3.12; do
    if command -v "$candidate" >/dev/null 2>&1; then
      setup_python="$candidate"
      break
    fi
  done
  if [[ -z "$setup_python" ]]; then
    echo "Install Python 3.11 or 3.12, then run ./run.sh setup again." >&2
    exit 1
  fi
  "$setup_python" -m venv .venv
fi
.venv/bin/python -c 'import sys; assert sys.version_info[:2] in ((3,11),(3,12)), "Use a Python 3.11 or 3.12 virtual environment."'
echo "Installing live tools into this checkout's .venv…"
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[demo,live,science,control]' torch
.venv/bin/python scripts/setup_mpnn.py
.venv/bin/python - <<'PY'
from binder_studio.readiness import installation_checks
missing = [c['name'] for c in installation_checks() if not c['ready']]
if missing:
    raise SystemExit('Still missing: ' + ', '.join(missing))
print('Local installation ready. Start with ./run.sh new, then configure your provider keys in Settings.')
print('If the app is already open, select Recheck installation. No campaign or provider job was started.')
PY
