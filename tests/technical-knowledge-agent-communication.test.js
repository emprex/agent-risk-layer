import test from 'node:test';
import assert from 'node:assert/strict';
import {readTechnicalSeed,runTechnicalSeed} from '../scripts/install-technical-knowledge-002.mjs';

test('TECH-002 source, provenance and seed agree, with only additive knowledge writes',async()=>{
  const b=await readTechnicalSeed();
  assert.match(b.digest,/^[a-f0-9]{64}$/);
  assert.equal(b.manifest.links.length,26);
  assert.match(b.markdown,/No canonical correction is applied/);
  assert.equal(b.manifest.source.pages,40);
  const sql=b.sql.replace(/\$tech002\$[\s\S]*?\$tech002\$/,'DOCUMENT');
  assert.equal((sql.match(/INSERT INTO/g)||[]).length,2);
  assert.match(sql,/INSERT INTO public\.technical_knowledge_sheets/);
  assert.match(sql,/INSERT INTO public\.technical_knowledge_control_links/);
  assert.doesNotMatch(sql,/\b(?:UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE)\b/);
  for(const link of b.manifest.links)
    assert.ok(sql.includes("('TECH-002','0.1.0','"+link.control_id+"','"+link.relation+"')"));
});

function fakeClient(bundle,{wrongDatabase=false,corruptReadback=false}={}){
  const m=bundle.manifest;
  const calls=[];
  let seeded=false,registered=false;
  const row={id:m.id,revision:m.revision,title:m.title,category:m.category,status:m.status,
    provenance:m.provenance,content_markdown:bundle.markdown,content_digest:bundle.digest,
    created_at:m.created_at};
  return {calls,async query(sql,args){
    calls.push(sql);
    if(sql==='BEGIN'||sql==='BEGIN READ ONLY'||sql==='COMMIT')return {rows:[]};
    if(sql==='ROLLBACK'){seeded=false;registered=false;return {rows:[]};}
    if(sql.includes('pg_advisory_xact_lock'))return {rows:[]};
    if(sql.includes('current_database()'))return {rows:[{db:wrongDatabase?'other':'arl_local',actor:'operator',port:'5432'}]};
    if(sql.startsWith('SELECT version,checksum'))return {rows:[
      {version:'062_technical_engineering_knowledge.sql',checksum:bundle.prerequisiteChecksum},
      ...(registered?[{version:m.migration,checksum:bundle.checksum}]:[])]};
    if(sql.startsWith('SELECT id,revision,title'))return {rows:seeded?[{...row,
      content_digest:corruptReadback?'0'.repeat(64):row.content_digest}]:[]};
    if(sql.startsWith('SELECT control_id,relation'))return {rows:seeded?m.links:[]};
    if(sql===bundle.sql){assert.equal(seeded,false);seeded=true;return {rows:[]};}
    if(sql.startsWith('INSERT INTO public.schema_migrations')){
      assert.deepEqual(args,[m.migration,bundle.checksum]);registered=true;return {rows:[]};
    }
    throw Error('Unexpected operation: '+sql);
  }};
}
test('TECH-002 check is read-only; installation is targeted and repeat-safe',async()=>{
  const b=await readTechnicalSeed();
  const db=fakeClient(b);
  const check=await runTechnicalSeed(db,b,'operator',false);
  assert.equal(check.installed,false);
  assert.equal(check.write_performed,false);
  assert.equal(db.calls.includes(b.sql),false);
  const first=await runTechnicalSeed(db,b,'operator',true);
  assert.equal(first.installed,true);
  assert.equal(first.write_performed,true);
  assert.equal(first.linked_controls,26);
  const second=await runTechnicalSeed(db,b,'operator',true);
  assert.equal(second.write_performed,false);
  assert.equal(db.calls.filter(sql=>sql===b.sql).length,1);
});
test('TECH-002 refuses unexpected database and rolls back mismatched readback',async()=>{
  const b=await readTechnicalSeed();
  for(const options of [{wrongDatabase:true},{corruptReadback:true}]){
    const db=fakeClient(b,options);
    await assert.rejects(runTechnicalSeed(db,b,'operator',true),/TECH-002 STOP/);
    assert.equal(db.calls.at(-1),'ROLLBACK');
    assert.equal(db.calls.includes('COMMIT'),false);
    if(options.wrongDatabase)assert.equal(db.calls.includes(b.sql),false);
  }
});
