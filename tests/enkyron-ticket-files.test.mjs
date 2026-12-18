import test from 'node:test';
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {randomUUID,createHash} from 'node:crypto';
import {createDeskTicket} from '../desktop/enkyron-ticket-intake.mjs';
import {ticketFiles} from '../desktop/enkyron-ticket-files.mjs';
test('Ticket files are atomic, scoped, deduplicated and verified',async t=>{
let PGlite;
try { ({PGlite}=await import('@electric-sql/pglite')); }
catch(e) {
  if(e.code==='ERR_MODULE_NOT_FOUND' && e.message.includes("Cannot find package '@electric-sql/pglite'"))
    return t.skip('Optional PGlite unavailable');
  throw e;
}
const db=new PGlite();
t.after(()=>db.close());
const pool={async query(sql,params){
  const result=await db.query(sql,params);
  // Match node-postgres bytea decoding.
  for(const row of result.rows)if(row.content instanceof Uint8Array)row.content=Buffer.from(row.content);
  return {...result,rowCount:sql.toLowerCase().startsWith('select')?result.rows.length:result.affectedRows};
},async connect(){return this},release(){}};
await db.exec(`CREATE SEQUENCE arl_ticket_number_sequence START 13;
CREATE TABLE arl_workbench_tickets(id uuid PRIMARY KEY,ticket_number text UNIQUE,title text,client_name text,assessor_name text,system_owner text,target_kind text,target_reference text,scope_text text,status text,archived_at timestamptz,updated_at timestamptz default now());
CREATE TABLE arl_workbench_notes(id uuid PRIMARY KEY,ticket_id uuid references arl_workbench_tickets,body text,source_type text,entered_by text);
CREATE TABLE arl_workbench_ticket_events(id uuid PRIMARY KEY,ticket_id uuid references arl_workbench_tickets,event_type text,detail text,actor text);
`);
await db.exec(fs.readFileSync(new URL('../desktop/enkyron-ticket-files.sql',import.meta.url),'utf8'));
const bytes=Buffer.from('<p>Synthetic document</p>');
const file={name:'Journal.html',data:bytes.toString('base64'),sha256:createHash('sha256').update(bytes).digest('hex')};
const bad={...file,sha256:'0'.repeat(64)};
const ticket={source:'manual',title:'Test',client_name:'Local',request_text:'Check atomicity'};
await assert.rejects(createDeskTicket(pool,ticket,'tester',{files:[file,bad]}));
assert.equal((await pool.query('select * from arl_workbench_tickets')).rowCount,0);
const {id}=await createDeskTicket(pool,ticket,'tester',{files:[file]});
const call=(op,data={})=>ticketFiles(pool,'ticket-files-'+op,{ticket_id:id,...data});
const row=(await call('list')).items[0];
assert.equal((await call('get',{id:row.id})).data,file.data);
assert.equal((await call('add',{files:[file]})).items[0].added,false);
assert.equal((await pool.query('select * from arl_workbench_notes')).rowCount,1);
await assert.rejects(call('get',{ticket_id:randomUUID(),id:row.id}));
await assert.rejects(call('add',{files:[{...file,name:'../bad.html'}]}));
await pool.query("update arl_workbench_tickets set status='closed' where id=$1",[id]);
await assert.rejects(call('add',{files:[file]}));
assert.equal((await call('list')).items.length,1);
});
