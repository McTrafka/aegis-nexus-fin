-- FIN-1.0 financial module for BUILD/SHOW 2026: storage of the financial parameters the module needs.
-- Currency is KZT only; amounts are numeric(18,2); NULL means "not set" (the API never turns it into 0).
--
-- * business_service_financials: per business service of a model - revenue loss per hour, data loss cost
--   per hour, fixed incident cost, RTO breach penalty. One row per service (service_id is the key).
-- * control_set_financials: per control set - implementation cost and annual maintenance.
-- * Both tables are versioned (row_version, optimistic concurrency checked by the API) and carry the
--   is_synthetic flag; updated_by points to an account of the same organization.
-- * Row guard financials_row_guard() (BEFORE UPDATE): the key columns (ids, currency, created_at) never
--   change; row_version must grow by exactly 1; updated_at is set by the database.
-- * Model guard financials_model_not_archived() (BEFORE INSERT OR UPDATE): the parameters of an archived
--   model cannot be written. Any other model status (draft, validating, published) allows the write
--   (decision of the project lead, 2026-12-07): the parameters are an overlay and not part of the
--   checksummed model content.
-- * The application role has SELECT, INSERT, UPDATE, no DELETE (rows go away only with their service or
--   control set through ON DELETE CASCADE).
-- * risk_assessment gets annual_frequency and residual_annual_frequency (events per year, 0..1000).
--   NULL means that the frequency is taken from the likelihood by the FIN-1.0 scale; this is done by the
--   API, not by the database. A residual frequency is allowed only together with a residual likelihood.
--   Existing rows keep NULL in both columns.
--
-- Forward-only; 0001-0017 are unchanged. Neither function is SECURITY DEFINER.
BEGIN;

-- ------------------------------------------------------------------ preflight
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0017') THEN
        RAISE EXCEPTION '0018 requires migration 0017';
    END IF;
END $$;

-- ------------------------------------------------------------------ tables
CREATE TABLE business_service_financials (
  service_id uuid PRIMARY KEY,
  model_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  currency char(3) NOT NULL DEFAULT 'KZT' CHECK (currency = 'KZT'),
  revenue_loss_per_hour_kzt numeric(18,2)
    CHECK (revenue_loss_per_hour_kzt IS NULL OR revenue_loss_per_hour_kzt BETWEEN 0 AND 999999999999999.99),
  data_loss_cost_per_hour_kzt numeric(18,2)
    CHECK (data_loss_cost_per_hour_kzt IS NULL OR data_loss_cost_per_hour_kzt BETWEEN 0 AND 999999999999999.99),
  incident_fixed_cost_kzt numeric(18,2)
    CHECK (incident_fixed_cost_kzt IS NULL OR incident_fixed_cost_kzt BETWEEN 0 AND 999999999999999.99),
  rto_breach_penalty_kzt numeric(18,2)
    CHECK (rto_breach_penalty_kzt IS NULL OR rto_breach_penalty_kzt BETWEEN 0 AND 999999999999999.99),
  is_synthetic boolean NOT NULL DEFAULT false,
  row_version integer NOT NULL DEFAULT 1 CHECK (row_version > 0),
  updated_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (service_id, model_id) REFERENCES business_service(id, model_id) ON DELETE CASCADE,
  FOREIGN KEY (model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (updated_by, organization_id) REFERENCES app_user(id, organization_id)
);

CREATE INDEX business_service_financials_model_idx ON business_service_financials (model_id);

CREATE TABLE control_set_financials (
  control_set_id uuid PRIMARY KEY,
  model_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  currency char(3) NOT NULL DEFAULT 'KZT' CHECK (currency = 'KZT'),
  implementation_cost_kzt numeric(18,2)
    CHECK (implementation_cost_kzt IS NULL OR implementation_cost_kzt BETWEEN 0 AND 999999999999999.99),
  annual_maintenance_kzt numeric(18,2)
    CHECK (annual_maintenance_kzt IS NULL OR annual_maintenance_kzt BETWEEN 0 AND 999999999999999.99),
  is_synthetic boolean NOT NULL DEFAULT false,
  row_version integer NOT NULL DEFAULT 1 CHECK (row_version > 0),
  updated_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (control_set_id, model_id) REFERENCES control_set(id, model_id) ON DELETE CASCADE,
  FOREIGN KEY (control_set_id, organization_id) REFERENCES control_set(id, organization_id) ON DELETE CASCADE,
  FOREIGN KEY (updated_by, organization_id) REFERENCES app_user(id, organization_id)
);

CREATE INDEX control_set_financials_model_idx ON control_set_financials (model_id);

-- ------------------------------------------------------------------ guards
CREATE FUNCTION financials_row_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_keys text[]; v_key text;
BEGIN
 IF TG_TABLE_NAME = 'business_service_financials' THEN
  v_keys := ARRAY['service_id', 'model_id', 'organization_id', 'currency', 'created_at'];
 ELSIF TG_TABLE_NAME = 'control_set_financials' THEN
  v_keys := ARRAY['control_set_id', 'model_id', 'organization_id', 'currency', 'created_at'];
 ELSE
  RAISE EXCEPTION 'financials_row_guard is not defined for table %', TG_TABLE_NAME USING ERRCODE = 'check_violation';
 END IF;

 FOREACH v_key IN ARRAY v_keys LOOP
  IF (to_jsonb(NEW) -> v_key) IS DISTINCT FROM (to_jsonb(OLD) -> v_key) THEN
   RAISE EXCEPTION '% of % cannot be changed', v_key, TG_TABLE_NAME USING ERRCODE = 'check_violation';
  END IF;
 END LOOP;

 IF NEW.row_version IS DISTINCT FROM OLD.row_version + 1 THEN
  RAISE EXCEPTION 'row_version of % must grow by exactly 1', TG_TABLE_NAME USING ERRCODE = 'check_violation';
 END IF;

 NEW.updated_at := clock_timestamp();
 RETURN NEW;
END $$;

CREATE FUNCTION financials_model_not_archived() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM infrastructure_model WHERE id = NEW.model_id AND status::text = 'archived') THEN
  RAISE EXCEPTION 'financial parameters of an archived model cannot be written' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION financials_row_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION financials_model_not_archived() FROM PUBLIC;

