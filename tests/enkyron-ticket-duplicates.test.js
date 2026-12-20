import test from 'node:test';
import assert from 'node:assert/strict';
import {validateDuplicateLinkRequest,recordDeskDuplicateLink,readDeskDuplicateLink,
  validateDuplicateClosureRequest,closeDeskLinkedDuplicate}
  from '../desktop/enkyron-ticket-duplicates.mjs';

const primary='11111111-2222-4333-8444-555555555555';
const duplicate='aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const ev=(ref)=>({source_event_id:'EDR-0123',verified_owner_id:'owner-1',
  scope_digest:'a'.repeat(64),source_reference:ref});
const input={primary_ticket_id:primary,duplicate_ticket_id:duplicate,
  primary_evidence:ev('evidence://source/primary-1'),
  duplicate_evidence:ev('evidence://source/duplicate-2'),
  rationale:'Operator compared independently retained event and owner evidence.',
  expected_primary_status:'in_progress',expected_duplicate_status:'in_progress',
  confirmed:true};

function db({primaryStatus='in_progress',duplicateStatus='in_progress',assignee='analyst',
  primaryArchived=null,duplicateArchived=null,primaryAssessment=null,
  links=[],missing=false}={}){
  const statements=[];
  const client={
    query:async(sql,args)=>{
      statements.push({sql,args});
      if(sql.includes('FROM arl_workbench_tickets WHERE id=ANY')){
        return {rows:missing?[{id:primary,status:primaryStatus}]:[
          {id:primary,status:primaryStatus,archived_at:primaryArchived,assigned_to:'another',
            target_kind:'other',linked_project_id:primaryAssessment,linked_assessment_id:null},
          {id:duplicate,status:duplicateStatus,archived_at:duplicateArchived,
            assigned_to:assignee,target_kind:'other',linked_project_id:null,
            linked_assessment_id:null}
        ]};
      }
      if(sql.includes('FROM enkyron_ticket_duplicate_links')&&sql.includes('WHERE primary_ticket_id=ANY'))
        return {rows:links};
      if(sql.startsWith('INSERT INTO enkyron_ticket_duplicate_links')){
        return {rows:[{id:'bbbbbbbb-cccc-4ddd-8eee-ffffffffffff',
          primary_ticket_id:primary,duplicate_ticket_id:duplicate,
          recorded_at:'2026-12-20T16:00:00Z'}]};
      }
      return {rows:[]};
    },
    release:()=>statements.push({sql:'RELEASE'})
  };
  return {pool:{connect:async()=>client},statements};
}
test('strict duplicate linkage requires two separate evidence records and human confirmation',()=>{
  const result=validateDuplicateLinkRequest(input);
  assert.equal(result.primaryId,primary);
  assert.equal(result.duplicateId,duplicate);
  for(const bad of [
    {...input,confirmed:false},{...input,primary_ticket_id:duplicate},
    {...input,primary_evidence:input.duplicate_evidence},
    {...input,duplicate_evidence:ev('evidence://source/primary-1')},
    {...input,duplicate_evidence:{...input.duplicate_evidence,scope_digest:'z'.repeat(64)}},
    {...input,expected_primary_status:'closed'},
    {...input,rationale:'short'}, {...input,unexpected:true}
  ])assert.throws(()=>validateDuplicateLinkRequest(bad),/Duplicate link/);
});
test('confirmed matching evidence only appends a link; never closes primary or duplicate',async()=>{
  const d=db();
  const result=await recordDeskDuplicateLink(d.pool,input,'analyst',
    {uuid:()=> 'bbbbbbbb-cccc-4ddd-8eee-ffffffffffff'});
  assert.equal(result.saved,true);
  assert.equal(result.action,'LINK_ONLY');
  assert.equal(result.primary_status,'in_progress');
  assert.equal(d.statements.filter(s=>s.sql.startsWith('INSERT INTO enkyron_ticket_duplicate_links')).length,1);
  assert.equal(d.statements.filter(s=>s.sql==='COMMIT').length,1);
  assert.equal(d.statements.some(s=>/UPDATE arl_workbench_tickets|DELETE FROM/.test(s.sql)),false);
  assert.equal(d.statements.at(-1).sql,'RELEASE');
});
test('different event or scope evidence never creates duplicate link',async()=>{
  for(const evidence of [
    {...input.duplicate_evidence,source_event_id:'another-event'},
    {...input.duplicate_evidence,verified_owner_id:'different-owner'},
    {...input.duplicate_evidence,scope_digest:'b'.repeat(64)}
  ]){
    const d=db();
    await assert.rejects(
      recordDeskDuplicateLink(d.pool,{...input,duplicate_evidence:evidence},
        'analyst'),/conflicting ticket eligibility/);
    assert.equal(d.statements.some(s=>s.sql.startsWith('INSERT')),false);
    assert.ok(d.statements.some(s=>s.sql==='ROLLBACK'));
  }
});
test('stale, archived, assessment-linked, wrong operator or missing tickets fail closed',async()=>{
  for(const setup of [
    {primaryStatus:'resolved'},{duplicateStatus:'waiting'},
    {primaryArchived:'2026-12-20T00:00:00Z'},
    {duplicateArchived:'2026-12-20T00:00:00Z'},
    {primaryAssessment:'prj_sensitive'}, {assignee:'different'}, {missing:true}
  ]){
    const d=db(setup);
    await assert.rejects(recordDeskDuplicateLink(d.pool,input,'analyst'));
    assert.ok(d.statements.some(s=>s.sql==='ROLLBACK'));
    assert.equal(d.statements.some(s=>s.sql.startsWith('INSERT')),false);
  }
});
test('already-linked duplicate, chained primary or duplicate-as-primary fail closed',async()=>{
  for(const links of [
    [{primary_ticket_id:primary,duplicate_ticket_id:duplicate}],
    [{primary_ticket_id:'other',duplicate_ticket_id:primary}],
    [{primary_ticket_id:duplicate,duplicate_ticket_id:'other'}]
  ]){
    const d=db({links});
    await assert.rejects(recordDeskDuplicateLink(d.pool,input,'analyst'),/Duplicate link/);
    assert.equal(d.statements.some(s=>s.sql.startsWith('INSERT')),false);
  }
});
test('missing optional schema is reported, not interpreted as no duplicates',async()=>{
  const pool={query:async()=>{const e=Error('missing');e.code='42P01';throw e;}};
  assert.deepEqual((await readDeskDuplicateLink(pool,primary)).items,[]);
  assert.equal((await readDeskDuplicateLink(pool,primary)).available,false);
});

