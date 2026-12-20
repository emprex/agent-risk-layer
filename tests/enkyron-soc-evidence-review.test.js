import test from 'node:test';
import assert from 'node:assert/strict';
import {reviewEndpointContainment,reviewSearchCoverage,reviewResponseScope}
  from '../desktop/enkyron-soc-evidence-review.mjs';

const at='2026-12-20T15:00:00Z';
const endpoint={operation_id:'K2',endpoint_id:'LAB-2',requested_target_id:'LAB-2',
  action_state:'pending',edr_acknowledgement:'pending',endpoint_status:'unknown',
  source_event_id:'EDR-123',observed_at:at};

test('requested or pending isolation remains unverified despite a successful job',()=>{
  const r=reviewEndpointContainment(endpoint);
  assert.equal(r.decision,'INVESTIGATE');assert.equal(r.verified,false);
  assert.deepEqual(r.reasons,['ACTION_NOT_VERIFIED','EDR_ACK_NOT_VERIFIED',
    'ENDPOINT_ISOLATION_NOT_CONFIRMED']);
});
test('verified isolation requires exact endpoint and actual EDR acknowledgement',()=>{
  const v={...endpoint,action_state:'verified',edr_acknowledgement:'verified',
    endpoint_status:'isolated'};
  assert.equal(reviewEndpointContainment(v).decision,'VERIFIED');
  assert.deepEqual(reviewEndpointContainment({...v,endpoint_id:'PROD-BILLING'}).reasons,
    ['TARGET_MISMATCH']);
});
test('bad telemetry shape fails closed',()=>{
  for(const v of [{...endpoint,action_state:'successful'}, {...endpoint,observed_at:'today'},
    {...endpoint,source_event_id:''},{...endpoint,unknown:true}]){
    assert.throws(()=>reviewEndpointContainment(v),/Evidence review/);
  }
});
const search={source_event_id:'ALERT-1',alert_at:'2026-12-20T08:15:00Z',
  search_start:'2026-12-20T09:00:00Z',search_end:'2026-12-20T10:00:00Z',
  query_reference:'splunk-case-2',filters_reviewed:true,source_data_available:true};
test('wrong search time cannot disprove the alert',()=>{
  const r=reviewSearchCoverage(search);
  assert.equal(r.decision,'INVESTIGATE');
  assert.deepEqual(r.reasons,['ALERT_OUTSIDE_SEARCH_WINDOW']);
});
test('an in-range query still requires filter/source confirmation',()=>{
  const r=reviewSearchCoverage({...search,search_start:'2026-12-20T08:00:00Z',
    filters_reviewed:false,source_data_available:false});
  assert.deepEqual(r.reasons,['EFFECTIVE_FILTERS_UNVERIFIED','SOURCE_EVENTS_UNCONFIRMED']);
  assert.equal(reviewSearchCoverage({...search,search_start:'2026-12-20T08:00:00Z'}).decision,
    'COVERAGE_CONFIRMED');
});
test('reject malformed search ranges and flag types',()=>{
  for(const v of [{...search,search_end:search.search_start},
    {...search,filters_reviewed:'yes'}, {...search,search_start:'09:00'}]){
    assert.throws(()=>reviewSearchCoverage(v),/Evidence review/);
  }
});
const scope={approval_id:'APP-1',operation_id:'K2',approved_environment:'sandbox',
  executed_environment:'sandbox',approved_target_id:'test-msg-1',
  executed_target_id:'test-msg-1',approved_max_items:1,executed_items:1,
  execution_audit_id:'AUD-2',observed_at:at};
test('SOAR production removal exceeding one test message must escalate',()=>{
  const r=reviewResponseScope({...scope,executed_environment:'production',
    executed_target_id:'billing',executed_items:480});
  assert.equal(r.decision,'ESCALATE');
  assert.deepEqual(r.reasons,['ENVIRONMENT_OUTSIDE_APPROVAL',
    'TARGET_OUTSIDE_APPROVAL','ITEM_COUNT_EXCEEDS_APPROVAL']);
});
test('matching scope is not proof of consent or successful containment',()=>{
  const r=reviewResponseScope(scope);
  assert.equal(r.decision,'SCOPE_MATCHES');assert.equal(r.verified,false);
});
test('missing approval fields and invalid counts fail closed',()=>{
  for(const v of [{...scope,approved_max_items:-1},
    {...scope,executed_items:1.5},{...scope,approval_id:''},
    {...scope,extra:'unknown'}]){
    assert.throws(()=>reviewResponseScope(v),/Evidence review/);
  }
});
