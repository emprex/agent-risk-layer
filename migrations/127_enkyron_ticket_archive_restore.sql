-- ENK-TICKET-09: reversible archival without deleting tickets or evidence.
-- Existing 064 archived records remain unchanged. Restores record an
-- append-only event; archive and restore never remove historical events.
ALTER TABLE arl_workbench_ticket_events
  DROP CONSTRAINT IF EXISTS arl_workbench_ticket_events_event_type_check;

ALTER TABLE arl_workbench_ticket_events
  ADD CONSTRAINT arl_workbench_ticket_events_event_type_check
  CHECK (event_type IN (
    'created','status_changed','note_added',
    'assigned','unassigned','archived','restored'
  ));
