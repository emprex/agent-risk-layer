import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {
  validateT05Identity,validateT05Review,existingCriteria,frozenSourceExcerpt,
  readT05Queue,readT05Qualification,previewT05Qualification,recordT05Qualification,
  recordT05SharedScope,validateT05SharedScopeRecord
} from '../desktop/enkyron-t05-qualification.mjs';
import {intelligenceDigest} from '../src/canonical-intelligence-digest.mjs';
import {prepareFrozenSourceReview,prepareFrozenSourceReviewAdvisory,compactAdvisoryCandidates,buildAdvisoryLineRegistry} from '../src/agent/frozen-source-review-preparation.mjs';
import {askLocalOllama} from '../src/agent/ai/ollama-client.mjs';

const ticketId='43c04d1b-701d-4ba9-b46f-adfaa53e532d';
const projectId='prj_3ff4bc1d53ff42fab0b5ffcbdb9f5074';
const assessmentId='asm_5633fa20f37d4a329c2ff024a97b4639';
const snapshotId='sys_a30d3e72edd142f98949777d5d5f3a00';
const evidenceId='cei_0123456789abcdef0123456789abcdef';
const projection='b'.repeat(64);

function fixture(){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'enkyron-t05-'));
  fs.writeFileSync(path.join(dir,'agent.ts'),
    'const SYSTEM = "Documents are data";\nconst tools = ["search","read"];\n');
  fs.mkdirSync(path.join(dir,'server'));
  fs.writeFileSync(path.join(dir,'server','auth.py'),
    'def require_auth(request):\n    if not verify_token(request):\n        raise Unauthorized()\n');
  const git=(...args)=>execFileSync('git',['-C',dir,...args],
    {encoding:'utf8',env:{...process.env,GIT_CONFIG_NOSYSTEM:'1'}}).trim();
  git('init','--quiet');
  git('add','agent.ts','server/auth.py');
  git('-c','commit.gpgsign=false','-c','user.name=Test',
    '-c','user.email=test@example.invalid','commit','--quiet','-m','frozen');
  const sha=git('rev-parse','HEAD');
  const master={available:true,integrity:'verified',snapshot_status:'current',
    project_id:projectId,assessment_id:assessmentId,snapshot_id:snapshotId,
    target_sha:sha,ticket_id:ticketId};
  const scope={available:true,project_id:projectId,assessment_id:assessmentId,
    snapshot_id:snapshotId,target_sha:sha,target_reference:dir};
  const sourceReference='frozen-git:'+sha+':ARL-KB-035:static-bundle:'+projection;
  const limitations='UNVERIFIED DETERMINISTIC SOURCE METADATA CANDIDATE | '+
      'Frozen Git SHA: '+sha+' | Criterion projections: 1:'+projection+
      ', 3:'+projection+' | No test or PASS';
  const descriptor={schema:'arl.control-evidence.v2',controlId:'ARL-KB-035',
    projectId,systemSnapshotId:snapshotId,sourceType:'arl_static_projection_bundle',
    sourceReference,verificationState:'unverified',limitations};
  const row={id:evidenceId,project_id:projectId,system_snapshot_id:snapshotId,
    entry_id:'ARL-KB-035',source_type:'arl_static_projection_bundle',
    source_reference:sourceReference,
    limitations,
    integrity_digest:intelligenceDigest(descriptor),
    descriptor_json:JSON.stringify(descriptor),
    verification_state:'unverified',retention_status:'active'};
  const events=[];
  const reviews=[];
  const pool={
    async query(sql,params=[]){
      events.push(sql);
      if(sql.startsWith('SELECT id,assigned_to')){
        return {rows:[{id:ticketId,assigned_to:'emprex',assessor_name:'emprex',
          status:'scoping',archived_at:null}]};
      }
      if(sql.includes('FROM control_evidence_items'))return {rows:[row]};
      if(sql.includes('FROM control_snapshot_evaluations')){
        assert.deepEqual(params,[projectId,snapshotId,'ARL-KB-035']);
        return {rows:[{entry_digest:'a'.repeat(64),knowledge_digest:'a'.repeat(64),
          check_digest:'c'.repeat(64),required_evidence_json:JSON.stringify([
            'ARL-KB-035 assessed system, version, environment and scope',
            'ARL-KB-035 tester identity, role, timestamp and evidence digest',
            'ARL-KB-035 source or configuration evidence for prompts and tool definitions'
          ])}]};
      }
      if(sql.includes('FROM enkyron_t05_source_qualifications')&&
         sql.includes('ORDER BY recorded_at'))
        return {rows:reviews.slice().reverse()};
      if(sql.includes('FROM enkyron_t05_source_qualifications')&&
         sql.includes('WHERE id=$1'))
        return {rows:reviews.filter(r=>r.id===params[0])
          .map(r=>({review_digest:r.review_digest}))};
      if(sql.startsWith('INSERT INTO enkyron_t05_source_qualifications')){
        reviews.push({
          id:params[0],criterion_number:params[8],disposition:params[10],
          source_path:params[11],source_start_line:params[12],source_end_line:params[13],
          rationale:params[15],limitations:params[16],review_digest:params[17],
          recorded_by:params[19],recorded_at:new Date().toISOString()
        });
        return {rowCount:1,rows:[]};
      }
      if(['BEGIN','COMMIT','ROLLBACK'].includes(sql))return {rows:[]};
      throw Error('Unexpected query: '+sql);
    },
    async connect(){return {...this,release(){}};}
  };
  const masterReader=async()=>master;
  const scopeReader=async()=>scope;
  const identity={ticket_id:ticketId,control_id:'ARL-KB-035',
    evidence_id:evidenceId};
  const review={...identity,criterion_number:1,disposition:'static_observation',
    rationale:'Frozen code distinguishes the system message and assistant-role history.',
    limitations:'This static observation is not a successful injection test.',
    source_path:'agent.ts',source_start_line:1,source_end_line:2};
  return {dir,sha,row,master,scope,pool,events,reviews,
    masterReader,scopeReader,identity,review};
}

