// Review a company reminder after a durably accepted outbound email.
// Uses existing company follow-up storage; never calls a mail provider.
import {createHash,randomUUID} from 'node:crypto';

const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const EMAIL=/^[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+$/;
export function validateOutreachFollowupRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input)||
    Object.keys(input).some(k=>!['draft_id','confirmed','expected_sha256'].includes(k))||
    typeof input.draft_id!=='string'||!UUID.test(input.draft_id)||
    typeof input.confirmed!=='boolean'||
    (input.confirmed?(typeof input.expected_sha256!=='string'||!/^[a-f0-9]{64}$/.test(input.expected_sha256)):
      Object.hasOwn(input,'expected_sha256')))
    throw Error('CRM invalid outreach follow-up review');
  return input;
}
const unavailable=reason=>({available:false,reason});
const fingerprint=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
// A stable identifier links this reminder to exactly one draft, even after
// completion or cancellation. Manual company reminders keep their normal UUIDs.
function reminderId(key,draftId){
  const h=fingerprint(['enkyron-outreach-followup-v1',key,draftId]);
  return `${h.slice(0,8)}-${h.slice(8,12)}-8${h.slice(13,16)}-8${h.slice(17,20)}-${h.slice(20,32)}`;
}
async function readProof(c,key,draftId,lock=false){
  const rows=(await c.query(
    'SELECT d.id,d.company_id,d.opportunity_id,d.mailbox_key,d.recipient_email, '+
    'd.to_recipients,d.cc_recipients,d.bcc_recipients,co.name AS company_name, '+
    'co.relationship_state AS company_state,s.provider_message_id,s.completed_at '+
    'FROM enkyron_crm_mail_drafts d JOIN enkyron_mail_send_attempts s '+
    'ON s.workspace_key=d.workspace_key AND s.draft_id=d.id '+
    'AND s.draft_revision=d.revision AND s.recipient_email=d.recipient_email '+
    'AND s.mailbox_key=d.mailbox_key JOIN enkyron_crm_companies co '+
    'ON co.workspace_key=d.workspace_key AND co.id=d.company_id '+
    "WHERE d.workspace_key=$1 AND d.id=$2 AND s.outcome='accepted'"+
    (lock?' FOR UPDATE OF co':''),[key,draftId]
  )).rows;
  return rows.length===1?rows[0]:null;
}
export async function reviewOutreachFollowup(pool,input,actor,{uuid=randomUUID}={}){
  const req=validateOutreachFollowupRequest(input);
  if(typeof actor!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(actor))
    throw Error('CRM invalid local operator');
  const key='local:'+actor,id=reminderId(key,req.draft_id);
  const c=await pool.connect();
  try{
    await c.query(req.confirmed?'BEGIN':'BEGIN READ ONLY');
    const work=async()=>{
      let proof=await readProof(c,key,req.draft_id);
      if(!proof||!UUID.test(proof.company_id||''))return unavailable('accepted_company_send_not_found');
      if(req.confirmed){
        // Same advisory key as existing confirmed-outreach opportunity sync.
        await c.query('SELECT pg_advisory_xact_lock(hashtext($1))',
          [key+':company-opportunity:'+proof.company_id]);
        const locked=await readProof(c,key,req.draft_id,true);
        if(!locked||locked.company_id!==proof.company_id)return unavailable('send_changed');
        proof=locked;
      }
      const email=proof.recipient_email;
      if(proof.id!==req.draft_id||proof.company_state!=='prospect'||proof.opportunity_id||
        proof.mailbox_key!=='direction'||!UUID.test(proof.provider_message_id||'')||
        typeof email!=='string'||email.length>254||!EMAIL.test(email)||/[\p{Cc}\p{Cf}]/u.test(email)||
        !Array.isArray(proof.to_recipients)||!Array.isArray(proof.cc_recipients)||!Array.isArray(proof.bcc_recipients)||
        proof.cc_recipients.length||proof.bcc_recipients.length||
        (proof.to_recipients.length&&(proof.to_recipients.length!==1||proof.to_recipients[0]!==email)))
        return unavailable('not_eligible_single_prospect_send');
      const contacts=(await c.query(
        'SELECT id,relationship_state,marketing_permission FROM enkyron_crm_contacts '+
        'WHERE workspace_key=$1 AND company_id=$2 AND lower(btrim(email))=lower($3) LIMIT 2'+
        (req.confirmed?' FOR SHARE':''),[key,proof.company_id,email]
      )).rows;
      if(contacts.length!==1||contacts[0].relationship_state==='inactive'||
        !['unknown','opt_in'].includes(contacts[0].marketing_permission))
        return unavailable('contact_no_longer_eligible');
      // Never create a second reminder alongside an existing opportunity,
      // even if it is closed, or alongside an existing open company reminder.
      const opportunities=(await c.query(
        'SELECT 1 FROM enkyron_crm_opportunities o WHERE o.workspace_key=$1 AND '+
        '(o.company_id=$2 OR EXISTS (SELECT 1 FROM enkyron_crm_prospect_links l '+
        'WHERE l.workspace_key=o.workspace_key AND l.prospect_id=o.prospect_id '+
        'AND l.company_id=$2)) LIMIT 1',[key,proof.company_id]
      )).rows;
      if(opportunities.length)return unavailable('existing_opportunity_preserved');
      const existing=(await c.query(
        'SELECT id FROM enkyron_crm_company_followups WHERE workspace_key=$1 AND '+
        "(id=$2 OR (company_id=$3 AND status='open')) LIMIT 1",[key,id,proof.company_id]
      )).rows;
      if(existing.length)return unavailable('existing_followup_preserved');
      const time=new Date(proof.completed_at);
      if(!proof.completed_at||!Number.isFinite(time.getTime()))return unavailable('invalid_send_time');
      const sentDay=time.toISOString().slice(0,10);
      const dueDay=new Date(Date.parse(sentDay+'T00:00:00Z')+7*86400000).toISOString().slice(0,10);
      if(!/^20\d\d-\d\d-\d\d$/.test(dueDay))return unavailable('invalid_due_date');
      const proposal={draft_id:req.draft_id,company_id:proof.company_id,company_name:proof.company_name,
        recipient_email:email,sent_date:sentDay,due_date:dueDay,
        action_text:`Review whether a reply arrived to the outreach submitted on ${sentDay} to ${email}. If no reply and contact is still appropriate, consider a follow-up email.`};
      const sha=fingerprint({...proposal,provider_message_id:proof.provider_message_id,contact_id:contacts[0].id});
      if(!req.confirmed)return {available:true,proposal,expected_sha256:sha};
      if(req.expected_sha256!==sha)return unavailable('proposal_changed');
      // Same two audited writes as manual company follow-up creation.
      await c.query('INSERT INTO enkyron_crm_company_followups '+
        '(id,workspace_key,company_id,action_text,due_date,created_by,updated_by) '+
        'VALUES($1,$2,$3,$4,$5,$6,$6)',[id,key,proposal.company_id,proposal.action_text,proposal.due_date,actor]);
      await c.query('INSERT INTO enkyron_crm_company_followup_events '+
        '(id,workspace_key,followup_id,version,event_type,new_action_text,new_due_date,new_status,actor_local) '+
        "VALUES($1,$2,$3,1,'created',$4,$5,'open',$6)",[uuid(),key,id,proposal.action_text,proposal.due_date,actor]);
      return {available:true,id,company_id:proposal.company_id,due_date:proposal.due_date,status:'open'};
    };
    const result=await work();
    await c.query('COMMIT');
    return result;
  }catch(error){
    await c.query('ROLLBACK').catch(()=>{});
    throw error;
  }finally{c.release();}
}
