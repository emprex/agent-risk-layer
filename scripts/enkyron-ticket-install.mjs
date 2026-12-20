#!/usr/bin/env node
// ENK-TICKET explicit, narrow installer. NEVER invoke the generic migration runner.
// --check: read-only; --apply: one human confirmation, private full backup,
// real restore to a throw-away Debian PostgreSQL cluster and atomic 126-128.
// No Mail, CRM, PSA, identity, historical 021 or ticket records are rewritten.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync,execFileSync} from 'node:child_process';
import {createInterface} from 'node:readline/promises';
import {fileURLToPath} from 'node:url';
import pg from 'pg';
import {preflightTicketMigrations,TICKET_MIGRATIONS}
  from './enkyron-ticket-schema-preflight.mjs';
import {HISTORICAL} from './enkyron-enk08-history-021-audit.mjs';
import {
  readMigrationManifest,readAppliedPsaSources,auditMigrationContinuity
} from './enkyron-business-migration-preflight.mjs';

const THIS=fileURLToPath(import.meta.url);
const ROOT=path.resolve(path.dirname(THIS),'..');
const LOCK_ID=814720260;
const REHEARSAL_PORT=55477; // PGPORT must be forced; pg_virtualenv may default to 5432!
const REHEARSAL_DB='enkyron_ticket_rehearsal';
const ALLOWED_SQL_SHA=Object.freeze([
  '5cf4aab63e2f662916abe9f31411cd2ff50a73d3d39d4dfbcefde6528f9197b4',
  '6e51403b10c49c088c0395adb279070c77e5d0f7ef851ed82d4a61e323e3330c',
  'e6217dc6e49e5d0c923a28b266ee58201a5767a12103a0450dce82bb4e8d2d1c'
]);
const TABLE_COUNTS=Object.freeze([
  'arl_workbench_tickets','arl_workbench_notes',
  'arl_workbench_ticket_events','enkyron_ticket_triage_reviews'
]);
const fail=message=>{throw new Error('ENK-TICKET INSTALL STOP: '+message);};
const sha256=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
async function fileSha256(file) {
  const hash=crypto.createHash('sha256');
  for await (const chunk of fs.createReadStream(file,{highWaterMark:1024*1024}))
    hash.update(chunk);
  return hash.digest('hex');
}

export function reviewTicketInstallerLedger(applied,source,managed,files) {
  if(!Array.isArray(applied)||!Array.isArray(source)||
     !Array.isArray(managed)||!Array.isArray(files))fail('invalid migration ledger review');
  const manifest=auditMigrationContinuity([...source,...managed],applied);
  const targets=TICKET_MIGRATIONS.map(x=>x[0]);
  const expected=new Map(files.map(x=>[x.name,x.sha256]));
  const ledger=new Map(applied.map(x=>[x.version,x.checksum]));
  const same=(left,right)=>left.length===right.length&&
    [...left].sort().every((x,i)=>x===[...right].sort()[i]);
  if(!same(manifest.missing_source,[HISTORICAL.version])||
     ledger.get(HISTORICAL.version)!==HISTORICAL.sha256||
     manifest.checksum_mismatch.length||
     !same(manifest.pending,targets))
    fail('unexpected migration history, checksum drift or unrelated pending SQL');
  if(targets.some(name=>ledger.has(name) || !expected.has(name)))
    fail('partial, unreviewed or already applied ticket migration');
  return {applied_count:applied.length,pending:targets};
}

function reviewedSources(){
  return TICKET_MIGRATIONS.map(([name,expectedBlob],i)=>{
    const rel='migrations/'+name;
    const actualBlob=execFileSync('git',['hash-object','--',rel],{
      cwd:ROOT,encoding:'utf8',timeout:7000
    }).trim();
    if(actualBlob!==expectedBlob)fail('unreviewed migration Git blob: '+name);
    const content=fs.readFileSync(path.join(ROOT,rel));
    const digest=sha256(content);
    if(digest!==ALLOWED_SQL_SHA[i])fail('unreviewed migration SHA-256: '+name);
    return {name,content:content.toString('utf8'),sha256:digest};
  });
}

async function tableCounts(db) {
  const counts={};
  for(const name of TABLE_COUNTS) {
    const row=(await db.query('SELECT COUNT(*)::bigint AS total FROM public.'+name)).rows[0];
    counts[name]=String(row.total);
  }
  return counts;
}
export function recordsPreserved(before,after) {
  return TABLE_COUNTS.every(x=>before[x]===after[x]);
}

