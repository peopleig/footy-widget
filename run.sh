#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
# Ubuntu's interpreter sees apt-installed PyGObject; a pyenv/uv Python may not.
exec /usr/bin/python3 -m footy_widget "$@"
