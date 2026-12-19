"""Native table/link editing on the existing MailComposer presentation contract.

Only an explicit operation changes the document. A clone is checked before a
saved sidecar is applied, so malformed recovery data cannot partially overwrite
an editor. Tables are rectangular and not nested; ordinary formatting and PNG
runs keep their existing wire representation.
"""
from __future__ import annotations

import hashlib
import json

from PySide6.QtCore import QByteArray, QSettings, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QKeySequence,
                          QShortcut, QTextCharFormat, QTextCursor, QTextDocument,
                          QTextImageFormat, QTextLength, QTextTable, QTextTableFormat)
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel,
                              QLineEdit, QMessageBox, QSpinBox, QTextEdit)

if __package__:
    from .enkyron_mail_format import (FONTS, SIZES, COLORS, MAX_ROWS, MAX_COLUMNS,
        MAX_CELLS, MAX_TABLES, MAX_BODY, checked_text, iter_image_runs, safe_compose_html,
        table_plain_text, utf16_length, validate_mail_link, validate_runs)
else:
    from enkyron_mail_format import (FONTS, SIZES, COLORS, MAX_ROWS, MAX_COLUMNS,
        MAX_CELLS, MAX_TABLES, MAX_BODY, checked_text, iter_image_runs, safe_compose_html,
        table_plain_text, utf16_length, validate_mail_link, validate_runs)


def _plain(value):
    return value.replace("\u2029", "\n").replace("\u2028", "\n").replace("\xa0", " ")


def _describe(fmt):
    flags = int(fmt.fontWeight() >= QFont.Weight.Bold) + 2 * fmt.fontItalic() + 4 * fmt.fontUnderline()
    family = (fmt.fontFamilies() or [""])[0]
    size = fmt.fontPointSize()
    color = fmt.foreground().color().name()
    return [flags, FONTS.index(family) if family in FONTS else 0,
            SIZES.index(size) if size in SIZES else 0,
            COLORS.index(color) if color in COLORS else 0]


def _block(block, pictures):
    text = _plain(block.text())
    runs = []
    it = block.begin()
    while not it.atEnd():
        fragment = it.fragment()
        if fragment.isValid():
            fmt = fragment.charFormat()
            a = fragment.position() - block.position()
            b = a + fragment.length()
            if fmt.isImageFormat():
                content = pictures.get(fmt.toImageFormat().name())
                if content is None:
                    raise ValueError("An inline image is unavailable; reinsert it before saving")
                runs.extend([position, position + 1, "png", content] for position in range(a, b))
            elif fmt.isAnchor() and fmt.anchorHref():
                runs.append([a, b, "link", validate_mail_link(fmt.anchorHref()), *_describe(fmt)])
            else:
                style = _describe(fmt)
                if any(style):
                    runs.append([a, b, *style])
        it += 1
    return text, runs


def _join(parts):
    text, runs, offset = [], [], 0
    for value, styles in parts:
        if text:
            offset += 1
        text.append(value)
        runs.extend([[a + offset, b + offset, *rest] for a, b, *rest in styles])
        offset += utf16_length(value)
    return "\n".join(text), runs


def _table_rows(table, pictures):
    if not 1 <= table.rows() <= MAX_ROWS or not 1 <= table.columns() <= MAX_COLUMNS:
        raise ValueError("Tables support up to 20 rows and eight columns")
    rows = []
    for row in range(table.rows()):
        cells = []
        for column in range(table.columns()):
            cell = table.cellAt(row, column)
            if cell.rowSpan() != 1 or cell.columnSpan() != 1:
                raise ValueError("Merged table cells are not supported")
            parts = []
            it = cell.begin()
            while not it.atEnd():
                if it.currentFrame() is not None:
                    raise ValueError("Nested tables are not supported")
                block = it.currentBlock()
                if block.isValid():
                    parts.append(_block(block, pictures))
                it += 1
            value, styles = _join(parts)
            cells.append({"text": value, "runs": styles})
        rows.append(cells)
    return rows


