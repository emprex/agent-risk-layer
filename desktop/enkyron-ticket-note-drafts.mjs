// ENK-TICKET-06 — drafts live in canonical PostgreSQL, not a secondary store.
// Drafts are private to the current local OS operator and are never added to
// the immutable Work Notes or audit events until the human saves a real note.
import {requireTicketId,localWorkNoteOperator,MAX_NOTE_LENGTH} from './enkyron-contract.mjs';

export function validateWorkNoteDraft(data) {
  if(!data || typeof data!=='object' || Array.isArray(data) ||
     Object.keys(data).some(key=>!['ticket_id','body','expected_revision'].includes(key)))
    throw new Error('Invalid Work Note draft request');
  const ticketId=requireTicketId(data.ticket_id);
  if(typeof data.body!=='string' || data.body.length>MAX_NOTE_LENGTH ||
     /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(data.body))
    throw new Error('Work Note draft must not exceed 12000 characters or contain invalid controls');
  const revision=data.expected_revision??null;
  if(revision!==null && (!Number.isInteger(revision) || revision<1 || revision>2147483646))
    throw new Error('Invalid Work Note draft revision');
  return {ticketId,body:data.body,expectedRevision:revision};
}

export async function readWorkNoteDraft(pool,ticketId,actor) {
  const id=requireTicketId(ticketId);
  const operator=localWorkNoteOperator(actor);
  const result=await pool.query(
    'SELECT body,revision,updated_at FROM enkyron_ticket_note_drafts '+
    'WHERE ticket_id=$1 AND operator=$2',[id,operator]
  );
  const row=result.rows[0]||null;
  return {ticket_id:id, draft:row?{
    body:row.body,revision:Number(row.revision),updated_at:row.updated_at
  }:null};
}

export async function saveWorkNoteDraft(pool,data,actor) {
  const {ticketId,body,expectedRevision}=validateWorkNoteDraft(data);
  const operator=localWorkNoteOperator(actor);
  const client=await pool.connect();
  try {
    await client.query('BEGIN');
    const ticket=(await client.query(
      'SELECT status,archived_at FROM arl_workbench_tickets '+
      'WHERE id=$1 FOR UPDATE',[ticketId]
    )).rows[0];
    if(!ticket)throw new Error('Ticket not found');
    if(ticket.archived_at || ticket.status==='closed')
      throw new Error('Closed or archived tickets cannot store new Work Note drafts');
    const previous=(await client.query(
      'SELECT revision FROM enkyron_ticket_note_drafts '+
      'WHERE ticket_id=$1 AND operator=$2 FOR UPDATE',[ticketId,operator]
    )).rows[0];
    const currentRevision=previous?Number(previous.revision):null;
    if(currentRevision!==expectedRevision)
      throw new Error('Work Note draft changed; refresh the ticket before overwriting');
    const row=previous?(await client.query(
      'UPDATE enkyron_ticket_note_drafts '+
      'SET body=$3,revision=revision+1,updated_at=NOW() '+
      'WHERE ticket_id=$1 AND operator=$2 '+
      'RETURNING revision,updated_at',
      [ticketId,operator,body]
    )).rows[0]:(await client.query(
      'INSERT INTO enkyron_ticket_note_drafts '+
      '(ticket_id,operator,body) VALUES ($1,$2,$3) '+
      'RETURNING revision,updated_at',
      [ticketId,operator,body]
    )).rows[0];
    await client.query('COMMIT');
    return {ticket_id:ticketId,saved:true,revision:Number(row.revision),
      updated_at:row.updated_at};
  } catch(error) {
    await client.query('ROLLBACK').catch(()=>{});
    throw error;
  } finally {
    client.release();
  }
}
