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
