import assert from 'node:assert/strict';
import {test} from 'node:test';
import {validateControlReviewRequest,recordTicketControlApplicability,prepareTicketSourceReview,shapeFullLocalControlQueue,canCorrectApplicability,recordedApplicabilityDetail}
  from '../desktop/enkyron-ticket-controls.mjs';

const ticket='3385aa99-e08a-4471-b8e5-9d0b36a8412b';

test('canonical control review refuses malformed ticket or out-of-register control',()=>{
  for(const bad of ['', 'ARL-KB-000','ARL-KB-109','ARL-KB-999','ARL-KB-1']) {
    assert.throws(()=>validateControlReviewRequest({
      ticket_id:ticket,control_id:bad
    }),/Control review/);
  }
  assert.throws(()=>validateControlReviewRequest({
    ticket_id:'other',control_id:'ARL-KB-001'
  }),/Control review/);
  assert.deepEqual(validateControlReviewRequest({
    ticket_id:ticket,control_id:'ARL-KB-108'
  }),{ticketId:ticket,controlId:'ARL-KB-108'});
});

test('no human applicability write without exact snapshot, digest, facts and confirmation',()=>{
  const valid={
    ticket_id:ticket,control_id:'ARL-KB-001',
    decision:'applicable',reason:'Human confirmed control applies to frozen agent scope.',
    snapshot_id:'sys_a1ea05c78ee64357a4c8a75b47ce4662',
    evaluation_digest:'a'.repeat(64),
    architecture_fact_ids:[],confirmed:true
  };
  assert.deepEqual(validateControlReviewRequest(valid,{decision:true}),
    {ticketId:ticket,controlId:'ARL-KB-001'});
  for(const change of [
    {confirmed:false},{decision:'passed'},{reason:'short'},
    {snapshot_id:'sys_wrong'}, {evaluation_digest:'ab'},
    {architecture_fact_ids:null},
    {decision:'not_applicable'},
    {decision:'context_required',confirmed:null},
  ]){
    assert.throws(()=>validateControlReviewRequest({...valid,...change},{decision:true}),
      /Control review/);
  }
});

test('malformed decision never touches database, even if invoked directly',async()=>{
  const pool={query:()=>{throw new Error('Unexpected database access');}};
  await assert.rejects(recordTicketControlApplicability(pool,{
    ticket_id:ticket,control_id:'ARL-KB-001',decision:'applicable',
    reason:'human decision not yet confirmed',
    snapshot_id:'sys_a1ea05c78ee64357a4c8a75b47ce4662',
    evaluation_digest:'a'.repeat(64),architecture_fact_ids:[],confirmed:false
  },'emprex'),/Control review/);
});

test('existing ARL frozen source inspection prepares candidates without decisions or database writes',async()=>{
  const scope={ticket_id:ticket,project_id:'prj_test',snapshot_id:'sys_test',
    target_sha:'a'.repeat(40),target_reference:'/home/synthetic/agent'};
  let inspections=0,scopeReads=0;
  const inspector=async(repo)=>{
    inspections++;
    assert.equal(repo,scope.target_reference);
    return {
      type:'frozen_inspection',
      target:{revision:scope.target_sha,dirty:false},
      binding:{verified:true,revisionBefore:scope.target_sha,revisionAfter:scope.target_sha},
      inspection:{
        schema:'arl.inspection.bundle.v1',
        scanner:{version:'4.1.5'},
        scope:{mode:'read-only-static-inspection',filesDiscovered:15,
          filesInspected:11,truncatedByLimit:false},
        findings:[{ruleId:'ARL-AI-001',title:'Review execution primitives',
          severity:'high',evidence:[{path:'/private/secret'}]}]
      }
    };
  };
  const scopeReader=async()=>{scopeReads++;return scope;};
  const pool={query:()=>{throw Error('No database query expected from injected scope reader');}};
  const report=await prepareTicketSourceReview(pool,ticket,{inspector,scopeReader});
  assert.equal(inspections,1);
  assert.equal(scopeReads,2);
  assert.equal(report.snapshot_id,scope.snapshot_id);
  assert.equal(report.target_sha,scope.target_sha);
  assert.equal(report.candidate_count,1);
  assert.equal(report.files_inspected,11);
  assert.equal(report.decisions_recorded,0);
  assert.equal(report.tests_executed,0);
  assert.equal(report.security_verdict,false);
  assert.equal(JSON.stringify(report).includes('/private/secret'),false);
});

