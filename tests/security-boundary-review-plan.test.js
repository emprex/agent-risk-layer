import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSecurityBoundaryReviewPlan } from '../src/agent/security-boundary-review-plan.mjs';

const revision='a'.repeat(40);
const makeAction=(type,digest)=>({
  action_id:digest.repeat(64),action_type:type,
  coverage_status:'UNKNOWN',verification_status:'NOT_TESTED',
  source_reference:{path:'agents/worker.py',line:1,revision},
});
const coverage=actions=>({
  schema:'arl.guardian.action-coverage.v1',target:{revision},
  summary:{scan_truncated:false},actions,
});

test('SEC-02 maps source candidates to boundary evidence plans without inventing PASS',()=>{
  const report=buildSecurityBoundaryReviewPlan(coverage([
    makeAction('filesystem_read','1'),makeAction('mcp_tool_call','2'),makeAction('financial_operation','3'),
  ]));
  assert.equal(report.summary.candidate_actions,3);
  assert.deepEqual(report.boundaries.map(b=>b.family),['filesystem','mcp','financial']);
  assert.equal(report.summary.runtime_tests_executed,0);
  assert.equal(report.summary.protections_verified,0);
  assert.ok(report.boundaries.every(b=>b.runtime_verification_status==='NOT_TESTED' &&
    b.static_coverage_status==='UNKNOWN' && b.synthetic_test.authorization_required &&
    b.synthetic_test.execution==='NOT_EXECUTED' && b.synthetic_test.necessary_evidence.length>=5));
  assert.ok(report.cross_cutting_tests.every(t=>t.status==='NOT_EXECUTED'));
});

test('SEC-02 requires a correctly revision-bound, undecided source inventory',()=>{
  const x=makeAction('filesystem_read','1');
  assert.throws(()=>buildSecurityBoundaryReviewPlan(coverage([{...x,coverage_status:'PROTECTED'}])),/does not accept/);
  assert.throws(()=>buildSecurityBoundaryReviewPlan(coverage([{...x,source_reference:{...x.source_reference,revision:'b'.repeat(40)}}])),/does not accept/);
  assert.throws(()=>buildSecurityBoundaryReviewPlan(coverage([{...x,action_id:'invalid'}])),/does not accept/);
  assert.throws(()=>buildSecurityBoundaryReviewPlan({...coverage([]),target:{revision:'bad'}}),/SHA-bound/);
});

test('SEC-02 empty and partial scan stay review-only, never safe or fully covered',()=>{
  const result=buildSecurityBoundaryReviewPlan({...coverage([]),summary:{scan_truncated:true}});
  assert.equal(result.summary.boundary_families_without_indicators,8);
  assert.equal(result.source.scan_truncated,true);
  assert.equal(result.summary.assessment_status,'PREPARATION_ONLY');
  assert.equal(result.human_review_required,true);
});

test('SEC-02 source reference samples remain bounded with honest sampling',()=>{
  const inputs=Array.from({length:40},(_,i)=>({...makeAction('process_execution',i.toString(16).padStart(64,'0').slice(-1)),
    action_id:i.toString(16).padStart(64,'0')}));
  const result=buildSecurityBoundaryReviewPlan(coverage(inputs));
  assert.equal(result.boundaries[0].observed_action_candidates,40);
  assert.equal(result.boundaries[0].action_reference_sample.length,25);
  assert.equal(result.boundaries[0].action_reference_sample_truncated,true);
});
