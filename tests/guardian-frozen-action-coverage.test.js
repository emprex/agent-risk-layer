import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {inspectFrozenGuardianActionCoverage} from '../src/agent/guardian-frozen-action-coverage.mjs';

const sha='c'.repeat(40), target='/synthetic/repository';
const clean={repositoryPath:target,revision:sha,dirty:false};
const report={
  schema:'arl.guardian.observations.v1',
  target:{path:target,git_revision:sha},
  scope:{truncated:false,files_read:1},
  mcp_config_inventory:{schema:'arl.guardian.mcp-config-indicators.v1',files_detected:0,
    files_skipped_config_limit:0,files:[]},
  observations:[{detector_id:'GUARDIAN-FS-READ-001',capability:'filesystem_read',
    evidence:{path:'agent.py',line_start:7}}]
};
const params={freezeRepository:async()=>clean,inspect:async()=>report};

test('frozen wrapper verifies clean unchanged revision before and after',async()=>{
  const result=await inspectFrozenGuardianActionCoverage(target,params);
  assert.equal(result.target.git_binding,'clean_git_before_and_after_guardian_scan');
  assert.equal(result.actions[0].action_type,'filesystem_read');
  assert.equal(result.summary.protected_verified,0);
});

test('frozen wrapper fails closed for dirty, changing or mismatched repositories',async()=>{
  await assert.rejects(()=>inspectFrozenGuardianActionCoverage(target,{
    ...params,freezeRepository:async()=>({...clean,dirty:true})
  }),/clean Git revision before/);
  let n=0;
  await assert.rejects(()=>inspectFrozenGuardianActionCoverage(target,{
    ...params,freezeRepository:async()=>{n++;return n===1?clean:{...clean,revision:'d'.repeat(40)};}
  }),/revision or path changed/);
  await assert.rejects(()=>inspectFrozenGuardianActionCoverage(target,{
    ...params,inspect:async()=>({...report,target:{path:'/different'}})
  }),/mismatched frozen/);
  await assert.rejects(()=>inspectFrozenGuardianActionCoverage(target,{
    ...params,inspect:async()=>({...report,target:{...report.target,git_revision:'d'.repeat(40)}})
  }),/mismatched frozen/);
});

function git(root,args) {
  const r=spawnSync('git',['-C',root,'-c','core.hooksPath=/dev/null','-c','commit.gpgsign=false',
    '-c','core.fsmonitor=false','-c','user.name=ARL Fixture','-c','user.email=fixture@example.invalid',...args],
    {encoding:'utf8',timeout:15000});
  assert.equal(r.status,0,r.stderr);
  return r.stdout.trim();
}

test('actual Guardian scanner uses one clean Git-bound source inventory without executing agent',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'arl-sec01-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  git(root,['init','-q']);
  const marker=path.join(root,'unexpected-execution');
  fs.writeFileSync(path.join(root,'agent.py'),[
    'readFile("credentials.txt")',
    'writeFile("output.txt", "hello")',
    'exec("touch unexpected-execution")',
    'fetch("https://example.invalid")',
    'client.callTool({"name":"test"})',
    'db.query("select 1")',
    'sendMail("synthetic")',
    'paymentIntents.create({"amount":10})',
    'unlinkSync("temporary.txt")',
    'requireApproval()',
  ].join('\n'));
  git(root,['add','agent.py']);
  git(root,['commit','-qm','synthetic fixture']);
  const revision=git(root,['rev-parse','HEAD']);
  const result=await inspectFrozenGuardianActionCoverage(root);
  assert.equal(result.target.revision,revision);
  assert.equal(result.target.git_binding,'clean_git_before_and_after_guardian_scan');
  assert.equal(result.summary.scan_truncated,false);
  for(const kind of ['filesystem_read','filesystem_write','process_execution','network_request',
    'mcp_tool_call','database_operation','email_operation','financial_operation','destructive_action']) {
    assert(result.actions.some(x=>x.action_type===kind), 'missing '+kind);
  }
  assert.ok(result.actions.every(x=>x.coverage_status==='UNKNOWN'));
  assert.equal(fs.existsSync(marker),false);
  assert.equal(fs.existsSync(path.join(root,'output.txt')),false);
  fs.writeFileSync(path.join(root,'new-file.py'),'# untracked makes repository dirty');
  await assert.rejects(()=>inspectFrozenGuardianActionCoverage(root),/clean Git revision before/);
});