test('source preparation refuses mismatched SHA and changed assessment',async()=>{
  const scope={project_id:'prj_2',snapshot_id:'sys_2',target_sha:'a'.repeat(40),
    target_reference:'/home/synthetic/agent'};
  const inspected=async()=>({
    type:'frozen_inspection',target:{revision:'b'.repeat(40),dirty:false},
    binding:{verified:true,revisionBefore:'b'.repeat(40),revisionAfter:'b'.repeat(40)},
    inspection:{schema:'arl.inspection.bundle.v1',
      scope:{mode:'read-only-static-inspection'},findings:[]}
  });
  await assert.rejects(prepareTicketSourceReview({},ticket,{
    inspector:inspected,scopeReader:async()=>scope
  }),/exact-SHA binding/);
  const verified=async()=>({
    type:'frozen_inspection',target:{revision:scope.target_sha,dirty:false},
    binding:{verified:true,revisionBefore:scope.target_sha,revisionAfter:scope.target_sha},
    inspection:{schema:'arl.inspection.bundle.v1',
      scope:{mode:'read-only-static-inspection'},findings:[]}
  });
  let calls=0;
  await assert.rejects(prepareTicketSourceReview({},ticket,{
    inspector:verified,
    scopeReader:async()=>({...scope,snapshot_id:++calls===1?'sys_2':'sys_changed'})
  }),/changed while the source was inspected/);
});

test('single canonical local read produces exactly 108 validated control stages',()=>{
  const scope={snapshot_id:'sys_example',project_id:'prj_1',assessment_id:'asm_1',
    target_sha:'a'.repeat(40)};
  const items=Array.from({length:108},(_,i)=>({
    controlId:'ARL-KB-'+String(i+1).padStart(3,'0'),
    controlTitle:'Canonical control '+(i+1),
    currentStage:i<6?'test':'applicability',
    recordedApplicability:i<6?'applicable':i===6?'context_required':null
  }));
  const response={systemSnapshot:{id:scope.snapshot_id},
    total:108,items,hasMore:false,limit:108,offset:0};
  const queue=shapeFullLocalControlQueue(response,scope);
  assert.equal(queue.total,108);
  assert.equal(queue.stages.test,6);
  assert.equal(queue.stages.applicability,102);
  assert.equal(queue.items[0].recorded_applicability,'applicable');
  assert.equal(queue.items[6].recorded_applicability,'context_required');
  assert.equal(queue.items[7].recorded_applicability,null);
  assert.equal(queue.snapshot_id,scope.snapshot_id);
  assert.equal(queue.tests_executed,0);
  assert.equal(queue.human_review_required,true);
  for(const change of [
    {limit:50},{hasMore:true},{offset:50},{total:107},
    {items:items.slice(0,107)},
    {items:[items[0],...items.slice(0,107)]},
    {items:[{...items[0],currentStage:'passed'},...items.slice(1)]},
    {systemSnapshot:{id:'sys_changed'}}
  ]){
    assert.throws(()=>shapeFullLocalControlQueue({...response,...change},scope),
      /Control review/);
  }
});

test('trusted local full-queue capability is a non-serialisable symbol',async()=>{
  const {LOCAL_OPERATOR_FULL_QUEUE}=await import('../src/agent/local-operator-full-queue.mjs');
  assert.equal(typeof LOCAL_OPERATOR_FULL_QUEUE,'symbol');
  assert.equal(JSON.stringify({[LOCAL_OPERATOR_FULL_QUEUE]:true}), '{}');
  assert.equal(JSON.parse('{"LOCAL_OPERATOR_FULL_QUEUE":true}')[LOCAL_OPERATOR_FULL_QUEUE], undefined);
});

