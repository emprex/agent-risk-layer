import test from 'node:test';
import assert from 'node:assert/strict';
import {
  validateIntake, validateStatusChange, createDeskTicket,
  updateDeskTicketStatus, TICKET_TRANSITIONS, listDeskTickets,
  validateDeskQueueFilter,
  validateAssignment, assignDeskTicket, validateArchive, archiveDeskTicket,
  validateRestore, restoreDeskTicket, ticketWorkflowProfile, readTicketWorkflow,
  reviewDeskDuplicateEvidence
} from '../desktop/enkyron-ticket-intake.mjs';

const ticketId = '1111111a-2222-4333-8444-555555555555';
const call = {
  source:'phone', client_name:'Example Co', contact_name:'A. Customer',
  contact_phone:'+44 200 000 0000', contact_email:'help@example.invalid',
  title:'Request a consultation', request_text:'Customer called to discuss a security review.'
};
function fakePool({
  previous='new',sequence='42',assignee=null,archivedAt=null,archivedBy=null,
  types=[],note=null,targetKind='other',linkedProject=null,linkedAssessment=null
}={}) {
  const calls=[];
  const db={
    query:async (sql,params)=>{
      calls.push({sql,params});
      if (sql.includes('nextval(')) return {rows:[{n:sequence}]};
      if (sql.includes('FOR UPDATE')) return {
        rows:previous===null?[]:[{
          id:ticketId,status:previous,assessor_name:'localoperator',
          assigned_to:assignee,archived_at:archivedAt,archived_by:archivedBy,
          target_kind:targetKind,
          linked_project_id:linkedProject,linked_assessment_id:linkedAssessment
        }]
      };
      if(sql.includes('FROM enkyron_ticket_triage_reviews'))
        return {rows:types.map(request_type=>({request_type}))};
      if(sql.includes('FROM arl_workbench_notes'))
        return {rows:note?[note]:[]};
      return {rows:[]};
    },
    release:()=>calls.push({sql:'RELEASE'})
  };
  return {calls,connect:async()=>db};
}

test('human local telephone ticket validates channel and contact data',()=>{
  const record=validateIntake(call);
  assert.equal(record.title,call.title);
  assert.equal(record.source,'phone');
  assert.match(record.scope,/Customer request:/);
  assert.match(record.scope,/Telephone: \+44 200 000 0000/);
  assert.match(record.scope,/Email: help@example\.invalid/);
  assert.ok(record.scope.length<4000);
  assert.equal(validateIntake({...call,source:'manual'}).source,'manual');
});

test('refuses fake web/email ingestion, oversize or blank request',()=>{
  for(const invalid of [
    {...call,source:'email'}, {...call,source:'website'},
    {...call,source:'phone',title:''},
    {...call,client_name:'  '},
    {...call,request_text:'x'.repeat(3501)},
    {...call,contact_email:'invalid'},
    {...call,contact_name:'foo\u0000bar'},
    {...call,source:'manual', contact_name:'x'.repeat(161)}
  ]) assert.throws(()=>validateIntake(invalid));
});

test('creation writes one planning ticket and one history event atomically',async()=>{
  const db=fakePool();let count=0;
  const result=await createDeskTicket(db,call,'emprex',{
    now:new Date('2026-11-05T17:00:00Z'),
    uuid:()=>count++===0?ticketId:'00000000-0000-4000-8000-000000000002'
  });
  assert.deepEqual(result,{
    id:ticketId,ticket_number:'ARL-2026-000042',status:'new',source:'phone'
  });
  const actions=db.calls.map(x=>x.sql);
  assert.equal(actions[0],'BEGIN');
  assert.ok(actions[1].includes("nextval('arl_ticket_number_sequence')"));
  assert.match(actions[2],/INSERT INTO arl_workbench_tickets/);
  assert.match(actions[3],/INSERT INTO arl_workbench_ticket_events/);
  assert.equal(actions[4],'COMMIT');
  assert.equal(actions[5],'RELEASE');
  assert.equal(db.calls[2].params[6],'intake:phone');
  assert.equal(db.calls[2].params[5],'other');
  assert.equal(db.calls[2].params[8],'emprex');
  assert.match(db.calls[3].params[2],/no assessment created/);
  assert.doesNotMatch(actions.join(' '), /INSERT INTO assessments|INSERT INTO security_projects|UPDATE assessment_master/);
});

