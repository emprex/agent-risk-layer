/*
 * ENKYRON M03-D: prepare an exact professional email payload.
 * Pure functions only. No database, no network, no Resend submission.
 */
import {createHash} from 'node:crypto';
import {
  mailAddress,validateRecipientGroups
} from './enkyron-mail-recipient-policy.mjs';
import {renderMailFormatting,MAIL_FORMAT_LIMITS} from './enkyron-mail-formatting.mjs';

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
  // The reviewed text alternative may be longer than the canonical draft:
  // named links expose their HTTPS target and image placeholders become text.
  const text=payload?.text;
  if(typeof text!=='string'||!text.trim()||text.length>MAIL_FORMAT_LIMITS.alternative||
      /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(text))
    throw Error('M03 invalid message body');
  const normalized=prepareProfessionalMailPayload({
    mailbox_key:Object.entries(SENDERS)
      .find(([,address])=>address===payload?.from)?.[0],
    recipient_email:payload?.to?.[0],
    to_recipients:payload?.to,
    cc_recipients:payload?.cc,
    bcc_recipients:payload?.bcc,
    subject:payload?.subject,
    body_text:'Validated presentation'
  });
  normalized.text=text;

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

// UTF-16 offsets refer to the canonical saved text. Only enumerated styles,
// bounded PNGs, explicit HTTPS links and text-verified tables are accepted.
export function mailPresentation(text, styles) {
  if (styles === undefined) {
    if (text.includes('\uFFFC')) throw Error('Missing inline image. Reinsert it before sending.');
    return {};
  }
  const attachments = [];
  const rendered = renderMailFormatting(text,styles,attachments);
  return {...(rendered.changedText ? {text:rendered.text} : {}),
    html:rendered.html,...(attachments.length ? {attachments} : {})};
}

// Retained entry point for existing send/reply callers and regression tests.
export function formatMailText(text, runs, attachments=[]) {
  return renderMailFormatting(text,runs,attachments).html;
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
