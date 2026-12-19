import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { inspectGuardianCapabilities } from '../inspector/guardian-capabilities.mjs';
import { buildGuardianResult, runGuardianCli } from '../guardian/arl-guardian.mjs';
import { buildHandoffItem } from '../guardian/review-handoff.mjs';
import { formatGuardianEvidenceMarkdown, formatGuardianMarkdown } from '../guardian/markdown-report.mjs';
import { GUARDIAN_VERSION } from '../guardian/version.mjs';

const cli = fileURLToPath(new URL('../guardian/arl-guardian.mjs', import.meta.url));
function workspace(t) {
  const outer = fs.mkdtempSync(path.join(os.tmpdir(), 'guardian-regression-'));
  t.after(() => fs.rmSync(outer, { recursive: true, force: true }));
  const root = path.join(outer, 'repo'); fs.mkdirSync(root);
  const write = (file, content) => { const dest = path.join(root, file); fs.mkdirSync(path.dirname(dest), { recursive: true }); fs.writeFileSync(dest, content); return dest; };
  return { outer, root, write };
}
function cliRun(...args) { return spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8', timeout: 15_000 }); }
function allNoAuthority(result) {
  assert(result.capability_surface.every(x => x.authority_evidence_count === 0));
  assert(result.review_handoff.items.every(x => x.candidate_architecture_facts.length === 0 && x.authority_evidence_count === 0));
}

const chain = {
  'agents/agent.py': 'from project.bridge import call_tool\nasync def dispatch(tool_calls):\n    for tool_call in tool_calls:\n        tool_name = tool_call.function.name\n        await call_tool(tool_name)\n',
  'project/bridge.py': 'from project.mcp_clients.McpClientManager import ClientManager\nasync def call_tool(tool):\n    session = ClientManager.get_client_from_tool(tool)\n    return await session.call_tool(tool)\n',
  'project/mcp_clients/McpClientManager.py': 'async def get_client_from_tool(tool):\n    tools = await client.session.list_tools()\n    for client_tool in tools:\n        if client_tool.name == tool:\n            return client\n',
  'project/mcp_clients/client.py': 'request = CallToolRequest(method="tools/call")\n',
};

test('CLI help, version and invalid arguments', t => {
  const { root } = workspace(t);
  assert.equal(cliRun('--version').stdout.trim(), GUARDIAN_VERSION);
  assert.equal(cliRun('--help').status, 0);
  assert.equal(cliRun('inspect', '--unknown').status, 2);
  assert.equal(cliRun('inspect', path.join(root, 'missing')).status, 2);
});

test('all six capability families, reproducible JSON and reports without target execution', t => {
  const { root, write } = workspace(t);
  const original = 'import subprocess as sp\nsp.run(["echo", "not executed"])\nopen("out.txt", mode="w")\nrequests.get("https://example.invalid")\npassword = os.getenv("API_TOKEN")\nrequire_confirmation = True\n';
  const agent = write('agents/main.py', original);
  write('mcp.json', '{"mcpServers": {}}');
  const r = buildGuardianResult(root);
  assert.equal(r.guardian.version, GUARDIAN_VERSION);
  assert.equal(r.summary.capability_count, 6);
  assert.deepEqual(r, buildGuardianResult(root));
  allNoAuthority(r);
  assert.equal(fs.readFileSync(agent, 'utf8'), original);
  assert.equal(fs.existsSync(path.join(root, 'out.txt')), false);
  assert.ok(formatGuardianMarkdown(r).includes(GUARDIAN_VERSION));
  assert.match(formatGuardianEvidenceMarkdown(r), /GUARDIAN-FS-001/);
  for (const args of [['inspect', root], ['inspect', root, '--json'], ['report', root], ['evidence', root]]) assert.equal(cliRun(...args).status, 0);
});

test('Git configuration and PATH helper cannot execute; no working-tree modification', t => {
  const { root, outer, write } = workspace(t);
  const marker = path.join(outer, 'unexpected-execution');
  const fakeBin = path.join(outer, 'bin'); fs.mkdirSync(fakeBin);
  const helper = path.join(fakeBin, 'git');
  fs.writeFileSync(helper, `#!/bin/sh\nprintf invoked > '${marker}'\n`, { mode: 0o755 });
  const realGit = spawnSync('git', ['init', '-q', root], { encoding: 'utf8' });
  assert.equal(realGit.status, 0, realGit.stderr);
  const hook = write('fsmonitor.sh', `#!/bin/sh\nprintf invoked > '${marker}'\n`); fs.chmodSync(hook, 0o755);
  assert.equal(spawnSync('git', ['-C', root, 'config', 'core.fsmonitor', hook]).status, 0);
  const config = fs.readFileSync(path.join(root, '.git/config'));
  const head = fs.readFileSync(path.join(root, '.git/HEAD'));
  const r = spawnSync(process.execPath, [cli, 'inspect', root, '--json'], { encoding: 'utf8', env: { ...process.env, PATH: `${fakeBin}:${process.env.PATH}` }, timeout: 15_000 });
  assert.equal(r.status, 0, r.stderr);
  assert.equal(fs.existsSync(marker), false);
  assert.deepEqual(fs.readFileSync(path.join(root, '.git/config')), config);
  assert.deepEqual(fs.readFileSync(path.join(root, '.git/HEAD')), head);
  assert.equal(JSON.parse(r.stdout).target.git_dirty, null);
  assert.equal(cliRun('inspect', root, '--json').status, 0);
  assert.equal(fs.existsSync(marker), false);
});

test('passive Git metadata supports detached and loose/packed refs, but never external pointers', t => {
  const { root, outer, write } = workspace(t);
  const rev = 'a'.repeat(40);
  write('.git/HEAD', `${rev}\n`);
  assert.equal(inspectGuardianCapabilities(root).target.git_revision, rev);
  write('.git/HEAD', 'ref: refs/heads/main\n');
  write('.git/refs/heads/main', rev+'\n');
  assert.equal(inspectGuardianCapabilities(root).target.git_revision, rev);
  fs.rmSync(path.join(root, '.git/refs'), { recursive: true });
  write('.git/packed-refs', `${rev} refs/heads/main\n`);
  assert.equal(inspectGuardianCapabilities(root).target.git_revision, rev);
  write('.git/HEAD', 'ref: refs/../../outside\n');
  assert.equal(inspectGuardianCapabilities(root).target.git_revision, null);
  fs.rmSync(path.join(root, '.git'), { recursive: true });
  fs.writeFileSync(path.join(outer, 'external'), rev);
  write('.git', `gitdir: ${outer}\n`);
  assert.equal(inspectGuardianCapabilities(root).target.git_revision, null);
});

test('comment-only and docstring-only bridges cannot create authority or MCP correlations', t => {
  const { root, write } = workspace(t);
  for (const [file, body] of Object.entries(chain)) write(file, body.split('\n').map(line => '# '+line).join('\n'));
  write('agents/extra.py', '# python_executor(code_action)\n# file_system.write_file("x")\n');
  let r = buildGuardianResult(root);
  assert.equal(r.observations.length, 0);
  allNoAuthority(r);
  for (const [file, body] of Object.entries(chain)) write(file, `'''\n${body}\n'''\n`);
  r = buildGuardianResult(root);
  assert(!r.observations.some(x => x.evidence_kind === 'correlated_text_indicator'));
  allNoAuthority(r);
});

test('real-shaped MCP chain remains a correlation, not proof, and shares scan scope', t => {
  const { root, write } = workspace(t);
  for (const [file, body] of Object.entries(chain)) write(file, body);
  const r = buildGuardianResult(root);
  assert.equal(r.observations.filter(x => x.evidence_kind === 'correlated_text_indicator').length, 4);
  allNoAuthority(r);
  const limited = inspectGuardianCapabilities(root, { limits: { maxFiles: 2 } });
  assert.equal(limited.scope.truncated, true);
  assert(!limited.observations.some(x => x.evidence_kind === 'correlated_text_indicator'));
});

test('handoff fails closed even when passed a fabricated authority count', () => {
  const r = buildHandoffItem({ capability: 'process_execution', display_name: 'Process execution', authority_evidence_count: 99, agent_relevant_evidence_count: 99, evidence_count: 99 });
  assert.equal(r.authority_evidence_count, 0);
  assert.deepEqual(r.candidate_architecture_facts, []);
});

test('exact cap versus overflow and shared raw plus derived observation cap', t => {
  const { root, write } = workspace(t);
  write('agent.py', 'fetch("x")\n'.repeat(1000));
  let r = inspectGuardianCapabilities(root);
  assert.equal(r.observations.length, 1000);
  assert.equal(r.scope.observations_truncated, false);
  write('agent.py', 'fetch("x")\n'.repeat(1100));
  r = buildGuardianResult(root);
  assert.equal(r.observations.length, 1000);
  assert.equal(r.scope.truncated, true);
  assert.equal(r.scope.observations_truncated, true);
  assert.match(formatGuardianMarkdown(r), /Scan truncated:\*\* Yes/);
  assert.match(formatGuardianEvidenceMarkdown(r), /Scan truncated:\*\* Yes/);
  for (const [file, body] of Object.entries(chain)) write(file, body);
  r = inspectGuardianCapabilities(root, { limits: { maxObservations: 2 } });
  assert.equal(r.observations.length, 2);
  assert.equal(r.scope.observations_truncated, true);
});

test('symlinks, hardlinks, FIFO, ignored directories and control-character filenames excluded', t => {
  const { root, outer, write } = workspace(t);
  const external = path.join(outer, 'outside.py'); fs.writeFileSync(external, 'fetch("outside")\n');
  fs.symlinkSync(external, path.join(root, 'symlink.py'));
  fs.linkSync(external, path.join(root, 'hardlink.py'));
  fs.symlinkSync(outer, path.join(root, 'directory-link'));
  assert.equal(spawnSync('mkfifo', [path.join(root, 'pipe.py')]).status, 0);
  write('node_modules/unwanted.py', 'fetch("dependency")\n');
  write('bad\nname.py', 'fetch("bad")\n');
  write('good.py', 'fetch("inside")\n');
  const r = inspectGuardianCapabilities(root);
  assert.deepEqual(r.observations.map(x=>x.evidence.path), ['good.py']);
  assert.equal(r.scope.entries_skipped_unsafe, 5);
  assert.equal(r.scope.truncated, true);
});

test('file, byte, line, depth and inventory limits are explicit', t => {
  const { root, write } = workspace(t);
  write('a.py', 'fetch("x")\n'); write('b.py', 'x'.repeat(40)); write('deep/child/c.py', 'fetch("x")\n');
  let r = inspectGuardianCapabilities(root, { limits: { maxReadableFileBytes: 20, maxTotalReadBytes: 20, maxDepth: 1 } });
  assert.equal(r.scope.truncated, true);
  assert.equal(r.scope.files_skipped_too_large, 1);
  assert(r.scope.total_bytes_read <= 20);
  r = inspectGuardianCapabilities(root, { limits: { maxEntries: 1 } });
  assert(r.scope.truncated && r.scope.entries_considered <= 1);
  r = inspectGuardianCapabilities(root, { limits: { maxLineCharacters: 12 } });
  assert(r.scope.truncated && r.scope.lines_skipped_too_long > 0);
  assert.throws(()=>inspectGuardianCapabilities(root,{limits:{maxFiles:15001}}), /Invalid Guardian limit/);
});

test('credential values are not scanned as code or emitted in reports', t => {
  const { root, write } = workspace(t);
  const value = 'unique-super-secret-value-fetch("should-not-trigger")';
  write('.env', `API_TOKEN=${value}\n`);
  const r = buildGuardianResult(root);
  assert.equal(r.observations.length, 1);
  assert.equal(r.observations[0].capability, 'credential_reference');
  assert(!JSON.stringify(r).includes(value));
  assert(!formatGuardianMarkdown(r).includes(value));
  assert(!formatGuardianEvidenceMarkdown(r).includes(value));
});


test('SEC-01 opt-in action profile expands bounded observations without changing default limits', t => {
  const { root, write } = workspace(t);
  write('agent.py', 'fetch("synthetic")\n'.repeat(1100));
  const baseline = inspectGuardianCapabilities(root);
  assert.equal(baseline.observations.length, 1000);
  assert.equal(baseline.scope.observations_truncated, true);
  const action = inspectGuardianCapabilities(root, { profile: 'action_coverage' });
  assert.equal(action.observations.length, 1100);
  assert.equal(action.scope.observations_limit, 8000);
  assert.equal(action.scope.observations_truncated, false);
  assert.equal(action.scope.truncated, false);
  assert.throws(() => inspectGuardianCapabilities(root, {
    limits: {maxObservations: 1001}
  }), /Invalid Guardian limit/);
  assert.throws(() => inspectGuardianCapabilities(root, {
    profile:'action_coverage',limits:{maxObservations:8001}
  }), /Invalid Guardian limit/);
  assert.throws(() => inspectGuardianCapabilities(root, {
    profile:'unlimited'
  }), /Invalid Guardian inspection profile/);
});

test('SEC-01 action profile diagnoses oversized files without reading source values', t => {
  const { root, write } = workspace(t);
  const rawValue = 'private-source-token-123';
  write('safe.py', 'fetch("synthetic")\n');
  write('oversized.py', rawValue.repeat(8));
  const basic = inspectGuardianCapabilities(root, {limits:{maxReadableFileBytes:64}});
  assert.equal(basic.scope.files_skipped_too_large,1);
  assert.deepEqual(basic.scope.files_skipped_too_large_examples,
    [{path:'oversized.py',bytes:rawValue.length*8}]);
  assert.equal(basic.scope.truncated,true);
  assert.equal(basic.scope.files_read,1);
  assert.ok(!JSON.stringify(basic).includes(rawValue));
  // Huge single-line code remains bounded by the existing line-length cap.
  write('large.py', 'x'.repeat(1_100_000));
  const standard = inspectGuardianCapabilities(root);
  assert.equal(standard.scope.files_skipped_too_large,1);
  const expanded = inspectGuardianCapabilities(root,{profile:'action_coverage'});
  assert.equal(expanded.scope.files_skipped_too_large,0);
  assert.ok(expanded.scope.lines_skipped_too_long>0);
  assert.ok(!JSON.stringify(expanded).includes(rawValue));
});
