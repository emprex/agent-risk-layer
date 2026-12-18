"""Native template picker. Insertion is explicit and never sends mail."""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QComboBox,
    QLineEdit, QPlainTextEdit, QPushButton, QLabel, QMessageBox, QFormLayout)
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
if __package__:
    from .enkyron_mail_templates import TemplateLibrary, CATEGORIES, render_text
else:
    from enkyron_mail_templates import TemplateLibrary, CATEGORIES, render_text

def open_templates(parent, editor, subject, values):
    library = TemplateLibrary()
    dialog = QDialog(parent)
    dialog.setWindowTitle("Message templates")
    dialog.resize(720, 650)
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    category_filter = QComboBox()
    category_filter.addItems(["All categories", *CATEGORIES])
    picker = QComboBox()
    name = QLineEdit()
    category = QComboBox()
    category.addItems(CATEGORIES)
    title = QLineEdit()
    title.setMaxLength(200)
    if __package__:
        from .enkyron_mail_workspace import MailComposer
    else:
        from enkyron_mail_workspace import MailComposer
    body = MailComposer()
    layout.addWidget(body.bar)
    preview = MailComposer()
    preview.setReadOnly(True)
    for label, widget in (("Filter", category_filter), ("Template", picker),
                          ("Name", name), ("Category", category),
                          ("Subject", title), ("Body", body)):
        form.addRow(label, widget)
    layout.addLayout(form)
    hint = QLabel("Variables: {{recipient_name}}, {{recipient_email}}, {{company_name}}, {{sender_name}}")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    layout.addWidget(QLabel("Resolved preview"))
    layout.addWidget(preview)
    buttons = QHBoxLayout()
    layout.addLayout(buttons)
    state = {"preview": None}
    def invalidate(*_):
        state["preview"] = None
        preview.clear()
        insert.setEnabled(False)
    def guard(fn):
        def run(*_):
            try:
                fn()
            except (OSError, ValueError, TypeError, KeyError) as error:
                QMessageBox.warning(dialog, "Templates", str(error)[:300])
        return run
    def load():
        record = picker.currentData()
        name.setText(record["name"] if record else "")
        category.setCurrentText(record["category"] if record else CATEGORIES[0])
        title.setText(record["subject"] if record else "")
        body.setPlainText(record["body"] if record else "")
        if record and record.get("runs"):
            body.apply_structured_runs(record["runs"])
        invalidate()
    def refresh(ident=None):
        records = library.list()
        picker.blockSignals(True)
        picker.clear()
        picker.addItem("New template", None)
        for record in sorted(records, key=lambda r: (r["category"], r["name"].casefold())):
            if category_filter.currentIndex() == 0 or record["category"] == category_filter.currentText():
                picker.addItem(record["category"] + " · " + record["name"], record)
                if record["id"] == ident:
                    picker.setCurrentIndex(picker.count()-1)
        picker.blockSignals(False)
        load()
    def save():
        record = picker.currentData()
        saved = library.save(name.text(), category.currentText(), title.text(),
                             body.toPlainText(), record["id"] if record else None, runs=body.structured_runs())
        category_filter.setCurrentIndex(0)
        refresh(saved["id"])
    def delete():
        record = picker.currentData()
        if record and QMessageBox.question(dialog, "Delete template", "Delete this saved template?") == QMessageBox.StandardButton.Yes:
            library.delete(record["id"])
            refresh()
    def resolve():
        context = values()
        resolved_subject = render_text(title.text(), context)
        resolved_body = render_text(body.toPlainText(), context)
        if len(resolved_subject) > 200 or any(c in resolved_subject for c in "\r\n") or len(resolved_body) > 100000:
            raise ValueError("Resolved template exceeds composer limits")
        if not resolved_body.strip():
            raise ValueError("Empty template")
        runs = body.structured_runs()
        if runs and resolved_body != body.toPlainText():
            raise ValueError("Use plain text for dynamic body variables in styled templates")
        state["preview"] = (resolved_subject, resolved_body, runs)
        preview.setPlainText(resolved_subject + "\n\n" + resolved_body)
        if runs:
            preview.apply_structured_runs(runs, offset=len((resolved_subject + "\n\n").encode("utf-16-le")) // 2)
        insert.setEnabled(True)
    def apply():
        if editor.isReadOnly() or state["preview"] is None:
            return
        resolved_subject, resolved_body, runs = state["preview"]
        if subject is not None and resolved_subject and subject.text() and subject.text() != resolved_subject:
            if QMessageBox.question(dialog, "Replace subject", "Replace the current subject?") != QMessageBox.StandardButton.Yes:
                return
        cursor = editor.textCursor()
        cursor.clearSelection()
        cursor.beginEditBlock()
        offset = cursor.position()
        cursor.insertText(resolved_body)
        if runs and getattr(editor, "rich_enabled", True):
            editor.apply_structured_runs(runs, offset=offset)
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        if subject is not None and resolved_subject:
            subject.setText(resolved_subject)
        dialog.accept()
    for label, fn in (("Save", save), ("Delete", delete), ("Preview", resolve)):
        button = QPushButton(label)
        button.clicked.connect(guard(fn))
        buttons.addWidget(button)
    insert = QPushButton("Insert preview")
    insert.setEnabled(False)
    insert.clicked.connect(guard(apply))
    buttons.addWidget(insert)
    picker.currentIndexChanged.connect(guard(load))
    category_filter.currentIndexChanged.connect(guard(lambda: refresh()))
    for signal in (name.textChanged, category.currentTextChanged, title.textChanged, body.textChanged):
        signal.connect(invalidate)
    guard(refresh)()
    dialog.exec()
