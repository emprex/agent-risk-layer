#!/usr/bin/env node
// ENK-TICKET release preflight: READ ONLY. Never applies SQL, edits the ledger,
// creates a backup or silently restores historical migration sources.
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {readFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import pg from 'pg';
import {
  readMigrationManifest,readAppliedPsaSources,auditMigrationContinuity
} from './enkyron-business-migration-preflight.mjs';
import {HISTORICAL} from './enkyron-enk08-history-021-audit.mjs';

const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
export const TICKET_MIGRATIONS=Object.freeze([
  ['126_enkyron_ticket_categories.sql','93222b0a440d27275559ec95183623907591515d'],
  ['127_enkyron_ticket_archive_restore.sql','230d230170adbc33b0c6ec55da1947c2a0de4a66'],
  ['128_enkyron_work_note_drafts.sql','127f320021cadf22a2bc92b35f43d7f4210e4377']
]);
const REQUIRED_TABLES=Object.freeze([
  'arl_workbench_tickets','arl_workbench_ticket_events',
  'arl_workbench_notes','enkyron_ticket_triage_reviews'
]);
const REQUIRED_CONSTRAINTS=Object.freeze([
  'enkyron_ticket_triage_reviews_request_type_check',
  'enkyron_ticket_triage_reviews_review_note_check',
  'arl_workbench_ticket_events_event_type_check'
]);

function same(a,b) {
  return a.length===b.length && [...a].sort().every((x,i)=>x===[...b].sort()[i]);
}

/** Synthetic-review function; the raw database rows never enter GitHub output. */
export function assessTicketMigrationSafety({
  continuity,archive021LedgerMatches,sourceBlobsPinned,
  tables,constraints,draftTablePresent,targetLedgerPresent
}) {
  if(!continuity || !Array.isArray(tables) || !Array.isArray(constraints) ||
     !Array.isArray(targetLedgerPresent))throw new Error('Invalid ticket migration preflight inputs');
  const issues=[];
  if(!archive021LedgerMatches)issues.push('historical 021 provenance or ledger checksum not verified');
  if(!sourceBlobsPinned)issues.push('ticket migration sources differ from reviewed Git blobs');
  if(!same(continuity.missing_source,[HISTORICAL.version]))
    issues.push('unexpected missing migration sources');
  if(continuity.checksum_mismatch?.length)
    issues.push('applied migration source/checksum mismatch');
  const targets=TICKET_MIGRATIONS.map(x=>x[0]);
  if(!same(continuity.pending,targets))
    issues.push('pending migrations differ from ENK-TICKET 126–128');
  if(targetLedgerPresent.length)
    issues.push('partially/previously registered ENK-TICKET migration; reconcile without writes');
  if(draftTablePresent)
    issues.push('Work Note draft table present without verified migration receipt');
  for(const table of REQUIRED_TABLES)if(!tables.includes(table))
    issues.push('missing dependency table: '+table);
  for(const constraint of REQUIRED_CONSTRAINTS)if(!constraints.includes(constraint))
    issues.push('missing baseline constraint: '+constraint);
  return {
    database_write_performed:false, historical_source_restored:false,
    release_approved:false,
    reviewed_target_migrations:targets,
    all_other_pending_excluded:continuity.pending?.length===3,
    plan_ready_for_review:issues.length===0, issues
  };
}

async function checkPinnedSources() {
  const files=[];
  let pinned=true;
  for(const [filename,blob] of TICKET_MIGRATIONS){
    const relative='migrations/'+filename;
    const actual=execFileSync('git',['hash-object','--',relative],{
      cwd:ROOT,encoding:'utf8',timeout:7000
    }).trim();
    const bytes=await readFile(path.join(ROOT,relative));
    if(actual!==blob)pinned=false;
    files.push({name:filename,sha256:createHash('sha256').update(bytes).digest('hex')});
  }
  return {pinned,files};
}

export async function preflightTicketMigrations(){
  const actor=os.userInfo().username;
  if(process.getuid?.()===0)throw new Error('STOP: must run as normal desktop operator, not root');
  const source=await readMigrationManifest();
  const verified=await checkPinnedSources();
  const db=new pg.Client({
    host:'/var/run/postgresql',port:5432,user:actor,database:'arl_local',
    connectionTimeoutMillis:5000,
    options:'-c default_transaction_read_only=on -c statement_timeout=5000'
  });
  await db.connect();
  let begun=false;
  try{
    await db.query('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
    begun=true;
    const identity=(await db.query(
      "SELECT current_database() AS database,current_user AS actor,"+
      "current_setting('port') AS port,"+
      "current_setting('transaction_read_only') AS read_only"
    )).rows[0];
    if(identity?.database!=='arl_local' || identity?.actor!==actor ||
       identity?.port!=='5432' || identity?.read_only!=='on')
      throw new Error('STOP: unexpected PostgreSQL identity or read/write state');
    const ledger=(await db.query('SELECT version,checksum FROM schema_migrations')).rows;
    const managed=await readAppliedPsaSources(ledger);
    const continuity=auditMigrationContinuity([...source,...managed],ledger);
    const map=new Map(ledger.map(x=>[x.version,x.checksum]));
    const archivesMatch=map.get(HISTORICAL.version)===HISTORICAL.sha256;
    const targetLedgerPresent=TICKET_MIGRATIONS.map(([n])=>n).filter(n=>map.has(n));
    const present=(await db.query(
      "SELECT c.relname FROM pg_catalog.pg_class c "+
      "JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "+
      "WHERE n.nspname='public' AND c.relkind IN ('r','p') "+
      "AND c.relname=ANY($1::text[])",
      [[...REQUIRED_TABLES,'enkyron_ticket_note_drafts']]
    )).rows.map(x=>x.relname);
    const constraints=(await db.query(
      "SELECT c.conname FROM pg_catalog.pg_constraint c "+
      "JOIN pg_catalog.pg_class t ON t.oid=c.conrelid "+
      "JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace "+
      "WHERE n.nspname='public' AND c.conname=ANY($1::text[])",
      [REQUIRED_CONSTRAINTS]
    )).rows.map(x=>x.conname);
    const review=assessTicketMigrationSafety({
      continuity,archive021LedgerMatches:archivesMatch,
      sourceBlobsPinned:verified.pinned,
      tables:present,constraints,
      draftTablePresent:present.includes('enkyron_ticket_note_drafts'),
      targetLedgerPresent
    });
    await db.query('COMMIT');
    begun=false;
    return {
      database:identity.database,actor:identity.actor,read_only:true,
      applied_records:ledger.length,continuity,
      target_sha256:verified.files, ...review
    };
  }finally{
    if(begun)await db.query('ROLLBACK').catch(()=>{});
    await db.end();
  }
}
const THIS=fileURLToPath(import.meta.url);
if(process.argv[1]&&path.resolve(process.argv[1])===THIS){
  if(process.argv.length!==3 || process.argv[2]!=='--check'){
    console.error('Usage: node scripts/enkyron-ticket-schema-preflight.mjs --check');
    process.exitCode=2;
  }else{
    preflightTicketMigrations().then(r=>{
      console.log(JSON.stringify(r,null,2));
      console.log(r.plan_ready_for_review
        ? 'ENK-TICKET PREFLIGHT: READY FOR BACKUP + RESTORE REHEARSAL (NOT DEPLOYMENT)'
        : 'ENK-TICKET PREFLIGHT: STOP — REVIEW CATALOG');
      if(!r.plan_ready_for_review)process.exitCode=2;
    }).catch(err=>{
      console.error('ENK-TICKET PREFLIGHT: STOP — '+String(err?.message||err));
      process.exitCode=2;
    });
  }
}