def document_snapshot(document, pictures, *, trim=False):
    """Produce the exact plain draft and its UTF-16 presentation records."""
    items = []
    it = document.rootFrame().begin()
    while not it.atEnd():
        frame = it.currentFrame()
        if frame is not None:
            if not isinstance(frame, QTextTable):
                raise ValueError("Unsupported message frame")
            items.append(("table", frame))
        else:
            block = it.currentBlock()
            if block.isValid():
                items.append(("block", block))
        it += 1
    parts = []
    for index, (kind, item) in enumerate(items):
        if kind == "table":
            rows = _table_rows(item, pictures)
            text = table_plain_text(rows)
            parts.append((text, [[0, utf16_length(text), "table", rows]]))
        else:
            # Qt requires empty root blocks at native table boundaries.
            adjacent_table = (index > 0 and items[index - 1][0] == "table" or
                              index + 1 < len(items) and items[index + 1][0] == "table")
            if not item.text() and adjacent_table:
                continue
            parts.append(_block(item, pictures))
    text, runs = _join(parts)
    if not trim:
        return text, runs
    leading = utf16_length(text[:len(text) - len(text.lstrip())])
    text = text.strip()
    length = utf16_length(text)
    clipped = []
    for a, b, *rest in runs:
        lo, hi = max(0, a - leading), min(length, b - leading)
        if hi > lo:
            clipped.append([lo, hi, *rest])
    return text, clipped


def _format(style, href=None):
    flags, family, size, color = style
    fmt = QTextCharFormat()
    fmt.setFontWeight(QFont.Weight.Bold if flags & 1 else QFont.Weight.Normal)
    fmt.setFontItalic(bool(flags & 2))
    fmt.setFontUnderline(bool(flags & 4))
    if family:
        fmt.setFontFamilies([FONTS[family]])
    if size:
        fmt.setFontPointSize(SIZES[size])
    if color:
        fmt.setForeground(QColor(COLORS[color]))
    if href:
        fmt.setAnchor(True)
        fmt.setAnchorHref(href)
        fmt.setToolTip(href)
    return fmt


def table_format():
    fmt = QTextTableFormat()
    fmt.setBorder(1)
    fmt.setBorderStyle(QTextTableFormat.BorderStyle.BorderStyle_Solid)
    fmt.setCellPadding(6)
    # Separate cell borders are painted reliably by Qt's rich-text layout.
    fmt.setBorderCollapse(False)
    fmt.setBorderBrush(QColor("#64748b"))
    fmt.setCellSpacing(1)
    fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
    return fmt


def insert_document_png(document, pictures, cursor, content):
    data = QByteArray.fromBase64(content.encode("ascii"))
    image = QImage.fromData(data, "PNG")
    if image.isNull():
        raise ValueError("The inline image cannot be decoded")
    name = "cid:" + hashlib.sha256(bytes(data)).hexdigest()
    document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), image)
    pictures[name] = content
    fmt = QTextImageFormat()
    fmt.setName(name)
    cursor.insertImage(fmt)


def _apply(document, pictures, runs, offset=0):
    # Right-to-left: native tables replace longer canonical text ranges.
    for run in reversed(runs):
        a, b, kind = run[:3]
        cursor = QTextCursor(document)
        cursor.setPosition(offset + a)
        cursor.setPosition(offset + b, QTextCursor.MoveMode.KeepAnchor)
        if kind == "table":
            rows = run[3]
            cursor.removeSelectedText()
            table = cursor.insertTable(len(rows), len(rows[0]), table_format())
            for row, cells in enumerate(rows):
                for column, cell in enumerate(cells):
                    target = table.cellAt(row, column).firstCursorPosition()
                    start = target.position()
                    target.insertText(cell["text"], QTextCharFormat())
                    _apply(document, pictures, cell["runs"], start)
        elif kind == "png":
            insert_document_png(document, pictures, cursor, run[3])
        else:
            cursor.setCharFormat(_format(run[4:], run[3]) if kind == "link" else _format(run[2:]))


