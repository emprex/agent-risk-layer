// ENKYRON SOC-03 — human-reviewed duplicate-to-primary link.
// This is an append-only documentary association. It neither closes a ticket
// nor grants incident authority. Evidence is operator-attested, not independently
// authenticated by a SIEM/EDR connector.
import {randomUUID} from 'node:crypto';
import {reviewDeskDuplicateEvidence} from './enkyron-ticket-intake.mjs';
import {requireTicketId} from './enkyron-contract.mjs';

const TOKEN=/^[A-Za-z0-9_.:-]{1,120}$/;
const SHA=/^[a-f0-9]{64}$/;
const USER=/^[A-Za-z0-9_.-]{1,80}$/;
const CONTROL=/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/;
function text(v,min,max,label){
  if(typeof v!=='string'||CONTROL.test(v)||v.trim().length<min||v.trim().length>max)
    throw Error('Duplicate link: invalid '+label);
  return v.trim();
}
export function validateDuplicateLinkRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input)||
    Object.keys(input).some(k=>![
      'primary_ticket_id','duplicate_ticket_id','source_event_id',
      'verified_owner_id','scope_digest','source_reference','rationale',
      'expected_primary_status','expected_duplicate_status','confirmed'
    ].includes(k)))throw Error('Duplicate link: invalid request');
  const primaryId=requireTicketId(input.primary_ticket_id);
  const duplicateId=requireTicketId(input.duplicate_ticket_id);
  if(primaryId===duplicateId)throw Error('Duplicate link: cannot link ticket to itself');
  const sourceEvent=text(input.source_event_id,1,120,'source event');
  const owner=text(input.verified_owner_id,1,120,'owner');
  const digest=text(input.scope_digest,64,64,'scope digest');
  if(!TOKEN.test(sourceEvent)||!TOKEN.test(owner)||!SHA.test(digest))
    throw Error('Duplicate link: unrecognised evidence identifiers');
  const reference=text(input.source_reference,12,500,'evidence reference');
  const rationale=text(input.rationale,30,1000,'human rationale');
  const statuses=new Set(['new','scoping','in_progress','waiting','pending_review','resolved']);
  if(!statuses.has(input.expected_primary_status)||
    !statuses.has(input.expected_duplicate_status)||input.confirmed!==true)
    throw Error('Duplicate link: current statuses and human confirmation required');
  return {primaryId,duplicateId,sourceEvent,owner,digest,reference,rationale,
    primaryStatus:input.expected_primary_status,duplicateStatus:input.expected_duplicate_status};
}
function linkedTicket(row){
  return {
    id:row.id,status:row.status,archived:!!row.archived_at,
    source_event_id:row.source_event_id,
    verified_owner_id:row.verified_owner_id,
    scope_digest:row.scope_digest
  };
}
/**
 * Save a verified-evidence *claim* only after a human checks an external
 * immutable source reference. There is no built-in provider verification.
 * Locks both rows, rejects changed status, cross-ticket mismatches, closed
 * or archived primaries, assessment-bound tickets and link chains.
 */
