#!/usr/bin/env bash
# Run inside the Linux Codex cloud checkout. Never starts the collection workload.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
frontend=()
if [[ ${1:-} == --with-frontend ]]; then
  frontend=(--with-frontend)
  shift
fi
if [[ $# != 0 ]]; then
  echo 'Usage: bash scripts/codex-cloud-setup.sh [--with-frontend]' >&2
  exit 2
fi

python_bin=${CODEX_PYTHON:-python3.13}
if ! command -v "$python_bin" >/dev/null 2>&1; then
  echo 'Install CPython 3.13.13 first, then set CODEX_PYTHON to its executable.' >&2
  exit 1
fi
"$python_bin" -B scripts/codex-cloud-check.py --runtimes-only "${frontend[@]}"

venv=.local/codex-cloud-venv
if [[ -e "$venv" && ! -f "$venv/pyvenv.cfg" ]]; then
  echo "$venv already exists and is not a virtual environment; preserve it and inspect manually." >&2
  exit 1
fi
if [[ ! -e "$venv" ]]; then
  "$python_bin" -m venv "$venv"
fi
"$venv/bin/python" -B scripts/codex-cloud-check.py --runtimes-only "${frontend[@]}"
PIP_REQUIRE_VIRTUALENV=true "$venv/bin/python" -m pip install --require-hashes -r detection-platform/requirements-test.txt
PIP_REQUIRE_VIRTUALENV=true "$venv/bin/python" -m pip install -r detection-platform/requirements-if.txt
"$venv/bin/python" -m pip check

# Warm Maven's dependency cache and build real JARs. This skips tests explicitly.
sh mvnw -B -ntp -DskipTests package
if [[ ${#frontend[@]} != 0 ]]; then
  (cd frontend && npm ci)
fi
"$venv/bin/python" -B scripts/codex-cloud-check.py "${frontend[@]}" \
  --output .local/codex-cloud/readiness.json

printf '%s\n' \
  'Dependencies prepared; Maven tests, Python tests and collection smoke are separate checks.' \
  'Use .local/codex-cloud-venv/bin/python explicitly in later tasks.' \
  'No credentials, Docker images, services or 18-hour collection were created or started.'
