#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
root="$PWD"

command -v python3.13 >/dev/null || { echo "Install Python 3.13." >&2; exit 1; }
node -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major === 22 && minor >= 24 ? 0 : 1)' ||
  { echo "Use Node.js 22.24.0 or a later patched Node 22 release." >&2; exit 1; }
docker info --format '{{.ServerVersion}}' >/dev/null

[[ -e .env || -L .env ]] || cp .env.example .env
[[ -e backend/.env || -L backend/.env ]] || cp backend/.env.example backend/.env
[[ -e frontend/.env.local || -L frontend/.env.local ]] || cp frontend/.env.example frontend/.env.local
docker compose up -d --wait postgres redis mailpit

cd "$root/backend"
[[ -x .venv/bin/python ]] || python3.13 -m venv .venv
.venv/bin/python -m pip install --quiet 'pip>=26.2'
.venv/bin/python -m pip install --quiet -r requirements.txt
.venv/bin/alembic upgrade head

cd "$root/frontend"
npm ci

pids=()
cleanup() {
  if (( ${#pids[@]} )); then
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

cd "$root/backend"
.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log &
pids+=("$!")
.venv/bin/celery -A app.workers.celery_app worker --pool=solo --loglevel=WARNING &
pids+=("$!")
.venv/bin/celery -A app.workers.celery_app beat --loglevel=WARNING &
pids+=("$!")

cd "$root/frontend"
node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 &
pids+=("$!")

echo "Open http://127.0.0.1:3000. Docker services stay available when this script exits."
while true; do
  for pid in "${pids[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "A development process exited. Check its output above." >&2
      exit 1
    fi
  done
  sleep 1
done
