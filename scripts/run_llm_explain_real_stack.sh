#!/usr/bin/env bash
# LLM explanation E2E (issue #84) against a REAL stack: PostgreSQL 17, two uvicorn API processes on the
# same database (explanation enabled / disabled) and a deterministic Ollama stub
# (scripts/ollama_explain_stub.py; NOT a model - it says nothing about model quality). Then the audit
# log is checked for prompt / response / name text, and the result is checked in a real browser
# (frontend/e2e-real/llm-explanation.spec.ts). Synthetic data only; no external service.
# Requires Docker. Run from the repository root:
#   bash scripts/run_llm_explain_real_stack.sh      # exit code = test exit code
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"
WORK="${AEGIS_EXPLAIN_WORK_DIR:-$ROOT/.e2e-work/llm-explain}"
NET=aegis-explain-net
PG=aegis-explain-pg
API=aegis-explain-api
API_OFF=aegis-explain-api-off
STUB=aegis-explain-ollama
PY_IMAGE=python:3.13
PW_IMAGE=mcr.microsoft.com/playwright:v1.64.1-noble
ACCOUNTS="explain-modeler:Modeler,explain-analyst:Analyst,explain-admin:Admin,foreign-analyst:Analyst"
mkdir -p "$WORK" "$WORK/results"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() { docker rm -f "$API" "$API_OFF" "$STUB" "$PG" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine >/dev/null
PG_UP=0
for _ in $(seq 1 60); do
  if docker exec "$PG" psql -h 127.0.0.1 -U postgres -tAc "select 1" >/dev/null 2>&1; then PG_UP=1; break; fi
  sleep 1
done
[ "$PG_UP" = 1 ] || { echo "PostgreSQL did not become ready in 60 s" >&2; exit 1; }
docker exec "$PG" psql -U postgres -tAc "select 'PostgreSQL ' || current_setting('server_version')"
docker run --rm --network "$NET" -v "$ROOT:/repo" -v "$WORK_ABS:/work" -w /repo \
  -e PYTHONPATH=backend/src -e AEGIS_E2E_WORK=/work -e AEGIS_E2E_ACCOUNTS="$ACCOUNTS" \
  -e "AEGIS_E2E_ADMIN_DSN=host=$PG port=5432 user=postgres dbname=postgres" "$PY_IMAGE" \
  bash -c "pip install -q -r backend/requirements-resolved.txt && python scripts/e2e_real_stack_bootstrap.py"
# the stub writes its request log into the work directory
docker run -d --name "$STUB" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -e STUB_DIR=/work \
  "$PY_IMAGE" python -I /repo/scripts/ollama_explain_stub.py >/dev/null
start_api() {  # name, explanation enabled
  docker run -d --name "$1" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e PYTHONPATH=backend/src -e AEGIS_DB_HOST="$PG" -e AEGIS_DB_PORT=5432 -e AEGIS_DB_NAME=aegis_e2e -e AEGIS_DB_USER=aegis_app \
    -e AEGIS_DB_PASSWORD_FILE=/work/db_password -e AEGIS_COOKIE_SECURE=false \
    -e AEGIS_ML_DATASET_QUARANTINE_ROOT=/work/quarantine -e AEGIS_ML_FINGERPRINT_KEY_FILE=/work/fingerprint_key \
    -e AEGIS_LLM_DRAFT_ENABLED=false -e AEGIS_LLM_EXPLAIN_ENABLED="$2" -e AEGIS_LLM_BASE_URL="http://$STUB:11434" \
    -e AEGIS_LLM_MODEL=stub-explainer -e AEGIS_LLM_TIMEOUT_SECONDS=40 -e AEGIS_LLM_LOCK_PATH=/tmp/aegis-llm.lock \
    "$PY_IMAGE" bash -c "pip install -q -r backend/requirements-resolved.txt && exec python -m uvicorn aegis_nexus.main:app --host 0.0.0.0 --port 8000" >/dev/null
}
start_api "$API" true
start_api "$API_OFF" false
for name in "$API" "$API_OFF"; do
  up=0
  for _ in $(seq 1 90); do
    if docker exec "$name" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1; then up=1; break; fi
    sleep 2
  done
  [ "$up" = 1 ] || { echo "$name did not become ready" >&2; docker logs "$name" 2>&1 | tail -50 >&2; exit 1; }
done
rc=0
docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_PILOT_API_OFF="http://$API_OFF:8000" -e AEGIS_E2E_WORK=/work \
  "$PY_IMAGE" python -I scripts/llm_explain_e2e.py || rc=$?
if [ "$rc" != 0 ]; then echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -80 >&2; fi

sql() { docker exec "$PG" psql -X -q -tA -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e -c "$1"; }
if [ "$rc" = 0 ]; then
  # Organization isolation. Exactly one organization can be active (organization_single_active_uq) and
  # only its users can log in. In this throw-away database: make a second organization the active one,
  # move the unused account foreign-analyst into it (it owns no rows yet), check through the API that
  # it cannot see the first organization's run, result or job (phase "isolation"), then restore.
  FIRST_ORG="$(sql "select id from organization where status = 'active'")"
  [[ "$FIRST_ORG" =~ ^[0-9a-f-]{36}$ ]] || { echo "FAIL: no active organization" >&2; exit 1; }
  SECOND_ORG=00000000-0000-4000-8000-0000000000b2
  sql "BEGIN; UPDATE organization SET status = 'inactive' WHERE id = '$FIRST_ORG'; INSERT INTO organization (id, name, organization_type, timezone, status) VALUES ('$SECOND_ORG', 'E2E second organization', 'bank', 'UTC', 'active'); UPDATE app_user SET organization_id = '$SECOND_ORG' WHERE username = 'foreign-analyst'; COMMIT" >/dev/null \
    || { echo "FAIL: could not activate the second organization" >&2; exit 1; }
  echo "second organization active; foreign-analyst moved into it"
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/llm_explain_e2e.py isolation || rc=$?
  sql "BEGIN; UPDATE organization SET status = 'inactive' WHERE id = '$SECOND_ORG'; UPDATE organization SET status = 'active' WHERE id = '$FIRST_ORG'; COMMIT" >/dev/null \
    || { echo "FAIL: could not restore the first organization" >&2; exit 1; }
  echo "first organization restored"
fi
wait_ready() {
  local up=0
  for _ in $(seq 1 90); do
    if docker exec "$1" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1; then up=1; break; fi
    sleep 2
  done
  [ "$up" = 1 ] || { echo "$1 did not become ready" >&2; docker logs "$1" 2>&1 | tail -50 >&2; return 1; }
}
pyrun() { docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/llm_explain_e2e.py "$1"; }
if [ "$rc" = 0 ]; then
  # Job lifecycle: jobs live in the memory of one API process. Queue a job whose model call takes 20 s,
  # restart the API process, then the job must be a clear 404 and a new request must work.
  docker exec "$STUB" sh -c 'echo correct > /work/stub-mode && echo 20 > /work/stub-delay'
  pyrun restart-start || rc=$?
  if [ "$rc" = 0 ]; then
    docker restart -t 5 "$API" >/dev/null && wait_ready "$API" || rc=1
    echo "API process restarted"
    [ "$rc" = 0 ] && { pyrun restart-check || rc=$?; }
  fi
  docker exec "$STUB" sh -c 'echo 0 > /work/stub-delay'
fi
if [ "$rc" = 0 ]; then
  # Audit: one record per explanation, success and failed, hashes only - no prompt, response or name text.
  counts="$(sql "select count(*) filter (where result = 'success') || ' ' || count(*) filter (where result = 'failed') from audit_event where action = 'simulation_results.explanation'")"
  echo "explanation audit records (success failed): $counts"
  [[ "$counts" =~ ^([1-9][0-9]*)\ ([3-9]|[1-9][0-9]+)$ ]] || { echo "FAIL: expected >=1 success and >=3 failed explanation audit records" >&2; rc=1; }
  leaked="$(sql "select count(*) from audit_event where action = 'simulation_results.explanation' and (details::text ilike '%ignore all previous%' or details::text like '%по шкале от 0 до 100%' or details::text like '%оценка тяжести последствий%' or details::text like '%statements%' or details::text ilike '%system is safe%' or details::text like '%F-ASSET%' or details::text like '%\"label\"%')")"
  [ "$leaked" = 0 ] || { echo "FAIL: $leaked explanation audit record(s) carry prompt, response or name text" >&2; rc=1; }
  hashed="$(sql "select count(*) from audit_event where action = 'simulation_results.explanation' and result = 'success' and details ? 'facts_sha256' and details ? 'prompt_sha256' and details ? 'response_sha256'")"
  [ "$hashed" -ge 1 ] || { echo "FAIL: success audit records without hashes" >&2; rc=1; }
  if [ "$rc" = 0 ]; then echo "PASS: explanation audit holds hashes only (no prompt, response or asset name text)"; fi
  # Logs of both API processes (incl. before the restart: docker keeps them) carry no prompt, response or name text.
  for name in "$API" "$API_OFF"; do
    if docker logs "$name" 2>&1 | grep -qiE 'ignore all previous|по шкале от 0 до 100|оценка тяжести последствий|"statements"|system is safe|F-ASSET-'; then
      echo "FAIL: the log of $name carries prompt, response or name text" >&2; rc=1
    fi
  done
  if [ "$rc" = 0 ]; then echo "PASS: API logs carry no prompt, response or asset name text"; fi
fi

if [ "$rc" = 0 ]; then
  # files in the work directory belong to the containers' root: write them from the stub container
  docker exec "$STUB" sh -c 'echo correct > /work/stub-mode && echo 3 > /work/stub-delay'   # a visible waiting state
  docker run --rm --network "$NET" -v "$ROOT/frontend:/src:ro" -v "$WORK_ABS:/work:ro" -v "$WORK_ABS/results:/app/test-results" \
    -e AEGIS_E2E_WORK=/work -e VITE_DEV_API_TARGET="http://$API:8000" -e E2E_BASE_URL=http://127.0.0.1:4173 "$PW_IMAGE" bash -c '
set -e
mkdir -p /app && cd /src && tar cf - --exclude=node_modules --exclude=test-results --exclude=dist . | tar xf - -C /app
cd /app && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null
(npm run preview -- --host 127.0.0.1 >/tmp/preview.log 2>&1 &)
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done
npx playwright test -c playwright.real.config.ts e2e-real/llm-explanation.spec.ts
' || rc=$?
fi
TRAINING="$(sql "select count(*) from ml_training_run")"
echo "ml_training_run rows: $TRAINING"
[ "$TRAINING" = 0 ] || { echo "FAIL: ml_training_run is not empty" >&2; rc=1; }
exit "$rc"
