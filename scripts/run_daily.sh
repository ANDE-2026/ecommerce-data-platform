#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p logs

if [[ -f ".venv/bin/activate" ]]; then
  source .venv/bin/activate
fi

if [[ "$#" -gt 0 ]]; then
  python -m src.pipeline "$@"
else
  python -m src.pipeline --source both --input-dir data/incremental/day_2026-07-01 --refresh-mart
fi
