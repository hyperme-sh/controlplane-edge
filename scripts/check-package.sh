#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset PYTHONPATH UV_NO_SYNC
python3 scripts/check_open_boundary.py src pyproject.toml
sync_options=()
run_options=()
export_options=()
fixture_wheels=()
case "${1:-}" in
  '') uv lock --check ;;
  --fixtures)
    fixture_paths=$(python3 scripts/verify_dependency_fixtures.py "$PWD")
    mapfile -t fixture_wheels <<< "$fixture_paths"
    run_options=(--no-sync)
    for pkg in controlplane-api controlplane-events controlplane-identity controlplane-proto spanopticon-models user-service; do
      sync_options+=(--no-install-package "$pkg")
      export_options+=(--no-emit-package "$pkg")
    done
    ;;
  *) echo 'Usage: bash scripts/check-package.sh [--fixtures]' >&2; exit 2 ;;
esac
if (( $# > 1 )); then echo 'Unexpected arguments' >&2; exit 2; fi
uv sync --frozen --python 3.13 "${sync_options[@]}"
if (( ${#fixture_wheels[@]} )); then
  uv pip install --no-config --python "${UV_PROJECT_ENVIRONMENT:-$PWD/.venv}/bin/python" --no-deps --reinstall "${fixture_wheels[@]}"
else
  uv pip install --no-config --python "${UV_PROJECT_ENVIRONMENT:-$PWD/.venv}/bin/python" --no-deps --reinstall tests_artifacts/dependencies/user_service-0.1.2-py3-none-any.whl
fi
"${UV_PROJECT_ENVIRONMENT:-$PWD/.venv}/bin/python" scripts/verify_preparation_environment.py "$PWD"
uv run --frozen "${run_options[@]}" pytest -q tests_tools
test_selection=(-m 'not integration')
if [[ "${EDGE_NIGHTLY:-0}" == 1 ]]; then
  [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == schedule && "${GITHUB_REF:-}" == refs/heads/main ]] || exit 2
  test_selection=()
fi
scratch=$(mktemp -d)
cleanup() {
  result=$?
  set +e
  if [[ -n "${TEST_EVIDENCE_DIR:-}" ]]; then
    mkdir -p "$TEST_EVIDENCE_DIR" || { [[ "$result" != 0 ]] || result=1; }
    for report in source wheel sdist; do
      if [[ -f "$scratch/$report.xml" ]]; then
        cp "$scratch/$report.xml" "$TEST_EVIDENCE_DIR/" || { [[ "$result" != 0 ]] || result=1; }
      fi
    done
  fi
  rm -rf -- "$scratch" || { [[ "$result" != 0 ]] || result=1; }
  exit "$result"
}
trap cleanup EXIT
uv run --frozen "${run_options[@]}" pytest "${test_selection[@]}" --junitxml="$scratch/source.xml"
uv build --out-dir "$scratch/dist"
uv run --frozen "${run_options[@]}" python scripts/verify_wheel.py "$scratch/dist"
python3 scripts/export_release_contract.py "$scratch"/dist/*.whl > "$scratch/wheel-identity.json"
uv export --frozen "${export_options[@]}" --no-emit-project --format requirements-txt --output-file "$scratch/requirements.txt" >/dev/null
uv venv --python 3.13 "$scratch/venv"
uv pip sync --python "$scratch/venv/bin/python" "$scratch/requirements.txt"
if (( ${#fixture_wheels[@]} )); then
  bash scripts/install-qualified.sh "$scratch/venv/bin/python" "$scratch"/dist/*.whl
else
uv pip uninstall --python "$scratch/venv/bin/python" controlplane-api controlplane-identity controlplane-events spanopticon-models controlplane-proto
uv pip install --python "$scratch/venv/bin/python" --overrides "$scratch/requirements.txt" "$scratch"/dist/*.whl
uv pip install --no-config --python "$scratch/venv/bin/python" --no-deps --reinstall tests_artifacts/dependencies/user_service-0.1.2-py3-none-any.whl
fi
"$scratch/venv/bin/python" scripts/verify_preparation_environment.py "$PWD"
cp -R tests "$scratch/"
(cd "$scratch" && "$scratch/venv/bin/python" -I -m pytest -c /dev/null -o asyncio_mode=auto -o asyncio_default_fixture_loop_scope=function tests "${test_selection[@]}" --junitxml="$scratch/wheel.xml")
# Rebuild from the sdist; a checkout must not supply omitted package files.
uv run --frozen "${run_options[@]}" python - "$scratch" <<'PY'
import pathlib, sys, tarfile
root = pathlib.Path(sys.argv[1])
with tarfile.open(next((root / 'dist').glob('*.tar.gz'))) as archive:
    archive.extractall(root / 'sdist', filter='data')
PY
uv build --wheel "$scratch"/sdist/* --out-dir "$scratch/rebuilt"
uv run --frozen "${run_options[@]}" python scripts/verify_wheel.py "$scratch/rebuilt"
if (( ${#fixture_wheels[@]} )); then
  uv pip install --no-config --python "$scratch/venv/bin/python" --no-deps --reinstall "$scratch"/rebuilt/*.whl
else
  uv pip install --python "$scratch/venv/bin/python" --overrides "$scratch/requirements.txt" --reinstall-package controlplane-edge "$scratch"/rebuilt/*.whl
fi
(cd "$scratch" && "$scratch/venv/bin/python" -I -m pytest -c /dev/null -o asyncio_mode=auto -o asyncio_default_fixture_loop_scope=function tests "${test_selection[@]}" --junitxml="$scratch/sdist.xml")

# Retain the exact validated bytes for the release channel; never rebuild them.
if [[ -n "${RELEASE_ARTIFACT_DIR:-}" ]]; then
  mkdir -p "$RELEASE_ARTIFACT_DIR"
  cp "$scratch/dist"/* "$RELEASE_ARTIFACT_DIR/"
fi

if [[ -n "${PREPARATION_EVIDENCE_DIR:-}" ]]; then
  mkdir -p "$PREPARATION_EVIDENCE_DIR"
  cp "$scratch/wheel-identity.json" "$PREPARATION_EVIDENCE_DIR/"
fi

python3 scripts/verify-test-results.py "$scratch/source.xml" "$scratch/wheel.xml" "$scratch/sdist.xml"
