#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "${1:-}" != "--yes" ]]; then
  echo 'This deletes RepairFlow records in the configured databases. Use scripts/reset.sh --yes for the dedicated demo database.'
  exit 1
fi
.venv/bin/python -m backend.seed --reset
