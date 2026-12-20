import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {
  assessTicketMigrationSafety,TICKET_MIGRATIONS
} from '../scripts/enkyron-ticket-schema-preflight.mjs';

const targets=TICKET_MIGRATIONS.map(x=>x[0]);
const catalog=[
  'arl_workbench_tickets','arl_workbench_ticket_events',
  'arl_workbench_notes','enkyron_ticket_triage_reviews'
];
const constraints=[
  'enkyron_ticket_triage_reviews_request_type_check',
  'enkyron_ticket_triage_reviews_review_note_check',
  'arl_workbench_ticket_events_event_type_check'
];
function baseline(changes={}){
  return {
    continuity:{
      missing_source:['021_paid_assessment_remediation_scope.sql'],
      checksum_mismatch:[],pending:targets
    },
    archive021LedgerMatches:true,sourceBlobsPinned:true,
    tables:catalog,constraints,
    draftTablePresent:false,targetLedgerPresent:[],
    ...changes
  };
}
test('ENK-TICKET: exact historical provenance and only pending 126–128 permit planning, not deployment',()=>{
  const p=assessTicketMigrationSafety(baseline());
  assert.equal(p.plan_ready_for_review,true);
  assert.equal(p.release_approved,false);
  assert.equal(p.database_write_performed,false);
  assert.equal(p.historical_source_restored,false);
  assert.deepEqual(p.reviewed_target_migrations,targets);
});
test('ENK-TICKET: unknown migration source is never silently reconciled',()=>{
  for(const missing of [[],['021_paid_assessment_remediation_scope.sql','020_missing.sql']]){
    const p=assessTicketMigrationSafety(baseline({
      continuity:{...baseline().continuity,missing_source:missing}
    }));
    assert.equal(p.plan_ready_for_review,false);
    assert.match(p.issues.join(' '),/unexpected missing migration/);
  }
});
test('ENK-TICKET: unrelated pending migration and checksum drift fail closed',()=>{
  for(const changed of [
    {continuity:{...baseline().continuity,pending:[...targets,'129_unrelated.sql']}},
    {continuity:{...baseline().continuity,checksum_mismatch:['064_enkyron_ticket_assignment_archive.sql']}},
    {archive021LedgerMatches:false},{sourceBlobsPinned:false}
  ]){
    const p=assessTicketMigrationSafety(baseline(changed));
    assert.equal(p.plan_ready_for_review,false);
    assert.ok(p.issues.length);
  }
});
test('ENK-TICKET: partial installation, unexpected table, missing baseline dependency stop planning',()=>{
  for(const change of [
    {targetLedgerPresent:[targets[0]]},
    {draftTablePresent:true},
    {tables:catalog.slice(1)},
    {constraints:constraints.slice(1)}
  ])assert.equal(assessTicketMigrationSafety(baseline(change)).plan_ready_for_review,false);
});
test('ENK-TICKET: preflight cannot apply migrations, launch runner, or modify ledger',()=>{
  const p=readFileSync(new URL('../scripts/enkyron-ticket-schema-preflight.mjs',import.meta.url),'utf8');
  assert.match(p,/BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY/);
  assert.match(p,/default_transaction_read_only=on/);
  assert.match(p,/current_database\(\)/);
  assert.match(p,/hash-object/);
  assert.match(p,/HISTORICAL\.sha256/);
  assert.match(p,/process\.argv\[2\]!=='--check'/);
  assert.doesNotMatch(p,/runMigrations\(|INSERT INTO schema_migrations|ALTER TABLE|DROP TABLE|CREATE TABLE/);
});
