// Local conversation lifecycle. Resend acceptance is not delivery.
// No provider mutation, new permission, schema migration or automatic resend.
import {randomUUID} from 'node:crypto';
import {OWNER_MAILBOXES} from './enkyron-owner-mail-access.mjs';
const UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const OWN=new Set(OWNER_MAILBOXES.map(x=>x.address.toLowerCase()));
function time(value){
  if(typeof value!=='string'||!/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/i.test(value))return null;
  const n=Date.parse(value);
  return Number.isFinite(n)?n:null;
}
function external(value){
  const raw=String(value||'').trim();
  const mail=(/<([^<>]+)>\s*$/.exec(raw)?.[1]||raw).trim().toLowerCase();
  return !OWN.has(mail);
}

// Use the exact message being answered, not the provider thread timestamp.
// For manual filing, use the latest locally cached message instead.
// Ambiguous timestamps or newer unhandled received mail leave Inbox intact.
export function waitingMarker(messages,sourceId=null){
  if(!Array.isArray(messages)||!messages.length||messages.length>500)return null;
  const rows=messages.map(m=>({id:m.message_id,at:time(m.created_at),sender:m.sender}));
  if(rows.some(m=>!UUID.test(String(m.id||''))||m.at===null))return null;
  const source=sourceId===null?null:rows.find(m=>m.id===sourceId);
  if(sourceId!==null&&!source)return null;
  const cutoff=source?source.at:Math.max(...rows.map(m=>m.at));
  if(source&&rows.some(m=>m.id!==sourceId&&external(m.sender)&&m.at>=cutoff))return null;
  return {watermark:new Date(cutoff).toISOString(),
    seen_at_watermark:rows.filter(m=>m.at===cutoff).map(m=>m.id)};
}
export function newerInbound(marker,item){
  const cutoff=time(marker?.watermark),at=time(item?.created_at);
  if(cutoff===null||at===null||!Array.isArray(marker?.seen_at_watermark)
    ||!UUID.test(String(item?.id||''))||item.direction!=='inbound'
    ||!external(item.from))return false;
  return at>cutoff||(at===cutoff&&!marker.seen_at_watermark.includes(item.id));
}
async function event(client,key,actor,mailbox,thread,detail){
  await client.query(
    'INSERT INTO enkyron_mail_local_events '+
    '(id,workspace_key,mailbox_key,thread_id,event_kind,actor_local,detail) '+
    "VALUES($1,$2,$3,$4,'thread_moved',$5,$6::jsonb)",
    [randomUUID(),key,mailbox,thread,actor,JSON.stringify(detail)]);
}
export async function lockLocalThread(client,key,mailbox,thread){
  return (await client.query(
    'SELECT folder_key,provider_folder,unread FROM enkyron_mail_local_threads '+
    'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 FOR UPDATE',
    [key,mailbox,thread])).rows[0];
}
async function markerForThread(client,key,mailbox,thread,source=null){
  const rows=(await client.query(
    'SELECT message_id,sender,created_at FROM enkyron_mail_local_messages '+
    'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 LIMIT 501',
    [key,mailbox,thread])).rows;
  return waitingMarker(rows,source);
}
async function setWaiting(client,key,actor,mailbox,thread,detail){
  const updated=await client.query(
    "UPDATE enkyron_mail_local_threads SET folder_key='sent',unread=FALSE "+
    "WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND folder_key='inbox' "+
    "RETURNING thread_id",[key,mailbox,thread]);
  if(updated.rowCount!==1)return {moved:false,reason:'not_in_inbox'};
  await event(client,key,actor,mailbox,thread,{target:'sent',...detail});
  return {moved:true,folder:'sent',provider_unchanged:true};
}

// The accepted attempt has already been durably recorded. A failure here
// cannot turn a successful send into a retryable send error.
export async function fileAcceptedReply(pool,actor,{mailbox,threadId,emailId,draftId,providerId,attemptId}){
  const key='local:'+actor;
  let client;
  try{
    client=await pool.connect();
    await client.query('BEGIN');
    const thread=await lockLocalThread(client,key,mailbox,threadId);
    let result={moved:false,reason:'not_in_inbox'};
    if(thread?.folder_key==='inbox'&&thread.provider_folder==='inbox'){
      const attempt=(await client.query(
        'SELECT id FROM enkyron_mail_send_attempts WHERE workspace_key=$1 AND mailbox_key=$2 '+
        "AND id=$3 AND draft_id=$4 AND provider_message_id=$5 AND outcome='accepted'",
        [key,mailbox,attemptId,draftId,providerId])).rows[0];
      const marker=attempt?await markerForThread(client,key,mailbox,threadId,emailId):null;
      result=marker?await setWaiting(client,key,actor,mailbox,threadId,{
        trigger:'reply_accepted',draft_id:draftId,provider_message_id:providerId,
        source_message_id:emailId,...marker
      }):{moved:false,reason:'newer_or_unverified_message'};
    }
    await client.query('COMMIT');
    return result;
  }catch{
    if(client)await client.query('ROLLBACK').catch(()=>{});
    return {moved:false,reason:'local_filing_unavailable'};
  }finally{client?.release();}
}
export async function manuallyWaitForReply(client,key,actor,mailbox,thread){
  const row=await lockLocalThread(client,key,mailbox,thread);
  if(row?.folder_key!=='inbox'||row.provider_folder!=='inbox')
    throw Error('Only an Inbox conversation can be moved to Sent');
  const marker=await markerForThread(client,key,mailbox,thread);
  if(!marker)throw Error('Open or synchronize this conversation before moving to Sent');
  return setWaiting(client,key,actor,mailbox,thread,{trigger:'manual_waiting',...marker});
}

// Caller holds the thread row lock in the same transaction as message caching.
export async function reopenWaitingThread(client,key,actor,mailbox,thread,row,items){
  if(row?.folder_key!=='sent'||row.provider_folder!=='inbox')return false;
  const last=(await client.query(
    'SELECT detail FROM enkyron_mail_local_events WHERE workspace_key=$1 AND mailbox_key=$2 '+
    "AND thread_id=$3 AND event_kind='thread_moved' ORDER BY occurred_at DESC,id DESC LIMIT 1",
    [key,mailbox,thread])).rows[0]?.detail;
  if(last?.target!=='sent'||!['reply_accepted','manual_waiting'].includes(last.trigger))return false;
  const incoming=items.find(item=>newerInbound(last,item));
  if(!incoming)return false;
  const updated=await client.query(
    "UPDATE enkyron_mail_local_threads SET folder_key='inbox',unread=TRUE "+
    "WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND folder_key='sent' "+
    "AND provider_folder='inbox' RETURNING thread_id",[key,mailbox,thread]);
  if(updated.rowCount!==1)return false;
  await event(client,key,actor,mailbox,thread,{
    target:'inbox',trigger:'new_inbound',message_id:incoming.id
  });
  return true;
}
