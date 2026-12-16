import test from 'node:test';
import assert from 'node:assert/strict';
import {readArchivedFullText} from '../desktop/enkyron-mail-archive.mjs';
const input={mailbox:'support',thread_id:'00000000-0000-0000-0000-000000000001',
  message_id:'00000000-0000-0000-0000-000000000002'};
const source='<style>hidden CSS</style><script>hidden code</script>'+
  '<img src="https://example.invalid/remote">'+
  '<p>Bonjour &amp; merci</p>'+' '.repeat(21000)+'<p>Fin du message ✓</p>';
function read(row){
  return readArchivedFullText({async query(sql,args){
    if(sql.includes('to_regclass'))return {rows:[{full:true,attachments:true}]};
    assert.deepEqual(args,['local:operator','support',input.thread_id,input.message_id]);
    assert.match(sql,/a.thread_id=m.thread_id/);
    return {rows:[row]};
  }},'operator',input);
}
test('long HTML-only mail is readable beyond preview, without remote resources',async()=>{
  const result=await read({text:null,html:source,archive_state:'body_captured'});
  assert.equal(result.available,true);
  assert.match(result.text,/Bonjour & merci/);
  assert.match(result.text,/Fin du message ✓/);
  assert.doesNotMatch(JSON.stringify(result),/example.invalid|hidden CSS|hidden code|<img/);
});
test('do not hide long HTML behind a short text alternative',async()=>{
  const result=await read({text:'HTML required',html:source,archive_state:'body_captured'});
  assert.match(result.text,/Fin du message/);
});
test('keep plain text and do not expose incomplete or empty HTML',async()=>{
  assert.equal((await read({text:'plain',archive_state:'body_captured'})).text,'plain');
  assert.equal((await read({text:null,html:source,archive_state:'incomplete'})).available,false);
  assert.equal((await read({text:null,html:'<img src="remote">',archive_state:'body_captured'})).available,false);
});
