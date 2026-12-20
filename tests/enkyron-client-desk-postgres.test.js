import test from 'node:test';
import assert from 'node:assert/strict';
import pg from 'pg';
import {createCompany} from '../desktop/enkyron-crm.mjs';
import {linkTicketToCompany,ticketLinkedCompany} from '../desktop/enkyron-crm-tickets.mjs';
import {recordTicketTriage} from '../desktop/enkyron-ticket-triage.mjs';
import {recordTicketAction} from '../desktop/enkyron-ticket-actions.mjs';
import {
  createDeskTicket, assignDeskTicket, listDeskTickets, updateDeskTicketStatus,
  archiveDeskTicket, restoreDeskTicket
} from '../desktop/enkyron-ticket-intake.mjs';
import {readWorkNoteDraft,saveWorkNoteDraft}
  from '../desktop/enkyron-ticket-note-drafts.mjs';

const url=process.env.ARL_CI_POSTGRES_URL || '';
function ephemeral() {
  assert.equal(process.env.CI,'true','CI isolation is mandatory');
  const u=new URL(url);
  assert.equal(u.hostname,'127.0.0.1');
  assert.equal(u.pathname,'/arl_ci');
  assert.equal(u.username,'arl_ci');
  assert.equal(u.password,'synthetic-ci-only');
  return url;
}
test('real temporary PostgreSQL round-trip: phone intake, assignment, closure, archival', {
  skip:!url && 'Only disposable GitHub Actions Postgres may be tested',
  timeout:45_000
},async()=>{
  const pool=new pg.Pool({connectionString:ephemeral(),max:2});
  try{
    const intake=await createDeskTicket(pool,{
      source:'phone',client_name:'CI Sample Company',
      contact_name:'Synthetic Caller',contact_phone:'0000 0000',
      contact_email:'caller@example.invalid',
      title:'Internal intake acceptance',
      request_text:'Synthetic request for Client Desk functionality.'
    },'ci-operator');
    assert.match(intake.ticket_number,/^ARL-\d{4}-\d+$/);
    const fetch=()=>pool.query(
      'SELECT * FROM arl_workbench_tickets WHERE id=$1',[intake.id]
    ).then(r=>r.rows[0]);
    const created=await fetch();
    assert.equal(created.status,'new');
    assert.equal(created.assigned_to,null);
    assert.equal(created.archived_at,null);
    assert.match(created.scope_text,/Telephone: 0000 0000/);
    await assignDeskTicket(pool,{ticket_id:intake.id,action:'self'},'ci-operator');
    assert.equal((await fetch()).assigned_to,'ci-operator');
    // Server-side My Tickets filter may only use the actual OS principal
    // supplied by the bridge, never an assignee injected by the UI.
    const own=await listDeskTickets(pool,intake.ticket_number,'ci-operator',{mineOnly:true});
    assert.ok(own.items.some(row=>row.id===intake.id && row.assigned_to==='ci-operator'));
    const other=await listDeskTickets(pool,intake.ticket_number,'different-operator',{mineOnly:true});
    assert.ok(!other.items.some(row=>row.id===intake.id));


    // ENK-05 integrated disposable-CI journey: real canonical company link,
    // human triage and scheduled work in the same exact ticket.
    const company=await createCompany(pool,{name:'CI Sample Company'},'ci-operator');
    const association=await linkTicketToCompany(pool,{
      company_id:company.id,ticket_id:intake.id,
      ticket_client_name_at_review:'CI Sample Company',
      review_note:'Operator checked the canonical company and exact source ticket ID before linking.',
      reviewed:true
    },'ci-operator');
    assert.equal(association.ticket_id,intake.id);
    assert.equal((await ticketLinkedCompany(pool,intake.id,'ci-operator')).link.company_id,company.id);
    assert.equal((await ticketLinkedCompany(pool,intake.id,'not-the-operator')).link,null);
    const triage=await recordTicketTriage(pool,{
      ticket_id:intake.id,request_type:'support_request',
      impact:'medium',urgency:'high',priority:'high',
      expected_latest_id:null,confirmed:true,
      review_note:'Human operator examined the synthetic request and assigned high priority.'
    },'ci-operator');
    assert.equal(triage.priority,'high');
    const action=await recordTicketAction(pool,{
      ticket_id:intake.id,action_id:null,expected_revision:null,
      title:'Call customer to confirm outcome',
      details:'Synthetic planning only, no external contact is performed.',
      due_on:'2026-11-16',state:'todo',
      rationale:'Schedule a human follow-up after the internal review.',
      confirmed:true
    },'ci-operator');
    assert.equal(action.ticket_id,intake.id);
    const prioritised=await listDeskTickets(pool,intake.ticket_number,'ci-operator',{mineOnly:true});
    const queueRecord=prioritised.items.find(row=>row.id===intake.id);
    assert.ok(queueRecord);
    assert.equal(queueRecord.priority,'high');
    assert.equal(queueRecord.next_action_title,'Call customer to confirm outcome');
    assert.equal(new Date(queueRecord.next_due_on).toISOString().slice(0,10),'2026-11-16');

    const transitions=['scoping','waiting','in_progress','pending_review','resolved','closed'];
    let previous='new';
    for(const status of transitions) {
      const humanCompletion=['resolved','closed'].includes(status);
      const input={ticket_id:intake.id,status};
      if(humanCompletion)Object.assign(input,{
        expected_status:previous,confirmed:true,
        review_note:'CI human operator reviewed the completed synthetic support work and closure evidence.'
      });
      const saved=await updateDeskTicketStatus(pool,input,'ci-operator');
      assert.equal(saved.from,previous);
      if(humanCompletion)assert.match(saved.event_id,/^[0-9a-f-]{36}$/);
      previous=status;
    }
    await assert.rejects(
      ()=>archiveDeskTicket(pool,{ticket_id:intake.id,reason:'short'},'ci-operator'),
      /Archive reason/
    );
    const closed=await fetch();
    assert.equal(closed.status,'closed');
    assert.equal(closed.archived_at,null);
    // Reopening is a separate consequential human decision: bare status
    // transition is denied under the same row lock and no event is added.
    await assert.rejects(
      ()=>updateDeskTicketStatus(pool,{
        ticket_id:intake.id,status:'in_progress'
      },'ci-operator'),/Reviewed ticket reopening/
    );
    const reopening=await updateDeskTicketStatus(pool,{
      ticket_id:intake.id,status:'in_progress',expected_status:'closed',
      confirmed:true,
      review_note:'The operator verified a newly reported synthetic request and reopened this ticket for follow-up.'
    },'ci-operator');
    assert.equal(reopening.from,'closed');
    assert.match(reopening.event_id,/^[0-9a-f-]{36}$/);
    await updateDeskTicketStatus(pool,{ticket_id:intake.id,status:'pending_review'});
    await updateDeskTicketStatus(pool,{
      ticket_id:intake.id,status:'resolved',expected_status:'pending_review',
      confirmed:true,
      review_note:'Operator confirmed that the reopened synthetic follow-up was handled and the outcome checked.'
    },'ci-operator');
    await updateDeskTicketStatus(pool,{
      ticket_id:intake.id,status:'closed',expected_status:'resolved',
      confirmed:true,
      review_note:'Reopened customer request is complete, independently checked and ready for closure.'
    },'ci-operator');
    const archived=await archiveDeskTicket(pool,{
      ticket_id:intake.id,reason:'Synthetic closed ticket retained for the audit history'
    },'ci-operator');
    assert.equal(archived.archived,true);
    const final=await fetch();
    assert.ok(final.archived_at);
    assert.equal(final.archived_by,'ci-operator');
    assert.equal(final.assigned_to,'ci-operator');
    const history=(await pool.query(
      'SELECT event_type,actor FROM arl_workbench_ticket_events WHERE ticket_id=$1 ORDER BY created_at,id',
      [intake.id]
    )).rows;
    assert.equal(history.filter(x=>x.event_type==='created').length,1);
    assert.equal(history.filter(x=>x.event_type==='assigned').length,1);
    assert.equal(history.filter(x=>x.event_type==='status_changed').length,10);
    assert.equal(history.filter(x=>x.event_type==='archived').length,1);
    assert.ok(history.every(x=>x.actor==='ci-operator'));
    await assert.rejects(
      ()=>updateDeskTicketStatus(pool,{ticket_id:intake.id,status:'in_progress'}),
      /Archived ticket/
    );
    const retained=(await pool.query(
      'SELECT COUNT(*)::int AS n FROM arl_workbench_ticket_events WHERE ticket_id=$1',
      [intake.id]
    )).rows[0].n;
    assert.equal(retained,13);
    // ENK-TICKET-09: archival is reversible only by the original operator.
    await assert.rejects(
      ()=>restoreDeskTicket(pool,{ticket_id:intake.id},'different-operator'),
      /Only the local operator/
    );
    assert.ok((await fetch()).archived_at);
    const restored=await restoreDeskTicket(pool,
      {ticket_id:intake.id},'ci-operator');
    assert.equal(restored.restored,true);
    assert.equal((await fetch()).archived_at,null);
    const archivedAgain=await archiveDeskTicket(
      pool,{ticket_id:intake.id},'ci-operator');
    assert.equal(archivedAgain.archive_reason,
      'Archived after recorded ticket closure');
    assert.ok((await fetch()).archived_at);
    const complete=(await pool.query(
      'SELECT event_type FROM arl_workbench_ticket_events WHERE ticket_id=$1',
      [intake.id]
    )).rows.map(row=>row.event_type);
    assert.equal(complete.filter(x=>x==='archived').length,2);
    assert.equal(complete.filter(x=>x==='restored').length,1);
    assert.equal(complete.length,15);
  }finally{await pool.end();}
});

