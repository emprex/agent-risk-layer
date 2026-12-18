"""One-use, SHA-guarded composer integration; removed after the verified commit.

Only the reviewed workspace file is changed. No imports of project code,
network, database operations, branch changes or commits occur here.
"""
import ast
import hashlib
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "desktop/enkyron_mail_workspace.py"
EXPECTED_BLOB = "f8e1457353ecb228f34de4a3fec8b937fca593d9"
raw = PATH.read_bytes()
blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
if blob != EXPECTED_BLOB:
    raise SystemExit("Workspace changed: inspect the new baseline before applying L04")
source = raw.decode("utf-8")


def method(class_name, name, body):
    global source
    tree = ast.parse(source)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    lines = source.splitlines(keepends=True)
    start = node.body[0].lineno - 1
    lines[start:node.end_lineno] = ["        " + line + "\n" if line else "\n" for line in body.splitlines()]
    source = "".join(lines)


def change_method(class_name, name, old, new):
    global source
    tree = ast.parse(source)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    lines = source.splitlines(keepends=True)
    part = "".join(lines[node.lineno - 1:node.end_lineno])
    if part.count(old) != 1:
        raise SystemExit("Unexpected source anchor: " + class_name + "." + name)
    lines[node.lineno - 1:node.end_lineno] = [part.replace(old, new)]
    source = "".join(lines)


imports = '''if __package__:
    from .enkyron_mail_document import MailDocumentMixin
    from .enkyron_mail_format import validate_runs
else:
    from enkyron_mail_document import MailDocumentMixin
    from enkyron_mail_format import validate_runs


'''
old = 'class MailComposer(QTextEdit):'
if source.count(old) != 1:
    raise SystemExit("Composer class missing or duplicated")
source = source.replace(old, imports + 'class MailComposer(MailDocumentMixin, QTextEdit):')
change_method('MailComposer', '__init__',
    'self.currentCharFormatChanged.connect(self.reflect)',
    'self.document_support_init()\n        self.currentCharFormatChanged.connect(self.reflect)')
change_method('MailComposer', '__init__', '"Text table\u2026"', '"Table\u2026"')
change_method('MailComposer', '__init__', '"Insert HTTPS address"', '"Insert or edit an HTTPS link"')
change_method('MailComposer', 'contextMenuEvent',
    '        menu.exec(event.globalPos())',
    '        self.add_document_context_actions(menu, event.pos())\n        menu.exec(event.globalPos())')
for name, body in {
    'paste_supported': 'self.paste_structured()',
    'insert_text_table': 'self.insert_native_table()',
    'link': 'self.edit_named_link()',
    'clear_style': 'self.clear_document_formatting()',
    'complete': 'return self.structured_complete()',
    'runs': 'return self.structured_runs()',
    'persist': 'return self.persist_styles(key, revision, text, runs)',
    'restore': 'self.restore_styles(draft)',
    'apply_runs': 'self.apply_structured_runs(runs, offset)',
}.items():
    method('MailComposer', name, body)
method('MailSignatures', 'styles', '''prefs = QSettings("AgentRiskLayer", "ENKYRON")
try:
    raw = prefs.value(f"Mail/Signatures/{box}/{kind}/styles", "[]")
    if not isinstance(raw, str) or len(raw) > 1600000:
        return []
    rows = json.loads(raw)
    text = MailSignatures.profile(box, kind)[0]
    stats = validate_runs(text, rows)
    if not stats.tables:
        return rows
except (ValueError, TypeError, UnicodeError):
    pass
return []''')
change_method('MailSignatures', 'configure', '        editor = MailComposer()',
    '        editor = MailComposer()\n        editor.allow_tables = False\n        for tool in editor.bar.findChildren(QToolButton):\n            if tool.text() == "Table\\u2026":\n                tool.setEnabled(False)\n                tool.setToolTip("Tables are available in message bodies, not saved signatures")')
for name in ('_range', '_replace'):
    change_method('SignatureButton', name, 'text = self.editor.toPlainText()',
                  'text = self.editor.document().toPlainText()')
change_method('SignatureButton', '_replace', '            start = end = len(before.rstrip())',
    '            start = end = len(before.rstrip())\n            probe = self.editor.textCursor()\n            probe.setPosition(len(text[:start].encode("utf-16-le")) // 2)\n            if probe.currentTable() is not None:\n                edge = probe.currentTable().lastPosition() + 1\n                start = end = len(text.encode("utf-16-le")[:edge * 2].decode("utf-16-le"))')
change_method('SignatureButton', '_insert_saved',
    'self.editor.toPlainText()[:bounds[1]]',
    'self.editor.document().toPlainText()[:bounds[1]]')

# Reproduced on Qt 6.10.1: storing the existing (mailbox, id) tuple in a
# QVariant returns a Python list. Normalize only two-string identity values
# at the three conversation UI read boundaries; retain all existing mailbox,
# UUID, folder and state checks. Never change backend permissions or payloads.
helper = '''def _mail_item_ref(value):
    """Normalize Qt's QVariantList representation of a two-string identity."""
    if isinstance(value, list) and len(value) == 2 and all(isinstance(part, str) for part in value):
        return tuple(value)
    return value


'''
marker = 'class ConversationActions(QFrame):'
if source.count(marker) != 1:
    raise SystemExit('Conversation action boundary missing')
source = source.replace(marker, helper + marker)
encoded = source.encode('utf-8')
lines = encoded.splitlines(keepends=True)
starts, total = [], 0
for line in lines:
    starts.append(total)
    total += len(line)
edits = []
for cls in ast.parse(source).body:
    if not isinstance(cls, ast.ClassDef) or cls.name not in {'ConversationActions', 'MailThreadList', 'MailInboxView'}:
        continue
    for call in ast.walk(cls):
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == 'data'
                and any(ast.unparse(arg) == 'Qt.ItemDataRole.UserRole' for arg in call.args)):
            a = starts[call.lineno - 1] + call.col_offset
            b = starts[call.end_lineno - 1] + call.end_col_offset
            edits.append((a, b))
if not edits:
    raise SystemExit('No conversation identity reads found')
for a, b in sorted(edits, reverse=True):
    encoded = encoded[:a] + b'_mail_item_ref(' + encoded[a:b] + b')' + encoded[b:]
source = encoded.decode('utf-8')
ast.parse(source)
compile(source, str(PATH), 'exec')
PATH.write_text(source, encoding='utf-8')
print("Applied reviewed L04 composer integration and", len(edits), "Qt identity boundaries to", PATH)
