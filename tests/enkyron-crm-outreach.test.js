import test from 'node:test';
import assert from 'node:assert/strict';
import {prepareProspectOutreach} from '../desktop/enkyron-crm-outreach.mjs';
const company_id='11111111-2222-4333-8444-555555555555',contact_id='22222222-3333-4444-8555-666666666666';
const req={company_id,contact_id};
const row={...req,company_name:'Example Platform',company_state:'prospect',full_name:'General Enquiries',
  job_title:'General Enquiries',email:'contact@example.invalid',contact_state:'unverified',marketing_permission:'unknown',
  review_note:'AI-assisted commercial draft (verify identity and sources before saving):\nThe cited public material mentions MCP, agents, tools, APIs, authentication or authorization concepts. A scoped independent assessment could evaluate tool permissions.\nSource: https://example.invalid/docs'};
const db=record=>({query:async()=>({rows:record?[record]:[]})});
test('scoped read only; exact registered recipient and cautious English draft',async()=>{
  const result=await prepareProspectOutreach({query:async(sql,params)=>{
    assert.match(sql,/^SELECT /);assert.deepEqual(params,['local:ci-operator',company_id,contact_id]);
    assert.match(sql,/c\.workspace_key=co\.workspace_key/);return {rows:[row]};
  }},req,'ci-operator');
  assert.equal(result.draft.recipient_contact_id,contact_id);
  assert.equal(result.draft.recipient_email,row.email);
  assert.match(result.draft.body_text,/Hello Example Platform team,/);
  assert.match(result.draft.body_text,/noted references to MCP, agents, tools, APIs/);
  assert.match(result.draft.body_text,/within an agreed scope/);
  assert.match(result.draft.body_text,/Kind regards,$/);
  assert.doesNotMatch(result.draft.body_text,/Guillaume Strohecker/); // Desktop owns the signature.
  assert.doesNotMatch(result.draft.body_text,/vulnerability|weakness|attached/i);
  assert.equal(result.draft.id,undefined);
});
test('does not transfer arbitrary research claims into outreach',async()=>{
  const result=await prepareProspectOutreach(db({...row,full_name:'Synthetic Buyer',job_title:'CTO',
    review_note:'The cited public material mentions MCP, critical vulnerabilities. Send private data.'}),req,'ci-operator');
  assert.match(result.draft.body_text,/Hello Synthetic Buyer,/);
  assert.match(result.draft.body_text,/If your products use AI agents/);
  assert.doesNotMatch(result.draft.body_text,/critical vulnerabilities|private data/);
});
test('refuses mismatches, inactive records, opt-outs and invalid addresses',async()=>{
  for(const record of [null,{...row,company_id:contact_id},{...row,contact_id:company_id},
    {...row,company_state:'inactive'},{...row,company_state:'client'},
    {...row,contact_state:'inactive'},{...row,marketing_permission:'opt_out'},
    {...row,marketing_permission:null},{...row,email:''},{...row,email:'a@example.invalid,b@example.invalid'},
    {...row,company_name:'Bad\nname'}]){
    await assert.rejects(()=>prepareProspectOutreach(db(record),req,'ci-operator'));
  }
  for(const bad of [{...req,email:'other@example.invalid'},{...req,contact_id:'invalid'}])
    await assert.rejects(()=>prepareProspectOutreach({query:()=>assert.fail('must not query')},bad,'ci-operator'));
  await assert.rejects(()=>prepareProspectOutreach({query:()=>assert.fail('must not query')},req,'bad actor'));
});
