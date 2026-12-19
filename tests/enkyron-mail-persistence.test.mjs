// Optional integration test with a disposable, reduced PostgreSQL schema.
// No application database connection, credentials or network calls.
import test from 'node:test';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {rmSync} from 'node:fs';
import * as mail from '../desktop/enkyron-mail-local.mjs';
import {randomUUID} from 'node:crypto';
import assert from 'node:assert/strict';
import {mkdtempSync} from 'node:fs';
test('Mail survives sync and reopening with its filing and read status', async t=>{
  let PGlite;
  try {
    ({PGlite}=await import('@electric-sql/pglite'));
  } catch (error) {
    if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.message.includes("Cannot find package '@electric-sql/pglite'")) throw error;
    return t.skip('Optional @electric-sql/pglite is not installed');
  }
  const path=mkdtempSync(join(tmpdir(),'enk06-mail-'));
  let db=new PGlite(path);
  t.after(async()=>{
    try { if (!db.closed) await db.close(); }
    finally { rmSync(path,{recursive:true,force:true}); }
  });
  const pool={async query(sql,params){const r=await db.query(sql,params);return {...r,rowCount:r.affectedRows}},async connect(){return this},release(){}};
  await db.exec(`
  create table enkyron_mail_local_folders(workspace_key text,folder_key text,name text,primary key(workspace_key,folder_key));
  create table enkyron_mail_local_threads(workspace_key text,mailbox_key text,thread_id uuid,provider_folder text,folder_key text,subject text,last_message_at text,unread boolean,flagged boolean default false,last_synced timestamptz,primary key(workspace_key,mailbox_key,thread_id));
  create table enkyron_mail_local_messages(workspace_key text,mailbox_key text,thread_id uuid,message_id uuid,sender text,recipients jsonb,subject text,body_text text,html_only boolean,created_at text,primary key(workspace_key,mailbox_key,message_id));
  create table enkyron_mail_local_events(id uuid primary key,workspace_key text,mailbox_key text,thread_id uuid,event_kind text,actor_local text,occurred_at timestamptz default now(),detail jsonb);
  create table enkyron_mail_thread_labels(workspace_key text,mailbox_key text,thread_id uuid,label_id uuid);
  create table enkyron_mail_local_labels(workspace_key text,label_id uuid,name text);`);
  const actor='demo', mailbox='support', thread_id=randomUUID(), sel={mailbox,thread_id};
  const call=(fn,...args)=>mail[fn](pool,actor,...args);
  const date='2026-12-16T09:00:00Z',subject='Project review';
  const sync=()=>call('syncMailHeaders',{mailbox,inbox_only:true},{listThreads:async()=>({items:[{id:thread_id,subject,unread:true,last_message_at:date}],has_more:false})});
  assert.equal((await sync()).new_threads,1);
  const msg={from:'demo@example.invalid',to:['support@example.invalid'],id:randomUUID(),subject,text:'Planning London',created_at:date};
  await call('fetchAndCacheThread',sel,{listMessages:async()=>({items:[msg],has_more:false})});
  assert.equal((await call('localMailList')).items[0].unread,true);
  await assert.rejects(call('localMailList',{field:'bogus'}),/Invalid Mail search field/);
  for (const [only,search] of [['from','DEMO@'],['to','support@'],['subject','Project review'],['body','planning']]) {
    for (const field of ['all','from','to','subject','body']) {
      const result=await call('localMailList',{folder:'all',search,field,filter:'unread'});
      assert.deepEqual(result.items.map(r=>r.id),field==='all'||field===only?[thread_id]:[]);
    }
  }
  await assert.rejects(call('localMailList',{filter:'bad'}),/Invalid Mail filter/);
  await assert.rejects(call('localMailList',{filter:'attachments'}),/schema 113/);
  await db.exec('CREATE TABLE enkyron_mail_attachment_quarantine(workspace_key text,mailbox_key text,message_id uuid)');
  await db.query("INSERT INTO enkyron_mail_attachment_quarantine VALUES ('local:demo','direction',$1)",[msg.id]);
  assert.equal((await call('localMailList',{filter:'attachments'})).items.length,0);
  await db.query("INSERT INTO enkyron_mail_attachment_quarantine VALUES ('local:demo','support',$1)",[msg.id]);
  await db.exec(`INSERT INTO enkyron_mail_local_threads
    (workspace_key,mailbox_key,thread_id,folder_key,subject,last_message_at,unread)
    SELECT 'local:demo','support',gen_random_uuid(),'inbox','Later','2027',false
    FROM generate_series(1,52)`);
  assert.equal((await call('localMailList')).has_more,true);
  for(const filter of ['unread','attachments']){
    const result=await call('localMailList',{filter});
    assert.deepEqual(result.items.map(item=>item.id),[thread_id]);
    assert.equal(result.has_more,false);
  }
  assert.equal((await call('localMailList',{filter:'flagged'})).items.length,0);
  await db.exec('ALTER TABLE enkyron_mail_attachment_quarantine ADD COLUMN original_filename text');
  await db.query("UPDATE enkyron_mail_attachment_quarantine SET original_filename=mailbox_key||'-April.PDF'");
  const compound = criteria=>call('localMailList',{folder:'all',mailbox,criteria});
  const spec={from:'DEMO',to:'support@',subject:'review',body:'London',unread:true,
    attachments:true,filename:'april.pdf'};
  assert.deepEqual((await compound(spec)).items.map(m=>m.id),[thread_id]);
  assert.equal((await compound({...spec,filename:'direction-'})).items.length,0);
  assert.equal((await compound({...spec,flagged:true})).items.length,0);
  assert.equal((await compound({...spec,body:'%'})).items.length,0);
  assert.equal((await compound({...spec,from:"' OR 1=1 --"})).items.length,0);
  const secondId=randomUUID();
  await db.query(`INSERT INTO enkyron_mail_local_messages
    (workspace_key,mailbox_key,thread_id,message_id,sender,recipients,subject,body_text,created_at)
    VALUES ('local:demo','support',$1,$2,'other@example.org','[]','Re: Review','Paris',$3)`,
    [thread_id,secondId,date]);
  assert.equal((await compound({from:'other',filename:'April'})).items.length,0);
  assert.equal((await compound({from:'demo',body:'Paris'})).items.length,0);
  await db.query("DELETE FROM enkyron_mail_local_messages WHERE message_id=$1",[secondId]);
  for(const bad of [{},{to:''},{filename:'a'.repeat(121)},{unread:'yes'},{evil:true},[],null])
    await assert.rejects(compound(bad),/criteria|search term/);
  await db.exec("DELETE FROM enkyron_mail_local_threads WHERE subject='Later'; DROP TABLE enkyron_mail_attachment_quarantine");
  await call('setLocalThreadRead',{...sel,unread:false});
  await call('flagLocalThread',{...sel,flagged:true});
  assert.equal((await call('localMailList',{filter:'unread'})).items.length,0);
  assert.equal((await call('localMailList',{filter:'flagged',folder:'all',search:'planning'})).items[0].id,thread_id);
  const {key:folder}=await call('createLocalMailFolder',{name:'Projects'});
  await call('moveLocalThread',{...sel,folder});
  await call('renameLocalMailFolder',{folder,name:'Clients'});
  await assert.rejects(call('deleteEmptyLocalMailFolder',{folder}),/Move saved messages/);
  await assert.rejects(call('deleteEmptyLocalMailFolder',{folder:'inbox'}),/System/);
  assert.equal((await sync()).new_threads,0);
  await db.close();
  db=new PGlite(path);
  const found=(await call('localMailList',{folder:'all',search:'planning'})).items;
  assert.equal(found.length,1);
  assert.equal(found[0].flagged,true);
  assert.equal(found[0].unread,false);
  assert.equal(found[0].folder_key,folder);
  assert.equal((await call('localMailFolders')).folders.find(f=>f.key===folder).name,'Clients');
  assert.equal((await call('localMailMessages',sel)).items[0].text,msg.text);
  assert.equal((await mail.localMailList(pool,'other',{folder})).items.length,0);
  await call('moveLocalThread',{...sel,folder:'inbox'});
  await call('deleteEmptyLocalMailFolder',{folder});
  assert.equal((await call('localMailFolders')).folders.some(f=>f.key===folder),false);
  assert.equal((await call('localMailList')).items[0].id,thread_id);

  const notify_since=Date.parse('2026-12-16T09:55:00Z');
  const poll=items=>call('syncLocalMailBodies',{mailbox,recent:true,notify_since},{
    listMessages:async()=>({items,has_more:false})
  });
  const unreadCount=async()=>(await call('localMailFolders')).folders.find(f=>f.key==='inbox').unread_count;
  const incoming={...msg,id:randomUUID(),direction:'inbound',created_at:'2026-12-16T10:00:00Z',text:'New reply'};
  const old={...incoming,id:randomUUID(),created_at:'2026-12-15T12:00:00Z'};
  const sent={...incoming,id:randomUUID(),direction:'outbound',created_at:'2026-12-16T09:10:00Z'};
  const history=await poll([sent,old,msg]);
  assert.equal(history.failed_threads,0);
  assert.equal(history.arrivals,undefined);
  assert.equal(await unreadCount(),0);
  const result=await poll([incoming,sent,old,msg]);
  assert.equal(result.failed_threads,0);
  assert.equal(await unreadCount(),1);
  assert.equal(result.newly_unread_threads,1);
  assert.deepEqual(result.arrivals,[{mailbox,thread_id,subject,timestamp:Date.parse(incoming.created_at)}]);
  assert.equal((await poll([incoming])).arrivals,undefined);
  await db.close();
  db=new PGlite(path);
  assert.equal(await unreadCount(),1);
  assert.equal((await call('localMailMessages',sel)).items.at(-1).text,'New reply');
  assert.equal((await call('localMailList')).items[0].flagged,true);
  await call('setLocalThreadRead',{...sel,unread:false});
  assert.equal((await poll([incoming])).newly_unread_threads,0);
  assert.equal(await unreadCount(),0);
  const tied={...incoming,id:randomUUID()};
  assert.equal((await poll([tied])).newly_unread_threads,1);
  assert.equal(await unreadCount(),1);
  assert.equal((await call('localMailMessages',sel)).items.length,5);

  // A conversation waiting in Sent returns to Inbox only on a new reply.
  await call('moveLocalThread',{...sel,folder:'sent'});
  assert.equal((await poll([tied])).reopened_threads,0);
  assert.equal((await call('localMailList')).items.length,0);
  const reply={...incoming,id:randomUUID(),created_at:'2026-12-16T11:00:00Z'};
  const reopened=await poll([reply]);
  assert.equal(reopened.reopened_threads,1);
  assert.equal(reopened.arrivals[0].thread_id,thread_id);
  assert.equal(await unreadCount(),1);
  const filed=(await call('createLocalMailFolder',{name:'Filed'})).key;
  await call('moveLocalThread',{...sel,folder:filed});
  await call('setLocalThreadRead',{...sel,unread:false});
  const filedReply=await poll([{...reply,id:randomUUID(),created_at:'2026-12-16T12:00:00Z'}]);
  assert.equal(filedReply.newly_unread_threads,1);
  assert.equal(filedReply.arrivals,undefined);
  assert.equal(await unreadCount(),0);
  const row=(await call('localMailList',{folder:filed})).items[0];
  assert.equal(row.unread,true);
  assert.equal(row.flagged,true);
  assert.equal(row.id,thread_id);
  // One operation, two mailboxes, and no read side effect.
  await db.exec(`CREATE TABLE enkyron_local_mail_access(workspace_key text, mailbox_key text, role text, can_read boolean);
    INSERT INTO enkyron_local_mail_access VALUES
    ('local:demo','direction','organization_owner_l5',true),
    ('local:demo','support','organization_owner_l5',true);`);
  {
    const listing = await call('localMailList',{folder:filed});
    const snippets = (who=actor) => mail.withMailExcerpts(pool,who,'mail-local-list',listing);
    assert.equal((await snippets()).items[0].preview,'New reply');
    assert.equal((await snippets('other')).items[0].preview,undefined);
    assert.equal((await call('localMailList',{folder:filed})).items[0].unread,true);
    await db.exec('CREATE TABLE enkyron_crm_mail_drafts(workspace_key text,mailbox_key text,id uuid,body_text text)');
    const draft = randomUUID();
    await db.query("INSERT INTO enkyron_crm_mail_drafts VALUES ('local:demo','support',$1,$2)",
      [draft,'Hello\n\nthere '+ 'x'.repeat(400)]);
    const sentList = {items:[{mailbox_key:'support',draft_id:draft}],conversations:listing.items};
    const sentResult = await mail.withMailExcerpts(pool,actor,'mail-sent',sentList);
    assert.match(sentResult.items[0].preview,/^Hello there x/);
    assert.ok(sentResult.items[0].preview.length<=240);
    assert.equal(sentResult.conversations[0].preview,'New reply');
    const drafts = {items:[{id:draft,mailbox_key:'support'},{id:draft,mailbox_key:'direction'}]};
    const result = await mail.withMailExcerpts(pool,actor,'mail-unsent-drafts',drafts);
    assert.equal(result.items[0].preview,sentResult.items[0].preview);
    assert.equal(result.items[1].preview,undefined);
    await db.exec("UPDATE enkyron_local_mail_access SET can_read=false WHERE mailbox_key='support'");
    assert.equal((await snippets()).items[0].preview,undefined);
    await db.exec("UPDATE enkyron_local_mail_access SET can_read=true WHERE mailbox_key='support'");
    await db.exec('DROP TABLE enkyron_crm_mail_drafts');
  }
  const first=randomUUID(), second=randomUUID();
  await db.query(`INSERT INTO enkyron_mail_local_threads
      (workspace_key,mailbox_key,thread_id,folder_key,subject,unread) VALUES
      ('local:demo','direction',$1,'inbox','One',true),
      ('local:demo','support',$2,'spam','Two',true)`,[first,second]);
  const moves=[{mailbox:'direction',thread_id:first,source:'inbox',folder:'archive'},
               {mailbox:'support',thread_id:second,source:'spam',folder:'archive'}];
  const batch=moves=>mail.moveLocalThread(pool,'demo',{moves});
  const state=async()=> (await db.query(
    'SELECT folder_key,unread FROM enkyron_mail_local_threads WHERE thread_id IN ($1,$2) ORDER BY mailbox_key',
    [first,second])).rows.map(x=>[x.folder_key,x.unread]);
  const original=[['inbox',true],['spam',true]];
  await assert.rejects(batch([moves[0],moves[0]]),/Invalid batch/);
  await assert.rejects(batch(Array(51).fill(moves[0])),/1 to 50/);
  await assert.rejects(batch([{...moves[0],folder:'hidden'}]),/Unsupported/);
  await assert.rejects(mail.moveLocalThread(pool,'other',{moves}),/permission/);
  await assert.rejects(batch([moves[0],{...moves[1],source:'inbox'}]),/changed/);
  assert.deepEqual(await state(),original);
  const batchResult=await batch(moves);
  assert.equal(batchResult.count,2);
  assert.equal(batchResult.provider_unchanged,true);
  assert.deepEqual(await state(),[['archive',true],['archive',true]]);
  await batch(batchResult.undo);
  assert.deepEqual(await state(),original);
  await batch(moves);
  await assert.rejects(batch(batchResult.undo),/changed/);
  assert.deepEqual(await state(),[['archive',true],['archive',true]]);
  assert.equal((await db.query("SELECT count(*)::int AS n FROM enkyron_mail_local_events WHERE detail->>'batch'='true'")).rows[0].n,6);

  const dest=(await call('createLocalMailFolder',{name:'Review queue'})).key;
  const ruleId=randomUUID();
  const route=async(box,id,folderKey=dest)=>call('syncMailHeaders',{
    mailbox:box,inbox_only:true,rules:[
      {mailbox:'support',contains:'REVIEW',folder:folderKey},
      {mailbox:'support',contains:'project',folder:'trash'}]
  },{listThreads:async()=>({items:[{id,subject:'Project review',unread:true,last_message_at:date}],has_more:false})});
  const location=async id=>(await db.query(
    "SELECT folder_key,provider_folder,unread FROM enkyron_mail_local_threads WHERE thread_id=$1",[id])).rows[0];
  await route('support',ruleId);
  assert.deepEqual(await location(ruleId),{folder_key:dest,provider_folder:'inbox',unread:true});
  await call('moveLocalThread',{mailbox:'support',thread_id:ruleId,folder:'inbox'});
  await route('support',ruleId);
  assert.equal((await location(ruleId)).folder_key,'inbox');
  const otherId=randomUUID(),missingId=randomUUID();
  await route('direction',otherId);
  await route('support',missingId,'user_'+'a'.repeat(32));
  for(const id of [otherId,missingId])assert.equal((await location(id)).folder_key,'inbox');
  assert.equal((await db.query("SELECT * FROM enkyron_mail_local_events WHERE detail->>'automatic'='true'")).rows.length,1);

  await db.exec('CREATE UNIQUE INDEX one_category ON enkyron_mail_thread_labels(workspace_key,mailbox_key,thread_id,label_id)');
  const category=await call('createLocalLabel',{name:'Priority, client'});
  const step={mailbox:'support',thread_id:ruleId,source:'inbox',
    quick_step:{label_id:category.id,flagged:true,folder:dest}};
  await assert.rejects(mail.moveLocalThread(pool,'other',step),/permission/);
  await assert.rejects(call('moveLocalThread',{...step,source:'archive'}),/changed/);
  await assert.rejects(call('moveLocalThread',{...step,quick_step:{folder:'trash'}}),/Unsupported/);
  await assert.rejects(call('moveLocalThread',{...step,quick_step:{label_id:randomUUID(),flagged:true}}),/category/);
  // Force a failure after the move and flag writes. Neither should survive.
  await db.exec("ALTER TABLE enkyron_mail_thread_labels ADD CONSTRAINT fail_insert CHECK (false) NOT VALID");
  await assert.rejects(call('moveLocalThread',step),/fail_insert/);
  await db.exec("ALTER TABLE enkyron_mail_thread_labels DROP CONSTRAINT fail_insert");
  const readStep=async()=> (await call('localMailList',{folder:'all',search:'Project review'})).items.find(r=>r.id===ruleId);
  const unchanged=await readStep();
  assert.equal(unchanged.flagged,false);
  assert.equal(unchanged.folder_key,'inbox');
  assert.deepEqual(unchanged.category_ids,[]);
  assert.equal((await call('moveLocalThread',step)).provider_unchanged,true);
  const updated=await readStep();
  assert.deepEqual(updated.category_ids,[category.id]);
  assert.equal(updated.labels,'Priority, client');
  assert.equal(updated.flagged,true);
  assert.deepEqual(await location(ruleId),{folder_key:dest,provider_folder:'inbox',unread:true});
  await call('moveLocalThread',{...step,source:dest});
  assert.equal((await db.query("SELECT * FROM enkyron_mail_local_events WHERE detail->>'quick_step'='true'")).rows.length,3);
  const rule=(field,contains,folder=dest)=>({mailbox:'support',field,contains,folder});
  const bySender=rule('sender','contact@example.org'), byDomain=rule('domain','example.org',filed);
  const inboundRule={from:'Sales <Contact@Example.org>',direction:'inbound',
    to:['team@example.net'],cc:['Office <office@example.net>'],text:'Order received',created_at:date};
  const header=async (rules,keep_senders)=>{
    const id=randomUUID();
    await call('syncMailHeaders',{mailbox:'support',inbox_only:true,rules,keep_senders},{
      listThreads:async()=>({items:[{id,subject:'Project review',unread:true,last_message_at:date}],has_more:false})});
    return id;
  };
  const cache=async(id,rules,extra={})=>call('fetchAndCacheThread',
    {mailbox:'support',thread_id:id,rules},{listMessages:async()=>({
      items:[{...inboundRule,...extra,id:randomUUID()}],has_more:false})});
  for(const [rules,extra,expected] of [
    [[bySender,byDomain],{},dest],
    [[byDomain,bySender],{},filed],
    [[{...bySender,enabled:false},byDomain],{},filed],
    [[byDomain],{from:'Sales <user@example.org.invalid>'},'inbox'],
    [[byDomain],{from:'user@sub.example.org'},'inbox'],
    [[bySender],{from:'contact@example.org <other@sample.org>'},'inbox'],
    [[bySender],{direction:'outbound'},'inbox'],
    [[{...bySender,mailbox:'direction'}],{},'inbox'],
    [[rule('recipient','office@example.net')],{},dest],
    [[rule('recipient','team@example.net')],{},dest],
    [[rule('body','order RECEIVED')],{},dest],
    [[byDomain,rule('subject','review')],{},filed],
    [[byDomain,rule('subject','review')],{from:'other@example.net'},dest],
  ]){
    const id=await header(rules);
    await cache(id,rules,extra);
    assert.deepEqual(await location(id),{folder_key:expected,unread:true,provider_folder:'inbox'});
  }
  for(const before of [true,false]){
    const id=await header([bySender]);
    if(!before)await cache(id,[bySender]);
    await call('moveLocalThread',{mailbox:'support',thread_id:id,folder:'archive'});
    await call('moveLocalThread',{mailbox:'support',thread_id:id,folder:'inbox'});
    await cache(id,[bySender]);
    assert.equal((await location(id)).folder_key,'inbox');
  }
  const polled=await header([bySender]);
  await db.query("UPDATE enkyron_mail_local_threads SET last_message_at='2099-01-01' WHERE thread_id=$1",[polled]);
  const automatic=await call('syncLocalMailBodies',{mailbox:'support',recent:true,rules:[bySender]},{
    listMessages:async(_pool,_actor,_box,id)=>({items:id===polled?[{...inboundRule,id:randomUUID()}]:[],has_more:false})});
  assert.equal(automatic.routed_threads,1);
  assert.equal((await location(polled)).folder_key,dest);

  const manual=await header([byDomain]);
  const previous=(await db.query("SELECT thread_id FROM enkyron_mail_local_threads WHERE mailbox_key='support' AND thread_id<$1 ORDER BY thread_id DESC LIMIT 1",[manual])).rows[0];
  const scanned=await call('syncLocalMailBodies',{mailbox:'support',rescan:true,rules:[byDomain],
    after_thread:previous?{mailbox:'support',thread_id:previous.thread_id}:null},{
    listMessages:async(_pool,_actor,_box,id)=>({items:id===manual?[{...inboundRule,id:randomUUID()}]:[],has_more:false})});
  assert.equal(scanned.failed_threads,0);
  assert.equal((await location(manual)).folder_key,filed);
  // New messages: support category alone, or a move plus category in one transaction.
  const labelRule={mailbox:'support',field:'subject',contains:'review',folder:'',label_id:category.id};
  const categoryOnly=await header([labelRule]);
  const labelsFor=async id=>(await db.query('SELECT label_id FROM enkyron_mail_thread_labels WHERE thread_id=$1',[id])).rows;
  assert.deepEqual(await labelsFor(categoryOnly),[{label_id:category.id}]);
  assert.equal((await location(categoryOnly)).folder_key,'inbox');
  const combined={...bySender,label_id:category.id};
  const freshId=await header([combined]);
  await cache(freshId,[combined]);
  assert.deepEqual(await labelsFor(freshId),[{label_id:category.id}]);
  assert.equal((await location(freshId)).folder_key,dest);
  const missing=await header([{...labelRule,folder:dest,label_id:randomUUID()}]);
  assert.equal((await location(missing)).folder_key,'inbox');
  // Exact per-mailbox exceptions must defer even a subject-only header rule.
  const keep={support:['CONTACT@example.org']};
  const subjectRule=rule('subject','review');
  for(const [from,keep_senders,expected] of [
    [inboundRule.from,keep,'inbox'],
    ['contact+other@example.org',keep,dest],
    ['contact@example.org.invalid',keep,dest],
    ['contact@example.org <else@example.org>',keep,dest],
    [inboundRule.from,{direction:keep.support},dest],
    [inboundRule.from,{support:['example.org']},dest]
  ]){
    const rules=[subjectRule],id=await header(rules,keep_senders);
    if(keep_senders===keep)assert.equal((await location(id)).folder_key,'inbox');
    await call('fetchAndCacheThread',{mailbox:'support',thread_id:id,rules,keep_senders},
      {listMessages:async()=>({items:[{...inboundRule,from,id:randomUUID()}],has_more:false})});
    assert.equal((await location(id)).folder_key,expected);
  }
  const protectedId=await header([combined],keep);
  await db.query("UPDATE enkyron_mail_local_threads SET last_message_at='2100-01-01' WHERE thread_id=$1",[protectedId]);
  const protectedSync=await call('syncLocalMailBodies',
    {mailbox:'support',recent:true,rules:[combined],keep_senders:keep},{
      listMessages:async(_p,_a,_b,id)=>({items:id===protectedId?[{...inboundRule,id:randomUUID()}]:[],has_more:false})});
  assert.equal(protectedSync.failed_threads,0);
  assert.equal((await location(protectedId)).folder_key,'inbox');
  assert.deepEqual(await labelsFor(protectedId),[]);
  assert.equal((await db.query('SELECT count(*)::int AS n FROM enkyron_mail_local_messages WHERE thread_id=$1',[protectedId])).rows[0].n,1);
  const rescanId=await header([bySender],keep);
  const cursor=(await db.query("SELECT thread_id FROM enkyron_mail_local_threads WHERE mailbox_key='support' AND thread_id<$1 ORDER BY thread_id DESC LIMIT 1",[rescanId])).rows[0];
  const rescanResult=await call('syncLocalMailBodies',{
    mailbox:'support',rescan:true,rules:[bySender],keep_senders:keep,
    after_thread:cursor?{mailbox:'support',thread_id:cursor.thread_id}:null
  },{listMessages:async(_p,_a,_b,id)=>({items:id===rescanId?[{...inboundRule,id:randomUUID()}]:[],has_more:false})});
  assert.equal(rescanResult.failed_threads,0);
  assert.equal((await location(rescanId)).folder_key,'inbox');
  assert.equal((await db.query('SELECT count(*)::int AS n FROM enkyron_mail_local_messages WHERE thread_id=$1',[rescanId])).rows[0].n,1);
  const oldId=await header([]);
  await cache(oldId,[],{from:'Admin <info@old.example.org>'});
  const retrospective={rule:{...combined,contains:'info@old.example.org'}};
  await assert.rejects(mail.runInboxRule(pool,'other',retrospective),/permission/);
  const preview=await call('runInboxRule',retrospective);
  assert.deepEqual(preview.items.map(i=>i.id),[oldId]);
  assert.equal((await location(oldId)).folder_key,'inbox');
  assert.deepEqual(await labelsFor(oldId),[]);
  const confirm={...retrospective,confirmed:true,token:preview.token};
  await assert.rejects(call('runInboxRule',{...confirm,confirmed:false},true),/preview changed/);
  await assert.rejects(call('runInboxRule',{...confirm,token:'bad'},true),/preview changed/);
  await db.query("UPDATE enkyron_mail_local_threads SET subject='Revised subject' WHERE thread_id=$1",[oldId]);
  await assert.rejects(call('runInboxRule',confirm,true),/preview changed/);
  const reviewed=await call('runInboxRule',retrospective);
  const applied=await call('runInboxRule',{...confirm,token:reviewed.token},true);
  assert.equal(applied.applied,1);
  assert.equal((await location(oldId)).folder_key,dest);
  assert.deepEqual(await labelsFor(oldId),[{label_id:category.id}]);
  assert.equal((await call('runInboxRule',retrospective)).items.length,0);
  const log=await call('ruleHistory',{mailbox:'support'});
  const events=log.items.filter(x=>x.manual&&x.subject==='Revised subject');
  assert.deepEqual(events.map(e=>e.destination).sort(),['Priority, client','Review queue']);
  assert.ok(log.items.some(e=>!e.manual&&e.event_kind==='thread_labeled'));
  await assert.rejects(mail.ruleHistory(pool,'other',{mailbox:'support'}),/permission/);
  const bulk={rule:{...labelRule,mailbox:'direction',contains:'bulk'}};
  await db.query("INSERT INTO enkyron_mail_local_threads(workspace_key,mailbox_key,thread_id,folder_key,subject,unread) "+
    "SELECT 'local:demo','direction',gen_random_uuid(),'inbox','Bulk archive',true FROM generate_series(1,55)");
  let after=null,total=0;
  do{
    const page=await call('runInboxRule',{...bulk,after});
    assert.ok(page.examined<=50);
    total+=page.items.length;
    after=page.next;
  }while(after);
  assert.equal(total,55);

  // Only the provider's RFC parent and the matching envelope can recover Spam.
  {
    const {OWNER_MAILBOXES}=await import('../desktop/enkyron-owner-mail-access.mjs');
    const own=OWNER_MAILBOXES.find(m=>m.key===mailbox).address;
    const peer='peer@example.invalid',sent=randomUUID(),draft=randomUUID();
    await db.exec(`CREATE TABLE enkyron_crm_mail_drafts(workspace_key text,id uuid,subject text,body_text text);
      CREATE TABLE enkyron_mail_send_attempts(workspace_key text,mailbox_key text,draft_id uuid,
        recipient_email text,provider_message_id uuid,outcome text,recorded_at timestamptz);
      INSERT INTO enkyron_crm_mail_drafts VALUES ('local:demo','${draft}','Review','');
      INSERT INTO enkyron_mail_send_attempts VALUES ('local:demo','support','${draft}',
        '${peer}','${sent}','accepted','2030-01-01T00:00:00Z');`);
    const target={mailbox,thread_id:randomUUID()};
    const reply={id:randomUUID(),from:peer,to:[own],subject:'Re: Review',direction:'inbound',
      created_at:'2030-01-02T00:00:00Z',text:'Example'};
    const folders=[];
    await call('syncMailHeaders',{mailbox,inbox_only:true,review_spam:true},{
      listThreads:async(_p,_a,_m,folder)=>{
        folders.push(folder);
        return {items:folder==='spam'?[{id:target.thread_id,subject:reply.subject,
          last_message_at:reply.created_at,unread:false}]:[],has_more:false};
      }});
    assert.deepEqual(folders.sort(),['inbox','spam']);
    const parent='<parent@example.invalid>';
    const raw={...reply,headers:{'In-Reply-To':'<other@example.invalid>',References:parent}};
    t.mock.method(globalThis,'fetch',async(url,options)=>{
      assert.equal(options.method,'GET');
      if(url.endsWith('/receiving/'+reply.id))return {ok:true,json:async()=>raw};
      assert.ok(url.endsWith('/emails/'+sent));
      return {ok:true,json:async()=>({id:sent,from:own,to:[peer],subject:'Review',message_id:parent})};
    });
    const deps={replyCredentials:async()=>'test',reviewSpam:true,
      listMessages:async(_p,_a,_m,id)=>({...target,items:id===target.thread_id?[reply]:[],has_more:false})};
    const check=()=>call('fetchAndCacheThread',target,deps);
    const state=async()=> (await db.query('SELECT folder_key,provider_folder,unread FROM enkyron_mail_local_threads WHERE thread_id=$1',[target.thread_id])).rows[0];
    await call('syncLocalMailBodies',{mailbox,recent:true,review_spam:true,keep_senders:{[mailbox]:[peer]},rules:[subjectRule]},deps);
    assert.ok(globalThis.fetch.mock.callCount()>0);
    assert.equal((await state()).folder_key,'spam');
    raw.headers['In-Reply-To']=parent;
    raw.to=[peer];
    await check();
    assert.equal((await state()).folder_key,'spam');
    raw.to=[own];
    await call('fetchAndCacheThread',target,{...deps,replyCredentials:async()=>{throw Error('offline')}});
    assert.equal((await state()).folder_key,'spam');
    const prev=(await db.query("SELECT thread_id FROM enkyron_mail_local_threads WHERE mailbox_key='support' AND thread_id<$1 ORDER BY thread_id DESC LIMIT 1",[target.thread_id])).rows[0];
    await call('syncLocalMailBodies',{mailbox,rescan:true,review_spam:true,
      after_thread:prev?{mailbox,thread_id:prev.thread_id}:null},deps);
    assert.deepEqual(await state(),{folder_key:'inbox',provider_folder:'spam',unread:true});
    await call('moveLocalThread',{...target,folder:'spam'});
    await check();
    assert.equal((await state()).folder_key,'spam');

    const {mergedMailConversation}=await import('../desktop/enkyron-mail-conversation.mjs');
    const probe=()=>mergedMailConversation(pool,actor,{draft_id:draft,mailbox,check_reply:true},
      {getToken:async()=>'test'});
    raw.headers={};
    assert.equal((await probe()).replied,false);
    raw.headers={'In-Reply-To':parent};
    raw.headers['Auto-Submitted']='auto-replied';
    assert.equal((await probe()).replied,false);
    delete raw.headers['Auto-Submitted'];
    assert.deepEqual(await probe(),{replied:true,mailbox,draft_id:draft});
    raw.to=[peer];
    assert.equal((await probe()).replied,false);
    await db.exec(`ALTER TABLE enkyron_mail_send_attempts ADD COLUMN id uuid DEFAULT gen_random_uuid();
      CREATE TABLE enkyron_calendar_tasks(workspace_key text,task_id uuid,title text,due_at timestamptz,
        completed_at timestamptz,crm_company_id uuid,notes text);
      CREATE TABLE enkyron_calendar_events(workspace_key text,event_id uuid,title text,starts_at timestamptz,
        ends_at timestamptz,timezone text,location text,notes text,crm_company_id uuid);`);
    const {calendarList,calendarCreateTask,calendarCompleteTask}=await import('../desktop/enkyron-calendar.mjs');
    const task={title:'Example',due_at:'2030-02-02T09:00:00Z',notes:[
      'Source: ENKYRON saved sent message','Reference type: local saved-mail record','Folder: sent',
      'Mailbox: support','Saved draft ID: '+draft,'Recipient: '+peer,'Subject: Review',
      'Waiting for reply: v1'].join('\n')};
    const list=who=>calendarList(pool,who,{start:'2030-01-01T00:00:00Z',
      end:'2030-01-02T00:00:00Z',waiting_for_reply:true});
    const saved=await calendarCreateTask(pool,actor,task);
    await assert.rejects(calendarCreateTask(pool,actor,task),/Already waiting/);
    await assert.rejects(calendarCreateTask(pool,'other',task),/unavailable/);
    assert.deepEqual((await list('other')).waiting,[]);
    assert.equal((await list(actor)).waiting[0].id,saved.id);
    const degraded=await calendarList({query:(sql,args)=>{
      if(sql.includes('JOIN enkyron_mail_send_attempts'))throw Error('optional Mail unavailable');
      return pool.query(sql,args);
    }},actor,{start:'2030-02-01T00:00:00Z',end:'2030-02-03T00:00:00Z',waiting_for_reply:true});
    assert.equal(degraded.waiting_unavailable,true);
    assert.equal(degraded.tasks[0].id,saved.id);
    await calendarCompleteTask(pool,actor,{id:saved.id,completed:true});
    assert.deepEqual((await list(actor)).waiting,[]);
  }
});

test('Sent retains all 84 submission records when optional excerpts fail', async () => {
  const items=Array.from({length:84},()=>({mailbox_key:'direction',draft_id:randomUUID()}));
  const original={available:true,items,conversations:[{mailbox:'support',id:randomUUID()}]};
  for (const code of ['42883','57014','42501','42P01']) {
    const pool={query:async()=>{throw Object.assign(new Error('preview failed'),{code})}};
    const list=await mail.withMailExcerpts(pool,'demo','mail-sent',original);
    assert.equal(list.available,true);
    assert.equal(list.previews_unavailable,true);
    assert.equal(list.items.length,84);
    assert.deepEqual(list.items,items);
    assert.deepEqual(list.conversations,original.conversations);
  }
});
