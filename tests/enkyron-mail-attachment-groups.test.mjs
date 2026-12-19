import test from 'node:test';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {listAttachmentOptions} from '../desktop/enkyron-mail-attachment-fetch.mjs';

test('only quarantined copies expose a digest and only to the mailbox owner', async t => {
  let PGlite;
  try { ({PGlite} = await import('@electric-sql/pglite')); }
  catch { return t.skip('PGlite unavailable'); }
  const db = new PGlite();
  t.after(() => db.close());
  const thread_id = randomUUID(), message = randomUUID();
  await db.exec(`
    CREATE TABLE enkyron_mail_local_messages(workspace_key text, mailbox_key text,
      thread_id uuid, message_id uuid, created_at timestamptz);
    CREATE TABLE enkyron_local_mail_access(workspace_key text, mailbox_key text,
      role text, can_read boolean);
    CREATE TABLE enkyron_mail_attachment_quarantine(workspace_key text, mailbox_key text,
      message_id uuid, attachment_id uuid, original_filename text, declared_size bigint,
      safety_state text, content_sha256 text);
    INSERT INTO enkyron_local_mail_access VALUES ('local:demo','support','organization_owner_l5',true);
  `);
  await db.query("INSERT INTO enkyron_mail_local_messages VALUES ('local:demo','support',$1,$2,now())",
    [thread_id, message]);
  for (const state of ['metadata_only','quarantined_unscanned']) {
    await db.query("INSERT INTO enkyron_mail_attachment_quarantine VALUES ('local:demo','support',$1,$2,'logo.png',45,$3,$4)",
      [message,randomUUID(),state,'a'.repeat(64)]);
  }
  const input = {thread_id, mailbox:'support'};
  const {items} = await listAttachmentOptions(db,'demo',input);
  assert.equal(items.length,2);
  assert.equal(items.find(r=>r.state==='metadata_only').digest,null);
  assert.equal(items.find(r=>r.state==='quarantined_unscanned').digest,'a'.repeat(64));
  assert.ok(items[0].message_date);
  assert.deepEqual((await listAttachmentOptions(db,'other',input)).items,[]);
});
