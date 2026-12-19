import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {freezeLocalRepository} from '../src/agent/tools/freeze-local-repository.mjs';

function git(root,args){
  const r=spawnSync('git',['-C',root,...args],{encoding:'utf8',timeout:15000});
  assert.equal(r.status,0,r.stderr);
  return r.stdout.trim();
}

test('canonical Git freeze disables configured fsmonitor and avoids optional writes',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'arl-freeze-safety-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  git(root,['init','-q']);
  fs.writeFileSync(path.join(root,'a.txt'),'synthetic');
  git(root,['add','a.txt']);
  git(root,['-c','commit.gpgsign=false','-c','user.email=fixture@example.invalid',
    '-c','user.name=Fixture','commit','-qm','init']);
  const marker=path.join(root,'marker.out');
  const hook=path.join(root,'hook.sh');
  fs.writeFileSync(hook,'#!/bin/sh\nprintf invoked > '+JSON.stringify(marker)+'\n',{mode:0o755});
  git(root,['config','core.fsmonitor',hook]);
  const snap=await freezeLocalRepository(root);
  assert.equal(snap.dirty,true); // Untracked hook file makes repository intentionally dirty.
  assert.equal(fs.existsSync(marker),false);
  assert.ok(/^[a-f0-9]{40}$/.test(snap.revision));
});
