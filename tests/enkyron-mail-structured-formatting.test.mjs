import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {MAIL_FORMAT_LIMITS,tablePlainText,validateMailLink,renderMailFormatting}
  from '../desktop/enkyron-mail-formatting.mjs';
import {formatMailText,mailPresentation,prepareProfessionalMailPayload,
  professionalPayloadFingerprint} from '../desktop/enkyron-mail-professional-payload.mjs';

const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNQcGj4DwADRAHgMqq/hAAAAABJRU5ErkJggg==';
const cell = (text, runs = []) => ({text, runs});
const table = rows => {
  const text = tablePlainText(rows);
  return {text, runs: [[0, text.length, 'table', rows]]};
};
const draft = body_text => ({mailbox_key:'direction', recipient_email:'one@example.invalid',
  to_recipients:['one@example.invalid'],cc_recipients:[],bcc_recipients:[],
  subject:'Synthetic L04 test - never sent',body_text});

test('L04 legacy formatting remains byte-compatible with the former renderer', () => {
  assert.equal(formatMailText('A&B\nBold <x>', [[4, 12, 7, 1, 3, 1]]),
    '<div style="white-space:pre-wrap">A&amp;B<br><span style="font-weight:bold;font-style:italic;text-decoration:underline;font-family:Arial;font-size:12pt;color:#1565c0">Bold &lt;x&gt;</span></div>');
  const url = 'https://example.invalid/?a=1&b=2';
  assert.equal(formatMailText(url, [[0,url.length,4,0,0,0]]),
    '<div style="white-space:pre-wrap"><span style="text-decoration:underline"><a href="https://example.invalid/?a=1&amp;b=2">https://example.invalid/?a=1&amp;b=2</a></span></div>');
});

test('L04 plain payload and legacy fingerprint stay unchanged', () => {
  const payload = prepareProfessionalMailPayload(draft('Plain text'));
  assert.deepEqual(mailPresentation('Plain text', undefined), {});
  const expected = createHash('sha256').update(JSON.stringify(payload)).digest('hex');
  assert.equal(professionalPayloadFingerprint(payload), expected);
  assert.equal(payload.html, undefined);
});

test('L04 native-table wire format renders a real table and preserves the alternative', () => {
  const data = table([[cell('Product'),cell('Amount')], [cell('Audit'),cell('42')]]);
  const rendered = renderMailFormatting(data.text, data.runs);
  assert.equal((rendered.html.match(/<table /g) || []).length, 1);
  assert.equal((rendered.html.match(/<tr>/g) || []).length, 2);
  assert.equal((rendered.html.match(/<td /g) || []).length, 4);
  assert.match(rendered.html, /<tbody>/);
  assert.match(rendered.html, /Audit/);
  assert.equal(rendered.text, '| Product | Amount |\n| Audit | 42 |');
  assert.equal(rendered.changedText, false);
});

test('L04 empty cells, multiline Unicode and empty edge rows remain representable', () => {
  const data = table([[cell(''),cell('')], [cell('caf\u00e9\n\u4e2d\u6587 \ud83d\ude80'),cell('a | b')], [cell(''),cell('')]]);
  assert.equal(data.text.trim(), data.text);
  const result = renderMailFormatting(data.text,data.runs);
  assert.equal(result.text,data.text);
  assert.match(result.html, /caf\u00e9<br>\u4e2d\u6587 \ud83d\ude80/);
  assert.match(result.html, /<br><\/td>/);
});

test('L04 cell text is escaped, never interpreted as HTML, CSS or active markup', () => {
  const data = table([[cell('<script>evil()</script><img src="https://tracker.invalid/x">')]]);
  const {html} = renderMailFormatting(data.text,data.runs);
  assert.ok(!/<script|<img|onclick|style=".*url\(/.test(html));
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /&quot;https:\/\/tracker.invalid\/x&quot;/);
});

test('L04 table metadata cannot add, remove or secretly replace saved body text', () => {
  const data = table([[cell('approved')]]);
  for (const text of ['unapproved',data.text.replace('approved','tampered')]) {
    assert.throws(() => renderMailFormatting(text,[[0,text.length,'table',data.runs[0][3]]]), /match saved text/);
  }
  const rows = [[{text:'approved',runs:[],html:'<b>hidden</b>'}]];
  assert.throws(() => tablePlainText(rows), /cell/);
});