async function verifyReadyInsideLock(client,files){
  const identity=(await client.query(
    "SELECT current_database() AS db,current_user AS actor,"+
    "current_setting('port') AS port"
  )).rows[0];
  if(identity?.db!=='arl_local'||identity?.actor!==os.userInfo().username||
     identity?.port!=='5432')
    fail('unexpected live PostgreSQL identity during locked migration');
  const applied=(await client.query('SELECT version,checksum FROM schema_migrations')).rows;
  const source=await readMigrationManifest();
  const managed=await readAppliedPsaSources(applied);
  return reviewTicketInstallerLedger(applied,source,managed,files);
}

async function applyThreeInTransaction(client,files) {
  for(const file of files) {
    await client.query(file.content);
    await client.query(
      'INSERT INTO schema_migrations(version,checksum) VALUES($1,$2)',
      [file.name,file.sha256]
    );
  }
  const ledger=(await client.query(
    'SELECT version,checksum FROM schema_migrations WHERE version=ANY($1::text[])',
    [files.map(f=>f.name)]
  )).rows;
  if(ledger.length!==files.length ||
     ledger.some(x=>files.find(f=>f.name===x.version)?.sha256!==x.checksum))
    fail('ticket migration ledger verification failed inside transaction');
  const draft=(await client.query(
    "SELECT to_regclass('public.enkyron_ticket_note_drafts') AS table_name"
  )).rows[0]?.table_name;
  if(!draft)fail('Work Note draft table missing after migration');
  const checks=(await client.query(
    "SELECT c.conname,pg_get_constraintdef(c.oid) AS definition "+
    "FROM pg_catalog.pg_constraint c WHERE c.conname=ANY($1::text[])",
    [[
      'enkyron_ticket_triage_reviews_request_type_check',
      'enkyron_ticket_triage_reviews_review_note_check',
      'arl_workbench_ticket_events_event_type_check'
    ]]
  )).rows;
  if(checks.length!==3 ||
     !checks.some(c=>c.conname.endsWith('request_type_check') &&
       c.definition.includes('internal_training')) ||
     !checks.some(c=>c.conname.endsWith('review_note_check') &&
       c.definition.includes('2000')) ||
     !checks.some(c=>c.conname.endsWith('event_type_check') &&
       c.definition.includes('restored')))
    fail('ticket migration constraints not verified');
}

function run(cmd,args,options={}){
  const x=spawnSync(cmd,args,{
    cwd:ROOT,timeout:180_000,encoding:'utf8',maxBuffer:4*1024*1024,
    stdio:['ignore','pipe','pipe'],...options
  });
  if(x.error||x.status!==0)fail(cmd+' failed; no live migrations executed');
  return x.stdout||'';
}

function requireRestoreTools() {
  // Fail before making a possibly large recovery archive if Debian's
  // throw-away cluster utility or pg_restore is unavailable.
  const virtual=spawnSync('pg_virtualenv',['-h'],{
    encoding:'utf8',timeout:5000,stdio:['ignore','pipe','pipe']
  });
  if(virtual.error)fail('pg_virtualenv is not installed; no backup created');
  const restore=spawnSync('pg_restore',['--version'],{
    encoding:'utf8',timeout:5000,stdio:['ignore','pipe','pipe']
  });
  if(restore.error||restore.status!==0)
    fail('pg_restore unavailable; no backup created');
}

async function backupLiveDatabase(operator) {
  const dir=path.join(os.homedir(),'.local','share','enkyron','backups');
  fs.mkdirSync(dir,{recursive:true,mode:0o700});
  const st=fs.lstatSync(dir);
  if(!st.isDirectory()||st.isSymbolicLink()||st.uid!==process.getuid()||
     (st.mode&0o077)!==0)
    fail('backup directory must be private and owned by current operator');
  const name='arl_local-before-enk-ticket-'+new Date().toISOString().replace(/[:.]/g,'-')+
    '-'+crypto.randomBytes(4).toString('hex')+'.dump';
  const file=path.join(dir,name);
  const fd=fs.openSync(file,'wx',0o600);
  fs.closeSync(fd);
  let complete=false;
  try {
    const env={...process.env,PGHOST:'/var/run/postgresql',PGPORT:'5432',
      PGUSER:operator,PGDATABASE:'arl_local',
      PGOPTIONS:'-c default_transaction_read_only=on -c statement_timeout=120000'};
    run('pg_dump',[
      '--format=custom','--no-owner','--no-privileges','--no-password',
      '--host=/var/run/postgresql','--port=5432','--username='+operator,
      '--dbname=arl_local','--file='+file
    ],{env,timeout:180000});
    const ready=fs.lstatSync(file);
    if(!ready.isFile()||ready.isSymbolicLink()||ready.nlink!==1||
       ready.uid!==process.getuid()||ready.size<1024)
      fail('backup archive is invalid');
    fs.chmodSync(file,0o600);
    const toc=run('pg_restore',['--list',file],{timeout:30000});
    if(toc.split('\n').filter(x=>x&&!x.startsWith(';')).length<10)
      fail('PostgreSQL archive listing is incomplete');
    const digest=await fileSha256(file);
    complete=true;
    return {file,archive_sha256:digest,bytes:ready.size};
  } finally {
    // Only an incomplete file created by this exact attempt may be discarded.
    if(!complete)fs.rmSync(file,{force:true});
  }
}

