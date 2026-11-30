#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ "${1:-}" == "setup" ]]; then
  if [[ $# -ne 1 ]]; then
    echo "Usage: ./run.sh setup" >&2
    exit 2
  fi
  exec bash scripts/setup_live.sh
fi
if [[ -x .venv/bin/python ]]; then
  studio_python=.venv/bin/python
else
  studio_python="${PYTHON:-python3}"
fi
exec "$studio_python" -m binder_studio.launch "$@"
