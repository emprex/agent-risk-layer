// Read-only preparation of a company-linked commercial draft. Never send or save.
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const TOPICS=['MCP','agents','tools','APIs','authentication or authorization concepts'];
const SHARED=/^(?:general enquir(?:y|ies)|general inquiries|general business|shared company inbox|product support)$/i;

export function validateOutreachRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input)||
      Object.keys(input).some(k=>!['company_id','contact_id'].includes(k))||
      typeof input.company_id!=='string'||!UUID.test(input.company_id)||
      typeof input.contact_id!=='string'||!UUID.test(input.contact_id))
    throw new Error('CRM outreach requires an exact company and contact');
  return {company_id:input.company_id,contact_id:input.contact_id};
}
function identity(value,label){
  if(typeof value!=='string'||!value.trim()||value.length>160||/[\p{Cc}\p{Cf}]/u.test(value))
    throw new Error('CRM invalid outreach '+label);
  return value.trim();
}
function topicsFromReviewedNote(note){
  // Only the bounded vocabulary emitted by the deterministic qualifier is
  // reused. Never insert a free-form rationale or website content in an email.
  const match=typeof note==='string'&&note.match(/^The cited public material mentions ([^.\r\n]+)\./m);
  if(!match)return [];
  const topics=match[1].split(', ');
  return topics.length<=TOPICS.length&&new Set(topics).size===topics.length&&
    topics.every(topic=>TOPICS.includes(topic))?topics:[];
}
export async function prepareProspectOutreach(pool,input,actor){
  const req=validateOutreachRequest(input);
  if(typeof actor!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(actor))
    throw new Error('CRM invalid outreach operator');
  const row=(await pool.query(
    'SELECT co.id AS company_id,co.name AS company_name,co.relationship_state AS company_state, '
    +'c.id AS contact_id,c.full_name,c.job_title,c.email,c.relationship_state AS contact_state,c.marketing_permission, '
    +'(SELECT l.review_note FROM enkyron_crm_prospect_links l '
    +'WHERE l.workspace_key=co.workspace_key AND l.company_id=co.id '
    +'ORDER BY l.linked_at DESC,l.id DESC LIMIT 1) AS review_note '
    +'FROM enkyron_crm_companies co JOIN enkyron_crm_contacts c '
    +'ON c.workspace_key=co.workspace_key AND c.company_id=co.id '
    +'WHERE co.workspace_key=$1 AND co.id=$2 AND c.id=$3',
    ['local:'+actor,req.company_id,req.contact_id]
  )).rows[0];
  if(!row||row.company_id!==req.company_id||row.contact_id!==req.contact_id||
    row.company_state!=='prospect'||row.contact_state==='inactive')
    throw new Error('CRM active prospect/contact not found in this workspace');
  if(!['unknown','opt_in'].includes(row.marketing_permission))
    throw new Error('CRM outreach refused by contact marketing preference');
  const email=typeof row.email==='string'?row.email.trim():'';
  if(email.length>254||!/^[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+$/.test(email)||/[\p{Cc}\p{Cf}]/u.test(email))
    throw new Error('CRM outreach requires a recorded professional email');
  const company=identity(row.company_name,'company name'),name=identity(row.full_name,'contact name');
  const topics=topicsFromReviewedNote(row.review_note);
  const shared=SHARED.test(name)||SHARED.test(row.job_title||'');
  const greeting=shared?'Hello '+company+' team,':'Hello '+name+',';
  const intro=topics.length
    ?'Our review of public material for '+company+' noted references to '+topics.join(', ')+'.'
    :'I wanted to ask whether independent AI-agent security assessment might be relevant to '+company+'.';
  const scope=topics.includes('MCP')||topics.includes('agents')
    ?'For agent and MCP integrations, we can evaluate tool permissions, authorization boundaries, credential handling and runtime accountability within an agreed scope.'
    :'If your products use AI agents or tool integrations, we can evaluate permission boundaries, authorization and runtime accountability within an agreed scope.';
  const body=[greeting,intro,
    'AgentRiskLayer provides independent, human-led AI-agent security assessments. '+scope,
    'Would you be open to a short introductory conversation to see whether this could be useful for your team?',
    'If this is not relevant, please let me know and I will not follow up.',
    // The desktop editor owns the sender's signature, including its logo.
    'Kind regards,'
  ].join('\n\n');
  return {available:true,draft:{company_id:row.company_id,recipient_contact_id:row.contact_id,
    company_name_at_creation:company,recipient_email:email,mailbox_key:'direction',
    subject:('Independent AI-agent security assessment — '+company).slice(0,200),body_text:body},
    notice:'Unsent proposal. Confirm recipient, commercial contact basis, content and attachments before sending.'};
}
