# AEGIS NEXUS backend upgrade: OpenAPI contract 0.23.0-working, migration 0018 (FIN-1.0 financial parameters)

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
The worker stays off. No release tag is created by this change.

`install_backend_0_23_0.sh` upgrades the API of a running stand (API image `aegis-nexus-api:0.16.2-working`,
OpenAPI contract `0.22.0-working`, migrations `0001`-`0017`) to the release commit:

| What | Before | After |
| --- | --- | --- |
| OpenAPI `info.version` | `0.22.0-working` | `0.23.0-working` (financial parameters API, FIN-1.0 phase A) |
| `/api/v1/version` (`app_version`) | `0.16.2-working` | `0.16.2-working` (**the label is not changed**) |
| Simulator (`SIMULATOR_VERSION`) | `0.11.0` | `0.11.0` (unchanged) |
| `python-multipart` in the API image | `0.0.34` | `0.0.34` (unchanged) |
| Database | migrations `0001`-`0017` | migrations `0001`-`0018`: **only** `migrations/0018_financial_parameters.sql` is applied |

Only the API container is rebuilt and recreated. PostgreSQL, the frontend and the HTTPS edge are not
touched (their container IDs are compared before and after). Because the label stays `0.16.2-working`, the
installer decides by the contract the running API really publishes.

## Migration 0018

`migrations/0018_financial_parameters.sql` (one transaction, forward-only, sha256 pinned in the installer):

- tables `business_service_financials` and `control_set_financials` (KZT amounts `numeric(18,2)`, NULL = not set,
  `row_version`, `is_synthetic`);
- two nullable columns `annual_frequency` and `residual_annual_frequency` in `risk_assessment` (existing rows keep NULL);
- two trigger functions `financials_row_guard()` and `financials_model_not_archived()`;
- `GRANT SELECT, INSERT, UPDATE` on both new tables to `aegis_app`: **no DELETE**.

The migration is applied by the migration superuser `POSTGRES_USER` (like `0001`-`0017`), after the new API image
is built and before the API container is replaced.

**The two functions are not SECURITY DEFINER.** They are created by the migration account (`aegis_db_owner`), not by
`aegis_function_owner`. The set of SECURITY DEFINER functions is therefore unchanged: **17** functions owned by
`aegis_function_owner` (10 of 0014, 7 of 0017). The installer checks this before and after.

### Why the migration is not rolled back (the 0.22.0 API works on it)

0018 is additive. The previous API (0.22.0) needs nothing from it and nothing in it breaks the previous API:

- the new columns of `risk_assessment` are nullable, have no default, and their CHECK constraints accept NULL; the
  previous API names its columns in every `INSERT INTO risk_assessment` and `SELECT` (no `SELECT *`, no positional insert);
- the new tables are not referenced by the previous API; the previous API deletes only `technical_component` and
  `dependency` rows;
- nothing existing is altered, renamed or dropped.

The installer verifies this on the real stand: after the migration and **before** the API is replaced, the running
0.22.0 API must still be healthy and ready on the 0001-0018 schema.

An automatic rollback therefore restores the API image and code **only**. Migration 0018 **is NOT reverted** by the
installer, by its rollback or by a manual rollback below. The backup taken before the migration is only for a
manual decision of the Project Lead (it is a `pg_dump` of the 0017 schema; restoring it loses everything written after).
A data loss through a restore is never done automatically.

## Layouts

- **HTTPS edge stand** (`aegis-edge` exists; `.env` has `AEGIS_PUBLIC_HOSTNAME`, `AEGIS_EDGE_MODE=https`,
  `AEGIS_EDGE_BIND_IPV4`; see `docs/deploy-lan-https.md`): compose set
  `-f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml`. The API publishes no port.
- **LAN layout**: `-f compose.yaml -f compose.backend.yaml`; with `AEGIS_LAN_HARDENING=1` (exported or
  in `.env`) `-f compose.lan-hardening.yaml` is added (API on `127.0.0.1:8000`). The two overlays are
  never combined; the installer refuses that.

Example stand: host `192.168.1.192`, checkout `/opt/aegis-nexus` (detached HEAD), `.env` with
`AEGIS_PUBLIC_HOSTNAME=aegis.lan`, `AEGIS_EDGE_MODE=https`, `AEGIS_EDGE_BIND_IPV4=192.168.1.192`,
`AEGIS_EDGE_HSTS_MAX_AGE=0`; containers `aegis-postgres`, `aegis-api`, `aegis-frontend`, `aegis-edge`.

## Commands

```bash
cd /opt/aegis-nexus && git fetch --prune origin
git show <RELEASE_SHA>:install_backend_0_23_0.sh > /root/install_backend_0_23_0.sh
git rev-parse HEAD        # = <CURRENT_SHA>, the 0.22.0 baseline (full 40-character SHA required)

AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    bash /root/install_backend_0_23_0.sh --preflight     # read-only checks
AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    bash /root/install_backend_0_23_0.sh --dry-run       # read-only checks + the exact plan
AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    nohup setsid bash /root/install_backend_0_23_0.sh > /root/install_backend_0_23_0.log 2>&1 &
```

Configurable: `AEGIS_PROJECT_DIR` (default `/opt/aegis-nexus`), `AEGIS_BACKUP_ROOT` (default
`/var/backups/aegis`), `AEGIS_INSTALL_LOCK`, `AEGIS_LAN_HARDENING`, `AEGIS_REQUIRE_SIGNED_COMMIT=1`.

## Preflight (read-only)

