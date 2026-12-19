"""Reconstruct a readable local copy, never a raw MIME original."""
from datetime import datetime, timezone
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from enkyron_mail_html import archive_text


def clean(value):
    return re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+', ' ', value or '').strip()


def convert(row):
    msg = EmailMessage(policy=SMTP)
    msg['From'] = clean(row['sender'])
    for key, field in [('To', 'recipients'), ('Cc', 'cc'), ('Reply-To', 'reply_to')]:
        addresses = [clean(address) for address in row[field] or []]
        if addresses:
            msg[key] = ', '.join(addresses)
    msg['Subject'] = clean(row['subject'])
    original = clean(row['rfc_message_id']).strip('<>')
    if re.fullmatch(r'[^<>\s@]+@[^<>\s@]+', original):
        msg['Message-ID'] = '<' + original + '>'
    else:
        msg['Message-ID'] = '<' + row['id'] + '@arl.invalid>'
    try:
        date = datetime.fromisoformat(row['created_at'].replace('Z', '+00:00'))
        msg['Date'] = date if date.tzinfo else date.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError, OverflowError):
        pass
    msg['X-ENKYRON-Copy'] = 'Direction, reconstructed text only'
    text = (row['body'] or '').strip()
    if row['html'] and (not text or len(row['html']) > 20000):
        extracted = archive_text(row['html'])
        if len(extracted) > len(text):
            text = extracted
    if not text:
        text = '[No readable text. Check the original in Resend.]'
    if row['attachments']:
        text += '\n\n[Attachments omitted. Check the original message.]'
    msg.set_content(text, charset='utf-8', cte='base64')
    return msg.as_bytes()


if __name__ == '__main__':
    sys.stdout.buffer.write(convert(json.load(sys.stdin)))
