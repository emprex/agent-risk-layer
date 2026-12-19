import { createHash } from 'node:crypto';

// ARL-SEC-01: projection of the EXISTING Guardian inspector observations.
// No filesystem access, network calls, secondary scanner or security decisions.
const ACTION_TYPES = Object.freeze({
  filesystem_read: 'filesystem_read',
  filesystem_write: 'filesystem_write',
  process_execution: 'process_execution',
  outbound_network: 'network_request',
  mcp_tool_call: 'mcp_tool_call',
  database_operation: 'database_operation',
  credential_reference: 'credential_access',
  email_operation: 'email_operation',
  financial_operation: 'financial_operation',
  destructive_action: 'destructive_action',
});
const CONTROL_TYPES = Object.freeze({
  'GUARDIAN-APPROVAL-001': 'approval_or_boundary_indicator',
  'GUARDIAN-PERMISSION-001': 'permission_or_policy_indicator',
  'GUARDIAN-AUTHN-001': 'authentication_indicator',
  'GUARDIAN-AUTHZ-001': 'authorization_indicator',
  'GUARDIAN-RECEIPT-001': 'audit_or_receipt_indicator',
});
const sha256 = (value) => createHash('sha256').update(value).digest('hex');
const GIT_SHA = /^[a-f0-9]{40}$/;

// Preserve bounded Guardian scanner omissions; avoid turning a partial inventory
// into a misleading "all sensitive actions discovered" claim.
const OMISSION_COUNTERS = Object.freeze({
  files_skipped_too_large: 'FILES_TOO_LARGE',
  files_skipped_limit: 'FILE_OR_BYTE_BUDGET',
  files_skipped_read: 'FILE_READ_FAILURES',
  files_skipped_binary: 'BINARY_FILES',
  lines_skipped_too_long: 'LINES_TOO_LONG',
  entries_skipped_unsafe: 'UNSAFE_ENTRIES',
});
function describeScanScope(scope) {
  const omissions = {};
  const reasons = [];
  for (const [key, label] of Object.entries(OMISSION_COUNTERS)) {
    const raw = scope[key];
    // Some historical tests provide a reduced mock scanner scope.
    const count = Number.isSafeInteger(raw) && raw >= 0 ? raw : 0;
    omissions[key] = count;
    if (count > 0) reasons.push(label);
  }
  if (scope.observations_truncated === true) reasons.push('OBSERVATION_LIMIT');
  if (scope.truncated === true && reasons.length === 0) reasons.push('UNSPECIFIED_TRUNCATION');
  const truncated = scope.truncated === true || reasons.length > 0;
  return {
    state: truncated ? 'TRUNCATED' : 'NO_REPORTED_OMISSIONS',
    // This describes scanner boundaries only; NOT exhaustive action coverage.
    limitations_detected: truncated,
    reasons,
    omissions,
    oversized_file_examples: Array.isArray(scope.files_skipped_too_large_examples)
      ? scope.files_skipped_too_large_examples.filter((item) =>
        item && typeof item.path === 'string' && item.path.length > 0 &&
        item.path.length <= 2048 && !item.path.startsWith('/') &&
        !item.path.split(/[\\/]/).some((part) => part === '..' || part === '') &&
        Number.isSafeInteger(item.bytes) && item.bytes > 0
      ).slice(0,20)
      : [],
    files_considered: Number.isSafeInteger(scope.files_considered) ? scope.files_considered : null,
    files_read: Number.isSafeInteger(scope.files_read) ? scope.files_read : null,
    entries_considered: Number.isSafeInteger(scope.entries_considered) ? scope.entries_considered : null,
    total_bytes_read: Number.isSafeInteger(scope.total_bytes_read) ? scope.total_bytes_read : null,
    observation_limit: Number.isSafeInteger(scope.observations_limit) ? scope.observations_limit : null,
    observations_truncated: scope.observations_truncated === true,
  };
}

function sourceLocator(observation) {
  const evidence = observation?.evidence;
  if (typeof evidence?.path !== 'string' || !evidence.path || evidence.path.startsWith('/') ||
      evidence.path.split(/[\\/]/).some(part => part === '..' || part === '') ||
      evidence.path.includes('\0') || !Number.isSafeInteger(evidence.line_start) || evidence.line_start < 1 ||
      typeof observation.detector_id !== 'string' || !observation.detector_id.startsWith('GUARDIAN-')) {
    throw new TypeError('Malformed Guardian source observation.');
  }
  return { path: evidence.path, line: evidence.line_start, detector_id: observation.detector_id };
}