test('CLI exports JSON from frozen scope and refuses a dirty scope', t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'arl-sec01-cli-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  git(root,['init','-q']);
  fs.writeFileSync(path.join(root,'agent.py'),'fetch("https://example.invalid")\n');
  git(root,['add','agent.py']);
  git(root,['commit','-qm','synthetic fixture']);
  const cli=fileURLToPath(new URL('../bin/arl-guardian-actions.mjs',import.meta.url));
  const ok=spawnSync(process.execPath,[cli,root],{encoding:'utf8',timeout:15000});
  assert.equal(ok.status,0,ok.stderr);
  assert.equal(JSON.parse(ok.stdout).target.git_binding,'clean_git_before_and_after_guardian_scan');
  fs.writeFileSync(path.join(root,'new.py'),'# dirty');
  const denied=spawnSync(process.execPath,[cli,root],{encoding:'utf8',timeout:15000});
  assert.equal(denied.status,2);
  assert.match(denied.stderr,/clean Git revision/);
});


test('frozen action runner opts into extended profile without weakening Git binding',async()=>{
  const calls=[];
  const result=await inspectFrozenGuardianActionCoverage(target,{
    freezeRepository:async()=>clean,
    inspect:async(path,options)=>{
      calls.push({path,options});
      return report;
    }
  });
  assert.deepEqual(calls,[{path:target,options:{profile:'action_coverage'}}]);
  assert.equal(result.target.git_binding,'clean_git_before_and_after_guardian_scan');
  assert.equal(result.actions[0].coverage_status,'UNKNOWN');
});


test('Bloc B CLI performs one frozen read-only scan with private-safe boundary and MCP matrices',t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'arl-bloc-b-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  git(root,['init','-q']);
  const secret='VERY_PRIVATE_MCP_CLI_SECRET_XYZ';
  fs.writeFileSync(path.join(root,'agent.py'),[
    'client.call_tool("test")',
    'exec("touch marker-was-executed")',
    'fetch("https://example.invalid")',
  ].join('\n'));
  fs.writeFileSync(path.join(root,'mcp.json'),JSON.stringify({mcpServers:{
    confidentialServer:{command:'/usr/bin/node',args:[secret],env:{API_KEY:secret},
      allowedTools:['*'],requireApproval:false}
  }}));
  git(root,['add','agent.py','mcp.json']);
  git(root,['commit','-qm','synthetic Bloc B fixture']);
  const cli=fileURLToPath(new URL('../bin/arl-guardian-bloc-b.mjs',import.meta.url));
  const run=spawnSync(process.execPath,[cli,root],{encoding:'utf8',timeout:20000});
  assert.equal(run.status,0,run.stderr);
  assert.ok(!run.stdout.includes(secret));
  assert.ok(!run.stdout.includes('confidentialServer'));
  assert.ok(!run.stdout.includes('/usr/bin/node'));
  const result=JSON.parse(run.stdout);
  assert.equal(result.schema,'arl.guardian.bloc-b-review.v1');
  assert.equal(result.boundary_review.summary.protections_verified,0);
  assert.equal(result.boundary_review.summary.runtime_tests_executed,0);
  assert.equal(result.mcp_permission_review.summary.server_declarations_recorded,1);
  assert.equal(result.mcp_permission_review.summary.effective_permissions_verified,0);
  assert.equal(result.mcp_permission_review.risk_matrix[0].effective_permissions,'UNKNOWN');
  assert.ok(result.boundary_review.boundaries.some(x=>x.family==='mcp'));
  assert.equal(fs.existsSync(path.join(root,'marker-was-executed')),false);
  fs.writeFileSync(path.join(root,'untracked.py'),'# no new worktree content permitted');
  const blocked=spawnSync(process.execPath,[cli,root],{encoding:'utf8',timeout:20000});
  assert.equal(blocked.status,2);
  assert.match(blocked.stderr,/clean Git revision/);
});
