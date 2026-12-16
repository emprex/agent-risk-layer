"""Local Desk attachments. Store bytes only, never render or launch files."""
import base64
import hashlib
import os
import re
import stat
from pathlib import Path
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QMessageBox, QPushButton)

LIMIT = 10 * 1024 * 1024
FORMATS = "html htm pdf txt md csv json xml png jpg jpeg webp gif eml msg doc docx xls xlsx ppt pptx odt ods odp zip".split()


def read_files(paths):
    if not 1 <= len(paths) <= 8:
        raise ValueError("Choose 1–8 files.")
    files, remaining = [], LIMIT
    for path in paths:
        name = Path(path).name
        if (len(name) > 180 or name.strip() != name or Path(name).suffix.lower()[1:] not in FORMATS
                or re.search(r'[\\/\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]', name)):
            raise ValueError("Unsupported file name or format.")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= remaining:
                raise ValueError("Choose non-empty regular files, 10 MiB total per selection.")
            data = stream.read(remaining + 1)
            if len(data) != info.st_size or os.fstat(fd).st_mtime_ns != info.st_mtime_ns:
                raise ValueError("File changed during selection. Please select it again.")
        remaining -= len(data)
        files.append(dict(name=name, data=base64.b64encode(data).decode('ascii'),
                          sha256=hashlib.sha256(data).hexdigest()))
    return files


def choose(parent):
    paths, _ = QFileDialog.getOpenFileNames(parent, "Attach files · up to 10 MiB", "",
        "Documents (" + " ".join("*." + ext for ext in FORMATS) + ");;All files (*)")
    if paths:
        try:
            return read_files(paths)
        except (OSError, ValueError) as e:
            QMessageBox.warning(parent, "Cannot attach files", str(e))
    return []


def intake_files(dialog, form):
    dialog.pending_files = []
    row = QHBoxLayout()
    pick = QPushButton("Attach files…")
    clear = QPushButton("Clear")
    label = QLabel("Optional · up to 10 MiB")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    def update(files):
        dialog.pending_files = files
        clear.setEnabled(bool(files))
        pick.setText("Replace…" if files else "Attach files…")
        label.setText(", ".join(f["name"] for f in files) or "Optional · up to 10 MiB")
    def select():
        files = choose(dialog)
        if files:
            update(files)
    pick.clicked.connect(select)
    clear.clicked.connect(lambda: update([]))
    for widget in (pick, label, clear):
        row.addWidget(widget)
    update([])
    dialog.file_controls = (pick, clear)
    dialog.finished.connect(lambda _: update([]))
    form.addRow("Attachments", row)


def attach(owner, ticket, parent, refresh=None):
    if not ticket or ticket.get("id") != owner.current_id:
        return
    if ticket.get("archived_at") or ticket.get("status") == "closed":
        QMessageBox.information(parent, "Read only", "Reopen this ticket before attaching files.")
        return
    files = choose(parent)
    if not files or owner.current_id != ticket["id"]:
        return
    def done(result, error):
        rows = (result or {}).get("items", [])
        if error or [x.get("sha256") for x in rows] != [f["sha256"] for f in files]:
            QMessageBox.warning(owner, "Attachment not verified", "Check Documents before retrying.")
            return
        count = sum(bool(x["added"]) for x in rows)
        owner.status.setText(f'{ticket["ticket_number"]} · {count} attached · {len(rows)-count} already stored')
        if refresh and parent.isVisible():
            refresh()
        elif owner.current_id == ticket["id"] and owner.isVisible():
            owner.open_dossier_linked_documents("ticket", ticket["id"])
    owner.bridge.call("ticket-files-add", payload={"ticket_id":ticket["id"],"files":files},callback=done)


def file_panel(owner, dialog, layout, ticket):
    ticket = dict(ticket)
    key = ticket["id"]
    layout.addWidget(QLabel("Ticket attachments · " + ticket["ticket_number"]))
    listing = QListWidget()
    listing.setMinimumHeight(100)
    layout.addWidget(listing, 1)
    row = QHBoxLayout()
    add = QPushButton("Attach files…")
    add.setEnabled(not ticket.get("archived_at") and ticket.get("status") != "closed")
    save = QPushButton("Save as…")
    save.setEnabled(False)
    row.addWidget(add)
    row.addWidget(save)
    row.addStretch()
    layout.addLayout(row)
    layout.addWidget(QLabel("Linked documents from Mail"))
    records = []
    serial = 0
    def reload():
        nonlocal serial
        serial += 1
        seq = serial
        listing.clear()
        records.clear()
        save.setEnabled(False)
        def loaded(result, error):
            if not dialog.isVisible() or seq != serial:
                return
            if error:
                listing.addItem("Attachments unavailable. Refresh to retry.")
                return
            records.extend(result["items"])
            for f in records:
                listing.addItem(f'{f["filename"]}    ·    {f["size"]:,} bytes    ·    {f["added_by"]}    ·    {f["added_at"][:10]}')
                listing.item(listing.count()-1).setToolTip("SHA-256 " + f["sha256"])
            if not records:
                listing.addItem("No files attached yet.")
        owner.bridge.call("ticket-files-list",payload={"ticket_id":key},callback=loaded)
    def export():
        index = listing.currentRow()
        if not 0 <= index < len(records):
            return
        f = records[index]
        path, _ = QFileDialog.getSaveFileName(dialog, "Save document", Path(f["filename"]).name)
        if not path:
            return
        def received(result, error):
            if not dialog.isVisible():
                return
            try:
                if error:
                    raise ValueError()
                raw = base64.b64decode(result["data"], validate=True)
                if len(raw) != f["size"] or hashlib.sha256(raw).hexdigest() != f["sha256"]:
                    raise ValueError()
                out = QSaveFile(path)
                if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(raw) != len(raw) or not out.commit():
                    raise OSError()
                owner.status.setText("Attachment verified and saved.")
            except (OSError, ValueError, TypeError, KeyError):
                QMessageBox.warning(dialog, "Save failed", "Check file integrity and destination.")
        owner.bridge.call("ticket-files-get",payload={"ticket_id":key,"id":f["id"]},callback=received)
    listing.currentRowChanged.connect(lambda i: save.setEnabled(0 <= i < len(records)))
    add.clicked.connect(lambda: attach(owner, ticket, dialog, reload))
    save.clicked.connect(export)
    return reload
