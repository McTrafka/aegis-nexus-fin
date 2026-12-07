"""Migration 0018 (FIN-1.0 financial parameters) on top of an existing 0001-0017 database (PostgreSQL).

A database is built with 0001-0017 only and gets synthetic rows by direct INSERT: an organization, an account,
three models (one to be archived, one to be published, one draft), business services, control sets and one risk
assessment. Then 0018 is applied. Checked afterwards: the registry; the application role (aegis_app) can insert
and update the financial parameters but not delete them; negative amounts and a currency other than KZT are
refused; row_version must grow by exactly 1 and updated_at is set by the database; the key columns cannot
change; the parameters of an archived model cannot be written, those of a published model can be inserted;
risk_assessment gets the two frequency columns with their checks and the old row keeps NULL in both.
Runs when ``AEGIS_TEST_PG_DSN`` is set (CI: PostgreSQL 17). Synthetic data only.
"""

from __future__ import annotations

import os
import secrets
from uuid import uuid4

import pytest

import test_infrastructure_dataset_upgrade as up

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

M16 = "0016_import_dataset_commit_guard.sql"
M17 = "0017_experimental_external_training.sql"
M18 = "0018_financial_parameters.sql"
BEFORE = [*up.BEFORE, up.M15, M16, M17]
sql = up.sql

SERVICE_INSERT = ("INSERT INTO business_service_financials (service_id, model_id, organization_id, updated_by, "
                  "revenue_loss_per_hour_kzt, is_synthetic) VALUES (%s, %s, %s, %s, %s, true)")
CONTROL_INSERT = ("INSERT INTO control_set_financials (control_set_id, model_id, organization_id, updated_by, "
                  "implementation_cost_kzt, annual_maintenance_kzt, is_synthetic) VALUES (%s, %s, %s, %s, %s, %s, true)")


@pytest.fixture(scope="module")
def env():
    import psycopg
    from psycopg.conninfo import make_conninfo

    db_name = "aegis_fin18_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{up.APP_PASSWORD}'")
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    app_dsn = make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=up.APP_PASSWORD)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in BEFORE:
            connection.execute((up.ROOT / "migrations" / migration).read_text(encoding="utf-8"))

        org, user = uuid4(), uuid4()
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) "
                           "VALUES (%s, 'Org Fin', 'bank', 'UTC', 'active')", (org,))
        connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                           "VALUES (%s, %s, 'fin-user', %s, 'active')", (user, org, "x" * 40))
        ids = {"org": org, "user": user}
        for number, key in enumerate(("arch", "pub", "draft"), start=1):
            model, service, control_set = uuid4(), uuid4(), uuid4()
            connection.execute("INSERT INTO infrastructure_model (id, organization_id, version_no, status, name, created_by) "
                               "VALUES (%s, %s, %s, 'draft', %s, %s)", (model, org, number, f"Synthetic model {key}", user))
            connection.execute("INSERT INTO business_service (id, model_id, external_key, name, criticality) "
                               "VALUES (%s, %s, %s, %s, 'high')", (service, model, f"svc-{key}", f"Synthetic service {key}"))
            connection.execute("INSERT INTO control_set (id, organization_id, model_id, name, version_no, created_by) "
                               "VALUES (%s, %s, %s, %s, 1, %s)", (control_set, org, model, f"Synthetic set {key}", user))
            ids[key] = {"model": model, "service": service, "control_set": control_set}
        # a second control set in the model to be archived (no parameters yet) for the INSERT check
        spare = uuid4()
        connection.execute("INSERT INTO control_set (id, organization_id, model_id, name, version_no, created_by) "
                           "VALUES (%s, %s, %s, 'Synthetic spare set', 2, %s)", (spare, org, ids["arch"]["model"], user))
        ids["arch"]["control_set2"] = spare
        # a second service in the draft model, for the key-change and DELETE checks
        extra = uuid4()
        connection.execute("INSERT INTO business_service (id, model_id, external_key, name, criticality) "
                           "VALUES (%s, %s, 'svc-extra', 'Synthetic extra', 'low')", (extra, ids["draft"]["model"]))
        ids["extra_service"] = extra
        # a risk assessment that exists before 0018
        risk, assessment = uuid4(), uuid4()
        connection.execute("INSERT INTO risk_register_entry (id, organization_id, code, title, category, created_by) "
                           "VALUES (%s, %s, 'R-FIN-1', 'Synthetic risk', 'cyber', %s)", (risk, org, user))
        connection.execute("INSERT INTO risk_assessment (id, organization_id, risk_id, method_version, likelihood, impact, "
                           "inherent_score, inherent_band, checksum, assessed_by) "
                           "VALUES (%s, %s, %s, 'm1', 3, 3, 9, 'medium', %s, %s)", (assessment, org, risk, "a" * 64, user))
        ids["risk"], ids["assessment"] = risk, assessment
    yield {"db_dsn": db_dsn, "app_dsn": app_dsn, "ids": ids}
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


