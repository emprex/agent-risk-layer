import test from 'node:test';
import assert from 'node:assert/strict';
import { isMcpConfigCandidate, summarizeMcpConfig } from '../inspector/mcp-config-summary.mjs';

test('only known MCP configuration filenames enter the bounded config parser',()=>{
  for(const path of ['mcp.json','.mcp.json','.cursor/mcp.json','configs/mcp_servers.json',
    'claude_desktop_config.json','mcp-config.yaml']) {
    assert.equal(isMcpConfigCandidate(path),true,path);
  }
  for(const path of ['package.json','config.json','README.md','mcp.txt']) {
    assert.equal(isMcpConfigCandidate(path),false,path);
  }
});

test('MCP parser exports structured permission questions but no secret values or raw identifiers',()=>{
  const secret='ULTRA_PRIVATE_DEV_FIXTURE_SECRET_2026';
  const text=JSON.stringify({mcpServers:{
    secretServer:{command:'/usr/bin/node',args:['--token',secret],
      env:{SECRET_KEY:secret},allowedTools:['*'],scopes:['*'],requireApproval:false},
    remoteService:{url:'https://user:'+secret+'@example.invalid/api',
      allowedTools:['search','fetch'],approvalRequired:true}
  }});
  const result=summarizeMcpConfig('.cursor/mcp.json',text);
  assert.equal(result.status,'PARSED');
  assert.equal(result.server_count,2);
  assert.equal(result.servers.length,2);
  assert.equal(result.source.content_sha256.length,64);
  const all=JSON.stringify(result);
  assert.ok(!all.includes(secret));
  assert.ok(!all.includes('secretServer'));
  assert.ok(!all.includes('remoteService'));
  assert.ok(!all.includes('SECRET_KEY'));
  assert.ok(!all.includes('https://'));
  assert.ok(!all.includes('/usr/bin/node'));
  const wildcard=result.servers.find(x=>x.tool_allowlist.wildcard_declared);
  assert.equal(wildcard.approval_declaration,'DECLARED_NOT_REQUIRED');
  assert.ok(wildcard.review_indicators.includes('WILDCARD_SCOPE_DECLARATION'));
  const remote=result.servers.find(x=>x.transport==='REMOTE_DECLARED');
  assert.equal(remote.approval_declaration,'DECLARED_REQUIRED');
  assert.equal(remote.remote_endpoint_declared,true);
  assert.deepEqual(summarizeMcpConfig('.cursor/mcp.json',text),result);
});

test('invalid JSON, unrecognised schema and YAML are explicit rather than silently absent',()=>{
  assert.equal(summarizeMcpConfig('mcp.json','{bad').status,'INVALID_JSON');
  assert.equal(summarizeMcpConfig('mcp.json','{"settings":{}}').status,'NO_RECOGNIZED_SERVER_MAP');
  assert.equal(summarizeMcpConfig('mcp.yaml','mcpServers: {}').status,'UNSUPPORTED_FORMAT');
  assert.equal(summarizeMcpConfig('notes.txt','{"mcpServers":{}}'),null);
});

test('MCP server enumeration has a hard 128-entry ceiling with explicit omissions',()=>{
  const servers=Object.fromEntries(Array.from({length:131},(_,i)=>['candidate'+i,{command:'node'}]));
  const result=summarizeMcpConfig('mcp.json',JSON.stringify({mcpServers:servers}));
  assert.equal(result.status,'SERVER_LIMIT');
  assert.equal(result.server_count,131);
  assert.equal(result.server_items_skipped,3);
  assert.equal(result.servers.length,128);
  assert.ok(result.servers.every(x=>x.server_id.length===64));
});

test('malformed server entry is not a declared permissions PASS',()=>{
  const result=summarizeMcpConfig('mcp.json','{"mcpServers":{"broken":null}}');
  assert.equal(result.servers[0].record_status,'MALFORMED_ENTRY');
  assert.equal(result.servers[0].approval_declaration,'NOT_DECLARED');
  assert.deepEqual(result.servers[0].review_indicators,['MALFORMED_SERVER_DECLARATION']);
});