async function rehearseWorker(){
  if(process.env.ENK_TICKET_REHEARSAL!=='1'||
     process.env.PGPORT!==String(REHEARSAL_PORT)||
     process.env.PGVERSION!=='17')
    fail('restore rehearsal must run inside pinned PostgreSQL 17 pg_virtualenv');
  const host=process.env.PGHOST,port=Number(process.env.PGPORT);
  const user=process.env.PGUSER,backup=process.env.ENK_TICKET_ARCHIVE;
  const confRoot=process.env.PG_CLUSTER_CONF_ROOT;
  if(host!=='localhost' || user!==os.userInfo().username||
     !confRoot || !path.isAbsolute(confRoot) ||
     !confRoot.includes('pg_virtualenv.') ||
     !fs.existsSync(path.join(confRoot,'17','regress','.by_pg_virtualenv')))
    fail('restore worker missing PostgreSQL temporary-cluster marker');
  const expectedSha=process.env.ENK_TICKET_ARCHIVE_SHA;
  if(!host||!user||!backup||!path.isAbsolute(backup)||
     !/^[0-9a-f]{64}$/.test(expectedSha||'')||
     await fileSha256(backup)!==expectedSha)
    fail('missing or changed throw-away cluster backup context');
  const admin=new pg.Client({host,port,user,database:'postgres',
    connectionTimeoutMillis:5000});
  await admin.connect();
  try{
    const state=(await admin.query(
      "SELECT current_setting('data_directory') AS data_dir, "+
      "current_setting('port') AS port, current_database() AS database"
    )).rows[0];
    const expectedData=fs.realpathSync(
      path.join(path.dirname(confRoot),'data','17','regress')
    );
    if(!state?.data_dir || fs.realpathSync(state.data_dir)!==expectedData ||
       state.port!==String(REHEARSAL_PORT)||state.database!=='postgres')
      fail('restore target is not the marked throw-away PostgreSQL cluster');
    const existing=(await admin.query(
      'SELECT 1 FROM pg_database WHERE datname=$1',[REHEARSAL_DB]
    )).rows;
    if(existing.length)fail('restore rehearsal database already exists');
    await admin.query('CREATE DATABASE '+REHEARSAL_DB);
  }finally{await admin.end();}
  const restoreEnv={...process.env,PGHOST:host,PGPORT:String(port),
    PGUSER:user,PGDATABASE:REHEARSAL_DB};
  run('pg_restore',[
    '--no-owner','--no-privileges','--single-transaction','--exit-on-error',
    '--host='+host,'--port='+port,'--username='+user,
    '--dbname='+REHEARSAL_DB,backup
  ],{env:restoreEnv,timeout:180000});
  const client=new pg.Client({host,port,user,database:REHEARSAL_DB,
    connectionTimeoutMillis:5000});
  await client.connect();
  try{
    const before=await tableCounts(client);
    const migrations=reviewedSources();
    const expected=new Map(migrations.map(x=>[x.name,x.sha256]));
    const ledger=(await client.query('SELECT version,checksum FROM schema_migrations')).rows;
    if(ledger.length<100||ledger.some(x=>expected.has(x.version))||
       ledger.find(x=>x.version===HISTORICAL.version)?.checksum!==HISTORICAL.sha256)
      fail('restored database not the expected historic arl_local snapshot');
    // First rehearse the transactional rollback; this must leave no trace.
    await client.query('BEGIN');
    try{
      await applyThreeInTransaction(client,migrations);
    }finally{await client.query('ROLLBACK');}
    const absent=(await client.query(
      "SELECT to_regclass('public.enkyron_ticket_note_drafts') AS table_name"
    )).rows[0]?.table_name;
    if(absent)fail('rehearsal rollback left draft table behind');
    await client.query('BEGIN');
    try{
      await applyThreeInTransaction(client,migrations);
      if(!recordsPreserved(before,await tableCounts(client)))
        fail('restored ticket, note or event rows changed during migration');
      await client.query('COMMIT');
    }catch(err){await client.query('ROLLBACK').catch(()=>{});throw err;}
    if(!recordsPreserved(before,await tableCounts(client)))
      fail('restored ticket, note or event rows changed after commit');
    console.log('ENK-TICKET REHEARSAL: full PostgreSQL restore, rollback and 126-128 verified.');
  }finally{await client.end();}
}

