#!/usr/bin/env bash
# Disposable database, Redis, and Mailpit must already be running.
set -euo pipefail
: "${TEST_DATABASE_URL:?Set a fresh, migrated disposable PostgreSQL database}"
: "${TEST_CHAT_REDIS_URL:?Set an isolated Redis broker}"
test_group=${1:?Select intelligence, projects, library, or security}
case "$test_group" in
  intelligence) files=(predictions insights monitoring agents approvals chat) ;;
  projects) files=(integrations planner projects shell tasks) ;;
  library) files=(assistant documents meetings) ;;
  security) files=(security-audit) ;;
  *) exit 2 ;;
esac
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
temporary=$(mktemp -d)
pids=()
cleanup() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait || true
  rm -rf -- "$temporary"
}
trap cleanup EXIT
export APP_ENV=development PYTHONPATH="$root/backend/tests:$root/backend"
export DATABASE_URL="$TEST_DATABASE_URL" REDIS_URL="$TEST_CHAT_REDIS_URL"
export DOCUMENT_LOCAL_PATH="$temporary/objects" MEETING_AI_ENABLED=true RAG_ENABLED=true
export FRONTEND_ORIGIN=http://127.0.0.1:3300 CORS_ORIGINS='["http://127.0.0.1:3300"]'
export SMTP_HOST=127.0.0.1 SMTP_PORT="${FIXTURE_SMTP_PORT:-1025}" SMTP_SECURITY=none
export PLAYWRIGHT_BASE_URL="$FRONTEND_ORIGIN" PLAYWRIGHT_API_URL=http://127.0.0.1:8800
export PLAYWRIGHT_MAILPIT_URL="${PLAYWRIGHT_MAILPIT_URL:-http://127.0.0.1:8025}"
export PLAYWRIGHT_MOCK_PLANNER=1 PLAYWRIGHT_MOCK_MEETINGS=1 PLAYWRIGHT_MOCK_RAG=1
export PLAYWRIGHT_AGENT_WORKER=1 PLAYWRIGHT_MONITORING_WORKER=1
export NEXT_TELEMETRY_DISABLED=1
python_bin=${OPERATE_TEST_PYTHON:-python}
(
  cd "$temporary"
  exec "$python_bin" -m uvicorn rag_browser_app:create_app --factory --host 127.0.0.1 \
    --port 8800 --no-access-log
) >"$temporary/api.log" 2>&1 & pids+=("$!")
(
  cd "$temporary"
  export DATABASE_URL="${BROWSER_WORKER_DATABASE_URL:-$DATABASE_URL}"
  exec "$python_bin" -c 'from meeting_browser_app import worker; worker()'
) >"$temporary/worker.log" 2>&1 & pids+=("$!")
(
  cd "$temporary"
  exec "$python_bin" -m celery -A app.workers.celery_app:app beat --loglevel=WARNING \
    --schedule="$temporary/beat" --pidfile="$temporary/beat.pid"
) >"$temporary/beat.log" 2>&1 & pids+=("$!")
(
  cd "$root/frontend"
  exec node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3300
) >"$temporary/frontend.log" 2>&1 & pids+=("$!")
for url in "$PLAYWRIGHT_API_URL/api/v1/health/ready" "$PLAYWRIGHT_BASE_URL/healthz" \
  "$PLAYWRIGHT_MAILPIT_URL/api/v1/messages"; do
  if ! curl --fail --silent --show-error --retry 30 --retry-all-errors --retry-delay 1 \
    --max-time 3 "$url" >/dev/null 2>"$temporary/wait.log"; then
    cat "$temporary/wait.log"
    printf 'Fixture failed to start at %s\n' "$url" >&2
    exit 1
  fi
done
cd "$root/frontend"
specs=()
for file in "${files[@]}"; do specs+=("tests/$file.spec.ts"); done
npm run test:e2e -- "${specs[@]}"
