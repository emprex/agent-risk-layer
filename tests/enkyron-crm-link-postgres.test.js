import test from 'node:test';
import assert from 'node:assert/strict';
import pg from 'pg';
import { randomUUID } from 'node:crypto';
import { previewProspectLink,associateProspect } from '../desktop/enkyron-crm-link.mjs';
import { createCompany } from '../desktop/enkyron-crm.mjs';

const url=process.env.ARL_CI_POSTGRES_URL||'';
function safeUrl(){
  assert.equal(process.env.CI,'true','Only disposable CI PostgreSQL is permitted');
  const parsed=new URL(url);
  assert.equal(parsed.hostname,'127.0.0.1');
  assert.equal(parsed.pathname,'/arl_ci');
  assert.equal(parsed.username,'arl_ci');
  assert.equal(parsed.password,'synthetic-ci-only');
  return url;
}
const rationale='Reviewed the synthetic research source and confirmed its company association.';
test('real CI PostgreSQL: explicit review, no duplicate company and immutable provenance', {
  skip:!url && 'Only disposable CI PostgreSQL permitted', timeout:45_000
},async()=>{
  const pool=new pg.Pool({connectionString:safeUrl(),max:2});
  const operator='ci-operator';
  try{
    await pool.query(
      "INSERT INTO users(id,email,password_hash,created_at) VALUES($1,$2,$3,$4)",
      ['usr_enkyron_link_ci','enkyron-link-ci@example.invalid','synthetic-only',new Date().toISOString()]
    );
    const now=new Date().toISOString();
    for(const [id,name,website] of [
      ['lead_link_ci_1','Prospect CI Unique','https://prospect-ci.example.invalid'],
      ['lead_link_ci_2','Prospect CI Unique','https://prospect-ci.example.invalid'],
      ['lead_link_ci_3','Prospect CI Existing','https://known-ci.example.invalid']
    ]){
      await pool.query(
        'INSERT INTO sales_prospects(id,company_name,website,created_by,source,created_at,updated_at) '
         +'VALUES ($1,$2,$3,$4,$5,$6,$7)',
        [id,name,website,'usr_enkyron_link_ci','synthetic-research',now,now]
      );
    }
    const priorContactCount=(await pool.query(
      'SELECT count(*)::int AS n FROM enkyron_crm_contacts'
    )).rows[0].n;
    const initial=(await pool.query(
      "SELECT id,company_name,website,updated_at FROM sales_prospects WHERE id LIKE 'lead_link_ci_%' ORDER BY id"
    )).rows;
    const first=await previewProspectLink(pool,'lead_link_ci_1',operator);
    assert.equal(first.available,true);
    assert.equal(first.linked,null);
    assert.deepEqual(first.matches,[]);
    const a=await associateProspect(pool,{
      prospect_id:'lead_link_ci_1',source_digest:first.source_digest,
      mode:'create',review_note:rationale,reviewed:true
    },operator);
    assert.equal(a.company_created,true);
    const after=await previewProspectLink(pool,'lead_link_ci_1',operator);
    assert.equal(after.linked.company_id,a.company_id);
    await assert.rejects(()=>associateProspect(pool,{
      prospect_id:'lead_link_ci_1',source_digest:first.source_digest,
      mode:'create',review_note:rationale,reviewed:true
    },operator),/already linked/);
    const second=await previewProspectLink(pool,'lead_link_ci_2',operator);
    assert.ok(second.matches.some(x=>x.id===a.company_id));
    await assert.rejects(()=>associateProspect(pool,{
      prospect_id:'lead_link_ci_2',source_digest:second.source_digest,
      mode:'create',review_note:rationale,reviewed:true
    },operator),/possible duplicate/);
    const linked=await associateProspect(pool,{
      prospect_id:'lead_link_ci_2',source_digest:second.source_digest,
      mode:'existing',company_id:a.company_id,review_note:rationale,reviewed:true
    },operator);
    assert.equal(linked.company_created,false);
    const existing=await createCompany(pool,{
      name:'Prospect CI Existing',website:'https://known-ci.example.invalid'
    },operator);
    const third=await previewProspectLink(pool,'lead_link_ci_3',operator);
    assert.ok(third.matches.some(x=>x.id===existing.id));
    const link=await associateProspect(pool,{
      prospect_id:'lead_link_ci_3',source_digest:third.source_digest,
      mode:'existing',company_id:existing.id,review_note:rationale,reviewed:true
    },operator);
    assert.equal(link.company_id,existing.id);
    const other=await previewProspectLink(pool,'lead_link_ci_1','other-operator');
    assert.equal(other.linked,null);
    await assert.rejects(()=>associateProspect(pool,{
      prospect_id:'lead_link_ci_3',source_digest:third.source_digest,
      mode:'existing',company_id:existing.id,review_note:rationale,reviewed:true
    },'other-operator'),/company not found/);
    const count=(await pool.query(
      "SELECT count(*)::int AS n FROM enkyron_crm_prospect_links WHERE prospect_id LIKE 'lead_link_ci_%'"
    )).rows[0].n;
    assert.equal(count,3);
    const links=(await pool.query(
      "SELECT source_digest,review_note FROM enkyron_crm_prospect_links WHERE prospect_id='lead_link_ci_1'"
    )).rows;
    assert.equal(links[0].source_digest,first.source_digest);
    assert.equal(links[0].review_note,rationale);
    await assert.rejects(
      ()=>pool.query("DELETE FROM enkyron_crm_prospect_links WHERE prospect_id='lead_link_ci_1'"),
      /cannot be changed or deleted/
    );
    const final=(await pool.query(
      "SELECT id,company_name,website,updated_at FROM sales_prospects WHERE id LIKE 'lead_link_ci_%' ORDER BY id"
    )).rows;
    assert.deepEqual(final,initial,'historical prospect source rows must not be rewritten');
    assert.equal((await pool.query(
      'SELECT count(*)::int AS n FROM enkyron_crm_contacts'
    )).rows[0].n,priorContactCount);
  }finally{await pool.end();}
});

