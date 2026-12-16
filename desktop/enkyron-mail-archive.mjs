// E04-05 / E04-06A: independent PostgreSQL archive within NEMORYTH.
// Resend remains transport; its HTML/attachments are NEVER executed or sent
// directly to Qt, and attachment bytes are never available to the operator
// until a separate, approved quarantine scanner and release gate exists.
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {mailEmailDetails} from './enkyron-mail-service.mjs';

const UUID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
function scope(actor){
  if(typeof actor!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(actor))
    throw Error('Invalid Mail operator');
  return 'local:'+actor;
}
function uuid(id){
  if(typeof id!=='string'||!UUID.test(id))throw Error('Invalid Mail identifier');
  return id;
}
function mailboxName(value){
  if(!['direction','support'].includes(value))throw Error('Invalid Mail mailbox');
  return value;
}
function boundedText(value,max=2097152){
  if(value===null||value===undefined)return null;
  if(typeof value!=='string'||Buffer.byteLength(value,'utf8')>max)
    throw Error('Archived content exceeds size limit');
  return value;
}
function recipients(value){
  if(!Array.isArray(value)||value.length>100
      ||value.some(x=>typeof x!=='string'||Buffer.byteLength(x,'utf8')>2048))
    throw Error('Malformed provider recipient list');
  return JSON.stringify(value);
}
export async function archiveSchemaReady(pool){
  const row=(await pool.query(
    "SELECT to_regclass('enkyron_mail_full_messages') IS NOT NULL AS full, "+
    "to_regclass('enkyron_mail_attachment_quarantine') IS NOT NULL AS attachments"
  )).rows[0];
  return row?.full===true&&row?.attachments===true;
}

