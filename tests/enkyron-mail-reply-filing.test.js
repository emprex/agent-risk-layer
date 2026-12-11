import test from 'node:test';
import assert from 'node:assert/strict';
import {waitingMarker,newerInbound} from '../desktop/enkyron-mail-reply-filing.mjs';
const a='11111111-1111-4111-8111-111111111111';
const b='22222222-2222-4222-8222-222222222222';
const c='33333333-3333-4333-8333-333333333333';
const first='2026-12-11T12:00:00Z',later='2026-12-11T12:01:00Z';
const from='client@example.invalid';
const source={message_id:a,sender:from,created_at:first};
test('reply uses the selected source; a newer cached inbound prevents filing',()=>{
  assert.ok(waitingMarker([source],a));
  assert.equal(waitingMarker([source,{message_id:b,sender:from,created_at:later}],a),null);
  assert.equal(waitingMarker([source],c),null);
  assert.equal(waitingMarker([{...source,created_at:''}],a),null);
});
test('a genuine later inbound reopens; own outbound and cached inbound do not',()=>{
  const marker=waitingMarker([source],a);
  assert.equal(newerInbound(marker,{id:b,from,direction:'inbound',created_at:later}),true);
  assert.equal(newerInbound(marker,{id:b,from,direction:'outbound',created_at:later}),false);
  assert.equal(newerInbound(marker,{id:b,from,direction:'unknown',created_at:later}),false);
  assert.equal(newerInbound(marker,{id:a,from,direction:'inbound',created_at:first}),false);
  assert.equal(newerInbound(marker,{id:c,from,direction:'inbound',created_at:first}),true);
  assert.equal(newerInbound(marker,{id:b,from,direction:'inbound',created_at:'invalid'}),false);
});
test('manual waiting uses the latest cached boundary and never reopens old history',()=>{
  const marker=waitingMarker([source,{message_id:b,sender:from,created_at:later}]);
  assert.equal(marker.watermark,'2026-12-11T12:01:00.000Z');
  assert.equal(newerInbound(marker,{id:a,from,direction:'inbound',created_at:first}),false);
  assert.equal(newerInbound(marker,{id:b,from,direction:'inbound',created_at:later}),false);
  assert.equal(newerInbound(marker,{id:c,from,direction:'inbound',created_at:'2026-12-11T12:02:00Z'}),true);
});
