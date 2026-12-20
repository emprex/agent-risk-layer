-- ENK-TICKET-06: recoverable, per-ticket per-local-operator unsent Work Note.
-- A draft is NOT an official Work Note, security verdict, or audit event.
-- The existing arl_workbench_notes and ticket_events tables are unchanged.
CREATE TABLE IF NOT EXISTS enkyron_ticket_note_drafts (
  ticket_id TEXT NOT NULL REFERENCES arl_workbench_tickets(id) ON DELETE RESTRICT,
  operator TEXT NOT NULL CHECK (operator ~ '^[A-Za-z0-9_.-]{1,120}$'),
  body TEXT NOT NULL CHECK (char_length(body) <= 12000),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (ticket_id, operator)
);
CREATE INDEX IF NOT EXISTS idx_enkyron_ticket_note_drafts_recent
  ON enkyron_ticket_note_drafts (operator, updated_at DESC);