CREATE TRIGGER trg_business_service_financials_row_guard BEFORE UPDATE ON business_service_financials
 FOR EACH ROW EXECUTE FUNCTION financials_row_guard();
CREATE TRIGGER trg_business_service_financials_model_state BEFORE INSERT OR UPDATE ON business_service_financials
 FOR EACH ROW EXECUTE FUNCTION financials_model_not_archived();
CREATE TRIGGER trg_control_set_financials_row_guard BEFORE UPDATE ON control_set_financials
 FOR EACH ROW EXECUTE FUNCTION financials_row_guard();
CREATE TRIGGER trg_control_set_financials_model_state BEFORE INSERT OR UPDATE ON control_set_financials
 FOR EACH ROW EXECUTE FUNCTION financials_model_not_archived();

GRANT SELECT, INSERT, UPDATE ON business_service_financials, control_set_financials TO aegis_app;

-- ------------------------------------------------------------------ risk frequencies
ALTER TABLE risk_assessment
  ADD COLUMN annual_frequency numeric(12,4)
    CONSTRAINT risk_assessment_annual_frequency_check
    CHECK (annual_frequency IS NULL OR annual_frequency BETWEEN 0 AND 1000),
  ADD COLUMN residual_annual_frequency numeric(12,4)
    CONSTRAINT risk_assessment_residual_annual_frequency_check
    CHECK (residual_annual_frequency IS NULL OR residual_annual_frequency BETWEEN 0 AND 1000),
  ADD CONSTRAINT risk_assessment_residual_frequency_needs_residual_check
    CHECK (residual_annual_frequency IS NULL OR residual_likelihood IS NOT NULL);

INSERT INTO schema_migrations(version, description)
 VALUES ('0018', 'FIN-1.0: financial parameters of business services and control sets (KZT), risk assessment annual frequencies')
 ON CONFLICT (version) DO NOTHING;
COMMIT;