async function rehearseBackup(backup) {
  const actual=await fileSha256(backup.file);
  if(actual!==backup.archive_sha256)fail('backup checksum changed');
  // Force non-production port: pg_virtualenv otherwise might use 5432.
  const env={...process.env,PGPORT:String(REHEARSAL_PORT),
    ENK_TICKET_REHEARSAL:'1',ENK_TICKET_ARCHIVE:backup.file,
    ENK_TICKET_ARCHIVE_SHA:backup.archive_sha256};
  run('pg_virtualenv',['-v','17',process.execPath,THIS,'--rehearsal-worker'],
    {env,timeout:240000});
}

// A non-deploying, independently observable rehearsal for the Debian operator.
// Creates only a private full recovery archive plus a temporary PostgreSQL 17
// restore. It performs no writes to arl_local or schema_migrations.
async function rehearseOnly(){
  if(process.getuid?.()===0 || process.env.CI==='true')
    fail('Debian operator only; never root or CI');
  const review=await preflightTicketMigrations();
  if(!review.plan_ready_for_review)
    fail('read-only preflight not ready; no backup made');
  reviewedSources();
  requireRestoreTools();
  const backup=await backupLiveDatabase(os.userInfo().username);
  await rehearseBackup(backup);
  console.log('ENK-TICKET rehearsal passed on a throw-away PostgreSQL 17 cluster. '+
    'No production migration executed. Private recovery archive retained: '+
    path.basename(backup.file));
}

async function applyLive(){
  if(process.getuid?.()===0||process.env.CI==='true')
    fail('interactive Debian operator only; never root or CI');
  const review=await preflightTicketMigrations();
  if(!review.plan_ready_for_review)
    fail('read-only preflight not ready; no changes made');
  const files=reviewedSources();
  if(!process.stdin.isTTY)fail('interactive confirmation required before backup or write');
  const rl=createInterface({input:process.stdin,output:process.stdout});
  let answer='';
  try{
    answer=await rl.question(
      'Back up arl_local, restore into a throw-away PostgreSQL 17 cluster, '+
      'test migration rollback, then apply ONLY ENK-TICKET 126-128? '+
      'Type INSTALL ENK-TICKET 126-128: '
    );
  }finally{rl.close();}
  if(answer!=='INSTALL ENK-TICKET 126-128')
    fail('operator did not confirm');
  requireRestoreTools();
  const backup=await backupLiveDatabase(os.userInfo().username);
  console.log('Private PostgreSQL backup created and archive listing verified. '+
    'It is not encrypted; protect the file with operating-system permissions.');
  await rehearseBackup(backup); // STRICT: an actual successful restore is mandatory.
  const secondReview=await preflightTicketMigrations();
  if(!secondReview.plan_ready_for_review)
    fail('database changed since backup rehearsal; production unchanged');
  const client=new pg.Client({host:'/var/run/postgresql',port:5432,
    database:'arl_local',user:os.userInfo().username,connectionTimeoutMillis:5000,
    options:'-c lock_timeout=3000 -c statement_timeout=30000'});
  await client.connect();
  let active=false;
  try{
    await client.query('BEGIN');
    active=true;
    await client.query('SELECT pg_advisory_xact_lock('+LOCK_ID+')');
    const locked=await verifyReadyInsideLock(client,files);
    if(locked.applied_count!==secondReview.applied_records)
      fail('concurrent migration ledger change');
    const before=await tableCounts(client);
    await applyThreeInTransaction(client,files);
    if(!recordsPreserved(before,await tableCounts(client)))
      fail('unexpected change to existing ticket, note, event or review counts');
    await client.query('COMMIT');
    active=false;
    console.log('ENK-TICKET 126-128 installed atomically; historic rows preserved. '+
      'Private recovery backup retained: '+path.basename(backup.file));
  } finally {
    if(active)await client.query('ROLLBACK').catch(()=>{});
    await client.end();
  }
}

async function main(){
  const mode=process.argv[2];
  if(process.argv.length!==3 || !['--check','--rehearse','--apply','--rehearsal-worker'].includes(mode))
    fail('usage: node scripts/enkyron-ticket-install.mjs --check | --rehearse | --apply');
  if(mode==='--rehearsal-worker'){
    await rehearseWorker();
  }else if(mode==='--check'){
    const r=await preflightTicketMigrations();
    console.log(JSON.stringify({
      database:r.database,actor:r.actor,read_only:true,
      plan_ready_for_review:r.plan_ready_for_review,
      target_migrations:r.reviewed_target_migrations,issues:r.issues,
      backup_created:false,restoration_tested:false,migrations_applied:false
    },null,2));
    if(!r.plan_ready_for_review)process.exitCode=2;
  }else if(mode==='--rehearse'){
    await rehearseOnly();
  }else await applyLive();
}
if(process.argv[1]&&path.resolve(process.argv[1])===THIS){
  main().catch(e=>{
    console.error(String(e?.message||'ENK-TICKET installer halted'));
    process.exitCode=2;
  });
}
