import test from 'node:test';
import assert from 'node:assert/strict';
import {tmpdir,userInfo} from 'node:os';
import {mkdtempSync,rmSync,renameSync,readdirSync,statSync,unlinkSync} from 'node:fs';
import {join} from 'node:path';
import {execFileSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {copyInbox} from '../desktop/enkyron-direction-maildir.mjs';

const direction=randomUUID(), support=randomUUID(), thread=randomUUID();
const inbound=randomUUID(), outbound=randomUUID();
const config=async()=>({mailboxes:{direction,support},credentialProvider:async()=>'fixture'});
const grant={async query(sql,args){
  assert.equal(sql,'SELECT mailbox_key,role,can_read,can_send FROM enkyron_local_mail_access WHERE workspace_key=$1');
  assert.deepEqual(args,['local:'+userInfo().username]);
  return {rows:[{mailbox_key:'direction',role:'organization_owner_l5',can_read:true}]};
}};

test('no provider request or credential lookup without Direction permission', async()=>{
  const db={query:async()=>({rows:[{mailbox_key:'support',role:'organization_owner_l5',can_read:true}]})};
  await assert.rejects(copyInbox(db,'',()=>assert.fail()),/permission/);
});

test('Resend Direction GET only, paged inbox, no local message query or repeat downloads', async t=>{
  const home=mkdtempSync(join(tmpdir(),'arl-test-'));
  t.after(()=>rmSync(home,{recursive:true,force:true}));
  let downloads=0;
  const transport=async(url,options)=>{
    assert.equal(url.origin,'https://api.resend.com');
    assert.equal(options.method,'GET');
    assert.equal(options.redirect,'error');
    const base='/inboxes/'+direction+'/threads';
    if(url.pathname===base){
      assert.equal(url.searchParams.get('folders'),'inbox');
      return Response.json({data:[{id:thread}],has_more:false});
    }
    if(url.pathname===base+'/'+thread+'/emails'){
      if(!url.searchParams.has('after'))
        return Response.json({data:[{id:outbound,direction:'outbound'}],has_more:true});
      assert.equal(url.searchParams.get('after'),outbound);
      return Response.json({data:[{id:inbound,direction:'inbound',subject:'Test\r\nBcc: trap',
        received_at:'2026-12-16T08:10:00Z'}],has_more:false});
    }
    assert.equal(url.pathname,base+'/'+thread+'/emails/'+inbound);
    downloads++;
    return Response.json({id:inbound,direction:'inbound',message_id:'<example@example.org>',
      from:'Demo <demo@example.org>',to:['user@example.org'],attachments:[],
      html:'<script>hidden</script><img src="https://example.org/t"><p>Résumé</p>'});
  };
  const run=()=>copyInbox(grant,home,config,transport);
  assert.deepEqual(await run(),{eligible:1,added:1,existing:0,failed:0});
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
  assert.equal((await run()).existing,1);
  unlinkSync(moved);
  assert.equal((await run()).added,0);
  assert.equal(downloads,1);
  assert.deepEqual(readdirSync(join(root,'new')),[]);
});