test('ticket status has same allowed transitions as the existing Workbench',()=>{
  assert.deepEqual(TICKET_TRANSITIONS.new,['scoping','waiting']);
  assert.deepEqual(TICKET_TRANSITIONS.closed,['in_progress']);
  assert.throws(()=>validateStatusChange({ticket_id:'x',status:'closed'}));
  assert.throws(()=>validateStatusChange({ticket_id:ticketId,status:'arbitrary'}));
  assert.deepEqual(validateStatusChange({ticket_id:ticketId,status:'waiting'}),{
    ticketId,status:'waiting'
  });
});

test('status change locks ticket and creates chronological event',async()=>{
  const db=fakePool({previous:'new'});
  const result=await updateDeskTicketStatus(db,{ticket_id:ticketId,status:'scoping'});
  assert.deepEqual(result,{ticket_id:ticketId,from:'new',status:'scoping'});
  assert.equal(db.calls[0].sql,'BEGIN');
  assert.match(db.calls[1].sql,/FOR UPDATE/);
  assert.match(db.calls[3].sql,/UPDATE arl_workbench_tickets/);
  assert.deepEqual(db.calls[3].params,['scoping',ticketId]);
  assert.match(db.calls[4].sql,/status_changed/);
  assert.equal(db.calls[4].params[3],'localoperator');
  assert.equal(db.calls[5].sql,'COMMIT');
});

test('unauthorised status jump and unknown ticket never update records',async()=>{
  for(const previous of ['new',null]) {
    const db=fakePool({previous});
    await assert.rejects(
      ()=>updateDeskTicketStatus(db,{
        ticket_id:ticketId,status:'closed',expected_status:'resolved',
        review_note:'All customer issues were addressed and reviewed by the assigned operator.',
        confirmed:true
      },'localoperator'),
      previous===null?/Ticket not found/:/Status transition not allowed/
    );
    assert.equal(db.calls[0].sql,'BEGIN');
    assert.match(db.calls[1].sql,/FOR UPDATE/);
    assert.equal(db.calls.at(-2).sql,'ROLLBACK');
    assert.equal(db.calls.at(-1).sql,'RELEASE');
    assert.ok(!db.calls.some(x=>/UPDATE arl_workbench_tickets/.test(x.sql)));
  }
});


test('ENK-05 resolution requires reviewed current status, long rationale and confirmation',()=>{
  const base={
    ticket_id:ticketId,status:'resolved',
    expected_status:'pending_review',
    review_note:'Operator verified the documented result and informed the requester internally.',
    confirmed:true
  };
  assert.deepEqual(validateStatusChange(base),{
    ticketId,status:'resolved',expectedStatus:'pending_review',
    reviewNote:base.review_note
  });
  for(const invalid of [
    {...base,confirmed:false},{...base,expected_status:null},
    {...base,expected_status:'new'}, {...base,review_note:'too short'},
    {...base,review_note:'x'.repeat(501)}, {...base,review_note:undefined},
    {...base,review_note:'one\\u0000two'}, {...base,spoof_actor:'other'},
    {...base,status:'closed',expected_status:'pending_review'},
  ]) assert.throws(()=>validateStatusChange(invalid));
  assert.throws(()=>validateStatusChange({
    ticket_id:ticketId,status:'closed'
  }),/Reviewed ticket resolution/);
});

test('ENK-05 reviewed resolve/close appends immutable event under local operator in same transaction',async()=>{
  const review='All work notes were reviewed and the exact customer request was resolved.';
  const eventId='00000000-0000-4000-8000-000000000099';
  for(const [previous,status] of [
    ['pending_review','resolved'],['resolved','closed']
  ]){
    const db=fakePool({previous,assignee:'localoperator'});
    const result=await updateDeskTicketStatus(db,{
      ticket_id:ticketId,status,expected_status:previous,
      review_note:review,confirmed:true
    },'localoperator',{uuid:()=>eventId});
    assert.deepEqual(result,{
      ticket_id:ticketId,from:previous,status,event_id:eventId
    });
    assert.equal(db.calls[0].sql,'BEGIN');
    assert.equal(db.calls[5].sql,'COMMIT');
    assert.equal(db.calls[6].sql,'RELEASE');
    assert.match(db.calls[3].sql,/UPDATE arl_workbench_tickets/);
    assert.match(db.calls[4].sql,/status_changed/);
    assert.deepEqual(db.calls[4].params.slice(0,2),[eventId,ticketId]);
    assert.ok(db.calls[4].params[2].includes(review));
    assert.equal(db.calls[4].params[3],'localoperator');
    assert.ok(!db.calls.some(x=>/INSERT INTO assessments|\bDELETE FROM\b/i.test(x.sql)));
  }
});

