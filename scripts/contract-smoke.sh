#!/usr/bin/env sh
set -eu
exec python3 "$(dirname "$0")/contract-smoke.py" --base "${BASE_URL:-http://127.0.0.1:8000}" "$@"