export async function archiveNextMailBatch(pool,actor,input={},{
  getDetails=mailEmailDetails
}={}){
  const workspace=scope(actor);
  if(input&&typeof input==='object'&&input.mailbox!==undefined
      &&input.mailbox!=='all')mailboxName(input.mailbox);
  if(!(await archiveSchemaReady(pool)))
    return {available:false,archived:0,incomplete:0,failed:0,
      note:'Mail archive schema 113 not applied. Existing Inbox is unchanged.'};
  const selected=input?.mailbox||'all';
  // Small pages keep Resend GET calls bounded under native IPC timeouts.
  const candidates=(await pool.query(
    'SELECT m.mailbox_key,m.thread_id,m.message_id FROM enkyron_mail_local_messages m '+
    'LEFT JOIN enkyron_mail_full_messages a ON a.workspace_key=m.workspace_key '+
    'AND a.mailbox_key=m.mailbox_key AND a.message_id=m.message_id '+
    'WHERE m.workspace_key=$1 AND ($2::text=\'all\' OR m.mailbox_key=$2) '+
    'AND a.message_id IS NULL '+
    'ORDER BY m.cached_at ASC,m.mailbox_key,m.message_id LIMIT 4',
    [workspace,selected]
  )).rows;
  let archived=0,incomplete=0,failed=0,metadata=0;
  for(const row of candidates){
    let detail;
    try{
      detail=await getDetails(pool,actor,row.mailbox_key,
        String(row.thread_id),String(row.message_id));
      if(!detail||detail.id!==String(row.message_id)
          ||detail.mailbox!==row.mailbox_key
          ||detail.thread_id!==String(row.thread_id))
        throw Error('Provider archive message identity mismatch');
      const fullText=boundedText(detail.text);
      const fullHtml=boundedText(detail.html);
      const state=(detail.text===undefined&&detail.html===undefined)
          ||detail.attachments_known===false
        ?'incomplete':'body_captured';
      const list=Array.isArray(detail.attachments)?detail.attachments:[];
      if(list.length>100)throw Error('Archive attachment count exceeded');
      const seen=new Set();
      for(const item of list){
        uuid(item.id);
        if(seen.has(item.id))throw Error('Duplicate provider attachment');
        seen.add(item.id);
        boundedText(item.filename||'',512);
        boundedText(item.content_type||'',256);
        if(item.size!==null&&item.size!==undefined
            &&(!Number.isSafeInteger(item.size)||item.size<0||item.size>26214400))
          throw Error('Unsafe provider attachment size');
      }
      const sha=createHash('sha256').update(JSON.stringify([
        row.mailbox_key,String(row.message_id),detail.rfc_message_id||'',
        fullText,fullHtml,detail.from,detail.to,detail.cc,detail.bcc,detail.reply_to
      ])).digest('hex');
      const client=await pool.connect();
      try{
        await client.query('BEGIN');
        const saved=await client.query(
          'INSERT INTO enkyron_mail_full_messages '+
          '(workspace_key,mailbox_key,thread_id,message_id,rfc_message_id,'+
          'direction,sender,recipients,cc,bcc,reply_to,body_text_full,'+
          'body_html_inert,provider_sha256,archive_state) '+
          'VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,'+
          '$11::jsonb,$12,$13,$14,$15) '+
          'ON CONFLICT(workspace_key,mailbox_key,message_id) DO NOTHING',
          [workspace,row.mailbox_key,row.thread_id,row.message_id,
            boundedText(detail.rfc_message_id||'',998),
            ['inbound','outbound'].includes(detail.direction)
              ?detail.direction:'unknown',
            boundedText(detail.from||'',2048),
            recipients(detail.to||[]),recipients(detail.cc||[]),
            recipients(detail.bcc||[]),recipients(detail.reply_to||[]),
            fullText,fullHtml,sha,state]
        );
        for(const item of list){
          await client.query(
            'INSERT INTO enkyron_mail_attachment_quarantine '+
            '(workspace_key,mailbox_key,message_id,attachment_id,'+
            'original_filename,content_type,declared_size,safety_state) '+
            "VALUES($1,$2,$3,$4,$5,$6,$7,'metadata_only') "+
            'ON CONFLICT(workspace_key,mailbox_key,message_id,attachment_id) DO NOTHING',
            [workspace,row.mailbox_key,row.message_id,item.id,
              item.filename||'',item.content_type||'',item.size??null]
          );
        }
        await client.query('COMMIT');
        if(saved.rowCount){
          if(state==='body_captured')archived++;
          else incomplete++;
          metadata+=list.length;
        }
      }catch(error){
        await client.query('ROLLBACK').catch(()=>{});
        throw error;
      }finally{client.release();}
    }catch{
      // Per-message failure never fabricates archived=true or deletes a
      // previously cached short body. The next explicitly bounded run retries.
      failed++;
    }
  }
  return {available:true,archived,incomplete,failed,attachments_metadata:metadata,
    more_pending:candidates.length===4,
    note:'Full content stored inert. Attachments metadata quarantined; bytes not yet retrieved or released.'};
}

// Internal-only storage primitive. A future authenticated Resend adapter must
// verify the provider message/attachment mapping BEFORE passing any bytes.
// Do not expose through the bridge; there is deliberately no release/open API.
export async function quarantineAttachmentBytes(pool,actor,input){
  const key=scope(actor),mailbox=mailboxName(input?.mailbox);
  const message=uuid(input?.message_id),attachment=uuid(input?.attachment_id);
  const bytes=input?.bytes;
  if(!Buffer.isBuffer(bytes)||bytes.length>26214400)
    throw Error('Invalid attachment quarantine bytes');
  const digest=createHash('sha256').update(bytes).digest('hex');
  if(input?.expected_sha256!==undefined&&
      (typeof input.expected_sha256!=='string'||
       !/^[0-9a-f]{64}$/.test(input.expected_sha256)||
       input.expected_sha256!==digest))
    throw Error('Attachment content digest mismatch');
  if(!(await archiveSchemaReady(pool)))throw Error('Mail archive schema 113 not applied');
  const client=await pool.connect();
  try{
    await client.query('BEGIN');
    const row=(await client.query(
      'SELECT declared_size,content_sha256,safety_state FROM '+
      'enkyron_mail_attachment_quarantine WHERE workspace_key=$1 '+
      'AND mailbox_key=$2 AND message_id=$3 AND attachment_id=$4 FOR UPDATE',
      [key,mailbox,message,attachment]
    )).rows[0];
    if(!row)throw Error('Attachment manifest not found in NEMORYTH');
    if(row.safety_state==='blocked')throw Error('Attachment is blocked');
    if(row.declared_size!==null&&Number(row.declared_size)!==bytes.length)
      throw Error('Attachment size differs from provider manifest');
    if(row.content_sha256!==null){
      if(row.content_sha256!==digest)
        throw Error('Attachment archive digest conflict');
      await client.query('COMMIT');
      return {quarantined:true,already_present:true,sha256:digest,
        size:bytes.length,safety_state:'quarantined_unscanned'};
    }
    if(row.safety_state!=='metadata_only')
      throw Error('Attachment quarantine state inconsistent');
    await client.query(
      'UPDATE enkyron_mail_attachment_quarantine SET '+
      "content_bytes=$5,content_sha256=$6,safety_state='quarantined_unscanned' "+
      'WHERE workspace_key=$1 AND mailbox_key=$2 AND message_id=$3 AND attachment_id=$4',
      [key,mailbox,message,attachment,bytes,digest]
    );
    await client.query('COMMIT');
    return {quarantined:true,already_present:false,sha256:digest,
      size:bytes.length,safety_state:'quarantined_unscanned'};
  }catch(e){await client.query('ROLLBACK').catch(()=>{});throw e;}
  finally{client.release();}
}