const closure={primary_ticket_id:primary,duplicate_ticket_id:duplicate,
  expected_duplicate_status:'resolved',
  review_note:'Operator reviewed matching immutable link; the primary incident remains open.',
  confirmed:true};
function closeDb({primaryStatus='in_progress',duplicateStatus='resolved',
  assignee='analyst',linkId='bbbbbbbb-cccc-4ddd-8eee-ffffffffffff',
  archived=false}={}){
  const statements=[];
  const client={query:async(sql,args)=>{
    statements.push({sql,args});
    if(sql.includes('FROM arl_workbench_tickets')&&sql.includes('ORDER BY id FOR UPDATE'))
      return {rows:[
        {id:primary,status:primaryStatus,assigned_to:'another',archived_at:null},
        {id:duplicate,status:duplicateStatus,assigned_to:assignee,
          archived_at:archived?'2026-12-20T00:00:00Z':null}
      ]};
    if(sql.includes('SELECT id FROM enkyron_ticket_duplicate_links'))
      return {rows:linkId?[{id:linkId}]:[]};
    return {rows:[]};
  },release:()=>statements.push({sql:'RELEASE'})};
  return {pool:{connect:async()=>client},statements};
}
test('duplicate closure accepts only resolved ticket and human review',()=>{
  assert.equal(validateDuplicateClosureRequest(closure).duplicateId,duplicate);
  for(const bad of [
    {...closure,confirmed:false},{...closure,expected_duplicate_status:'in_progress'},
    {...closure,review_note:'short'}, {...closure,primary_ticket_id:duplicate},
    {...closure,bypass:true}
  ])assert.throws(()=>validateDuplicateClosureRequest(bad),/Duplicate closure/);
});
test('close linked duplicate updates exactly one duplicate and logs immutable event',async()=>{
  const d=closeDb();
  const result=await closeDeskLinkedDuplicate(d.pool,closure,'analyst',{
    uuid:()=> 'cccccccc-dddd-4eee-8fff-111111111111'
  });
  assert.equal(result.status,'closed');
  assert.equal(result.primary_status,'in_progress');
  const updates=d.statements.filter(x=>x.sql.startsWith('UPDATE'));
  assert.equal(updates.length,1);
  assert.deepEqual(updates[0].args,[duplicate]);
  const events=d.statements.filter(x=>x.sql.includes('INSERT INTO arl_workbench_ticket_events'));
  assert.equal(events.length,1);
  assert.equal(events[0].args[1],duplicate);
  assert.match(events[0].args[2],/Primary ticket:/);
  assert.equal(d.statements.some(x=>x.sql==='COMMIT'),true);
});
test('blocked primary, stale duplicate, wrong assignee or absent link never close',async()=>{
  for(const setup of [
    {primaryStatus:'closed'},{duplicateStatus:'in_progress'},
    {assignee:'other'},{linkId:null},{archived:true}
  ]){
    const d=closeDb(setup);
    await assert.rejects(closeDeskLinkedDuplicate(d.pool,closure,'analyst'));
    assert.equal(d.statements.some(x=>x.sql.startsWith('UPDATE')),false);
    assert.equal(d.statements.some(x=>x.sql==='ROLLBACK'),true);
  }
});
