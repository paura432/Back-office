#!/usr/bin/env bash
# Entrada del crontab para scripts/nightly_export.py.
# cron arranca con un entorno mínimo: este envoltorio se sitúa en la raíz del
# repositorio, carga las variables de .env.nightly (ignorado por git) y ejecuta
# el script con el entorno de data/pipelines (psycopg y Prefect).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -f .env.nightly ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env.nightly
  set +a
fi

UV="${UV:-$HOME/.local/bin/uv}"
exec "$UV" run --project data/pipelines --frozen python scripts/nightly_export.py