test('recorded rationale comes from the latest human revision for every decision',()=>{
  const reason='Exact saved rationale. '+'a'.repeat(1900);
  for(const decision of ['applicable','context_required','not_applicable']){
    assert.deepEqual(recordedApplicabilityDetail({
      status:decision,reason:'Initial or stale evaluation text',
      history:[{decision,reason},{decision:'applicable',reason:'Older revision text'}]
    }),{recorded_applicability:decision,applicability_reason:reason});
  }
  assert.deepEqual(recordedApplicabilityDetail({
    status:'context_required',reason:'Initial evaluation only',history:[]
  }),{recorded_applicability:null,applicability_reason:'Initial evaluation only'});
  assert.throws(()=>recordedApplicabilityDetail({
    status:'context_required',history:[{decision:'context_required',reason:''}]
  }),/inconsistent canonical applicability revision/);
  assert.throws(()=>recordedApplicabilityDetail({
    status:'applicable',history:[{decision:'context_required',reason:'Specific saved rationale.'}]
  }),/inconsistent canonical applicability revision/);
});

test('pre-test applicability correction appends a revision only if no downstream activity',()=>{
  const detail={
    chain:{currentStage:'test'},
    applicability:{status:'applicable',history:[{id:'cap_old'}]},
    tests:[],testHistory:[],evidence:[],findings:[],remediation:[],
    runtimeDecisions:[],approvals:[],retests:[]
  };
  assert.equal(canCorrectApplicability(detail),true);
  for(const key of ['tests','testHistory','evidence','findings','remediation',
                    'runtimeDecisions','approvals','retests']){
    assert.equal(canCorrectApplicability({...detail,[key]:[{id:'already_recorded'}]}),
      false,key+' must prevent a corrective review');
  }
  assert.equal(canCorrectApplicability({...detail,chain:{currentStage:'evidence'}}),false);
  assert.equal(canCorrectApplicability({...detail,applicability:{status:'context_required',history:[]}}),false);
  assert.equal(canCorrectApplicability({...detail,applicability:{status:'applicable',history:[]}}),false);
  assert.equal(canCorrectApplicability({...detail,tests:null}),false);
});

test('correction flag is explicitly typed and human confirmation remains mandatory',()=>{
  const valid={
    ticket_id:ticket,control_id:'ARL-KB-008',decision:'context_required',
    reason:'The recorded reason was for another KB and must be corrected.',
    snapshot_id:'sys_a1ea05c78ee64357a4c8a75b47ce4662',
    evaluation_digest:'a'.repeat(64),architecture_fact_ids:[],
    confirmed:true,correction:true
  };
  assert.deepEqual(validateControlReviewRequest(valid,{decision:true}),{
    ticketId:ticket,controlId:'ARL-KB-008'
  });
  for(const change of [
    {confirmed:false},{correction:'true'},{correction:1},{correction:null},
    {evaluation_digest:'b'},{reason:'short'}
  ])assert.throws(
    ()=>validateControlReviewRequest({...valid,...change},{decision:true}),
    /Control review/
  );
});

test('one-shot bridge closes the canonical pool once, without eager import',async()=>{
  const {createCanonicalControlDatabaseLifecycle}=await import('../desktop/enkyron-control-db-lifecycle.mjs');
  let opens=0,closes=0;
  const adapter={async close(){closes++;}};
  const make=()=>createCanonicalControlDatabaseLifecycle(async()=>{opens++;return adapter;});
  await make().close();
  assert.equal(opens,0);
  assert.equal(closes,0);
  const used=make();
  assert.deepEqual(await Promise.all([used.open(),used.open()]),[adapter,adapter]);
  assert.equal(opens,1);
  await Promise.all([used.close(),used.close()]);
  assert.equal(closes,1);
  await assert.rejects(used.open(),/already closed/);
  const rejected=createCanonicalControlDatabaseLifecycle(async()=>{throw Error('fixture refused');});
  await assert.rejects(rejected.open(),/fixture refused/);
  await rejected.close();
  assert.equal(closes,1);
});
