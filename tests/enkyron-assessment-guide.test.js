import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';

test('guided assessment state regression and Python syntax',t=>{
  const result=spawnSync('python3',['-B','tests/enkyron_assessment_guide_state_test.py'],
    {encoding:'utf8',env:{...process.env,PYTHONPATH:process.cwd()}});
  if(result.error?.code==='ENOENT')return t.skip('Python unavailable');
  assert.equal(result.status,0,result.stderr);
  const syntax=spawnSync('python3',['-B','-c',
    "import ast, pathlib; [ast.parse(pathlib.Path(p).read_text()) for p in ['desktop/enkyron.py','desktop/enkyron_assessment_guide.py','desktop/enkyron_assessment_guide_state.py','desktop/enkyron_scope_review.py','tests/qt_enkyron_scope_review_smoke.py']]"],
    {encoding:'utf8'});
  assert.equal(syntax.status,0,syntax.stderr);
});