// Explicit operator read of one archived plain-text message. No provider GET,
// no untrusted HTML, attachments, credentials or content from other workspaces.
export async function readArchivedFullText(pool,actor,input={}){
  return readBody(pool,actor,input,false);
}

async function readBody(pool,actor,input,inline){
  const workspace=scope(actor),mailbox=mailboxName(input?.mailbox);
  const thread=uuid(input?.thread_id),message=uuid(input?.message_id);
  if(!(await archiveSchemaReady(pool)))
    return {available:false,reason:'Full mail archive schema 113 not applied'};
  const row=(await pool.query(
    'SELECT a.body_text_full AS text,a.archive_state,a.provider_sha256, '+
    "CASE WHEN a.archive_state='body_captured' AND octet_length(a.body_html_inert)<=2097152 "+
    "AND (length(a.body_html_inert)>20000 OR NULLIF(btrim(a.body_text_full),'') IS NULL) "+
    "THEN a.body_html_inert END AS html, "+
    'm.subject,m.sender AS "from",m.created_at '+
    'FROM enkyron_mail_local_messages m '+
    'JOIN enkyron_mail_full_messages a ON '+
    'a.workspace_key=m.workspace_key AND a.mailbox_key=m.mailbox_key '+
    'AND a.message_id=m.message_id AND a.thread_id=m.thread_id '+
    'WHERE m.workspace_key=$1 AND m.mailbox_key=$2 AND m.thread_id=$3 '+
    'AND m.message_id=$4 LIMIT 1',
    [workspace,mailbox,thread,message]
  )).rows[0];
  if(!row)throw Error('Archived Mail message not found');
  // Only this explicit read may convert archived HTML. Pass the body via
  // stdin, with no shell, provider credentials, browser or remote fetch.
  let extracted=false, markup="", images=false;
  if(row.archive_state==='body_captured' && typeof row.html==='string' &&
      (!row.text?.trim() || (row.html.length>20000 && row.text.length<=20000))){
    const script=fileURLToPath(new URL('./enkyron_mail_html.py',import.meta.url));
    const result=spawnSync('python3',['-I','-S','-B',script,...(inline?[inline==='images'?'--images':'--reader']:[])],{
      input:boundedText(row.html),encoding:'utf8',maxBuffer:inline?4194304:2097152,
      timeout:4000,killSignal:'SIGKILL',env:{PATH:process.env.PATH||'/usr/bin:/bin'}
    });
    if(result.status===0 && result.stdout?.trim()){
      const parsed=inline ? JSON.parse(result.stdout) : {text:result.stdout};
      images=parsed.images===true;
      if(inline==='images' && images)markup=parsed.markup;
      if(parsed.text.trim() && parsed.text.trim().length >= (row.text?.trim().length || 0)){
        row.text=parsed.text;
        extracted=true;
        if(inline)markup=parsed.markup;
      }
    }else if(!row.text?.trim()){
      return {available:false,reason:'No readable archived text'};
    }
  }
  if(typeof row.text!=='string' || !row.text.trim()){
    if(inline && images)row.text='[No readable text. Images may contain the message.]';
    else return {available:false,reason:'Plain-text body not available in this archive'};
  }
  if(Buffer.byteLength(row.text,'utf8')>2097152)
    throw Error('Archived Mail text is larger than approved limit');
  return {available:true,mailbox,thread_id:thread,message_id:message,
    subject:row.subject,from:row.from,created_at:row.created_at,
    ...(images?{reader_images:true}:{}),
    ...(markup?{reader_markup:markup}:{}),
    text:row.text,archive_state:row.archive_state,sha256:row.provider_sha256,
    notice:extracted
      ? 'Text extracted from archived HTML. Images, scripts and active links omitted.'
      :row.archive_state==='body_captured'
      ?'Body captured in NEMORYTH; attachments are not certified archived.'
      :'Archive incomplete; verify source before relying on this content.'};
}

