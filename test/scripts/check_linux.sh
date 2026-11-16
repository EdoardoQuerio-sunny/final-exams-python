#!/bin/sh
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test_root=$(CDPATH= cd -- "$script_dir/.." && pwd)
app_root=$(CDPATH= cd -- "$test_root/../app" && pwd)
mkdir -p "$test_root/artifacts"
export PIP_CACHE_DIR="$test_root/artifacts/pip-cache"
python3 -m venv "$test_root/.venv-linux"
"$test_root/.venv-linux/bin/python" -m pip install -e "$app_root[dev]" setuptools wheel > "$test_root/artifacts/linux-install.log" 2>&1
cd "$test_root/.."
xvfb-run -a "$test_root/.venv-linux/bin/python" -B -m pytest -q -o "cache_dir=$test_root/artifacts/cache/linux" "$test_root/tests"
