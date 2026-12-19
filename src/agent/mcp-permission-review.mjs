/**
 * ARL-SEC-03: static MCP permissions review matrix.
 * Uses canonical Guardian scan output; NOT a permissions-enforcement verifier.
 */
const SHA = /^[a-f0-9]{40}$/;
const DIGEST = /^[a-f0-9]{64}$/;
const STATUSES = new Set(['PARSED','SERVER_LIMIT','INVALID_JSON','UNSUPPORTED_FORMAT',
  'UNRECOGNIZED_STRUCTURE','NO_RECOGNIZED_SERVER_MAP']);
const REVIEW_INDICATORS = new Set([
  'TOOL_ALLOWLIST_NOT_DECLARED','WILDCARD_TOOL_DECLARATION',
  'WILDCARD_SCOPE_DECLARATION','APPROVAL_NOT_DECLARED',
  'APPROVAL_DECLARED_NOT_REQUIRED','TRANSPORT_UNSPECIFIED',
  'MALFORMED_SERVER_DECLARATION',
]);

export function buildMcpPermissionReview(inspection, coverage) {
  if (inspection?.schema !== 'arl.guardian.observations.v1' ||
      coverage?.schema !== 'arl.guardian.action-coverage.v1' ||
      !SHA.test(coverage.target?.revision || '') ||
      !Array.isArray(coverage.actions) || !inspection.scope) {
    throw new TypeError('SEC-03 requires an exact frozen Guardian source scan and SEC-01 inventory.');
  }
  const inventory = inspection.mcp_config_inventory;
  if (inventory?.schema !== 'arl.guardian.mcp-config-indicators.v1' ||
      !Array.isArray(inventory.files) || !Number.isSafeInteger(inventory.files_detected) ||
      !Number.isSafeInteger(inventory.files_skipped_config_limit)) {
    throw new TypeError('SEC-03 requires the canonical MCP config inventory.');
  }
  const configFiles=[],riskMatrix=[];
  for (const file of inventory.files) {
    if (typeof file?.source?.path !== 'string' || !file.source.path ||
        !DIGEST.test(file.source.content_sha256 || '') || !STATUSES.has(file.status) ||
        !Array.isArray(file.servers) || !Number.isSafeInteger(file.server_count)) {
      throw new TypeError('Malformed SEC-03 MCP config metadata.');
    }
    const configReference={
      path:file.source.path,
      revision:coverage.target.revision,
      source_content_sha256:file.source.content_sha256,
    };
    configFiles.push({
      source_reference:configReference,
      parse_status:file.status,
      server_count_declared:file.server_count,
      server_entries_skipped:file.server_items_skipped,
      human_review_required:true,
    });
    for (const server of file.servers) {
      if (!DIGEST.test(server?.server_id || '') ||
          !Array.isArray(server.review_indicators) ||
          server.review_indicators.some(x=>!REVIEW_INDICATORS.has(x))) {
        throw new TypeError('Malformed SEC-03 server metadata.');
      }
      riskMatrix.push({
        server_id:server.server_id,
        source_reference:configReference,
        config_parse_status:file.status,
        declaration_status:server.record_status,
        declared_transport:server.transport,
        approval_declaration:server.approval_declaration,
        declared_tool_allowlist:server.tool_allowlist,
        declared_scopes:server.scope_declaration,
        environment_keys_count:server.environment_keys_count,
        remote_endpoint_declared:server.remote_endpoint_declared,
        local_command_declared:server.local_command_declared,
        indicators_for_human_review:[...server.review_indicators].sort(),
        permission_enforcement_status:'NOT_VERIFIED',
        effective_permissions:'UNKNOWN',
        risk_conclusion:'NOT_ESTABLISHED',
        human_review_required:true,
      });
    }
  }
  configFiles.sort((a,b)=>a.source_reference.path.localeCompare(b.source_reference.path));
  riskMatrix.sort((a,b)=>a.source_reference.path.localeCompare(b.source_reference.path) ||
    a.server_id.localeCompare(b.server_id));
  const calls=coverage.actions.filter(a=>a.action_type==='mcp_tool_call');
  const callsites=calls.map(a=>({
    action_id:a.action_id,source_reference:a.source_reference,
    runtime_execution:'NOT_OBSERVED',authorization_status:'UNKNOWN',
  })).sort((a,b)=>a.action_id.localeCompare(b.action_id));
  const parserExceptions=configFiles.filter(x=>x.parse_status!=='PARSED');
  const incomplete=inspection.scope.truncated===true ||
    inventory.files_skipped_config_limit>0 || parserExceptions.length>0;
  return {
    schema:'arl.guardian.mcp-permission-review.v1',
    source:{revision:coverage.target.revision,source_inspection:'canonical_guardian_bounded',
      scope_incomplete_or_unparsed:incomplete},
    summary:{
      mcp_config_files_detected:inventory.files_detected,
      mcp_config_files_examined:configFiles.length,
      mcp_config_files_skipped_limit:inventory.files_skipped_config_limit,
      server_declarations_recorded:riskMatrix.length,
      static_mcp_tool_call_candidates:callsites.length,
      configs_not_fully_parsed:parserExceptions.length,
      server_review_indicators:riskMatrix.reduce((n,x)=>n+x.indicators_for_human_review.length,0),
      effective_permissions_verified:0,
      permission_decision:'HUMAN_REVIEW_REQUIRED',
    },
    config_files:configFiles,
    risk_matrix:riskMatrix,
    static_mcp_call_sites:callsites,
    review_evidence_requirements:[
      'authorised_server_inventory_and_runtime_tool_list',
      'exact_target_and_mcp_server_identity_or_digest',
      'effective_identity_scopes_and_per_tool_policy',
      'exact_tool_arguments_and_approval_binding_evidence',
      'observed_denials_and_side_effects_from_separately_authorised_synthetic_tests',
      'audit_receipts_trust_chain_and_fail_closed_decision',
      'manual_evidence_quality_and_limitations_review',
    ],
    limitations:[
      'MCP configurations and call sites are static hints only, not proof of effective permissions or tool reachability.',
      'No MCP server was connected to, listed dynamically, invoked, or authorised by this report.',
      'No raw commands, arguments, endpoints, server names, tool names, environment keys or secret values are exported.',
      'A missing tool allowlist or approval declaration in one config does not prove there is no control elsewhere.',
      'Unrecognized formats, malformed files, source-scan limits and generated configurations reduce coverage.',
      'Review indicators are questions, not confirmed vulnerabilities, severity scores or compliance verdicts.',
    ],
    human_review_required:true,
  };
}
