#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo 'Install uv first: https://docs.astral.sh/uv/'; exit 1; }
command -v docker >/dev/null || { echo 'Docker with Compose is required for this setup script.'; exit 1; }
uv venv --python 3.12
uv pip sync requirements.lock
if [[ ! -f .env ]]; then cp .env.example .env; fi
docker compose up -d --wait
.venv/bin/python -m backend.seed
corepack pnpm --dir frontend install --frozen-lockfile
echo 'Ready. Run scripts/dev.sh'