test('real CI PostgreSQL: consolidated review persists fields and rolls back on duplicate contact',{
  skip:!url && 'Only disposable CI PostgreSQL permitted',timeout:45_000
},async()=>{
  const pool=new pg.Pool({connectionString:safeUrl(),max:2});
  const suffix=randomUUID().slice(0,8),actor='ci-prospect-'+suffix;
  const user='usr_qualification_'+suffix, first='lead_qualification_'+suffix,
    second=first+'_duplicate';
  const now=new Date().toISOString();
  try{
    await pool.query('INSERT INTO users(id,email,password_hash,created_at) VALUES($1,$2,$3,$4)',
      [user,suffix+'@example.invalid','synthetic-only',now]);
    for(const id of [first,second]){
      await pool.query('INSERT INTO sales_prospects(id,company_name,created_by,source,created_at,updated_at) VALUES($1,$2,$3,$4,$5,$6)',
        [id,'Synthetic '+id,user,'synthetic-research',now,now]);
    }
    const preview=await previewProspectLink(pool,first,actor);
    const contact={full_name:'Synthetic Buyer',job_title:'CTO',email:suffix+'@example.invalid',phone:''};
    const input={prospect_id:first,source_digest:preview.source_digest,mode:'create',
      reviewed:true,review_note:rationale,company_name:'Synthetic '+suffix,
      website:'https://'+suffix+'.invalid',
      company_details:{legal_name:'Legal '+suffix,sector:'Software',city:'London',country:'UK'},
      contact};
    const saved=await associateProspect(pool,input,actor);
    const company=(await pool.query('SELECT legal_name,sector,city,country FROM enkyron_crm_companies WHERE id=$1',[saved.company_id])).rows[0];
    assert.deepEqual(company,input.company_details);
    const buyer=(await pool.query('SELECT company_id,full_name,marketing_permission,relationship_state FROM enkyron_crm_contacts WHERE id=$1',[saved.contact_id])).rows[0];
    assert.deepEqual(buyer,{company_id:saved.company_id,full_name:contact.full_name,
      marketing_permission:'unknown',relationship_state:'unverified'});
    const preview2=await previewProspectLink(pool,second,actor);
    await assert.rejects(()=>associateProspect(pool,{
      ...input,prospect_id:second,source_digest:preview2.source_digest,
      company_name:'Other '+suffix,website:'https://other-'+suffix+'.invalid',
      company_details:{legal_name:'Other Legal '+suffix}
    },actor),/possible duplicate contact/);
    const key='local:'+actor;
    for(const table of ['enkyron_crm_companies','enkyron_crm_contacts','enkyron_crm_prospect_links']){
      const count=(await pool.query('SELECT count(*)::int AS n FROM '+table+' WHERE workspace_key=$1',[key])).rows[0].n;
      assert.equal(count,1,table+' must contain only the committed record');
    }
    assert.equal((await previewProspectLink(pool,second,actor)).linked,null);
  }finally{await pool.end();}
});