Root; tools; git checkout with a detached, clean HEAD equal to `AEGIS_BASELINE_COMMIT` (or to the release
on a re-run); full 40-character SHAs; the installer is byte-identical to `install_backend_0_23_0.sh` in the
release commit (`git show ... | cmp`); the release is merged into `origin/main` and descends from the
baseline; the release pins `aegis-nexus-api:0.16.2-working`, `SIMULATOR_VERSION = "0.11.0"`,
`python-multipart==0.0.34` and carries `frontend/contract/openapi-0.23.0-working.json`;
`migrations/0018_financial_parameters.sql` has the approved sha256; the release defines **exactly** the migrations
`0001`-`0018` (a release with `0019` or any other migration is refused: it needs its own installer) and
differs from the baseline in `migrations/` only by the added `0018` file; the worker flag in `.env` is
false/absent and no `aegis-ml-worker` container exists; postgres, API and frontend (and the edge) are healthy;
the served version is `0.16.2-working`; the served contract is `0.22.0-working` (upgrade) or already
`0.23.0-working` with the digest of the release file (then, if 0018 is registered and its checks pass,
**nothing is pending**, exit 0);
the running API image is `aegis-nexus-api:0.16.2-working` and the tag still points at it; the migration registry
is **exactly** `0001`-`0017` (migration pending) or `0001`-`0018` (re-run; the migration is skipped): any other
set or an unknown registered version (for example `0019`) is refused; the migration account is a superuser,
`aegis_app` exists, there are 17 SECURITY DEFINER functions owned by `aegis_function_owner`; the objects of 0018
are all absent (pending) or all present (registered), never half; at least 5 GiB free for the backups and Docker.

## Expected plan (`--dry-run`)

1. backup directory `/var/backups/aegis/<timestamp>` (mode 0700): `pg_dump -Fc`, roles-only dump without
   passwords, SHA-256 manifest;
2. `docker tag <running image id> aegis-nexus-api:rollback-pre-0-23-0-<timestamp>`
   (**mandatory**: the new build reuses the tag `0.16.2-working`);
3. `git checkout --force --detach <RELEASE_SHA>`;
4. `docker compose <set> build --pull api`;
5. migration `0018` (skipped when registered): `psql -v ON_ERROR_STOP=1` as the migration superuser, then the
   running 0.22.0 API must be healthy and ready on the new schema and the checks below are run on the database;
6. `docker compose <set> up -d --no-build --force-recreate --no-deps api`;
7. runtime checks; 8. next step.

## Runtime checks

Inside the `aegis-api` container unless stated: `/api/v1/health/ready` = 200; version `0.16.2-working`; OpenAPI
`info.version` `0.23.0-working` and its canonical sha256 (keys sorted) equal to
`frontend/contract/openapi-0.23.0-working.json` of the release; the routes
`/api/v1/models/{model_id}/business-services/financials`,
`/api/v1/models/{model_id}/business-services/{service_id}/financials` and
`/api/v1/control-sets/{control_set_id}/financials` are in the published OpenAPI, and an unauthenticated request to
the first one is answered by the router (401 or 403, not 404); simulator `0.11.0`; `python-multipart` `0.0.34`.
In the database: `schema_migrations` = `0001`-`0018`; the 2 tables, 2 columns and 2 functions of 0018 exist;
`aegis_app` has SELECT, INSERT and UPDATE and **no DELETE** (nor TRUNCATE, REFERENCES, TRIGGER) on both new tables,
`PUBLIC` and `aegis_worker` have nothing; the 2 functions are not SECURITY DEFINER; the 17 SECURITY DEFINER functions
owned by `aegis_function_owner` are unchanged. The `aegis-api` container is healthy and was recreated; postgres,
frontend and edge container IDs are unchanged. On the edge stand additionally
`curl -k --resolve aegis.lan:443:192.168.1.192 https://aegis.lan/api/v1/health/ready` = 200.

## Automatic rollback

Any failure after the first change: the rollback tag is moved back to `aegis-nexus-api:0.16.2-working`,
the checkout returns to the baseline, `up -d --no-build --force-recreate --no-deps api` recreates the
previous API (when the container was replaced), and the installer verifies that the contract is `0.22.0-working`
again. **Migration 0018 is NOT reverted** (see above); the output states whether it stays registered or, when its
transaction did not commit, that the database is as before. No database restore is done. The output lists the
backup directory and the next steps. A re-run of the installer after fixing the cause skips the registered
migration and finishes the API deployment.

## Manual rollback

```bash
cd /opt/aegis-nexus
docker tag aegis-nexus-api:rollback-pre-0-23-0-<timestamp> aegis-nexus-api:0.16.2-working
git checkout --force --detach <CURRENT_SHA>
docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml \
    up -d --no-build --force-recreate --no-deps api
docker exec aegis-api python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json"))["info"]["version"])'   # 0.22.0-working
```

Drop `-f compose.cloud.yaml` on the LAN layout (use `-f compose.lan-hardening.yaml` if it was in use).
The database stays on 0001-0018: the 0.22.0 API works on it. The dump in the backup directory (schema 0001-0017) is
used only by a separate, manual decision; it is never part of this rollback.

## After the installation

- The financial parameters are empty (NULL = not set); nothing in existing data changes. Risk assessments written
  before keep NULL in the two new frequency columns.
- The frontend that uses the new endpoints needs its own installer and requires the contract `0.23.0-working`.
- A re-run of this installer on an already upgraded stand prints `NOTHING PENDING` and changes nothing.
- A fresh installation of the cloud demo (`install_cloud_demo.sh`) already applies `0001`-`0018`; this installer is
  for an existing stand only.
