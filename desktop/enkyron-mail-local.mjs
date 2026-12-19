// Local-first ENKYRON Mail organization. Resend is transport-only.
// No provider folder mutation, deletion, implicit send, or HTML rendering.
import {randomUUID,createHash} from 'node:crypto';
import {mailThreads,mailMessages} from './enkyron-mail-service.mjs';
import {OWNER_MAILBOXES} from './enkyron-owner-mail-access.mjs';
import {lockLocalThread,manuallyWaitForReply,reopenWaitingThread,waitingMarker,newerInbound} from './enkyron-mail-reply-filing.mjs';
const UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const MAILBOXES=['direction','support'],PROVIDER=['inbox','archive','spam','trash'];
const SYSTEM=['inbox','sent','drafts','archive','spam','trash'];
// Match the actual configured accounts, not the operator display name.
const OWN_EMAILS=OWNER_MAILBOXES.map(({address})=>address.toLowerCase());
function scope(owner){
  if(typeof owner!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(owner))
    throw Error('Invalid Mail operator');
  return 'local:'+owner;
}
function safeText(s,max){
  if(typeof s!=='string'||s.length>max||/[\u0000-\u001f\u007f]/.test(s))
    throw Error('Invalid local Mail text');
  return s.trim();
}
function requireUuid(x){if(typeof x!=='string'||!UUID.test(x))throw Error('Invalid Mail identifier');return x;}
function requireMailbox(x){if(!MAILBOXES.includes(x))throw Error('Invalid Mail mailbox');return x;}
function requireFolderKey(key){
  if(typeof key!=='string'||!(/^[a-z0-9_-]{1,64}$/).test(key))
    throw Error('Invalid Mail folder');
  return key;
}
function checkTarget(input){
  if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Invalid Mail selection');
  return {mailbox:requireMailbox(input.mailbox),thread:requireUuid(input.thread_id)};
}
async function audit(client,key,actor,kind,detail={},mailbox=null,thread=null){
  await client.query(
    'INSERT INTO enkyron_mail_local_events '+
    '(id,workspace_key,mailbox_key,thread_id,event_kind,actor_local,detail) '+
    'VALUES($1,$2,$3,$4,$5,$6,$7::jsonb)',
    [randomUUID(),key,mailbox,thread,kind,actor,JSON.stringify(detail)]
  );
}
async function withTransaction(pool,action){
  const client=await pool.connect();
  try{
    await client.query('BEGIN');
    const value=await action(client);
    await client.query('COMMIT');
    return value;
  }catch(e){await client.query('ROLLBACK').catch(()=>{});throw e;}
  finally{client.release();}
}
export async function localMailFolders(pool,actor){
  const key=scope(actor);
  const rows=(await pool.query(
    'SELECT folder_key,name FROM enkyron_mail_local_folders '+
    'WHERE workspace_key=$1 ORDER BY name ASC',[key])).rows;
  // Count real unread local threads across the configured mailboxes.
  // These counts are not guessed from a 50-row UI page.
  const counts=(await pool.query(
    'SELECT folder_key,COUNT(*)::int AS unread_count '+
    'FROM enkyron_mail_local_threads WHERE workspace_key=$1 AND unread=TRUE '+
    'AND folder_key<>\'hidden\' GROUP BY folder_key',[key]
  )).rows;
  const byFolder=new Map(counts.map(x=>[x.folder_key,Number(x.unread_count)||0]));
  return {folders:[
    ...SYSTEM.map(name=>({key:name,name:name[0].toUpperCase()+name.slice(1),
      system:true,unread_count:byFolder.get(name)||0})),
    ...rows.map(x=>({key:x.folder_key,name:x.name,system:false,
      unread_count:byFolder.get(x.folder_key)||0}))
  ]};
}
export async function createLocalMailFolder(pool,actor,input){
  const key=scope(actor),name=safeText(input?.name,80);
  if(!name||name.length>80||SYSTEM.some(x=>x.toLowerCase()===name.toLowerCase()))
    throw Error('Invalid local Mail folder name');
  const code='user_'+randomUUID().replaceAll('-','');
  return withTransaction(pool,async c=>{
    await c.query('INSERT INTO enkyron_mail_local_folders '+
      '(workspace_key,folder_key,name) VALUES($1,$2,$3)',[key,code,name]);
    await audit(c,key,actor,'folder_created',{folder_key:code});
    return {key:code,name};
  });
}
// Existing NEMORYTH folder keys are stable; renaming changes only the title.
// Schema 112 cannot audit rename/delete events without migration.
export async function renameLocalMailFolder(pool,actor,input){
  const key=scope(actor),folder=requireFolderKey(input?.folder);
  if(SYSTEM.includes(folder))throw Error('System Mail folders cannot be renamed');
  const name=safeText(input?.name,80);
  if(!name||SYSTEM.some(x=>x.toLowerCase()===name.toLowerCase()))
    throw Error('Invalid local Mail folder name');
  return withTransaction(pool,async client=>{
    const before=(await client.query(
      'SELECT name FROM enkyron_mail_local_folders '+
      'WHERE workspace_key=$1 AND folder_key=$2 FOR UPDATE',[key,folder]
    )).rows[0];
    if(!before)throw Error('Local Mail folder not found');
    if(before.name===name)return {key:folder,name,changed:false};
    await client.query(
      'UPDATE enkyron_mail_local_folders SET name=$3 '+
      'WHERE workspace_key=$1 AND folder_key=$2',[key,folder,name]
    );
    return {key:folder,name,changed:true};
  });
}

// Deleting a user folder is allowed only when it contains no local threads.
// The key is never reused; deleting a folder cannot cascade into mail.
export async function deleteEmptyLocalMailFolder(pool,actor,input){
  const key=scope(actor),folder=requireFolderKey(input?.folder);
  if(SYSTEM.includes(folder))throw Error('System Mail folders cannot be deleted');
  return withTransaction(pool,async client=>{
    const found=(await client.query(
      'SELECT folder_key FROM enkyron_mail_local_folders '+
      'WHERE workspace_key=$1 AND folder_key=$2 FOR UPDATE',[key,folder]
    )).rows[0];
    if(!found)throw Error('Local Mail folder not found');
    const used=(await client.query(
      'SELECT 1 FROM enkyron_mail_local_threads '+
      'WHERE workspace_key=$1 AND folder_key=$2 LIMIT 1',[key,folder]
    )).rows.length>0;
    if(used)throw Error('Move saved messages before deleting this folder');
    await client.query(
      'DELETE FROM enkyron_mail_local_folders '+
      'WHERE workspace_key=$1 AND folder_key=$2',[key,folder]
    );
    return {deleted:true,folder,mail_unchanged:true};
  });
}

// Bounded, local, plain-text only. No read-state changes or provider requests.
export async function withMailExcerpts(pool, actor, command, result) {
  const key = scope(actor);
  let unavailable = false;
  async function add(rows, kind) {
    if (!Array.isArray(rows) || !rows.length) return rows;
    const threads = kind === 'threads';
    const box = row => threads ? row.mailbox : row.mailbox_key;
    const id = row => kind === 'sent' ? row.draft_id : row.id;
    const selected = rows.slice(0,200).filter(r => r && MAILBOXES.includes(box(r)) && UUID.test(id(r)));
    if (!selected.length) return rows;
    const lookup = threads
      ? 'SELECT CASE WHEN NOT m.html_only THEN left(m.body_text,240) END AS excerpt '+
        'FROM enkyron_mail_local_messages m WHERE m.workspace_key=$1 AND m.mailbox_key=k.box AND m.thread_id=k.id '+
        'ORDER BY m.created_at DESC NULLS LAST, m.message_id DESC LIMIT 1'
      : 'SELECT left(d.body_text,240) AS excerpt FROM enkyron_crm_mail_drafts d '+
        'WHERE d.workspace_key=$1 AND d.mailbox_key=k.box AND d.id::text=k.id::text';
    try {
      const found = await pool.query(
        'SELECT k.box,k.id,p.excerpt FROM unnest($2::text[], $3::uuid[]) AS k(box,id) '+
        'CROSS JOIN LATERAL ('+lookup+') p WHERE EXISTS (SELECT 1 FROM enkyron_local_mail_access a '+
        'WHERE a.workspace_key=$1 AND a.mailbox_key=k.box '+
        "AND a.role='organization_owner_l5' AND a.can_read IS TRUE)",
        [key,selected.map(box),selected.map(id)]);
      const snippets = new Map(found.rows.map(r => [r.box + ':' + r.id,
        String(r.excerpt || '').replaceAll('\uFFFC','[Image]')
          .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069\s]+/gu,' ').trim()]));
      return rows.map(row => {
        const preview = row && snippets.get(box(row)+':'+id(row));
        return preview ? {...row,preview} : row;
      });
    } catch {
      // An optional preview must never invalidate an already-authorized list.
      // Do not retry with weaker access checks or expose database errors.
      unavailable = true;
      return rows;
    }
  }
  if (!result?.items) return result;
  const kind = {'mail-local-list':'threads','mail-sent':'sent','mail-unsent-drafts':'drafts'}[command];
  if (!kind) return result;
  const items = await add(result.items,kind);
  const output = {...result,items};
  if (kind === 'sent' && result.conversations && !unavailable)
    output.conversations = await add(result.conversations,'threads');
  if (unavailable) output.previews_unavailable = true;
  return output;
}