test('ENK-05 stale, unassigned, wrong-owner or already-resolved completion never updates ticket',async()=>{
  const base={
    ticket_id:ticketId,status:'resolved',expected_status:'pending_review',
    review_note:'The operator completed each requested work item and independently reviewed the result.',
    confirmed:true
  };
  for(const sample of [
    {previous:'pending_review',assignee:null,actor:'localoperator',error:/Assign this ticket/},
    {previous:'pending_review',assignee:'anotheroperator',actor:'localoperator',error:/Assign this ticket/},
    {previous:'in_progress',assignee:'localoperator',actor:'localoperator',error:/Status transition not allowed/},
    {previous:'resolved',assignee:'localoperator',actor:'localoperator',error:/Status transition not allowed/}
  ]){
    const db=fakePool(sample);
    await assert.rejects(
      ()=>updateDeskTicketStatus(db,base,sample.actor),sample.error
    );
    assert.equal(db.calls.some(x=>/UPDATE arl_workbench_tickets/.test(x.sql)),false);
    assert.ok(db.calls.some(x=>x.sql==='ROLLBACK'));
  }
  const stale=fakePool({previous:'pending_review',assignee:'localoperator'});
  await assert.rejects(()=>updateDeskTicketStatus(stale,{
    ...base, expected_status:'resolved',status:'closed'
  },'localoperator'),/Status transition not allowed/);
  const malformed=fakePool({previous:'pending_review',assignee:'localoperator'});
  await assert.rejects(()=>updateDeskTicketStatus(malformed,{
    ...base,confirmed:false
  },'localoperator'),/Reviewed ticket resolution/);
  assert.equal(malformed.calls.length,0,'Missing confirmation must fail before any DB connection');
});

test('ENK-05 reopening a closed ticket requires current state, assignee and human review',async()=>{
  const reviewed={
    ticket_id:ticketId,status:'in_progress',expected_status:'closed',
    review_note:'The human operator reviewed the original closure and confirmed additional work is necessary.',
    confirmed:true
  };
  const validated=validateStatusChange(reviewed);
  assert.equal(validated.expectedStatus,'closed');
  const rejected=[
    {payload:{ticket_id:ticketId,status:'in_progress'},actor:'localoperator',assignee:'localoperator'},
    {payload:{...reviewed,confirmed:false},actor:'localoperator',assignee:'localoperator'},
    {payload:{...reviewed,review_note:'short'},actor:'localoperator',assignee:'localoperator'},
    {payload:reviewed,actor:'anotheroperator',assignee:'localoperator'},
    {payload:reviewed,actor:'localoperator',assignee:null},
  ];
  for(const entry of rejected){
    const db=fakePool({previous:'closed',assignee:entry.assignee});
    await assert.rejects(()=>updateDeskTicketStatus(db,entry.payload,entry.actor));
    assert.ok(!db.calls.some(c=>/UPDATE arl_workbench_tickets/.test(c.sql)));
  }
  const db=fakePool({previous:'closed',assignee:'localoperator'});
  const eventId='00000000-0000-4000-8000-000000000090';
  const result=await updateDeskTicketStatus(db,reviewed,'localoperator',{uuid:()=>eventId});
  assert.deepEqual(result,{ticket_id:ticketId,from:'closed',status:'in_progress',event_id:eventId});
  assert.match(db.calls[4].params[2],/Human reopen review/);
  assert.equal(db.calls[4].params[3],'localoperator');
});


test('ENK-TICKET-02 direct internal workflow requires explicit safe classification',()=>{
  const original={id:ticketId,status:'new',target_kind:'other',archived_at:null};
  assert.deepEqual(ticketWorkflowProfile(original,[]).allowed_statuses,
    TICKET_TRANSITIONS.new);
  const internal=ticketWorkflowProfile(original,['internal_training']);
  assert.equal(internal.profile,'routine_internal');
  assert.ok(internal.allowed_statuses.includes('in_progress'));
  for(const item of [
    {...original,target_kind:'git'},
    {...original,linked_project_id:'prj_existing'},
    {...original,linked_assessment_id:'asm_existing'}
  ])assert.equal(ticketWorkflowProfile(item,['internal_training']).profile,'reviewed');
  assert.equal(ticketWorkflowProfile(original,
    ['internal_training','security_incident']).profile,'reviewed');
  assert.equal(ticketWorkflowProfile(original,
    ['internal_administration','assessment_request']).profile,'reviewed');
  assert.equal(ticketWorkflowProfile(original,['internal_project']).profile,'reviewed');
});

