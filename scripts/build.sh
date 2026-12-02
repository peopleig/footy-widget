#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
build_dir="${FOOTY_BUILD_DIR:-$PWD/.runtime/build}"
if command -v meson >/dev/null && command -v ninja >/dev/null && command -v glib-compile-resources >/dev/null; then
    meson_cmd=(meson)
else
    export PYTHONPATH="$PWD/.runtime/build-tools${PYTHONPATH:+:$PYTHONPATH}"
    export PATH="$PWD/.runtime/build-tools/bin:$PWD/.runtime/build-deps/usr/bin:$PATH"
    meson_cmd=(/usr/bin/python3 -m mesonbuild.mesonmain)
fi
prefix="${1:-${HOME}/.local}"
if [ -f "$build_dir/meson-private/coredata.dat" ]; then
    "${meson_cmd[@]}" setup --reconfigure "$build_dir" --prefix="$prefix"
else
    "${meson_cmd[@]}" setup "$build_dir" --prefix="$prefix"
fi
"${meson_cmd[@]}" compile -C "$build_dir"
if [ "${FOOTY_INSTALL:-0}" = 1 ]; then
    "${meson_cmd[@]}" install -C "$build_dir"
fi
