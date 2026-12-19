import test from 'node:test';
import assert from 'node:assert/strict';
import { summarizeMcpConfig } from '../packages/guardian/inspector/mcp-config-summary.mjs';
import { buildMcpPermissionReview } from '../src/agent/mcp-permission-review.mjs';

const revision='c'.repeat(40);
const secret='VERY_PRIVATE_MCP_FIXTURE_VALUE';
const text=JSON.stringify({mcpServers:{payments:{
  url:'https://user:'+secret+'@example.invalid/mcp',allowedTools:['*'],
  scopes:['*'],approvalRequired:false,env:{API_KEY:secret},
}}});
const config=summarizeMcpConfig('configs/mcp.json',text);
const inspection=files=>({
  schema:'arl.guardian.observations.v1',
  scope:{truncated:false},
  mcp_config_inventory:{
    schema:'arl.guardian.mcp-config-indicators.v1',
    files_detected:files.length,files_skipped_config_limit:0,files,
  },
});
const coverage=()=>({
  schema:'arl.guardian.action-coverage.v1',target:{revision},
  summary:{scan_truncated:false},
  actions:[{action_id:'a'.repeat(64),action_type:'mcp_tool_call',
    source_reference:{path:'agents/agent.py',line:10,revision}}],
});

test('SEC-03 produces a review matrix with source hash and no raw MCP secrets',()=>{
  const result=buildMcpPermissionReview(inspection([config]),coverage());
  assert.equal(result.summary.server_declarations_recorded,1);
  assert.equal(result.summary.static_mcp_tool_call_candidates,1);
  assert.equal(result.summary.effective_permissions_verified,0);
  assert.equal(result.risk_matrix[0].effective_permissions,'UNKNOWN');
  assert.equal(result.risk_matrix[0].permission_enforcement_status,'NOT_VERIFIED');
  assert.equal(result.risk_matrix[0].approval_declaration,'DECLARED_NOT_REQUIRED');
  assert.ok(result.risk_matrix[0].indicators_for_human_review.includes('WILDCARD_TOOL_DECLARATION'));
  assert.equal(result.risk_matrix[0].source_reference.revision,revision);
  const encoded=JSON.stringify(result);
  assert.ok(!encoded.includes(secret));
  assert.ok(!encoded.includes('payments'));
  assert.ok(!encoded.includes('https://'));
});

test('SEC-03 unrecognized configs and scan truncation create explicit incomplete scope',()=>{
  const invalid=summarizeMcpConfig('mcp.json','{invalid');
  const scan=inspection([invalid]);
  scan.scope.truncated=true;
  const result=buildMcpPermissionReview(scan,coverage());
  assert.equal(result.source.scope_incomplete_or_unparsed,true);
  assert.equal(result.summary.configs_not_fully_parsed,1);
  assert.equal(result.summary.permission_decision,'HUMAN_REVIEW_REQUIRED');
});

test('SEC-03 rejects incompatible schemas and malformed source metadata',()=>{
  assert.throws(()=>buildMcpPermissionReview({...inspection([config]),schema:'bad'},coverage()),/exact frozen/);
  assert.throws(()=>buildMcpPermissionReview(inspection([config]),{...coverage(),target:{revision:'bad'}}),/exact frozen/);
  const bad=structuredClone(config);bad.source.content_sha256='wrong';
  assert.throws(()=>buildMcpPermissionReview(inspection([bad]),coverage()),/Malformed SEC-03/);
});