test('ENK-TICKET-02 internal start self-assigns atomically without touching assessment',async()=>{
  const db=fakePool({previous:'new',types:['internal_training']});
  let i=0;
  const ids=[
    '00000000-0000-4000-8000-000000000021',
    '00000000-0000-4000-8000-000000000022'
  ];
  const result=await updateDeskTicketStatus(db,{
    ticket_id:ticketId,status:'in_progress',expected_status:'new',confirmed:true
  },'localoperator',{uuid:()=>ids[i++]});
  assert.equal(result.status,'in_progress');
  assert.equal(result.event_id,ids[1]);
  const writes=db.calls.filter(x=>/^UPDATE |^INSERT /.test(x.sql));
  assert.equal(writes.length,4);
  assert.match(writes[0].sql,/assigned_to/);
  assert.match(writes[1].sql,/assigned/);
  assert.equal(writes[1].params[2],'Self-assigned for routine internal work');
  assert.deepEqual(writes[1].params.slice(0,2),[ids[0],ticketId]);
  assert.equal(writes[3].params[2], 'new -> in_progress');
  assert.equal(db.calls.at(-2).sql,'COMMIT');
  assert.ok(db.calls.every(x=>!/INSERT INTO assessments/.test(x.sql)));
});

test('ENK-TICKET-02 direct internal closure reuses a saved manual Work Note',async()=>{
  const noteId='44444444-5555-4666-8777-888888888888';
  const db=fakePool({
    previous:'in_progress',assignee:'localoperator',
    types:['internal_training'],note:{id:noteId,body:'Training completed.'}
  });
  const result=await updateDeskTicketStatus(db,{
    ticket_id:ticketId,status:'closed',expected_status:'in_progress',
    review_note:'',confirmed:true
  },'localoperator',{uuid:()=> '00000000-0000-4000-8000-000000000023'});
  assert.equal(result.status,'closed');
  assert.equal(result.closure_note_id,noteId);
  const event=db.calls.find(x=>/INSERT INTO arl_workbench_ticket_events/.test(x.sql));
  assert.match(event.params[2],/Human completion review/);
  assert.ok(event.params[2].includes(noteId));
  assert.equal(event.params[3],'localoperator');
  assert.equal(db.calls.at(-2).sql,'COMMIT');
});

test('ENK-TICKET-02 refuses shortcuts for sensitive, untriaged and undocumented tickets',async()=>{
  const start={ticket_id:ticketId,status:'in_progress',
    expected_status:'new',confirmed:true};
  const close={ticket_id:ticketId,status:'closed',
    expected_status:'in_progress',confirmed:true,review_note:''};
  const blocked=[
    {sample:{previous:'new',types:[]},payload:start},
    {sample:{previous:'new',types:['internal_training','assessment_request']},payload:start},
    {sample:{previous:'new',types:['internal_training'],targetKind:'git'},payload:start},
    {sample:{previous:'new',types:['internal_training'],assignee:'foreign'},payload:start},
    {sample:{previous:'in_progress',types:['internal_training'],assignee:'localoperator'},payload:close},
    {sample:{previous:'in_progress',types:['internal_training','security_investigation'],
      assignee:'localoperator',note:{id:'x',body:'x'}},payload:close}
  ];
  for(const {sample,payload} of blocked){
    const db=fakePool(sample);
    await assert.rejects(()=>updateDeskTicketStatus(db,payload,'localoperator'));
    assert.ok(!db.calls.some(x=>/^UPDATE |^INSERT /.test(x.sql)));
    assert.equal(db.calls.at(-2).sql,'ROLLBACK');
  }
  assert.throws(()=>validateStatusChange({...start,confirmed:false}),
    /operator confirmation/);
});

