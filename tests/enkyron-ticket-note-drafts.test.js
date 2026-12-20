import test from 'node:test';
import assert from 'node:assert/strict';
import {
  validateWorkNoteDraft,readWorkNoteDraft,saveWorkNoteDraft
} from '../desktop/enkyron-ticket-note-drafts.mjs';

const ticketId='1111111a-2222-4333-8444-555555555555';
function fakePool({status='in_progress',archived=false,revision=null}={}) {
  const calls=[];
  let currentRevision=revision;
  let body=revision?'old text':null;
  const connection={
    async query(sql,args=[]){
      calls.push({sql,args});
      if(sql.includes('FROM arl_workbench_tickets'))return {
        rows:[{status,archived_at:archived?'today':null}]
      };
      if(sql.includes('FROM enkyron_ticket_note_drafts')&&sql.includes('FOR UPDATE'))
        return {rows:currentRevision===null?[]:[{revision:currentRevision}]};
      if(sql.startsWith('INSERT INTO enkyron_ticket_note_drafts')||
         sql.startsWith('UPDATE enkyron_ticket_note_drafts')) {
        currentRevision=(currentRevision??0)+1; body=args[2];
        return {rows:[{revision:currentRevision,updated_at:'2026-12-20T01:00:00Z'}]};
      }
      if(sql.startsWith('SELECT body,revision,updated_at FROM enkyron_ticket_note_drafts'))
        return {rows:currentRevision===null?[]:[{
          body,revision:currentRevision,updated_at:'2026-12-20T01:00:00Z'
        }]};
      return {rows:[]};
    },
    release(){calls.push({sql:'RELEASE'})}
  };
  return {...connection,calls,connect:async()=>connection};
}

test('draft validation rejects malformed requests, spoilers and forged revisions',()=>{
  const base={ticket_id:ticketId,body:'Analyst findings',expected_revision:null};
  assert.deepEqual(validateWorkNoteDraft(base),{
    ticketId,body:base.body,expectedRevision:null
  });
  for(const input of [
    {...base,ticket_id:'wrong'},
    {...base,body:'x'.repeat(12001)},
    {...base,body:'a\u0000b'},
    {...base,expected_revision:-1},
    {...base,expected_revision:0},
    {...base,expected_revision:1.2},
    {...base,operator:'forged'}
  ])assert.throws(()=>validateWorkNoteDraft(input));
});

test('first draft save is transactional; subsequent save requires exact revision',async()=>{
  const db=fakePool();
  const request={ticket_id:ticketId,body:'First version',expected_revision:null};
  const saved=await saveWorkNoteDraft(db,request,'local-operator');
  assert.equal(saved.saved,true);
  assert.equal(saved.revision,1);
  assert.equal(db.calls.at(-2).sql,'COMMIT');
  const read=await readWorkNoteDraft(db,ticketId,'local-operator');
  assert.equal(read.draft.body,'First version');
  const changed=await saveWorkNoteDraft(db,{
    ...request,body:'Second version',expected_revision:1
  },'local-operator');
  assert.equal(changed.revision,2);
  const history=db.calls.map(x=>x.sql).join(' ');
  assert.doesNotMatch(history,/INSERT INTO arl_workbench_notes|INSERT INTO arl_workbench_ticket_events/);
});

test('draft conflict, missing ticket and closed or archived refuse without writing',async()=>{
  const req={ticket_id:ticketId,body:'New text',expected_revision:null};
  for(const scenario of [
    {db:fakePool({revision:2}),pattern:/changed/},
    {db:fakePool({status:'closed'}),pattern:/Closed or archived/},
    {db:fakePool({archived:true}),pattern:/Closed or archived/}
  ]) {
    await assert.rejects(
      ()=>saveWorkNoteDraft(scenario.db,req,'local-operator'),scenario.pattern
    );
    assert.equal(scenario.db.calls.at(-2).sql,'ROLLBACK');
    assert.equal(
      scenario.db.calls.some(x=>/^UPDATE enkyron_ticket_note_drafts|^INSERT INTO enkyron_ticket_note_drafts/.test(x.sql)),
      false
    );
  }
  await assert.rejects(()=>readWorkNoteDraft(fakePool(),ticketId,'not a valid actor'));
});
