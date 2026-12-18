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

test('opening a clipped conversation returns local text only and preserves the preview', async()=>{
  const {prepareMailReader}=await import('../desktop/enkyron-mail-archive.mjs');
  const preview={id:input.message_id,html_preview_truncated:true,archive_state:'body_captured'};
  const page={...input,items:[preview]};
  let reads=0;
  const db={async query(sql,args){
    if(sql.includes('to_regclass'))return {rows:[{full:true,attachments:true}]};
    reads++;
    assert.deepEqual(args,['local:operator','support',input.thread_id,input.message_id]);
    return {rows:[{html:source,archive_state:'body_captured'}]};
  }};
  const result=await prepareMailReader(db,'operator',page);
  assert.match(result.items[0].reader_text,/Fin du message ✓/);
  assert.doesNotMatch(JSON.stringify(result),/example.invalid|hidden code|hidden CSS/);
  assert.equal(preview.reader_text,undefined);
  await prepareMailReader(db,'operator',{...page,items:[{...preview,html_preview_truncated:false}]});
  await prepareMailReader(db,'operator',{...page,mailbox:'all'});
  assert.equal(reads,1);
  assert.deepEqual(await prepareMailReader({async query(){throw Error('offline')}},'operator',page),page);
});

test('late formatting survives and image references require consent',async()=>{
  const {prepareMailReader}=await import('../desktop/enkyron-mail-archive.mjs');
  const page={...input,items:[{id:input.message_id,html_preview_truncated:true,
    archive_state:'body_captured'}]};
  const html='<style>'+' '.repeat(23000)+'</style><h2>News</h2>'+
    '<img src="https://images.example.org/news" onerror="bad()">'+
    '<img src="file:///tmp/private"><script>outside()</script><strong>End</strong>';
  const pool={query:async sql=>({rows:[sql.includes('to_regclass')?
    {full:true,attachments:true}:{html,archive_state:'body_captured'}]})};
  const normal=(await prepareMailReader(pool,'operator',page)).items[0];
  assert.equal(normal.reader_images,true);
  assert.match(normal.reader_markup,/<strong>End<\/strong>/);
  assert.doesNotMatch(JSON.stringify(normal),/images.example|bad\(|outside\(|file:/);
  const allowed=(await prepareMailReader(pool,'operator',page,true)).items[0];
  assert.match(allowed.reader_markup,/img src="https:\/\/images.example.org\/news"/);
  assert.doesNotMatch(allowed.reader_markup,/onerror|bad\(|outside\(|file:/);
});