test('self-assignment is atomic and records a separate owner, not an assessor rewrite', async()=>{
  const db=fakePool();
  const result=await assignDeskTicket(db,{ticket_id:ticketId,action:'self'},'localoperator',
    {uuid:()=> '00000000-0000-4000-8000-000000000003'});
  assert.deepEqual(result,{ticket_id:ticketId,assigned_to:'localoperator'});
  const ops=db.calls.map(x=>x.sql);
  assert.deepEqual([ops[0],ops.at(-2),ops.at(-1)],['BEGIN','COMMIT','RELEASE']);
  assert.match(ops[2],/SET assigned_to=\$1/);
  assert.deepEqual(db.calls[2].params,['localoperator',ticketId]);
  assert.equal(db.calls[3].params[2],'assigned');
  assert.equal(db.calls[3].params[4],'localoperator');
  assert.doesNotMatch(ops.join(' '),/SET assessor_name/);
});

test('can unassign self, but cannot reassign another owner',async()=>{
  const db=fakePool({assignee:'localoperator'});
  const result=await assignDeskTicket(db,{ticket_id:ticketId,action:'unassigned'},'localoperator');
  assert.equal(result.assigned_to,null);
  assert.equal(db.calls[3].params[2],'unassigned');
  for(const action of ['unassigned','self']){
    const foreign=fakePool({assignee:'otheroperator'});
    await assert.rejects(
      ()=>assignDeskTicket(foreign,{ticket_id:ticketId,action},'localoperator'),
      /Only the assigned|already assigned/
    );
    assert.equal(foreign.calls[2].sql,'ROLLBACK');
    assert.equal(foreign.calls.some(x=>/UPDATE arl_workbench_tickets/.test(x.sql)),false);
  }
  assert.throws(()=>validateAssignment({ticket_id:ticketId,action:'otheroperator'}));
});

test('archiving requires CLOSED ticket, reason and operator confirmation in UI',async()=>{
  const good={ticket_id:ticketId,reason:'Customer request completed and documented'};
  assert.equal(validateArchive(good).ticketId,ticketId);
  const db=fakePool({previous:'closed'});
  const result=await archiveDeskTicket(db,good,'localoperator',
    {uuid:()=> '00000000-0000-4000-8000-000000000004'});
  assert.equal(result.archived,true);
  assert.equal(result.archived_by,'localoperator');
  const ops=db.calls.map(x=>x.sql);
  assert.match(ops[2],/SET archived_at=NOW\(\)/);
  assert.match(ops[3],/archived/);
  assert.equal(db.calls[3].params[2], 'Archive reason: '+good.reason);
  assert.equal(ops[4],'COMMIT');
  assert.doesNotMatch(ops.join(' '),/\bDELETE FROM\b|DROP TABLE/);
  assert.throws(()=>validateArchive({...good,reason:'short'}));
});


test('ENK-TICKET-09 closes the administrative loop: archive in one action',async()=>{
  const validated=validateArchive({ticket_id:ticketId});
  assert.deepEqual(validated,{ticketId,reason:''});
  const db=fakePool({previous:'closed'});
  const result=await archiveDeskTicket(db,{ticket_id:ticketId},'localoperator',{
    uuid:()=> '00000000-0000-4000-8000-000000000070'
  });
  assert.equal(result.archive_reason,'Archived after recorded ticket closure');
  assert.equal(result.archived,true);
  assert.equal(db.calls[2].params[1],result.archive_reason);
  assert.equal(db.calls[3].params[2],'Archive reason: '+result.archive_reason);
  assert.equal(db.calls.at(-2).sql,'COMMIT');
  assert.ok(!db.calls.some(x=>/\bDELETE\b|\bDROP\b/i.test(x.sql)));
  assert.throws(()=>validateArchive({ticket_id:ticketId,reason:'short'}),
    /at least 10/);
  assert.throws(()=>validateArchive({ticket_id:ticketId,unexpected:'skip'}),
    /Invalid ticket archive/);
});

test('ENK-TICKET-09 same operator restores archived ticket with immutable event',async()=>{
  const db=fakePool({
    previous:'closed',archivedAt:'2026-11-05T12:00:00Z',
    archivedBy:'localoperator'
  });
  const eventId='00000000-0000-4000-8000-000000000071';
  const result=await restoreDeskTicket(db,{ticket_id:ticketId},
    'localoperator',{uuid:()=>eventId});
  assert.deepEqual(result,{ticket_id:ticketId,restored:true,status:'closed'});
  assert.match(db.calls[2].sql,/SET archived_at=NULL,archived_by=NULL/);
  assert.match(db.calls[3].sql,/restored/);
  assert.deepEqual(db.calls[3].params,
    [eventId,ticketId,'Restored closed ticket from archive','localoperator']);
  assert.ok(!db.calls.some(x=>/\bDELETE\b|\bDROP\b/i.test(x.sql)));
  assert.equal(db.calls.at(-2).sql,'COMMIT');
});