test('L04 table style runs preserve bold, fonts, colours and links', () => {
  const rows = [[cell('Bold', [[0,4,1,2,3,2]]),
    cell('Site', [[0,4,'link','https://example.invalid/',4,0,0,1]])]];
  const data = table(rows);
  const rendered = renderMailFormatting(data.text,data.runs);
  assert.match(rendered.html,/font-weight:bold;font-family:Georgia;font-size:12pt;color:#00796b/);
  assert.match(rendered.html,/<a href="https:\/\/example.invalid\/" title="https:\/\/example.invalid\/">Site<\/a>/);
  assert.equal(rendered.text, '| Bold | Site <https://example.invalid/> |');
});

test('L04 named links expose the exact target in text alternatives and fingerprints', () => {
  const body = 'Open the dossier';
  const first = prepareProfessionalMailPayload(draft(body), [[9,16,'link','https://example.invalid/a',4,0,0,1]]);
  const second = prepareProfessionalMailPayload(draft(body), [[9,16,'link','https://example.invalid/b',4,0,0,1]]);
  assert.equal(first.text,'Open the dossier <https://example.invalid/a>');
  assert.notEqual(professionalPayloadFingerprint(first), professionalPayloadFingerprint(second));
  assert.match(first.html,/href="https:\/\/example.invalid\/a"/);
});

test('L04 all link entry points reject active schemes, credentials and obfuscation', () => {
  for (const url of ['javascript:alert(1)','data:text/html,x','file:///tmp/a','http://example.invalid',
    '//example.invalid','https://user:password@example.invalid','https://example.invalid/\nfoo',
    'https://example.invalid/\\evil','https://example.invalid/%0d%0aX-Test:x',
    'https://example.invalid/\u202eevil','https://','https://example.invalid/" onclick="x']) {
    assert.throws(() => validateMailLink(url), /link/i, url);
    assert.throws(() => formatMailText('Link',[[0,4,'link',url,4,0,0,1]]), /link/i, url);
  }
  assert.equal(validateMailLink('https://example.invalid/a?x=1&y=2'), 'https://example.invalid/a?x=1&y=2');
});

test('L04 link labels cannot include paragraphs or missing inline images', () => {
  for (const text of ['x\ny','x\ry','\uFFFC','   ']) {
    assert.throws(() => formatMailText(text,[[0,text.length,'link','https://example.invalid',4,0,0,1]]));
  }
});

test('L04 table dimensions, rectangularity and depth are strictly bounded', () => {
  for (const rows of [[],[[]],[[cell('a')],[cell('a'),cell('b')]],
    Array.from({length:21},() => [cell('a')]),
    [Array.from({length:9},() => cell('a'))]]) {
    assert.throws(() => tablePlainText(rows), /dimensions/);
  }
  const inner = table([[cell('inner')]]);
  const outer = table([[cell(inner.text,inner.runs)]]);
  assert.throws(() => renderMailFormatting(outer.text,outer.runs), /nested tables/);
});

test('L04 aggregate run, cell and table budgets cannot be bypassed per cell', () => {
  const rows = Array.from({length:20}, () => [cell('ab',[[0,1,1,0,0,0],[1,2,2,0,0,0]])]);
  const one = table(rows);
  const text = Array(8).fill(one.text).join('\n');
  const runs = Array.from({length:8}, (_,i) => [i*(one.text.length+1),i*(one.text.length+1)+one.text.length,'table',rows]);
  assert.throws(() => renderMailFormatting(text,runs), /formatting/);
  const manyCells = table(Array.from({length:20},()=>Array.from({length:8},()=>cell(''))));
  const joined = [manyCells.text,manyCells.text,manyCells.text].join('\n');
  assert.throws(() => renderMailFormatting(joined,[0,1,2].map(i=>[
    i*(manyCells.text.length+1),i*(manyCells.text.length+1)+manyCells.text.length,'table',manyCells.runs[0][3]])), /cells/);
  const tiny=table([[cell('')]]);
  assert.throws(() => renderMailFormatting(Array(9).fill(tiny.text).join('\n'),Array.from({length:9},(_,i)=>[
    i*(tiny.text.length+1),i*(tiny.text.length+1)+tiny.text.length,'table',tiny.runs[0][3]])),/table/);
});

test('L04 UTF-16 ranges handle emoji and reject split surrogate pairs', () => {
  assert.match(formatMailText('\ud83d\ude80word', [[2,6,1,0,0,0]]), /\ud83d\ude80<span/);
  for (const range of [[1,2,1,0,0,0],[0,1,1,0,0,0]]) {
    assert.throws(() => formatMailText('\ud83d\ude80word',[range]),/range/);
  }
  assert.throws(() => formatMailText('\ud800',[[0,1,1,0,0,0]]), /text/);
  const data = table([[cell('\ud83d\ude80word', [[2,6,1,0,0,0]])]]);
  assert.match(renderMailFormatting(data.text,data.runs).html,/\ud83d\ude80<span/);
});

test('L04 top-level and nested images use distinct deterministic CID attachments', () => {
  const rows = [[cell('\uFFFC', [[0,1,'png',png]]),cell('\uFFFC', [[0,1,'png',png]])]];
  const t = table(rows);
  const text = '\uFFFC\n'+t.text;
  const runs = [[0,1,'png',png],[2,text.length,'table',rows]];
  const attachments = [];
  const rendered = renderMailFormatting(text,runs,attachments);
  assert.equal(attachments.length,3);
  assert.equal(new Set(attachments.map(x=>x.content_id)).size,3);
  assert.deepEqual(attachments.map(x=>x.filename),['image-0.png','image-1.png','image-2.png']);
  assert.match(attachments[1].content_id,/^img-4-/);
  assert.match(attachments[2].content_id,/^img-8-/);
  assert.equal(rendered.text,'[Image]\n| [Image] | [Image] |');
  for (const item of attachments) assert.ok(rendered.html.includes('cid:'+item.content_id));
});

test('L04 image budget is shared across table cells, and failed output is atomic', () => {
  const data = table([Array.from({length:5},()=>cell('\uFFFC',[[0,1,'png',png]]))]);
  const attachments=[];
  assert.throws(() => renderMailFormatting(data.text,data.runs,attachments),/image/);
  assert.deepEqual(attachments,[]);
  const bad=table([[cell('\uFFFC',[[0,1,'png','not base64']])]]);
  assert.throws(() => renderMailFormatting(bad.text,bad.runs),/PNG/);
});

test('L04 missing image metadata fails closed, including lost draft sidecars', () => {
  assert.throws(() => mailPresentation('Missing \uFFFC',undefined), /Missing inline image/);
  assert.throws(() => formatMailText('Missing \uFFFC',[[0,7,1,0,0,0]]),/Missing inline image/);
  const data=table([[cell('\uFFFC')]]);
  assert.throws(() => renderMailFormatting(data.text,data.runs),/Missing inline image/);
});

test('L04 malformed, unordered, overlapping and unknown run shapes are rejected', () => {
  for (const runs of [[],{},null,[[0,1,'html','<b>x</b>']],[[0,2,1,0,0,0],[1,2,2,0,0,0]],
    [[1,2,1,0,0,0],[0,1,1,0,0,0]],[[0,1,8,0,0,0]],[[0,1,1,-1,0,0]],[[0,1,1,0,99,0]],
    [[0,1,1,0,0,99]],[[0,1,1.5,0,0,0]],[[0,1,'link','https://example.invalid']],
    [[-1,1,1,0,0,0]],[[0,3,1,0,0,0]],[[0,0,1,0,0,0]]]) {
    assert.throws(()=>formatMailText('ab',runs));
  }
});

test('L04 formatting is JSON-round-trippable and does not mutate the stored sidecar', () => {
  const data=table([[cell('A',[[0,1,1,0,0,0]]),cell('site',[[0,4,'link','https://example.invalid',4,0,0,1]])]]);
  const serialized=JSON.stringify(data);
  const before=renderMailFormatting(data.text,data.runs);
  const saved=JSON.parse(serialized);
  assert.deepEqual(renderMailFormatting(saved.text,saved.runs),before);
  assert.equal(JSON.stringify(data),serialized);
});

test('L04 fingerprint covers table geometry even when flattened text is ambiguous', () => {
  const first=table([[cell('a | b')]]);
  const second=table([[cell('a'),cell('b')]]);
  assert.equal(first.text,second.text);
  const p1=prepareProfessionalMailPayload(draft(first.text),first.runs);
  const p2=prepareProfessionalMailPayload(draft(second.text),second.runs);
  assert.notEqual(professionalPayloadFingerprint(p1),professionalPayloadFingerprint(p2));
});

test('L04 long reviewed link alternatives remain bounded and can be fingerprinted', () => {
  const body='x'.repeat(19999)+'L';
  const href='https://example.invalid/'+ 'a'.repeat(100);
  const payload=prepareProfessionalMailPayload(draft(body),[[19999,20000,'link',href,4,0,0,1]]);
  assert.ok(payload.text.length>20000);
  assert.match(professionalPayloadFingerprint(payload),/^[a-f0-9]{64}$/);
  assert.throws(()=>prepareProfessionalMailPayload(draft('a'.repeat(20001))),/body/);
  assert.throws(()=>professionalPayloadFingerprint({...payload,text:'x'.repeat(MAIL_FORMAT_LIMITS.alternative+1)}),/body/);
});
