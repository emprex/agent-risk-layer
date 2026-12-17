/*
 * ENKYRON M03-D: prepare an exact professional email payload.
 * Pure functions only. No database, no network, no Resend submission.
 */
import {createHash} from 'node:crypto';
import {
  mailAddress,validateRecipientGroups
} from './enkyron-mail-recipient-policy.mjs';

const SENDERS=Object.freeze({
  direction:'guillaume.strohecker@agentrisklayer.com',
  support:'support@agentrisklayer.com'
});

export function prepareProfessionalMailPayload(draft, styles){
  if(!draft||typeof draft!=='object'||Array.isArray(draft))
    throw Error('M03 invalid draft');

  const from=SENDERS[draft.mailbox_key];
  if(!from)throw Error('M03 invalid sending mailbox');

  const recipients=validateRecipientGroups({
    to:draft.to_recipients,
    cc:draft.cc_recipients,
    bcc:draft.bcc_recipients
  });

  if(!draft.recipient_email||
      mailAddress(draft.recipient_email)!==recipients.to[0])
    throw Error('M03 primary recipient mismatch');

  const subject=draft.subject;
  const body=draft.body_text;

  if(typeof subject!=='string'||!subject.trim()||
      subject.length>200||/[\x00-\x1f\x7f]/.test(subject))
    throw Error('M03 invalid subject');

  if(typeof body!=='string'||!body.trim()||
      body.length>20000||
      /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(body))
    throw Error('M03 invalid message body');

  return {
    from,
    to:recipients.to,
    cc:recipients.cc,
    bcc:recipients.bcc,
    subject,
    text:body,
    ...mailPresentation(body, styles)
  };
}

export function professionalPayloadFingerprint(payload){
  const normalized=prepareProfessionalMailPayload({
    mailbox_key:Object.entries(SENDERS)
      .find(([,address])=>address===payload?.from)?.[0],
    recipient_email:payload?.to?.[0],
    to_recipients:payload?.to,
    cc_recipients:payload?.cc,
    bcc_recipients:payload?.bcc,
    subject:payload?.subject,
    body_text:payload?.text
  });

  if (payload.html !== undefined) normalized.html = payload.html;
  if (payload.attachments !== undefined) normalized.attachments = payload.attachments;
  if(payload.scheduled_at!==undefined){
    normalized.scheduled_at=payload.scheduled_at;
    normalized.scheduled_files=payload.scheduled_files;
  }
  return createHash('sha256')
    .update(JSON.stringify(normalized))
    .digest('hex');
}

// Positions are UTF-16 offsets into the saved text, matching QTextCursor.
// The editor cannot supply markup, arbitrary CSS or a hidden link target.
export function mailPresentation(text, styles) {
  if (styles === undefined) return {};
  const attachments = [];
  const html = formatMailText(text,styles,attachments);
  if (html.includes('\uFFFC')) throw Error('Missing inline image. Reinsert it before sending.');
  return attachments.length ? {text:text.replaceAll('\uFFFC','[Image]'),html,attachments} : {html};
}

export function formatMailText(text, runs, attachments=[]) {
  if (!Array.isArray(runs) || !runs.length || runs.length > 300)
    throw Error('Invalid email formatting');
  const fonts = ['', 'Arial', 'Georgia', 'Verdana', 'Courier New'];
  const sizes = [0, 10, 11, 12, 14, 16, 18, 24];
  const colors = ['', '#1565c0', '#00796b', '#873ea8', '#b32636', '#934700', '#475569'];
  const escape = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;')
    .replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
  const plain = s => escape(s).replace(/\r?\n/g,'<br>');
  let end = 0, html = '<div style="white-space:pre-wrap">';
  for (const run of runs) {
    if (Array.isArray(run) && run.length === 4 && run[2] === 'png') {
      const [a,b,,content] = run;
      if (!Number.isSafeInteger(a) || a < end || b !== a + 1 || text[a] !== '\uFFFC' ||
          typeof content !== 'string' || content.length > 350000 || attachments.length >= 4)
        throw Error('Invalid inline image');
      const bytes = Buffer.from(content,'base64');
      if (bytes.toString('base64') !== content || bytes.length < 45 ||
          bytes.subarray(0,16).toString('hex') !== '89504e470d0a1a0a0000000d49484452' ||
          bytes.readUInt32BE(16) < 1 || bytes.readUInt32BE(16) > 640 ||
          bytes.readUInt32BE(20) < 1 || bytes.readUInt32BE(20) > 640 ||
          bytes.subarray(-12).toString('hex') !== '0000000049454e44ae426082')
        throw Error('Invalid inline PNG');
      const id = 'img-' + a + '-' + createHash('sha256').update(bytes).digest('hex');
      attachments.push({filename:'image-'+attachments.length+'.png',content,content_id:id,content_type:'image/png'});
      html += plain(text.slice(end,a)) + '<img alt="Image" style="max-width:100%;height:auto" src="cid:'+id+'">';
      end = b;
      continue;
    }

    if (!Array.isArray(run) || run.length !== 6 || !run.every(Number.isSafeInteger))
      throw Error('Invalid email style');
    const [a,b,bits,font,size,color] = run;
    if (a < end || b <= a || b > text.length || bits < 0 || bits > 7 ||
        !Object.hasOwn(fonts,font) || !Object.hasOwn(sizes,size) || !Object.hasOwn(colors,color) ||
        [a,b].some(p => /[\uDC00-\uDFFF]/.test(text.charAt(p))))
      throw Error('Invalid email style range');
    const css = [];
    if (bits & 1) css.push('font-weight:bold');
    if (bits & 2) css.push('font-style:italic');
    if (bits & 4) css.push('text-decoration:underline');
    if (font) css.push('font-family:' + fonts[font]);
    if (size) css.push('font-size:' + sizes[size] + 'pt');
    if (color) css.push('color:' + colors[color]);
    const value = text.slice(a,b);
    let body = plain(value);
    if ((bits & 4) && /^https:\/\/[^\s<>"\\]+$/.test(value)) {
      const url = new URL(value);
      if (url.username || url.password) throw Error('Invalid link');
      body = '<a href="' + escape(value) + '">' + body + '</a>';
    }
    html += plain(text.slice(end,a)) + '<span style="' + css.join(';') + '">' + body + '</span>';
    end = b;
  }
  return html + plain(text.slice(end)) + '</div>';
}

// Only canonical UTC instants from the explicit scheduling review are accepted.
export function validateSchedule(value,now=Date.now()){
  if(value===undefined)return;
  const at=typeof value==='string'?Date.parse(value):NaN;
  if(!Number.isFinite(at)||new Date(at).toISOString()!==value||
     at-now<60000||at-now>30*86400000)
    throw Error('Choose a UTC delivery time from one minute to 30 days ahead');
}

export function scheduleDetails(files){
  return files.map(({filename,content})=>({filename,
    sha256:createHash('sha256').update(content,'base64').digest('hex')}));
}
