import test from 'node:test';
import assert from 'node:assert/strict';
import {tmpdir,userInfo} from 'node:os';
import {mkdtempSync,rmSync,renameSync,readdirSync,statSync,unlinkSync} from 'node:fs';
import {join} from 'node:path';
import {execFileSync} from 'node:child_process';
import pg from 'pg';
import {copyInbox} from '../desktop/enkyron-direction-maildir.mjs';

test('Direction exports only captured inbound Inbox copies and respects local moves', {
  skip:process.env.ARL_TEST_MAILDIR!=='1'
}, async t=>{
  const home=mkdtempSync(join(tmpdir(),'arl-test-'));
  t.after(()=>rmSync(home,{recursive:true,force:true}));
  const db=new pg.Client();
  await db.connect();
  t.after(()=>db.end());
  await db.query(`
    CREATE TEMP TABLE enkyron_mail_local_threads(workspace_key text,mailbox_key text,
      thread_id uuid,folder_key text);
    CREATE TEMP TABLE enkyron_mail_full_messages(workspace_key text,mailbox_key text,
      thread_id uuid,message_id uuid,direction text,archive_state text,rfc_message_id text,
      sender text,recipients jsonb,cc jsonb,reply_to jsonb,body_text_full text,body_html_inert text);
    CREATE TEMP TABLE enkyron_mail_local_messages(workspace_key text,mailbox_key text,
      thread_id uuid,message_id uuid,subject text,created_at text);
    CREATE TEMP TABLE enkyron_mail_attachment_quarantine(workspace_key text,
      mailbox_key text,message_id uuid);`);
  for(const [box,folder,direction,state,user] of [
    [],['support'],[undefined,'spam'],[undefined,'trash'],[undefined,undefined,'outbound'],
    [undefined,undefined,undefined,'incomplete'],[undefined,undefined,undefined,undefined,'other']
  ]){
    await db.query(`WITH thread AS (
      INSERT INTO enkyron_mail_local_threads VALUES ($1,$2,gen_random_uuid(),$3) RETURNING *
    ), mail AS (
      INSERT INTO enkyron_mail_full_messages SELECT workspace_key,mailbox_key,thread_id,
        gen_random_uuid(),$4,$5,'<example@example.org>','Demo <demo@example.org>',
        '["user@example.org"]','[]','[]',NULL,
        '<script>hidden</script><img src="https://example.org/t"><p>Résumé</p>'
        FROM thread RETURNING *
    ) INSERT INTO enkyron_mail_local_messages SELECT workspace_key,mailbox_key,thread_id,
      message_id,E'Test\\r\\nBcc: trap','2026-12-16T08:10:00Z' FROM mail`,
    ['local:'+(user??userInfo().username),box??'direction',folder??'inbox',
     direction??'inbound',state??'body_captured']);
  }
  assert.deepEqual(await copyInbox(db,home),{eligible:1,added:1,existing:0,failed:0});
  const root=join(home,'ARL-Direction');
  const [file]=readdirSync(join(root,'new'));
  const path=join(root,'new',file);
  assert.equal(statSync(path).mode&0o777,0o600);
  execFileSync('python3',['-I','-c',`
import mailbox,sys
box=mailbox.Maildir(sys.argv[1],create=False)
assert len(box)==1
mail=next(iter(box))
assert mail.get_payload(decode=True).decode().strip()=='Résumé'
assert not mail['Bcc'] and mail['Message-ID']=='<example@example.org>'
assert mail['From']=='Demo <demo@example.org>' and mail['Date']
`,root]);
  const moved=join(root,'cur',file+':2,S');
  renameSync(path,moved);
  assert.equal((await copyInbox(db,home)).existing,1);
  unlinkSync(moved);
  assert.equal((await copyInbox(db,home)).added,0);
  assert.deepEqual(readdirSync(join(root,'new')),[]);
});
