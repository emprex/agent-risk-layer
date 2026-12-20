-- ENK-TICKET-01: extend business request categories without rewriting historical reviews.
-- The existing assessment_request key remains canonical for Security Assessment.
-- Preserve append-only review history and its immutability trigger.
ALTER TABLE enkyron_ticket_triage_reviews
  DROP CONSTRAINT IF EXISTS enkyron_ticket_triage_reviews_request_type_check;
ALTER TABLE enkyron_ticket_triage_reviews
  ADD CONSTRAINT enkyron_ticket_triage_reviews_request_type_check
  CHECK (request_type IN (
    'commercial_question','assessment_request','security_incident',
    'support_request','change_request','consultation',
    'internal_training','internal_project','research_development',
    'security_investigation','false_positive_investigation',
    'internal_administration','other'
  ));

-- Routine internal requests may have an empty rationale; other tickets still
-- require 30 characters. Longer authored notes are permitted for all types.
ALTER TABLE enkyron_ticket_triage_reviews
  DROP CONSTRAINT IF EXISTS enkyron_ticket_triage_reviews_review_note_check;
ALTER TABLE enkyron_ticket_triage_reviews
  ADD CONSTRAINT enkyron_ticket_triage_reviews_review_note_check
  CHECK (
    length(btrim(review_note)) <= 2000
    AND (
      request_type IN (
        'internal_training','internal_project','research_development',
        'internal_administration'
      )
      OR length(btrim(review_note)) >= 30
    )
  );