test('ENK-TICKET-06 disposable PostgreSQL: recoverable drafts are not journal events', {
  skip:!url && 'Only disposable GitHub Actions Postgres may be tested',
  timeout:45_000
},async()=>{
  const pool=new pg.Pool({connectionString:ephemeral(),max:2});
  try {
    const created=await createDeskTicket(pool,{
      source:'manual',client_name:'Internal Synthetic Training',
      title:'Synthetic note draft recovery',
      request_text:'CI draft lifecycle without customer or security action.'
    },'ci-operator');
    const first=await readWorkNoteDraft(pool,created.id,'ci-operator');
    assert.equal(first.draft,null);
    const saved=await saveWorkNoteDraft(pool,{
      ticket_id:created.id,body:'Training notes, before saving as an official note',
      expected_revision:null
    },'ci-operator');
    assert.equal(saved.revision,1);
    const recovered=await readWorkNoteDraft(pool,created.id,'ci-operator');
    assert.match(recovered.draft.body,/Training notes/);
    const other=await readWorkNoteDraft(pool,created.id,'other-operator');
    assert.equal(other.draft,null);
    await assert.rejects(()=>saveWorkNoteDraft(pool,{
      ticket_id:created.id,body:'Stale window should not overwrite',
      expected_revision:null
    },'ci-operator'),/changed/);
    const second=await saveWorkNoteDraft(pool,{
      ticket_id:created.id,body:'Continued investigation and next actions',
      expected_revision:saved.revision
    },'ci-operator');
    assert.equal(second.revision,2);
    const count=(await pool.query(
      'SELECT COUNT(*)::int AS n FROM arl_workbench_notes WHERE ticket_id=$1',
      [created.id]
    )).rows[0].n;
    assert.equal(count,0);
    const events=(await pool.query(
      'SELECT event_type FROM arl_workbench_ticket_events WHERE ticket_id=$1',
      [created.id]
    )).rows.map(row=>row.event_type);
    assert.deepEqual(events,['created']);
  }finally {
    await pool.end();
  }
});
