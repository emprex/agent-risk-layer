import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {
  reviewTicketInstallerLedger,recordsPreserved
} from '../scripts/enkyron-ticket-install.mjs';
import {TICKET_MIGRATIONS}
  from '../scripts/enkyron-ticket-schema-preflight.mjs';
import {HISTORICAL}
  from '../scripts/enkyron-enk08-history-021-audit.mjs';

const names=TICKET_MIGRATIONS.map(x=>x[0]);
const files=names.map((name,i)=>({name,sha256:String(i).repeat(64)}));
const ledger=[
  {version:HISTORICAL.version,checksum:HISTORICAL.sha256},
  {version:'063_assessment_workbench_tickets.sql',checksum:'b'.repeat(64)}
];
const source=[
  {version:'063_assessment_workbench_tickets.sql',checksum:'b'.repeat(64)},
  ...files.map(x=>({version:x.name,checksum:x.sha256}))
];
const baseline=()=>[ledger.map(x=>({...x})),source.map(x=>({...x})),[],files];

test('ENK-TICKET installer only targets 126–128 and accepts known absent historic 021',()=>{
  const r=reviewTicketInstallerLedger(...baseline());
  assert.deepEqual(r.pending,names);
  assert.equal(r.applied_count,2);
});

test('ENK-TICKET install rejects missing provenance, unrelated work, checksum drift and partial receipts',()=>{
  const cases=[
    ([a,b,c,f])=>[a.filter(x=>x.version!==HISTORICAL.version),b,c,f],
    ([a,b,c,f])=>[a.map(x=>x.version===HISTORICAL.version?
      {...x,checksum:'f'.repeat(64)}:x),b,c,f],
    ([a,b,c,f])=>[a,[...b,{version:'129_other.sql',checksum:'a'.repeat(64)}],c,f],
    ([a,b,c,f])=>[[...a,{version:names[0],checksum:files[0].sha256}],b,c,f],
    ([a,b,c,f])=>[a.map(x=>x.version==='063_assessment_workbench_tickets.sql'
      ? {...x,checksum:'c'.repeat(64)} : x),b,c,f],
    ([a,b,c,f])=>[a,b,c,f.slice(0,2)]
  ];
  for(const alter of cases)
    assert.throws(()=>reviewTicketInstallerLedger(...alter(baseline())),
      /ENK-TICKET INSTALL STOP/);
});

test('ENK-TICKET no ticket/notes/event/triage count may change',()=>{
  const a={
    arl_workbench_tickets:'10',arl_workbench_notes:'7',
    arl_workbench_ticket_events:'14',enkyron_ticket_triage_reviews:'3'
  };
  assert.equal(recordsPreserved(a,{...a}),true);
  for(const key of Object.keys(a))
    assert.equal(recordsPreserved(a,{...a,[key]:'200'}),false);
});

test('ENK-TICKET installer cannot run without one explicit operator confirmation',()=>{
  const body=readFileSync(new URL('../scripts/enkyron-ticket-install.mjs',import.meta.url),'utf8');
  assert.match(body,/process\.stdin\.isTTY/);
  assert.match(body,/INSTALL ENK-TICKET 126-128/g);
  assert.match(body,/pg_virtualenv/);
  assert.match(body,/REHEARSAL_PORT=55477/);
  assert.match(body,/PG_CLUSTER_CONF_ROOT/);
  assert.match(body,/PGVERSION!=='17'/);
  assert.match(body,/\.by_pg_virtualenv/);
  assert.match(body,/fs\.realpathSync\(state\.data_dir\)!==expectedData/);
  assert.doesNotMatch(body,/process\.env\.PGCLUSTER\|\|/);
  assert.match(body,/pg_restore/);
  assert.match(body,/--single-transaction/);
  assert.match(body,/await rehearseBackup\(backup\)/);
  assert.match(body,/mode==='--rehearse'/);
  assert.match(body,/async function rehearseOnly\(\)/);
  assert.match(body,/async function fileSha256\(file\)/);
  assert.match(body,/createReadStream\(file/);
  assert.match(body,/No production migration executed/);
  assert.match(body,/await preflightTicketMigrations\(\)/);
  assert.match(body,/pg_advisory_xact_lock/);
  assert.match(body,/await client\.query\('ROLLBACK'\)/);
  assert.match(body,/await client\.query\('COMMIT'\)/);
  assert.match(body,/mode==='--check'/);
  assert.doesNotMatch(body,/runMigrations\(|DROP\s+DATABASE\s+arl_local|ALTER\s+TABLE\s+arl_workbench_tickets/i);
});

test('ENK-TICKET no generic or unrelated SQL ever appears in migration installer',()=>{
  const s=readFileSync(new URL('../scripts/enkyron-ticket-install.mjs',import.meta.url),'utf8');
  assert.match(s,/reviewedSources\(\)/);
  assert.match(s,/TICKET_MIGRATIONS\.map/);
  assert.match(s,/ALLOWED_SQL_SHA/);
  assert.match(s,/SHA-256/);
  assert.match(s,/default_transaction_read_only=on/);
  assert.doesNotMatch(s,/INSERT INTO (arl_workbench_notes|arl_workbench_tickets)|DELETE FROM (arl_workbench_notes|arl_workbench_ticket_events)/);
});