// Status only: neither HTML nor attachment bytes may exit this IPC boundary.
export async function mailArchiveStatus(pool,actor,input={}){
  const workspace=scope(actor),selected=input?.mailbox||'all';
  if(selected!=='all')mailboxName(selected);
  if(!(await archiveSchemaReady(pool)))return {available:false};
  const row=(await pool.query(
    'SELECT (SELECT count(*)::int FROM enkyron_mail_local_messages m '+
    'WHERE m.workspace_key=$1 AND ($2::text=\'all\' OR m.mailbox_key=$2)) AS cached,'+
    '(SELECT count(*)::int FROM enkyron_mail_full_messages f '+
    'WHERE f.workspace_key=$1 AND ($2::text=\'all\' OR f.mailbox_key=$2) '+
    "AND f.archive_state='body_captured') AS body_captured,"+
    '(SELECT count(*)::int FROM enkyron_mail_full_messages f '+
    'WHERE f.workspace_key=$1 AND ($2::text=\'all\' OR f.mailbox_key=$2) '+
    "AND f.archive_state='incomplete') AS incomplete,"+
    '(SELECT count(*)::int FROM enkyron_mail_attachment_quarantine q '+
    'WHERE q.workspace_key=$1 AND ($2::text=\'all\' OR q.mailbox_key=$2)) '+
    'AS quarantined_metadata',
    [workspace,selected]
  )).rows[0];
  return {available:true,...row,
    note:'Attachment metadata is not an archived attachment; scanner approval required.'};
}

// Enrich explicit reader requests only. Leave previews, replies, attachments
// and the archive untouched. Keep work bounded even in a very long thread.
export async function prepareMailReader(pool, actor, result, includeImages=false) {
  if (!Array.isArray(result?.items) || !UUID.test(result.thread_id) ||
      !['direction', 'support'].includes(result.mailbox)) return result;
  let remaining = 3;
  const items = result.items.slice();
  for (let i = Math.min(items.length, 50) - 1; i >= 0 && remaining; --i) {
    const m = items[i];
    if (m?.archive_state !== 'body_captured' || !UUID.test(m.id) ||
        !(m.preview_truncated || m.html_preview_truncated)) continue;
    remaining--;
    try {
      const body = await readBody(pool, actor, {
        mailbox:result.mailbox, thread_id:result.thread_id, message_id:m.id
      }, includeImages===true?'images':true);
      if (body.available && body.archive_state === 'body_captured' &&
          body.thread_id === result.thread_id && body.mailbox === result.mailbox &&
          body.message_id === m.id && body.text.trim()) {
        items[i] = {...m, ...(body.reader_images?{reader_images:true}:{}),
                    ...(body.reader_markup?{reader_markup:body.reader_markup}:{}),
                    reader_text:body.text.slice(0,120000),
                    reader_more:body.text.length>120000};
      }
    } catch {
      // A failed conversion must leave the original preview and manual reader intact.
    }
  }
  return {...result, items};
}
