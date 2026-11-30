#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ -x .venv/bin/python ]]; then
  studio_python=.venv/bin/python
else
  studio_python="${PYTHON:-python3}"
fi
exec "$studio_python" -m binder_studio.launch "$@"