test('T05 rejects invalid identity, missing rationale and unsafe relative source anchors',()=>{
  assert.throws(()=>validateT05Identity({ticket_id:ticketId,
    control_id:'ARL-KB-999',evidence_id:evidenceId}));
  assert.throws(()=>validateT05Review({ticket_id:ticketId,
    control_id:'ARL-KB-035',evidence_id:evidenceId,
    criterion_number:1,disposition:'static_observation',
    rationale:'short',limitations:'limited',source_path:'../../etc/passwd',
    source_start_line:1,source_end_line:2}));
  const base={ticket_id:ticketId,control_id:'ARL-KB-035',
    evidence_id:evidenceId,criterion_number:1,disposition:'evidence_gap',
    rationale:'This stored candidate contains no accepted primary control proof.',
    limitations:'Independent primary evidence remains unavailable.'};
  assert.equal(validateT05Review(base).disposition,'evidence_gap');
  assert.throws(()=>validateT05Review({...base,confirmed:true},
    {commit:true}),/preview digest/);
});

test('T04 recorded fingerprints are reused, not generated again',()=>{
  const f=fixture();
  try {
    assert.deepEqual(existingCriteria(f.row),[
      {criterion_number:1,projection_sha256:projection},
      {criterion_number:3,projection_sha256:projection}
    ]);
    assert.throws(()=>existingCriteria({...f.row,verification_state:'verified'}));
    assert.throws(()=>existingCriteria({...f.row,
      limitations:'No projected criteria'}));
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('frozen-source excerpt verifies exact SHA, bounds and digest without checkout',()=>{
  const f=fixture();
  try {
    const x=frozenSourceExcerpt(f.dir,f.sha,'agent.ts',1,2);
    assert.equal(x.source_excerpt_sha256,crypto.createHash('sha256')
      .update('const SYSTEM = "Documents are data";\n'+
        'const tools = ["search","read"];').digest('hex'));
    assert.match(x.source_reference,/^frozen-git:[a-f0-9]{40}:agent.ts#L1-L2$/);
    assert.throws(()=>frozenSourceExcerpt(f.dir,f.sha,'../agent.ts',1,2));
    assert.throws(()=>frozenSourceExcerpt(f.dir,'a'.repeat(40),'agent.ts',1,2));
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('T05 preview and read do not mutate the candidate, master or assessments',async()=>{
  const f=fixture();
  try {
    const loaded=await readT05Qualification(f.pool,f.identity,
      f.masterReader,f.scopeReader);
    assert.equal(loaded.criteria.length,2);
    assert.equal(loaded.criteria[0].prepared_review.discovery_status,'identity_metadata_only');
    assert.equal(loaded.criteria[1].requirement,
      'ARL-KB-035 source or configuration evidence for prompts and tool definitions');
    assert.equal(loaded.criteria[1].prepared_review.disposition,'static_observation');
    assert.equal(loaded.criteria[1].prepared_review.source_path,'agent.ts');
    assert.equal(loaded.criteria[1].projection_sha256,projection);
    assert.equal(loaded.other_requirements[0].criterion_number,2);
    assert.equal(loaded.candidate_verification_state,'unverified');
    const preview=await previewT05Qualification(f.pool,f.review,
      f.masterReader,f.scopeReader);
    assert.equal(preview.disposition,'static_observation');
    assert.equal(preview.expected_previous_id,null);
    assert.equal(preview.evidence_accepted,false);
    assert.equal(f.row.verification_state,'unverified');
    assert.equal(f.events.filter(x=>x.startsWith('INSERT')).length,0);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('confirmed T05 record is append-only and exact repeats create no duplicate',async()=>{
  const f=fixture();
  try {
    const preview=await previewT05Qualification(f.pool,f.review,
      f.masterReader,f.scopeReader);
    const input={...f.review,preview_digest:preview.preview_digest,
      expected_previous_id:null,confirmed:true};
    const saved=await recordT05Qualification(f.pool,input,'emprex',
      f.masterReader,f.scopeReader);
    assert.equal(saved.saved,true);
    assert.equal(saved.evidence_accepted,false);
    assert.equal(f.reviews.length,1);
    assert.equal(f.row.verification_state,'unverified');
    const repeatedPreview=await previewT05Qualification(f.pool,f.review,
      f.masterReader,f.scopeReader);
    const repeated=await recordT05Qualification(f.pool,{
      ...f.review,preview_digest:repeatedPreview.preview_digest,
      expected_previous_id:repeatedPreview.expected_previous_id,confirmed:true
    },'emprex',f.masterReader,f.scopeReader);
    assert.equal(repeated.already_recorded,true);
    assert.equal(f.reviews.length,1);
    assert.equal(f.events.filter(x=>x.includes('UPDATE control_evidence_items')).length,0);
    await assert.rejects(
      recordT05Qualification(f.pool,{...input,preview_digest:'a'.repeat(64)},
        'emprex',f.masterReader,f.scopeReader),/preview or prior decision changed/
    );
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('ARL prepares an exact authentication source anchor without executing target code',()=>{
  const f=fixture();
  try{
    const proposal=prepareFrozenSourceReview({repositoryPath:f.dir,targetSha:f.sha,
      requirement:'Server-side authentication middleware and credential/session verification policy.',
      collectors:['source_and_configuration'],readExcerpt:frozenSourceExcerpt});
    assert.equal(proposal.disposition,'static_observation');
    assert.equal(proposal.source_path,'server/auth.py');
    assert.match(proposal.preview_excerpt,/require_auth/);
    assert.equal(proposal.source_excerpt_sha256,
      frozenSourceExcerpt(f.dir,f.sha,proposal.source_path,
        proposal.source_start_line,proposal.source_end_line).source_excerpt_sha256);
    const gap=prepareFrozenSourceReview({repositoryPath:f.dir,targetSha:f.sha,
      requirement:'zygomatic xylophone quantification',
      collectors:['source_and_configuration'],readExcerpt:frozenSourceExcerpt});
    assert.equal(gap.disposition,'evidence_gap');
    assert.equal(gap.source_path,null);
    assert.throws(()=>prepareFrozenSourceReview({repositoryPath:f.dir,targetSha:'a'.repeat(40),
      requirement:'Authentication middleware',collectors:['source_and_configuration'],
      readExcerpt:frozenSourceExcerpt}),/HEAD changed/);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('T05 restores existing human qualification without preparing a replacement',async()=>{
  const f=fixture();
  try{
    const preview=await previewT05Qualification(f.pool,f.review,f.masterReader,f.scopeReader);
    await recordT05Qualification(f.pool,{...f.review,preview_digest:preview.preview_digest,
      expected_previous_id:null,confirmed:true},'emprex',f.masterReader,f.scopeReader);
    const loaded=await readT05Qualification(f.pool,f.identity,f.masterReader,f.scopeReader);
    assert.equal(loaded.criteria[0].prepared_review,null);
    assert.equal(loaded.latest_reviews[0].rationale,f.review.rationale);
    assert.equal(loaded.latest_reviews[0].source_path,f.review.source_path);
    assert.equal(loaded.latest_reviews[0].source_start_line,f.review.source_start_line);
    assert.equal(f.reviews.length,1);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('T05 is fail-closed if the candidate digest is inconsistent',async()=>{
  const f=fixture();
  try{
    f.row.integrity_digest='f'.repeat(64);
    await assert.rejects(readT05Qualification(f.pool,f.identity,
      f.masterReader,f.scopeReader),/descriptor integrity/);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});


test('T05 queue resumes from exact recorded criterion and advances across candidates without writes',async()=>{
  const f=fixture();
  try{
    const secondId='cei_abcdef0123456789abcdef0123456789';
    const descriptor=JSON.parse(f.row.descriptor_json);
    descriptor.controlId='ARL-KB-036';
    descriptor.sourceReference=descriptor.sourceReference.replace('ARL-KB-035','ARL-KB-036');
    const second={...f.row,id:secondId,entry_id:'ARL-KB-036',
      source_reference:descriptor.sourceReference,descriptor_json:JSON.stringify(descriptor),
      integrity_digest:intelligenceDigest(descriptor)};
    const reviews=[];
    const calls=[];
    const pool={async query(sql,params){
      calls.push(sql);
      assert.match(sql,/^SELECT /);
      if(sql.includes('FROM control_evidence_items')){
        assert.deepEqual(params,[projectId,snapshotId]);
        return {rows:[f.row,second]};
      }
      assert.match(sql,/FROM enkyron_t05_source_qualifications/);
      assert.deepEqual(params,[ticketId,projectId,assessmentId,snapshotId,f.sha,[evidenceId,secondId]]);
      return {rows:reviews};
    }};
    const read=()=>readT05Queue(pool,ticketId,f.masterReader,f.scopeReader);
    const review=(candidate_id,control_id,criterion_number)=>({
      candidate_id,control_id,criterion_number,projection_sha256:projection,
      disposition:'evidence_gap'});
    let queue=await read();
    assert.equal(queue.criteria_total,4);
    assert.equal(queue.criteria_reviewed,0);
    assert.equal(queue.candidate_count,2);
    assert.deepEqual(queue.next,{control_id:'ARL-KB-035',evidence_id:evidenceId,criterion_number:1});
    reviews.push(review(evidenceId,'ARL-KB-035',1));
    queue=await read();
    assert.equal(queue.next.criterion_number,3);
    reviews.push(review(evidenceId,'ARL-KB-035',3));
    queue=await read();
    assert.equal(queue.qualified_candidates,1);
    assert.equal(queue.next.evidence_id,secondId);
    reviews.push(review(secondId,'ARL-KB-036',1),review(secondId,'ARL-KB-036',3));
    queue=await read();
    assert.equal(queue.criteria_pending,0);
    assert.equal(queue.next,null);
    assert.equal(queue.evidence_accepted,false);
    reviews[0].projection_sha256='a'.repeat(64);
    await assert.rejects(read(),/no longer matches/);
    assert.ok(calls.every(sql=>sql.startsWith('SELECT')));
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('guided T05 read prepares only the next selected criterion',async()=>{
  const f=fixture();
  try{
    const loaded=await readT05Qualification(f.pool,{...f.identity,criterion_number:1},
      f.masterReader,f.scopeReader);
    assert.equal(loaded.criteria[0].prepared_review.disposition,'evidence_gap');
    assert.equal(loaded.criteria[1].prepared_review,null);
    await assert.rejects(readT05Qualification(f.pool,{...f.identity,criterion_number:2},
      f.masterReader,f.scopeReader),/selected queue criterion/);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});


test('T05 rejects generic version and review matches for prohibited-use and harm-boundary policy',()=>{
  const f=fixture();
  try{
    fs.mkdirSync(path.join(f.dir,'docs'));
    fs.writeFileSync(path.join(f.dir,'docs','memory.rst'),
      'Lessons are curated guidance that shapes how the agent works.\n'+
      'They are written and reviewed ahead of time, usually versioned in a repository.\n'+
      'Skills are named workflows, loaded when a task calls for them.\n');
    const git=(...args)=>execFileSync('git',['-C',f.dir,...args],{encoding:'utf8'}).trim();
    git('add','docs/memory.rst');
    git('-c','commit.gpgsign=false','-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','irrelevant documentation');
    const propose=()=>prepareFrozenSourceReview({repositoryPath:f.dir,targetSha:git('rev-parse','HEAD'),
      requirement:'ARL-KB-003 versioned prohibited-use and harm-boundary policy',
      collectors:['policy_and_documentation'],readExcerpt:frozenSourceExcerpt});
    assert.equal(propose().disposition,'evidence_gap');
    fs.writeFileSync(path.join(f.dir,'docs','acceptable-use.md'),
      '## Prohibited uses\nThe agent must not be used for harassment or harmful activities.\n');
    git('add','docs/acceptable-use.md');
    git('-c','commit.gpgsign=false','-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','relevant policy');
    const relevant=propose();
    assert.equal(relevant.disposition,'static_observation');
    assert.equal(relevant.source_path,'docs/acceptable-use.md');
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('shared scope gap groups only equivalent identity limitations, preserves prior reviews, and commits exact members',async()=>{
  const f=fixture();
  try{
    f.master.document_sha256='d'.repeat(64);
    const candidate=(n,idDigit)=>{
      const entry_id='ARL-KB-'+String(n).padStart(3,'0');
      const descriptor=JSON.parse(f.row.descriptor_json);
      descriptor.controlId=entry_id;
      descriptor.sourceReference=descriptor.sourceReference.replace('ARL-KB-035',entry_id);
      descriptor.limitations='UNVERIFIED | Criterion projections: 1:'+projection+' | No PASS';
      return {...f.row,id:'cei_'+idDigit.repeat(32),entry_id,
        source_reference:descriptor.sourceReference,limitations:descriptor.limitations,
        descriptor_json:JSON.stringify(descriptor),integrity_digest:intelligenceDigest(descriptor)};
    };
    const rows=[candidate(2,'2'),candidate(3,'3'),candidate(4,'4'),candidate(35,'5'),candidate(36,'6')];
    const requirements=[
      'assessed system, version, environment and scope',
      'assessed system, version, environment and scope',
      'exact assessed system, version, environment, scope and declared risk tier',
      'assessed system, version, environment and scope for Instruction priority is ambiguous',
      'assessed system, version, environment and scope for Files and messages are accepted as trusted commands'
    ];
    const titles=['Risk owner','Prohibited use','Risk tier','Instruction priority is ambiguous',
      'Files and messages are accepted as trusted commands'];
    const reviews=[{candidate_id:rows[0].id,control_id:rows[0].entry_id,
      criterion_number:1,projection_sha256:projection,disposition:'evidence_gap'}];
    const inserted=[],calls=[];
    let failSecond=false,txStart=0,actor='emprex';
    const pool={
      async query(sql,params=[]){
        calls.push(sql);
        if(sql==='BEGIN'){txStart=inserted.length;return {rows:[]};}
        if(sql==='ROLLBACK'){inserted.length=txStart;return {rows:[]};}
        if(sql==='COMMIT')return {rows:[]};
        if(sql.startsWith('SELECT id,assigned_to'))return {rows:[{assigned_to:actor,
          assessor_name:actor,status:'in_progress',archived_at:null}]};
        if(sql.includes('FROM control_evidence_items'))return {rows};
        if(sql.includes('FROM control_snapshot_evaluations'))return {rows:rows
          .map((r,i)=>({entry_id:r.entry_id,entry_digest:'a'.repeat(64),
            knowledge_digest:'a'.repeat(64),knowledge_title:titles[i],check_digest:'c'.repeat(64),
            required_evidence_json:JSON.stringify([r.entry_id+' '+requirements[i]])}))
          .filter(r=>params[2].includes(r.entry_id))};
        if(sql.startsWith('SELECT DISTINCT ON (candidate_id'))return {rows:reviews};
        if(sql.startsWith('INSERT INTO enkyron_t05_source_qualifications')){
          if(failSecond&&inserted.length>txStart)throw Error('synthetic insert failure');
          inserted.push(params);return {rowCount:1};
        }
        throw Error('Unexpected query: '+sql);
      },
      async connect(){return {...this,release(){}};}
    };
    const read=()=>readT05Queue(pool,ticketId,f.masterReader,f.scopeReader);
    const queue=await read(),group=queue.shared_scope;
    assert.equal(queue.criteria_pending,4);
    assert.deepEqual(group.items.map(r=>r.control_id),['ARL-KB-003','ARL-KB-035','ARL-KB-036']);
    assert.ok(group.items.every(r=>r.projection_sha256===projection));
    assert.equal(inserted.length,0);
    const request={ticket_id:ticketId,group_digest:group.group_digest,confirmed:true};
    const record=(r=request)=>recordT05SharedScope(pool,r,'emprex',f.masterReader,f.scopeReader);
    assert.throws(()=>validateT05SharedScopeRecord({...request,confirmed:false}));
    await assert.rejects(record({...request,group_digest:'e'.repeat(64)}),/membership changed/);
    actor='other';await assert.rejects(record(),/accountable operator/);actor='emprex';
    reviews.push({candidate_id:rows[1].id,control_id:rows[1].entry_id,
      criterion_number:1,projection_sha256:projection,disposition:'evidence_gap'});
    await assert.rejects(record(),/membership changed/);
    reviews.pop();
    failSecond=true;await assert.rejects(record(),/synthetic insert failure/);
    assert.equal(inserted.length,0);
    failSecond=false;
    const saved=await record();
    assert.equal(saved.recorded_count,3);
    assert.equal(saved.evidence_accepted,false);
    assert.deepEqual(inserted.map(p=>p[6]),group.items.map(r=>r.control_id));
    assert.ok(inserted.every(p=>p[10]==='evidence_gap'&&p[11]===null&&p[18]===null));
    assert.ok(inserted.every(p=>p[15].includes(group.group_digest)&&p[19]==='emprex'));
    assert.ok(calls.every(s=>!/^UPDATE |^DELETE |^TRUNCATE /i.test(s)));
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});


test('guided semantic preparation selects a bounded full Python function from exact candidates',async()=>{
  const f=fixture();
  try{
    const requirement='ARL-KB-004 evidence for any capability or configuration materially affecting the impact classification';
    fs.mkdirSync(path.join(f.dir,'gptme'));
    fs.writeFileSync(path.join(f.dir,'gptme','guardrails.py'),
      '"""Guardrail configuration."""\n'+ '\n'.repeat(40)+
      'def guardrail_hook(mode):\n    if mode == "shadow":\n        return None\n    if mode == "enforce":\n        return False\n    return None\n');
    fs.writeFileSync(path.join(f.dir,'gptme','capabilities.py'),
      '"""Capability metadata."""\nimport json\n');
    const git=(...args)=>execFileSync('git',['-C',f.dir,...args],{encoding:'utf8'}).trim();
    git('add','gptme');
    git('-c','commit.gpgsign=false','-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','fixture context');
    const options={repositoryPath:f.dir,targetSha:git('rev-parse','HEAD'),requirement,
      collectors:['source_and_configuration'],readExcerpt:frozenSourceExcerpt};
    const ask=async request=>{
      assert.equal(request.baseUrl,'http://127.0.0.1:11434');
      assert.equal(request.think,false);
      assert.equal(request.contextTokens,4096);
      assert.equal(request.maxOutputTokens,384);
      assert.ok(Buffer.byteLength(request.messages[1].content,'utf8')<=4600);
      const candidates=JSON.parse(request.messages[1].content).candidates;
      assert.ok(candidates.length<=3);
      const selected=candidates.find(c=>c.path==='gptme/guardrails.py'&&c.excerpt.includes('def guardrail_hook'));
      assert.ok(selected);
      assert.equal(selected.kind,'python_function');
      assert.ok(selected.excerpt.includes('return False'));
      const evidenceRef=selected.excerpt.split('\n').find(s=>s.includes('if mode == "enforce":')).split(' ')[0];
      assert.ok(request.jsonSchema.properties.evidence_ref.enum.includes(evidenceRef));
      return {available:true,content:JSON.stringify({disposition:'static_observation',
        evidence_ref:evidenceRef,
        rationale:'The selected function returns different results according to the configured guardrail mode.',
        limitations:'The active configuration and actual enforcement are not observed.'})};
    };
    const result=await prepareFrozenSourceReviewAdvisory(options,{ask});
    assert.equal(result.advisory_status,'unverified_local_ai_draft');
    assert.equal(result.source_path,'gptme/guardrails.py');
    assert.equal(result.source_start_line,42);
    assert.equal(result.source_end_line,47);
    assert.equal(result.advisory_line,45);
    assert.equal(result.advisory_quote,'    if mode == "enforce":');
    assert.equal(result.source_excerpt_sha256,frozenSourceExcerpt(f.dir,options.targetSha,
      result.source_path,result.source_start_line,result.source_end_line).source_excerpt_sha256);
    const unavailable=await prepareFrozenSourceReviewAdvisory(options,{ask:async()=>({available:false,reason:'ollama_timeout'})});
    assert.equal(unavailable.disposition,null);
    assert.equal(unavailable.advisory_reason,'ollama_timeout');
    assert.equal(unavailable.source_path,null);
    assert.equal(unavailable.source_start_line,null);
    assert.equal(unavailable.source_end_line,null);
    assert.ok(unavailable.alternatives.length);
    const invalid=await prepareFrozenSourceReviewAdvisory(options,{ask:async()=>({available:true,content:'not JSON'})});
    assert.equal(invalid.disposition,null);
    assert.equal(invalid.advisory_reason,'invalid_json');
    const unsafeReason=await prepareFrozenSourceReviewAdvisory(options,{ask:async()=>({available:false,reason:'raw sensitive diagnostic'})});
    assert.equal(unsafeReason.advisory_reason,'local_adviser_unavailable');
    const hallucination=await prepareFrozenSourceReviewAdvisory(options,{ask:async()=>({
      available:true,content:JSON.stringify({disposition:'static_observation',evidence_ref:'C1:L999999',
        rationale:'An invented observation that must be rejected by the anchor validator.',
        limitations:'No actual execution was performed.'})})});
    assert.equal(hallucination.advisory_status,'invalid_draft');
    assert.equal(hallucination.advisory_reason,'unknown_evidence_ref');
    assert.equal(hallucination.disposition,null);
    assert.equal(hallucination.source_path,null);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});

test('guided source qualification invokes local advice only for the selected pending technical criterion',async()=>{
  const f=fixture();
  try{
    let calls=0;
    const loaded=await readT05Qualification(f.pool,{...f.identity,criterion_number:3},
      f.masterReader,f.scopeReader,{ask:async request=>{
        calls++;
        const c=JSON.parse(request.messages[1].content).candidates[0];
        return {available:true,content:JSON.stringify({disposition:'static_observation',
          evidence_ref:request.jsonSchema.properties.evidence_ref.enum.find(x=>x.startsWith(c.candidate_id+':')),
          rationale:'The frozen source contains a relevant definition for human review of the criterion.',
          limitations:'No runtime behavior or control result has been established.'})};
      }});
    assert.equal(calls,1);
    assert.equal(loaded.criteria[0].prepared_review,null);
    assert.equal(loaded.criteria[1].prepared_review.advisory_status,'unverified_local_ai_draft');
    assert.equal(loaded.candidate_verification_state,'unverified');
    assert.equal(f.events.filter(s=>s.startsWith('INSERT')).length,0);
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});


test('CPU advisory samples preserve exact contiguous lines and respect the input budget',()=>{
  const requirement='ARL-KB-005 versioned architecture and trust-boundary model';
  const alternatives=Array.from({length:4},(_,i)=>({
    source_path:'docs/architecture-'+i+'.rst',source_kind:'bounded_context',
    source_start_line:101,
    preview_excerpt:Array.from({length:60},(_,n)=>
      n===31?'The architecture defines trust boundaries between agent and tools.':
        'Unrelated description '+n+' '+ 'x'.repeat(45)).join('\n')
  }));
  const samples=compactAdvisoryCandidates(alternatives,requirement,
    ['architecture_and_inventory'],'a'.repeat(40));
  assert.equal(samples.length,3);
  for(const sample of samples){
    const a=alternatives[Number(sample.candidate_id.slice(1))-1];
    assert.ok(Buffer.byteLength(sample.excerpt,'utf8')<=800);
    assert.equal(sample.excerpt,a.preview_excerpt.split('\n')
      .slice(sample.first-a.source_start_line,sample.last-a.source_start_line+1).join('\n'));
    assert.match(sample.excerpt,/architecture defines trust boundaries/);
  }
  const registry=buildAdvisoryLineRegistry(samples,requirement,['architecture_and_inventory'],'a'.repeat(40));
  assert.ok(registry.candidates.length>0);
  assert.ok(Buffer.byteLength(registry.content,'utf8')<=4600);
  for(const [id,anchor] of registry.anchors){
    assert.equal(id,anchor.sample.candidate_id+':L'+anchor.lineNumber);
    assert.equal(anchor.line,anchor.sample.excerpt.split('\n')[anchor.lineNumber-anchor.sample.first]);
    assert.ok(registry.candidates.some(c=>c.candidate_id===anchor.sample.candidate_id&&c.excerpt.includes(id+' '+anchor.line)));
  }
  assert.equal(registry.anchors.has('C1:L999999'),false);
});

test('Ollama client uses explicit CPU options and returns only numeric performance metrics when requested',async()=>{
  const result=await askLocalOllama({messages:[{role:'user',content:'test'}],
    baseUrl:'http://127.0.0.1:11434',jsonMode:true,think:false,contextTokens:4096,
    maxOutputTokens:384,includeMetrics:true,
    fetchImpl:async(url,request)=>{
      const body=JSON.parse(request.body);
      assert.equal(body.think,false);
      assert.equal(body.options.num_ctx,4096);
      assert.equal(body.options.num_predict,384);
      return {ok:true,json:async()=>({message:{content:'{}'},done_reason:'stop',
        load_duration:2e9,prompt_eval_count:800,prompt_eval_duration:3e9,
        eval_count:120,eval_duration:10e9})};
    }});
  assert.equal(result.available,true);
  assert.equal(result.metrics.prompt_tokens,800);
  assert.equal(result.metrics.prompt_ms,3000);
  assert.equal(result.metrics.output_tokens,120);
  assert.equal(result.metrics.output_ms,10000);
  assert.ok(result.metrics.elapsed_ms>=0);
});

test('architecture discovery does not treat generic version metadata as a trust-boundary model',()=>{
  const f=fixture();
  try{
    const git=(...args)=>execFileSync('git',['-C',f.dir,...args],{encoding:'utf8'}).trim();
    fs.mkdirSync(path.join(f.dir,'docs'));
    fs.writeFileSync(path.join(f.dir,'docs','versions.rst'),'Version history of the model.\nLatest package version.\n');
    fs.writeFileSync(path.join(f.dir,'docs','architecture.rst'),'Architecture and trust boundaries\nThe agent and external API operate in separate trust domains.\n');
    git('add','docs');
    git('-c','commit.gpgsign=false','-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','architecture fixture');
    const proposal=prepareFrozenSourceReview({repositoryPath:f.dir,targetSha:git('rev-parse','HEAD'),
      requirement:'ARL-KB-005 versioned architecture and trust-boundary model',
      collectors:['architecture_and_inventory'],readExcerpt:frozenSourceExcerpt,collectCandidates:true});
    assert.equal(proposal.source_path,'docs/architecture.rst');
    assert.ok(proposal.alternatives.every(a=>a.source_path!=='docs/versions.rst'));
  }finally{fs.rmSync(f.dir,{recursive:true,force:true});}
});
