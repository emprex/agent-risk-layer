
// ENKYRON: real cross-folder conversations, read-only.
// Match RFC Message-ID against actual In-Reply-To / References.
// Subject and addresses narrow candidates but NEVER establish identity.
import {loadPrivateResendConfig} from './enkyron-mail-private-config.mjs';
import {localMailMessages} from './enkyron-mail-local.mjs';
import {OWNER_MAILBOXES} from './enkyron-owner-mail-access.mjs';

const UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const MAILBOXES=new Map(OWNER_MAILBOXES.map(x=>[x.key,x.address]));

function mailbox(value){
  if(!MAILBOXES.has(value))throw Error('Invalid Mail account');
  return value;
}
function uuid(value){
  if(typeof value!=='string'||!UUID.test(value))
    throw Error('Invalid conversation identity');
  return value;
}
function owner(actor){
  if(typeof actor!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(actor))
    throw Error('Invalid Mail operator');
  return 'local:'+actor;
}
function address(value){
  if(typeof value!=='string')return '';
  const match=/<([^<>]+)>\s*$/.exec(value.trim());
  const mail=(match?match[1]:value).trim().toLowerCase();
  return /^[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+$/.test(mail)
    ?mail:'';
}
function topic(value){
  return String(value||'').trim()
    .replace(/^(?:(?:re|aw|sv):\s*)+/i,'')
    .trim().toLowerCase();
}
function messageId(value){
  if(typeof value!=='string')return null;
  const trimmed=value.trim();
  return /^<[^<>\s]{3,250}>$/.test(trimmed)?trimmed:null;
}

// Only two RFC headers can prove reply ancestry.
export function referencesFromHeaders(headers){
  if(!headers||typeof headers!=='object'||Array.isArray(headers))
    return [];
  const values=[];
  for(const [name,value] of Object.entries(headers)){
    if(!['in-reply-to','references'].includes(name.toLowerCase())
       ||typeof value!=='string'||value.length>16000)continue;
    values.push(...(value.match(/<[^<>\s]{3,250}>/g)||[]));
  }
  return [...new Set(values)];
}
export function isReplyTo(message_id,headers){
  const exact=messageId(message_id);
  return exact!==null&&referencesFromHeaders(headers).includes(exact);
}
function chronological(items){
  return [...items].sort((a,b)=>{
    const x=Date.parse(a.created_at||'');
    const y=Date.parse(b.created_at||'');
    return (Number.isFinite(x)?x:0)-(Number.isFinite(y)?y:0);
  }).slice(0,50);
}
async function permission(pool,key,account){
  const result=(await pool.query(
    'SELECT can_read FROM enkyron_local_mail_access '+
    'WHERE workspace_key=$1 AND mailbox_key=$2 '+
    "AND role='organization_owner_l5'",
    [key,account]
  )).rows[0];
  if(result?.can_read!==true)
    throw Error('Mailbox permission denied');
}
async function get(token,path,signal=AbortSignal.timeout(10000)){
  const response=await fetch('https://api.resend.com'+path,{
    method:'GET',
    redirect:'error',
    headers:{Authorization:'Bearer '+token},
    signal
  });
  if(!response.ok)throw Error('Provider lookup unavailable');
  const raw=await response.json();
  return raw?.data&&typeof raw.data==='object'
    ?raw.data:raw;
}
async function receivedReferences(token,record,expectedSender,subject){
  if(!UUID.test(String(record.id||'')))return [];
  const raw=await get(token,'/emails/receiving/'+record.id);
  if(raw?.id!==record.id ||
     address(raw.from)!==expectedSender ||
     topic(raw.subject)!==subject)
    return [];
  return referencesFromHeaders(raw.headers);
}
async function sentIdentity(token,record,account,signal){
  if(!UUID.test(String(record.provider_message_id||'')))return null;
  const raw=await get(token,'/emails/'+record.provider_message_id,signal);
  if(raw?.id!==record.provider_message_id ||
     address(raw.from)!==address(MAILBOXES.get(account)) ||
     !Array.isArray(raw.to) ||
     !raw.to.some(to=>address(to)===address(record.recipient_email)) ||
     topic(raw.subject)!==topic(record.subject))
    return null;
  return messageId(raw.message_id);
}
function sentCard(row,account){
  return {
    id:row.provider_message_id,
    from:MAILBOXES.get(account),
    to:[row.recipient_email],
    subject:row.subject,
    text:row.body_text,
    created_at:new Date(row.recorded_at).toISOString(),
    html_only:false,
    attachment_count:0,
    attachment_previews:[],
    direction:'outbound'
  };
}
async function credentials(){
  const config=await loadPrivateResendConfig();
  return config.credentialProvider();
}
async function sentMatches(pool,key,account,correspondents,subject){
  if(!subject)return [];
  const rows=(await pool.query(
    'SELECT s.provider_message_id,s.recipient_email,s.recorded_at,'+
    'd.subject,d.body_text FROM enkyron_mail_send_attempts s '+
    'JOIN enkyron_crm_mail_drafts d '+
    'ON d.workspace_key=s.workspace_key AND d.id=s.draft_id '+
    "WHERE s.workspace_key=$1 AND s.mailbox_key=$2 "+
    "AND s.outcome='accepted' AND s.provider_message_id IS NOT NULL "+
    "AND LOWER(regexp_replace(d.subject, '^(RE:[[:space:]]*)+', '', 'i'))=$3 "+
    'ORDER BY s.recorded_at DESC LIMIT 15',
    [key,account,subject]
  )).rows;
  return rows.filter(row=>UUID.test(String(row.provider_message_id||'')));
}

async function inboxConversation(pool,actor,input){
  const account=mailbox(input.mailbox);
  const thread=uuid(input.thread_id);
  const key=owner(actor);
  await permission(pool,key,account);

  const saved=await localMailMessages(pool,actor,{
    mailbox:account,thread_id:thread
  });

  const incoming=Array.isArray(saved.items)?saved.items:[];
  const base={...saved,items:incoming,linked:false};
  // Native replies have an exact local link established when filing the
  // accepted attempt. Render their saved drafts even before provider caching.
  try{
    const replies=(await pool.query(
      'SELECT DISTINCT s.provider_message_id,s.recipient_email,s.recorded_at,d.subject,d.body_text '+
      'FROM enkyron_mail_local_events e JOIN enkyron_mail_send_attempts s '+
      "ON s.workspace_key=e.workspace_key AND s.mailbox_key=e.mailbox_key "+
      "AND s.draft_id::text=e.detail->>'draft_id' "+
      "AND s.provider_message_id::text=e.detail->>'provider_message_id' "+
      'JOIN enkyron_crm_mail_drafts d ON d.workspace_key=s.workspace_key AND d.id=s.draft_id '+
      "WHERE e.workspace_key=$1 AND e.mailbox_key=$2 AND e.thread_id=$3 "+
      "AND e.event_kind='thread_moved' AND e.detail->>'trigger'='reply_accepted' "+
      "AND s.outcome='accepted' ORDER BY s.recorded_at DESC LIMIT 50",
      [key,account,thread])).rows;
    const seen=new Set(incoming.map(m=>String(m.id)));
    const copies=replies.filter(r=>UUID.test(String(r.provider_message_id||''))&&
      !seen.has(String(r.provider_message_id))).map(r=>sentCard(r,account));
    if(copies.length)base.items=chronological([...incoming,...copies]);
  }catch{
    // Keep the cached conversation readable if its submission history is unavailable.
  }
  if(!incoming.length)return base;

  const correspondent=[...new Set(incoming.map(m=>address(m.from))
    .filter(a=>a&&a!==address(MAILBOXES.get(account))))];
  const subject=topic(incoming[0].subject);
  if(!correspondent.length||!subject)return base;

  const candidates=await sentMatches(
    pool,key,account,correspondent,subject
  );
  if(!candidates.length)return base;

  try{
    const token=await credentials();
    const refLists=await Promise.allSettled(
      incoming.slice(0,8).map(record=>
        receivedReferences(
          token,record,address(record.from),subject
        )
      )
    );
    const references=new Set(refLists.flatMap(r=>
      r.status==='fulfilled'?r.value:[]
    ));
    if(!references.size)return base;

    const results=await Promise.allSettled(
      candidates.map(async row=>({
        row,
        id:await sentIdentity(token,row,account)
      }))
    );
    const matches=results.filter(r=>
      r.status==='fulfilled' &&
      r.value.id &&
      references.has(r.value.id)
    ).map(r=>r.value.row);

    // Each exact RFC reference independently proves ancestry. Multiple
    // referenced sends are normal in a conversation, not ambiguity.
    if(!matches.length)return base;
    const ids=new Set(base.items.map(item=>item.id));
    return {...base,linked:true,items:chronological([...base.items,
      ...matches.filter(row=>!ids.has(row.provider_message_id)).map(row=>sentCard(row,account))])};
  }catch{
    // Provider unavailable: preserve the already readable Inbox.
    return base;
  }
}
async function sentConversation(pool,actor,input,getToken){
  const key=owner(actor);
  const draftId=uuid(input.draft_id);

  const row=(await pool.query(
    'SELECT s.provider_message_id,s.recipient_email,s.recorded_at,'+
    's.mailbox_key,d.subject,d.body_text '+
    'FROM enkyron_mail_send_attempts s '+
    'JOIN enkyron_crm_mail_drafts d '+
    'ON d.workspace_key=s.workspace_key AND d.id=s.draft_id '+
    "WHERE s.workspace_key=$1 AND s.draft_id=$2 "+
    "AND s.outcome='accepted' AND s.provider_message_id IS NOT NULL",
    [key,draftId]
  )).rows[0];

  if(!row||!UUID.test(String(row.provider_message_id||'')))
    return {linked:false,items:[]};

  const account=mailbox(row.mailbox_key);
  await permission(pool,key,account);
  const correspondent=address(row.recipient_email);
  if(input.check_reply===true){
    if(!correspondent||!topic(row.subject)||account!==input.mailbox)return {replied:false};
    const candidates=(await pool.query(
      `SELECT message_id AS id,sender,recipients,subject,created_at FROM enkyron_mail_local_messages
       WHERE workspace_key=$1 AND mailbox_key=$2
         AND lower(regexp_replace(subject,'^(RE:[[:space:]]*)+','','i'))=$3
       ORDER BY created_at DESC LIMIT 30`,[key,account,topic(row.subject)])).rows;
    const peers=candidates.filter(m=>address(m.sender)===correspondent&&
      Date.parse(m.created_at)>Date.parse(row.recorded_at)&&
      Array.isArray(m.recipients)&&m.recipients.some(to=>address(to)===address(MAILBOXES.get(account))));
    if(!peers.length)return {replied:false};
    const token=await getToken();
    const parent=await sentIdentity(token,row,account);
    if(!parent)return {replied:false};
    for(const m of peers.slice(0,2)){
      if(!UUID.test(m.id))continue;
      const raw=await get(token,'/emails/receiving/'+m.id);
      if(Object.entries(raw?.headers??{}).some(([name,value])=>
        name.toLowerCase()==='auto-submitted'&&String(value).trim().toLowerCase()!=='no'))continue;
      if(raw?.id===m.id&&address(raw.from)===correspondent&&topic(raw.subject)===topic(row.subject)&&
         Array.isArray(raw.to)&&raw.to.some(to=>address(to)===address(MAILBOXES.get(account)))&&
         referencesFromHeaders(raw.headers).includes(parent))
        return {replied:true,draft_id:draftId,mailbox:account};
    }
    return {replied:false};
  }
  // A native reply may have an exact durable filing link even when the
  // conversation has returned to Inbox. Do not depend on subject guessing.
  try{
    const linked=(await pool.query(
      "SELECT thread_id FROM enkyron_mail_local_events WHERE workspace_key=$1 "+
      "AND mailbox_key=$2 AND event_kind='thread_moved' "+
      "AND detail->>'trigger'='reply_accepted' AND detail->>'draft_id'=$3 "+
      "AND detail->>'provider_message_id'=$4 ORDER BY occurred_at DESC,id DESC LIMIT 1",
      [key,account,draftId,row.provider_message_id])).rows[0];
    if(linked&&UUID.test(String(linked.thread_id||''))){
      const result=await inboxConversation(pool,actor,{mailbox:account,thread_id:linked.thread_id});
      const items=Array.isArray(result.items)?result.items:[];
      if(items.length){
        const combined=items.some(item=>item.id===row.provider_message_id)
          ?items:[...items,sentCard(row,account)];
        return {...result,linked:true,mailbox:account,thread_id:linked.thread_id,items:chronological(combined)};
      }
    }
  }catch{
    // Preserve independent saved-send preview if conversation lookup fails.
  }
  if(!correspondent||!topic(row.subject))
    return {linked:false,items:[]};

  const incoming=(await pool.query(
    'SELECT m.thread_id,m.message_id AS id,m.sender AS "from",'+
    'm.subject FROM enkyron_mail_local_messages m '+
    'WHERE m.workspace_key=$1 AND m.mailbox_key=$2 '+
    "AND LOWER(regexp_replace(m.subject, '^(RE:[[:space:]]*)+', '', 'i'))=$3 "+
    'ORDER BY m.created_at DESC LIMIT 16',
    [key,account,topic(row.subject)]
  )).rows;

  if(!incoming.length)return {linked:false,items:[]};

  try{
    const token=await credentials();
    const sentId=await sentIdentity(token,row,account);
    if(!sentId)return {linked:false,items:[]};

    const matches=await Promise.allSettled(
      incoming.map(async record=>{
        const refs=await receivedReferences(
          token,record,address(record.from),topic(row.subject)
        );
        return refs.includes(sentId)?String(record.thread_id):null;
      })
    );
    const threads=[...new Set(matches.flatMap(r=>
      r.status==='fulfilled'&&r.value?[r.value]:[]
    ))];
    if(threads.length!==1)return {linked:false,items:[]};

    const saved=await inboxConversation(pool,actor,{mailbox:account,thread_id:threads[0]});
    const messages=Array.isArray(saved.items)?saved.items:[];
    if(!messages.length)return {linked:false,items:[]};

    return {
      linked:true,
      mailbox:account,
      thread_id:threads[0],
      items:chronological(messages.some(item=>item.id===row.provider_message_id)
        ?messages:[sentCard(row,account),...messages])
    };
  }catch{
    return {linked:false,items:[]};
  }
}

export async function mergedMailConversation(pool,actor,input,{getToken=credentials}={}){
  if(!input||typeof input!=='object'||Array.isArray(input))
    throw Error('Invalid conversation request');
  if(input.draft_id!==undefined)
    return sentConversation(pool,actor,input,getToken);
  return inboxConversation(pool,actor,input);
}

// A match establishes thread ancestry only. Keep the provider warning visible.
export async function spamReplyId(pool,actor,account,items,getToken=credentials){
  const key=owner(actor),own=address(MAILBOXES.get(mailbox(account)));
  if(!items.length||items.some(m=>!Number.isFinite(Date.parse(m.created_at))))return null;
  const [reply,second]=[...items].sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at));
  const sender=address(reply.from),subject=topic(reply.subject);
  const addressed=list=>Array.isArray(list)&&list.some(to=>address(to)===own);
  if(!own||!sender||sender===own||!subject||!UUID.test(reply.id)||
     reply.direction!=='inbound'||!addressed(reply.to)||
     (second&&Date.parse(second.created_at)===Date.parse(reply.created_at))||
     items.some(m=>m.direction==='inbound'?address(m.from)!==sender:
       m.direction!=='outbound'||address(m.from)!==own))return null;
  await permission(pool,key,account);
  const sends=(await sentMatches(pool,key,account,[sender],subject))
    .filter(s=>address(s.recipient_email)===sender&&Date.parse(s.recorded_at)<=Date.parse(reply.created_at))
    .slice(0,2);
  if(!sends.length)return null;
  const token=await getToken();
  const signal=AbortSignal.timeout(8000);
  const raw=await get(token,'/emails/receiving/'+reply.id,signal);
  if(raw?.id!==reply.id||address(raw.from)!==sender||!addressed(raw.to)||
     topic(raw.subject)!==subject)return null;
  const direct=Object.entries(raw.headers??{}).filter(([k])=>k.toLowerCase()==='in-reply-to');
  const refs=referencesFromHeaders(raw.headers);
  const parent=direct.length===1?messageId(direct[0][1]):direct.length?null:refs.at(-1);
  if(!parent)return null;
  for(const send of sends){
    if(await sentIdentity(token,send,account,signal)===parent)return reply.id;
  }
  return null;
}