// Compound filters are explicit, local-only and evaluated before pagination.
// Every message-level condition must match the same cached message.
function mailCriteria(value={}) {
  if (!value || typeof value!=='object' || Array.isArray(value))
    throw Error('Invalid Mail criteria');
  const result={};
  for (const [key, term] of Object.entries(value)) {
    if (['unread','flagged','attachments'].includes(key) && term===true)
      result[key]=true;
    else if (['from','to','subject','body','filename'].includes(key) &&
             typeof term==='string' && term.trim() && term.length<=120 &&
             !/[\u0000-\u001f\u007f]/.test(term))
      result[key]=term.trim();
    else throw Error('Invalid Mail criteria');
  }
  return result;
}

export async function localMailList(pool,actor,input={}){
  const key=scope(actor),folder=requireFolderKey(input.folder||'inbox');
  const mailbox=input.mailbox||'all';
  if(mailbox!=='all')requireMailbox(mailbox);
  const search=String(input.search||'').trim();
  if(search.length>120||/[\u0000-\u001f\u007f]/.test(search))
    throw Error('Invalid Mail search');
  // "all" is for an explicit operator search, never the default folder view.
  const criteria=mailCriteria(input.criteria);
  if(folder==='all'&&!search&&!Object.keys(criteria).length)throw Error('A search term is required across folders');
  const page=input.page??0;
  if(!Number.isSafeInteger(page)||page<0||page>1000)
    throw Error('Invalid Mail page');
  const sort=input.sort??'newest';
  if(!['newest','oldest'].includes(sort))throw Error('Invalid Mail sort order');
  const direction=sort==='oldest'?'ASC':'DESC';
  const field = input.field ?? 'all';
  if (!['all','from','to','subject','body'].includes(field))
    throw Error('Invalid Mail search field');
  const filter = input.filter ?? 'all';
  if (!['all','unread','flagged','attachments'].includes(filter))
    throw Error('Invalid Mail filter');
  // Apply to the complete folder or search before LIMIT. Older schemas
  // without quarantine metadata still support read and follow-up filters.
  const params=[key,folder,mailbox,search,page*50,OWN_EMAILS,field];
  let condition='';
  if(filter==='unread'||criteria.unread) condition+='AND t.unread IS TRUE ';
  if(filter==='flagged'||criteria.flagged) condition+='AND t.flagged IS TRUE ';
  const parts=[];
  for (const [name,column] of [['from','m.sender'],['to','m.recipients::text'],
                              ['subject','m.subject'],['body','m.body_text']]) {
    if(criteria[name]) {
      params.push(criteria[name]);
      parts.push(`POSITION(LOWER($${params.length}::text) IN LOWER(${column}))>0`);
    }
  }
  if (filter==='attachments'||criteria.attachments||criteria.filename) {
    const ready = await pool.query("SELECT to_regclass('enkyron_mail_attachment_quarantine') IS NOT NULL AS ready");
    if (!ready.rows[0]?.ready) throw Error('Attachment filter requires Mail archive schema 113');
    let filename='';
    if(criteria.filename) {
      params.push(criteria.filename);
      filename=`AND POSITION(LOWER($${params.length}::text) IN LOWER(q.original_filename))>0`;
    }
    parts.push(`EXISTS (SELECT 1 FROM enkyron_mail_attachment_quarantine q
      WHERE q.workspace_key=m.workspace_key AND q.mailbox_key=m.mailbox_key
        AND q.message_id=m.message_id ${filename})`);
  }
  if(parts.length) condition+=`AND EXISTS (
    SELECT 1 FROM enkyron_mail_local_messages m WHERE m.workspace_key=t.workspace_key
      AND m.mailbox_key=t.mailbox_key AND m.thread_id=t.thread_id AND ${parts.join(' AND ')}) `;
  const rows=(await pool.query(
    'SELECT t.mailbox_key AS mailbox,t.thread_id AS id,t.subject,'+
    'COALESCE(external_mail.sender,external_to.recipient,\'\') AS sender,'+
    'GREATEST(t.last_message_at,COALESCE(sort_hint.latest_created_at,\'\')) AS sort_at,'+
    't.last_message_at,t.unread,t.flagged,t.folder_key,t.provider_folder,'+
    "COALESCE(json_agg(DISTINCT l.label_id ORDER BY l.label_id) FILTER (WHERE l.label_id IS NOT NULL),'[]'::json) AS category_ids, "+
    "COALESCE(string_agg(DISTINCT l.name, ', '), '') AS labels "+
    'FROM enkyron_mail_local_threads t '+
    'LEFT JOIN LATERAL (SELECT MAX(m_sort.created_at) AS latest_created_at '+
    'FROM enkyron_mail_local_messages m_sort WHERE '+
    'm_sort.workspace_key=t.workspace_key AND m_sort.mailbox_key=t.mailbox_key '+
    'AND m_sort.thread_id=t.thread_id) sort_hint ON TRUE '+
    'LEFT JOIN enkyron_mail_thread_labels tl '+
    'ON tl.workspace_key=t.workspace_key AND tl.mailbox_key=t.mailbox_key '+
    'AND tl.thread_id=t.thread_id LEFT JOIN enkyron_mail_local_labels l '+
    'ON l.workspace_key=tl.workspace_key AND l.label_id=tl.label_id '+
    // Replies must not rename a conversation to its own operator.
    // Prefer the most recent real external sender. For outgoing-only threads,
    // use an external recipient. No cached participants => no invented name.
    'LEFT JOIN LATERAL (SELECT m.sender FROM enkyron_mail_local_messages m '+
    'WHERE m.workspace_key=t.workspace_key AND m.mailbox_key=t.mailbox_key '+
    'AND m.thread_id=t.thread_id AND NULLIF(BTRIM(m.sender),\'\') IS NOT NULL '+
    'AND LOWER(BTRIM(COALESCE(SUBSTRING(m.sender FROM \'<([^<>]+)>\'),m.sender))) '+
    '<> ALL($6::text[]) '+
    'ORDER BY m.created_at DESC,m.message_id DESC LIMIT 1) external_mail ON TRUE '+
    'LEFT JOIN LATERAL (SELECT recipient.address AS recipient '+
    'FROM enkyron_mail_local_messages m '+
    'CROSS JOIN LATERAL jsonb_array_elements_text('+
    "CASE WHEN jsonb_typeof(m.recipients)='array' THEN m.recipients "+
    "ELSE '[]'::jsonb END) AS recipient(address) "+
    'WHERE m.workspace_key=t.workspace_key AND m.mailbox_key=t.mailbox_key '+
    'AND m.thread_id=t.thread_id AND NULLIF(BTRIM(recipient.address),\'\') IS NOT NULL '+
    'AND LOWER(BTRIM(COALESCE(SUBSTRING(recipient.address FROM \'<([^<>]+)>\'),recipient.address))) '+
    '<> ALL($6::text[]) '+
    'ORDER BY m.created_at DESC,m.message_id DESC LIMIT 1) external_to ON TRUE '+
    'WHERE t.workspace_key=$1 AND t.folder_key<>\'hidden\' AND ($2::text=\'all\' OR t.folder_key=$2) '+
    'AND ($3::text=\'all\' OR t.mailbox_key=$3) '+
    condition +
    'AND ($4::text=\'\' OR '+
    `($7::text IN ('all','subject') AND POSITION(LOWER($4) IN LOWER(t.subject))>0) OR
     EXISTS (SELECT 1 FROM enkyron_mail_local_messages m
       WHERE m.workspace_key=t.workspace_key AND m.mailbox_key=t.mailbox_key
       AND m.thread_id=t.thread_id AND (
         ($7 IN ('all','from') AND POSITION(LOWER($4) IN LOWER(m.sender))>0) OR
         ($7 IN ('all','subject') AND POSITION(LOWER($4) IN LOWER(m.subject))>0) OR
         ($7 IN ('all','to') AND POSITION(LOWER($4) IN LOWER(m.recipients::text))>0) OR
         ($7 IN ('all','body') AND POSITION(LOWER($4) IN LOWER(m.body_text))>0)
       )) OR
     ($7='all' AND EXISTS (SELECT 1 FROM enkyron_mail_thread_labels tl2
       JOIN enkyron_mail_local_labels l2
       ON l2.workspace_key=tl2.workspace_key AND l2.label_id=tl2.label_id
       WHERE tl2.workspace_key=t.workspace_key AND tl2.mailbox_key=t.mailbox_key
       AND tl2.thread_id=t.thread_id AND POSITION(LOWER($4) IN LOWER(l2.name))>0))) `+
    'GROUP BY t.mailbox_key,t.thread_id,t.subject,external_mail.sender,external_to.recipient,'+
    't.last_message_at,sort_hint.latest_created_at,'+
    't.unread,t.flagged,t.folder_key,t.provider_folder '+
    'ORDER BY sort_at '+direction+',t.mailbox_key,t.thread_id LIMIT 51 OFFSET $5',
    params
  )).rows;
  return {mailbox,folder,search,page,sort,filter,field,items:rows.slice(0,50),
    has_more:rows.length>50,source:'local'};
}
// E04-04A. Existing schema 112 already has crm_company_id on each thread.
// Human-only link to ONE already-existing active CRM company. The mailbox,
// company and thread must all belong to the current local workspace.
// NOTE: schema 112 cannot record a truthful mail-company-link event_kind;
// do not forge a different event or claim this is a complete audit trail.
export function validateMailCompanyLink(input){
  const {mailbox,thread}=checkTarget(input);
  const company=requireUuid(input?.company_id);
  if(input?.confirmed!==true)
    throw Error('Explicit operator confirmation required to link Mail to CRM');
  return {mailbox,thread,company};
}
async function ensureMailReadAccess(client,key,mailbox){
  const acl=(await client.query(
    'SELECT can_read FROM enkyron_local_mail_access '+
    "WHERE workspace_key=$1 AND mailbox_key=$2 AND role='organization_owner_l5'",
    [key,mailbox]
  )).rows[0];
  if(acl?.can_read!==true)throw Error('Mail read permission not granted');
}
export async function localMailCompanyLink(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  await ensureMailReadAccess(pool,key,mailbox);
  const row=(await pool.query(
    'SELECT t.crm_company_id AS company_id,c.name AS company_name,'+
    't.folder_key FROM enkyron_mail_local_threads t '+
    'LEFT JOIN enkyron_crm_companies c '+
    'ON c.workspace_key=t.workspace_key AND c.id=t.crm_company_id::text '+
    'WHERE t.workspace_key=$1 AND t.mailbox_key=$2 AND t.thread_id=$3',
    [key,mailbox,thread]
  )).rows[0];
  if(!row)throw Error('Mail conversation not found in NEMORYTH');
  return {mailbox,thread_id:thread,company_id:row.company_id,
    company_name:row.company_name??null,
    linked:row.company_id!==null};
}
export async function linkLocalMailCompany(pool,actor,input){
  const key=scope(actor),{mailbox,thread,company}=validateMailCompanyLink(input);
  return withTransaction(pool,async client=>{
    await ensureMailReadAccess(client,key,mailbox);
    const row=(await client.query(
      'SELECT crm_company_id,folder_key FROM enkyron_mail_local_threads '+
      'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 FOR UPDATE',
      [key,mailbox,thread]
    )).rows[0];
    if(!row)throw Error('Mail conversation not found');
    if(row.folder_key==='spam'||row.folder_key==='trash')
      throw Error('Review and move spam/trash before CRM association');
    if(row.crm_company_id!==null)
      throw Error('Mail conversation is already linked. Correction requires a reviewed workflow');
    const target=(await client.query(
      'SELECT id,name,relationship_state FROM enkyron_crm_companies '+
      'WHERE workspace_key=$1 AND id=$2 FOR KEY SHARE',
      [key,company]
    )).rows[0];
    if(!target||target.relationship_state==='inactive')
      throw Error('Selected CRM company unavailable or inactive');
    // Mail -> Ticket already checks the reviewed CRM company. Protect the
    // reverse order too: a previously linked ticket must have exactly this
    // reviewed company, including when the ticket has no company link.
    // The locked thread row serializes both association directions.
    const conflictingTicket=(await client.query(
      'SELECT 1 FROM enkyron_mail_ticket_links l '+
      'WHERE l.workspace_key=$1 AND l.mailbox_key=$2 AND l.thread_id=$3 '+
      'AND NOT EXISTS (SELECT 1 FROM enkyron_crm_effective_ticket_links e '+
      'WHERE e.workspace_key=l.workspace_key AND e.ticket_id=l.ticket_id '+
      'AND e.company_id=$4) LIMIT 1',
      [key,mailbox,thread,company]
    )).rows[0];
    if(conflictingTicket)
      throw Error('Linked ticket has no matching reviewed CRM company');
    const updated=await client.query(
      'UPDATE enkyron_mail_local_threads SET crm_company_id=$4 '+
      'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 '+
      'AND crm_company_id IS NULL RETURNING crm_company_id',
      [key,mailbox,thread,company]
    );
    if(updated.rowCount!==1)throw Error('Mail CRM association changed; review again');
    return {linked:true,mailbox,thread_id:thread,company_id:company,
      company_name:target.name,provider_unchanged:true,
      notice:'Reviewed local CRM company link saved. No message, ticket, contact, assessment or provider data changed. Event audit remains pending schema review.'};
  });
}

