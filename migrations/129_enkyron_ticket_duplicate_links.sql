-- ENK-SOC-03 duplicate evidence linkage: append-only audit, no ticket auto-closure.
-- The entry is an operator-attested review, NOT independent proof of telemetry.
-- No existing ticket, note or incident records are modified by this migration.
CREATE TABLE enkyron_ticket_duplicate_links (
  id UUID PRIMARY KEY,
  primary_ticket_id TEXT NOT NULL REFERENCES arl_workbench_tickets(id) ON DELETE RESTRICT,
  duplicate_ticket_id TEXT NOT NULL REFERENCES arl_workbench_tickets(id) ON DELETE RESTRICT,
  source_event_id TEXT NOT NULL CHECK (source_event_id ~ '^[A-Za-z0-9_.:-]{1,120}$'),
  verified_owner_id TEXT NOT NULL CHECK (verified_owner_id ~ '^[A-Za-z0-9_.:-]{1,120}$'),
  scope_digest TEXT NOT NULL CHECK (scope_digest ~ '^[a-f0-9]{64}$'),
  primary_source_reference TEXT NOT NULL CHECK (length(btrim(primary_source_reference)) BETWEEN 12 AND 500),
  duplicate_source_reference TEXT NOT NULL CHECK (length(btrim(duplicate_source_reference)) BETWEEN 12 AND 500),
  CHECK (primary_source_reference <> duplicate_source_reference),
  rationale TEXT NOT NULL CHECK (length(btrim(rationale)) BETWEEN 30 AND 1000),
  recorded_by TEXT NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 80),
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (primary_ticket_id <> duplicate_ticket_id),
  UNIQUE (duplicate_ticket_id)
);
CREATE INDEX enkyron_ticket_duplicate_links_primary
  ON enkyron_ticket_duplicate_links(primary_ticket_id);
CREATE TRIGGER enkyron_ticket_duplicate_links_immutable
  BEFORE UPDATE OR DELETE ON enkyron_ticket_duplicate_links
  FOR EACH ROW EXECUTE FUNCTION enkyron_crm_events_immutable();
