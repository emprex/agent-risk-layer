import test from 'node:test';
import assert from 'node:assert/strict';
import {reviewOutreachFollowup,validateOutreachFollowupRequest} from '../desktop/enkyron-crm-outreach-followup.mjs';
const draft='11111111-2222-4333-8444-555555555555',company='22222222-3333-4444-8555-666666666666';
const base={id:draft,company_id:company,company_name:'Example',company_state:'prospect',opportunity_id:null,
  mailbox_key:'direction',recipient_email:'contact@example.invalid',to_recipients:[],cc_recipients:[],bcc_recipients:[],
  provider_message_id:'33333333-4444-4555-8666-777777777777',completed_at:'2026-12-15T13:00:00Z'};
const contact={id:'44444444-5555-4666-8777-888888888888',relationship_state:'unverified',marketing_permission:'unknown'};
const req={draft_id:draft,confirmed:false};
function db(opts={}){
  const calls=[];let reminder=opts.existing||false;
  const client={async query(sql,params=[]){
    calls.push({sql,params});
    if(sql.includes('FROM enkyron_crm_mail_drafts')){
      assert.match(sql,/s\.outcome='accepted'/);assert.match(sql,/s\.draft_revision=d\.revision/);
      assert.deepEqual(params,['local:ci-operator',draft]);return {rows:opts.noProof?[]:[{...base,...opts.proof}]};
    }
    if(sql.includes('FROM enkyron_crm_contacts'))return {rows:opts.contacts??[contact]};
    if(sql.includes('FROM enkyron_crm_opportunities'))return {rows:opts.opportunity?[{id:'existing'}]:[]};
    if(sql.includes('FROM enkyron_crm_company_followups'))return {rows:reminder?[{id:'existing'}]:[]};
    if(sql.startsWith('INSERT INTO enkyron_crm_company_followups'))reminder=true;
    if(opts.failEvent&&sql.startsWith('INSERT INTO enkyron_crm_company_followup_events'))throw Error('event failed');
    return {rows:[]};
  },release(){}};
  return {calls,pool:{connect:async()=>client}};
}
const inserts=d=>d.calls.filter(x=>x.sql.startsWith('INSERT'));
test('read-only proposal uses actual accepted send date and UTC calendar days',async()=>{
  const d=db();const r=await reviewOutreachFollowup(d.pool,req,'ci-operator');
  assert.equal(r.available,true);assert.equal(r.proposal.due_date,'2026-12-22');
  assert.equal(r.proposal.recipient_email,base.recipient_email);assert.match(r.proposal.action_text,/If no reply/);
  assert.equal(d.calls[0].sql,'BEGIN READ ONLY');assert.equal(inserts(d).length,0);
  const rollover=db({proof:{completed_at:'2026-12-29T23:50:00Z'}});
  assert.equal((await reviewOutreachFollowup(rollover.pool,req,'ci-operator')).proposal.due_date,'2027-01-05');
});
test('explicit confirmation writes one audited reminder and never duplicates',async()=>{
  const d=db();const r=await reviewOutreachFollowup(d.pool,req,'ci-operator');
  const confirmed={...req,confirmed:true,expected_sha256:r.expected_sha256};
  const saved=await reviewOutreachFollowup(d.pool,confirmed,'ci-operator');
  assert.equal(saved.status,'open');assert.equal(saved.due_date,'2026-12-22');
  assert.equal(inserts(d).length,2);assert.equal(inserts(d)[0].params[0],saved.id);
  assert.equal(inserts(d)[1].params[2],saved.id);assert.ok(d.calls.some(x=>x.sql.includes('pg_advisory_xact_lock')));
  assert.equal((await reviewOutreachFollowup(d.pool,confirmed,'ci-operator')).reason,'existing_followup_preserved');
  assert.equal(inserts(d).length,2);
});
test('no proposal for missing proof, inactive or opted-out contact, existing follow-up or opportunity, or unsuitable mail',async()=>{
  for(const opts of [{noProof:true},{opportunity:true},{existing:true},{contacts:[]},{contacts:[contact,contact]},
    {contacts:[{...contact,marketing_permission:'opt_out'}]},{contacts:[{...contact,relationship_state:'inactive'}]},
    {proof:{company_state:'client'}},{proof:{opportunity_id:'existing'}},{proof:{mailbox_key:'support'}},
    {proof:{provider_message_id:null}},{proof:{cc_recipients:['a@example.invalid']}},
    {proof:{to_recipients:['wrong@example.invalid']}},{proof:{completed_at:null}}]){
    const d=db(opts);assert.equal((await reviewOutreachFollowup(d.pool,req,'ci-operator')).available,false);assert.equal(inserts(d).length,0);
  }
});
test('changed proposal cannot be saved; failure rolls back both writes',async()=>{
  const d=db(),r=await reviewOutreachFollowup(d.pool,req,'ci-operator');
  const confirmed={...req,confirmed:true,expected_sha256:r.expected_sha256};
  const changed=db({proof:{completed_at:'2026-12-16T13:00:00Z'}});
  assert.equal((await reviewOutreachFollowup(changed.pool,confirmed,'ci-operator')).reason,'proposal_changed');
  assert.equal(inserts(changed).length,0);
  const failing=db({failEvent:true});await assert.rejects(()=>reviewOutreachFollowup(failing.pool,confirmed,'ci-operator'),/event failed/);
  assert.ok(failing.calls.some(x=>x.sql==='ROLLBACK'));assert.ok(!failing.calls.some(x=>x.sql==='COMMIT'));
  for(const bad of [{draft_id:draft},{...req,confirmed:true},{...req,expected_sha256:'0'.repeat(64)}, {...req,send:true}])
    assert.throws(()=>validateOutreachFollowupRequest(bad),/CRM/);
});
