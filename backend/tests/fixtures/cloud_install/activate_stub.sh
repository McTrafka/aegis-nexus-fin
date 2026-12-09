#!/usr/bin/env bash
# Test double of scripts/v14_6b_worker_activate.sh for backend/tests/test_install_cloud_demo.py.
# install_cloud_demo.sh --enable-worker runs it in test mode (AEGIS_TEST_ACTIVATE_SCRIPT) in place of the
# real script, which needs a real PostgreSQL and root. It mimics only what the installer relies on:
#   --prepare                : worker secrets (0400), split key ID and flag=false in .env
#   --enable                 : role aegis_worker LOGIN, flag=true in .env, api recreated with the CLOUD files
#   --enable --start-worker  : ml-worker started from the cloud files with the worker profile
# Every call is logged with the stack it was told to use. FAKE_FAIL=activate:<arguments> makes one fail.
set -Eeuo pipefail
project="$AEGIS_PROJECT_DIR"
echo "activate $* stack=${AEGIS_ACTIVATE_STACK:-} llm=${AEGIS_ACTIVATE_CLOUD_LLM:-} training_runs=${AEGIS_ACTIVATE_ALLOW_TRAINING_RUNS:-}" >> "$FAKE_STATE/calls.log"
if [[ "${AEGIS_ACTIVATE_STACK:-}" != cloud ]]; then echo "ERROR: the stub supports only the cloud stack" >&2; exit 1; fi
case ",${FAKE_FAIL:-}," in *",activate:$*,"*) echo "ERROR: simulated failure of: $*" >&2; exit 1 ;; esac

set_env() {
    local tmp
    tmp="$(mktemp "$project/.env.XXXXXX")"
    awk -v k="$1" -v v="$2" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; d = 1; next } { print } END { if (!d) print k "=" v }' \
        "$project/.env" > "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$project/.env"
}

files=(-f "$project/compose.yaml" -f "$project/compose.backend.yaml" -f "$project/compose.worker.yaml"
       -f "$project/compose.cloud.yaml" -f "$project/compose.cloud-worker.yaml")
if [[ "${AEGIS_ACTIVATE_CLOUD_LLM:-0}" == 1 ]]; then files+=(-f "$project/compose.cloud-llm.yaml"); fi
dc() { docker compose --project-directory "$project" --env-file "$project/.env" "${files[@]}" "$@"; }

case "$*" in
    --prepare)
        for name in worker_db_password ml_split_key; do
            if [[ ! -e "$project/secrets/$name" ]]; then
                openssl rand -hex 32 > "$project/secrets/$name"
                chmod 0400 "$project/secrets/$name"
            fi
        done
        set_env AEGIS_ML_SPLIT_KEY_ID "$(openssl rand -hex 32)"
        set_env AEGIS_ML_WORKER_ENABLED false
        ;;
    --enable)
        printf 'ALTER ROLE aegis_worker LOGIN\n' | docker exec -i aegis-postgres sh -c 'exec psql'
        set_env AEGIS_ML_WORKER_ENABLED true
        dc up -d --no-build --force-recreate --no-deps api
        ;;
    "--enable --start-worker")
        dc --profile worker up -d --no-build --no-deps ml-worker
        ;;
    *) echo "ERROR: the stub does not know: $*" >&2; exit 2 ;;
esac
