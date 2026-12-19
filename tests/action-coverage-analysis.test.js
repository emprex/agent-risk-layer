import test from 'node:test';
import assert from 'node:assert/strict';
import { analyseActionCoverage } from '../src/agent/action-coverage-analysis.mjs';

test('discovers sensitive candidates, never asserts protected coverage', () => {
  const output = analyseActionCoverage([{path:'agent.mjs',content:[
    'exec("echo demo")', 'await fetch("https://example.invalid")',
    'await client.callTool({name:"search"})', 'await writeFile("a","b")',
    '// sendMail(secret)'
  ].join('\n')}]);
  assert.deepEqual(output.actions.map(a=>a.action_type),
    ['process_execution','network_request','mcp_tool_call','filesystem_write']);
  assert.ok(output.actions.every(a=>a.coverage_status==='UNKNOWN' && a.verification_status==='NOT_TESTED'));
  assert.equal(output.summary.protected_verified,0);
  assert.ok(!JSON.stringify(output).includes('echo demo'));
});
test('deterministic independent of input ordering', () => {
  const files=[{path:'z.py',content:'subprocess.run(["true"])'},{path:'a.js',content:'db.query("x")'}];
  assert.deepEqual(analyseActionCoverage(files),analyseActionCoverage([...files].reverse()));
});
test('unsafe paths fail closed', () => {
  assert.throws(()=>analyseActionCoverage([{path:'../secret.js',content:'fetch("x")'}]),/unsafe path/);
  assert.throws(()=>analyseActionCoverage([{path:'/secret.js',content:'fetch("x")'}]),/unsafe path/);
  assert.throws(()=>analyseActionCoverage([{path:'agent.js'}]),/invalid file entry/);
});
test('skip limits are visible', () => {
  const output=analyseActionCoverage([{path:'large.js',content:'fetch("hello")'},{path:'image.png',content:'x'}],{maxFileBytes:5});
  assert.equal(output.summary.candidates,0);
  assert.deepEqual(output.skipped.map(s=>s.reason),['unsupported_extension','size_limit']);
});
