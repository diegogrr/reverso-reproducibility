#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec "${PYTHON:-python}" -I -B -X utf8 reproduce.py "$@"
