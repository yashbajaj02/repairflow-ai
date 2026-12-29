CREATE TABLE IF NOT EXISTS customers (
  id text PRIMARY KEY, name text NOT NULL, address text NOT NULL,
  opted_out boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS technicians (id text PRIMARY KEY, name text NOT NULL);
CREATE TABLE IF NOT EXISTS slots (
  id text PRIMARY KEY, technician_id text NOT NULL REFERENCES technicians,
  starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
  UNIQUE (technician_id, starts_at), UNIQUE (id, technician_id, starts_at),
  CHECK (ends_at > starts_at)
);
CREATE TABLE IF NOT EXISTS visits (
  id text PRIMARY KEY, customer_id text NOT NULL REFERENCES customers,
  status text NOT NULL CHECK (status IN ('booked','confirmed','cancelled','reschedule_needed'))
);
CREATE TABLE IF NOT EXISTS schedule (
  slot_id text PRIMARY KEY, technician_id text NOT NULL, starts_at timestamptz NOT NULL,
  visit_id text NOT NULL UNIQUE REFERENCES visits,
  FOREIGN KEY (slot_id, technician_id, starts_at) REFERENCES slots(id, technician_id, starts_at),
  UNIQUE (technician_id, starts_at)
);
CREATE TABLE IF NOT EXISTS waiting_list (
  id text PRIMARY KEY, customer_id text NOT NULL REFERENCES customers,
  priority integer NOT NULL UNIQUE, status text NOT NULL DEFAULT 'waiting'
    CHECK (status IN ('waiting','promoted','opted_out'))
);
CREATE TABLE IF NOT EXISTS slot_offers (
  visit_id text PRIMARY KEY REFERENCES visits,
  waiting_id text NOT NULL REFERENCES waiting_list,
  slot_id text NOT NULL REFERENCES slots,
  status text NOT NULL CHECK (status IN ('pending','accepted','rejected','expired')),
  expires_at timestamptz NOT NULL,
  decided_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_offer_per_slot ON slot_offers(slot_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS call_responses (
  event_id text PRIMARY KEY, visit_id text NOT NULL REFERENCES visits,
  transcript text NOT NULL, result jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS outbox (
  event_id text PRIMARY KEY REFERENCES call_responses, document jsonb NOT NULL,
  delivered boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS review_items (
  event_id text PRIMARY KEY REFERENCES call_responses,
  visit_id text NOT NULL REFERENCES visits, reason text NOT NULL,
  resolved_by text REFERENCES call_responses
);
CREATE TABLE IF NOT EXISTS usage_limits (
  bucket text PRIMARY KEY, count integer NOT NULL, expires_at timestamptz NOT NULL
);
