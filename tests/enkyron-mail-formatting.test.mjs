import test from 'node:test';
import assert from 'node:assert/strict';
import {formatMailText, prepareProfessionalMailPayload} from '../desktop/enkyron-mail-professional-payload.mjs';
import {reviewProfessionalSendDraft} from '../desktop/enkyron-mail-professional-review.mjs';
import {mailSendDraft} from '../desktop/enkyron-mail-service.mjs';

const draft = {
  id:'34567890-1234-4567-8901-123456789abc', revision:2, mailbox_key:'direction',
  recipient_email:'test@example.org', to_recipients:['test@example.org'],
  cc_recipients:[], bcc_recipients:[], subject:'Review', body_text:'Hi 📨\n<hello> & bye'
};

test('only styled mail has HTML, with escaped text and bounded runs', () => {
  assert.equal(prepareProfessionalMailPayload(draft).html, undefined);
  const text = draft.body_text;
  const html = formatMailText(text, [[0,5,7,2,4,1]]);
  assert.match(html, /font-weight:bold.*Georgia.*14pt.*#1565c0.*Hi 📨/);
  assert.match(html, /<br>&lt;hello&gt; &amp; bye/);
  for (const run of [[0,4,1,0,0,0],[0,100,1,0,0,0],[0,5,1,9,0,0],[0,5,1,0,0,'red']])
    assert.throws(() => formatMailText(text,[run]));
  const link = 'https://example.org/?a=b&c=d';
  assert.match(formatMailText(link, [[0,link.length,4,0,0,1]]), /href="https:\/\/example.org\/\?a=b&amp;c=d"/);
});

test('formatted delivery matches the approved review and rejects later edits', async () => {
  const client = {release(){}, async query(sql) {
    if (sql.includes('FROM enkyron_crm_mail_drafts')) return {rows:[draft]};
    if (sql.includes('SELECT can_send')) return {rows:[{can_send:true}]};
    return {rows:[]};
  }};
  const pool = {connect:async()=>client, query:client.query};
  const input = {draft_id:draft.id,expected_revision:2,styles:[[0,5,1,0,0,1]]};
  const review = await reviewProfessionalSendDraft(pool,'tester',input);
  const requests = [];
  const options = {
    credentialsLoader:async()=>({mailboxes:{direction:true},credentialProvider:async()=>'mock'}),
    fetchImpl:async(_,init)=>{ requests.push(JSON.parse(init.body)); return {ok:false}; }
  };
  const send = fields => mailSendDraft(pool,'tester',{...input,confirmed:true,recipient_verified:true,
    confirmation_sha256:review.confirmation_sha256,...fields},options);
  await assert.rejects(send({styles:[[0,5,2,0,0,1]]}),/reviewed content/);
  await assert.rejects(send({styles:undefined}),/reviewed content/);
  await assert.rejects(send({confirmation_sha256:null}),/requires review/);
  assert.equal(requests.length,0);
  await send({});
  assert.deepEqual(requests,[review.payload]);
  assert.equal(requests[0].text,draft.body_text);
  assert.match(requests[0].html,/font-weight:bold/);
});

import {planThreadReply} from '../desktop/enkyron-mail-thread-recipients.mjs';
import {verifyThreadReplySnapshot} from '../desktop/enkyron-mail-thread-review-guard.mjs';
import {professionalPayloadFingerprint} from '../desktop/enkyron-mail-professional-payload.mjs';
import {readFileSync} from 'node:fs';
const logo = readFileSync(new URL('../public/arl-logo.svg',import.meta.url),'utf8')
  .match(/data:image\/png;base64,([\w+/=]+)/)[1];
const message = 'Hi 📨\n\ufffc';
const styles = [[0,5,1,0,0,0],[6,7,'png',logo]];

test('inline image is embedded, validated and bound to the approved content', () => {
  const payload = prepareProfessionalMailPayload({...draft,body_text:message}, styles);
  const [picture] = payload.attachments;
  assert.equal(picture.content,logo);
  assert.ok(payload.html.includes('src="cid:'+picture.content_id+'"'));
  const hash = professionalPayloadFingerprint(payload);
  picture.content = 'changed';
  assert.notEqual(professionalPayloadFingerprint(payload),hash);
  assert.throws(()=>formatMailText(message,[[6,7,'png','abc']]));
  assert.throws(()=>formatMailText(message,[[0,1,'png',logo]]));
});

test('threaded replies bind images and styling to the verified sender and text', () => {
  const source = {id:draft.id,thread_id:draft.id,direction:'inbound',from:'user@example.org'};
  const options = {threadId:draft.id,emailId:draft.id,text:message,styles};
  const reviewed = {...planThreadReply(source,options),mailbox:'support'};
  const args = {reviewed,source,mailbox:'support',text:message,styles};
  const verified = verifyThreadReplySnapshot(args);
  assert.deepEqual(verified.provider_request,reviewed.provider_request);
  assert.equal(verified.provider_request.attachments[0].content,logo);
  assert.throws(()=>verifyThreadReplySnapshot({...args,styles:[styles[1]]}));
});

import {mailReplyDraft, mailThreadSendReview} from '../desktop/enkyron-mail-service.mjs';

test('mock thread transport delivers the same inline PNG and plain fallback as the review', async () => {
  const source = {id:draft.id,direction:'inbound',from:draft.recipient_email};
  const client = {release(){}, async query(sql) {
    if (sql.includes('FROM enkyron_local_mail_access')) return {rows:[{
      mailbox_key:'direction',role:'organization_owner_l5',can_read:true,can_send:true}]};
    if (sql.includes('FROM enkyron_mail_local_messages')) return {rows:[{sender:source.from}]};
    if (sql.includes('FROM enkyron_crm_mail_drafts')) return {rows:[{...draft,body_text:message}]};
    return {rows:[]};
  }};
  const pool = {connect:async()=>client, query:client.query};
  const input = {mailbox:'direction',thread_id:draft.id,email_id:draft.id,reply_all:false,
    additional_cc:[],additional_bcc:[],styles,text:message};
  const requests = [];
  const options = {
    getDetails:async()=>source,
    credentialsLoader:async()=>({mailboxes:{direction:draft.id},credentialProvider:async()=>'mock'}),
    fetchImpl:async(_,init)=>{requests.push(JSON.parse(init.body)); return {ok:false};}
  };
  const review = await mailThreadSendReview(pool,'tester',input,options);
  assert.equal(review.provider_request.text,'Hi 📨\n[Image]');
  await mailReplyDraft(pool,'tester',{...input,draft_id:draft.id,expected_revision:2,
    confirmed:true,recipient_verified:true,reply_review:review,
    confirmation_sha256:review.confirmation_sha256},options);
  assert.deepEqual(requests,[review.provider_request]);
});

test('scheduled submission binds UTC time and files, never starts an immediate follow-up', async () => {
  const client = {release(){}, async query(sql) {
    if (sql.includes('FROM enkyron_crm_mail_drafts')) return {rows:[draft]};
    if (sql.includes('SELECT can_send')) return {rows:[{can_send:true}]};
    return {rows:[]};
  }};
  const pool = {connect:async()=>client, query:client.query};
  const stamp = mins => new Date(Date.now()+mins*60000).toISOString();
  const input = {draft_id:draft.id,expected_revision:2,scheduled_at:stamp(60)};
  for(const bad of [null,'tomorrow','',stamp(-1),stamp(31*1440)])
    await assert.rejects(reviewProfessionalSendDraft(pool,'tester',{...input,scheduled_at:bad}),/UTC delivery/);
  const review = await reviewProfessionalSendDraft(pool,'tester',input);
  const {professionalPayloadFingerprint} = await import('../desktop/enkyron-mail-professional-payload.mjs');
  assert.notEqual(review.confirmation_sha256,professionalPayloadFingerprint({...review.payload,
    scheduled_files:[{filename:'extra.pdf',sha256:'0'.repeat(64)}]}));
  const requests=[];
  const options = {
    credentialsLoader:async()=>({mailboxes:{direction:true},credentialProvider:async()=>'mock'}),
    fetchImpl:async(_,init)=>{requests.push(JSON.parse(init.body));return {ok:true,json:async()=>({id:draft.id})};}
  };
  const send = fields => mailSendDraft(pool,'tester',{...input,confirmed:true,recipient_verified:true,
    confirmation_sha256:review.confirmation_sha256,...fields},options);
  await assert.rejects(send({confirmation_sha256:null}),/exact review/);
  await assert.rejects(send({scheduled_at:stamp(120)}),/reviewed content/);
  await assert.rejects(send({scheduled_at:undefined}),/reviewed content/);
  assert.equal(requests.length,0);
  const result = await send({});
  assert.equal(result.scheduled_at,input.scheduled_at);
  assert.equal(result.followup,undefined);
  assert.deepEqual(requests,[{...prepareProfessionalMailPayload(draft),scheduled_at:input.scheduled_at}]);
});
