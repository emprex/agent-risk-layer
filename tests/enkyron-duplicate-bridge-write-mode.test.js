import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

const bridge=readFileSync(fileURLToPath(
  new URL('../desktop/enkyron-bridge.mjs', import.meta.url)), 'utf8');
const start=bridge.indexOf('const readOnly =');
const end=bridge.indexOf('const dbTarget =',start);
assert.ok(start>=0&&end>start,'bridge write-mode decision must remain detectable');
const mode=bridge.slice(start,end);

test('duplicate write commands must not be forced into PostgreSQL read-only sessions',()=>{
  for(const command of ['ticket-duplicate-link-save','ticket-duplicate-close']){
    assert.match(mode,new RegExp("'"+command+"'"),
      command+' must be explicitly classified as a DB write');
  }
});
test('duplicate read stays read-only; write commands remain bridge-routed',()=>{
  assert.doesNotMatch(mode,/'ticket-duplicate-links'/);
  for(const command of ['ticket-duplicate-links','ticket-duplicate-link-save',
    'ticket-duplicate-close']){
    assert.ok(bridge.includes("command === '"+command+"'") ||
      bridge.includes("command === '"+command+"' ?") ||
      bridge.includes("'"+command+"' ?"),
      command+' must be handled by the bridge');
  }
});
test('bridge explicitly chooses read-only transactions only when appropriate',()=>{
  assert.match(bridge,/default_transaction_read_only=on/);
  assert.match(bridge,/\(readOnly \|\| previewReadOnly\)/);
});
