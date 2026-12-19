"""Local reusable mail templates. No execution, network access or automatic sending."""
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

if __package__:
    from .enkyron_mail_format import validate_runs
else:
    from enkyron_mail_format import validate_runs

CATEGORIES = ("Commercial", "Support", "Follow-up", "Other")
VARIABLES = frozenset(("recipient_name", "recipient_email", "company_name", "sender_name"))
TOKEN = re.compile(r"\{\{([^{}]*)\}\}")
MAX_BODY = 100_000

def render_text(text, values):
    def substitute(match):
        name = match.group(1).strip()
        if name not in VARIABLES:
            raise ValueError("Unknown template variable: " + name[:80])
        value = values.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Missing template variable: " + name)
        return value
    return TOKEN.sub(substitute, text)

class TemplateLibrary:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else (
            Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
            / "enkyron" / "mail-templates.json")

    def list(self):
        if self.path.is_symlink():
            raise ValueError("Unsafe template storage")
        if not self.path.exists():
            return [
                dict(id="00000000000000000000000000000001", name="Introduction", category="Commercial", subject="Introduction", body="Hello,\n\nI would like to introduce our services and discuss your requirements.\n\n"),
                dict(id="00000000000000000000000000000002", name="Support acknowledgement", category="Support", subject="Support request", body="Hello,\n\nThank you for contacting us. We are reviewing your request and will follow up with further information.\n\n"),
                dict(id="00000000000000000000000000000003", name="Follow-up", category="Follow-up", subject="", body="Hello,\n\nI am following up on our previous conversation. Please let me know if you have any questions.\n\n"),
            ]
        if self.path.stat().st_size > 8_000_000:
            raise ValueError("Template library too large")
        records = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(records, list) or len(records) > 200:
            raise ValueError("Invalid template library")
        for record in records:
            self.validate(record)
        if len({r["id"] for r in records}) != len(records):
            raise ValueError("Duplicate template identifier")
        return records

    @staticmethod
    def validate(record):
        if not isinstance(record, dict):
            raise ValueError("Invalid template")
        for field, limit in (("id", 32), ("name", 120), ("category", 40),
                             ("subject", 998), ("body", MAX_BODY)):
            value = record.get(field)
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError("Invalid template field: " + field)
        if not re.fullmatch(r"[a-f0-9]{32}", record["id"]) or not record["name"].strip():
            raise ValueError("Invalid template identity")
        if record["category"] not in CATEGORIES or not record["body"].strip():
            raise ValueError("Invalid template category or empty body")
        if "\n" in record["subject"] or "\r" in record["subject"]:
            raise ValueError("Invalid subject")
        validate_runs(record["body"], record.get("runs", []))
        for field in ("subject", "body"):
            render_text(record[field], {name: name for name in VARIABLES})

    def _write(self, records):
        if len(records) > 200:
            raise ValueError("Maximum 200 templates")
        raw = json.dumps(records, ensure_ascii=False).encode("utf-8")
        if len(raw) > 8_000_000:
            raise ValueError("Template library too large")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.parent.is_symlink() or self.path.is_symlink():
            raise ValueError("Unsafe template storage")
        fd, name = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    def save(self, name, category, subject, body, ident=None, *, runs=None):
        records = self.list()
        record = dict(id=ident or uuid.uuid4().hex, name=name.strip(),
                      category=category, subject=subject, body=body, runs=runs or [])
        self.validate(record)
        if ident is not None and not any(r["id"] == ident for r in records):
            raise ValueError("Template not found")
        records = [r for r in records if r["id"] != record["id"]] + [record]
        self._write(records)
        return record

    def delete(self, ident):
        records = self.list()
        remaining = [r for r in records if r["id"] != ident]
        if len(remaining) == len(records):
            raise ValueError("Template not found")
        self._write(remaining)

    def preview(self, ident, values):
        record = next((r for r in self.list() if r["id"] == ident), None)
        if record is None:
            raise ValueError("Template not found")
        subject = render_text(record["subject"], values)
        if "\r" in subject or "\n" in subject or len(subject) > 998:
            raise ValueError("Invalid rendered subject")
        body = render_text(record["body"], values)
        if len(body) > MAX_BODY:
            raise ValueError("Rendered template too large")
        return subject, body

def render_styled(text, runs, values):
    """Remap UTF-16 style boundaries after controlled substitution."""
    validate_runs(text, runs)
    rendered = render_text(text, values)
    if rendered == text:
        return rendered, runs
    def length(value):
        return len(value.encode("utf-16-le")) // 2
    edits = [(length(text[:m.start()]), length(text[:m.end()]),
              length(render_text(m.group(), values))) for m in TOKEN.finditer(text)]
    def boundary(pos):
        shift = 0
        for start, end, size in edits:
            if pos <= start:
                break
            if pos < end:
                raise ValueError("A variable must have uniform formatting")
            shift += size - (end - start)
        return pos + shift
    result = []
    for run in runs:
        a, b, kind = run[:3]
        if kind in ("table", "image") and any(start < b and end > a for start, end, _ in edits):
            raise ValueError("Variables inside structured objects are not supported")
        result.append([boundary(a), boundary(b), *run[2:]])
    validate_runs(rendered, result)
    return rendered, result
