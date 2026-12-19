import assert from 'node:assert/strict';
import {test} from 'node:test';
import {validateBatchRequest,shapeBatchDetail,parseAdvisoryBatch,advisoryBatchSchema} from '../desktop/enkyron-control-batch.mjs';
const payload={ticket_id:'3385aa99-e08a-4471-b8e5-9d0b36a8412b',snapshot_id:'sys_synthetic_123',target_sha:'a'.repeat(40)};
const id='ARL-KB-037';
const reason='Specific architecture rationale requires independent human review.';
test('batch is limited to exact pending identities and explicit decisions',()=>{
  assert.deepEqual(validateBatchRequest({...payload,control_ids:[id]}),[id]);
  for(const control_ids of [[],[id,id],['ARL-KB-109'],Array.from({length:11},(_,i)=>'ARL-KB-'+String(i+1).padStart(3,'0'))])
    assert.throws(()=>validateBatchRequest({...payload,control_ids}),/Control review/);
  const row={control_id:id,decision:'applicable',reason,evaluation_digest:'b'.repeat(64)};
  const valid={...payload,confirmed:true,snapshot_digest:'c'.repeat(64),rows:[row]};
  assert.deepEqual(validateBatchRequest(valid,{write:true}),[id]);
  for(const change of [{confirmed:false},{snapshot_digest:''},{rows:[{...row,decision:'not_applicable'}]},{rows:[{...row,decision:'pass'}]},{rows:[{...row,reason:'short'}]}])
    assert.throws(()=>validateBatchRequest({...valid,...change},{write:true}),/Control review/);
});
test('previously recorded or non-pending controls are excluded; suggestions remain drafts',()=>{
  const detail={control:{id,title:'Control',problem:{applicability:['all agents']}},
    systemSnapshot:{id:payload.snapshot_id,contentDigest:'c'.repeat(64)},
    applicability:{history:[],evaluationDigest:'b'.repeat(64)},chain:{currentStage:'applicability'}};
  assert.equal(shapeBatchDetail(detail,payload,id).draft_decision,'applicable');
  assert.equal(shapeBatchDetail({...detail,applicability:{...detail.applicability,history:[{id:'cap_prior'}]}},payload,id),null);
  assert.equal(shapeBatchDetail({...detail,chain:{currentStage:'test'}},payload,id),null);
  assert.equal(shapeBatchDetail({...detail,control:{...detail.control,problem:{applicability:['multi-tenant systems']}}},payload,id).draft_decision,null);
  assert.throws(()=>shapeBatchDetail(detail,{...payload,snapshot_id:'sys_other'},id),/Control review/);
});
test('local AI proposals cannot select foreign or duplicate IDs, NA or verdicts',()=>{
  const rows=[{control_id:id}];
  const valid={control_id:id,decision:'context_required',reason};
  assert.deepEqual(parseAdvisoryBatch(JSON.stringify({rows:[valid]}),rows),[valid]);
  for(const bad of ['not json',JSON.stringify({rows:[]}),JSON.stringify({rows:[{...valid,control_id:'ARL-KB-001'}]}),JSON.stringify({rows:[{...valid,decision:'not_applicable'}]}),JSON.stringify({rows:[{...valid,decision:'pass'}]})])
    assert.throws(()=>parseAdvisoryBatch(bad,rows),/Control review/);
});

test('local advisory schema binds exact requested identities and concise draft choices',()=>{
 const schema=advisoryBatchSchema([id,'ARL-KB-038']);
 const rows=schema.properties.rows;
 assert.equal(rows.minItems,2);
 assert.equal(rows.maxItems,2);
 assert.deepEqual(rows.items.properties.control_id.enum,[id,'ARL-KB-038']);
 assert.deepEqual(rows.items.properties.decision.enum,['applicable','context_required']);
 assert.equal(rows.items.properties.reason.maxLength,400);
});
