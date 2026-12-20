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
      'primary_ticket_id','duplicate_ticket_id','primary_evidence',
      'duplicate_evidence','rationale',
      'expected_primary_status','expected_duplicate_status','confirmed'
    ].includes(k)))throw Error('Duplicate link: invalid request');
  const primaryId=requireTicketId(input.primary_ticket_id);
  const duplicateId=requireTicketId(input.duplicate_ticket_id);
  if(primaryId===duplicateId)throw Error('Duplicate link: cannot link ticket to itself');
  const evidence=(value,label)=>{
    if(!value||typeof value!=='object'||Array.isArray(value)||
      Object.keys(value).some(k=>![
        'source_event_id','verified_owner_id','scope_digest','source_reference'
      ].includes(k)))throw Error('Duplicate link: invalid '+label);
    const sourceEvent=text(value.source_event_id,1,120,label+' source event');
    const owner=text(value.verified_owner_id,1,120,label+' owner');
    const digest=text(value.scope_digest,64,64,label+' scope digest');
    if(!TOKEN.test(sourceEvent)||!TOKEN.test(owner)||!SHA.test(digest))
      throw Error('Duplicate link: invalid '+label+' evidence identifiers');
    return {source_event_id:sourceEvent,verified_owner_id:owner,scope_digest:digest,
      source_reference:text(value.source_reference,12,500,label+' source reference')};
  };
  const primaryEvidence=evidence(input.primary_evidence,'primary');
  const duplicateEvidence=evidence(input.duplicate_evidence,'duplicate');
  if(primaryEvidence.source_reference===duplicateEvidence.source_reference)
    throw Error('Duplicate link: independent ticket evidence references required');
  const rationale=text(input.rationale,30,1000,'human rationale');
  const statuses=new Set(['new','scoping','in_progress','waiting','pending_review','resolved']);
  if(!statuses.has(input.expected_primary_status)||
    !statuses.has(input.expected_duplicate_status)||input.confirmed!==true)
    throw Error('Duplicate link: current statuses and human confirmation required');
  return {primaryId,duplicateId,primaryEvidence,duplicateEvidence,rationale,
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
    // The independently supplied evidence records are human-attested; they
    // are not automatically verified against an external SIEM/EDR provider.
    // Compare exact source, verified owner and scope; never synthesize equality.
    const preview=reviewDeskDuplicateEvidence({
      primary:linkedTicket({...primary,...data.primaryEvidence}),
      duplicate:linkedTicket({...duplicate,...data.duplicateEvidence})
    });
    if(!preview.eligible_for_human_review)
      throw Error('Duplicate link: conflicting ticket eligibility');
    const id=uuid();
    const result=(await client.query(
      'INSERT INTO enkyron_ticket_duplicate_links '+
      '(id,primary_ticket_id,duplicate_ticket_id,source_event_id,'+
      'verified_owner_id,scope_digest,primary_source_reference,duplicate_source_reference,'+
      'rationale,recorded_by) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) '+
      'RETURNING id,primary_ticket_id,duplicate_ticket_id,recorded_at',
      [id,data.primaryId,data.duplicateId,data.primaryEvidence.source_event_id,
        data.primaryEvidence.verified_owner_id,data.primaryEvidence.scope_digest,
        data.primaryEvidence.source_reference,data.duplicateEvidence.source_reference,
        data.rationale,actor]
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
      'verified_owner_id,scope_digest,primary_source_reference,duplicate_source_reference,'+
      'rationale,recorded_by,recorded_at '+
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

/**
 * Close ONLY a previously linked duplicate, after a separate human-reviewed
 * resolution step. The primary remains open. Never bypass ordinary incident
 * resolution or independently certify source evidence.
 */
export function validateDuplicateClosureRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input)||
     Object.keys(input).some(k=>![
       'primary_ticket_id','duplicate_ticket_id','expected_duplicate_status',
       'review_note','confirmed'
     ].includes(k)))throw Error('Duplicate closure: invalid request');
  const primaryId=requireTicketId(input.primary_ticket_id);
  const duplicateId=requireTicketId(input.duplicate_ticket_id);
  if(primaryId===duplicateId||input.expected_duplicate_status!=='resolved'||
     input.confirmed!==true)throw Error('Duplicate closure: resolved status and human confirmation required');
  let reviewNote;
  try{reviewNote=text(input.review_note,30,500,'completion review');}
  catch{throw Error('Duplicate closure: invalid completion review');}
  return {primaryId,duplicateId,reviewNote};
}
export async function closeDeskLinkedDuplicate(pool,input,actor,{uuid=randomUUID}={}){
  const data=validateDuplicateClosureRequest(input);
  if(typeof actor!=='string'||!USER.test(actor))
    throw Error('Duplicate closure: invalid operator');
  const client=await pool.connect();
  try{
    await client.query('BEGIN');
    const rows=(await client.query(
      'SELECT id,status,assigned_to,archived_at FROM arl_workbench_tickets '+
      'WHERE id=ANY($1::text[]) ORDER BY id FOR UPDATE',
      [[data.primaryId,data.duplicateId].sort()]
    )).rows;
    if(rows.length!==2)throw Error('Duplicate closure: both tickets must exist');
    const byId=new Map(rows.map(x=>[x.id,x]));
    const primary=byId.get(data.primaryId),duplicate=byId.get(data.duplicateId);
    if(!primary||!duplicate||primary.archived_at||primary.status==='closed')
      throw Error('Duplicate closure: primary ticket must remain open');
    if(duplicate.archived_at||duplicate.status!=='resolved')
      throw Error('Duplicate closure: duplicate must be resolved and not archived');
    if(duplicate.assigned_to!==actor)
      throw Error('Duplicate closure: assign duplicate to current operator');
    const links=(await client.query(
      'SELECT id FROM enkyron_ticket_duplicate_links '+
      'WHERE primary_ticket_id=$1 AND duplicate_ticket_id=$2',
      [data.primaryId,data.duplicateId]
    )).rows;
    if(links.length!==1)throw Error('Duplicate closure: exact evidence link required');
    const eventId=uuid();
    await client.query(
      "UPDATE arl_workbench_tickets SET status='closed',updated_at=NOW() WHERE id=$1",
      [data.duplicateId]
    );
    await client.query(
      'INSERT INTO arl_workbench_ticket_events '+
      "(id,ticket_id,event_type,detail,actor) VALUES ($1,$2,'status_changed',$3,$4)",
      [eventId,data.duplicateId,
        'resolved -> closed\\nHuman duplicate closure review: '+data.reviewNote+
        '\\nPrimary ticket: '+data.primaryId+'\\nEvidence link: '+links[0].id,
        actor]
    );
    await client.query('COMMIT');
    return {ticket_id:data.duplicateId,from:'resolved',status:'closed',
      primary_ticket_id:data.primaryId,primary_status:primary.status,
      evidence_link_id:links[0].id,event_id:eventId};
  }catch(error){
    await client.query('ROLLBACK').catch(()=>{});
    throw error;
  }finally{client.release();}
}