def apply_document_runs(document, pictures, runs, offset=0):
    """Preflight sidecars in a clone before changing the real document."""
    if not isinstance(runs, list):
        raise ValueError("Invalid formatting records")
    if not runs:
        return
    if type(offset) is not int or offset < 0:
        raise ValueError("Invalid formatting position")
    if any(not isinstance(run, list) or len(run) < 3 or type(run[1]) is not int for run in runs):
        raise ValueError("Invalid formatting records")
    stop = offset + max(run[1] for run in runs)
    if stop > document.characterCount() - 1:
        raise ValueError("Formatting exceeds the saved message")
    cursor = QTextCursor(document)
    cursor.setPosition(offset)
    cursor.setPosition(stop, QTextCursor.MoveMode.KeepAnchor)
    validate_runs(_plain(cursor.selectedText()), runs)
    for run in iter_image_runs(runs):
        if QImage.fromData(QByteArray.fromBase64(run[3].encode("ascii")), "PNG").isNull():
            raise ValueError("A saved inline image cannot be decoded")
    expected, _ = document_snapshot(document, pictures)
    staged = document.clone()
    staged_pictures = dict(pictures)
    try:
        _apply(staged, staged_pictures, runs, offset)
        actual, styles = document_snapshot(staged, staged_pictures)
        if actual != expected:
            raise ValueError("Formatting restoration would change the saved text")
        clean_text, clean_runs = document_snapshot(staged, staged_pictures, trim=True)
        validate_runs(clean_text, clean_runs)
    finally:
        staged.deleteLater()
    edit = QTextCursor(document)
    edit.beginEditBlock()
    try:
        _apply(document, pictures, runs, offset)
    finally:
        edit.endEditBlock()


def _anchor_cursor(editor, cursor=None):
    cursor = QTextCursor(cursor or editor.textCursor())
    if cursor.hasSelection():
        return cursor
    position = cursor.position()
    fragments = []
    block = editor.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            part = it.fragment()
            if part.isValid():
                fmt = part.charFormat()
                fragments.append((part.position(), part.position() + part.length(),
                                  fmt.anchorHref() if fmt.isAnchor() else ""))
            it += 1
        block = block.next()
    selected = next((i for i, (a, b, href) in enumerate(fragments) if href and a <= position < b), None)
    if selected is None:
        selected = next((i for i, (a, b, href) in enumerate(fragments) if href and a < position == b), None)
    if selected is None:
        return cursor
    a, b, href = fragments[selected]
    for start, end, target in reversed(fragments[:selected]):
        if end != a or target != href:
            break
        a = start
    for start, end, target in fragments[selected + 1:]:
        if start != b or target != href:
            break
        b = end
    cursor.setPosition(a)
    cursor.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
    return cursor