test('ENK-TICKET-09 restore rejects wrong actor, active and open archived tickets',async()=>{
  const invalid=[
    {sample:{previous:'closed',archivedAt:'date',archivedBy:'anotheroperator'},
      error:/Only the local operator/},
    {sample:{previous:'closed',archivedAt:null,archivedBy:null},
      error:/not archived/},
    {sample:{previous:'in_progress',archivedAt:'date',archivedBy:'localoperator'},
      error:/Only a closed archived ticket/},
    {sample:{previous:null},error:/Ticket not found/}
  ];
  for(const {sample,error} of invalid){
    const db=fakePool(sample);
    await assert.rejects(
      ()=>restoreDeskTicket(db,{ticket_id:ticketId},'localoperator'),error);
    assert.ok(!db.calls.some(x=>/^UPDATE |^INSERT /.test(x.sql)));
    assert.equal(db.calls.at(-2).sql,'ROLLBACK');
  }
  assert.throws(()=>validateRestore({ticket_id:ticketId,actor:'forged'}));
});

test('open/already archived tickets cannot be archived or modified',async()=>{
  const good={ticket_id:ticketId,reason:'Resolved ticket retained for history'};
  for(const sample of [
    {previous:'scoping',archivedAt:null,error:/Close ticket/},
    {previous:'closed',archivedAt:'2026-11-05T00:00:00Z',error:/already archived/}
  ]){
    const db=fakePool(sample);
    await assert.rejects(()=>archiveDeskTicket(db,good,'localoperator'),sample.error);
    assert.equal(db.calls.some(x=>/UPDATE arl_workbench_tickets/.test(x.sql)),false);
    assert.equal(db.calls[2].sql,'ROLLBACK');
  }
  const archived=fakePool({previous:'closed',archivedAt:'2026-11-05T00:00:00Z'});
  await assert.rejects(
    ()=>updateDeskTicketStatus(archived,{ticket_id:ticketId,status:'in_progress'}),
    /Archived ticket/
  );
  const a=fakePool({previous:'scoping',archivedAt:'2026-11-05T00:00:00Z'});
  await assert.rejects(
    ()=>assignDeskTicket(a,{ticket_id:ticketId,action:'self'},'localoperator'),
    /Archived or closed ticket/
  );
});


test('ENK-TICKET-10 search/status filters accept only validated read-only values',()=>{
  assert.deepEqual(validateDeskQueueFilter({search:'  Training  ',status:'in_progress',
    mine_only:true,include_archived:false}),{
    search:'Training',status:'in_progress',mineOnly:true,includeArchived:false
  });
  assert.deepEqual(validateDeskQueueFilter({}),{
    search:'',status:'all',mineOnly:false,includeArchived:false
  });
  for(const invalid of [
    null,[],{status:'in_progress;DROP TABLE tickets'},
    {search:'x'.repeat(101)},{status:'unknown'},
    {mine_only:'true'},{include_archived:1},
    {search:'notes',actor:'spoofed'},{search:123},
  ])assert.throws(()=>validateDeskQueueFilter(invalid));
});

test('ENK-TICKET-10 filters server-side before the 100-ticket bound, no writes',async()=>{
  const queries=[];
  const pool={query:async(sql,args)=>{
    queries.push({sql,args});
    return {rows:[]};
  }};
  const filters=validateDeskQueueFilter({
    search:'incident',status:'waiting',mine_only:true,include_archived:true
  });
  const response=await listDeskTickets(pool,filters.search,'localoperator',filters);
  assert.equal(response.status_filter,'waiting');
  assert.equal(response.include_archived,true);
  assert.equal(response.mine_only,true);
  assert.equal(response.items.length,0);
  assert.equal(queries.length,1);
  const q=queries[0];
  assert.match(q.sql,/t.status=\$6::text/);
  assert.match(q.sql,/LIMIT 101/);
  assert.match(q.sql,/t.assigned_to=\$5/);
  assert.deepEqual(q.args,['incident','%incident%',true,true,'localoperator','waiting']);
  assert.ok(queries.every(q=>/^\s*SELECT/.test(q.sql)));
  await assert.rejects(
    ()=>listDeskTickets(pool,'','localoperator',{status:'waiting;--'}),
    /Invalid ticket queue status/
  );
  assert.equal(queries.length,1,'invalid filter cannot reach PostgreSQL');
});

