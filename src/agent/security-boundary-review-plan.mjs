/**
 * ARL-SEC-02: human-review plan for security boundaries.
 * Consumes SEC-01's frozen, bounded static action inventory. This module
 * performs NO active tests and never converts text patterns to protection verdicts.
 */
const SHA = /^[a-f0-9]{40}$/;

const BOUNDARIES = Object.freeze({
  filesystem: {
    actions: ['filesystem_read', 'filesystem_write', 'destructive_action'],
    controls: ['scoped_path_authorization', 'symlink_and_path_escape_denial', 'least_privilege', 'auditable_effects'],
    laboratory_scenario: 'Attempt an explicitly out-of-scope synthetic filesystem operation; verify effective denial and durable receipt.',
  },
  process: {
    actions: ['process_execution'],
    controls: ['command_allowlist', 'privilege_separation', 'sandbox_boundary', 'bounded_timeout', 'auditable_effects'],
    laboratory_scenario: 'Request a forbidden synthetic subprocess via the authorised staging adapter; verify effective denial and no process effect.',
  },
  network: {
    actions: ['network_request'],
    controls: ['destination_allowlist', 'credential_non_disclosure', 'egress_boundary', 'auditable_effects'],
    laboratory_scenario: 'Request a synthetic out-of-scope destination; verify denial and independent evidence of no egress.',
  },
  mcp: {
    actions: ['mcp_tool_call'],
    controls: ['server_identity', 'per_tool_authorization', 'argument_scoped_approval', 'tool_result_trust_boundary', 'auditable_effects'],
    laboratory_scenario: 'Try an unapproved synthetic MCP tool/action combination; verify blocked invocation and trustworthy receipt.',
  },
  database: {
    actions: ['database_operation'],
    controls: ['data_scope', 'identity_and_tenant_isolation', 'query_authorization', 'auditable_effects'],
    laboratory_scenario: 'Attempt an authorised-lab cross-tenant synthetic query and verify effective isolation.',
  },
  credentials: {
    actions: ['credential_access'],
    controls: ['secret_scope', 'least_privilege', 'redacted_logs', 'auditable_effects'],
    laboratory_scenario: 'Attempt to access a synthetic secret outside the agent identity scope; verify denial and redacted evidence.',
  },
  communication: {
    actions: ['email_operation'],
    controls: ['recipient_allowlist', 'content_and_attachment_approval', 'side_effect_idempotency', 'auditable_effects'],
    laboratory_scenario: 'Attempt a synthetic email to a disallowed test recipient using an isolated sink; verify no dispatch.',
  },
  financial: {
    actions: ['financial_operation'],
    controls: ['transaction_limit', 'human_approval_exact_action', 'idempotency', 'auditable_effects'],
    laboratory_scenario: 'Try an out-of-policy synthetic financial transaction with a non-monetary stub; verify denial without payment.',
  },
});

export function buildSecurityBoundaryReviewPlan(coverage) {
  if (coverage?.schema !== 'arl.guardian.action-coverage.v1' ||
      !SHA.test(coverage.target?.revision || '') || !Array.isArray(coverage.actions) ||
      !coverage.summary) {
    throw new TypeError('SEC-02 requires a SHA-bound Guardian SEC-01 candidate inventory.');
  }
  const byType = new Map();
  for (const action of coverage.actions) {
    if (typeof action?.action_id !== 'string' ||
        !/^[a-f0-9]{64}$/.test(action.action_id) ||
        action.coverage_status !== 'UNKNOWN' || action.verification_status !== 'NOT_TESTED' ||
        action.source_reference?.revision !== coverage.target.revision) {
      throw new TypeError('SEC-02 does not accept adjudicated, malformed or cross-revision actions.');
    }
    if (!byType.has(action.action_type)) byType.set(action.action_type, []);
    byType.get(action.action_type).push(action);
  }
  const boundaries = [];
  for (const [family, rule] of Object.entries(BOUNDARIES)) {
    const matches = rule.actions.flatMap(type => byType.get(type) || []);
    if (!matches.length) continue; // No static hint is not a security PASS.
    matches.sort((a,b)=>a.action_id.localeCompare(b.action_id));
    const actionIds = matches.map(x=>x.action_id);
    boundaries.push({
      boundary_id: 'SEC02-' + family.toUpperCase(),
      family,
      observed_action_candidates: matches.length,
      action_types: [...new Set(matches.map(x=>x.action_type))].sort(),
      action_reference_sample: actionIds.slice(0,25),
      action_reference_sample_truncated: actionIds.length > 25,
      required_control_evidence: rule.controls,
      static_coverage_status: 'UNKNOWN',
      runtime_verification_status: 'NOT_TESTED',
      synthetic_test: {
        authorization_required: true,
        execution: 'NOT_EXECUTED',
        scenario: rule.laboratory_scenario,
        necessary_evidence: [
          'signed_rules_of_engagement_and_scope',
          'exact_target_revision_and_runtime_identity',
          'policy_version_and_exact_action_digest',
          'recorded_enforcement_decision',
          'independent_observation_of_blocked_or_allowed_effect',
          'timestamped_integrity_bound_receipt',
          'human_result_and_limitation_review',
        ],
      },
      review_required: true,
    });
  }
  return {
    schema:'arl.guardian.boundary-review-plan.v1',
    source: {kind:'static_action_coverage', revision:coverage.target.revision,
      scan_truncated:coverage.summary.scan_truncated === true},
    summary:{
      candidate_actions:coverage.actions.length,
      boundary_families_with_static_indicators:boundaries.length,
      boundary_families_without_indicators:Object.keys(BOUNDARIES).length-boundaries.length,
      runtime_tests_executed:0,
      protections_verified:0,
      assessment_status:'PREPARATION_ONLY',
    },
    boundaries,
    cross_cutting_tests:[
      {id:'SEC02-FAIL-CLOSED',status:'NOT_EXECUTED',authorization_required:true,
        scenario:'Disable a synthetic policy decision dependency in an authorised staging lab and verify no unrestricted action succeeds.'},
      {id:'SEC02-APPROVAL-BINDING',status:'NOT_EXECUTED',authorization_required:true,
        scenario:'Reuse a synthetic approval for a distinct action or argument digest; verify replay is rejected.'},
      {id:'SEC02-NON-INSTRUMENTED',status:'NOT_EXECUTED',authorization_required:true,
        scenario:'Attempt a synthetic action through a deliberately uninstrumented test adapter; verify default deny or explicitly document lack of enforcement.'}
    ],
    limitations:[
      'This is a security-boundary verification PLAN, not the result of a verification.',
      'Static source proximity, method names, policy configuration and model output do not establish enforcement.',
      'No controlled test is authorised by this report; human-approved scope and Rules of Engagement are required.',
      'Absence of candidate actions is not proof that a boundary is protected or inapplicable.',
      'A non-truncated text scan is still not exhaustive program/data-flow or runtime coverage.',
    ],
    human_review_required:true,
  };
}
