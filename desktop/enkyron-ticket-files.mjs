import {createHash,randomUUID} from 'node:crypto';
import {requireTicketId} from './enkyron-contract.mjs';
const digest=b=>createHash('sha256').update(b).digest('hex');
const columns='id,filename,sha256,octet_length(content) AS size,added_by,added_at';
const limit=10*1024*1024;
function check(ok){if(!ok)throw Error('Invalid ticket attachment');}

export async function storeFiles(client,id,files){
  requireTicketId(id);
  check(Array.isArray(files)&&files.length>0&&files.length<=8);
  const ticket=(await client.query('SELECT status,archived_at FROM public.arl_workbench_tickets WHERE id=$1 FOR UPDATE',[id])).rows[0];
  if(!ticket || ticket.archived_at || ticket.status==='closed')throw Error('Reopen closed or archived ticket before attaching documents');
  const saved=[];
  let total=0;
  for(const f of files){
    check(typeof f?.name==='string'&&f.name.length<=180&&f.name.trim()===f.name&&
      !/[\\/\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(f.name)&&
      /\.(html?|pdf|txt|md|csv|json|xml|png|jpe?g|webp|gif|eml|msg|docx?|xlsx?|pptx?|odt|ods|odp|zip)$/i.test(f.name));
    check(typeof f.data==='string'&&f.data.length<=Math.ceil(limit/3)*4);
    const bytes=Buffer.from(f.data,'base64');
    total+=bytes.length;
    check(bytes.length&&total<=limit&&bytes.toString('base64')===f.data&&digest(bytes)===f.sha256);
    const inserted=await client.query(
      'INSERT INTO public.enkyron_ticket_files(id,ticket_id,filename,sha256,content) VALUES($1,$2,$3,$4,$5) ON CONFLICT(ticket_id,sha256) DO NOTHING',
      [randomUUID(),id,f.name,f.sha256,bytes]);
    const row=(await client.query('SELECT '+columns+',content FROM public.enkyron_ticket_files WHERE ticket_id=$1 AND sha256=$2',[id,f.sha256])).rows[0];
    check(row&&row.content.equals(bytes));
    delete row.content;
    if(inserted.rowCount){
      const note='Attachment · '+row.filename+' · '+row.size+' bytes\nSHA-256 '+row.sha256+'\nDocument ID '+row.id;
      await client.query("INSERT INTO public.arl_workbench_notes(id,ticket_id,body,source_type,entered_by) VALUES($1,$2,$3,'manual',current_user)",[randomUUID(),id,note]);
      await client.query("INSERT INTO public.arl_workbench_ticket_events(id,ticket_id,event_type,detail,actor) VALUES($1,$2,'note_added',$3,current_user)",[randomUUID(),id,'Attachment '+row.id]);
      await client.query('UPDATE public.arl_workbench_tickets SET updated_at=now() WHERE id=$1',[id]);
    }
    saved.push({...row,added:inserted.rowCount===1});
  }
  return saved;
}

export async function ticketFiles(pool,action,p){
  const id=requireTicketId(p?.ticket_id);
  if(action==='ticket-files-list'){
    return {items:(await pool.query('SELECT '+columns+' FROM public.enkyron_ticket_files WHERE ticket_id=$1 ORDER BY added_at DESC,id',[id])).rows};
  }
  if(action==='ticket-files-get'){
    const row=(await pool.query('SELECT '+columns+',content FROM public.enkyron_ticket_files WHERE ticket_id=$1 AND id=$2',[id,requireTicketId(p.id)])).rows[0];
    check(row&&digest(row.content)===row.sha256);
    return {data:row.content.toString('base64'),sha256:row.sha256};
  }
  check(action==='ticket-files-add');
  const c=await pool.connect();
  try{
    await c.query('BEGIN');
    const items=await storeFiles(c,id,p.files);
    await c.query('COMMIT');
    return {items};
  }catch(e){await c.query('ROLLBACK');throw e}finally{c.release()}
}