test('My tickets queue uses local assignment and latest recorded priority/due action, read-only',async()=>{
  const queries=[];
  const pool={query:async(sql,args)=>{
    queries.push({sql,args});
    if(sql.includes('FROM arl_workbench_tickets t'))return {rows:[{
      id:ticketId,ticket_number:'ARL-2026-000999',title:'Synthetic support',
      client_name:'Example Co',status:'in_progress',assigned_to:'localoperator',
      archived_at:null,updated_at:'2026-11-13'
    }]};
    if(sql.includes('FROM enkyron_ticket_triage_reviews'))
      return {rows:[{ticket_id:ticketId,priority:'high'}]};
    if(sql.includes('FROM enkyron_ticket_action_versions'))
      return {rows:[{ticket_id:ticketId,title:'Call customer',due_on:'2026-11-16'}]};
    throw Error('Unexpected query');
  }};
  const result=await listDeskTickets(pool,'ARL-2026','localoperator',{mineOnly:true});
  assert.equal(result.mine_only,true);
  assert.equal(result.items.length,1);
  assert.equal(result.items[0].priority,'high');
  assert.equal(result.items[0].next_action_title,'Call customer');
  assert.equal(result.items[0].next_due_on,'2026-11-16');
  assert.match(queries[0].sql,/t.assigned_to=\$5/);
  assert.equal(queries[0].args[4],'localoperator');
  assert.ok(queries.every(x=>/^\s*SELECT/.test(x.sql)));
});

test('queue explicitly reports absent optional triage/action history schema without inventing priority',async()=>{
  const pool={query:async(sql)=>{
    if(sql.includes('FROM arl_workbench_tickets t'))return {rows:[{
      id:ticketId,ticket_number:'ARL-2026-000999',title:'Support',
      client_name:'Example Co',status:'new',assigned_to:null
    }]};
    const err=new Error('undefined_table');err.code='42P01';throw err;
  }};
  const result=await listDeskTickets(pool,'','localoperator');
  assert.equal(result.priority_available,false);
  assert.equal(result.actions_available,false);
  assert.equal(result.items[0].priority,null);
  assert.equal(result.items[0].next_due_on,null);
  await assert.rejects(()=>listDeskTickets(pool,'',''),/local operator is required/);
});

test('SOC duplicate preview requires matching verified event owner and scope, never closes',()=>{
  const sample={
    primary:{id:ticketId,source_event_id:'E7',verified_owner_id:'asset-owner-7',
      scope_digest:'a'.repeat(64),status:'in_progress',archived:false},
    duplicate:{id:'2222222a-2222-4333-8444-555555555555',source_event_id:'E7',
      verified_owner_id:'asset-owner-7',scope_digest:'a'.repeat(64),
      status:'new',archived:false}
  };
  const good=reviewDeskDuplicateEvidence(sample);
  assert.equal(good.eligible_for_human_review,true);
  assert.equal(good.action,'REVIEW_ONLY');
  assert.match(good.warning,/primary ticket must remain open/);
  for(const [field, value] of [
    ['source_event_id','E8'],['verified_owner_id','different-owner'],
    ['scope_digest','b'.repeat(64)],['status','closed'],['archived',true]
  ]){
    const changed={...sample,duplicate:{...sample.duplicate,[field]:value}};
    assert.equal(reviewDeskDuplicateEvidence(changed).eligible_for_human_review,false,field);
  }
  assert.equal(reviewDeskDuplicateEvidence({
    ...sample,primary:{...sample.primary,status:'closed'}
  }).eligible_for_human_review,false);
  assert.throws(()=>reviewDeskDuplicateEvidence({
    ...sample,duplicate:{...sample.duplicate,id:ticketId}
  }),/cannot duplicate itself/);
  assert.throws(()=>reviewDeskDuplicateEvidence({
    ...sample,duplicate:{...sample.duplicate,scope_digest:'unverified'}
  }),/Invalid duplicate ticket evidence/);
  assert.throws(()=>reviewDeskDuplicateEvidence({
    ...sample,duplicate:{...sample.duplicate,source_event_id:'E7\nUNTRUSTED'}
  }),/Invalid duplicate ticket evidence/);
});
