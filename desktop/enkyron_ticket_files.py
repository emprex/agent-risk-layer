"""Local Desk attachments. Store bytes only, never render or launch files."""
import base64
import hashlib
from html.parser import HTMLParser
import os
import re
import stat
from pathlib import Path
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtWidgets import (QLineEdit, QPlainTextEdit, QVBoxLayout, QFileDialog, QHBoxLayout, QLabel, QListWidget,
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
    if not ticket or (refresh is None and ticket.get("id") != owner.current_id):
        return
    if ticket.get("archived_at") or ticket.get("status") == "closed":
        QMessageBox.information(parent, "Read only", "Reopen this ticket before attaching files.")
        return
    files = choose(parent)
    if not files or (refresh is None and owner.current_id != ticket["id"]):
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


TEXT = {".htm", ".html", ".txt", ".md", ".csv", ".json", ".xml"}


class _ReadableHTML(HTMLParser):
    """Only return text. Never pass document markup to Qt."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = None

    def handle_starttag(self, tag, attrs):
        if not self.skip:
            if tag in {"script", "style", "template", "noscript"}:
                self.skip = tag
            elif tag in {"br", "p", "article", "div", "summary", "pre", "li", "tr", "h1", "h2", "h3", "section"}:
                self.parts.append("\n")
            elif tag in {"td", "th"}:
                self.parts.append("\t")

    def handle_endtag(self, tag):
        if self.skip == tag:
            self.skip = None
        elif not self.skip and tag in {"p", "pre", "div", "h1", "h2", "h3", "summary", "title"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def readable(raw, suffix):
    text = raw.decode("utf-8-sig", errors="replace")
    if suffix in {".html", ".htm"}:
        parser = _ReadableHTML()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def preview(owner, name, raw):
    text = readable(raw, Path(name).suffix.lower())
    window = owner.independent_work_window(
        name + " · Text preview", (940, 700), (540, 320))
    layout = QVBoxLayout(window)
    tools = QHBoxLayout()
    search = QLineEdit()
    search.setPlaceholderText("Find in document…")
    search.setMaxLength(160)
    find = QPushButton("Find next")
    back = QPushButton("Previous")
    forward = QPushButton("Next")
    position = QLabel()
    for button in (find, back, forward):
        button.setAutoDefault(False)
    for widget in (search, find, back, position, forward):
        tools.addWidget(widget)
    layout.addLayout(tools)
    view = QPlainTextEdit()
    view.setReadOnly(True)
    layout.addWidget(view)
    size = 32000
    start = 0
    resume = 0
    pages = max(1, (len(text)+size-1)//size)

    def show(offset, match=None):
        nonlocal start, resume
        start = offset
        resume = start
        end = max(start+size, match.end() if match else 0)
        view.setPlainText(text[start:end])
        position.setText(f"{start//size+1} / {pages}")
        back.setEnabled(start > 0)
        forward.setEnabled(start+size < len(text))
        if match:
            cursor = view.textCursor()
            def units(i):
                return len(text[start:i].encode("utf-16-le"))//2
            cursor.setPosition(units(match.start()))
            cursor.setPosition(units(match.end()), cursor.MoveMode.KeepAnchor)
            view.setTextCursor(cursor)
            view.centerCursor()
            resume = match.end()

    def next_match():
        query = search.text()
        if not query:
            return
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        hit = pattern.search(text, resume) or pattern.search(text)
        if hit:
            show(hit.start()//size*size, hit)
        else:
            position.setText("No match")

    back.clicked.connect(lambda: show(start-size))
    forward.clicked.connect(lambda: show(start+size))
    search.returnPressed.connect(next_match)
    find.clicked.connect(next_match)
    show(0)
    window.show()


def refresh_count(owner, key):
    def loaded(result, error):
        if owner.current_id == key and not error and isinstance(result, dict):
            owner.ticket_documents_button.setText(f"Documents ({len(result['items'])})…")
    owner.bridge.call("ticket-files-list", payload={"ticket_id": key}, callback=loaded)


def file_panel(owner, dialog, layout, ticket):
    ticket = dict(ticket)
    key = ticket["id"]
    layout.addWidget(QLabel("Ticket attachments · " + ticket["ticket_number"]))
    listing = QListWidget()
    listing.setMinimumHeight(100)
    listing.setSpacing(3)
    listing.setAlternatingRowColors(True)
    layout.addWidget(listing, 1)
    row = QHBoxLayout()
    add = QPushButton("Attach files…")
    add.setEnabled(not ticket.get("archived_at") and ticket.get("status") != "closed")
    open_file = QPushButton("Preview…")
    open_file.setEnabled(False)
    save = QPushButton("Save as…")
    save.setEnabled(False)
    row.addWidget(add)
    row.addWidget(open_file)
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
            if owner.current_id == key:
                owner.ticket_documents_button.setText(f"Documents ({len(records)})…")
            for f in records:
                listing.addItem(f'{f["filename"]}    ·    {f["size"]:,} bytes    ·    {f["added_by"]}    ·    {f["added_at"][:10]}')
                listing.item(listing.count()-1).setToolTip("SHA-256 " + f["sha256"])
            if not records:
                listing.addItem("No files attached yet.")
            if records:
                listing.setCurrentRow(0)
        owner.bridge.call("ticket-files-list",payload={"ticket_id":key},callback=loaded)
    def fetch(preview_mode):
        index = listing.currentRow()
        if not 0 <= index < len(records):
            return
        f = records[index]
        if preview_mode:
            if Path(f["filename"]).suffix.lower() not in TEXT:
                QMessageBox.information(dialog, "Preview", "Use Save as… for this file type.")
                return
        else:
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
                if preview_mode:
                    preview(owner, ticket["ticket_number"] + " · " + f["filename"], raw)
                    return
                out = QSaveFile(path)
                if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(raw) != len(raw) or not out.commit():
                    raise OSError()
                owner.status.setText("Attachment verified and saved.")
            except (OSError, ValueError, TypeError, KeyError):
                QMessageBox.warning(dialog, "Document unavailable", "Check file integrity and destination.")
        owner.bridge.call("ticket-files-get",payload={"ticket_id":key,"id":f["id"]},callback=received)
    listing.currentRowChanged.connect(lambda i: save.setEnabled(0 <= i < len(records)))
    add.clicked.connect(lambda: attach(owner, ticket, dialog, reload))
    listing.currentRowChanged.connect(lambda i: open_file.setEnabled(
        0 <= i < len(records) and Path(records[i]["filename"]).suffix.lower() in TEXT))
    listing.itemDoubleClicked.connect(lambda _: fetch(True))
    open_file.clicked.connect(lambda: fetch(True))
    save.clicked.connect(lambda: fetch(False))
    return reload