export async function recordDeskDuplicateLink(pool,input,actor,{uuid=randomUUID}={}){
  const data=validateDuplicateLinkRequest(input);
  if(typeof actor!=='string'||!USER.test(actor))throw Error('Duplicate link: invalid operator');
  const client=await pool.connect();
  try{
    await client.query('BEGIN');
    const ids=[data.primaryId,data.duplicateId].sort();
    const rows=(await client.query(
      'SELECT id,status,archived_at,assigned_to,target_kind,linked_project_id,'+
      'linked_assessment_id FROM arl_workbench_tickets WHERE id=ANY($1::text[]) '+
      'ORDER BY id FOR UPDATE',[ids]
    )).rows;
    if(rows.length!==2)throw Error('Duplicate link: both tickets must exist');
    const byId=new Map(rows.map(row=>[row.id,row]));
    const primary=byId.get(data.primaryId),duplicate=byId.get(data.duplicateId);
    if(!primary||!duplicate)throw Error('Duplicate link: wrong ticket identities');
    if(primary.status!==data.primaryStatus||duplicate.status!==data.duplicateStatus)
      throw Error('Duplicate link: ticket status changed; refresh first');
    if(primary.archived_at||duplicate.archived_at||
      primary.status==='closed'||duplicate.status==='closed')
      throw Error('Duplicate link: both tickets must be open');
    if([primary,duplicate].some(t=>t.target_kind==='git'||
        t.linked_project_id||t.linked_assessment_id))
      throw Error('Duplicate link: assessment-bound tickets require separate review');
    if(duplicate.assigned_to!==actor)
      throw Error('Duplicate link: duplicate must be assigned to current operator');
    const existing=(await client.query(
      'SELECT primary_ticket_id,duplicate_ticket_id FROM enkyron_ticket_duplicate_links '+
      'WHERE primary_ticket_id=ANY($1::text[]) OR duplicate_ticket_id=ANY($1::text[])',
      [ids]
    )).rows;
    if(existing.some(r=>r.duplicate_ticket_id===data.duplicateId))
      throw Error('Duplicate link: ticket already linked as duplicate');
    if(existing.some(r=>r.duplicate_ticket_id===data.primaryId))
      throw Error('Duplicate link: primary cannot itself be a duplicate');
    if(existing.some(r=>r.primary_ticket_id===data.duplicateId))
      throw Error('Duplicate link: duplicate is already a primary for other tickets');
    // Evidence values are human-attested. Neither title nor network IP alone
    // is accepted: source event, owner and scope must be exact and nonempty.
    const preview=reviewDeskDuplicateEvidence({
      primary:linkedTicket({...primary,source_event_id:data.sourceEvent,
        verified_owner_id:data.owner,scope_digest:data.digest}),
      duplicate:linkedTicket({...duplicate,source_event_id:data.sourceEvent,
        verified_owner_id:data.owner,scope_digest:data.digest})
    });
    if(!preview.eligible_for_human_review)
      throw Error('Duplicate link: conflicting ticket eligibility');
    const id=uuid();
    const result=(await client.query(
      'INSERT INTO enkyron_ticket_duplicate_links '+
      '(id,primary_ticket_id,duplicate_ticket_id,source_event_id,'+
      'verified_owner_id,scope_digest,source_reference,rationale,recorded_by) '+
      'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) '+
      'RETURNING id,primary_ticket_id,duplicate_ticket_id,recorded_at',
      [id,data.primaryId,data.duplicateId,data.sourceEvent,data.owner,
        data.digest,data.reference,data.rationale,actor]
    )).rows[0];
    if(!result)throw Error('Duplicate link: link not saved');
    await client.query('COMMIT');
    return {...result,saved:true,primary_status:primary.status,
      duplicate_status:duplicate.status,action:'LINK_ONLY',
      notice:'Documentary duplicate link saved. Neither ticket was closed or archived.'};
  }catch(error){
    await client.query('ROLLBACK').catch(()=>{});
    throw error;
  }finally{client.release();}
}
export async function readDeskDuplicateLink(pool,ticketId){
  const id=requireTicketId(ticketId);
  try{
    const rows=(await pool.query(
      'SELECT id,primary_ticket_id,duplicate_ticket_id,source_event_id,'+
      'verified_owner_id,scope_digest,source_reference,rationale,recorded_by,recorded_at '+
      'FROM enkyron_ticket_duplicate_links '+
      'WHERE primary_ticket_id=$1 OR duplicate_ticket_id=$1 ORDER BY recorded_at DESC LIMIT 100',
      [id]
    )).rows;
    return {available:true,items:rows};
  }catch(error){
    if(error?.code==='42P01')return {available:false,items:[],
      notice:'Duplicate-link migration 129 not installed. No records changed.'};
    throw error;
  }
}