class MailDocumentMixin:
    """Small adapter used by MailComposer, not a second editor implementation."""

    def document_support_init(self):
        self.allow_tables = True
        self._formatting_error = ""
        self._formatting_restore_error = ""
        shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(self.edit_named_link)
        self._link_shortcut = shortcut

    def setPlainText(self, text):
        self._formatting_restore_error = ""
        self._formatting_error = ""
        super().setPlainText(text)

    def clear_document_formatting(self):
        if self.isReadOnly() or not self.rich_enabled:
            return
        cursor = self.textCursor()
        if cursor.hasComplexSelection():
            QMessageBox.warning(self, "Message formatting", "Select text within a cell to clear its formatting")
            return
        if not cursor.hasSelection():
            self.setCurrentCharFormat(QTextCharFormat())
            return
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        ranges = []
        block = self.document().findBlock(start)
        while block.isValid() and block.position() < end:
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                if part.isValid() and not part.charFormat().isImageFormat():
                    a, b = max(start, part.position()), min(end, part.position() + part.length())
                    if b > a:
                        ranges.append((a, b))
                it += 1
            block = block.next()
        cursor.beginEditBlock()
        for a, b in ranges:
            cursor.setPosition(a)
            cursor.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(QTextCharFormat())
        cursor.endEditBlock()
        self.setFocus()

    def toPlainText(self):
        try:
            return document_snapshot(self.document(), getattr(self, "pictures", {}))[0]
        except (ValueError, TypeError, UnicodeError) as error:
            self._formatting_error = str(error)
            return QTextEdit.toPlainText(self)

    def structured_runs(self):
        try:
            _, runs = document_snapshot(self.document(), self.pictures, trim=True)
            return runs
        except (ValueError, TypeError, UnicodeError) as error:
            self._formatting_error = str(error)
            return []

    def structured_complete(self):
        if getattr(self, "_formatting_restore_error", ""):
            self.setToolTip(self._formatting_restore_error)
            return False
        try:
            text, runs = document_snapshot(self.document(), self.pictures, trim=True)
            validate_runs(text, runs)
            self._formatting_error = ""
            return True
        except (ValueError, TypeError, UnicodeError) as error:
            self._formatting_error = str(error)
            self.setToolTip(str(error))
            return False

    def apply_structured_runs(self, runs, offset=0):
        apply_document_runs(self.document(), self.pictures, runs, offset)

    def persist_styles(self, key, revision, text, runs):
        try:
            validate_runs(text, runs)
            if type(revision) is not int or revision < 1:
                return False
            prefs = QSettings("AgentRiskLayer", "ENKYRON")
            name = "Mail/Styles/" + str(key)
            if runs:
                prefs.setValue(name, json.dumps([revision, hashlib.sha256(text.encode()).hexdigest(), runs]))
            else:
                prefs.remove(name)
            prefs.sync()
            return prefs.status() == QSettings.Status.NoError
        except (ValueError, TypeError, UnicodeError):
            return False

    def restore_styles(self, draft):
        self._formatting_restore_error = ""
        if not draft.get("id"):
            return
        prefs = QSettings("AgentRiskLayer", "ENKYRON")
        raw = prefs.value("Mail/Styles/" + str(draft["id"]), "")
        if not raw:
            return
        try:
            if not isinstance(raw, str) or len(raw) > 1600000:
                raise ValueError("Saved formatting is invalid or too large")
            revision, digest, runs = json.loads(raw)
            text = self.toPlainText().strip()
            if revision != draft.get("revision") or digest != hashlib.sha256(text.encode()).hexdigest():
                raise ValueError("Saved formatting belongs to a different draft revision")
            validate_runs(text, runs)
            self.setUndoRedoEnabled(False)
            leading = utf16_length(self.toPlainText()[:len(self.toPlainText()) - len(self.toPlainText().lstrip())])
            self.apply_structured_runs(runs, leading)
        except (ValueError, TypeError, IndexError, OverflowError, UnicodeError) as error:
            self._formatting_restore_error = str(error) + ". Reopen the correct revision or explicitly keep plain text."
            self.setToolTip(self._formatting_restore_error)
        finally:
            self.setUndoRedoEnabled(True)

    def discard_unavailable_formatting(self):
        if self.isReadOnly() or not self._formatting_restore_error:
            return
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(self, "Keep plain text?",
                "The saved formatting could not be restored. Keep the visible text without "
                "the missing styles, links or images? The original stored copy is not changed until saving.",
                buttons.Yes | buttons.No, buttons.No) != buttons.Yes:
            return
        text = self.toPlainText().replace("\ufffc", "[Image unavailable]")
        self.setPlainText(text)
        self.pictures.clear()
        self._formatting_restore_error = ""
        self.setToolTip("")
        self.document().setModified(True)
        self.textChanged.emit()

    def create_table(self, rows, columns):
        if self.isReadOnly() or not self.rich_enabled or not getattr(self, "allow_tables", True):
            return False
        if type(rows) is not int or type(columns) is not int or not 1 <= rows <= MAX_ROWS or not 1 <= columns <= MAX_COLUMNS:
            raise ValueError("Choose 1-20 rows and 1-8 columns")
        cursor = self.textCursor()
        if cursor.currentTable() is not None:
            raise ValueError("Insert the new table outside the current table")
        if cursor.hasSelection():
            raise ValueError("Place the cursor where the table should be inserted; selected text is kept")
        text, runs = document_snapshot(self.document(), self.pictures, trim=True)
        stats = validate_runs(text, runs)
        if stats.tables >= MAX_TABLES or stats.cells + rows * columns > MAX_CELLS:
            raise ValueError("The message already contains the maximum number of tables or cells")
        staged = self.document().clone()
        try:
            probe = QTextCursor(staged)
            probe.setPosition(cursor.position())
            probe.insertTable(rows, columns, table_format())
            candidate, styles = document_snapshot(staged, self.pictures, trim=True)
            validate_runs(candidate, styles)
        finally:
            staged.deleteLater()
        cursor.beginEditBlock()
        table = cursor.insertTable(rows, columns, table_format())
        cursor.endEditBlock()
        self.setTextCursor(table.cellAt(0, 0).firstCursorPosition())
        self.setCurrentCharFormat(QTextCharFormat())
        self.setFocus()
        return True

    def insert_native_table(self):
        if self.isReadOnly() or not self.rich_enabled or not getattr(self, "allow_tables", True):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Insert table")
        form = QFormLayout(dialog)
        rows, columns = QSpinBox(dialog), QSpinBox(dialog)
        rows.setRange(1, MAX_ROWS)
        columns.setRange(1, MAX_COLUMNS)
        rows.setValue(3)
        columns.setValue(3)
        form.addRow("Rows", rows)
        form.addRow("Columns", columns)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._document_action(lambda: self.create_table(rows.value(), columns.value()))

    def edit_table(self, action, cursor=None):
        if self.isReadOnly() or not self.rich_enabled:
            return False
        cursor = QTextCursor(cursor or self.textCursor())
        table = cursor.currentTable()
        if table is None or cursor.document() != self.document():
            return False
        cell = table.cellAt(cursor)
        row, column = cell.row(), cell.column()
        if action.startswith("row-") and action != "row-delete" and table.rows() >= MAX_ROWS:
            raise ValueError("A table supports at most 20 rows")
        if action.startswith("column-") and action != "column-delete" and table.columns() >= MAX_COLUMNS:
            raise ValueError("A table supports at most eight columns")
        if action in {"row-before", "row-after", "column-before", "column-after"}:
            text, runs = document_snapshot(self.document(), self.pictures, trim=True)
            stats = validate_runs(text, runs)
            extra = table.columns() if action.startswith("row-") else table.rows()
            added_text = (3 * table.columns() + 2 if action.startswith("row-") else 3 * table.rows())
            if utf16_length(text) + added_text > MAX_BODY:
                raise ValueError("The message text is too long for more cells")
            if stats.cells + extra > MAX_CELLS:
                raise ValueError("A message supports at most 400 table cells")
        allowed = {"row-before", "row-after", "row-delete", "column-before", "column-after", "column-delete", "delete"}
        if action not in allowed:
            raise ValueError("Unknown table operation")
        cursor.beginEditBlock()
        try:
            if action == "row-before":
                table.insertRows(row, 1)
            elif action == "row-after":
                table.insertRows(row + 1, 1)
            elif action == "column-before":
                table.insertColumns(column, 1)
            elif action == "column-after":
                table.insertColumns(column + 1, 1)
            elif action == "row-delete":
                table.removeRows(row, 1)
            elif action == "column-delete":
                table.removeColumns(column, 1)
            else:
                cursor.setPosition(table.firstPosition() - 1)
                cursor.setPosition(table.lastPosition() + 1, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
        finally:
            cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()
        return True

    def set_named_link(self, label, href, cursor=None):
        if self.isReadOnly() or not self.rich_enabled:
            return False
        validate_mail_link(href)
        checked_text(label)
        if not isinstance(label, str) or not label.strip() or any(ch in label for ch in "\r\n\ufffc\u2028\u2029"):
            raise ValueError("Use a non-empty, single-line link label without images")
        cursor = _anchor_cursor(self, cursor)
        if cursor.document() != self.document() or cursor.hasComplexSelection():
            raise ValueError("Choose text within a single paragraph")
        if any(ch in cursor.selectedText() for ch in "\ufffc\u2028\u2029"):
            raise ValueError("Select text on one line, without a table or an image")
        fmt = QTextCharFormat()
        fmt.setAnchor(True)
        fmt.setAnchorHref(href)
        fmt.setToolTip(href)
        fmt.setFontUnderline(True)
        fmt.setForeground(QColor(COLORS[1]))
        cursor.beginEditBlock()
        if cursor.selectedText() == label:
            cursor.mergeCharFormat(fmt)
        else:
            original = cursor.charFormat()
            original.merge(fmt)
            cursor.insertText(label, original)
        cursor.endEditBlock()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.setCurrentCharFormat(QTextCharFormat())
        self.setFocus()
        return True

    def edit_named_link(self):
        if self.isReadOnly() or not self.rich_enabled:
            return
        cursor = _anchor_cursor(self)
        label = cursor.selectedText()
        href = cursor.charFormat().anchorHref() or (label if label.startswith("https://") else "https://")
        dialog = QDialog(self)
        dialog.setWindowTitle("Insert or edit link")
        form = QFormLayout(dialog)
        text_field, address_field = QLineEdit(label), QLineEdit(href)
        text_field.setMaxLength(20000)
        address_field.setMaxLength(2048)
        form.addRow("Display text", text_field)
        form.addRow("HTTPS address", address_field)
        note = QLabel("The destination is included in the plain-text version of the message.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(dialog.reject)
        def accept():
            try:
                self.set_named_link(text_field.text() or address_field.text(), address_field.text(), cursor)
            except ValueError as error:
                note.setText(str(error))
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        form.addRow(buttons)
        dialog.resize(520, 200)
        dialog.exec()

    def remove_named_link(self, cursor=None):
        if self.isReadOnly() or not self.rich_enabled:
            return False
        cursor = _anchor_cursor(self, cursor)
        if not cursor.hasSelection():
            return False
        fmt = QTextCharFormat()
        fmt.setAnchor(False)
        fmt.setFontUnderline(False)  # Do not reactivate legacy underlined-URL auto-links.
        fmt.setAnchorHref("")
        fmt.setToolTip("")
        cursor.beginEditBlock()
        cursor.mergeCharFormat(fmt)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()
        return True

    def paste_structured(self):
        if self.isReadOnly():
            return
        mime = QGuiApplication.clipboard().mimeData()
        if mime is None:
            return
        fallback = mime.text() if mime.hasText() else ""
        markup = safe_compose_html(mime.html()) if self.rich_enabled and mime.hasHtml() else None
        if markup is None:
            if fallback:
                self.insertPlainText(fallback)
            return
        source = QTextDocument()
        try:
            source.setHtml(markup)
            text, runs = document_snapshot(source, {}, trim=False)
            stats = validate_runs(text, runs)
            if stats.tables and (self.textCursor().currentTable() is not None or not getattr(self, "allow_tables", True)):
                raise ValueError("Tables cannot be pasted in this location")
            staged = self.document().clone()
            try:
                probe = QTextCursor(staged)
                current = self.textCursor()
                probe.setPosition(current.selectionStart())
                probe.setPosition(current.selectionEnd(), QTextCursor.MoveMode.KeepAnchor)
                start = probe.selectionStart()
                probe.insertText(text, QTextCharFormat())
                _apply(staged, dict(self.pictures), runs, start)
                candidate, styles = document_snapshot(staged, self.pictures, trim=True)
                validate_runs(candidate, styles)
            finally:
                staged.deleteLater()
        except (ValueError, TypeError, UnicodeError):
            if fallback:
                self.insertPlainText(fallback)
                self.setToolTip("Clipboard formatting was unsupported; all available plain text was kept")
            return
        finally:
            source.deleteLater()
        cursor = self.textCursor()
        start = cursor.selectionStart()
        cursor.beginEditBlock()
        cursor.insertText(text, QTextCharFormat())
        _apply(self.document(), self.pictures, runs, start)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def _document_action(self, action):
        try:
            return action()
        except (ValueError, TypeError, UnicodeError) as error:
            QMessageBox.warning(self, "Message formatting", str(error))
            return False

    def add_document_context_actions(self, menu, position):
        if not self.isReadOnly() and self._formatting_restore_error:
            menu.addAction("Keep plain text without unavailable formatting...", self.discard_unavailable_formatting)
        if self.isReadOnly() or not self.rich_enabled:
            return
        cursor = self.cursorForPosition(position)
        linked = _anchor_cursor(self, cursor)
        if linked.hasSelection() and linked.charFormat().anchorHref():
            menu.addAction("Edit link...", lambda: (self.setTextCursor(linked), self.edit_named_link()))
            menu.addAction("Remove link", lambda: self.remove_named_link(linked))
        table = cursor.currentTable()
        if table is not None:
            submenu = menu.addMenu("Table")
            for title, action in (("Insert row above", "row-before"), ("Insert row below", "row-after"),
                                  ("Insert column before", "column-before"), ("Insert column after", "column-after"),
                                  ("Delete row", "row-delete"), ("Delete column", "column-delete"),
                                  ("Delete table", "delete")):
                submenu.addAction(title, lambda checked=False, action=action:
                    self._document_action(lambda: self.edit_table(action, cursor)))

    def keyPressEvent(self, event):
        # Qt appends a row on Tab in the last cell; enforce the same limits.
        cursor = self.textCursor()
        table = cursor.currentTable()
        if (table is not None and event.key() == Qt.Key.Key_Tab
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            cell = table.cellAt(cursor)
            if cell.row() == table.rows() - 1 and cell.column() == table.columns() - 1:
                text, runs = document_snapshot(self.document(), self.pictures, trim=True)
                try:
                    stats = validate_runs(text, runs)
                    full = (table.rows() >= MAX_ROWS or stats.cells + table.columns() > MAX_CELLS
                            or utf16_length(text) + 3 * table.columns() + 2 > MAX_BODY)
                except (ValueError, TypeError, UnicodeError):
                    full = True
                if full:
                    cursor.setPosition(table.lastPosition() + 1)
                    self.setTextCursor(cursor)
                    event.accept()
                    return
        super().keyPressEvent(event)
