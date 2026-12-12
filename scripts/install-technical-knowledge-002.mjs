#!/usr/bin/env node
// Installs ONLY the additive TECH-002 seed. No general migration runner,
// target execution, evidence acceptance, canonical entry edits or DB clone.
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import path from 'node:path';
import os from 'node:os';
import {fileURLToPath} from 'node:url';
import pg from 'pg';

const THIS=fileURLToPath(import.meta.url);
const ROOT=path.resolve(path.dirname(THIS),'..');
const NAME='125_seed_technical_knowledge_agent_communication.sql';
const PREREQUISITE='062_technical_engineering_knowledge.sql';
const sha256=value=>createHash('sha256').update(value).digest('hex');
const fail=message=>{throw Error('TECH-002 STOP: '+message);};
export async function readTechnicalSeed(root=ROOT){
  const [raw,markdown,sql,prerequisite]=await Promise.all([
    readFile(path.join(root,'technical-knowledge','TECH-002.json'),'utf8'),
    readFile(path.join(root,'technical-knowledge','TECH-002.md'),'utf8'),
    readFile(path.join(root,'migrations',NAME),'utf8'),
    readFile(path.join(root,'migrations',PREREQUISITE),'utf8')
  ]);
  const manifest=JSON.parse(raw);
  if(manifest.schema!=='arl.technical-knowledge.seed.v1'||manifest.id!=='TECH-002'||
    manifest.revision!=='0.1.0'||manifest.status!=='draft'||manifest.migration!==NAME||
    !Array.isArray(manifest.links)||manifest.links.length!==26||
    !/^[a-f0-9]{64}$/.test(manifest.source?.sha256||'')||
    !markdown.includes(manifest.source.sha256))fail('invalid seed manifest');
  const keys=new Set();
  for(const link of manifest.links){
    if(!/^ARL-KB-(?:00[1-9]|0[1-9]\d|10[0-8])$/.test(link.control_id)||
      !['background','method_support'].includes(link.relation)||keys.has(link.control_id))
      fail('invalid or duplicate control link');
    keys.add(link.control_id);
  }
  if(sql.split('$tech002$').length!==3||sql.split('$tech002$')[1]!==markdown)
    fail('migration and reference sheet differ');
  return {manifest,markdown,sql,checksum:sha256(sql),digest:sha256(markdown),
    prerequisiteChecksum:sha256(prerequisite)};
}
export async function inspectTechnicalSeed(client,bundle,actor){
  const {manifest,markdown,checksum,digest,prerequisiteChecksum}=bundle;
  const identity=(await client.query(
    "SELECT current_database() AS db,current_user AS actor,current_setting('port') AS port"
  )).rows[0];
  if(identity?.db!=='arl_local'||identity.actor!==actor||identity.port!=='5432')
    fail('unexpected PostgreSQL database, operator or port');
  const history=(await client.query(
    'SELECT version,checksum FROM public.schema_migrations WHERE version=ANY($1::text[])',
    [[PREREQUISITE,NAME]])).rows;
  const applied=new Map(history.map(row=>[row.version,row.checksum]));
  if(applied.get(PREREQUISITE)!==prerequisiteChecksum)
    fail('technical knowledge prerequisite 062 missing or checksum differs');
  if(applied.has(NAME)&&applied.get(NAME)!==checksum)
    fail('installed migration checksum differs');
  const rows=(await client.query(
    'SELECT id,revision,title,category,status,provenance,content_markdown,content_digest,created_at '+
    'FROM public.technical_knowledge_sheets WHERE id=$1 AND revision=$2',
    [manifest.id,manifest.revision])).rows;
  const links=(await client.query(
    'SELECT control_id,relation FROM public.technical_knowledge_control_links '+
    'WHERE sheet_id=$1 AND sheet_revision=$2 ORDER BY control_id',
    [manifest.id,manifest.revision])).rows;
  if(!applied.has(NAME)){
    if(rows.length||links.length)fail('unregistered existing revision; no replacement');
    return {installed:false,linked_controls:0};
  }
  const row=rows[0];
  if(rows.length!==1||!row||row.title!==manifest.title||row.category!==manifest.category||
    row.provenance!==manifest.provenance||row.content_markdown!==markdown||
    row.content_digest!==digest||sha256(row.content_markdown)!==digest||
    row.created_at!==manifest.created_at)
    fail('installed sheet content or identity differs');
  if(!['draft','reviewed','deprecated'].includes(row.status))fail('unexpected sheet status');
  if(JSON.stringify(links.map(x=>[x.control_id,x.relation]))!==
    JSON.stringify(manifest.links.map(x=>[x.control_id,x.relation])))
    fail('installed control links differ');
  return {installed:true,linked_controls:links.length,status:row.status,sheet_sha256:digest,
    original_pdf_sha256:manifest.source.sha256};
}
export async function runTechnicalSeed(client,bundle,actor,apply=false){
  let open=false;
  try{
    await client.query(apply?'BEGIN':'BEGIN READ ONLY');
    open=true;
    if(apply)await client.query('SELECT pg_advisory_xact_lock(814720260)');
    const before=await inspectTechnicalSeed(client,bundle,actor);
    let result={...before,write_performed:false};
    if(apply&&!before.installed){
      await client.query(bundle.sql);
      await client.query('INSERT INTO public.schema_migrations(version,checksum) VALUES($1,$2)',
        [NAME,bundle.checksum]);
      const after=await inspectTechnicalSeed(client,bundle,actor);
      if(!after.installed||after.status!=='draft')fail('post-install readback failed');
      result={...after,write_performed:true};
    }
    await client.query(apply?'COMMIT':'ROLLBACK');
    open=false;
    return result;
  }finally{
    if(open)await client.query('ROLLBACK').catch(()=>{});
  }
}
async function main(){
  const arg=process.argv[2];
  if(process.argv.length!==3||!['--check','--apply'].includes(arg))
    fail('usage: node scripts/install-technical-knowledge-002.mjs --check|--apply');
  if(process.getuid?.()===0)fail('run as ordinary local operator, not root');
  const bundle=await readTechnicalSeed();
  const actor=os.userInfo().username;
  const client=new pg.Client({host:'/var/run/postgresql',port:5432,database:'arl_local',
    user:actor,connectionTimeoutMillis:5000,options:arg==='--check'
      ?'-c default_transaction_read_only=on -c statement_timeout=10000'
      :'-c statement_timeout=15000 -c lock_timeout=3000'});
  await client.connect();
  try{
    const result=await runTechnicalSeed(client,bundle,actor,arg==='--apply');
    console.log(JSON.stringify({database:'arl_local',id:bundle.manifest.id,revision:bundle.manifest.revision,...result},null,2));
    console.log('Guidance only; no assessment evidence or control verdicts.');
  }finally{await client.end();}
}
if(process.argv[1]&&path.resolve(process.argv[1])===THIS){
  main().catch(error=>{console.error(error.message);process.exitCode=2;});
}
