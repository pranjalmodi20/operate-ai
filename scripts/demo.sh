#!/usr/bin/env bash
# Creates a fictional workspace with local-only services and deterministic provider fixtures.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

python_bin="$PWD/backend/.venv/bin/python"
if [[ ! -x "$python_bin" || ! -x frontend/node_modules/.bin/playwright ]]; then
  printf 'Install backend development and frontend dependencies before starting the demo.\n' >&2
  exit 1
fi

if [[ -z "${OPERATE_DEMO_PASSWORD:-}" ]]; then
  read -r -s -p 'Choose a password for the three fictional demo accounts: ' OPERATE_DEMO_PASSWORD
  printf '\n'
fi
if (( ${#OPERATE_DEMO_PASSWORD} < 12 || ${#OPERATE_DEMO_PASSWORD} > 128 )); then
  printf 'Use a demo-only password of 12 to 128 characters.\n' >&2
  exit 1
fi
export OPERATE_DEMO_PASSWORD

# These database settings only apply to the separate loopback-only demo cluster.
export POSTGRES_DB=operate_demo POSTGRES_USER=operate_demo POSTGRES_PASSWORD=disposable-demo-db
export POSTGRES_PORT=55440 REDIS_PORT=56390 MAILPIT_SMTP_PORT=51026 MAILPIT_WEB_PORT=58026
compose=(docker compose --project-name operate-demo -f compose.yaml)
"${compose[@]}" up -d --wait postgres redis mailpit
db="aster_$(date +%s)_$RANDOM"
"${compose[@]}" exec -T postgres createdb -U operate_demo "$db"

connection() {
  printf 'postgresql+psycopg://%s:disposable-demo-db@127.0.0.1:55440/%s' "$1" "$db"
}
(
  cd backend
  APP_ENV=test DATABASE_URL="$(connection operate_demo)" "$python_bin" -m alembic upgrade head
)

psql=("${compose[@]}" exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U operate_demo -d "$db")
for role in operate_api operate_worker_business operate_agent_control operate_intelligence_worker \
  operate_document_worker operate_meeting_worker operate_rag_worker operate_integration_worker; do
  printf "SELECT 'CREATE ROLE %s LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD ''disposable-demo-db''' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '%s')\n\\\\gexec\n" "$role" "$role"
done | "${psql[@]}"
"${psql[@]}" < deploy/grants.sql

export TEST_DATABASE_URL="$(connection operate_api)"
export BROWSER_WORKER_DATABASE_URL="$(connection operate_worker_business)"
export AGENT_CONTROL_DATABASE_URL="$(connection operate_agent_control)"
export INTELLIGENCE_DATABASE_URL="$(connection operate_intelligence_worker)"
export DOCUMENT_DATABASE_URL="$(connection operate_document_worker)"
export MEETING_DATABASE_URL="$(connection operate_meeting_worker)"
export RAG_DATABASE_URL="$(connection operate_rag_worker)"
export INTEGRATION_DATABASE_URL="$(connection operate_integration_worker)"
export TEST_CHAT_REDIS_URL=redis://127.0.0.1:56390/0
export PLAYWRIGHT_MAILPIT_URL=http://127.0.0.1:58026 FIXTURE_SMTP_PORT=51026
export OPERATE_TEST_PYTHON="$python_bin" OPERATE_FIXTURE_KEEP_RUNNING=1
export OPERATE_FIXTURE_DATA_DIR="${OPERATE_FIXTURE_DATA_DIR:-$(mktemp -d)/objects}"

NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8800 npm --prefix frontend run build -- --webpack
bash deploy/verify-browser.sh demo
