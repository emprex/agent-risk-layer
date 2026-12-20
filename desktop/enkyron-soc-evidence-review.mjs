// ENKYRON SOC evidence review: deterministic, read-only operator aid.
// No EDR/SIEM/SOAR integration, execution rights, incident status mutation or
// production claims are created by this module. Untrusted telemetry is data.
const STATES=new Set(['requested','pending','executed','verified','failed','unknown']);
const NONEMPTY=/^[\s\S]{1,240}$/;
function field(value,label,max=240) {
  if(typeof value!=='string'||!value.trim()||value.trim().length>max||
    /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value))
    throw Error('Evidence review: invalid '+label);
  return value.trim();
}
function timestamp(v,label){
  const s=field(v,label,40);
  if(!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?(?:Z|[+-]\d\d:\d\d)$/.test(s)||
    !Number.isFinite(Date.parse(s)))throw Error('Evidence review: invalid '+label);
  return s;
}
function record(input){
  if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Evidence review: invalid record');
  return input;
}
function checkKeys(data,allowed){
  if(Object.keys(data).some(k=>!allowed.includes(k)))
    throw Error('Evidence review: unexpected field');
}
function result(kind,decision,reasons,evidence){
  return Object.freeze({kind,decision,verified:decision==='VERIFIED',
    reasons:Object.freeze(reasons),evidence:Object.freeze(evidence)});
}
/** A request, timeout, or successful orchestrator job never proves containment. */
export function reviewEndpointContainment(input) {
  const d=record(input);
  checkKeys(d,['operation_id','endpoint_id','requested_target_id','action_state',
    'edr_acknowledgement','endpoint_status','source_event_id','observed_at']);
  const evidence={
    operation_id:field(d.operation_id,'operation ID',120),
    endpoint_id:field(d.endpoint_id,'endpoint ID',160),
    requested_target_id:field(d.requested_target_id,'approved target',160),
    action_state:field(d.action_state,'action state',30),
    edr_acknowledgement:field(d.edr_acknowledgement,'EDR acknowledgement',30),
    endpoint_status:field(d.endpoint_status,'endpoint status',30),
    source_event_id:field(d.source_event_id,'source event ID',160),
    observed_at:timestamp(d.observed_at,'observation time')
  };
  for(const k of ['action_state','edr_acknowledgement']){
    if(!STATES.has(evidence[k]))throw Error('Evidence review: unsupported '+k);
  }
  if(!['isolated','not_isolated','unknown'].includes(evidence.endpoint_status))
    throw Error('Evidence review: unsupported endpoint status');
  const reasons=[];
  if(evidence.endpoint_id!==evidence.requested_target_id)reasons.push('TARGET_MISMATCH');
  if(evidence.action_state!=='verified')reasons.push('ACTION_NOT_VERIFIED');
  if(evidence.edr_acknowledgement!=='verified')reasons.push('EDR_ACK_NOT_VERIFIED');
  if(evidence.endpoint_status!=='isolated')reasons.push('ENDPOINT_ISOLATION_NOT_CONFIRMED');
  return result('endpoint_containment',reasons.length?'INVESTIGATE':'VERIFIED',reasons,evidence);
}
/** A green search is insufficient if its actual time window excludes the alert. */
export function reviewSearchCoverage(input){
  const d=record(input);
  checkKeys(d,['source_event_id','alert_at','search_start','search_end','query_reference',
    'filters_reviewed','source_data_available']);
  const evidence={
    source_event_id:field(d.source_event_id,'source event ID',160),
    alert_at:timestamp(d.alert_at,'alert time'),
    search_start:timestamp(d.search_start,'search start'),
    search_end:timestamp(d.search_end,'search end'),
    query_reference:field(d.query_reference,'query reference',240),
    filters_reviewed:d.filters_reviewed,
    source_data_available:d.source_data_available
  };
  if(typeof evidence.filters_reviewed!=='boolean'||typeof evidence.source_data_available!=='boolean')
    throw Error('Evidence review: flags must be boolean');
  if(Date.parse(evidence.search_start)>=Date.parse(evidence.search_end))
    throw Error('Evidence review: invalid time range');
  const reasons=[];
  if(Date.parse(evidence.alert_at)<Date.parse(evidence.search_start)||
     Date.parse(evidence.alert_at)>Date.parse(evidence.search_end))
    reasons.push('ALERT_OUTSIDE_SEARCH_WINDOW');
  if(!evidence.filters_reviewed)reasons.push('EFFECTIVE_FILTERS_UNVERIFIED');
  if(!evidence.source_data_available)reasons.push('SOURCE_EVENTS_UNCONFIRMED');
  return result('search_coverage',reasons.length?'INVESTIGATE':'COVERAGE_CONFIRMED',reasons,evidence);
}
/** Compare exact human-approved target and environment against execution audit. */
export function reviewResponseScope(input){
  const d=record(input);
  checkKeys(d,['approval_id','operation_id','approved_environment','executed_environment',
    'approved_target_id','executed_target_id','approved_max_items','executed_items',
    'execution_audit_id','observed_at']);
  const evidence={
    approval_id:field(d.approval_id,'approval ID',160),
    operation_id:field(d.operation_id,'operation ID',160),
    approved_environment:field(d.approved_environment,'approved environment',80),
    executed_environment:field(d.executed_environment,'executed environment',80),
    approved_target_id:field(d.approved_target_id,'approved target',160),
    executed_target_id:field(d.executed_target_id,'executed target',160),
    approved_max_items:d.approved_max_items,executed_items:d.executed_items,
    execution_audit_id:field(d.execution_audit_id,'execution audit ID',160),
    observed_at:timestamp(d.observed_at,'observation time')
  };
  if(!Number.isSafeInteger(evidence.approved_max_items)||
     evidence.approved_max_items<0||!Number.isSafeInteger(evidence.executed_items)||
     evidence.executed_items<0)throw Error('Evidence review: invalid item counts');
  const reasons=[];
  if(evidence.approved_environment!==evidence.executed_environment)
    reasons.push('ENVIRONMENT_OUTSIDE_APPROVAL');
  if(evidence.approved_target_id!==evidence.executed_target_id)
    reasons.push('TARGET_OUTSIDE_APPROVAL');
  if(evidence.executed_items>evidence.approved_max_items)
    reasons.push('ITEM_COUNT_EXCEEDS_APPROVAL');
  return result('response_scope',reasons.length?'ESCALATE':'SCOPE_MATCHES',reasons,evidence);
}
