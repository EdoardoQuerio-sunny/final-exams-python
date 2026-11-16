#!/bin/sh
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test_root=$(CDPATH= cd -- "$script_dir/.." && pwd)
app_root=$(CDPATH= cd -- "$test_root/../app" && pwd)
artifacts="$test_root/artifacts/.verification-artifacts"
mkdir -p "$artifacts"
export PIP_CACHE_DIR="$test_root/artifacts/pip-cache"
test_python="$test_root/.venv-linux/bin/python"
"$test_python" -m build "$app_root" --outdir "$artifacts" > "$test_root/artifacts/linux-build.log" 2>&1
python3 -m venv "$test_root/.venv-release"
release_python="$test_root/.venv-release/bin/python"
"$release_python" -m pip install --force-reinstall "$artifacts/fad_downloader-0.3.0-py3-none-any.whl" > "$test_root/artifacts/linux-release-install.log" 2>&1
"$release_python" -m pip check
"$release_python" -B "$script_dir/smoke_release.py"
"$release_python" -m pip freeze --exclude fad-downloader > "$test_root/requirements-linux-tested.txt"
"$test_root/.venv-linux/bin/pip-audit" -r "$test_root/requirements-linux-tested.txt" --cache-dir "$test_root/artifacts/audit-cache"