export function buildActionCoverageAnalysis(inspection, { targetRevision } = {}) {
  if (inspection?.schema !== 'arl.guardian.observations.v1' ||
      !Array.isArray(inspection.observations) || !inspection.scope ||
      typeof inspection.target?.path !== 'string' || !GIT_SHA.test(targetRevision || '')) {
    throw new TypeError('Verified frozen Guardian inspection and full Git revision required.');
  }
  const candidates = [];
  const controlHints = [];
  for (const observation of inspection.observations) {
    const locator = sourceLocator(observation);
    if (CONTROL_TYPES[observation.detector_id]) {
      controlHints.push({ ...locator, type: CONTROL_TYPES[observation.detector_id] });
    }
    const actionType = ACTION_TYPES[observation.capability];
    if (!actionType) continue; // MCP configuration and policy names are not executed actions.
    const evidenceLocator = JSON.stringify([targetRevision, locator.path, locator.line, locator.detector_id]);
    candidates.push({
      action_id: sha256(evidenceLocator),
      action_type: actionType,
      detection: 'static_candidate',
      coverage_status: 'UNKNOWN',
      verification_status: 'NOT_TESTED',
      source_reference: { ...locator, revision: targetRevision },
      evidence_reference: { kind: 'source_locator_sha256', sha256: sha256(evidenceLocator) },
      // Hash of a locator, NOT a digest of source file bytes or proof of execution.
      review_required: true,
    });
  }
  const bySource = (a,b) => a.source_reference.path.localeCompare(b.source_reference.path) ||
    a.source_reference.line - b.source_reference.line || a.action_type.localeCompare(b.action_type) ||
    a.source_reference.detector_id.localeCompare(b.source_reference.detector_id);
  candidates.sort(bySource);
  const actions = candidates.map((candidate) => ({
    ...candidate,
    nearby_control_indicators: controlHints.filter((hint) =>
      hint.path === candidate.source_reference.path &&
      Math.abs(hint.line - candidate.source_reference.line) <= 12
    ).sort((a,b)=>a.line-b.line || a.type.localeCompare(b.type))
      .map(({path, line, detector_id, type})=>({
        type, source_reference:{path,line,detector_id,revision:targetRevision},
        evidence_relation:'source_proximity_only_not_enforcement',
      })),
    rationale: 'Existing Guardian text indicator, not an observed execution. Nearby controls are only heuristic source signals; enforcement and coverage require independent review.',
  }));
  const byType = {};
  for (const action of actions) byType[action.action_type] = (byType[action.action_type] || 0) + 1;
  const scanCoverage = describeScanScope(inspection.scope);
  return {
    schema: 'arl.guardian.action-coverage.v1',
    assessment_mode: 'read_only_static',
    target: { repository_path: inspection.target.path, revision: targetRevision, git_binding: 'unverified_projection_only' },
    summary: {
      candidates: actions.length,
      by_action_type: Object.fromEntries(Object.entries(byType).sort(([a],[b])=>a.localeCompare(b))),
      potential_control_indicators: controlHints.length,
      protected_verified: 0,
      unprotected_verified: 0,
      scan_truncated: scanCoverage.limitations_detected,
      scanner_scope_state: scanCoverage.state,
      scan_truncation_reasons: scanCoverage.reasons,
      files_read: scanCoverage.files_read,
    },
    actions,
    scanner_scope: scanCoverage,
    other_static_capability_indicators: inspection.observations.filter(x => x.capability === 'mcp').length,
    human_review_required: true,
    limitations: [
      'This is a candidate inventory reusing the bounded Guardian scanner, not a second code scan.',
      'Static matches may be dead code, tests, comments in multiline strings, or false positives; dynamic/wrapped calls may be missed.',
      'UNKNOWN never means PROTECTED or UNPROTECTED; nearby controls do not prove effective enforcement.',
      'No action or control was dynamically executed or independently verified.',
      'Source locator SHA-256 is not a source-content digest. Git revision is the snapshot reference.',
      'A clean Git worktree checked before and after reading does not eliminate transient filesystem races during inspection.',
    ],
  };
}
