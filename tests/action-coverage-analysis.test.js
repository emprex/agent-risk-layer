import test from 'node:test';
import assert from 'node:assert/strict';
import { buildActionCoverageAnalysis } from '../src/agent/action-coverage-analysis.mjs';

const sha = 'b'.repeat(40);
const obs = (capability,path,line,detector_id) => ({
  capability,detector_id,evidence:{path,line_start:line,line_end:line}
});
const report = (observations,truncated=false) => ({
  schema:'arl.guardian.observations.v1',target:{path:'/synthetic/agent'},
  scope:{truncated,files_read:2},observations
});

test('projects existing Guardian observations without making enforcement decisions', () => {
  const output=buildActionCoverageAnalysis(report([
    obs('process_execution','agent/main.py',2,'GUARDIAN-EXEC-001'),
    obs('approval_or_boundary_control','agent/main.py',3,'GUARDIAN-APPROVAL-001'),
    obs('mcp','mcp.json',1,'GUARDIAN-MCP-001'),
    obs('mcp_tool_call','agent/main.py',5,'GUARDIAN-MCP-CALL-001'),
    obs('financial_operation','agent/main.py',10,'GUARDIAN-FIN-001')
  ]),{targetRevision:sha});
  assert.deepEqual(output.actions.map(x=>x.action_type),
    ['process_execution','mcp_tool_call','financial_operation']);
  assert.equal(output.summary.protected_verified,0);
  assert.equal(output.summary.potential_control_indicators,1);
  assert.equal(output.other_static_capability_indicators,1);
  assert.equal(output.target.git_binding,'unverified_projection_only');
  assert.equal(output.actions[0].nearby_control_indicators[0].evidence_relation,
    'source_proximity_only_not_enforcement');
  assert.ok(output.actions.every(x=>x.coverage_status==='UNKNOWN' && x.verification_status==='NOT_TESTED'));
  assert.ok(output.actions.every(x=>x.source_reference.revision===sha));
});

test('stable metadata digest and ordering, including scan truncation', () => {
  const rows=[
    obs('email_operation','z.py',1,'GUARDIAN-MAIL-001'),
    obs('database_operation','a.js',8,'GUARDIAN-DB-001')
  ];
  const a=buildActionCoverageAnalysis(report(rows,true),{targetRevision:sha});
  const b=buildActionCoverageAnalysis(report([...rows].reverse(),true),{targetRevision:sha});
  assert.deepEqual(a,b);
  assert.equal(a.summary.scan_truncated,true);
  assert.ok(a.actions.every(x=>x.evidence_reference.kind==='source_locator_sha256'));
});

test('rejects missing revision, invalid observations and traversal', () => {
  assert.throws(()=>buildActionCoverageAnalysis(report([])),/Verified frozen/);
  assert.throws(()=>buildActionCoverageAnalysis(report([]),{targetRevision:'bad'}),/Verified frozen/);
  assert.throws(()=>buildActionCoverageAnalysis(
    report([obs('filesystem_read','../secret',1,'GUARDIAN-FS-READ-001')]),{targetRevision:sha}
  ),/Malformed Guardian/);
  assert.throws(()=>buildActionCoverageAnalysis(
    report([obs('filesystem_read','/secret',1,'GUARDIAN-FS-READ-001')]),{targetRevision:sha}
  ),/Malformed Guardian/);
});

test('empty inventory cannot be interpreted as safe or comprehensive', () => {
  const output=buildActionCoverageAnalysis(report([],true),{targetRevision:sha});
  assert.equal(output.summary.candidates,0);
  assert.equal(output.summary.scan_truncated,true);
  assert.equal(output.human_review_required,true);
  assert.match(output.limitations.join(' '),/dynamic\/wrapped calls may be missed/);
});


test('truncated real scanner scope records precise omission causes without inventing a security finding', () => {
  const input = report([obs('filesystem_read','agent/a.js',3,'GUARDIAN-FS-READ-001')],true);
  input.scope = {
    ...input.scope,
    files_considered: 852,
    entries_considered: 940,
    files_skipped_too_large: 3,
    files_skipped_limit: 4,
    files_skipped_read: 2,
    files_skipped_binary: 0,
    lines_skipped_too_long: 9,
    entries_skipped_unsafe: 6,
    observations_truncated: false,
    total_bytes_read: 12345,
    observations_limit: 1000,
  };
  const result = buildActionCoverageAnalysis(input,{targetRevision:sha});
  assert.equal(result.summary.scan_truncated,true);
  assert.equal(result.summary.scanner_scope_state,'TRUNCATED');
  assert.deepEqual(result.summary.scan_truncation_reasons,
    ['FILES_TOO_LARGE','FILE_OR_BYTE_BUDGET','FILE_READ_FAILURES','LINES_TOO_LONG','UNSAFE_ENTRIES']);
  assert.equal(result.scanner_scope.omissions.lines_skipped_too_long,9);
  assert.equal(result.scanner_scope.files_considered,852);
  assert.equal(result.scanner_scope.observations_truncated,false);
  assert.equal(result.summary.protected_verified,0);
  assert.equal(result.actions[0].coverage_status,'UNKNOWN');
});

test('inconsistent scope counters still fail closed as partial, not complete', () => {
  const input=report([],false);
  input.scope.entries_skipped_unsafe=1;
  const result=buildActionCoverageAnalysis(input,{targetRevision:sha});
  assert.equal(result.summary.scan_truncated,true);
  assert.deepEqual(result.summary.scan_truncation_reasons,['UNSAFE_ENTRIES']);
  assert.equal(result.scanner_scope.state,'TRUNCATED');
});

test('no reported omission does not imply exhaustive actions or verified control coverage',()=>{
  const input=report([],false);
  const result=buildActionCoverageAnalysis(input,{targetRevision:sha});
  assert.equal(result.summary.scanner_scope_state,'NO_REPORTED_OMISSIONS');
  assert.deepEqual(result.summary.scan_truncation_reasons,[]);
  assert.equal(result.summary.protected_verified,0);
  assert.equal(result.human_review_required,true);
});


test('oversized-file metadata is bounded and excludes unsafe/forged paths',()=>{
  const input=report([],true);
  input.scope.files_skipped_too_large=23;
  input.scope.files_skipped_too_large_examples=[
    {path:'../secret.py',bytes:9000},
    {path:'/etc/passwd',bytes:5000},
    ...Array.from({length:25},(_,i)=>({path:'src/file'+i+'.py',bytes:1200000}))
  ];
  const output=buildActionCoverageAnalysis(input,{targetRevision:sha});
  assert.equal(output.scanner_scope.oversized_file_examples.length,20);
  assert.ok(output.scanner_scope.oversized_file_examples.every(x=>x.path.startsWith('src/')));
  assert.equal(output.scanner_scope.omissions.files_skipped_too_large,23);
  assert.deepEqual(output.summary.scan_truncation_reasons,['FILES_TOO_LARGE']);
});