// Match mailbox addresses only. A display name or Reply-To is not a sender.
function ruleAddress(raw){
  if(typeof raw!=='string'||raw.length>=254||/[\x00-\x1f\x7f]/.test(raw))return '';
  const text=raw.trim();
  const angle=/^[^<>@]*<([^<>]+)>$/.exec(text);
  const address=(angle?angle[1]:text).trim().toLowerCase();
  return /^[^\s@<>,;"]+@[a-z0-9.-]+$/.test(address)?address:'';
}
function activeRules(input){
  if(!Array.isArray(input))return [];
  return input.slice(0,16).filter(r=>{
    if(!MAILBOXES.includes(r?.mailbox)||r.enabled===false||
       (!r.folder&&!r.label_id)||(r.folder!==undefined&&r.folder!==''&&
       (typeof r.folder!=='string'||!/^user_[a-f0-9]{32}$/.test(r.folder)))||
       (r.label_id!==undefined&&(typeof r.label_id!=='string'||!UUID.test(r.label_id)))||
       typeof r.contains!=='string'||r.contains.trim().length<2||
       r.contains.length>160||/[\x00-\x1f\x7f]/.test(r.contains))return false;
    const value=r.contains.trim().toLowerCase();
    switch(r.field??'subject'){
      case 'sender':case 'recipient':return ruleAddress(value)===value;
      case 'domain':return /^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(value);
      case 'subject':case 'body':return true;
      default:return false;
    }
  });
}
function ruleMatches(rule,subject,message){
  const value=rule.contains.trim().toLowerCase();
  if(!rule.field||rule.field==='subject')return subject.toLowerCase().includes(value);
  if(!message)return false;
  const sender=ruleAddress(message.from);
  switch(rule.field){
    case 'sender':return sender===value;
    case 'domain':return sender.split('@')[1]===value;
    case 'recipient':return ['to','cc'].some(key=>Array.isArray(message[key])&&
      message[key].some(address=>ruleAddress(address)===value));
    case 'body':return String(message.text||'').toLowerCase().includes(value);
    default:return false;
  }
}
// Filing preferences only. Never treat a From header as authenticated identity.
function keepSenders(input,mailbox){
  const entries=input?.keep_senders?.[mailbox];
  if(!Array.isArray(entries))return new Set();
  return new Set(entries.slice(0,32).filter(value=>typeof value==='string'&&
    value.length<=160&&/^[a-z0-9_+.%'-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(value))
    .map(value=>value.toLowerCase()));
}
async function prepareCacheRules(client,key,rules,items,keep){
  if(!rules.length||(!keep.size&&!rules.some(r=>r.field&&r.field!=='subject')))return null;
  const inbound=items.filter(m=>m.direction==='inbound')
    .sort((a,b)=>(Date.parse(b.created_at)||0)-(Date.parse(a.created_at)||0))[0];
  if(!inbound&&!items.length)return null;
  if(keep.size&&(!inbound||keep.has(ruleAddress(inbound.from))))return null;
  return {rules:await validTargets(client,key,rules),inbound};
}

// Resolve both actions in the same workspace. Never partially execute a stale rule.
async function validTargets(c,key,rules,lock=true){
  if(!rules.length)return [];
  const folders=rules.map(r=>r.folder).filter(Boolean);
  const labels=rules.map(r=>r.label_id).filter(Boolean);
  const suffix=lock?' FOR SHARE':'';
  const destinations=new Set(folders.length?(await c.query(
    'SELECT folder_key FROM enkyron_mail_local_folders WHERE workspace_key=$1 '+
    'AND folder_key=ANY($2::text[]) ORDER BY folder_key'+suffix,[key,folders])).rows.map(r=>r.folder_key):[]);
  const categories=new Set(labels.length?(await c.query(
    'SELECT label_id FROM enkyron_mail_local_labels WHERE workspace_key=$1 '+
    'AND label_id=ANY($2::uuid[]) ORDER BY label_id'+suffix,[key,labels])).rows.map(r=>r.label_id):[]);
  return rules.filter(r=>(!r.folder||destinations.has(r.folder))&&(!r.label_id||categories.has(r.label_id)));
}

async function recordRule(c,key,actor,thread,rule,manual=false){
  const detail={automatic:!manual,rule_run:manual,field:rule.field||'subject'};
  if(rule.folder)await audit(c,key,actor,'thread_moved',
    {...detail,source:'inbox',target:rule.folder},rule.mailbox,thread);
  if(rule.label_id){
    const added=await c.query('INSERT INTO enkyron_mail_thread_labels '+
      '(workspace_key,mailbox_key,thread_id,label_id) VALUES($1,$2,$3,$4) '+
      'ON CONFLICT DO NOTHING RETURNING label_id',[key,rule.mailbox,thread,rule.label_id]);
    if(added.rows.length)await audit(c,key,actor,'thread_labeled',
      {...detail,label_id:rule.label_id},rule.mailbox,thread);
  }
}

export async function ruleHistory(pool,actor,input){
  const key=scope(actor),box=requireMailbox(input?.mailbox);
  await ensureMailReadAccess(pool,key,box);
  const result=await pool.query(
    "SELECT e.occurred_at,e.event_kind,e.detail->>'field' AS field,e.detail->>'rule_run'='true' AS manual,"+
    "t.subject,COALESCE(f.name,l.name) AS destination FROM enkyron_mail_local_events e "+
    "LEFT JOIN enkyron_mail_local_threads t ON t.workspace_key=e.workspace_key AND t.mailbox_key=e.mailbox_key AND t.thread_id=e.thread_id "+
    "LEFT JOIN enkyron_mail_local_folders f ON f.workspace_key=e.workspace_key AND f.folder_key=e.detail->>'target' "+
    "LEFT JOIN enkyron_mail_local_labels l ON l.workspace_key=e.workspace_key AND l.label_id::text=e.detail->>'label_id' "+
    "WHERE e.workspace_key=$1 AND e.mailbox_key=$2 AND e.event_kind IN ('thread_moved','thread_labeled') "+
    "AND (e.detail->>'automatic'='true' OR e.detail->>'rule_run'='true') "+
    "ORDER BY e.occurred_at DESC,e.id DESC LIMIT 100",[key,box]);
  return {items:result.rows};
}

// Stable keyset pages. Recompute and lock the preview before any operator-confirmed update.
export async function runInboxRule(pool,actor,input,apply=false){
  const key=scope(actor),rule=activeRules([input?.rule])[0];
  if(!rule)throw Error('Invalid or disabled Inbox rule');
  const box=rule.mailbox,after=input.after==null?null:requireUuid(input.after);
  return withTransaction(pool,async c=>{
    await ensureMailReadAccess(c,key,box);
    if(!(await validTargets(c,key,[rule],apply)).length)throw Error('Missing rule destination');
    const page=(await c.query(
      "SELECT thread_id,subject,last_message_at FROM enkyron_mail_local_threads "+
      "WHERE workspace_key=$1 AND mailbox_key=$2 AND folder_key='inbox' "+
      "AND ($3::uuid IS NULL OR thread_id>$3::uuid) ORDER BY thread_id LIMIT 51"+
      (apply?' FOR UPDATE':''),[key,box,after])).rows;
    const rows=page.slice(0,50);
    const ids=rows.map(r=>r.thread_id);
    const messages=new Map();
    if(rule.field&&rule.field!=='subject'&&ids.length){
      const latest=await c.query(
        "SELECT DISTINCT ON (thread_id) thread_id,sender,recipients,body_text,message_id "+
        "FROM enkyron_mail_local_messages WHERE workspace_key=$1 AND mailbox_key=$2 "+
        "AND thread_id=ANY($3::uuid[]) AND NULLIF(btrim(sender),'') IS NOT NULL "+
        "AND lower(btrim(COALESCE(substring(sender FROM '<([^<>]+)>'),sender)))<>ALL($4::text[]) "+
        "ORDER BY thread_id,created_at DESC,message_id DESC",[key,box,ids,OWN_EMAILS]);
      for(const m of latest.rows)messages.set(m.thread_id,{from:m.sender,to:m.recipients,
        text:m.body_text,id:m.message_id});
    }
    const existing=new Set(!rule.folder&&rule.label_id&&ids.length?(await c.query(
      'SELECT thread_id FROM enkyron_mail_thread_labels WHERE workspace_key=$1 AND mailbox_key=$2 '+
      'AND thread_id=ANY($3::uuid[]) AND label_id=$4',[key,box,ids,rule.label_id])).rows.map(r=>r.thread_id):[]);
    const matches=rows.filter(r=>!existing.has(r.thread_id)&&ruleMatches(rule,r.subject||'',messages.get(r.thread_id)));
    const items=matches.map(r=>({id:r.thread_id,subject:r.subject,stamp:r.last_message_at,
      message:messages.get(r.thread_id)?.id}));
    const token=createHash('sha256').update(JSON.stringify([key,box,after,rule,items])).digest('hex');
    const next=page.length>50?ids.at(-1):null;
    if(!apply)return {items,token,next,examined:rows.length};
    if(input.confirmed!==true||!items.length||input.token!==token)
      throw Error('Inbox preview changed. Preview again.');
    for(const row of matches){
      if(rule.folder)await c.query("UPDATE enkyron_mail_local_threads SET folder_key=$4 "+
        "WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND folder_key='inbox'",
        [key,box,row.thread_id,rule.folder]);
      await recordRule(c,key,actor,row.thread_id,rule,true);
    }
    return {applied:items.length,next,provider_unchanged:true};
  });
}

// One provider page per mailbox/folder and call. Each successful page commits
// independently, so interruption never rolls back other inboxes or folders.
// Callers carry the returned cursors forward; restarting from page one is safe
// because existing PostgreSQL keys are idempotent.
export async function syncMailHeaders(pool,actor,input={},{
  listThreads=mailThreads
}={}){
  const key=scope(actor),chosen=input?.mailbox||'all';
  if(chosen!=='all')requireMailbox(chosen);
  // Automatic polling can opt into Spam review; full Send / Receive keeps
  // its existing four-folder reconciliation. Never mutate provider folders.
  if(input?.inbox_only!==undefined&&typeof input.inbox_only!=='boolean')
    throw Error('Invalid Mail inbox poll');
  const rules=activeRules(input?.rules);
  const providerFolders=input?.inbox_only===true?(input.review_spam===true?['inbox','spam']:['inbox']):PROVIDER;
  const permitted=(chosen==='all'?MAILBOXES:[chosen])
    .flatMap(mailbox=>providerFolders.map(folder=>({mailbox,folder,
      key:mailbox+'/'+folder})));
  const continuation=input?.cursors;
  if(continuation!==undefined&&(!continuation||typeof continuation!=='object'
      ||Array.isArray(continuation)))throw Error('Invalid Mail pagination state');
  const requested=continuation===undefined?permitted:
    permitted.filter(item=>Object.hasOwn(continuation,item.key));
  if(continuation!==undefined&&Object.keys(continuation).some(
    k=>!permitted.some(item=>item.key===k)
      ||continuation[k]!==null&&!UUID.test(continuation[k])))
    throw Error('Invalid Mail pagination state');
  let imported=0,newThreads=0,changedThreads=0;
  const unavailable=[],next={};
  // Never make more than two simultaneous provider calls.
  for(let offset=0;offset<requested.length;offset+=2){
    const results=await Promise.allSettled(
      requested.slice(offset,offset+2).map(async task=>{
        const after=continuation?.[task.key]??null;
        const page=await listThreads(pool,actor,task.mailbox,task.folder,after);
        if(!page||!Array.isArray(page.items)||typeof page.has_more!=='boolean'
            ||page.items.length>30||(page.has_more&&!page.items.length))
          throw Error('Incomplete Resend Mail page');
        const rows=page.items.map(item=>({
          id:requireUuid(item.id),
          subject:String(item.subject||'').slice(0,400),
          last:String(item.last_message_at||'').slice(0,64),
          unread:item.unread===true
        }));
        const cursor=page.has_more?rows.at(-1).id:null;
        if(page.has_more&&cursor===after)
          throw Error('Resend Mail cursor did not advance');
        const changes=await withTransaction(pool,async client=>{
          // This is only for operator notifications, not an authority record.
          // PostgreSQL primary keys remain the idempotence guarantee.
          const prior=rows.length?(await client.query(
            'SELECT thread_id,last_message_at FROM enkyron_mail_local_threads '+
            'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=ANY($3::uuid[])',
            [key,task.mailbox,rows.map(row=>row.id)]
          )).rows:[];
          const old=new Map(prior.map(item=>[String(item.thread_id),item.last_message_at]));
          const applicable=task.folder==='inbox'
            ?await validTargets(client,key,rules.filter(r=>r.mailbox===task.mailbox)):[];
          // A higher-priority address/body rule must be evaluated before a subject fallback.
          const deferred=keepSenders(input,task.mailbox).size>0||applicable.some(r=>r.field&&r.field!=='subject');
          for(const row of rows){
            const rule=!deferred&&!old.has(row.id)&&applicable.find(r=>
              ruleMatches(r,row.subject));
            if(rule){
              const inserted=await client.query(
                'INSERT INTO enkyron_mail_local_threads '+
                '(workspace_key,mailbox_key,thread_id,provider_folder,folder_key,subject,last_message_at,unread) '+
                'VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(workspace_key,mailbox_key,thread_id) '+
                'DO NOTHING RETURNING thread_id',
                [key,task.mailbox,row.id,task.folder,rule.folder||task.folder,row.subject,row.last,row.unread]);
              if(inserted.rows.length){
                await recordRule(client,key,actor,row.id,rule);
                continue;
              }
            }
            await client.query(
              'INSERT INTO enkyron_mail_local_threads '+
              '(workspace_key,mailbox_key,thread_id,provider_folder,folder_key,'+
              'subject,last_message_at,unread) '+
              'VALUES($1,$2,$3,$4,$4,$5,$6,$7) '+
              'ON CONFLICT(workspace_key,mailbox_key,thread_id) DO UPDATE SET '+
              'provider_folder=EXCLUDED.provider_folder,'+
              'subject=EXCLUDED.subject,last_message_at=EXCLUDED.last_message_at,'+
              'last_synced=NOW()',
              [key,task.mailbox,row.id,task.folder,row.subject,row.last,row.unread]
            );
          }
          return {
            newly:rows.filter(row=>!old.has(row.id)).length,
            updated:rows.filter(row=>old.has(row.id)&&old.get(row.id)!==row.last).length
          };
        });
        return {task,cursor,count:rows.length,changes};
      })
    );
    for(let i=0;i<results.length;i++){
      const result=results[i],task=requested[offset+i];
      if(result.status==='rejected'){
        unavailable.push(task.key);
        // Explicitly retain failed folder at its last durable cursor. Null
        // means retry its first page; never report it as complete.
        next[task.key]=continuation?.[task.key]??null;
        continue;
      }
      imported+=result.value.count;
      newThreads+=result.value.changes.newly;
      changedThreads+=result.value.changes.updated;
      if(result.value.cursor)next[task.key]=result.value.cursor;
    }
  }
  if(requested.length&&unavailable.length===requested.length)
    throw Error('Resend Mail sync failed for all selected folders');
  return {synced:true,imported,new_threads:newThreads,updated_threads:changedThreads,
    partial:unavailable.length>0,unavailable,
    continuation:next,more_pending:Object.keys(next).length>0,
    note:'Each completed provider page is saved in PostgreSQL; retries are idempotent.'};
}

// The normal quick pass imports previously uncached threads. The full rescan
// pass is keyset-paginated (not OFFSET) and revisits partial threads, including
// threads already containing some messages. On interruption, start the rescan
// again: ON CONFLICT prevents duplicate messages; no provider data is mutated.
export async function syncLocalMailBodies(pool,actor,input={},{
  listMessages=mailMessages,replyCredentials
}={}){
  const key=scope(actor),selected=input?.mailbox||'all';
  if(selected!=='all')requireMailbox(selected);
  if(input?.rescan===true){
    const anchor=input?.after_thread??null,resume=input?.resume??null;
    function pointer(value){
      if(!value||typeof value!=='object'||Array.isArray(value))
        throw Error('Invalid Mail body progress');
      return {mailbox:requireMailbox(value.mailbox),
        thread:requireUuid(value.thread_id)};
    }
    const previous=anchor?pointer(anchor):null;
    const pending=resume?pointer(resume):null;
    if(previous&&selected!=='all'&&previous.mailbox!==selected)
      throw Error('Invalid Mail body progress');
    if(pending&&selected!=='all'&&pending.mailbox!==selected)
      throw Error('Invalid Mail body progress');
    if(resume&&(!UUID.test(resume.after)||!pending))
      throw Error('Invalid Mail body progress');
    let current=pending;
    if(!current){
      const row=(await pool.query(
        'SELECT t.mailbox_key,t.thread_id FROM enkyron_mail_local_threads t '+
        'WHERE t.workspace_key=$1 AND ($2::text=\'all\' OR t.mailbox_key=$2) '+
        'AND ($3::text IS NULL OR (t.mailbox_key,t.thread_id) > '+
        '($3::text,$4::uuid)) '+
        'ORDER BY t.mailbox_key,t.thread_id LIMIT 1',
        [key,selected,previous?.mailbox??null,previous?.thread??null]
      )).rows[0];
      if(!row)return {cached_threads:0,failed_threads:0,
        more_pending:false,requires_safe_html_viewer:0};
      current={mailbox:requireMailbox(row.mailbox_key),
        thread:requireUuid(row.thread_id)};
    }
    let after=resume?.after??null,html=0,pages=0;
    try{
      for(;pages<2;pages++){
        const page=await fetchAndCacheThread(pool,actor,{
          mailbox:current.mailbox,thread_id:current.thread,after,rules:input.rules,keep_senders:input.keep_senders
        },{listMessages,replyCredentials,reviewSpam:input.review_spam===true});
        if(page.items.some(m=>m.html_only===true))html=1;
        if(page.has_more){
          if(!page.next_after||page.next_after===after)
            throw Error('Resend Mail body cursor did not advance');
          after=page.next_after;
          continue;
        }
        const next={mailbox:current.mailbox,thread_id:current.thread};
        const more=(await pool.query(
          'SELECT 1 FROM enkyron_mail_local_threads t '+
          'WHERE t.workspace_key=$1 AND ($2::text=\'all\' OR t.mailbox_key=$2) '+
          'AND (t.mailbox_key,t.thread_id)>($3::text,$4::uuid) LIMIT 1',
          [key,selected,current.mailbox,current.thread]
        )).rows.length>0;
        return {cached_threads:1,failed_threads:0,
          requires_safe_html_viewer:html,more_pending:more,
          continuation:more?{after_thread:next}:null};
      }
      return {cached_threads:1,failed_threads:0,
        requires_safe_html_viewer:html,more_pending:true,
        continuation:{after_thread:previous?{
          mailbox:previous.mailbox,thread_id:previous.thread
        }:null,resume:{mailbox:current.mailbox,thread_id:current.thread,after}}};
    }catch{
      return {cached_threads:0,failed_threads:1,more_pending:true,
        requires_safe_html_viewer:html,
        continuation:{after_thread:previous?{
          mailbox:previous.mailbox,thread_id:previous.thread
        }:null,resume:resume||(
          after?{mailbox:current.mailbox,thread_id:current.thread,after}:null)},
        note:'Body import incomplete. Previously committed pages are preserved.'};
    }
  }
  // Automatic polling revisits the most recent provider Inbox threads, even
  // when already cached: a new reply may arrive inside an existing thread.
  // The explicit Send / Receive path still scans every thread with cursors.
  if(input?.recent!==undefined&&typeof input.recent!=='boolean')
    throw Error('Invalid Mail recent poll');
  const recent=input?.recent===true;
  const candidates=(await pool.query(
    'SELECT t.mailbox_key,t.thread_id FROM enkyron_mail_local_threads t '+
    'WHERE t.workspace_key=$1 AND ($2::text=\'all\' OR t.mailbox_key=$2) '+
    (recent
      ? "AND t.provider_folder='inbox' "
      : 'AND NOT EXISTS (SELECT 1 FROM enkyron_mail_local_messages m '+
        'WHERE m.workspace_key=t.workspace_key AND m.mailbox_key=t.mailbox_key '+
        'AND m.thread_id=t.thread_id) ')+
    'ORDER BY t.last_message_at DESC LIMIT $3',
    [key,selected,9]
  )).rows;
  let cached=0,failed=0,html=0,unfinishedPages=0,reopened=0,newlyUnread=0,routed=0;
  // Max two concurrent reads, eight threads per check. This keeps normal
  // operation beneath the Qt bridge timeout even if provider GETs are slow.
  if(recent&&input.review_spam===true){
    // Reserve at most one slot for new Spam activity on an outbound topic.
    const pending=await pool.query(
      `SELECT t.mailbox_key,t.thread_id FROM enkyron_mail_local_threads t
       WHERE t.workspace_key=$1 AND ($2::text='all' OR t.mailbox_key=$2)
       AND t.provider_folder='spam' AND t.folder_key IN ('spam','inbox','sent')
       AND NOT EXISTS (SELECT 1 FROM enkyron_mail_local_messages m
         WHERE m.workspace_key=t.workspace_key AND m.mailbox_key=t.mailbox_key
         AND m.thread_id=t.thread_id AND m.created_at>=t.last_message_at)
       AND EXISTS (SELECT 1 FROM enkyron_mail_send_attempts s
         JOIN enkyron_crm_mail_drafts d ON d.workspace_key=s.workspace_key AND d.id=s.draft_id
         WHERE s.workspace_key=t.workspace_key AND s.mailbox_key=t.mailbox_key
         AND s.outcome='accepted' AND s.provider_message_id IS NOT NULL
         AND lower(regexp_replace(d.subject,'^(RE:[[:space:]]*)+','','i'))=
             lower(regexp_replace(t.subject,'^(RE:[[:space:]]*)+','','i')))
       ORDER BY t.last_message_at DESC LIMIT 1`,[key,selected]);
    candidates.unshift(...pending.rows);
  }
  const arrivals=[];
  const selectedRows=candidates.slice(0,8);
  for(let offset=0;offset<selectedRows.length;offset+=2){
    const attempts=await Promise.all(selectedRows.slice(offset,offset+2).map(async row=>{
      try{
        const page=await fetchAndCacheThread(pool,actor,{
          mailbox:row.mailbox_key,thread_id:row.thread_id,rules:input.rules,keep_senders:input.keep_senders
        },{listMessages,replyCredentials,reviewSpam:input.review_spam===true,
          notifySince:recent?input.notify_since:undefined});
        return {arrival:page.arrival,saved:page.items.length>0,
          html:page.items.some(m=>m.html_only===true),
          incomplete:page.has_more===true,failed:false,reopened:page.reopened===true,
          routed:page.routed===true,newlyUnread:page.newly_unread===true};
      }catch{return {saved:false,html:false,incomplete:false,failed:true};}
    }));
    for(const attempt of attempts){
      if(attempt.arrival)arrivals.push(attempt.arrival);
      if(attempt.saved)cached++;
      if(attempt.html)html++;
      if(attempt.incomplete)unfinishedPages++;
      if(attempt.reopened)reopened++;
      if(attempt.routed)routed++;
      if(attempt.newlyUnread)newlyUnread++;
      if(attempt.failed)failed++;
    }
  }
  return {cached_threads:cached,failed_threads:failed,
    ...(arrivals.length?{arrivals}:{}),
    requires_safe_html_viewer:html,
    routed_threads:routed,reopened_threads:reopened,newly_unread_threads:newlyUnread,
    more_pending:candidates.length>8||unfinishedPages>0,
    note:recent
      ?'Automatic Inbox poll checks 8 recent conversations; run Send / Receive for full history.'
      :'Use the full rescan to finish previously interrupted conversations.'};
}

export async function localMailMessages(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  // Read bounded previews from the existing archive. Provider HTML remains
  // untrusted DATA: the native UI must convert it to a restrictive, generated
  // HTML subset before calling QTextBrowser.setHtml. No attachment bytes,
  // direct provider content, resource URLs or credentials are returned.
  const archive=(await pool.query(
    "SELECT to_regclass('enkyron_mail_full_messages') IS NOT NULL AS ready"
  )).rows[0]?.ready===true;
  const query=archive?(
    'SELECT m.message_id AS id,m.sender AS "from",m.recipients AS "to",'+
    'm.subject,CASE WHEN a.archive_state=\'body_captured\' '+
    'AND a.body_text_full IS NOT NULL THEN LEFT(a.body_text_full,20000) '+
    'ELSE m.body_text END AS text,m.html_only,m.created_at,'+
    'a.archive_state,COALESCE(length(a.body_text_full)>20000,FALSE) '+
    'AS preview_truncated,'+
    "CASE WHEN a.archive_state='body_captured' "+
    'AND a.body_html_inert IS NOT NULL THEN LEFT(a.body_html_inert,20000) '+
    'ELSE NULL END AS html_inert,'+
    'COALESCE(length(a.body_html_inert)>20000,FALSE) '+
    'AS html_preview_truncated,'+
    '(SELECT count(*)::int FROM enkyron_mail_attachment_quarantine q '+
    'WHERE q.workspace_key=m.workspace_key AND q.mailbox_key=m.mailbox_key '+
    'AND q.message_id=m.message_id) AS attachment_count,'+
    '(SELECT COALESCE(jsonb_agg(jsonb_build_object('+
    "\'filename\',q.original_filename,\'size\',q.declared_size,"+
    "\'state\',q.safety_state)),\'[]\'::jsonb) FROM ("+
    'SELECT original_filename,declared_size,safety_state FROM '+
    'enkyron_mail_attachment_quarantine x WHERE '+
    'x.workspace_key=m.workspace_key AND x.mailbox_key=m.mailbox_key '+
    'AND x.message_id=m.message_id ORDER BY x.recorded_at,x.attachment_id '+
    'LIMIT 8) q) AS attachment_previews '+
    'FROM enkyron_mail_local_messages m LEFT JOIN enkyron_mail_full_messages a '+
    'ON a.workspace_key=m.workspace_key AND a.mailbox_key=m.mailbox_key '+
    'AND a.message_id=m.message_id '+
    'WHERE m.workspace_key=$1 AND m.mailbox_key=$2 AND m.thread_id=$3 '+
    'ORDER BY m.created_at ASC LIMIT 51'
  ):(
    'SELECT message_id AS id,sender AS "from",recipients AS "to",subject,'+
    'body_text AS text,html_only,created_at FROM enkyron_mail_local_messages '+
    'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 '+
    'ORDER BY created_at ASC LIMIT 51'
  );
  const rows=(await pool.query(query,[key,mailbox,thread])).rows;
  return {mailbox,thread_id:thread,items:rows.slice(0,50),
    has_more:rows.length>50,source:'local'};
}

export async function fetchAndCacheThread(pool,actor,input,{
  listMessages=mailMessages,replyCredentials,reviewSpam=false,notifySince
}={}){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  const after=input?.after??null;
  if(after!==null)requireUuid(after);
  const exists=(await pool.query(
    'SELECT thread_id,folder_key,provider_folder,last_message_at FROM enkyron_mail_local_threads WHERE workspace_key=$1 '+
    'AND mailbox_key=$2 AND thread_id=$3',[key,mailbox,thread])).rows[0];
  if(!exists)throw Error('Mail thread not yet indexed locally');
  const response=await listMessages(pool,actor,mailbox,thread,after);
  if(!response||!Array.isArray(response.items)||response.items.length>30
     ||(response.has_more===true&&!response.items.length))
    throw Error('Incomplete Resend Mail body page');
  const items=response.items;
  let matched=null;
  if(reviewSpam&&after===null&&response.has_more===false&&response.mailbox===mailbox&&
     response.thread_id===thread&&exists.folder_key==='spam'&&exists.provider_folder==='spam'){
    try{
      const {spamReplyId}=await import('./enkyron-mail-conversation.mjs');
      matched=await spamReplyId(pool,actor,mailbox,items,replyCredentials);
    }catch{ /* Missing provider evidence must never prevent caching or release Spam. */ }
  }
  const last=items.at(-1)?.id??null;
  if(response.has_more===true&&(!UUID.test(last)||last===after))
    throw Error('Resend Mail body cursor did not advance');
  // The legacy 112 preview column cannot hold long messages. When additive
  // archive 113 is installed, store an EXPLICIT placeholder pending the full
  // provider GET. Before 113, reject instead of pretending truncation is safe.
  const archiveReady=(await pool.query(
    "SELECT to_regclass('enkyron_mail_full_messages') IS NOT NULL AS ready"
  )).rows[0]?.ready===true;
  const changes=await withTransaction(pool,async client=>{
    const rules=after===null?activeRules(input.rules).filter(r=>r.mailbox===mailbox):[];
    // Lock destination folders before the thread, as for manual moves.
    const context=await prepareCacheRules(client,key,rules,items,keepSenders(input,mailbox));
    const threadRow=await lockLocalThread(client,key,mailbox,thread);
    if(!threadRow)throw Error("Mail thread no longer indexed locally");
    let rule;
    if(context&&threadRow.folder_key==='inbox'&&threadRow.provider_folder==='inbox'){
      const fresh=(await client.query(
        "SELECT subject FROM enkyron_mail_local_threads t WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 "+
        "AND NOT EXISTS (SELECT 1 FROM enkyron_mail_local_messages WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3) "+
        "AND NOT EXISTS (SELECT 1 FROM enkyron_mail_local_events WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND event_kind='thread_moved')",
        [key,mailbox,thread])).rows[0];
      if(fresh)rule=context.rules.find(r=>ruleMatches(r,fresh.subject||'',context.inbound));
    }
    const added=[];
    for(const item of items){
      const id=requireUuid(item.id);
      const original=String(item.text||'');
      if(original.length>20000&&!archiveReady)
        throw Error('Mail body exceeds local schema limit');
      const body=original.length>20000
        ?'[Full message exceeds preview limit; archival verification pending]'
        :original;
      const inserted=await client.query(
        'INSERT INTO enkyron_mail_local_messages '+
        '(workspace_key,mailbox_key,thread_id,message_id,sender,recipients,'+
        'subject,body_text,html_only,created_at) '+
        'VALUES($1,$2,$3,$4,$5,$6::jsonb,$7,$8,$9,$10) '+
        'ON CONFLICT(workspace_key,mailbox_key,message_id) DO NOTHING',
        [key,mailbox,thread,id,String(item.from||'').slice(0,254),
          JSON.stringify((item.to||[]).slice(0,20)),
          String(item.subject||'').slice(0,400),body,
          item.html_only===true,String(item.created_at||'').slice(0,64)]
      );
      if(inserted.rowCount===1)added.push(item);
    }
    if(matched){
      // Re-check after locking. A manual filing decision always wins.
      const moved=await client.query(
        `UPDATE enkyron_mail_local_threads SET folder_key='inbox',unread=true
         WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3
         AND folder_key='spam' AND provider_folder='spam' AND last_message_at=$4
         AND NOT EXISTS (SELECT 1 FROM enkyron_mail_local_events WHERE workspace_key=$1
           AND mailbox_key=$2 AND thread_id=$3 AND event_kind='thread_moved')
         AND EXISTS (SELECT 1 FROM enkyron_mail_local_messages WHERE workspace_key=$1
           AND mailbox_key=$2 AND thread_id=$3 AND message_id=$5)`,
        [key,mailbox,thread,exists.last_message_at,matched]);
      if(moved.rowCount===1){
        await audit(client,key,actor,'thread_moved',
          {source:'spam',target:'inbox',trigger:'reply_from_spam'},mailbox,thread);
        return {reopened:true,newly_unread:true};
      }
    }
    // Only newly inserted inbound messages can alert. The transaction lock
    // fixes the destination while applying rules and reopening Sent replies.
    const arrival=()=>{
      if(!Number.isSafeInteger(notifySince)||notifySince<=0||threadRow.provider_folder!=='inbox')return {};
      const now=Date.now();
      const fresh=added.filter(m=>m.direction==='inbound'&&String(m.from||'').trim()&&
        Date.parse(m.created_at)>=notifySince&&Date.parse(m.created_at)<=now)
        .sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at))[0];
      return fresh?{arrival:{mailbox,thread_id:thread,subject:String(fresh.subject||'').slice(0,160),
        timestamp:Date.parse(fresh.created_at)}}:{};
    };
    if(rule&&(context.inbound?added.includes(context.inbound):added.length>0)){
      if(rule.folder)await client.query('UPDATE enkyron_mail_local_threads SET folder_key=$4 '+
        'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3',[key,mailbox,thread,rule.folder]);
      await recordRule(client,key,actor,thread,rule);
      return {routed:true,routed_folder:rule.folder||null,...(!rule.folder&&threadRow.unread?arrival():{})};
    }
    // Sent has its own waiting-for-reply rules. Never undo local filing.
    if(threadRow.folder_key==='sent'){
      return await reopenWaitingThread(client,key,actor,mailbox,thread,threadRow,items)
        ? {reopened:true,...arrival()} : {};
    }
    if((threadRow.folder_key==='inbox'||threadRow.folder_key.startsWith('user_')) &&
        added.some(m=>m.direction==='inbound' && String(m.from||'').trim())){
      // Compare only against the history before this page. Avoid extra reads
      // on duplicate polls and never treat initial cache fill as a new reply.
      const previous=await client.query(
        'SELECT message_id,sender,created_at FROM enkyron_mail_local_messages '+
        'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 '+
        'AND message_id<>ALL($4::uuid[]) LIMIT 501',
        [key,mailbox,thread,added.map(m=>m.id)]);
      const marker=waitingMarker(previous.rows);
      if(marker && added.some(m=>String(m.from||'').trim() && newerInbound(marker,m))){
        const changed=await client.query(
          'UPDATE enkyron_mail_local_threads SET unread=TRUE '+
          'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND unread=FALSE',
          [key,mailbox,thread]);
        if(changed.rowCount===1)return {newly_unread:true,...(threadRow.folder_key==='inbox'?arrival():{})};
      }
    }
    return threadRow.folder_key==='inbox'&&threadRow.unread?arrival():{};
  });
  const local=await localMailMessages(pool,actor,{mailbox,thread_id:thread});
  return {...local,has_more:response.has_more===true,
    next_after:response.has_more===true?last:null,
    cached_page_messages:items.length,...changes};
}
// One page of explicit local conversations. Never interpret a search, wildcard,
// provider folder or saved draft as a list of write targets.
function batchFolder(value){
  const folder=requireFolderKey(value);
  if(!PROVIDER.includes(folder) && !folder.startsWith('user_'))
    throw Error('Unsupported batch folder');
  return folder;
}

async function moveLocalBatch(pool,actor,moves){
  const key=scope(actor);
  if(!Array.isArray(moves)||!moves.length||moves.length>50)
    throw Error('Select 1 to 50 conversations');
  const ids=new Set(), folders=new Set(), mailboxes=new Set();
  const ordered=moves.map(item=>{
    const {mailbox,thread}=checkTarget(item);
    const source=batchFolder(item.source), target=batchFolder(item.folder);
    const id=mailbox+'/'+thread;
    if(ids.has(id)||source===target)throw Error('Invalid batch selection');
    if(item.version!==undefined &&
       (typeof item.version!=='string'||!/^\d{1,10}$/.test(item.version)))
      throw Error('Invalid batch version');
    ids.add(id);
    mailboxes.add(mailbox);
    for(const name of [source,target])if(name.startsWith('user_'))folders.add(name);
    return {mailbox,thread,source,target,id,version:item.version};
  }).sort((a,b)=>a.id.localeCompare(b.id));
  return withTransaction(pool,async c=>{
    for(const box of [...mailboxes].sort())await ensureMailReadAccess(c,key,box);
    for(const folder of [...folders].sort()){
      const result=await c.query(
        'SELECT folder_key FROM enkyron_mail_local_folders WHERE workspace_key=$1 AND folder_key=$2 FOR SHARE',
        [key,folder]);
      if(!result.rows.length)throw Error('Local Mail folder not found');
    }
    const undo=[];
    for(const {mailbox,thread,source,target,version} of ordered){
      // Refuse stale moves. An undo also checks the exact row version written
      // by the original transaction, even after a round trip to the same folder.
      const {rows}=await c.query(
        'UPDATE enkyron_mail_local_threads SET folder_key=$5 '+
        'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND folder_key=$4 '+
        'AND ($6::text IS NULL OR xmin::text=$6) RETURNING xmin::text AS version',
        [key,mailbox,thread,source,target,version??null]);
      if(rows.length!==1)throw Error('Conversation changed. Refresh local Mail.');
      await audit(c,key,actor,'thread_moved',{source,target,batch:true},mailbox,thread);
      undo.push({mailbox,thread_id:thread,source:target,folder:source,version:rows[0].version});
    }
    return {moved:true,count:undo.length,undo,provider_unchanged:true};
  });
}

// One explicit local conversation, with the same ACL and lock order as batch filing.
async function applyQuickStep(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  const source=batchFolder(input.source);
  const step=input.quick_step;
  if(!step||typeof step!=='object'||Array.isArray(step)||
     Object.keys(step).some(k=>!['folder','label_id','flagged'].includes(k))||
     (step.flagged!==undefined&&step.flagged!==true))
    throw Error('Invalid Quick Step');
  const target=step.folder===undefined?source:batchFolder(step.folder);
  const label=step.label_id===undefined?null:requireUuid(step.label_id);
  if(step.folder!==undefined && target!=='archive' && !/^user_[a-f0-9]{32}$/.test(target))
    throw Error('Unsupported Quick Step folder');
  if(!label&&!step.flagged&&step.folder===undefined)throw Error('Empty Quick Step');
  return withTransaction(pool,async c=>{
    await ensureMailReadAccess(c,key,mailbox);
    if(target!==source&&target.startsWith('user_')){
      const folder=await c.query('SELECT folder_key FROM enkyron_mail_local_folders '+
        'WHERE workspace_key=$1 AND folder_key=$2 FOR SHARE',[key,target]);
      if(!folder.rows.length)throw Error('Quick Step folder missing');
    }
    if(label){
      const category=await c.query('SELECT label_id FROM enkyron_mail_local_labels '+
        'WHERE workspace_key=$1 AND label_id=$2 FOR SHARE',[key,label]);
      if(!category.rows.length)throw Error('Quick Step category missing');
    }
    const args=[key,mailbox,thread];
    const where=' WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3';
    const row=(await c.query('SELECT folder_key,flagged FROM enkyron_mail_local_threads'+
      where+' FOR UPDATE',args)).rows[0];
    if(!row||row.folder_key!==source)throw Error('Conversation changed. Refresh local Mail.');
    const flag=Boolean(step.flagged&&!row.flagged);
    if(flag||target!==source){
      await c.query('UPDATE enkyron_mail_local_threads SET folder_key=$4,flagged=$5'+where,
        [...args,target,flag||row.flagged]);
      if(flag)await audit(c,key,actor,'thread_flagged',{quick_step:true},mailbox,thread);
      if(target!==source)await audit(c,key,actor,'thread_moved',{source,target,quick_step:true},mailbox,thread);
    }
    if(label){
      const added=await c.query('INSERT INTO enkyron_mail_thread_labels '+
        '(workspace_key,mailbox_key,thread_id,label_id) VALUES($1,$2,$3,$4) '+
        'ON CONFLICT DO NOTHING RETURNING label_id',[...args,label]);
      if(added.rows.length)await audit(c,key,actor,'thread_labeled',{label_id:label,quick_step:true},mailbox,thread);
    }
    return {applied:true,provider_unchanged:true};
  });
}

export async function moveLocalThread(pool,actor,input){
  if(input && Object.hasOwn(input,'quick_step'))return applyQuickStep(pool,actor,input);
  if(input && Object.hasOwn(input,'moves'))return moveLocalBatch(pool,actor,input.moves);
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  const target=requireFolderKey(input?.folder);
  return withTransaction(pool,async c=>{
    if(target==="sent")return manuallyWaitForReply(c,key,actor,mailbox,thread);
    // Serialize moves with empty-folder deletion so mail cannot be left
    // referring to a folder concurrently removed by the operator.
    if(!SYSTEM.includes(target)){
      const row=(await c.query(
        'SELECT folder_key FROM enkyron_mail_local_folders '+
        'WHERE workspace_key=$1 AND folder_key=$2 FOR SHARE',[key,target]
      )).rows[0];
      if(!row)throw Error('Local Mail folder not found');
    }
    const changed=await c.query(
      'UPDATE enkyron_mail_local_threads SET folder_key=$4 WHERE workspace_key=$1 '+
      'AND mailbox_key=$2 AND thread_id=$3 AND folder_key<>$4 '+
      'RETURNING folder_key',[key,mailbox,thread,target]);
    if(changed.rowCount!==1)throw Error('Mail thread missing or already in folder');
    await audit(c,key,actor,'thread_moved',{target},mailbox,thread);
    return {moved:true,folder:target,provider_unchanged:true};
  });
}
// Read/unread state belongs to NEMORYTH, not to the mail provider.
// Schema 112 has no matching audit event_kind: never forge one. This remains
// a documented audit gap until an explicitly approved additive migration.
export async function setLocalThreadRead(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  if(typeof input.unread!=='boolean')throw Error('Invalid local Mail unread state');
  return withTransaction(pool,async client=>{
    const changed=await client.query(
      'UPDATE enkyron_mail_local_threads SET unread=$4 '+
      'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 '+
      'AND unread IS DISTINCT FROM $4 RETURNING unread',
      [key,mailbox,thread,input.unread]
    );
    if(changed.rowCount===0){
      const found=(await client.query(
        'SELECT unread FROM enkyron_mail_local_threads '+
        'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3',
        [key,mailbox,thread]
      )).rows[0];
      if(!found)throw Error('Mail thread not found');
      return {unread:found.unread,changed:false};
    }
    return {unread:input.unread,changed:true,provider_unchanged:true};
  });
}

// Flag is local-only and versioned by the already immutable Mail event log.
export async function flagLocalThread(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  if(typeof input.flagged!=='boolean')throw Error('Invalid local Mail flag');
  return withTransaction(pool,async client=>{
    const changed=await client.query(
      'UPDATE enkyron_mail_local_threads SET flagged=$4 '+
      'WHERE workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 '+
      'AND flagged IS DISTINCT FROM $4 RETURNING flagged',
      [key,mailbox,thread,input.flagged]
    );
    if(changed.rowCount===0){
      const found=(await client.query(
        'SELECT flagged FROM enkyron_mail_local_threads WHERE workspace_key=$1 '+
        'AND mailbox_key=$2 AND thread_id=$3',
        [key,mailbox,thread]
      )).rows[0];
      if(!found)throw Error('Mail thread not found');
      return {flagged:found.flagged,changed:false};
    }
    await audit(client,key,actor,
      input.flagged?'thread_flagged':'thread_unflagged',
      {},mailbox,thread);
    return {flagged:input.flagged,changed:true};
  });
}
export async function localMailLabels(pool,actor){
  return {labels:(await pool.query(
    'SELECT label_id AS id,name FROM enkyron_mail_local_labels '+
    'WHERE workspace_key=$1 ORDER BY name ASC',[scope(actor)])).rows};
}
export async function createLocalLabel(pool,actor,input){
  const key=scope(actor),name=safeText(input?.name,50);
  if(!name)throw Error('Invalid local Mail label name');
  return withTransaction(pool,async c=>{
    const id=randomUUID();
    await c.query('INSERT INTO enkyron_mail_local_labels(workspace_key,label_id,name) '+
      'VALUES($1,$2,$3)',[key,id,name]);
    await audit(c,key,actor,'label_created',{label_id:id});
    return {id,name};
  });
}
export async function labelLocalThread(pool,actor,input){
  const key=scope(actor),{mailbox,thread}=checkTarget(input);
  const label=requireUuid(input?.label_id),checked=input?.applied;
  if(typeof checked!=='boolean')throw Error('Invalid local Mail label action');
  return withTransaction(pool,async c=>{
    const found=(await c.query('SELECT label_id FROM enkyron_mail_local_labels '+
      'WHERE workspace_key=$1 AND label_id=$2',[key,label])).rows[0];
    if(!found)throw Error('Local Mail label not found');
    const result=checked?await c.query(
      'INSERT INTO enkyron_mail_thread_labels '+
      '(workspace_key,mailbox_key,thread_id,label_id) VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING',
      [key,mailbox,thread,label]
    ):await c.query('DELETE FROM enkyron_mail_thread_labels WHERE '+
      'workspace_key=$1 AND mailbox_key=$2 AND thread_id=$3 AND label_id=$4',
      [key,mailbox,thread,label]);
    if(result.rowCount)await audit(c,key,actor,checked?'thread_labeled':'thread_unlabeled',
      {label_id:label},mailbox,thread);
    return {applied:checked,changed:Boolean(result.rowCount)};
  });
}