def test_0018_financial_parameters(env) -> None:
    import psycopg

    ids, db, app = env["ids"], env["db_dsn"], env["app_dsn"]
    org, user = ids["org"], ids["user"]
    old_row = sql(db, "SELECT id FROM risk_assessment")
    assert old_row == [(ids["assessment"],)]

    # ---- apply 0018 on the existing schema
    sql(db, (up.ROOT / "migrations" / M18).read_text(encoding="utf-8"))
    versions = sql(db, "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")[0][0]
    assert versions.endswith(",0016,0017,0018")

    # ---- inserts by the application role
    draft, arch = ids["draft"], ids["arch"]
    sql(app, SERVICE_INSERT, (draft["service"], draft["model"], org, user, "1500.50"))
    sql(app, SERVICE_INSERT, (arch["service"], arch["model"], org, user, "10"))
    sql(app, CONTROL_INSERT, (draft["control_set"], draft["model"], org, user, "200000", None))
    sql(app, CONTROL_INSERT, (arch["control_set"], arch["model"], org, user, "300000", "50000"))
    row = sql(app, "SELECT currency, row_version, revenue_loss_per_hour_kzt, data_loss_cost_per_hour_kzt, is_synthetic "
                   "FROM business_service_financials WHERE service_id = %s", (draft["service"],))[0]
    assert row[0] == "KZT" and row[1] == 1 and str(row[2]) == "1500.50" and row[3] is None and row[4] is True

    # negative amounts, an amount out of range, a currency other than KZT
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(app, SERVICE_INSERT, (ids["extra_service"], draft["model"], org, user, "-1"))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(app, CONTROL_INSERT, (ids["extra_service"], draft["model"], org, user, "-5", None))
    with pytest.raises(psycopg.errors.CheckViolation):  # above 999999999999999.99
        sql(app, SERVICE_INSERT, (ids["extra_service"], draft["model"], org, user, "1000000000000000"))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(app, "INSERT INTO business_service_financials (service_id, model_id, organization_id, currency, updated_by) "
                 "VALUES (%s, %s, %s, 'USD', %s)", (ids["extra_service"], draft["model"], org, user))
    # a row of a foreign pair (service of another model) is refused by the foreign key
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        sql(app, SERVICE_INSERT, (ids["extra_service"], ids["pub"]["model"], org, user, "1"))

    # ---- updates: row_version + 1 passes and moves updated_at; anything else is refused
    before = sql(app, "SELECT updated_at FROM business_service_financials WHERE service_id = %s", (draft["service"],))[0][0]
    sql(app, "UPDATE business_service_financials SET revenue_loss_per_hour_kzt = 2000, row_version = row_version + 1, "
             "updated_by = %s WHERE service_id = %s", (user, draft["service"]))
    after = sql(app, "SELECT row_version, updated_at, revenue_loss_per_hour_kzt FROM business_service_financials "
                     "WHERE service_id = %s", (draft["service"],))[0]
    assert after[0] == 2 and after[1] > before and str(after[2]) == "2000.00"
    for bad_version in ("row_version", "row_version + 2", "row_version - 1"):
        with pytest.raises(psycopg.errors.CheckViolation, match="row_version"):
            sql(app, f"UPDATE business_service_financials SET incident_fixed_cost_kzt = 5, row_version = {bad_version} "
                     "WHERE service_id = %s", (draft["service"],))
    for column, value in (("service_id", ids["extra_service"]), ("model_id", ids["pub"]["model"]),
                          ("organization_id", uuid4()), ("created_at", "2000-01-01T00:00:00Z")):
        with pytest.raises(psycopg.errors.CheckViolation, match="cannot be changed"):
            sql(app, f"UPDATE business_service_financials SET {column} = %s, row_version = row_version + 1 "
                     "WHERE service_id = %s", (value, draft["service"]))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(app, "UPDATE business_service_financials SET currency = 'USD', row_version = row_version + 1 "
                 "WHERE service_id = %s", (draft["service"],))
    # control set rows: same guard with its own key list
    sql(app, "UPDATE control_set_financials SET annual_maintenance_kzt = 1000, row_version = row_version + 1 "
             "WHERE control_set_id = %s", (draft["control_set"],))
    assert sql(app, "SELECT row_version FROM control_set_financials WHERE control_set_id = %s", (draft["control_set"],)) == [(2,)]
    with pytest.raises(psycopg.errors.CheckViolation, match="row_version"):
        sql(app, "UPDATE control_set_financials SET annual_maintenance_kzt = 1 WHERE control_set_id = %s",
            (draft["control_set"],))
    with pytest.raises(psycopg.errors.CheckViolation, match="cannot be changed"):
        sql(app, "UPDATE control_set_financials SET control_set_id = %s, row_version = row_version + 1 "
                 "WHERE control_set_id = %s", (arch["control_set"], draft["control_set"]))
    with pytest.raises(psycopg.errors.CheckViolation, match="cannot be changed"):
        sql(app, "UPDATE control_set_financials SET model_id = %s, row_version = row_version + 1 "
                 "WHERE control_set_id = %s", (ids["pub"]["model"], draft["control_set"]))

    # ---- no DELETE for the application role
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        sql(app, "DELETE FROM business_service_financials WHERE service_id = %s", (draft["service"],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        sql(app, "DELETE FROM control_set_financials WHERE control_set_id = %s", (draft["control_set"],))

    # ---- archived model: no writes (the owner archives the model; archived_at is required by the CHECK)
    sql(db, "UPDATE infrastructure_model SET status = 'archived', archived_at = clock_timestamp() WHERE id = %s", (arch["model"],))
    with pytest.raises(psycopg.errors.CheckViolation, match="archived model"):
        sql(app, "UPDATE business_service_financials SET revenue_loss_per_hour_kzt = 11, row_version = row_version + 1 "
                 "WHERE service_id = %s", (arch["service"],))
    with pytest.raises(psycopg.errors.CheckViolation, match="archived model"):
        sql(app, "UPDATE control_set_financials SET implementation_cost_kzt = 1, row_version = row_version + 1 "
                 "WHERE control_set_id = %s", (arch["control_set"],))
    with pytest.raises(psycopg.errors.CheckViolation, match="archived model"):
        sql(app, CONTROL_INSERT, (arch["control_set2"], arch["model"], org, user, "1", None))
    assert sql(db, "SELECT revenue_loss_per_hour_kzt FROM business_service_financials WHERE service_id = %s",
               (arch["service"],))[0][0] == 10

    # ---- published model: INSERT is allowed
    pub = ids["pub"]
    sql(db, "UPDATE infrastructure_model SET status = 'published', checksum = %s, published_at = clock_timestamp() WHERE id = %s",
        ("c" * 64, pub["model"]))
    sql(app, SERVICE_INSERT, (pub["service"], pub["model"], org, user, "7"))
    sql(app, CONTROL_INSERT, (pub["control_set"], pub["model"], org, user, "9", "1"))
    assert sql(app, "SELECT count(*) FROM business_service_financials WHERE model_id = %s", (pub["model"],)) == [(1,)]
    # ---- published model: UPDATE is allowed too (decision 2026-12-07: only archived models are closed)
    sql(app, "UPDATE business_service_financials SET revenue_loss_per_hour_kzt = 8, row_version = row_version + 1 "
             "WHERE service_id = %s", (pub["service"],))
    sql(app, "UPDATE control_set_financials SET annual_maintenance_kzt = 2, row_version = row_version + 1 "
             "WHERE control_set_id = %s", (pub["control_set"],))
    assert sql(app, "SELECT revenue_loss_per_hour_kzt, row_version FROM business_service_financials WHERE service_id = %s",
               (pub["service"],)) == [(8, 2)]

    # ---- risk_assessment: the new columns, their checks, the old row
    assert sql(db, "SELECT annual_frequency, residual_annual_frequency FROM risk_assessment WHERE id = %s",
               (ids["assessment"],)) == [(None, None)]
    insert_risk = ("INSERT INTO risk_assessment (id, organization_id, risk_id, method_version, likelihood, impact, "
                   "inherent_score, inherent_band, checksum, assessed_by, annual_frequency, residual_likelihood, "
                   "residual_impact, residual_score, residual_band, residual_annual_frequency) "
                   "VALUES (%s, %s, %s, 'm1', 3, 3, 9, 'medium', %s, %s, %s, %s, %s, %s, %s, %s)")
    common = (org, ids["risk"], "b" * 64, user)
    with pytest.raises(psycopg.errors.CheckViolation):  # residual frequency without residual likelihood
        sql(app, insert_risk, (uuid4(), *common, "2", None, None, None, None, "0.5"))
    with pytest.raises(psycopg.errors.CheckViolation):  # annual frequency above 1000
        sql(app, insert_risk, (uuid4(), *common, "1001", None, None, None, None, None))
    with pytest.raises(psycopg.errors.CheckViolation):  # negative frequency
        sql(app, insert_risk, (uuid4(), *common, "-0.1", None, None, None, None, None))
    sql(app, insert_risk, (uuid4(), *common, "2.5", 2, 2, 4, "low", "0.5"))
    sql(app, insert_risk, (uuid4(), *common, "1000", None, None, None, None, None))
