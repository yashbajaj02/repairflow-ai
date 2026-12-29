-- Add simulated offers to the existing RepairFlow schemas. No existing records change.
DO $migration$
DECLARE
  ns text;
  role_name text;
BEGIN
  FOR ns IN SELECT nspname FROM pg_namespace
    WHERE nspname IN ('repairflow','rf_scenarios','rf_public_0','rf_public_1','rf_public_2','rf_public_3',
      'rf_public_case_0','rf_public_case_1','rf_public_case_2','rf_public_case_3')
  LOOP
    EXECUTE format('CREATE TABLE IF NOT EXISTS %I.slot_offers (
      visit_id text PRIMARY KEY REFERENCES %I.visits(id),
      waiting_id text NOT NULL REFERENCES %I.waiting_list(id),
      slot_id text NOT NULL REFERENCES %I.slots(id),
      status text NOT NULL CHECK (status IN (''pending'',''accepted'',''rejected'',''expired'')),
      expires_at timestamptz NOT NULL, decided_at timestamptz)', ns, ns, ns, ns);
    EXECUTE format('CREATE UNIQUE INDEX IF NOT EXISTS one_pending_offer_per_slot ON %I.slot_offers(slot_id) WHERE status=''pending''', ns);
    EXECUTE format('REVOKE ALL ON %I.slot_offers FROM PUBLIC', ns);
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
        EXECUTE format('REVOKE ALL ON %I.slot_offers FROM %I', ns, role_name);
      END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='repairflow_runtime') THEN
      EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE,TRUNCATE ON %I.slot_offers TO repairflow_runtime', ns);
    END IF;
  END LOOP;
END $migration$;
