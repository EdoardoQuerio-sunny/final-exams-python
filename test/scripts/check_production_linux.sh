#!/bin/bash
# Test sintetici: mount temporaneo POSIX sotto il progetto; nessun accesso FAD.
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test_root=$(CDPATH= cd -- "$script_dir/.." && pwd)
project_app=$(CDPATH= cd -- "$test_root/../app" && pwd)
artifact_root="$test_root/artifacts"
packages="$artifact_root/.verification-artifacts"
mkdir -p "$packages"
cd "$artifact_root"
if [[ ${1:-} == --worker ]]; then
    work=$2
    # xvfb-run/xauth require a temporary path without spaces on this installation.
    export PYTHONDONTWRITEBYTECODE=1 TMPDIR="$(basename "$work")" PIP_CACHE_DIR="$work/pip-cache"
    export XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data" XDG_STATE_HOME="$work/state" FAD_DATABASE_DIR="$work/database"
    test_python="${FAD_TEST_PYTHON:-$test_root/.venv-linux/bin/python}"
    if [[ ! -x "$test_python" ]]; then test_python="$HOME/fad-v001-venv/bin/python"; fi
    "$test_python" -B --version
    xvfb-run -a "$test_python" -B -c 'import tkinter as tk; root=tk.Tk(); root.destroy(); print("GUI preflight OK")'
    xvfb-run -a "$test_python" -B -m pytest -q -rs -o "cache_dir=$work/pytest-cache" "--basetemp=$work/tests" "$test_root/tests"
    python3 -m venv "$work/release"
    release_python="$work/release/bin/python"
    if [[ -f "$packages/requirements-production-linux.lock" ]]; then
        "$release_python" -m pip install --no-index --require-hashes --find-links "$packages/wheelhouse-linux" -r "$packages/requirements-production-linux.lock"
        "$release_python" -m pip install --no-index --no-deps "$work/fad_downloader-0.3.0-py3-none-any.whl"
    else
        "$release_python" -m pip install --disable-pip-version-check "$work/fad_downloader-0.3.0-py3-none-any.whl"
    fi
    "$release_python" -B -m pip check
    "$work/release/bin/fad-downloader" --version
    "$release_python" -B "$script_dir/smoke_release.py"
    "$release_python" -m pip freeze > "$packages/production-linux-packages.txt"
    "$release_python" -m pip install --disable-pip-version-check pytest pypdf
    "$release_python" -B -c 'import fad_downloader; from pathlib import Path; import sys; assert Path(fad_downloader.__file__).is_relative_to(Path(sys.prefix)); print("Installed wheel import OK")'
    xvfb-run -a "$release_python" -B -m pytest -q -rs -o "cache_dir=$work/pytest-cache" "--basetemp=$work/release-tests" "$test_root/tests"
    xvfb-run -a "$release_python" -B "$script_dir/stress_acceptance.py" "$work/stress"
    if [[ ${3:-} == --compat ]]; then
        "$release_python" -m pip install --disable-pip-version-check uv
        export UV_PYTHON_INSTALL_DIR="$work/pythons" UV_PYTHON_BIN_DIR="$work/python-bin" UV_CACHE_DIR="$work/uv-cache"
        uv="$work/release/bin/uv"
        "$uv" python install --help > "$work/uv-python-help.txt"
        grep -q -- '--install-dir' "$work/uv-python-help.txt"
        "$uv" python install --install-dir "$work/pythons" 3.11 3.12
        for python_version in 3.11 3.12; do
            "$uv" venv --python "$python_version" --seed "$work/python-$python_version"
            compatibility_python="$work/python-$python_version/bin/python"
            "$compatibility_python" -m pip install --disable-pip-version-check "$work/fad_downloader-0.3.0-py3-none-any.whl" pytest pypdf
            "$compatibility_python" -B --version
            "$compatibility_python" -m pip check
            xvfb-run -a "$compatibility_python" -B -m pytest -q -rs -o "cache_dir=$work/pytest-cache" "--basetemp=$work/tests-$python_version" "$test_root/tests"
            "$compatibility_python" -m pip freeze > "$packages/production-python-$python_version-packages.txt"
        done
    fi
    exit
fi
if [[ $EUID != 0 || ${1:-} != --mount || -z ${2:-} ]]; then
    echo "Uso: come root, bash check_production_linux.sh --mount UTENTE_LINUX" >&2
    exit 2
fi
test_user=$2
getent passwd "$test_user" >/dev/null
mount_dir=$(mktemp -d "$artifact_root/.verification-posix-XXXXXX")
test ! -L "$mount_dir"
mount -t tmpfs -o size=1536m,mode=1777 tmpfs "$mount_dir"
trap 'umount "$mount_dir"' EXIT
cp "$packages/fad_downloader-0.3.0-py3-none-any.whl" "$mount_dir/"
chmod 644 "$mount_dir/fad_downloader-0.3.0-py3-none-any.whl"
runuser -u "$test_user" -- bash "$script_dir/check_production_linux.sh" --worker "$mount_dir" "${3:-}"
