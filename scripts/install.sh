#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
prefix="${FOOTY_PREFIX:-$HOME/.local}"
FOOTY_INSTALL=1 ./scripts/build.sh "$prefix"
setup=(/usr/bin/python3 scripts/setup-user.py --prefix "$prefix")
if [ -f .env ]; then setup+=(--credentials "$PWD/.env"); fi
"${setup[@]}" "$@"
