import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const bridge = readFileSync(new URL('../desktop/enkyron-bridge.mjs', import.meta.url),'utf8');
const lists = [
  ['allowed commands', /if \(!\[('tickets'.*?)\]\.includes\(command\)/],
  ['JSON input', /const payload = \[(.*?)\]\.includes\(command\)/],
  ['write access', /const readOnly = .*?!\[(.*?)\]\.includes\(command\)/],
];
for (const [action, handler] of Object.entries({
  'mail-local-flag':'flagLocalThread',
  'mail-local-folder-rename':'renameLocalMailFolder',
  'mail-local-folder-delete':'deleteEmptyLocalMailFolder',
})) {
  test(action+' reaches the local database handler with its payload',()=>{
    for (const [name, pattern] of lists) {
      const list = bridge.match(pattern)?.[1];
      assert.ok(list, 'Cannot locate '+name);
      assert.ok(list.includes("'"+action+"'"), action+' missing from '+name);
    }
    assert.ok(bridge.includes("command === '"+action+"' ? await "+handler+"(pool,os.userInfo().username,payload)"));
  });
}
