"""Native ENKYRON Inbox: local-first Mail with inert HTML previews.

Mailbox permissions and Resend access remain in the existing backend.
"""
import json
import re
from datetime import datetime
from html import escape

if __package__:
    from .enkyron_mail_html import archive_text, safe_mail_html, _mail_image_url
else:
    from enkyron_mail_html import archive_text, safe_mail_html, _mail_image_url

from PySide6.QtCore import QDateTime, QProcess, QEvent, QPersistentModelIndex, QTimer, QSettings, QSignalBlocker, Qt, Signal, QBuffer, QByteArray, QIODevice, QMimeData, QPoint, QRect, QSize, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPen, QTextImageFormat, QTextCharFormat, QIcon, QKeySequence, QShortcut, QFont, QImageReader, QPixmap, QDrag, QPainter, QColor, QBrush, QTextDocument, QImage
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QSizePolicy, QLayout, QStyledItemDelegate, QStyle, QTextEdit, QDialog, QFormLayout, QAbstractItemView, QSlider, QTabBar, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSplitter,
    QStackedWidget, QVBoxLayout, QWidget, QTreeWidget, QTreeWidgetItem, QInputDialog,
    QTextBrowser, QMessageBox, QScrollArea, QCheckBox, QToolButton,
)


def _display_date(value):
    """Short local display only; preserve untrusted values as plain text."""
    if not isinstance(value, str) or not value:
        return ""
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return instant.astimezone().strftime("%d %b %Y · %H:%M")
    except (ValueError, OverflowError):
        return value[:32]


_MAIL_THREAD_MIME = "application/x-enkyron-local-mail-thread"
_MAIL_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)


def _sender_badge(sender):
    name = _safe_sender_label(sender).split("@", 1)[0]
    words = re.findall(r"[^\W_]+", name, re.UNICODE)
    initials = (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper() if words else "?"
    palette = (("#dceeff", "#215b97"), ("#d8f2ed", "#12685d"),
               ("#f0e5fd", "#72409a"), ("#ffead7", "#91451e"),
               ("#fbe2eb", "#92355c"), ("#e2e7fb", "#405598"))
    return initials[:2], *palette[sum(map(ord, name.casefold())) % len(palette)]


_SECTION = Qt.ItemDataRole.UserRole + 20
_MAIL_TIME = _SECTION + 1
_LIST_ORDER = _SECTION + 2


def _date_section(stamp, today):
    """Local calendar days, Monday-based weeks, independent of DST."""
    if stamp is None:
        return "No date"
    day = datetime.fromtimestamp(stamp).date()
    age = (today - day).days
    if age < 0:
        return "Future"
    if age == 0:
        return "Today"
    if age == 1:
        return "Yesterday"
    if age <= today.weekday():
        return "This week"
    if age <= today.weekday() + 7:
        return "Last week"
    return "Older"


class ConversationDelegate(QStyledItemDelegate):
    """Paint compact rows without changing searchable text, selection or drag data."""
    role = Qt.ItemDataRole.UserRole + 10
    preview_lines = 1
    show_initials = True
    compact = False

    def rows(self, index):
        if self.compact:
            return 3
        return 3 + (self.preview_lines if index.data(self.role + 4) else 0)

    def sizeHint(self, option, index):
        if index.data(_SECTION):
            return QSize(100, max(30, option.fontMetrics.height() + 12))
        if self.compact and index.data(self.role):
            return QSize(100, 3 * option.fontMetrics.height() + 16)
        if not index.data(self.role):
            return super().sizeHint(option, index)
        return QSize(100, max(78, self.rows(index) * (option.fontMetrics.height() + 2) + 18))

    def paint(self, painter, option, index):
        if index.data(_SECTION):
            painter.save()
            try:
                r = option.rect
                painter.fillRect(r, QColor("#e5f1f4"))
                painter.setPen(QColor("#145b6d"))
                font = QFont(option.font)
                font.setBold(True)
                painter.setFont(font)
                title, count = index.data().split("\t")
                painter.drawText(r.adjusted(10, 0, -40, 0), Qt.AlignmentFlag.AlignVCenter, title)
                painter.drawText(r.adjusted(0, 0, -12, 0),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count)
            finally:
                painter.restore()
            return
        fields = index.data(self.role)
        if not fields:
            return super().paint(painter, option, index)
        sender, subject, date, detail, tags = fields
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        focused = option.state & QStyle.StateFlag.State_HasFocus
        unread = bool(index.data(self.role + 1))
        flagged = bool(index.data(self.role + 2))
        r = option.rect
        painter.save()
        try:
            painter.setClipRect(r)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(r, QColor("#dceff5" if selected else "#edf5fb" if hover
                                      else "#f5faff" if unread else "#ffffff"))
            painter.fillRect(r.left(), r.bottom(), r.width(), 1, QColor("#dbe5ec"))
            if selected or unread:
                painter.fillRect(r.left(), r.top(), 4, r.height(), QColor("#117484" if selected else "#2476c9"))
            if focused:
                painter.setPen(QColor("#579aa9"))
                painter.drawRect(r.adjusted(0, 0, -1, -1))
            x, end = r.left()+12, r.right()-10
            lines = self.rows(index)
            line = (r.height()-16)//lines
            y = r.top()+8
            def draw(text, left, right, top, color, bold=False, small=False, center=False):
                font = QFont(option.font)
                font.setBold(bold)
                if small:
                    font.setPixelSize(max(11, option.fontMetrics.height()-5))
                painter.setFont(font)
                painter.setPen(QColor(color))
                width = max(0, right-left)
                value = painter.fontMetrics().elidedText(" ".join(text.split()), Qt.TextElideMode.ElideRight, width)
                painter.drawText(QRect(left, top, width, line),
                                 Qt.AlignmentFlag.AlignCenter if center else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                 value)
            if self.show_initials and r.width() >= 285:
                initials, bg, fg = _sender_badge(sender)
                center = y + line
                painter.setBrush(QColor(bg))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(x, center-17, 34, 34)
                draw(initials, x, x+34, center-line//2, fg, True, True, True)
                x += 44
            if flagged:
                draw("★", end-20, end, y, "#a76900", True)
                end -= 22
            if date and end-x > 145:
                width = min((end-x)//2, option.fontMetrics.horizontalAdvance(date)+6)
                draw(date, end-width, end, y, "#536d81", small=True)
                end -= width+5
            right = r.right()-10
            draw(sender, x, end, y, "#142f46", True)
            draw(subject, x, right, y+line, "#175ca1" if unread else "#274257", unread)
            if lines > 3:
                preview = index.data(self.role + 4)
                if lines == 5:
                    from PySide6.QtGui import QTextLayout, QTextOption
                    font = QFont(option.font)
                    font.setBold(False)
                    font.setPixelSize(max(11, option.fontMetrics.height()-5))
                    layout = QTextLayout(preview, font)
                    wrap = QTextOption()
                    wrap.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
                    layout.setTextOption(wrap)
                    layout.beginLayout()
                    first = layout.createLine()
                    first.setLineWidth(max(1, right-x))
                    cut = first.textLength()
                    layout.endLayout()
                    # Qt counts UTF-16 units, including both halves of an emoji.
                    raw = preview.encode("utf-16-le")
                    draw(raw[:2*cut].decode("utf-16-le"), x, right, y+2*line, "#506678", small=True)
                    preview = raw[2*cut:].decode("utf-16-le")
                draw(preview, x, right, y+(lines-2)*line, "#506678", small=True)
            foot = y+(lines-1)*line
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QIcon) and not icon.isNull():
                icon.paint(painter, QRect(x, foot+(line-12)//2, 12, 12))
                x += 17
            tone = index.data(self.role + 3) or "#4b6577"
            draw("  ·  ".join(t for t in (tags, detail) if t), x, right, foot, tone, small=True)
        finally:
            painter.restore()


def _conversation_preview(entry, record):
    text = record.get("preview")
    if isinstance(text, str):
        entry.setData(ConversationDelegate.role + 4, " ".join(text[:240].split()))


def _conversation_fields(entry, sender, subject, date, detail, tags=""):
    # The full timestamp and address remain in the native item and tooltip.
    compact = date
    if re.fullmatch(r"\d\d \w+ \d{4} · \d\d:\d\d", date):
        today = datetime.now().strftime("%d %b %Y")
        compact = date[-5:] if date.startswith(today) else date.split(" · ")[0]
    entry.setData(ConversationDelegate.role, [sender, subject, compact, detail, tags])


def _folder_icon(key):
    """Consistent small outlines even without a desktop icon theme."""
    paths = {
        "inbox": [[(2,10),(5,3),(15,3),(18,10),(18,16),(2,16),(2,10),(7,10),(8,12),(12,12),(13,10),(18,10)]],
        "sent": [[(2,8),(18,2),(13,18),(9,11),(2,8)],[(9,11),(18,2)]],
        "scheduled": [[(6,2),(14,2),(18,6),(18,14),(14,18),(6,18),(2,14),(2,6),(6,2)],[(10,5),(10,10),(14,12)]],
        "drafts": [[(3,13),(13,3),(17,7),(7,17),(2,18),(3,13)],[(11,5),(15,9)]],
        "archive": [[(2,3),(18,3),(18,7),(2,7),(2,3)],[(4,7),(4,17),(16,17),(16,7)],[(8,11),(12,11)]],
        "spam": [[(10,2),(19,17),(1,17),(10,2)],[(10,7),(10,11)],[(10,13),(10,14)]],
        "trash": [[(2,5),(18,5)],[(7,5),(7,2),(13,2),(13,5)],[(4,5),(5,18),(15,18),(16,5)],[(8,8),(8,15)],[(12,8),(12,15)]],
        "unread": [[(2,4),(18,4),(18,16),(2,16),(2,4),(10,11),(18,4)]],
        "read": [[(2,8),(10,2),(18,8),(18,18),(2,18),(2,8),(10,13),(18,8)]],
        "categories": [[(2,3),(10,3),(18,11),(11,18),(2,9),(2,3)],[(6,7),(7,7)]],
        "star": [[(10,1),(13,7),(19,8),(14,12),(16,19),(10,15),(4,19),(6,12),(1,8),(7,7),(10,1)]],
        "folder": [[(2,16),(2,4),(8,4),(10,6),(18,6),(18,16),(2,16)]],
    }
    pix = QPixmap(40, 40)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    color = {"inbox":"#126e88", "spam":"#995a16", "trash":"#a34654"}.get(key, "#486782")
    p.setPen(QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if key == "starred":
        p.setPen(QColor("#a76900"))
        p.setBrush(QColor("#f5b629"))
        p.drawPolygon([QPoint(x, y) for x, y in paths["star"][0]])
        key = "star"
    for points in paths.get(key, paths["folder"]):
        p.drawPolyline([QPoint(x,y) for x,y in points])
    p.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def _notification_icon(enabled):
    pix = QPixmap(40, 40)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#146b7b" if enabled else "#566574"), 3,
                        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawArc(9, 6, 22, 22, 0, 180 * 16)
    painter.drawLine(20, 3, 20, 6)
    for x, edge in ((9, 5), (31, 35)):
        painter.drawLine(x, 17, x, 24)
        painter.drawLine(x, 24, edge, 29)
    painter.drawLine(5, 29, 35, 29)
    painter.drawArc(16, 30, 8, 6, 180 * 16, 180 * 16)
    if not enabled:
        painter.drawLine(4, 4, 36, 36)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def _envelope_icon():
    pix = QPixmap(152, 120)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#daedf5"))
    p.drawEllipse(20, 4, 112, 112)
    p.setPen(QPen(QColor("#19788a"), 4))
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(35, 34, 82, 54, 8, 8)
    p.drawLine(37, 39, 76, 66)
    p.drawLine(76, 66, 115, 39)
    p.end()
    pix.setDevicePixelRatio(2)
    return pix


class ConversationActions(QFrame):
    """One floating toolbar, bound to a model index, never to the selection."""

    def __init__(self, view):
        listing = view.thread_list
        super().__init__(listing.viewport())
        self.view = view
        self.index = QPersistentModelIndex()
        self.setObjectName("conversationActions")
        self.setStyleSheet("""
            #conversationActions {background:#f4fbfd; border:1px solid #aacbd5; border-radius:6px}
            #conversationActions QToolButton {border:none; padding:0; background:transparent; border-radius:4px}
            #conversationActions QToolButton:hover {background:#cbe9ef}
            #conversationActions QToolButton#trash:hover {background:#ffdee2}
            #conversationActions QToolButton:pressed {background:#a8d6df}
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 1, 2, 1)
        layout.setSpacing(2)
        self.icons = {key: _folder_icon(key) for key in
                      ("read", "unread", "star", "starred", "categories", "archive", "trash")}
        self.buttons = {}
        for key in ("read", "star", "categories", "archive", "trash"):
            button = QToolButton(self)
            button.setObjectName(key)
            button.setFixedSize(27, 24)
            button.setIconSize(QSize(18, 18))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, name=key: self.run(name))
            layout.addWidget(button)
            self.buttons[key] = button
        self.hide()
        listing.viewport().installEventFilter(self)
        listing.verticalScrollBar().valueChanged.connect(self.hide)
        listing.model().modelAboutToBeReset.connect(self.hide)
        listing.model().rowsAboutToBeRemoved.connect(self.hide)
        listing.model().dataChanged.connect(self.hide)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseMove:
            if event.buttons() or event.modifiers():
                self.hide()
            else:
                self.present(self.view.thread_list.indexAt(event.position().toPoint()))
        elif kind in (QEvent.Type.Leave, QEvent.Type.Resize, QEvent.Type.Hide,
                      QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self.hide()
        return False

    def target(self, index):
        v = self.view
        if (not index.isValid() or not v.local_mode or v.connection_state != "connected"
                or v._grouping or v._batch_pending or v._step_busy
                or v.thread_list.isRowHidden(index.row())):
            return None
        role = Qt.ItemDataRole.UserRole
        ref, folder, offset = (index.data(role + k) for k in range(3))
        if (not isinstance(ref, tuple) or len(ref) != 2 or ref[0] not in v._mailboxes
                or not isinstance(ref[1], str) or not _MAIL_UUID.fullmatch(ref[1])
                or not isinstance(folder, str) or folder in ("", "drafts", "hidden")
                or not isinstance(offset, int) or not 0 <= offset < len(v.items)):
            return None
        record = v.items[offset]
        if (record.get("mailbox", ref[0]), record.get("id")) != ref:
            return None
        return ref, folder, record

    def present(self, index):
        target = self.target(index)
        if not target:
            self.hide()
            return
        if not self.isHidden() and self.index == index:
            return
        self.index = QPersistentModelIndex(index)
        ref, folder, record = target
        unread, flagged = record.get("unread"), record.get("flagged")
        editing = not self.view.reply_editor.isHidden()
        choices = {
            "read": ("read", "Mark as read") if unread else ("unread", "Mark as unread"),
            "star": ("starred", "Remove star") if flagged else ("star", "Add star"),
            "categories": ("categories", "Categories…"),
            "archive": ("archive", "Move to local Archive"),
            "trash": ("trash", "Move to local Trash…"),
        }
        for key, button in self.buttons.items():
            icon, tip = choices[key]
            button.setIcon(self.icons[icon])
            button.setAccessibleName(tip)
            button.setToolTip(tip)
            if key in ("archive", "trash"):
                button.setVisible(not editing and folder not in ("trash", "sent", key))
            elif key == "categories":
                button.setVisible(not editing and folder != "sent")
        rect = self.view.thread_list.visualRect(index)
        self.layout().activate()
        size = self.sizeHint()
        x = rect.right() - size.width() - 6
        y = min(rect.bottom(), self.parentWidget().height()) - size.height() - 2
        if x < 5 or y < max(0, rect.top()):
            self.hide()
            return
        self.setGeometry(QRect(QPoint(x, y), size))
        self.show()
        self.raise_()

    def run(self, key):
        index = self.index
        target = self.target(index)
        if not target or not self.buttons[key].isVisible():
            return
        v = self.view
        ref, folder, record = target
        pos = self.buttons[key].mapToGlobal(QPoint(0, self.height()))
        self.hide()
        if key == "read":
            v.localReadRequested.emit(*ref, not record.get("unread"))
        elif key == "star":
            v.localFlagRequested.emit(*ref, not record.get("flagged"))
        elif not v.reply_editor.isHidden() or folder == "sent":
            return
        elif key == "categories":
            menu = QMenu(self)
            v._category_menu(menu, ref, record, lambda: (
                self.target(index) == target and v.reply_editor.isHidden()))
            menu.exec(pos)
            menu.deleteLater()
        elif key in ("archive", "trash") and folder not in (key, "trash"):
            if key == "trash" and QMessageBox.question(
                    v, "Confirm local move", "Move this conversation to local Trash?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if self.target(index) == target and v.reply_editor.isHidden():
                v._send_batch([dict(mailbox=ref[0], thread_id=ref[1], source=folder, folder=key)])


class MailThreadList(QListWidget):
    """Drag ONLY existing local Inbox conversations; never draft/attachment data."""

    selectionGesture = Signal(bool)
    selectPage = Signal()
    sectionClicked = Signal(str)

    def section_at(self, event):
        return self.indexAt(event.position().toPoint()).data(_SECTION)

    def mouseDoubleClickEvent(self, event):
        if not self.section_at(event):
            super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        pressed = getattr(self, "_pressed_section", None)
        self._pressed_section = None
        if pressed:
            if event.button() == Qt.MouseButton.LeftButton and self.section_at(event) == pressed:
                self.sectionClicked.emit(pressed)
            return
        super().mouseReleaseEvent(event)

    def mousePressEvent(self, event):
        self._pressed_section = self.section_at(event)
        if self._pressed_section:
            return
        if (self.selectionMode() == self.SelectionMode.ExtendedSelection
                and event.button() == Qt.MouseButton.LeftButton):
            self.selectionGesture.emit(bool(event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)))
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.selectionMode() == self.SelectionMode.ExtendedSelection:
            if event.matches(QKeySequence.StandardKey.SelectAll):
                self.selectPage.emit()
                return
            if event.key() == Qt.Key.Key_Escape:
                self.selectionGesture.emit(False)
                return
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home,
                               Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                               Qt.Key.Key_Space):
                self.selectionGesture.emit(bool(event.modifiers() & (
                    Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)))
        super().keyPressEvent(event)

    def mimeData(self, items):
        mime = QMimeData()
        if len(items) != 1:
            return mime
        ref = items[0].data(Qt.ItemDataRole.UserRole)
        origin = items[0].data(Qt.ItemDataRole.UserRole + 1)
        if (isinstance(ref, tuple) and len(ref) == 2
                and ref[0] in ("direction", "support")
                and isinstance(ref[1], str) and _MAIL_UUID.fullmatch(ref[1])
                and isinstance(origin, str) and origin
                and origin not in ("sent", "drafts", "hidden")):
            mime.setData(_MAIL_THREAD_MIME, json.dumps({
                "mailbox": ref[0], "thread_id": ref[1], "source": origin,
            }).encode("utf-8"))
        return mime

    def compact_drag_preview(self, item):
        """Small fixed-size cursor badge instead of dragging the whole email row.

        Never expose the full subject or untrusted message body in the ghost.
        """
        picture = QPixmap(206, 46)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QColor("#86aebc"))
            painter.setBrush(QColor("#e7f4f7"))
            painter.drawRoundedRect(1, 1, 203, 43, 9, 9)
            painter.setPen(QColor("#193447"))
            sender = item.text().splitlines()[0].removeprefix("★ ").removeprefix("● ")
            font = QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            sender = painter.fontMetrics().elidedText(
                sender.strip() or "Conversation", Qt.TextElideMode.ElideRight, 177)
            painter.drawText(QRect(13, 5, 180, 19),
                             Qt.AlignmentFlag.AlignVCenter, sender)
            font.setBold(False)
            font.setPointSize(max(8, font.pointSize() - 1))
            painter.setFont(font)
            painter.setPen(QColor("#4f6c7a"))
            painter.drawText(QRect(13, 24, 180, 17),
                             Qt.AlignmentFlag.AlignVCenter, "Folder or My Day")
        finally:
            painter.end()
        return picture

    def startDrag(self, _supported_actions):
        """Use the existing local-only MIME payload, with a compact visual."""
        selected = self.selectedItems()
        if len(selected) != 1:
            return
        mime = self.mimeData(selected)
        if not mime.hasFormat(_MAIL_THREAD_MIME):
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.compact_drag_preview(selected[0]))
        drag.setHotSpot(QPoint(13, 21))
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)


class InlineMailBrowser(QTextBrowser):
    """ENKYRON_INLINE_MAIL_IMAGES_V1: nonblocking HTTPS images, no active HTML.

    External image requests can disclose an open and the user's IP to senders.
    No cookies, referrer, link navigation, or redirects are supplied.
    """
    MAX_IMAGES = 12
    MAX_BYTES = 1_500_000

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image_network = QNetworkAccessManager(self)
        self._image_pending = {}
        self._image_seen = set()
        self._image_cache = {}
        self.allow_remote_images = False

    def reset_remote_images(self):
        self.allow_remote_images = False
        for reply in list(self._image_pending.values()):
            reply.abort()
            reply.deleteLater()
        self._image_pending.clear()
        self._image_seen.clear()
        self._image_cache.clear()

    def loadResource(self, kind, name):
        if kind != QTextDocument.ResourceType.ImageResource:
            return super().loadResource(kind, name)
        url = name.toString() if isinstance(name, QUrl) else str(name)
        if not self.allow_remote_images or _mail_image_url(url) is None:
            return None
        if url in self._image_cache:
            return self._image_cache[url]
        if url in self._image_seen or len(self._image_seen) >= self.MAX_IMAGES:
            return None
        self._image_seen.add(url)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b'User-Agent', b'ENKYRON-Mail-Image/1.0')
        request.setRawHeader(b'Accept', b'image/png,image/jpeg,image/gif,image/webp')
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(8000)
        reply = self._image_network.get(request)
        self._image_pending[url] = reply
        reply.readyRead.connect(lambda r=reply: r.abort()
                                if r.bytesAvailable() > self.MAX_BYTES else None)
        reply.finished.connect(lambda u=url, r=reply: self._finish_image(u, r))
        return None

    def _finish_image(self, url, reply):
        if self._image_pending.get(url) is not reply:
            reply.deleteLater()
            return
        self._image_pending.pop(url, None)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                return
            if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200:
                return
            length = reply.bytesAvailable()
            if length <= 0 or length > self.MAX_BYTES:
                return
            raw = reply.readAll()
            if len(raw) > self.MAX_BYTES:
                return
            buffer = QBuffer()  # local memory only; never write remote data
            buffer.setData(raw)
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer)
            dimensions = reader.size()
            if not dimensions.isValid() or dimensions.width() > 4096 or dimensions.height() > 4096:
                return
            image = reader.read()
            if image.isNull() or image.width() < 2 or image.height() < 2:
                return
            if image.width() > 700:
                image = image.scaledToWidth(700, Qt.TransformationMode.SmoothTransformation)
            self._image_cache[url] = image
            self.document().addResource(
                QTextDocument.ResourceType.ImageResource, QUrl(url), image)
            self.document().markContentsDirty(0, self.document().characterCount())
            self.viewport().update()
        finally:
            reply.deleteLater()


class MailFolderTree(QTreeWidget):
    """Folder drop target; the existing localMoveRequested backend does the write."""

    threadDropped = Signal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover_folder = None

    def _highlight_folder(self, item):
        if item is self._hover_folder:
            return
        if self._hover_folder is not None:
            self._hover_folder.setBackground(0, QBrush())
        self._hover_folder = item
        if item is not None:
            item.setBackground(0, QBrush(QColor("#cce9e0")))

    def _drop_target(self, mime, at):
        if mime is None or not mime.hasFormat(_MAIL_THREAD_MIME):
            return None
        try:
            data = json.loads(bytes(mime.data(_MAIL_THREAD_MIME)).decode("utf-8"))
        except (UnicodeError, ValueError, TypeError):
            return None
        if (not isinstance(data, dict) or set(data) != {
                "mailbox", "thread_id", "source"}
                or data.get("mailbox") not in ("direction", "support")
                or not isinstance(data.get("thread_id"), str)
                or not _MAIL_UUID.fullmatch(data["thread_id"])
                or not isinstance(data.get("source"), str)):
            return None
        item = self.itemAt(at)
        if item is None:
            return None
        destination = item.data(0, Qt.ItemDataRole.UserRole)
        if (not isinstance(destination, str)
                or destination in ("sent", "drafts", "scheduled", "hidden")
                or destination == data["source"]):
            return None
        return data["mailbox"], data["thread_id"], destination

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(_MAIL_THREAD_MIME):
            event.acceptProposedAction()
        else:
            self._highlight_folder(None)
            event.ignore()

    def dragMoveEvent(self, event):
        position = event.position().toPoint()
        if self._drop_target(event.mimeData(), position):
            self._highlight_folder(self.itemAt(position))
            event.acceptProposedAction()
        else:
            self._highlight_folder(None)
            event.ignore()

    def dragLeaveEvent(self, event):
        self._highlight_folder(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        target = self._drop_target(event.mimeData(), event.position().toPoint())
        self._highlight_folder(None)
        if target:
            self.threadDropped.emit(*target)
            event.acceptProposedAction()
        else:
            event.ignore()


def format_mail_messages(messages):
    """Safe text-only conversation rendering; never interpret HTML or links."""
    if not isinstance(messages, list):
        return ""
    parts = []
    for item in messages[:50]:
        if not isinstance(item, dict):
            continue
        recipients = item.get("to") if isinstance(item.get("to"), list) else []
        header = "From: {}\nTo: {}\nDate: {}\nSubject: {}".format(
            str(item.get("from") or "")[:254],
            ", ".join(str(v) for v in recipients[:20])[:500],
            str(item.get("created_at") or "")[:64],
            str(item.get("subject") or "")[:300],
        )
        reader = item.get("reader_text")
        body = (reader[:120000] if isinstance(reader, str) and reader.strip()
                else str(item.get("text") or "")[:20000])
        if not body.strip() and isinstance(item.get("html_inert"), str):
            try:
                body = archive_text(item["html_inert"][:20000])
            except (ValueError, AssertionError):
                body = ""
        if not body and item.get("html_only"):
            body = "[HTML-only message: safe text preview not available]"
        if item.get("reader_more"):
            body += "\n\n[Use Read full text for the remaining content.]"
        elif not reader and (item.get("preview_truncated") or item.get("html_preview_truncated")):
            body += ("\n\n[PREVIEW ONLY: full original text is stored in "
                     "NEMORYTH. This pane shows at most 20,000 characters.]")
        if item.get("archive_state") == "incomplete":
            body += "\n\n[ARCHIVE INCOMPLETE: verify provider source.]"
        try:
            quarantined = int(item.get("attachment_count") or 0)
        except (ValueError, TypeError):
            quarantined = 0
        if quarantined > 0:
            body += ("\n\n[{} attachment reference(s) quarantined in "
                     "NEMORYTH: file contents are NOT stored or approved "
                     "for opening yet.]").format(quarantined)
        parts.append(header + "\n\n" + body)
    return ("\n\n" + ("─" * 30) + "\n\n").join(parts)


def _safe_sender_label(sender):
    """Prefer a readable display name; keep the full address in the tooltip."""
    raw = str(sender or "").strip()
    if "<" in raw and raw.endswith(">"):
        name = raw.rsplit("<", 1)[0].strip().strip('"')
        if name:
            return name[:55]
    return raw[:52] + ("…" if len(raw) > 52 else "")


class ReaderSubject(QLabel):
    """Keep the full subject for accessibility, previews and draft actions."""
    def __init__(self, text):
        super().__init__()
        self.setObjectName("enkyronMailSubject")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(96)
        self.setStyleSheet("color:#112f48; font-size:18px; font-weight:600;")
        self.setText(text)

    def setText(self, text):
        super().setText(text)
        self.setToolTip("<qt>" + escape(text) + "</qt>" if text else "")

    def sizeHint(self):
        return QSize(0, self.fontMetrics().height() + 6)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        caption = self.fontMetrics().elidedText(
            " ".join(self.text().split()), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading, caption)
        painter.end()


def _conversation_body(body, index, expanded_quotes):
    """Work only on escaped text or inert markup. Preserve code and original sources."""
    if re.search(r"<(?:pre|code)>", body):
        return body
    body = re.sub(r"(?:<br>(?:\s|&nbsp;)*){3,}", "<br><br>", body)
    body = re.sub(r"(?:<(?:div|p)>(?:\s|&nbsp;|<br>)*</(?:div|p)>\s*){2,}", "<br>", body)
    if expanded_quotes is None:
        return body
    # A reply attribution must start on its own line with an author or date.
    # Never collapse a standalone blockquote or an inline response to > lines.
    starts = r"(?:^|<br>|<div>|<p>|<hr>)(?:[ \t\r\n]|&nbsp;)*(?:-+ *)?(?:On |Le |Original Message)"
    for line in re.finditer(starts, body, re.I):
        pos = line.start()
        sample = body[pos:pos + 1200]
        header = re.sub(r"<(?:br|/?(?:div|p|blockquote|hr))>", "\n", sample)
        header = re.sub(r"<[^>]*>", "", header).replace("&nbsp;", " ").strip()
        first = header.split("\n", 1)[0].strip()
        match = re.fullmatch(r"-* *(?:On .{4,600} wrote|Le .{4,600} a écrit) *(?:: *-*|-{2,})", first, re.I)
        if not ((match and re.search(r"@|\d{4}", first)) or
                (re.fullmatch(r"-{2,} *Original Message *-{2,}", first, re.I)
                 and re.search(r"\n\s*From:", header, re.I))):
            continue
        if not re.sub(r"<[^>]*>", "", body[:pos]).replace("&nbsp;", "").strip():
            continue
        if not header[len(first):].strip() and len(sample) < 1200:
            continue
        shown = index in expanded_quotes
        link = (f'<a href="enkyron-history:{index}" style="color:#176e81;">'
                + ("Hide quoted message" if shown else "Show quoted message") + "</a>")
        if shown:
            return body[:pos] + "<br>" + link + "<br>" + body[pos:]
        # Balance the already sanitised prefix before the next message card.
        prefix = body[:pos]
        stack = []
        for closing, tag in re.findall(r"<(/?)([a-z0-9]+)>", prefix):
            if tag in ("br", "hr"):
                continue
            if closing:
                if stack and stack[-1] == tag:
                    stack.pop()
            else:
                stack.append(tag)
        return prefix + "".join(f"</{tag}>" for tag in reversed(stack)) + "<br>" + link
    return body


def format_mail_message_cards(messages, allow_remote_images=False, *, plain_view=False,
                              thread_subject=None, expanded_quotes=None):
    """Only OUR generated HTML. Provider HTML/URLs are never interpreted.

    All external fields are escaped. No remote images are included by default.
    Explicit consent permits bounded HTTPS images; no active HTML or links.
    """
    if not isinstance(messages, list):
        return ""
    cards = []
    for index, item in enumerate(messages[:50], start=1):
        if not isinstance(item, dict):
            continue
        def safe(value, size):
            return escape(str(value or "")[:size], quote=True)
        sender = safe(item.get("from"), 254) or "Unknown sender"
        to = item.get("to") if isinstance(item.get("to"), list) else []
        recipient = safe(", ".join(str(x) for x in to[:20]), 500)
        sent = safe(_display_date(item.get("created_at")), 80)
        subject = safe(item.get("subject") or "(No subject)", 300)
        plain = str(item.get("text") or "")[:20000]
        reader = item.get("reader_text")
        expanded = isinstance(reader, str) and bool(reader.strip())
        html_source = item.get("html_inert")
        formatted = ""
        if not expanded or allow_remote_images:
            formatted = safe_mail_html(html_source, allow_remote_images=allow_remote_images)
        def paragraphs(value):
            return escape(value, quote=True).replace("\r\n", "\n").replace(
                "\r", "\n").replace("\n", "<br>")
        notices = []
        if plain_view and not expanded:
            try:
                plain = plain.strip() or archive_text((html_source or "")[:20000])
            except (TypeError, ValueError, AssertionError):
                plain = ""
            formatted = ""
        if expanded:
            # Revalidate at the display boundary even for local bridge output.
            markup = "" if plain_view else safe_mail_html(item.get("reader_markup"), allow_remote_images=allow_remote_images, limit=120000)
            body = markup if markup and len(markup) < 120000 else paragraphs(reader[:120000])
            if item.get("reader_more"):
                notices.append("Long message · Read full text to continue.")
            if allow_remote_images and formatted and "<img " not in markup:
                images = re.findall(r'<img src="[^"]*" alt="[^"]*">', formatted)
                if images:
                    body += "<br>" + "<br>".join(images)
        else:
            # A newsletter may start with tracking pixels or layout-only markup.
            visible = re.sub(r"<[^>]*>", "", formatted).strip()
            if allow_remote_images and "<img " in formatted and not visible and plain.strip():
                body = paragraphs(plain) + "<br>" + formatted
            elif plain.strip() and (not visible or (
                    item.get("html_preview_truncated") and len(plain) > len(visible))):
                body = paragraphs(plain)
            elif visible or (allow_remote_images and formatted):
                body = formatted
            else:
                body = paragraphs(plain) or "No readable text in this message. Images may contain the content."
            if item.get("preview_truncated") or item.get("html_preview_truncated"):
                notices.append("Partial message · Read full text to check the archive.")
        body = _conversation_body(body, index - 1, expanded_quotes)
        if item.get("archive_state") == "incomplete":
            notices.append("Archive incomplete — source verification required")
        try:
            attachments = max(0, int(item.get("attachment_count") or 0))
        except (TypeError, ValueError):
            attachments = 0
        if attachments:
            label = "attachment" if attachments == 1 else "attachments"
            notices.append(f"{attachments} {label} · Contents not approved for opening")
        # Only manifest metadata is presented. No download button or file URL.
        attachment_lines = []
        refs = item.get("attachment_previews")
        if isinstance(refs, list):
            for ref_index, detail in enumerate(refs[:8]):
                if not isinstance(detail, dict):
                    continue
                filename = escape(str(detail.get("filename") or
                                      "Unnamed attachment")[:120], quote=True)
                try:
                    size = int(detail.get("size"))
                except (TypeError, ValueError):
                    size = -1
                display_size = (" · {} bytes".format(size)
                                if 0 <= size <= 26214400 else "")
                if re.fullmatch(r"image-?[0-9]+[.](png|jpe?g)", filename, re.I):
                    display_size += " · Possible inline image"
                stage = str(detail.get("state") or "metadata_only")
                state_label = ("Binary stored in quarantine — NOT scanned"
                               if stage == "quarantined_unscanned"
                               else "Blocked" if stage == "blocked"
                               else "Metadata only — file NOT downloaded")
                display_name = filename
                if filename.lower().endswith((".md", ".txt", ".pdf", ".png", ".jpg", ".jpeg")):
                    display_name = (
                        '<a href="enkyron-attachment:{}:{}" '
                        'style="color:#176e81;text-decoration:underline;">'
                        .format(index-1, ref_index) + filename + '</a>'
                    )
                attachment_lines.append(
                    "<p style='margin:2px 0;color:#536c80;'>"
                    + display_name + escape(display_size, quote=True)
                    + " · " + escape(state_label, quote=True) + "</p>")
        notes = "".join(
            "<p style='color:#735018;margin:2px 0;'>" + escape(n) + "</p>"
            for n in notices
        )
        initials, background, ink = _sender_badge(item.get("from"))
        # Keep differing subjects in the thread, including replies and forwards.
        show_subject = len(messages) > 1 and subject != safe(thread_subject, 300)
        # Style the address separately without hiding or rewriting the envelope.
        raw = str(item.get("from") or "")[:254]
        parts = re.fullmatch(r"([^<>]+) (<[^<>]+@[^<>]+>)", raw)
        identity = "<b>" + sender + "</b>"
        if parts:
            identity = ("<b>" + escape(parts[1]) + "</b> "
                        "<span style='color:#38596b;'><small>" + escape(parts[2]) + "</small></span>")
        cc = item.get("cc")
        copy = safe(", ".join(str(x) for x in cc[:20]), 500) if isinstance(cc, list) else ""
        details = " · ".join(part for part in (
            "To: " + recipient if recipient else "", "Cc: " + copy if copy else "") if part)
        files = "".join(attachment_lines)
        cards.append(
            "<table width='100%' cellspacing='0' cellpadding='0' bgcolor='#ffffff'>"
            "<tr><td width='42' align='center' valign='middle' bgcolor='" + background + "'>"
            "<b style='color:" + ink + ";'>" + escape(initials) + "</b></td>"
            "<td style='padding:6px 9px;color:#12344b;'>"
            + identity
            + ("<p style='color:#496479;margin:3px 0 0;'><small>" + details + "</small></p>"
               if details else "")
            + ("<p style='margin:4px 0 0;'>" + subject + "</p>" if show_subject else "")
            + "</td><td align='right' valign='top' style='padding:7px 2px;color:#486578;'>"
            + "<small>" + sent + "</small></td></tr>"
            + "<tr><td colspan='3' style='font-size:5px;'>&nbsp;</td></tr>"
            + ("<tr><td colspan='3' bgcolor='#fff5df' style='padding:5px 9px;'><small>"
               + notes + "</small></td></tr>" if notes else "")
            + ("<tr><td colspan='3' bgcolor='#f0f6f9' style='padding:6px 9px;'><small>"
               + files + "</small></td></tr>" if files else "")
            + "<tr><td colspan='3' style='padding:15px 4px;'>" + body + "</td></tr></table>"
        )
    return "<html><body style='font-family:DejaVu Sans;" + (
        "background-color:#ffffff;color:#20354a;'>" +
        "<p style='background-color:#e1ebef;font-size:3px;margin:8px 0;'>&nbsp;</p>".join(cards) + "</body></html>"
    ) if cards else ""


class MailFilters(QTabBar):
    """Persistent, mutually exclusive filters for the full conversation query."""
    def __init__(self):
        super().__init__()
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setUsesScrollButtons(True)
        for name, value in (("All", "all"), ("Unread", "unread"),
                            ("Starred", "flagged"), ("Attachments", "attachments")):
            self.setTabData(self.addTab(name), value)
        self.setStyleSheet(
            "QTabBar::tab {background:#edf3f6; color:#35556a; padding:7px 12px;"
            "border:0; margin-right:2px; border-radius:5px;}"
            "QTabBar::tab:hover {background:#d7e9ed;}"
            "QTabBar::tab:selected {background:#176c7b; color:white;}"
            "QTabBar::tab:disabled {background:#eef1f3; color:#8696a3;}")

    def currentData(self):
        return self.tabData(self.currentIndex())



class ComposeToolbar(QWidget):
    """Keep related tools together and wrap them before Qt elides their labels."""
    def __init__(self):
        super().__init__()
        self.stack = QVBoxLayout(self)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setSpacing(4)
        self.groups = []
        self.rows = []
        self.arrangement = ()
        self.setMinimumWidth(1)

    def group(self):
        panel = QWidget(self)
        line = QHBoxLayout(panel)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self.groups.append(panel)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(panel)
        row.addStretch()
        self.stack.addLayout(row)
        self.rows.append(row)
        return line

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()

    def arrange(self):
        widths = [group.sizeHint().width() for group in self.groups]
        self.setMinimumWidth(max(widths, default=1))
        targets = []
        used = index = 0
        for width in widths:
            if used and used + width > self.width():
                index += 1
                used = 0
            targets.append(index)
            used += width + 6
        if targets == self.arrangement:
            return
        self.arrangement = targets
        for line in self.rows:
            while line.count() > 1:
                line.takeAt(0)
        for group, target in zip(self.groups, targets):
            line = self.rows[target]
            line.insertWidget(line.count()-1, group)


class MailComposer(QTextEdit):
    """Native text editor. Only enumerated formatting travels to the bridge."""
    fonts = ("Default", "Arial", "Georgia", "Verdana", "Courier New")
    sizes = (0, 10, 11, 12, 14, 16, 18, 24)
    colors = ("", "#1565c0", "#00796b", "#873ea8", "#b32636", "#934700", "#475569")

    def __init__(self):
        super().__init__()
        self.pictures = {}
        self.rich_enabled = True
        self._spell_language = None
        self._spell_process = None
        self._spell_timer = QTimer(self)
        self._spell_timer.setSingleShot(True)
        self._spell_timer.setInterval(650)
        self._spell_timer.timeout.connect(self._start_spell_scan)
        self.textChanged.connect(self._schedule_spell_scan)
        self.setAcceptRichText(False)
        self.setStyleSheet("QTextEdit { background:white; color:#173042; padding:9px; border:1px solid #bccdd6; border-radius:5px; } QTextEdit:focus { border:1px solid #137782; }")
        self.setAccessibleName("Message body")
        self.bar = ComposeToolbar()
        row = self.bar.group()
        self.controls = []
        for title, labels, field in (
            ("Font", self.fonts, 1),
            ("Size", ["Size"] + [str(s) for s in self.sizes[1:]], 2),
            ("Text color", ["Color", "Blue", "Teal", "Purple", "Red", "Brown", "Grey"], 3)
        ):
            combo = QComboBox()
            combo.addItems(labels)
            combo.setAccessibleName(title)
            combo.setToolTip(title)
            if field == 3:
                for i, color in enumerate(self.colors[1:], 1):
                    combo.setItemData(i, QColor(color), Qt.ItemDataRole.ForegroundRole)
            combo.activated.connect(lambda i, n=field: self.apply(n, i))
            self.controls.append(combo)
            row.addWidget(combo)
        self.toggles = []
        for label, title, action in (
            ("B", "Bold", lambda: self.toggle(1)),
            ("I", "Italic", lambda: self.toggle(2)),
            ("U", "Underline", lambda: self.toggle(4)),
            ("• List", "Bullet selected lines", lambda: self.list_lines(False)),
            ("1. List", "Number selected lines", lambda: self.list_lines(True)),
            ("Image…", "Insert a PNG or JPEG", lambda: self.add_picture()),
            ("Link", "Insert HTTPS address", self.link),
            ("Clear", "Clear formatting", self.clear_style),
        ):
            if label in ("B", "• List", "Image…"):
                row = self.bar.group()
            b = QToolButton()
            b.setText(label)
            b.setToolTip(title)
            b.setAccessibleName(title)
            b.setMinimumWidth(32)
            b.setMinimumHeight(30)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(action)
            if len(label) == 1:
                b.setCheckable(True)
                font = b.font()
                font.setBold(label == "B")
                font.setItalic(label == "I")
                font.setUnderline(label == "U")
                b.setFont(font)
                self.toggles.append(b)
                key = QShortcut(QKeySequence("Ctrl+" + label), self)
                key.setContext(Qt.ShortcutContext.WidgetShortcut)
                key.activated.connect(action)
            row.addWidget(b)
        self.insert_tools = row
        editing = self.bar.group()
        for title, action in (("Undo", self.undo), ("Redo", self.redo),
                              ("Paste formatted", self.paste_supported),
                              ("Text table…", self.insert_text_table)):
            button = QToolButton()
            button.setText(title)
            button.setAccessibleName(title)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(action)
            editing.addWidget(button)
            if title == "Undo":
                button.setEnabled(False)
                self.undoAvailable.connect(button.setEnabled)
            elif title == "Redo":
                button.setEnabled(False)
                self.redoAvailable.connect(button.setEnabled)
        self.currentCharFormatChanged.connect(self.reflect)

    def paste_supported(self):
        """Import only formatting that the existing outbound protocol preserves."""
        if self.isReadOnly():
            return
        mime = QGuiApplication.clipboard().mimeData()
        if not mime or not mime.hasText():
            return
        if not self.rich_enabled or not mime.hasHtml() or len(mime.html()) > 200000:
            self.insertPlainText(mime.text())
            return
        # Strip active markup and external resources before Qt parses anything.
        safe = safe_mail_html(mime.html(), allow_remote_images=False, limit=120000)
        if not safe:
            self.insertPlainText(mime.text())
            return
        source = QTextDocument()
        source.setHtml(safe)
        cursor = self.textCursor()
        cursor.beginEditBlock()
        block = source.begin()
        first = True
        while block.isValid():
            if not first:
                cursor.insertText("\n", QTextCharFormat())
            first = False
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and not frag.charFormat().isImageFormat():
                    flags, family, size, color = self.describe(frag.charFormat())
                    fmt = QTextCharFormat()
                    fmt.setFontWeight(QFont.Weight.Bold if flags & 1 else QFont.Weight.Normal)
                    fmt.setFontItalic(bool(flags & 2))
                    fmt.setFontUnderline(bool(flags & 4))
                    if family:
                        fmt.setFontFamilies([self.fonts[family]])
                    if size:
                        fmt.setFontPointSize(self.sizes[size])
                    if color:
                        fmt.setForeground(QColor(self.colors[color]))
                    cursor.insertText(frag.text(), fmt)
                it += 1
            block = block.next()
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def canInsertFromMimeData(self, source):
        # Files and remote URLs belong to the attachment workflow, not the body.
        return bool(source and source.hasText() and not source.hasUrls()
                    and not self.isReadOnly())

    def insertFromMimeData(self, source):
        if self.canInsertFromMimeData(source):
            self.insertPlainText(source.text())

    def dragEnterEvent(self, event):
        if self.canInsertFromMimeData(event.mimeData()):
            super().dragEnterEvent(event)
        else:
            event.ignore()

    def dropEvent(self, event):
        if self.canInsertFromMimeData(event.mimeData()):
            super().dropEvent(event)
        else:
            event.ignore()

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        if not self.isReadOnly():
            menu.addSeparator()
            menu.addAction("Paste supported formatting", self.paste_supported)
            spelling = menu.addMenu("Spelling")
            live = spelling.addMenu("Underline spelling errors")
            for language, title in ((None, "Off"), ("fr_FR", "French"), ("en_US", "English")):
                action = live.addAction(title)
                action.setCheckable(True)
                action.setChecked(self._spell_language == language)
                action.triggered.connect(lambda checked=False, lang=language: self.set_spell_language(lang))
            for language, title in (("fr_FR", "French"), ("en_US", "English")):
                spelling.addAction(title, lambda checked=False, lang=language: self.check_spelling(lang))
            cursor = self.cursorForPosition(event.pos())
            cursor.select(cursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText()
            if word and len(word) <= 128 and all(ch.isalpha() or ch in "'’-" for ch in word):
                corrections = menu.addMenu("Correct word")
                for language, title in (("fr_FR", "French"), ("en_US", "English")):
                    choices = corrections.addMenu(title)
                    choices.aboutToShow.connect(
                        lambda m=choices, lang=language, target=cursor, original=word:
                        self.populate_word_corrections(m, lang, target, original))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def set_spell_language(self, language):
        if language not in (None, "fr_FR", "en_US"):
            return
        self._spell_language = language
        self._schedule_spell_scan()

    def _schedule_spell_scan(self):
        self._spell_timer.stop()
        self.setExtraSelections([])
        if self._spell_process is not None:
            self._spell_process.kill()
        if self._spell_language and not self.isReadOnly():
            self._spell_timer.start()

    def _start_spell_scan(self):
        import shutil
        executable = shutil.which("hunspell")
        snapshot = self.toPlainText()
        language = self._spell_language
        if not executable or not language or self.isReadOnly() or not snapshot or len(snapshot) > 120000:
            return
        if self._spell_process is not None:
            self._spell_timer.start()
            return
        process = QProcess(self)
        self._spell_process = process
        deadline = QTimer(process)
        deadline.setSingleShot(True)
        deadline.setInterval(3000)
        deadline.timeout.connect(process.kill)

        def cleanup():
            deadline.stop()
            if self._spell_process is process:
                self._spell_process = None
            process.deleteLater()

        def finished(code, status):
            if self._spell_process is not process:
                return
            if (code == 0 and status == QProcess.ExitStatus.NormalExit
                    and self._spell_language == language and not self.isReadOnly()
                    and self.toPlainText() == snapshot):
                output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
                self._show_spelling_marks(set(output.splitlines()[:2000]))
            cleanup()

        def started():
            process.write(snapshot.encode("utf-8"))
            process.closeWriteChannel()

        def failed(error):
            if error == QProcess.ProcessError.FailedToStart:
                cleanup()

        process.started.connect(started)
        process.finished.connect(finished)
        process.errorOccurred.connect(failed)
        process.setProgram(executable)
        process.setArguments(["-d", language, "-l", "-i", "UTF-8"])
        deadline.start()
        process.start()

    def _show_spelling_marks(self, words):
        selections = []
        flags = (QTextDocument.FindFlag.FindWholeWords |
                 QTextDocument.FindFlag.FindCaseSensitively)
        for word in sorted(words):
            if not word or len(word) > 128:
                continue
            cursor = self.document().find(word, 0, flags)
            while not cursor.isNull() and len(selections) < 500:
                mark = QTextEdit.ExtraSelection()
                mark.cursor = cursor
                mark.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
                mark.format.setUnderlineColor(QColor("#b32636"))
                selections.append(mark)
                cursor = self.document().find(word, cursor.selectionEnd(), flags)
            if len(selections) >= 500:
                break
        self.setExtraSelections(selections)

    def populate_word_corrections(self, menu, language, cursor, word):
        import shutil
        import subprocess
        menu.clear()
        executable = shutil.which("hunspell")
        if not executable or language not in ("fr_FR", "en_US"):
            menu.addAction("Local dictionary unavailable").setEnabled(False)
            return
        try:
            result = subprocess.run(
                [executable, "-d", language, "-a", "-i", "UTF-8"],
                input="^" + word + "\n", text=True, encoding="utf-8",
                capture_output=True, timeout=3, check=True)
        except (OSError, subprocess.SubprocessError, UnicodeError):
            menu.addAction("Local dictionary unavailable").setEnabled(False)
            return
        suggestions = []
        for line in result.stdout.splitlines():
            if line.startswith(("& ", "? ")) and ": " in line:
                suggestions.extend(line.split(": ", 1)[1].split(", "))
        suggestions = [value for value in dict.fromkeys(suggestions)
                       if value and len(value) <= 256 and value != word
                       and not any(ord(ch) < 32 or ch in "\ufffc\u2028\u2029" for ch in value)]
        if not suggestions:
            menu.addAction("No corrections suggested").setEnabled(False)
        for value in suggestions[:12]:
            action = menu.addAction(value.replace("&", "&&"))
            action.triggered.connect(
                lambda checked=False, text=value: self.replace_context_word(cursor, word, text))

    def replace_context_word(self, cursor, original, value):
        if self.isReadOnly() or cursor.document() != self.document() or cursor.selectedText() != original:
            return
        if not value or len(value) > 256 or any(ord(ch) < 32 or ch in "\ufffc\u2028\u2029" for ch in value):
            return
        probe = self.textCursor()
        probe.setPosition(cursor.selectionStart())
        probe.movePosition(probe.MoveOperation.NextCharacter, probe.MoveMode.KeepAnchor)
        fmt = probe.charFormat()
        cursor.beginEditBlock()
        cursor.insertText(value, fmt)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def check_spelling(self, language):
        """Review local Hunspell suggestions without altering unrelated content."""
        import shutil
        import subprocess
        if self.isReadOnly() or language not in ("fr_FR", "en_US"):
            return
        executable = shutil.which("hunspell")
        if not executable:
            QMessageBox.information(self, "Spelling",
                                    "Install hunspell and the French or English dictionary to check spelling locally.")
            return
        text = self.toPlainText()
        if len(text) > 120000:
            QMessageBox.warning(self, "Spelling", "Check a shorter message.")
            return
        try:
            result = subprocess.run([executable, "-d", language, "-l", "-i", "UTF-8"],
                                    input=text, text=True, encoding="utf-8",
                                    capture_output=True, timeout=3, check=True)
        except (OSError, subprocess.SubprocessError, UnicodeError):
            QMessageBox.warning(self, "Spelling", "The local dictionary is unavailable.")
            return
        words = list(dict.fromkeys(result.stdout.splitlines()))[:200]
        dialog = QDialog(self)
        dialog.setWindowTitle("Spelling review")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Review unrecognized words; replacements are manual."))
        choose = QComboBox(dialog)
        choose.addItems(words)
        layout.addWidget(choose)
        replacement = QComboBox(dialog)
        replacement.setEditable(True)
        replacement.setAccessibleName("Replacement")
        layout.addWidget(replacement)
        status = QLabel(dialog)
        status.setWordWrap(True)
        layout.addWidget(status)
        suggest = QPushButton("Get suggestions", dialog)
        locate = QPushButton("Find in message", dialog)
        replace = QPushButton("Replace next occurrence", dialog)
        ignore = QPushButton("Ignore word for this review", dialog)
        close = QPushButton("Close", dialog)
        for button in (suggest, locate, replace, ignore, close):
            layout.addWidget(button)

        def find_word():
            word = choose.currentText()
            if not word:
                return None
            flags = (QTextDocument.FindFlag.FindWholeWords |
                     QTextDocument.FindFlag.FindCaseSensitively)
            cursor = self.document().find(word, 0, flags)
            return None if cursor.isNull() else cursor

        def refresh():
            replacement.clear()
            active = bool(choose.currentText())
            for button in (suggest, locate, replace, ignore):
                button.setEnabled(active)
            status.setText("Select a word and request local suggestions." if active
                           else "No more words to review.")

        def get_suggestions():
            word = choose.currentText()
            replacement.clear()
            if not word or len(word) > 128 or not all(ch.isalpha() or ch in "'’-" for ch in word):
                status.setText("Enter a replacement manually.")
                return
            try:
                result = subprocess.run(
                    [executable, "-d", language, "-a", "-i", "UTF-8"],
                    input="^" + word + "\n", text=True, encoding="utf-8",
                    capture_output=True, timeout=3, check=True)
            except (OSError, subprocess.SubprocessError, UnicodeError):
                status.setText("Local suggestions are unavailable.")
                return
            suggestions = []
            for line in result.stdout.splitlines():
                if line.startswith(("& ", "? ")) and ": " in line:
                    suggestions.extend(line.split(": ", 1)[1].split(", "))
            replacement.addItems(list(dict.fromkeys(suggestions))[:30])
            status.setText("Choose a suggestion or type your own replacement."
                           if suggestions else "No suggestions; type a replacement manually.")

        def locate_word():
            cursor = find_word()
            if cursor is None:
                status.setText("Word no longer found.")
                return
            self.setTextCursor(cursor)
            dialog.accept()
            self.setFocus()

        def replace_word():
            word = choose.currentText()
            value = replacement.currentText().strip()
            cursor = find_word()
            if self.isReadOnly() or cursor is None or not value or value == word:
                status.setText("Choose a different replacement for an existing word.")
                return
            if len(value) > 256 or any(ord(ch) < 32 or ch in "\ufffc\u2028\u2029" for ch in value):
                status.setText("Enter a short, single-line text replacement.")
                return
            # Use the first character's existing format; do not rebuild the document.
            start = cursor.selectionStart()
            probe = self.textCursor()
            probe.setPosition(start)
            probe.movePosition(probe.MoveOperation.NextCharacter, probe.MoveMode.KeepAnchor)
            fmt = probe.charFormat()
            cursor.beginEditBlock()
            cursor.insertText(value, fmt)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            if find_word() is None:
                choose.removeItem(choose.currentIndex())
                refresh()
            else:
                status.setText("One occurrence replaced. Review the next occurrence.")

        choose.currentIndexChanged.connect(refresh)
        suggest.clicked.connect(get_suggestions)
        locate.clicked.connect(locate_word)
        replace.clicked.connect(replace_word)
        ignore.clicked.connect(lambda: choose.removeItem(choose.currentIndex()))
        close.clicked.connect(dialog.accept)
        refresh()
        dialog.resize(440, 300)
        dialog.exec()

    def insert_text_table(self):
        """A portable text table, not an unsupported HTML table."""
        if self.isReadOnly():
            return
        rows, ok = QInputDialog.getInt(self, "Text table", "Rows", 3, 1, 20)
        if not ok:
            return
        columns, ok = QInputDialog.getInt(self, "Text table", "Columns", 3, 1, 8)
        if not ok:
            return
        line = "| " + " | ".join("        " for _ in range(columns)) + " |"
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.insertText("\n" + "\n".join([line] * rows) + "\n", QTextCharFormat())
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def setReadOnly(self, value):
        super().setReadOnly(value)
        self.bar.setDisabled(value)
        self._schedule_spell_scan()

    @classmethod
    def describe(cls, fmt):
        bits = int(fmt.fontWeight() >= QFont.Weight.Bold) + 2 * fmt.fontItalic() + 4 * fmt.fontUnderline()
        family = (fmt.fontFamilies() or [""])[0]
        size = fmt.fontPointSize()
        color = fmt.foreground().color().name()
        return [bits, cls.fonts.index(family) if family in cls.fonts else 0,
                cls.sizes.index(size) if size in cls.sizes else 0,
                cls.colors.index(color) if color in cls.colors else 0]

    def reflect(self, fmt):
        flags, *values = self.describe(fmt)
        for i, b in enumerate(self.toggles):
            b.setChecked(bool(flags & (1 << i)))
        for combo, value in zip(self.controls, values):
            combo.setCurrentIndex(value)

    def toggle(self, bit):
        if self.isReadOnly() or not self.rich_enabled:
            return
        fmt = QTextCharFormat()
        on = not (self.describe(self.currentCharFormat())[0] & bit)
        if bit == 1:
            fmt.setFontWeight(QFont.Weight.Bold if on else QFont.Weight.Normal)
        elif bit == 2:
            fmt.setFontItalic(on)
        else:
            fmt.setFontUnderline(on)
        self.mergeCurrentCharFormat(fmt)
        self.setFocus()

    def apply(self, field, index):
        if self.isReadOnly() or not self.rich_enabled:
            return
        fmt = QTextCharFormat()
        if field == 1:
            fmt.setFontFamilies([self.fonts[index] if index else self.font().family()])
        elif field == 2:
            fmt.setFontPointSize(self.sizes[index] or self.font().pointSizeF() or 11)
        else:
            fmt.setForeground(QColor(self.colors[index]) if index else self.palette().text())
        self.mergeCurrentCharFormat(fmt)
        self.setFocus()

    def clear_style(self):
        if not self.isReadOnly():
            cursor = self.textCursor()
            if "\ufffc" in cursor.selectedText():
                start = cursor.selectionStart()
                cursor.beginEditBlock()
                for part in cursor.selectedText().split("\ufffc"):
                    length = len(part.encode("utf-16-le")) // 2
                    if length:
                        cursor.setPosition(start)
                        cursor.setPosition(start + length, cursor.MoveMode.KeepAnchor)
                        cursor.setCharFormat(QTextCharFormat())
                    start += length + 1
                cursor.endEditBlock()
                return
            self.setCurrentCharFormat(QTextCharFormat())
            self.setFocus()

    def list_lines(self, numbered):
        if self.isReadOnly():
            return
        c = self.textCursor()
        block = self.document().findBlock(c.selectionStart())
        stop = max(c.selectionStart(), c.selectionEnd() - 1)
        starts = []
        while block.isValid() and block.position() <= stop:
            starts.append(block.position())
            block = block.next()
        c.beginEditBlock()
        for i, start in reversed(list(enumerate(starts, 1))):
            c.setPosition(start)
            c.insertText(f"{i}. " if numbered else "• ")
        c.endEditBlock()
        self.setFocus()

    def link(self):
        if self.isReadOnly():
            return
        address, ok = QInputDialog.getText(self, "Insert link", "HTTPS address",
                                           text=self.textCursor().selectedText() or "https://")
        if not ok:
            return
        url = QUrl(address)
        if (not url.isValid() or not url.host() or url.userInfo()
                or not re.fullmatch(r'https://[^\s<>"\\]+', address)):
            QMessageBox.warning(self, "Link", "Enter a full HTTPS address without credentials.")
            return
        c = self.textCursor()
        fmt = QTextCharFormat()
        fmt.setFontUnderline(True)
        fmt.setForeground(QColor(self.colors[1]))
        c.insertText(address, fmt)
        self.setTextCursor(c)
        self.setCurrentCharFormat(QTextCharFormat())
        self.setFocus()

    def add_picture(self, logo=False):
        if self.isReadOnly():
            return
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        try:
            if logo:
                svg = (Path(__file__).resolve().parent.parent / "public/arl-logo.svg").read_bytes()
                match = re.search(rb"data:image/png;base64,([a-zA-Z0-9+/=]+)", svg)
                if not match:
                    raise ValueError
                raw = QByteArray.fromBase64(match[1])
            else:
                name, _ = QFileDialog.getOpenFileName(self, "Insert image", "", "Images (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)")
                if not name:
                    return
                with open(name, "rb") as stream:
                    raw = QByteArray(stream.read(8 * 1024 * 1024 + 1))
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError
            source = QBuffer(raw)
            source.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(source)
            reader.setAutoTransform(True)
            size = reader.size()
            if (bytes(reader.format()) not in (b"png", b"jpeg") or size.isEmpty()
                    or size.width() * size.height() > 16000000):
                raise ValueError
            image = reader.read()
            if image.isNull():
                raise ValueError
            for bound in ((80,) if logo else (640, 480, 320, 240)):
                if max(image.width(), image.height()) > bound:
                    image = image.scaled(bound, bound, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
                # Paint into a fresh buffer to omit camera and location metadata.
                clean = QImage(image.size(), QImage.Format.Format_ARGB32)
                clean.fill(Qt.GlobalColor.transparent)
                painter = QPainter(clean)
                painter.drawImage(0, 0, image)
                painter.end()
                buf = QBuffer()
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                if clean.save(buf, "PNG") and len(buf.data()) <= 260000:
                    break
            else:
                raise ValueError
            if self.toPlainText().count("\ufffc") >= 4:
                QMessageBox.information(self, "Image limit", "Use up to four inline images, including the logo.")
                return
            c = self.textCursor()
            c.beginEditBlock()
            if logo and not c.atBlockStart():
                c.insertBlock()
            self.insert_png(c, bytes(buf.data().toBase64()).decode("ascii"))
            if logo and not c.atBlockEnd():
                c.insertBlock()
            c.endEditBlock()
            self.setTextCursor(c)
            self.setCurrentCharFormat(QTextCharFormat())
            self.setFocus()
        except (OSError, ValueError):
            QMessageBox.warning(self, "Image unavailable", "Choose a PNG or JPEG up to 8 MB and 16 megapixels.")

    def insert_png(self, cursor, content):
        import hashlib
        data = QByteArray.fromBase64(content.encode("ascii"))
        image = QImage.fromData(data, "PNG")
        if image.isNull():
            raise ValueError
        url = QUrl("cid:" + hashlib.sha256(data).hexdigest())
        self.document().addResource(QTextDocument.ResourceType.ImageResource, url, image)
        self.pictures[url.toString()] = content
        fmt = QTextImageFormat()
        fmt.setName(url.toString())
        cursor.insertImage(fmt)

    @staticmethod
    def preview(payload):
        viewer = QTextEdit()
        viewer.setReadOnly(True)
        for item in payload.get("attachments", []):
            image = QImage.fromData(QByteArray.fromBase64(item["content"].encode("ascii")), "PNG")
            viewer.document().addResource(QTextDocument.ResourceType.ImageResource,
                                          QUrl("cid:" + item["content_id"]), image)
        viewer.setHtml(payload["html"])
        return viewer

    def complete(self):
        runs = self.runs()
        count = self.toPlainText().count("\ufffc")
        return count <= 4 and len(runs) <= 300 and count == sum(row[2] == "png" for row in runs)

    def runs(self):
        raw = self.toPlainText()
        start = len(raw[:len(raw)-len(raw.lstrip())].encode("utf-16-le")) // 2
        length = len(raw.strip().encode("utf-16-le")) // 2
        block = self.document().begin()
        result = []
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                style = self.describe(frag.charFormat())
                a = frag.position() - start
                b = min(length, a + frag.length())
                if frag.charFormat().isImageFormat():
                    name = frag.charFormat().toImageFormat().name()
                    if name in self.pictures:
                        result.extend([n, n+1, "png", self.pictures[name]] for n in range(a, b))
                elif any(style) and b > max(0, a):
                    result.append([max(0, a), b, *style])
                it += 1
            block = block.next()
        return result

    def persist(self, key, revision, text, runs):
        import hashlib
        prefs = QSettings("AgentRiskLayer", "ENKYRON")
        name = f"Mail/Styles/{key}"
        if runs:
            prefs.setValue(name, json.dumps([revision, hashlib.sha256(text.encode()).hexdigest(), runs]))
        else:
            prefs.remove(name)
        prefs.sync()
        return prefs.status() == QSettings.Status.NoError

    def restore(self, draft):
        import hashlib
        if not draft.get("id"):
            return
        prefs = QSettings("AgentRiskLayer", "ENKYRON")
        try:
            revision, digest, runs = json.loads(prefs.value("Mail/Styles/" + str(draft["id"]), "null"))
            text = self.toPlainText().strip()
            if revision != draft.get("revision") or digest != hashlib.sha256(text.encode()).hexdigest():
                return
            self.setUndoRedoEnabled(False)
            self.apply_runs(runs)
        except (ValueError, TypeError, IndexError, OverflowError):
            return
        finally:
            self.setUndoRedoEnabled(True)

    def apply_runs(self, runs, offset=0):
        c = self.textCursor()
        for row in runs:
            if row[2] == "png":
                c.setPosition(offset + row[0])
                c.setPosition(offset + row[1], c.MoveMode.KeepAnchor)
                self.insert_png(c, row[3])
                continue
            a, b, flags, family, size, color = row
            fmt = QTextCharFormat()
            if flags & 1:
                fmt.setFontWeight(QFont.Weight.Bold)
            fmt.setFontItalic(bool(flags & 2))
            fmt.setFontUnderline(bool(flags & 4))
            if family:
                fmt.setFontFamilies([self.fonts[family]])
            if size:
                fmt.setFontPointSize(self.sizes[size])
            if color:
                fmt.setForeground(QColor(self.colors[color]))
            c.setPosition(offset + a)
            c.setPosition(offset + b, c.MoveMode.KeepAnchor)
            c.setCharFormat(fmt)


class MailSignatures:
    """Local signatures with a plain-text fallback. No content is added after send review."""
    accounts = {"direction": "guillaume.strohecker@agentrisklayer.com",
                "support": "support@agentrisklayer.com"}
    kinds = {"new": "New messages", "reply": "Replies and forwards"}
    divider = ""
    forward = "---------- Forwarded text-only message ----------"

    @classmethod
    def profile(cls, box, kind):
        if box not in cls.accounts or kind not in cls.kinds:
            return "", False
        prefs = QSettings("AgentRiskLayer", "ENKYRON")
        key = f"Mail/Signatures/{box}/{kind}/"
        text = prefs.value(key + "text", "", type=str).strip()
        return text, prefs.value(key + "auto", False, type=bool)

    @staticmethod
    def styles(box, kind):
        prefs = QSettings("AgentRiskLayer", "ENKYRON")
        try:
            rows = json.loads(prefs.value(f"Mail/Signatures/{box}/{kind}/styles", "[]"))
            if isinstance(rows, list) and all(
                    (isinstance(row, list) and len(row) == 4 and row[2] == "png"
                     and type(row[0]) is int and row[1] == row[0]+1 and isinstance(row[3], str))
                    or isinstance(row, list) and len(row) == 6 and
                    all(type(n) is int and 0 <= n <= limit for n, limit in
                        zip(row, (2000, 2000, 7, 4, 7, 6))) for row in rows):
                return rows
        except (ValueError, TypeError):
            pass
        return []

    @classmethod
    def configure(cls, parent, mailbox, kind="new"):
        dialog = QDialog(parent)
        dialog.setWindowTitle("Email signatures")
        dialog.resize(740, 540)
        root = QVBoxLayout(dialog)
        account = QComboBox()
        for key, address in cls.accounts.items():
            account.addItem(address, key)
        account.setCurrentIndex(max(0, account.findData(mailbox)))
        form = QFormLayout()
        form.addRow("From", account)
        root.addLayout(form)
        tabs = QTabBar()
        for key, name in cls.kinds.items():
            tabs.setTabData(tabs.addTab(name), key)
        tabs.setCurrentIndex(1 if kind == "reply" else 0)
        root.addWidget(tabs)
        copy = QToolButton()
        copy.setText("Copy from saved signature…")
        copy.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sources = QMenu(copy)
        copy.setMenu(sources)
        root.addWidget(copy, 0, Qt.AlignmentFlag.AlignLeft)
        editor = MailComposer()
        logo = QToolButton()
        logo.setText("ARL logo")
        logo.setToolTip("Insert the AgentRiskLayer logo at the cursor")
        logo.clicked.connect(lambda: editor.add_picture(True))
        editor.insert_tools.addWidget(logo)
        root.addWidget(editor.bar)
        editor.setAccessibleName("Signature text")
        editor.setPlaceholderText("Name and position\nCompany\nEmail · Phone\nWebsite or LinkedIn URL")
        root.addWidget(editor, 1)
        auto = QCheckBox("Insert automatically for this account and message type")
        root.addWidget(auto)
        toggle = QToolButton()
        toggle.setText("Plain-text preview")
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setCheckable(True)
        toggle.setArrowType(Qt.ArrowType.RightArrow)
        root.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setStyleSheet("background:#f2f7fa; color:#274459; padding:6px;")
        preview.setMaximumHeight(115)
        preview.hide()
        toggle.toggled.connect(preview.setVisible)
        toggle.toggled.connect(lambda opened: toggle.setArrowType(
            Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow))
        root.addWidget(preview)
        buttons = QHBoxLayout()
        root.addLayout(buttons)
        count = QLabel()
        buttons.addWidget(count, 1)
        cancel, save = QPushButton("Cancel"), QPushButton("Save signatures")
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        cancel.clicked.connect(dialog.reject)
        values = {(box, mode): cls.profile(box, mode) for box in cls.accounts for mode in cls.kinds}

        styles = {key: cls.styles(*key) for key in values}

        def current():
            return account.currentData(), tabs.tabData(tabs.currentIndex())

        def changed(*_):
            value = editor.toPlainText()
            values[current()] = (value, auto.isChecked())
            styles[current()] = editor.runs()
            preview.setPlainText(value.strip().replace("\ufffc", "[Image]"))
            valid = all(len(text.strip()) <= 1000 and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text)
                        for text, _ in values.values())
            count.setText(f"{len(value.strip())} / 1000" if valid else "Check signatures · 1000 characters maximum")
            save.setEnabled(valid and editor.complete())

        def load(*_):
            text, enabled = values[current()]
            with QSignalBlocker(editor), QSignalBlocker(auto):
                editor.setPlainText(text.strip())
                editor.apply_runs(styles[current()])
                editor.document().clearUndoRedoStacks()
                auto.setChecked(enabled)
            editor.reflect(editor.currentCharFormat())
            changed()

        def copy_from(source):
            if editor.toPlainText().strip() and QMessageBox.question(
                    dialog, "Replace signature?", "Replace this signature with the selected copy?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            values[current()] = (values[source][0], auto.isChecked())
            styles[current()] = list(styles[source])
            load()

        def choices():
            sources.clear()
            for key, (text, _) in values.items():
                if key != current() and text.strip():
                    box, mode = key
                    action = sources.addAction(f"{cls.accounts[box]} · {cls.kinds[mode]}")
                    action.triggered.connect(lambda checked=False, key=key: copy_from(key))
            if not sources.actions():
                sources.addAction("No other signatures saved").setEnabled(False)
        sources.aboutToShow.connect(choices)

        def commit():
            prefs = QSettings("AgentRiskLayer", "ENKYRON")
            for (box, mode), (value, enabled) in values.items():
                key = f"Mail/Signatures/{box}/{mode}/"
                prefs.setValue(key + "text", value.strip())
                prefs.setValue(key + "styles", json.dumps(styles[box, mode]))
                prefs.setValue(key + "auto", bool(value.strip() and enabled))
            prefs.sync()
            if prefs.status() != QSettings.Status.NoError:
                count.setText("Could not save settings.")
                return
            dialog.accept()

        tabs.currentChanged.connect(load)
        account.currentIndexChanged.connect(load)
        editor.textChanged.connect(changed)
        auto.toggled.connect(changed)
        save.clicked.connect(commit)
        load()
        return dialog.exec() == QDialog.DialogCode.Accepted


class SignatureButton(QToolButton):
    """Track only exact, unmodified signature blocks in the current editor."""
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.box, self.kind, self.block = None, "new", ""
        self.automatic = False
        self.setText("Signature")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.clicked.connect(self.insert)
        menu = QMenu(self)
        menu.addAction("Insert signature", self.insert)
        self.saved = menu.addMenu("Insert saved signature")
        menu.aboutToShow.connect(self._choices)
        menu.addAction("Remove signature", self.remove)
        menu.addAction("Edit signatures…", self.configure)
        self.setMenu(menu)
        self.setToolTip("Insert signature · Use the arrow to edit or remove it")

    def start(self, box, kind, automatic=True):
        self.box, self.kind, self.automatic = box, kind, automatic
        self.block = ""
        text, enabled = MailSignatures.profile(box, kind)
        if text:
            block = MailSignatures.divider + text
            if self._range("-- \n" + block) is not None:
                self.block = "-- \n" + block
            elif self._range(block) is not None:
                self.block = block
            elif automatic and enabled:
                self._replace(block)

    def _range(self, block):
        if not block:
            return None
        text = self.editor.toPlainText()
        prefix = text.partition(MailSignatures.forward)[0].rstrip()
        if prefix == block or prefix.endswith("\n\n" + block):
            return len(prefix) - len(block), len(prefix)
        return None

    def _choices(self):
        self.saved.clear()
        for box, address in MailSignatures.accounts.items():
            for kind, title in MailSignatures.kinds.items():
                if MailSignatures.profile(box, kind)[0]:
                    action = self.saved.addAction(f"{address} · {title}")
                    action.triggered.connect(
                        lambda checked=False, box=box, kind=kind: self._insert_saved(box, kind))
        self.saved.setEnabled(bool(self.saved.actions()))

    def _replace(self, block, source=None):
        if self.editor.isReadOnly() or self.box not in MailSignatures.accounts:
            return False
        if not getattr(self.editor, "rich_enabled", True):
            block = block.replace("\ufffc", "[Image]")
        text = self.editor.toPlainText()
        bounds = self._range(self.block)
        before = text.partition(MailSignatures.forward)[0]
        if bounds:
            start, end = bounds
            value = block
            if not block and text[:start].endswith("\n\n"):
                start -= 2
        else:
            if not block or (self.block and before.strip()) or re.search(r"(?m)^--[ \t]*$", before):
                return False
            start = end = len(before.rstrip())
            value = "\n\n" + block
        # Qt cursor offsets are UTF-16 code units, even when Python counts one emoji.
        pos = lambda n: len(text[:n].encode("utf-16-le")) // 2
        cursor = self.editor.textCursor()
        old = cursor.position()
        cursor.setPosition(pos(start))
        cursor.setPosition(pos(end), cursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(value, QTextCharFormat())
        if block and isinstance(self.editor, MailComposer) and self.editor.rich_enabled:
            offset = pos(start) + len(value) - len(block) + len(MailSignatures.divider)
            self.editor.apply_runs(MailSignatures.styles(*(source or (self.box, self.kind))), offset)
        cursor.endEditBlock()
        cursor.setPosition(min(old, pos(start)))
        self.editor.setTextCursor(cursor)
        self.block = block
        return True

    def switch(self, *_):
        box = self.sender().currentData()
        if box == self.box:
            return
        managed = self._range(self.block) is not None
        previous = self.block
        self.box = box
        text, enabled = MailSignatures.profile(box, self.kind)
        if managed:
            self._replace(MailSignatures.divider + text if text and enabled else "")
        elif previous:
            self.block = ""
            if self.editor.toPlainText().strip():
                QMessageBox.information(self, "Check signature",
                    "The signature was edited. Check it against the new From address.")
        elif self.automatic and enabled and text:
            self._replace(MailSignatures.divider + text)

    def configure(self):
        if self.editor.isReadOnly() or self.box not in MailSignatures.accounts:
            return
        if MailSignatures.configure(self, self.box, self.kind):
            text, enabled = MailSignatures.profile(self.box, self.kind)
            if self.block and self._range(self.block):
                self._replace(MailSignatures.divider + text if text else "")
            elif enabled and text and self.automatic:
                self._replace(MailSignatures.divider + text)

    def insert(self):
        if self.editor.isReadOnly() or self.box not in MailSignatures.accounts:
            return
        if not MailSignatures.profile(self.box, self.kind)[0]:
            self._choices()
            if self.saved.isEnabled():
                self.saved.exec(self.mapToGlobal(QPoint(0, self.height())))
                return
            if not MailSignatures.configure(self, self.box, self.kind):
                return
        self._insert_saved(self.box, self.kind)

    def _insert_saved(self, box, kind):
        text, _ = MailSignatures.profile(box, kind)
        if not text or self.editor.isReadOnly():
            return
        block = MailSignatures.divider + text
        # Never overwrite a hand-edited signature. A complete replacement of
        # the message (e.g. Select All then Paste) can remove the tracked block.
        if self._range(block) and not self._range(self.block):
            self.block = block
        if self.block and not self._range(self.block):
            previous = self.block.replace("￼", "").splitlines()
            if not any(line.strip() and line.strip() in self.editor.toPlainText()
                       for line in previous):
                self.block = ""
        if not self._replace(block, (box, kind)):
            QMessageBox.information(self, "Signature", "Check the existing signature before adding another.")
            return
        bounds = self._range(self.block)
        if bounds:
            cursor = self.editor.textCursor()
            cursor.setPosition(len(self.editor.toPlainText()[:bounds[1]].encode("utf-16-le")) // 2)
            self.editor.setTextCursor(cursor)
            self.editor.ensureCursorVisible()
            self.editor.setFocus()

    def remove(self):
        if self._range(self.block):
            self._replace("")
            self.automatic = False

    def signature_only(self):
        text = self.editor.toPlainText().strip()
        return bool(self.block and text == self.block)


class RecipientPicker(QDialog):
    """Stage selections locally until the operator accepts the dialog."""
    contactRequested = Signal(str, str)

    def __init__(self, parent, bridge, field, existing, *, directory=False,
                 flags=Qt.WindowType.Dialog):
        super().__init__(parent, flags)
        self.directory = directory
        self.setWindowTitle("Address book · " + field)
        self.resize(570, 410)
        self.bridge = bridge
        self.existing = {email.casefold() for email in existing}
        self.chosen = {}
        self.version = 0
        layout = QVBoxLayout(self)
        if directory:
            title = QLabel("CRM contacts")
            title.setStyleSheet("font-size:18px; font-weight:600; color:#12384c;")
            top = QHBoxLayout()
            top.addWidget(title)
            top.addStretch()
            self.open_crm = QPushButton("Open CRM")
            self.open_crm.setAutoDefault(False)
            top.addWidget(self.open_crm)
            layout.addLayout(top)
            self.setStyleSheet(
                "QLineEdit,QListWidget {background:white;color:#19394d;border:1px solid #c9d8e0;"
                "border-radius:5px;padding:6px;} QListWidget::item {padding:9px;}"
                "QListWidget::item:selected {background:#d5eef1;color:#104957;}"
                "QPushButton {padding:6px 10px;border:1px solid #c5d7df;"
                "border-radius:5px;background:white;color:#19394d;}"
                "QPushButton:hover {background:#e5f3f5;}"
                "QPushButton:disabled {color:#788c97;background:#eef4f6;}"
                "QPushButton#contactMail:enabled {background:#146b7b;color:white;}")
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setAccessibleName("Find CRM contacts")
        self.query.setMaxLength(120)
        self.query.setPlaceholderText("Find a contact by name, company or email")
        layout.addWidget(self.query)
        self.status = QLabel("Enter at least two characters to search CRM contacts.")
        layout.addWidget(self.status)
        self.results = QListWidget()
        self.results.setAccessibleName("CRM contacts")
        self.results.setAlternatingRowColors(True)
        layout.addWidget(self.results)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        summary_area = QScrollArea()
        summary_area.setWidgetResizable(True)
        summary_area.setMaximumHeight(78)
        summary_area.setWidget(self.summary)
        layout.addWidget(summary_area)
        if directory:
            summary_area.hide()
            guidance = QLabel("Select one contact. Tasks and appointments stay local. No invitation is sent.")
            guidance.setWordWrap(True)
            layout.addWidget(guidance)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.clear = QPushButton("Clear selection")
        self.clear.clicked.connect(self._reset)
        buttons.addWidget(self.clear)
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.add = QPushButton("Add to " + field)
        self.add.setEnabled(False)
        if directory:
            self.clear.hide()
            cancel.setText("Close")
            self.add.setText("New email…")
            self.add.setObjectName("contactMail")
            self.contact_buttons = {"email": self.add}
            for key, caption in (("task", "New task…"), ("event", "Appointment…")):
                button = QPushButton(caption)
                button.setEnabled(False)
                button.setAutoDefault(False)
                buttons.addWidget(button)
                self.contact_buttons[key] = button
            for key, button in self.contact_buttons.items():
                button.clicked.connect(lambda _, kind=key: self._request_contact(kind))
            self.results.currentItemChanged.connect(self._contact_selected)
            self.results.itemDoubleClicked.connect(lambda *_: self._request_contact("email"))
        else:
            self.add.clicked.connect(self.accept)
        buttons.addWidget(self.add)
        for button in (cancel, self.add, self.clear):
            button.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._search)
        self.query.textChanged.connect(self._changed)
        if not directory:
            self.results.itemChanged.connect(self._select)
        self.finished.connect(self._stop)

    def _contact_selected(self, current, *_):
        for button in self.contact_buttons.values():
            button.setEnabled(current is not None)

    def _request_contact(self, kind):
        item = self.results.currentItem()
        if item is not None and self.isVisible() and kind in self.contact_buttons:
            self.contactRequested.emit(kind, item.data(Qt.ItemDataRole.UserRole))

    def _stop(self, *_):
        self.version += 1
        self.timer.stop()

    def _changed(self, text):
        self._stop()
        self.results.clear()
        if len(text.strip()) < 2:
            self.status.setText("Enter at least two characters.")
            return
        self.status.setText("Searching…")
        self.timer.start(250)

    def _search(self):
        version = self.version
        def received(data, error):
            if version != self.version or not self.isVisible():
                return
            if error or not isinstance(data, dict) or not data.get("available"):
                self.status.setText("Contacts unavailable. Try again or enter an address manually.")
                return
            seen = set()
            for record in (data.get("items") or [])[:12]:
                email = str(record.get("email") or "").strip() if isinstance(record, dict) else ""
                key = email.casefold()
                if key in seen or len(email) > 254 or not email.isprintable() or not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", email):
                    continue
                seen.add(key)
                label = "{} · {}  <{}>".format(record.get("full_name") or "Contact",
                                              record.get("company_name") or "CRM", email)
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, email)
                if self.directory:
                    item.setText("{}  ·  {}\n{}".format(record.get("full_name") or "Contact",
                                                      record.get("company_name") or "CRM", email))
                elif key in self.existing:
                    item.setText(label + "  · Already added")
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                else:
                    item.setCheckState(Qt.CheckState.Checked if key in self.chosen else Qt.CheckState.Unchecked)
                self.results.addItem(item)
            hint = "Double-click to write an email." if self.directory else "Tick contacts to add them."
            self.status.setText("Refine your search for more results." if data.get("more") else
                                hint if seen else "No matching contacts.")
        self.bridge.call("crm-mail-recipients", self.query.text().strip(), callback=received)

    def _reset(self):
        self.chosen.clear()
        self._changed(self.query.text())
        self.summary.clear()
        self.add.setEnabled(False)

    def _select(self, item):
        email = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self.chosen[email.casefold()] = email
        else:
            self.chosen.pop(email.casefold(), None)
        self.summary.setText(", ".join(self.chosen.values()))
        self.add.setEnabled(bool(self.chosen) and len(self.existing) + len(self.chosen) <= 50)
        if len(self.existing) + len(self.chosen) > 50:
            self.status.setText("Select at most 50 recipients across To, Cc and Bcc.")


class ReplyWindow(QDialog):
    """Keep one non-modal composer. Escape and the window close button use Cancel."""
    discardRequested = Signal()

    def reject(self):
        self.discardRequested.emit()

    def keyPressEvent(self, event):
        # A return in a recipient field must never activate a default button.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)


class DeliveryNotice(QFrame):
    """Explain the selected submission without interpreting an email or retrying it."""
    guidance = {
        "bounced": "Delivery rejected. In Resend, open the email and choose Bounced → See Details before retrying.",
        "failed": "Sending failed. Check the email event in Resend before retrying.",
        "suppressed": "Resend blocked this delivery. Check the suppression reason before contacting this address.",
        "complained": "A spam complaint was reported. Do not follow up with this recipient.",
        "delivery_delayed": "Delivery is delayed. Wait for the final status to avoid sending a duplicate.",
    }

    def __init__(self):
        super().__init__()
        self.setObjectName("enkyronDeliveryNotice")
        self.setStyleSheet("QFrame#enkyronDeliveryNotice {background:#fff6e3; border-radius:6px;}"
                           "QLabel {color:#704815;} QPushButton {padding:5px 8px;}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 8, 6)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.note, 1)
        self.copy_id = QPushButton("Copy email ID")
        self.copy_id.clicked.connect(self._copy_id)
        row.addWidget(self.copy_id)
        self.dashboard = QPushButton("Resend Emails ↗")
        self.dashboard.setToolTip("Open the Resend dashboard in your browser")
        self.dashboard.clicked.connect(self._open_dashboard)
        row.addWidget(self.dashboard)
        self.clear()

    def clear(self):
        self.provider_id = ""
        self.note.clear()
        self.copy_id.setToolTip("")
        self.hide()

    def present(self, record):
        self.clear()
        guidance = self.guidance.get(record.get("_delivery_event"))
        if not guidance or record.get("_verification_unavailable"):
            return
        provider_id = record.get("provider_message_id")
        if isinstance(provider_id, str) and _MAIL_UUID.fullmatch(provider_id):
            self.provider_id = provider_id
        self.copy_id.setVisible(bool(self.provider_id))
        self.copy_id.setToolTip(self.provider_id)
        self.copy_id.setText("Copy email ID")
        self.note.setText(guidance)
        self.show()

    def _copy_id(self):
        if self.provider_id and self.isVisible():
            QGuiApplication.clipboard().setText(self.provider_id)
            self.copy_id.setText("ID copied")

    def _open_dashboard(self):
        if self.isVisible() and not QDesktopServices.openUrl(QUrl("https://resend.com/emails")):
            self.note.setText("Could not open your browser. Visit https://resend.com/emails.")


class MailInboxView(QWidget):
    """Compact Inbox with an empty state, searchable list and reading pane."""

    mailboxChanged = Signal(str)
    folderChanged = Signal(str)
    threadMoveRequested = Signal(str, str, str, str)
    refreshRequested = Signal(str)
    workspaceRequested = Signal(str)
    threadRequested = Signal(str, str)
    notificationOpened = Signal(str, str, str)
    threadOpenRequested = Signal(str, str)
    draftsRequested = Signal()
    sentRequested = Signal()
    deskRequested = Signal()
    newEmailRequested = Signal()
    localMoveRequested = Signal(str, str, str)
    categoryRequested = Signal(str, str)
    quickStepRequested = Signal(dict)
    rulesApplied = Signal()
    batchMoveRequested = Signal(object)
    localCreateFolderRequested = Signal(str)
    localRenameFolderRequested = Signal(str, str)
    localDeleteFolderRequested = Signal(str)
    localCreateLabelRequested = Signal(str)
    localAssignLabelRequested = Signal(str, str, str, bool)
    localFlagRequested = Signal(str, str, bool)
    localReadRequested = Signal(str, str, bool)
    localSearchRequested = Signal(str)
    localPageRequested = Signal(int)
    localSortRequested = Signal(str)
    localRecordRequested = Signal(str, int)
    localRecordOpenRequested = Signal(str, int)
    localRecordLinkRequested = Signal(int)
    localRecordMoveRequested = Signal(str, int, str)
    filedRecordMoveRequested = Signal(str, str, str)
    filedRecordOpenRequested = Signal(str)
    localTrashClearRequested = Signal()
    replyRequested = Signal(str, str)
    replyAllRequested = Signal(str, str)
    archivedImagesRequested = Signal(str, str, object)
    forwardRequested = Signal(str, str)
    fullTextRequested = Signal(str, str, str)
    localCompanyLinkRequested = Signal(str, str)
    linkedCompanyOpenRequested = Signal(str, str, str)
    eventFromMailRequested = Signal(str, str, str)
    taskFromMailRequested = Signal(str, str, str)
    taskFromSavedMailRequested = Signal(dict)
    waitForReplyRequested = Signal(dict, int)
    scheduledRequested = Signal()
    localTicketLinkRequested = Signal(str, str)
    attachmentRequested = Signal(str, str)
    attachmentOpenRequested = Signal(str, str, str, str, int)
    attachmentSaveRequested = Signal(str, str, str, str, int)
    replySubmitRequested = Signal()
    replyAddPeopleRequested = Signal()
    replyPreviewRequested = Signal()
    sentFollowUpRequested = Signal(int)

    def __init__(self, parent=None, *, window_factory=None):
        super().__init__(parent)
        self.connection_state = "disconnected"
        self.current_thread_id = None
        self.current_thread_mailbox = None
        self._linked_company_id = None
        self.items = []
        self._filed_records = []
        self._has_more = False
        self._local_page = 0
        self._local_search_query = None
        self._mailboxes = {}
        self._filing_mailboxes = set()
        self._folder = 'inbox'
        self.local_mode = False
        self.local_folders = []
        self.local_labels = []
        self._filed_records = []
        self._full_text_options = []
        self._accepted_mailbox = None
        self._batch_pending = False
        self.inbox_status = "Use Send / Receive to check Resend."
        self._undo_moves = []
        self._build(window_factory)

    def _build(self, window_factory):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 6)
        root.setSpacing(6)

        # Search and quick access stay visible even with the ribbon collapsed.
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        self.account_picker = QComboBox()
        self.account_picker.setObjectName("enkyronMailAccountPicker")
        self.account_picker.setMinimumWidth(170)
        self.account_picker.setMinimumContentsLength(19)
        self.account_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.account_picker.setAccessibleName("Filter messages by email account")
        self.account_picker.setToolTip("Inbox account")
        self.account_picker.currentIndexChanged.connect(self._account_changed)
        toolbar.addWidget(self.account_picker, 0)
        self.folder_picker = QComboBox()
        self.folder_picker.setObjectName('enkyronMailFolderPicker')
        self.folder_picker.setAccessibleName('Mail folder')
        for label, key in [('Inbox','inbox'), ('Archive','archive'),
                           ('Spam','spam'), ('Trash','trash')]:
            self.folder_picker.addItem(label, key)
        self.folder_picker.currentIndexChanged.connect(self._folder_changed)
        toolbar.addWidget(self.folder_picker, 0)
        self.search = QLineEdit()
        self.search.setObjectName("enkyronMailSearch")
        self.search.setPlaceholderText("Search loaded conversations…")
        self.search.setAccessibleName("Search loaded conversations")
        self.search.setMaxLength(120)
        self.search.setClearButtonEnabled(True)
        self.search.textEdited.connect(self._clear_saved_search)
        self.search.setEnabled(False)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._search_saved_mail)
        self.search_scope = QComboBox()
        self.search_scope.setAccessibleName("Search field")
        for name, value in (("All fields", "all"), ("From", "from"), ("To", "to"),
                            ("Subject", "subject"), ("Body", "body")):
            self.search_scope.addItem(name, value)
        self.search_scope.currentIndexChanged.connect(self._change_search_scope)
        self.search_scope.hide()
        toolbar.addWidget(self.search_scope)
        toolbar.addWidget(self.search, 1)
        self.search_submit = QToolButton()
        self.search_submit.setText("Search")
        self.search_submit.setToolTip("Search saved conversations across folders (Enter)")
        self.search_submit.setStyleSheet("QToolButton {padding:6px 10px; border:1px solid #c7d7df;"
                                       "border-radius:5px; background:white;} QToolButton:hover {background:#def0f3;}")
        self.search_submit.clicked.connect(self._search_saved_mail)
        self.search_submit.hide()
        toolbar.addWidget(self.search_submit)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("enkyronMailRefresh")
        self.refresh_button.setToolTip("Fetch the latest conversations from Resend.")
        self.refresh_button.setEnabled(False)
        self.refresh_button.clicked.connect(self._refresh)
        self.new_email_button = QPushButton("New email")
        self.new_email_button.setObjectName("enkyronMailCompose")
        self.new_email_button.clicked.connect(self.newEmailRequested.emit)
        self.command_bar = QFrame()
        self.command_bar.setObjectName("enkyronMailCommandBar")
        self.command_bar.setStyleSheet(
            "QFrame#enkyronMailCommandBar {background:#eef4f7; border-radius:7px;}"
            "QPushButton, QToolButton {background:white; color:#183a4d; border:1px solid #d4e0e6;"
            "border-radius:5px; padding:5px 8px;}"
            "QPushButton:hover,QToolButton:hover {background:#def0f3;}"
            "QToolButton:checked {background:#d4edef;color:#105663;border-color:#62a5ad;}"
            "QToolButton:focus,QPushButton:focus {border-color:#146b7b;}"
            "QPushButton:disabled,QToolButton:disabled {background:#f7f9fa; color:#738493;}"
            "QPushButton#enkyronMailCompose {background:#146b7b;color:white;font-weight:bold;}"
            "QPushButton#enkyronMailCompose:hover {background:#105663;}")
        quick = QHBoxLayout()
        quick.setSpacing(6)
        self.ribbon_tabs = QTabBar()
        self.ribbon_tabs.setExpanding(False)
        self.ribbon_tabs.setUsesScrollButtons(False)
        self.ribbon_tabs.setDrawBase(False)
        self.ribbon_tabs.setAccessibleName("Mail commands")
        self.ribbon_tabs.setStyleSheet(
            "QTabBar::tab {padding:6px 12px; color:#315366; border-bottom:3px solid transparent;}"
            "QTabBar::tab:selected {color:#126778; border-color:#167380; background:white;}"
            "QTabBar::tab:hover {background:#e7f3f6;}")
        for name in ("Home", "Send / Receive", "Folder", "View"):
            self.ribbon_tabs.addTab(name)
        quick.addWidget(self.ribbon_tabs)
        quick.addStretch()
        self.quick_access = quick
        quick.addWidget(self.new_email_button)
        quick.addWidget(self.refresh_button)
        self.collapse = QToolButton()
        self.collapse.setCheckable(True)
        self.collapse.setArrowType(Qt.ArrowType.UpArrow)
        self.collapse.setToolTip("Collapse or expand ribbon (Ctrl+F1)")
        self.collapse.setAccessibleName("Collapse ribbon")
        quick.addWidget(self.collapse)
        root.addLayout(quick)
        self.ribbon = QStackedWidget()
        self.ribbon.addWidget(self.command_bar)
        self.command_rows = QHBoxLayout(self.command_bar)
        self.command_rows.setContentsMargins(6, 4, 6, 4)
        self.command_rows.setSpacing(7)
        self.primary_tools = QHBoxLayout()
        self.primary_tools.setSpacing(5)
        self.command_rows.addLayout(self.primary_tools)
        self.new_email_button.setStyleSheet(
            "QPushButton {background:#146b7b;color:white;font-weight:bold;padding:7px 13px;}"
            "QPushButton:hover {background:#105663;}")
        root.addWidget(self.ribbon)
        root.addLayout(toolbar)
        self._build_filters(root, toolbar)

        self.connection_label = QLabel(
            "Email is offline. Connect the mail service to receive messages."
        )
        self.connection_label.setObjectName("enkyronMailConnectionStatus")
        self.connection_label.setTextFormat(Qt.TextFormat.PlainText)
        self.connection_label.setWordWrap(True)
        root.addWidget(self.connection_label)

        # Backward-compatible navigation hooks; not extra buttons in the Inbox.
        self.local_drafts_button = QPushButton("Open local drafts", self)
        self.local_drafts_button.setObjectName("enkyronMailOpenDrafts")
        self.local_drafts_button.clicked.connect(self.draftsRequested.emit)
        self.local_drafts_button.hide()
        self.client_desk_button = QPushButton("Open Client Desk", self)
        self.client_desk_button.setObjectName("enkyronMailOpenClientDesk")
        self.client_desk_button.clicked.connect(self.deskRequested.emit)
        self.client_desk_button.hide()

        self.mail_stack = QStackedWidget()
        self.mail_stack.setObjectName("enkyronMailContentStack")

        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(20, 30, 20, 30)
        empty_layout.addStretch(2)
        empty_symbol = QLabel("✉")
        empty_symbol.setObjectName("enkyronMailEmptySymbol")
        empty_symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_symbol.setStyleSheet("font-size: 34px; color: #7891a1;")
        empty_layout.addWidget(empty_symbol)
        self.empty_title = QLabel("Inbox is empty")
        self.empty_title.setObjectName("enkyronMailEmptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setStyleSheet(
            "font-size: 17px; font-weight: 600; color: #20354a;"
        )
        empty_layout.addWidget(self.empty_title)
        self.empty_explanation = QLabel("No messages yet.")
        self.empty_explanation.setObjectName("enkyronMailEmptyExplanation")
        self.empty_explanation.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_explanation.setTextFormat(Qt.TextFormat.PlainText)
        self.empty_explanation.setWordWrap(True)
        self.empty_explanation.setStyleSheet("color: #60768a;")
        empty_layout.addWidget(self.empty_explanation)
        empty_layout.addStretch(3)
        self.mail_stack.addWidget(empty_page)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setObjectName("enkyronMailSplitView")
        self.splitter.setHandleWidth(5)

        left = QFrame()
        left.setObjectName("enkyronMailListPane")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(8)
        list_heading = QHBoxLayout()
        self.list_title = QLabel("Conversations")
        self.list_title.setStyleSheet("font-weight:600; font-size:15px; color:#16394f;")
        list_heading.addWidget(self.list_title)
        list_heading.addStretch()
        self.count = QLabel("0 conversations")
        self.count.setObjectName("enkyronMailCount")
        self.count.setTextFormat(Qt.TextFormat.PlainText)
        self.count.setStyleSheet("color: #60768a;")
        # The count lives in the status bar below the panes.
        self.empty_trash_button = QPushButton("Empty Trash…")
        self.empty_trash_button.setObjectName("enkyronMailEmptyTrash")
        self.empty_trash_button.setToolTip(
            "Clear local Trash after confirmation; retain provider and audit records"
        )
        self.empty_trash_button.clicked.connect(self.localTrashClearRequested.emit)
        self.empty_trash_button.hide()
        list_heading.addWidget(self.empty_trash_button)
        left_layout.addLayout(list_heading)
        self.mail_sort = QComboBox()
        self.mail_sort.setObjectName("enkyronMailSortOrder")
        self.mail_sort.setAccessibleName("Conversation order")
        self.mail_sort.addItem("Newest first", "newest")
        self.mail_sort.addItem("Oldest first", "oldest")
        self.mail_sort.currentIndexChanged.connect(
            lambda _index: self.localSortRequested.emit(
                str(self.mail_sort.currentData())))
        self.mail_sort.hide()
        self.quick_filter = MailFilters()
        self.quick_filter.setAccessibleName("Filter saved conversations")
        self.quick_filter.setTabToolTip(3, "Includes attachment references awaiting review")
        self.quick_filter.hide()
        self.quick_filter.currentChanged.connect(self._change_quick_filter)
        toolbar.addWidget(self.quick_filter)
        order_tools = QHBoxLayout()
        order_tools.addWidget(self.mail_sort, 1)
        self.order_tools = order_tools
        self.list_layout = QToolButton()
        self.list_layout.setText("Layout")
        self.list_layout.setStyleSheet("QToolButton {padding:3px 14px 3px 7px; background:white;"
                                       "border:1px solid #cbd9e2; border-radius:4px; color:#19465b;}"
                                       "QToolButton:hover {background:#e5f1f4;}"
                                       "QToolButton::menu-indicator {subcontrol-position:right center;right:3px;}")
        self.list_layout.setAccessibleName("Conversation list layout")
        self.list_layout.setToolTip("Group this page by date or switch to compact view")
        self.list_layout.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout_menu = QMenu(self.list_layout)
        self.list_layout.setMenu(layout_menu)
        self.by_date = layout_menu.addAction("Group by date")
        self.by_date.setCheckable(True)
        self.by_date.toggled.connect(self._change_sections)
        self.compact_list = layout_menu.addAction("Compact view")
        self.compact_list.setCheckable(True)
        self.compact_list.setToolTip("Hide previews and reduce row height")
        self.compact_list.toggled.connect(self._conversation_layout)
        layout_menu.addSeparator()
        self.expand_dates = layout_menu.addAction("Expand all dates")
        self.expand_dates.setEnabled(False)
        self.expand_dates.triggered.connect(self._expand_dates)
        layout_menu.addSeparator()
        self.alerts = layout_menu.addAction("Desktop notifications")
        self.subject_preview = layout_menu.addAction("Show subject in notifications")
        self.alerts.setCheckable(True)
        self.subject_preview.setCheckable(True)
        self.notification_button = QToolButton()
        self.notification_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.notification_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.notification_button.setIconSize(QSize(19, 19))
        self.notification_button.setStyleSheet(
            "QToolButton {background:white;border:1px solid #beced5;border-radius:4px;"
            "padding:6px 16px 6px 7px;color:#19465b;}"
            "QToolButton:hover {background:#e5f1f4;}"
            "QToolButton::menu-indicator {subcontrol-position:right center;right:3px;}")
        menu = QMenu(self.notification_button)
        menu.addAction(self.alerts)
        menu.addAction(self.subject_preview)
        self.notification_button.setMenu(menu)
        self.quick_access.insertWidget(self.quick_access.indexOf(self.new_email_button),
                                       self.notification_button)
        self.notification_button.hide()
        self._notifiers = set()
        self._folded_dates = set()
        self._section_day = datetime.now().date()
        self.list_layout.hide()
        order_tools.addWidget(self.list_layout)
        self._grouping = False
        self.undo_batch = QToolButton()
        self.undo_batch.setText("Undo")
        self.undo_batch.setToolTip("Undo the last group move if the conversations are unchanged")
        self.undo_batch.clicked.connect(self._undo_batch)
        self.undo_batch.hide()
        self.quick_access.insertWidget(self.quick_access.count() - 1, self.undo_batch)
        self.undo_batch.setStyleSheet("QToolButton {padding:5px 9px; border:1px solid #c7d7df;"
                                      "border-radius:5px; background:white;}")
        left_layout.addLayout(order_tools)
        self.thread_list = MailThreadList()
        self.thread_list.setObjectName("enkyronMailThreadList")
        self.thread_list.setAccessibleName("Conversations in selected mailbox")
        self.thread_list.setWordWrap(True)
        self.thread_list.setMouseTracking(True)
        self.hover_actions = ConversationActions(self)
        self.conversation_delegate = ConversationDelegate(self.thread_list)
        self.thread_list.setItemDelegate(self.conversation_delegate)
        self.thread_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.thread_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.thread_list.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.thread_list.setStyleSheet(
            "QListWidget { background: white; border: 1px solid #d8e2ea;"
            " border-radius: 6px; outline: 0; }"
            "QListWidget::item { padding: 11px 9px; border-bottom: 1px solid #edf2f6; }"
            "QListWidget::item:selected { background: #e4f3f8; color: #20354a; }"
            "QListWidget::item:hover { background: #f0f6fa; }"
        )
        self.thread_list.currentItemChanged.connect(self._selected)
        self.thread_list.sectionClicked.connect(self._toggle_section)
        self.thread_list.selectionGesture.connect(self._batch_mode)
        self.thread_list.selectPage.connect(self._select_visible)
        self.thread_list.itemSelectionChanged.connect(self._batch_count)
        self.thread_list.itemDoubleClicked.connect(self._open_current_thread)
        self.thread_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thread_list.customContextMenuRequested.connect(self._thread_context_menu)
        left_layout.addWidget(self.thread_list, 1)
        self.local_earlier_button = QPushButton("Previous")
        self.local_earlier_button.setObjectName("enkyronMailNewerPage")
        self.local_earlier_button.clicked.connect(
            lambda: self.localPageRequested.emit(max(0, self._local_page - 1)))
        self.local_later_button = QPushButton("Next")
        self.local_later_button.setObjectName("enkyronMailOlderPage")
        self.local_later_button.clicked.connect(
            lambda: self.localPageRequested.emit(self._local_page + 1))
        self.local_earlier_button.hide()
        self.local_later_button.hide()
        for button, label, symbol in ((self.local_earlier_button, "Previous page", "‹"),
                                      (self.local_later_button, "Next page", "›")):
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setText(symbol)
            button.setStyleSheet("QPushButton {padding:0 6px; font-size:18px; min-width:14px;}"
                                 "QPushButton:hover {background:#deeff3;}")
            order_tools.addWidget(button)
        self.list_pane = left
        self.reading_split = QSplitter(Qt.Orientation.Horizontal)
        self.reading_split.setChildrenCollapsible(False)
        self.reading_split.setHandleWidth(5)
        self.reading_split.addWidget(left)
        self.splitter.addWidget(self.reading_split)

        self.reader_stack = QStackedWidget()
        self.reader_stack.setObjectName("enkyronMailReaderStack")
        choose_page = QFrame()
        choose_page.setObjectName("mailWelcome")
        choose_page.setStyleSheet("QFrame#mailWelcome {background:#f5f9fc; border:1px solid #dce7ef; border-radius:8px;}")
        choose_layout = QVBoxLayout(choose_page)
        choose_layout.addStretch()
        symbol = QLabel()
        symbol.setPixmap(_envelope_icon())
        symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        choose_layout.addWidget(symbol)
        choose_text = QLabel("Select a conversation to read it")
        choose_text.setTextFormat(Qt.TextFormat.PlainText)
        choose_text.setWordWrap(True)
        self.reader_empty_text = choose_text
        choose_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        choose_text.setStyleSheet("color:#284b63; font-size:16px; font-weight:600;")
        choose_layout.addWidget(choose_text)
        self.retry_sent = QPushButton("Reload Sent")
        self.retry_sent.setToolTip("Read local Sent history again. No email will be sent.")
        self.retry_sent.clicked.connect(lambda: self.localPageRequested.emit(0))
        self.retry_sent.hide()
        choose_layout.addWidget(self.retry_sent, 0, Qt.AlignmentFlag.AlignHCenter)
        choose_layout.addStretch()
        self.reader_stack.addWidget(choose_page)

        right = QFrame()
        right.setObjectName("enkyronMailReadingPane")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(14, 0, 0, 0)
        right_layout.setSpacing(8)
        self.subject = ReaderSubject("Select a message")
        self.reader_actions = QFrame()
        self.reader_actions.setStyleSheet(
            "QToolButton {background:white; color:#1d4154; padding:4px 7px;"
            "border:1px solid #cedce4; border-radius:5px;}"
            "QToolButton:hover {background:#e5f3f5; border-color:#6babb3;}"
            "QToolButton:checked {background:#d7eff0; color:#105966; border-color:#75afb6;}"
            "QToolButton:disabled {color:#93a5ae;}")
        self.filing_tools = QFrame()
        tools = QHBoxLayout(self.filing_tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(5)
        self.command_rows.addWidget(self.filing_tools)
        self.filing_tools.setEnabled(False)
        def tool(label, hint, slot):
            button = QToolButton()
            button.setText(label)
            button.setToolTip(hint)
            button.setAccessibleName(hint)
            button.clicked.connect(slot)
            tools.addWidget(button)
            return button
        self.flag_action = tool("☆", "Star this conversation", lambda: self._toggle_state("flagged"))
        self.read_action = tool("Mark unread", "Mark as unread", lambda: self._toggle_state("unread"))
        self.archive_action = tool("Archive", "Move to local Archive",
                                   lambda: self._reader_move("archive"))
        self.spam_action = tool("Spam", "Move to local Spam",
                                lambda: self._reader_move(self._spam_target))
        self.trash_action = tool("Trash", "Move to local Trash",
                                 lambda: self._reader_move("trash"))
        self.move_action = tool("Move", "Move to folder", self._choose_destination)
        self.categorize = QToolButton()
        self.categorize.setText("Categorize")
        self.categorize.setToolTip("Apply or remove a category on the selected conversation")
        self.categorize.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.categorize.setStyleSheet("QToolButton {padding-right:16px;}"
                                     "QToolButton::menu-indicator {subcontrol-position:right center;right:3px;}")
        self.categorize.setMenu(QMenu(self.categorize))
        self.categorize.menu().aboutToShow.connect(self._ribbon_categories)
        tools.addWidget(self.categorize)
        filing_icons = ((self.read_action, "unread"), (self.archive_action, "archive"),
                              (self.spam_action, "spam"), (self.trash_action, "trash"),
                              (self.move_action, "folder"), (self.categorize, "categories"))
        for button, key in filing_icons:
            button.setIcon(_folder_icon(key))
            button.setIconSize(QSize(16, 16))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_action = tool("More…", "Move, label, flag or change read status",
                                self._reader_more)
        tools.addStretch()
        tools = QHBoxLayout(self.reader_actions)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(5)
        self.reader_reply = tool("Reply", "Reply to this conversation (Ctrl+R)",
                                 lambda: self.reply_button.click())
        self.reader_reply.setStyleSheet(
            "QToolButton {background:#146b7b;color:white;border-color:#146b7b;}"
            "QToolButton:hover {background:#105663;}")
        self.expand_action = tool("Expand", "Use the full reading area (F8)", self._expand_reader)
        self.expand_action.setCheckable(True)
        self.format_action = tool("Plain text", "Switch message format", self._switch_format)
        self.format_action.setCheckable(True)
        self.open_action = tool("Open", "Open in a separate window",
                                lambda: self._open_current_thread(self._reader_selection()))
        self.find_action = tool("Find", "Find text in this conversation", self._reader_find)
        self.message_details = tool("Details", "Inspect available message metadata or export EML",
                                    self._message_details)
        self.print_action = tool("Print", "Print a plain-text copy of the conversation",
                                 lambda: self._print_conversation(False))
        self.pdf_action = tool("PDF", "Export a plain-text copy of the conversation",
                               lambda: self._print_conversation(True))
        self.previous_message = tool("Previous", "Select previous visible conversation",
                                     lambda: self._step_conversation(-1))
        self.next_message = tool("Next", "Select next visible conversation",
                                 lambda: self._step_conversation(1))
        self.next_unread = tool("Next unread", "Select next unread visible conversation",
                                lambda: self._step_conversation(1, unread_only=True))
        self._reader_size = 12
        self.smaller = tool("A−", "Decrease message text size", lambda: self._reader_zoom(-1))
        self.larger = tool("A+", "Increase message text size", lambda: self._reader_zoom(1))
        self.reader_actions.hide()
        subject_row = QHBoxLayout()
        subject_row.addWidget(self.subject, 1)
        right_layout.addLayout(subject_row)
        self.meta = QLabel("")
        self.meta.setObjectName("enkyronMailMeta")
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.meta.setWordWrap(True)
        self.meta.setStyleSheet("color:#496479;")
        message_info = QHBoxLayout()
        message_info.addWidget(self.meta, 1)
        self.delivery_badge = QLabel()
        self.delivery_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.delivery_badge.hide()
        message_info.addWidget(self.delivery_badge)
        message_info.addWidget(self.reader_actions)
        right_layout.addLayout(message_info)
        self.delivery_notice = DeliveryNotice()
        right_layout.addWidget(self.delivery_notice)
        self.provider_spam_warning = QLabel("Resend marked this thread as spam. Check the sender before replying.")
        self.provider_spam_warning.setWordWrap(True)
        self.provider_spam_warning.setStyleSheet("background:#fff6df;color:#694811;padding:6px")
        self.provider_spam_warning.hide()
        right_layout.addWidget(self.provider_spam_warning)
        self.find_bar = QFrame()
        find_row = QHBoxLayout(self.find_bar)
        find_row.setContentsMargins(0, 0, 0, 0)
        self.find_query = QLineEdit()
        self.find_query.setMaxLength(180)
        self.find_query.setPlaceholderText("Find in this conversation")
        self.find_query.returnPressed.connect(self._reader_find_next)
        find_row.addWidget(self.find_query, 1)
        self.find_result = QLabel()
        find_row.addWidget(self.find_result)
        for name, slot in (("Next", self._reader_find_next), ("Close", self.find_bar.hide)):
            button = QPushButton(name)
            button.clicked.connect(slot)
            find_row.addWidget(button)
        self.find_bar.hide()
        right_layout.addWidget(self.find_bar)
        self.body = InlineMailBrowser()
        self.body.setStyleSheet("QTextBrowser {font-size:12pt; background:white; color:#20354a; border:1px solid #d5e1e8; border-radius:6px; padding:8px;}")
        self.body.setObjectName("enkyronMailPlainTextPreview")
        self.body.setAccessibleName("Read-only conversation; external links disabled")
        self.body.setOpenExternalLinks(False)
        self.body.setOpenLinks(False)
        self.body.anchorClicked.connect(self._inline_attachment_clicked)
        self.body.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.body.customContextMenuRequested.connect(
            self._attachment_context_menu)
        self.body.setReadOnly(True)
        self.body.setPlainText("")
        right_layout.addWidget(self.body, 1)
        self.pdf_tools = QWidget()
        pages = QHBoxLayout(self.pdf_tools)
        pages.setContentsMargins(0, 0, 0, 0)
        self.pdf_previous = QPushButton("Previous")
        self.pdf_next = QPushButton("Next")
        self.pdf_page = QLabel()
        self.pdf_previous.clicked.connect(lambda: self._pdf_turn(-1))
        self.pdf_next.clicked.connect(lambda: self._pdf_turn(1))
        pages.addStretch()
        pages.addWidget(self.pdf_previous)
        pages.addWidget(self.pdf_page)
        pages.addWidget(self.pdf_next)
        pages.addStretch()
        right_layout.addWidget(self.pdf_tools)
        self.attachment_image_scroll = QScrollArea()
        self.attachment_image_scroll.setWidgetResizable(True)
        self.attachment_image_label = QLabel()
        self.attachment_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.attachment_image_scroll.setWidget(self.attachment_image_label)
        right_layout.addWidget(self.attachment_image_scroll, 1)
        self.attachment_image_scroll.hide()
        reply_toolbar = QHBoxLayout()
        self.reply_button = QPushButton("Reply")
        self.reply_button.setObjectName("enkyronMailReply")
        self.reply_button.setToolTip("Reply to this message")
        self.reply_button.clicked.connect(self._request_reply)
        self.reply_all_button = QPushButton("Reply all")
        self.reply_all_button.setToolTip("Review all visible participants before sending")
        self.reply_all_button.clicked.connect(self._request_reply_all)
        self.forward_button = QPushButton("Forward")
        self.forward_button.setObjectName("enkyronMailForward")
        self.forward_button.setToolTip(
            "Prepare a text-only forward for review; never sends automatically")
        self.forward_button.clicked.connect(self._request_forward)
        self.respond_tools = QFrame()
        responses = QHBoxLayout(self.respond_tools)
        responses.setContentsMargins(0, 0, 0, 0)
        responses.setSpacing(5)
        for button in (self.reply_button, self.reply_all_button, self.forward_button):
            responses.addWidget(button)
        self.respond_tools.setEnabled(False)
        self.primary_tools.addSpacing(6)
        self.primary_tools.addWidget(self.respond_tools)
        self.signatures_button = QToolButton()
        self.signatures_button.setText("Signatures…")
        self.signatures_button.clicked.connect(lambda: MailSignatures.configure(self, self.selected_mailbox))
        self.primary_tools.addWidget(self.signatures_button)
        self.primary_tools.addStretch()
        for button, icon in ((self.new_email_button, "mail-message-new"),
                             (self.refresh_button, "mail-send-receive"),
                             (self.reply_button, "mail-reply-sender"),
                             (self.reply_all_button, "mail-reply-all"),
                             (self.forward_button, "mail-forward")):
            button.setIcon(QIcon.fromTheme(icon))
        for keys, target in (("Ctrl+N", self.new_email_button), ("F5", self.refresh_button),
                             ("Ctrl+R", self.reply_button), ("Ctrl+Shift+R", self.reply_all_button),
                             ("F8", self.expand_action), ("Ctrl+F", self.find_action), ("Ctrl+Shift+F", self.search)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda widget=target: self._mail_shortcut(widget))
            target.setToolTip((target.toolTip() or target.accessibleName()) + " (" + keys + ")")
        self.full_text_button = QPushButton("Read full text…")
        self.full_text_button.setObjectName("enkyronMailReadFullText")
        self.full_text_button.setToolTip(
            "Open complete saved plain text from NEMORYTH (never provider HTML)")
        self.full_text_button.clicked.connect(self._request_full_text)
        self.full_text_button.hide()
        subject_row.addWidget(self.full_text_button)
        self.load_images_button = QPushButton("Load external images")
        self.load_images_button.setObjectName("enkyronMailLoadExternalImages")
        self.load_images_button.setToolTip(
            "Only after consent. Remote image servers can detect email opens and your IP address.")
        self.load_images_button.clicked.connect(self._load_external_images)
        self.load_images_button.hide()
        subject_row.addWidget(self.load_images_button)
        self.crm_link_button = QPushButton("Link to CRM…")
        self.crm_link_button.setObjectName("enkyronMailLinkCRM")
        self.crm_link_button.setToolTip(
            "Explicitly associate this saved conversation with one existing CRM company")
        self.crm_link_button.clicked.connect(self._request_company_link)
        self.crm_link_button.hide()
        record_tools = QHBoxLayout()
        record_tools.addWidget(self.crm_link_button)
        self.ticket_link_button = QPushButton("Link to Ticket…")
        self.ticket_link_button.setObjectName("enkyronMailLinkTicket")
        self.ticket_link_button.setToolTip(
            "Explicitly associate this saved conversation with an existing Client Desk ticket")
        self.ticket_link_button.clicked.connect(self._request_ticket_link)
        self.ticket_link_button.hide()
        record_tools.addWidget(self.ticket_link_button)
        self.followup_task_button = QToolButton()
        self.followup_task_button.setText("Create follow-up task…")
        self.followup_task_button.setStyleSheet(
            "QToolButton {background:white; color:#20354a; padding:9px 28px 9px 12px;"
            "border:1px solid #c7d7df; border-radius:5px;}"
            "QToolButton:hover {background:#e5f3f5;}"
            "QToolButton::menu-button {width:22px; border-left:1px solid #c7d7df;}")
        self.followup_task_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.wait_menu = QMenu(self.followup_task_button)
        self.wait_menu.addSection("Waiting for reply")
        for title, days in (("Tomorrow", 1), ("In 3 days", 3), ("In 7 days", 7), ("Custom date…", 0)):
            self.wait_menu.addAction(title).triggered.connect(
                lambda checked=False, offset=days: self._request_wait(offset))
        self.calendar_menu = QMenu(self.followup_task_button)
        self.calendar_menu.addAction("Create follow-up task…").triggered.connect(
            self._request_followup_task)
        self.appointment_action = self.calendar_menu.addAction("Create appointment…")
        self.appointment_action.triggered.connect(lambda: self._request_followup_task(event=True))
        self.appointment_button = QPushButton("Appointment…")
        self.appointment_button.setToolTip("Prepare a local calendar appointment from this conversation")
        self.appointment_button.clicked.connect(self.appointment_action.trigger)
        reply_toolbar.addWidget(self.appointment_button)
        self.followup_task_button.setObjectName("enkyronMailCreateTask")
        self.followup_task_button.setToolTip(
            "Create a task or use the arrow for a Calendar appointment")
        self.followup_task_button.clicked.connect(lambda: self._request_followup_task())
        self.followup_task_button.hide()
        self.appointment_button.hide()
        record_tools.addWidget(self.followup_task_button)
        self.document_dossier_button = QPushButton("Save to dossier…")
        self.document_dossier_button.setObjectName(
            "enkyronMailSaveToDossier"
        )
        self.document_dossier_button.hide()
        record_tools.addWidget(self.document_dossier_button)
        self.attachment_button = QPushButton("Attachments…")
        self.attachment_button.setObjectName("enkyronMailAttachments")
        self.attachment_button.clicked.connect(self._request_attachments)
        self.attachment_button.hide()
        reply_toolbar.addWidget(self.attachment_button)
        self.attachment_button.hide()
        self.attachment_back_button = QPushButton("← Back to email")
        self.attachment_back_button.setObjectName("enkyronMailBackFromAttachment")
        self.attachment_back_button.clicked.connect(self._back_from_attachment)
        self._attachment_previous = None
        self._end_attachment()
        reply_toolbar.addWidget(self.attachment_back_button)
        reply_toolbar.addStretch()
        right_layout.addLayout(reply_toolbar)
        record_tools.addStretch()
        right_layout.addLayout(record_tools)
        if window_factory is None:
            self.reply_editor = ReplyWindow()
            self.reply_editor.resize(960, 680)
        else:
            self.reply_editor = window_factory("ENKYRON · Reply", size=(960, 680),
                                               minimum=(620, 480), dialog_type=ReplyWindow)
        self.reply_editor.setObjectName("enkyronMailInlineReply")
        self.reply_editor.discardRequested.connect(self.cancel_reply_editor)
        self.destroyed.connect(self.reply_editor.deleteLater)
        self.reply_editor.setStyleSheet("""
            QDialog#enkyronMailInlineReply {background:#f5f9fb; color:#15364b;}
            QLabel#replyAddress {color:#12334b; font-weight:bold;}
            QLabel#replyAccount {color:#176e81;}
            QPushButton#enkyronMailSendReply {background:#146b7b; color:white;
                font-weight:bold; padding:9px 22px; border-radius:5px;}
            QPushButton#enkyronMailSendReply:hover {background:#115966;}
            QPushButton#enkyronMailSendReply:disabled {background:#96abb3;}
        """)
        reply_layout = QVBoxLayout(self.reply_editor)
        reply_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        reply_layout.setContentsMargins(16, 14, 16, 14)
        reply_layout.setSpacing(9)
        self.reply_recovery = None
        self.reply_from = QLabel()
        self.reply_from.setObjectName("replyAccount")
        self.reply_from.setTextFormat(Qt.TextFormat.PlainText)
        reply_layout.addWidget(self.reply_from)
        self.reply_target = QLabel("")
        self.reply_target.setObjectName("replyAddress")
        self.reply_target.setWordWrap(True)
        self.reply_target.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reply_target.setTextFormat(Qt.TextFormat.PlainText)
        target_line = QHBoxLayout()
        target_line.addWidget(self.reply_target, 1)
        reply_layout.addLayout(target_line)
        self.reply_people_panel = QFrame()
        people_layout = QVBoxLayout(self.reply_people_panel)
        people_layout.setContentsMargins(0, 0, 0, 0)
        cc_row = QHBoxLayout()
        cc_row.addWidget(QLabel("CC"))
        self.reply_cc = QLineEdit()
        self.reply_cc.setObjectName("enkyronReplyExtraCc")
        self.reply_cc.setMaxLength(12000)
        self.reply_cc.setPlaceholderText(
            "Additional CC addresses, separated by commas"
        )
        cc_row.addWidget(self.reply_cc, 1)
        people_layout.addLayout(cc_row)
        bcc_row = QHBoxLayout()
        bcc_row.addWidget(QLabel("BCC"))
        self.reply_bcc = QLineEdit()
        self.reply_bcc.setObjectName("enkyronReplyExtraBcc")
        self.reply_bcc.setMaxLength(12000)
        self.reply_bcc.setPlaceholderText(
            "Additional private BCC addresses"
        )
        bcc_row.addWidget(self.reply_bcc, 1)
        people_layout.addLayout(bcc_row)
        self.reply_people_panel.hide()
        self.reply_files = QWidget()
        self.reply_files.hide()
        reply_layout.addWidget(self.reply_files)
        reply_layout.addWidget(self.reply_people_panel)
        self.reply_body = MailComposer()
        reply_layout.addWidget(self.reply_body.bar)
        self.reply_body.setObjectName("enkyronMailReplyBody")
        self.reply_body.setPlaceholderText("Write your reply…")
        self.reply_body.setMinimumHeight(130)
        reply_layout.addWidget(self.reply_body, 1)
        self.reply_signature = SignatureButton(self.reply_body)
        target_line.addWidget(self.reply_signature)
        reply_actions = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.cancel_reply_editor)
        participants = QHBoxLayout()
        self.reply_add_people = QPushButton("Add people…")
        self.reply_add_people.setObjectName("enkyronReplyAddPeople")
        self.reply_add_people.setToolTip(
            "Prepare a separate unsent draft with more participants"
        )
        self.reply_add_people.clicked.connect(
            self.toggle_reply_participants
        )
        self.reply_add_people.hide()
        participants.addWidget(self.reply_add_people)
        self.reply_all_toggle = QCheckBox("Include visible participants")
        self.reply_all_toggle.setObjectName("enkyronReplyAll")
        self.reply_all_toggle.setToolTip(
            "Include only participants visible in Resend To/CC. "
            "Other original To recipients may not be available."
        )
        participants.addWidget(self.reply_all_toggle)
        self.reply_preview = QPushButton("Review recipients…")
        self.reply_preview.setObjectName(
            "enkyronReplyPreviewRecipients"
        )
        self.reply_preview.clicked.connect(
            lambda _checked=False:
            self.replyPreviewRequested.emit()
        )
        participants.addWidget(self.reply_preview)
        participants.addStretch()
        reply_layout.addLayout(participants)
        reply_actions.addStretch()
        reply_actions.addWidget(cancel)
        self.reply_send = QPushButton("Send reply…")
        self.reply_send.setObjectName("enkyronMailSendReply")
        self.reply_send.clicked.connect(self.replySubmitRequested.emit)
        reply_actions.addWidget(self.reply_send)
        reply_layout.addLayout(reply_actions)
        self.reply_editor.hide()
        for button in self.reply_editor.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.reader_stack.addWidget(right)
        self.batch_page = QFrame()
        batch = QVBoxLayout(self.batch_page)
        batch.addStretch()
        self.batch_title = QLabel()
        self.batch_title.setStyleSheet("font-weight:bold; font-size:18px; color:#176c7b;")
        batch.addWidget(self.batch_title)
        guide = QLabel("Use Archive, Spam, Trash or Move above. Esc clears the selection.")
        guide.setWordWrap(True)
        batch.addWidget(guide)
        batch.addStretch()
        self.reader_stack.addWidget(self.batch_page)
        self.reader_stack.setCurrentIndex(0)
        self.reading_split.addWidget(self.reader_stack)
        self.reading_split.setSizes([380, 700])
        self.mail_stack.addWidget(self.splitter)
        self.work_area = QSplitter(Qt.Orientation.Horizontal)
        self.work_area.setChildrenCollapsible(False)
        self.work_area.addWidget(self.mail_stack)
        root.addWidget(self.work_area, 1)

        self._build_ribbon(root)
        self._show_empty("Inbox is empty", "No messages yet.")

    def _build_ribbon(self, root):
        def page():
            frame = QFrame()
            frame.setObjectName("enkyronMailCommandBar")
            frame.setStyleSheet(self.command_bar.styleSheet())
            line = QHBoxLayout(frame)
            line.setContentsMargins(7, 5, 7, 5)
            self.ribbon.addWidget(frame)
            return line

        def action(line, name, callback):
            button = QToolButton()
            button.setText(name)
            button.clicked.connect(lambda checked=False: callback())
            line.addWidget(button)
            return button

        sync = page()
        self.sync_current = action(sync, "Sync selected account", self.refresh_button.click)
        self.sync_all = action(sync, "Sync all accounts", lambda: self._refresh(all_accounts=True))
        sync.addWidget(QLabel("Resend · Saved messages stay available offline"))
        sync.addStretch()
        folders = page()
        action(folders, "New folder…", self.create_folder_prompt)
        self.rename_folder = action(folders, "Rename…", lambda: self._edit_folder(self._folder))
        self.delete_folder = action(folders, "Delete empty folder…",
                                    lambda: self._edit_folder(self._folder, delete=True))
        action(folders, "Categories…", self._categories)
        self.pin_folder = action(folders, "Add to Favorites", self._toggle_favorite)
        action(folders, "Rules…", self._manage_rules)
        action(folders, "Keep in Inbox…", self._manage_keep_senders)
        folders.addStretch()
        view = page()
        self.show_folders = QCheckBox("Folder pane")
        self.show_folders.setChecked(True)
        self.show_folders.toggled.connect(self._toggle_folders)
        view.addWidget(self.show_folders)
        view.addSpacing(18)
        view.addWidget(QLabel("Reading pane"))
        self.reading_position = QComboBox()
        self.reading_position.setAccessibleName("Reading pane position")
        self.reading_position.addItems(["Right", "Bottom", "Off"])
        self.reading_position.currentIndexChanged.connect(self._position_reader)
        view.addWidget(self.reading_position)
        self.show_initials = QCheckBox("Initials")
        self.show_initials.setChecked(True)
        self.show_initials.toggled.connect(self._conversation_layout)
        view.addWidget(self.show_initials)
        self.preview_lines = QComboBox()
        self.preview_lines.setAccessibleName("Message preview lines")
        self.preview_lines.addItems(["No preview", "1 line", "2 lines"])
        self.preview_lines.setCurrentIndex(1)
        self.preview_lines.currentIndexChanged.connect(self._conversation_layout)
        view.addWidget(QLabel("Preview"))
        view.addWidget(self.preview_lines)
        # Reuse the list actions so both menus, saved settings and Reset agree.
        self.view_toggles = []
        for setting in (self.compact_list, self.by_date):
            button = QToolButton()
            button.setDefaultAction(setting)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            view.addWidget(button)
            self.view_toggles.append(button)
        self.newest_messages_first = QCheckBox("Newest message first")
        self.newest_messages_first.setToolTip("Apply to the next opened conversation")
        view.addWidget(self.newest_messages_first)
        self.show_deferred = QCheckBox("Show deferred")
        self.show_deferred.setToolTip("Include locally snoozed and ignored conversations in Inbox")
        self.show_deferred.toggled.connect(lambda _: self._filter(self.search.text()))
        view.addWidget(self.show_deferred)
        action(view, "Reset layout", self._reset_layout)
        view.addStretch()
        self.ribbon_tabs.currentChanged.connect(self._ribbon_page)
        self.ribbon_tabs.tabBarClicked.connect(lambda _: self.collapse.setChecked(False))
        self.collapse.toggled.connect(self._collapse_ribbon)
        self.ribbon_key = QShortcut(QKeySequence("Ctrl+F1"), self)
        self.ribbon_key.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.ribbon_key.activated.connect(self.collapse.toggle)
        self.ribbon_tabs.hide()
        self.collapse.hide()
        self.status_row = QFrame()
        self.status_row.setStyleSheet(
            "QToolButton {padding:3px 7px;color:#215266;border:1px solid transparent;}"
            "QToolButton:hover {background:#deeff3;border-color:#accbd0;}")
        bottom = QHBoxLayout(self.status_row)
        bottom.setContentsMargins(0, 0, 0, 0)
        for title in ("Calendar", "Tasks", "Contacts"):
            action(bottom, title, lambda key=title: self.workspaceRequested.emit(key))
        bottom.addSpacing(10)
        bottom.addWidget(self.count)
        self.selection_count = QLabel()
        self.selection_count.setStyleSheet("color:#146b7b;font-weight:bold;")
        bottom.addWidget(self.selection_count)
        self.sync_note = QLabel()
        self.sync_note.setTextFormat(Qt.TextFormat.PlainText)
        self.sync_note.setMinimumWidth(0)
        self.sync_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sync_note.setStyleSheet("color:#536c7b;")
        bottom.addWidget(self.sync_note, 1)
        bottom.addWidget(self.smaller)
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setAccessibleName("Message text size")
        self.zoom.setRange(9, 22)
        self.zoom.setValue(self._reader_size)
        self.zoom.setFixedWidth(110)
        self.zoom.valueChanged.connect(lambda size: self._reader_zoom(size - self._reader_size))
        bottom.addWidget(self.zoom)
        bottom.addWidget(self.larger)
        self.zoom_reset = action(bottom, "100%", lambda: self.zoom.setValue(12))
        self.zoom_reset.setToolTip("Reset message text size")
        root.addWidget(self.status_row)
        self._sync_feedback()
        self.set_sync_enabled(False)

    def _sync_feedback(self):
        note = self.inbox_status
        self.sync_note.setToolTip(note)
        self.sync_note.setText(self.sync_note.fontMetrics().elidedText(
            note, Qt.TextElideMode.ElideRight, max(0, self.sync_note.width() - 10)))

    def _collapse_ribbon(self, collapsed):
        self.ribbon.setVisible(not collapsed)
        self.collapse.setArrowType(Qt.ArrowType.DownArrow if collapsed else Qt.ArrowType.UpArrow)
        self.collapse.setAccessibleName("Expand ribbon" if collapsed else "Collapse ribbon")

    def _ribbon_page(self, index):
        self.collapse.setChecked(False)
        self.ribbon.setCurrentIndex(index)
        self._folder_commands()

    def _folder_commands(self):
        custom = any(f.get("key") == self._folder and f.get("system") is False
                     for f in self.local_folders if isinstance(f, dict))
        self.rename_folder.setEnabled(custom)
        self.delete_folder.setEnabled(custom)

    def _sync_caption(self):
        box = self.selected_mailbox
        self.sync_current.setText("Sync " + str(box or "selected account").title())
        self.sync_current.setVisible(box in ("direction", "support"))

    def set_sync_enabled(self, enabled):
        self.refresh_button.setEnabled(enabled)
        self.sync_all.setEnabled(enabled)
        self.sync_current.setEnabled(enabled)

    def _toggle_folders(self, visible):
        if hasattr(self, "folder_pane") and not hasattr(self, "_split_sizes"):
            self.folder_pane.setVisible(visible)

    def _position_reader(self, index):
        self._restore_panes()
        hidden = index == 2
        self.list_title.setVisible(index != 1)
        self.reader_stack.setVisible(not hidden or self._grouping)
        self.reading_split.setOrientation(Qt.Orientation.Vertical if index == 1 else Qt.Orientation.Horizontal)
        if not hidden:
            self.reading_split.setSizes([220, 420] if index == 1 else [380, 700])

    def _conversation_layout(self, *_):
        self.hover_actions.hide()
        self.conversation_delegate.compact = self.compact_list.isChecked()
        self.preview_lines.setEnabled(not self.conversation_delegate.compact)
        self.conversation_delegate.preview_lines = self.preview_lines.currentIndex()
        self.conversation_delegate.show_initials = self.show_initials.isChecked()
        self.thread_list.doItemsLayout()
        self.thread_list.viewport().update()

    def _reset_layout(self):
        self._restore_panes()
        self.collapse.setChecked(False)
        self.show_folders.setChecked(True)
        self.by_date.setChecked(False)
        self.compact_list.setChecked(False)
        self.show_initials.setChecked(True)
        self.newest_messages_first.setChecked(False)
        self.show_deferred.setChecked(False)
        self.preview_lines.setCurrentIndex(1)
        self.reading_position.setCurrentIndex(0)
        self._position_reader(0)
        self.splitter.setSizes([195, 1080])
        self.zoom.setValue(12)

    @property
    def selected_mailbox(self):
        return self.account_picker.currentData()

    @property
    def selected_folder(self):
        return self._folder if self.local_mode else self.folder_picker.currentData()

    def set_inbox_status(self, note):
        self.inbox_status = note or "No sync result yet"
        self._sync_feedback()
        if (self.selected_folder == "inbox" and self.thread_list.count() == 0
                and self.empty_title.text() == "No saved conversations in Inbox"
                and not self.search.text().strip() and not self.quick_filter.currentIndex()):
            self._show_empty("No saved conversations in Inbox", note)

    def sent_load_failed(self):
        if not self.local_mode or self.selected_folder != "sent":
            return
        self._clear_threads("Sent history unavailable.")
        self.count.setText("Sent unavailable")
        self._show_empty("Could not load Sent", "The number of saved messages is unknown. Try again.")
        self.retry_sent.show()

    def _show_empty(self, title, detail):
        self.retry_sent.hide()
        self.empty_title.setText(title)
        self.empty_explanation.setText(detail)
        if self.local_mode:
            self.reader_empty_text.setText(title if not detail or detail == self.inbox_status else title + "\n\n" + detail)
            self.reader_stack.setCurrentIndex(0)
            self.mail_stack.setCurrentIndex(1)
        else:
            self.mail_stack.setCurrentIndex(0)

    def set_local_mode(self):
        """Local folders own the organization; Resend is transport only."""
        if self.local_mode:
            return
        self.local_mode = True
        self.ribbon_tabs.show()
        self.collapse.show()
        self.folder_picker.hide()
        self.refresh_button.setText("Send / Receive")
        self.refresh_button.setToolTip(
            "Automatic Inbox check every 60 seconds while ENKYRON is open. "
            "Send / Receive runs the full manual synchronization; no provider mail is moved."
        )
        self.search.setPlaceholderText("Search all saved mail · press Enter")
        self.search.setAccessibleName("Search saved mail in NEMORYTH; press Enter")
        self.mail_sort.show()
        self.list_layout.show()
        self.thread_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.quick_filter.show()
        self.search_scope.show()
        self.filter_button.show()
        self.search_submit.show()
        self.thread_list.setDragEnabled(True)
        self.thread_list.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.local_earlier_button.setEnabled(False)
        self.local_later_button.setEnabled(False)
        left = QFrame()
        left.setObjectName("enkyronMailFolderSidebar")
        layout = QVBoxLayout(left)
        layout.setContentsMargins(2, 0, 5, 0)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(QLabel("FOLDERS"))
        head.addStretch()
        add = QPushButton("+ Folder")
        add.setObjectName("enkyronMailFolderAdd")
        add.setAccessibleName("Create a new mail folder")
        add.setMinimumWidth(92)
        add.setToolTip("Create a local folder; drag a conversation onto it")
        add.clicked.connect(self.create_folder_prompt)
        head.addWidget(add)
        layout.addLayout(head)
        self.folder_tree = MailFolderTree()
        self.folder_tree.setObjectName("enkyronMailLocalFolderTree")
        self.folder_tree.setAcceptDrops(True)
        self.folder_tree.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.folder_tree.setDropIndicatorShown(True)
        self.folder_tree.threadDropped.connect(self.localMoveRequested.emit)
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setStyleSheet(
            "QTreeWidget {background:#f2f7fa; border:1px solid #d8e4eb; border-radius:6px; color:#264457; padding:3px;}"
            "QTreeWidget::item {padding:2px 4px; border-radius:4px;}"
            "QTreeWidget::item:hover {background:#e3eef6;}"
            "QTreeWidget::item:selected {background:#cfe9ef; color:#075866; font-weight:bold;}")
        self.folder_tree.setIconSize(QSize(16,16))
        self.folder_tree.setRootIsDecorated(False)
        self.folder_tree.setMinimumWidth(145)
        self.folder_tree.setMaximumWidth(270)
        self.folder_tree.itemClicked.connect(self.select_local_folder)
        self.folder_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_tree.customContextMenuRequested.connect(self._folder_context_menu)
        self.preferences = QSettings("AgentRiskLayer", "ENKYRON")
        self.preferences.beginGroup("Mail/View")
        self._searches = {}
        self._step_busy = False
        self.step_button = QToolButton()
        self.step_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.step_menu = QMenu(self.step_button)
        self.step_menu.aboutToShow.connect(self._step_menu)
        self.step_button.setMenu(self.step_menu)
        self.step_button.clicked.connect(lambda: self._run_step())
        self._step_caption()
        self.step_button.setSizePolicy(add.sizePolicy())
        self.step_button.setAccessibleName("Quick Steps")
        self.step_button.setStyleSheet(
            "QToolButton {padding:5px 9px; color:#145568; background:#e6f3f6;"
            "border:1px solid #b4d5df; border-radius:4px;}"
            "QToolButton:hover {background:#d6eaf0;}"
            "QToolButton::menu-button {width:20px; border-left:1px solid #b4d5df;}")
        layout.addWidget(self.step_button)
        self.shortcuts_button = QToolButton()
        self.shortcuts_button.setText("Search folders")
        self.shortcuts_button.setToolTip("Session searches and saved filters for this account")
        self.shortcuts_button.clicked.connect(self._search_menu)
        self.shortcuts_button.setStyleSheet("QToolButton {border:0; color:#165f72; padding:3px 6px;}"
                                            "QToolButton:hover {background:#e4f2f6;}")
        layout.addWidget(self.shortcuts_button)
        layout.addWidget(self.folder_tree, 1)
        self.quick_move = QPushButton("Quick move…")
        self.quick_move.setStyleSheet("QPushButton {padding:4px 6px;}")
        self.quick_move.setEnabled(False)
        self.quick_move.setToolTip("Move the selected conversation to a favorite folder")
        self.quick_move.clicked.connect(self._quick_move)
        layout.addWidget(self.quick_move)
        self.folder_pane = left
        self.splitter.insertWidget(0, left)
        self.splitter.setSizes([195, 1080])
        self._local_folder_rows([
            {"key":key, "name":name, "system":True}
            for key,name in [
                ("inbox","Inbox"), ("sent","Sent"), ("drafts","Drafts"),
                ("archive","Archive"), ("spam","Spam"), ("trash","Trash")
            ]
        ])
        self._restore_layout()
        self.alerts.setChecked(self.preferences.value("notifications", True, type=bool))
        self.subject_preview.setChecked(self.preferences.value("notifySubject", False, type=bool))
        self.subject_preview.setEnabled(self.alerts.isChecked())
        self._alert_caption()
        self.notification_button.show()
        self.alerts.toggled.connect(self._toggle_alerts)
        self.subject_preview.toggled.connect(lambda v: self.preferences.setValue("notifySubject", v))
        self.notify_since = QDateTime.currentMSecsSinceEpoch()
        self.set_connection_state("connected")
        self._show_empty("Inbox is empty",
                         "Press Send / Receive to import from Resend.")

    def _alert_caption(self):
        enabled = self.alerts.isChecked()
        state = "On" if enabled else "Off"
        button = self.notification_button
        label = "Notifications " + state
        button.setAccessibleName(label)
        button.setToolTip(label + " · Change desktop alerts and subject preview")
        button.setText(label if self.width() >= 1100 else "Alerts " + state)
        button.setIcon(_notification_icon(enabled))

    def _toggle_alerts(self, enabled):
        self._alert_caption()
        self.preferences.setValue("notifications", enabled)
        self.subject_preview.setEnabled(enabled)
        self.notify_since = QDateTime.currentMSecsSinceEpoch()
        if not enabled:
            self.stop_notifications()

    def stop_notifications(self):
        for process in tuple(self._notifiers):
            self._notifiers.discard(process)
            process.kill()

    def notify_arrivals(self, rows, folders, account):
        if (not self.alerts.isChecked() or account != self._account_preferences()
                or self.connection_state != "connected" or not isinstance(rows, list)):
            return
        count = next((f.get("unread_count") for f in folders
                      if isinstance(f, dict) and f.get("key") == "inbox"), None)
        if type(count) is not int or count <= 0:
            return
        valid = [r for r in rows[:8] if isinstance(r, dict)
                 and r.get("mailbox") in ("support", "direction")
                 and r["mailbox"] in self._mailboxes
                 and re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}",
                                  str(r.get("thread_id")))
                 and type(r.get("timestamp")) is int and r["timestamp"] >= self.notify_since]
        if not valid:
            return
        newest = max(valid, key=lambda r: r["timestamp"])
        box, thread = newest["mailbox"], newest["thread_id"]
        subject = " ".join(str(newest.get("subject") or "").split())
        subject = "".join(c for c in subject if c.isprintable())[:120] or "Conversation"
        title = "ENKYRON · Inbox · {} unread".format(count)
        body = "New mail" if len(valid) == 1 else f"{len(valid)} new conversations"
        if self.subject_preview.isChecked():
            body += " · " + escape(subject)
        self._send_notification(title, body, (box, thread, subject), account)

    def _send_notification(self, title, body, target, account):
        # libnotify handles GNOME preferences. Never invoke a shell or pass
        # message IDs to the desktop. Each action owns its original target.
        if len(self._notifiers) >= 8:
            return
        process = QProcess(self)
        self._notifiers.add(process)

        def finished(code, status):
            active = process in self._notifiers
            self._notifiers.discard(process)
            action = bytes(process.readAllStandardOutput()).strip()
            process.deleteLater()
            if (active and code == 0 and status == QProcess.ExitStatus.NormalExit
                    and action == b"default" and self.alerts.isChecked()
                    and self.connection_state == "connected"
                    and account == self._account_preferences()):
                self.notificationOpened.emit(*target)

        def failed(error):
            if error == QProcess.ProcessError.FailedToStart:
                self._notifiers.discard(process)
                process.deleteLater()
                self.set_inbox_status("Desktop notifications require libnotify-bin.")

        process.finished.connect(finished)
        process.errorOccurred.connect(failed)
        timeout = QTimer(process)
        timeout.setSingleShot(True)
        timeout.timeout.connect(process.kill)
        timeout.start(120000)
        process.start("/usr/bin/notify-send", ["--app-name=ENKYRON", "--icon=mail-unread",
                      "--wait", "--action=default=Open latest conversation", "--", title, body])

    def _restore_layout(self):
        prefs = self.preferences
        self._deferred_timer = QTimer(self)
        self._deferred_timer.setInterval(30000)
        self._deferred_timer.timeout.connect(self._refresh_deferred)
        self._deferred_timer.start()
        self.newest_messages_first.setChecked(prefs.value("newestMessagesFirst", False, type=bool))
        self.newest_messages_first.toggled.connect(lambda v: prefs.setValue("newestMessagesFirst", v))
        self.by_date.setChecked(prefs.value("groupByDate", False, type=bool))
        self.compact_list.setChecked(prefs.value("compactList", False, type=bool))
        self.by_date.toggled.connect(lambda v: prefs.setValue("groupByDate", v))
        self.compact_list.toggled.connect(lambda v: prefs.setValue("compactList", v))
        self.show_initials.setChecked(prefs.value("initials", True, type=bool))
        self.preview_lines.setCurrentIndex(max(0, min(2, prefs.value("previewLines", 1, type=int))))
        self.show_initials.toggled.connect(lambda v: prefs.setValue("initials", v))
        self.preview_lines.currentIndexChanged.connect(lambda i: prefs.setValue("previewLines", i))
        self.show_folders.setChecked(prefs.value("folders", True, type=bool))
        position = prefs.value("readerPosition", int(prefs.value("bottom", False, type=bool)), type=int)
        self.reading_position.setCurrentIndex(max(0, min(2, position)))
        self.collapse.setChecked(prefs.value("collapsed", False, type=bool))
        self.zoom.setValue(prefs.value("zoom", 12, type=int))
        self.show_folders.toggled.connect(lambda v: prefs.setValue("folders", v))
        self.reading_position.currentIndexChanged.connect(lambda i: prefs.setValue("readerPosition", i))
        self.collapse.toggled.connect(lambda v: prefs.setValue("collapsed", v))

    def _deferred_entries(self):
        try:
            entries = json.loads(self.preferences.value(
                self._account_preferences() + "deferredThreads", "{}"))
        except (TypeError, ValueError):
            return {}
        return entries if isinstance(entries, dict) else {}

    def _deferred_key(self, mailbox, thread_id):
        return json.dumps([mailbox, thread_id], separators=(",", ":"))

    def _set_deferred(self, mailbox, thread_id, until):
        if (not self.reply_editor.isHidden() or self._grouping
                or self.connection_state != "connected" or self._folder != "inbox"
                or mailbox not in self._mailboxes):
            return
        entries = self._deferred_entries()
        key = self._deferred_key(mailbox, thread_id)
        if until is None:
            entries.pop(key, None)
        else:
            entries[key] = until
        self.preferences.setValue(self._account_preferences() + "deferredThreads", json.dumps(entries))
        self._filter(self.search.text())

    def _snooze_conversation(self, mailbox, thread_id):
        from PySide6.QtWidgets import QDialog, QDateTimeEdit
        dialog = QDialog(self)
        dialog.setWindowTitle("Snooze conversation locally")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Hide from this Inbox view until:"))
        when = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600), dialog)
        when.setCalendarPopup(True)
        when.setMinimumDateTime(QDateTime.currentDateTime().addSecs(60))
        layout.addWidget(when)
        confirm = QPushButton("Snooze", dialog)
        confirm.clicked.connect(dialog.accept)
        layout.addWidget(confirm)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._set_deferred(mailbox, thread_id, when.dateTime().toMSecsSinceEpoch())

    def _refresh_deferred(self):
        if not self.local_mode or self._folder != "inbox" or self._grouping or not self.reply_editor.isHidden():
            return
        entries = self._deferred_entries()
        now = QDateTime.currentMSecsSinceEpoch()
        expired = [key for key, value in entries.items()
                   if type(value) is int and value <= now]
        if expired:
            for key in expired:
                entries.pop(key, None)
            self.preferences.setValue(self._account_preferences() + "deferredThreads", json.dumps(entries))
            self._filter(self.search.text())

    def _account_preferences(self):
        from hashlib import sha256
        identity = json.dumps(sorted(self._mailboxes.items())).encode()
        return "accounts/" + sha256(identity).hexdigest() + "/"

    _rule_fields = {"subject": "Subject contains", "sender": "From address is",
                    "domain": "Sender domain is", "recipient": "To or Cc includes",
                    "body": "Plain text contains"}

    def _rule_review(self, parent, box, rule=None, action_text=""):
        """An explicit preview of ONE selected rule, or the account's recent history."""
        bridge = self.rule_bridge
        review = QDialog(parent)
        review.setWindowTitle("Run rule on saved Inbox" if rule else "Rule history")
        review.resize(760, 475)
        layout = QVBoxLayout(review)
        title = QLabel(self._mailboxes[box] + "  ·  " + (action_text or "Last 100 actions"))
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        if rule:
            explanation = QLabel("Only this rule will run. Each page checks up to 50 local Inbox conversations. "
                                 "Matches use the latest saved external message. Older copies may lack Cc or full text.")
            explanation.setWordWrap(True)
            layout.addWidget(explanation)
        rows = QListWidget()
        rows.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        rows.setStyleSheet("QListWidget::item {padding:7px; border-bottom:1px solid #e4ebef;}"
                           "QListWidget::item:selected {background:#d9edf6; color:#123f55;}")
        layout.addWidget(rows)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        first, more = QPushButton("Refresh"), QPushButton("Next page")
        apply, close = QPushButton("Apply to all shown"), QPushButton("Close")
        for button in (first, more, apply, close):
            button.setAutoDefault(False)
            controls.addWidget(button)
        more.setVisible(bool(rule))
        apply.setVisible(bool(rule))
        close.clicked.connect(review.reject)
        account_key = self._account_preferences()
        state = {"after": None, "next": None, "token": None, "count": 0, "closed": False}
        review.finished.connect(lambda *_: state.update(closed=True))

        def load(write=False):
            if state["closed"] or account_key != self._account_preferences():
                return
            if write and (not state["token"] or not state["count"] or self._batch_pending
                          or self._grouping or not self.reply_editor.isHidden()):
                note.setText("Finish your reply or batch selection before applying a rule.")
                return
            for b in (first, more, apply):
                b.setEnabled(False)
            if not write:
                rows.clear()
            note.setText("Applying…" if write else "Loading…")
            payload = {"mailbox": box}
            command = "mail-rule-history"
            if rule:
                payload = {"rule": rule, "after": state["after"]}
                command = "mail-rule-preview"
                if write:
                    command = "mail-rule-apply"
                    payload.update(confirmed=True, token=state["token"])

            def received(result, error):
                if account_key != self._account_preferences():
                    return
                if write and not error and isinstance(result, dict) and result.get("applied"):
                    self.rulesApplied.emit()
                if state["closed"]:
                    return
                first.setEnabled(True)
                state.update(token=None, count=0, next=None)
                if error or not isinstance(result, dict):
                    note.setText("Action not confirmed. Refresh the preview and check the destination."
                                 if write else "Unable to load. Check the account, category and folder.")
                    return
                state["next"] = result.get("next")
                more.setEnabled(bool(state["next"]))
                if write:
                    rows.clear()
                    note.setText(f'Updated locally: {result.get("applied", 0)}. See History for details.')
                    return
                items = result.get("items", [])
                for row in items:
                    subject = " ".join(str(row.get("subject") or "(No subject)").split())
                    if rule:
                        line = f'{_display_date(row.get("stamp"))}   {subject}'
                    else:
                        when = _display_date(row.get("occurred_at"))
                        mode = "Run now" if row.get("manual") else "Automatic"
                        action = "Category" if row.get("event_kind") == "thread_labeled" else "Moved to"
                        target = row.get("destination") or "(removed)"
                        field = self._rule_fields.get(row.get("field"), "Rule")
                        line = f"{when}  ·  {mode}  ·  {field}  ·  {action} {target}\n{subject}"
                    rows.addItem(line)
                if rule:
                    state.update(token=result.get("token"), count=len(items))
                    note.setText(f'Checked {result.get("examined", 0)} · Matched {len(items)}. '
                                 "Applying changes all listed conversations, even if you later close Rules.")
                    apply.setText("Apply to 1 conversation" if len(items) == 1 else f"Apply to all {len(items)}")
                    apply.setEnabled(bool(items and state["token"]))
                else:
                    note.setText(f"{len(items)} actions. Moves and categories are recorded separately.")

            bridge.call(command, payload=payload, callback=received)

        def advance():
            state["after"] = state["next"]
            load()

        first.clicked.connect(lambda: load())
        more.clicked.connect(advance)
        apply.clicked.connect(lambda: load(True))
        load()
        review.exec()

    @staticmethod
    def _filing_address(raw):
        if not isinstance(raw, str) or len(raw) >= 254 or not raw.isprintable():
            return ""
        text = raw.strip()
        match = re.fullmatch(r"[^<>@]*<([^<>]+)>", text)
        address = (match[1].strip() if match else text).lower()
        if len(address) <= 160 and re.fullmatch(
                r"[a-z0-9_+.%'-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", address):
            return address
        return ""

    def _keep_senders(self):
        if not self._mailboxes or not hasattr(self, "preferences"):
            return {}
        try:
            saved = json.loads(self.preferences.value(self._account_preferences() + "keepSenders", "{}"))
        except (TypeError, ValueError):
            return {}
        if not isinstance(saved, dict):
            return {}
        result = {}
        for box in self._mailboxes:
            entries = saved.get(box)
            if isinstance(entries, list):
                valid = sorted({v for v in entries[:32] if v and self._filing_address(v) == v})
                if valid:
                    result[box] = valid
        return result

    def automatic_filing(self):
        rules = self.inbox_rules()
        payload = {"rules": rules}
        active = {rule["mailbox"] for rule in rules if rule.get("enabled", True)}
        if active:
            payload["keep_senders"] = {box: entries for box, entries in self._keep_senders().items()
                                       if box in active}
        return payload

    def _manage_keep_senders(self, mailbox=None, sender=""):
        if not self._mailboxes:
            return
        path = self._account_preferences() + "keepSenders"
        saved = self._keep_senders()
        dialog = QDialog(self)
        dialog.setWindowTitle("Keep in Inbox")
        dialog.resize(580, 390)
        layout = QVBoxLayout(dialog)
        explanation = QLabel("Skip automatic filing rules for new Inbox conversations from these "
                             "exact addresses. Spam checks and manual filing still apply. "
                             "A matching From address does not verify the sender.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        account = QComboBox()
        for key, address in self._mailboxes.items():
            account.addItem(address, key)
        account.setCurrentIndex(max(0, account.findData(mailbox or self.selected_mailbox)))
        layout.addWidget(account)
        listing = QListWidget()
        layout.addWidget(listing, 1)
        entry = QLineEdit()
        entry.setPlaceholderText("name@example.org")
        entry.setMaxLength(254)
        entry.setText(self._filing_address(sender))
        line = QHBoxLayout()
        line.addWidget(entry, 1)
        add = QPushButton("Add")
        remove = QPushButton("Remove")
        line.addWidget(add)
        line.addWidget(remove)
        layout.addLayout(line)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel, save = QPushButton("Cancel"), QPushButton("Save")
        for button in (add, remove, cancel, save):
            button.setAutoDefault(False)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        def refresh():
            listing.clear()
            addresses = saved.get(account.currentData(), [])
            listing.addItems(addresses)
            note.setText(f"{len(addresses)} of 32 addresses for this account. Save to keep changes.")
            remove.setEnabled(False)

        def append():
            address = self._filing_address(entry.text())
            values = saved.setdefault(account.currentData(), [])
            if not address:
                note.setText("Enter one full email address, up to 160 characters.")
                return False
            if address not in values:
                if len(values) >= 32:
                    note.setText("Remove an address before adding another.")
                    return False
                values.append(address)
                values.sort()
            entry.clear()
            refresh()
            listing.setCurrentRow(values.index(address))
            return True

        def drop():
            if listing.currentRow() >= 0:
                saved[account.currentData()].pop(listing.currentRow())
                refresh()

        def finish():
            if not entry.text().strip() or append():
                dialog.accept()

        def switch():
            entry.clear()
            refresh()

        listing.currentRowChanged.connect(lambda row: remove.setEnabled(row >= 0))
        account.currentIndexChanged.connect(switch)
        entry.returnPressed.connect(append)
        add.clicked.connect(append)
        remove.clicked.connect(drop)
        cancel.clicked.connect(dialog.reject)
        save.clicked.connect(finish)
        refresh()
        addresses = saved.get(account.currentData(), [])
        if entry.text() in addresses:
            listing.setCurrentRow(addresses.index(entry.text()))
            entry.clear()
            note.setText("Already on the list. Choose Remove and Save to restore automatic filing.")
        elif entry.text():
            note.setText("Check the address and account, then choose Save.")
        if dialog.exec() and self._mailboxes and path == self._account_preferences() + "keepSenders":
            self.preferences.setValue(path, json.dumps(saved))

    def inbox_rules(self):
        if not self._mailboxes or not hasattr(self, "preferences"):
            return []
        raw = self.preferences.value(self._account_preferences() + "rules", "[]")
        try:
            rules = json.loads(raw)
        except (TypeError, ValueError):
            return []
        if not isinstance(rules, list):
            return []
        return [r for r in rules[:16] if isinstance(r, dict)
                and set(r) <= {"mailbox", "contains", "folder", "field", "enabled", "label_id"}
                and isinstance(r.get("mailbox"), str) and r["mailbox"] in self._mailboxes
                and isinstance(r.get("field", "subject"), str) and r.get("field", "subject") in self._rule_fields
                and isinstance(r.get("enabled", True), bool)
                and isinstance(r.get("contains"), str) and 2 <= len(r["contains"].strip()) <= 160
                and r["contains"].isprintable() and isinstance(r.get("folder"), str)
                and (not r["folder"] or re.fullmatch("user_[a-f0-9]{32}", r["folder"]))
                and ("label_id" not in r or isinstance(r["label_id"], str) and _MAIL_UUID.fullmatch(r["label_id"]))
                and (r["folder"] or r.get("label_id"))]

    def _manage_rules(self, mailbox=None, subject="", sender=""):
        if not self._mailboxes:
            return
        path = self._account_preferences() + "rules"
        rules = self.inbox_rules()
        dialog = QDialog(self)
        dialog.setWindowTitle("Inbox rules")
        dialog.resize(800, 565)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Local filing · First matching enabled rule wins · Uncheck to disable"))
        listing = QListWidget()
        listing.setStyleSheet(
            "QListWidget::item {padding:6px; color:#1f384c; border-bottom:1px solid #e4ebef;}"
            "QListWidget::item:selected {background:#d9edf6; color:#123f55; border-left:3px solid #176c7b;}")
        layout.addWidget(listing)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        up, down, edit, remove = [QPushButton(t) for t in ("Move up", "Move down", "Edit", "Remove")]
        for button in (up, down, edit, remove):
            button.setAutoDefault(False)
            controls.addWidget(button)
        account, field, dest = QComboBox(), QComboBox(), QComboBox()
        for key, address in self._mailboxes.items():
            account.addItem(address, key)
        account.setCurrentIndex(max(0, account.findData(mailbox or self.current_thread_mailbox or self.selected_mailbox)))
        for key, title in self._rule_fields.items():
            field.addItem(title, key)
        for f in self.local_folders:
            if isinstance(f, dict) and re.fullmatch("user_[a-f0-9]{32}", str(f.get("key"))):
                dest.addItem(f["name"], f["key"])
        form = QFormLayout()
        layout.addLayout(form)
        form.addRow("Account", account)
        form.addRow("Condition", field)
        term = QLineEdit()
        term.setMaxLength(160)
        form.addRow("Match", term)
        dest.addItem("Keep in Inbox", "")
        if self.local_labels:
            dest.setCurrentIndex(dest.count() - 1)
        form.addRow("Move to", dest)
        category = QComboBox()
        category.addItem("No category change", "")
        for entry in self.local_labels:
            category.addItem(self._color_icon([self._color(entry["id"])]), entry["name"], entry["id"])
        form.addRow("Add category", category)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        add = QPushButton("Add rule")
        add.setEnabled(dest.count() > 1 or category.count() > 1)
        buttons.addWidget(add)
        preview, history = QPushButton("Preview Inbox…"), QPushButton("History…")
        for b in (preview, history):
            b.setAutoDefault(False)
            buttons.addWidget(b)
        history.setEnabled(hasattr(self, "rule_bridge"))
        history.setToolTip("Show the last 100 rule actions for the account selected below the list")
        history.clicked.connect(lambda: self._rule_review(dialog, account.currentData()))
        buttons.addStretch()
        cancel, save = QPushButton("Cancel"), QPushButton("Save rules")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        editing = None
        address = re.fullmatch(r"(?:[^<>@]*<([^<>]+)>|([^<>]+))", sender.strip())
        email = (address.group(1) or address.group(2)).strip() if address else ""
        if not re.fullmatch(r'[^@\s<>,;"]+@[a-zA-Z0-9.-]+', email) or len(email) > 160:
            email = ""

        def condition(*_):
            key = field.currentData()
            term.setPlaceholderText({"sender":"name@example.org", "domain":"example.org (exact domain)",
                                     "recipient":"name@example.org", "body":"Words in the plain-text message",
                                     "subject":"Words in the subject"}[key])
            term.setText({"sender":email, "domain":email.partition("@")[2],
                          "subject":subject}.get(key, "") if editing is None else "")
            term.selectAll()
            note.setText("Create a folder or category first." if not add.isEnabled() else
                         "Preview runs the selected rule only. Save rules to enable automatic filing.")
        field.currentIndexChanged.connect(condition)
        field.setCurrentIndex(1 if email else 0)
        condition()

        def controls_state(*_):
            i = listing.currentRow()
            preview.setEnabled(hasattr(self, "rule_bridge") and editing is None and 0 <= i < len(rules)
                               and rules[i].get("enabled", True))
            up.setEnabled(editing is None and i > 0)
            down.setEnabled(editing is None and 0 <= i < len(rules)-1)
            for button in (edit, remove):
                button.setEnabled(editing is None and i >= 0)

        def refresh(selected=0):
            with QSignalBlocker(listing):
                listing.clear()
                for r in rules:
                    i = dest.findData(r["folder"])
                    name = dest.itemText(i) if i >= 0 else "Missing folder · inactive"
                    if r.get("label_id"):
                        k = category.findData(r["label_id"])
                        name += "  +  " + (category.itemText(k) if k >= 0 else "Missing category · inactive")
                    title = self._rule_fields[r.get("field", "subject")]
                    item = QListWidgetItem(f'{r["mailbox"]}  ·  {title}  {r["contains"]}  →  {name}')
                    if r.get("label_id"):
                        item.setIcon(self._color_icon([self._color(r["label_id"])]))
                    item.setToolTip(item.text())
                    item.setCheckState(Qt.CheckState.Checked if r.get("enabled", True) else Qt.CheckState.Unchecked)
                    listing.addItem(item)
                listing.setCurrentRow(min(selected, len(rules)-1))
            controls_state()

        def toggle(item):
            i = listing.row(item)
            if i >= 0:
                rules[i]["enabled"] = item.checkState() == Qt.CheckState.Checked
                controls_state()

        def move(delta):
            i = listing.currentRow()
            if i >= 0 and 0 <= i+delta < len(rules):
                rules.insert(i+delta, rules.pop(i))
                refresh(i+delta)

        def begin_edit(*_):
            nonlocal editing
            if listing.currentRow() < 0 or editing is not None:
                return
            editing = listing.currentRow()
            rule = rules[editing]
            account.setCurrentIndex(account.findData(rule["mailbox"]))
            field.setCurrentIndex(field.findData(rule.get("field", "subject")))
            term.setText(rule["contains"])
            dest.setCurrentIndex(dest.findData(rule["folder"]))
            category.setCurrentIndex(category.findData(rule.get("label_id", "")))
            add.setText("Update rule")
            listing.setEnabled(False)
            controls_state()

        def append():
            nonlocal editing
            value = term.text().strip()
            key = field.currentData()
            if dest.currentIndex() < 0 or category.currentIndex() < 0 or not (dest.currentData() or category.currentData()):
                note.setText("Choose a valid folder or category, or both.")
                return False
            if len(value) < 2 or not value.isprintable() or (editing is None and len(rules) >= 16):
                note.setText("Use 2–160 characters. Maximum 16 rules.")
                return False
            if key in ("sender", "recipient") and not re.fullmatch(r'[^@\s<>,;"]+@[a-zA-Z0-9.-]+', value):
                note.setText("Enter one complete email address.")
                return False
            if key == "domain":
                value = value.removeprefix("@").lower()
                if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", value):
                    note.setText("Enter a domain such as example.org.")
                    return False
            if any(i != editing and r["mailbox"] == account.currentData()
                   and r.get("field", "subject") == key and r["contains"].casefold() == value.casefold()
                   for i, r in enumerate(rules)):
                note.setText("This account already has that condition.")
                return False
            rule = dict(mailbox=account.currentData(), contains=value, folder=dest.currentData())
            if category.currentData():
                rule["label_id"] = category.currentData()
            if key != "subject":
                rule["field"] = key
            index = len(rules) if editing is None else editing
            if editing is None:
                rules.append(rule)
            else:
                if not rules[editing].get("enabled", True):
                    rule["enabled"] = False
                rules[editing] = rule
            editing = None
            listing.setEnabled(True)
            add.setText("Add rule")
            term.clear()
            note.setText("Choose Save rules to apply your changes.")
            refresh(index)
            return True

        def finish():
            if (editing is None and not term.text().strip()) or append():
                dialog.accept()

        def discard():
            if listing.currentRow() >= 0:
                rules.pop(listing.currentRow())
                refresh()

        def show_preview():
            i = listing.currentRow()
            if 0 <= i < len(rules) and rules[i].get("enabled", True):
                r = rules[i]
                self._rule_review(dialog, r["mailbox"], dict(r), listing.item(i).text())

        preview.clicked.connect(show_preview)
        listing.currentRowChanged.connect(controls_state)
        listing.itemChanged.connect(toggle)
        listing.itemDoubleClicked.connect(begin_edit)
        up.clicked.connect(lambda: move(-1))
        down.clicked.connect(lambda: move(1))
        edit.clicked.connect(begin_edit)
        remove.clicked.connect(discard)
        add.clicked.connect(append)
        save.clicked.connect(finish)
        add.setDefault(True)
        refresh()
        if dialog.exec() and path == self._account_preferences() + "rules":
            self.preferences.setValue(path, json.dumps(rules, ensure_ascii=False))

    def _favorites(self):
        return self.preferences.value(self._account_preferences() + "favorites", [], type=list)

    def _toggle_favorite(self):
        if not self._mailboxes or not any(f.get("key") == self._folder
                                         for f in self.local_folders if isinstance(f, dict)):
            return
        keys = self._favorites()
        if self._folder in keys:
            keys.remove(self._folder)
        else:
            keys.append(self._folder)
        self.preferences.setValue(self._account_preferences() + "favorites", keys)
        self._local_folder_rows(self.local_folders)

    _filter_names = {"from": "From", "to": "To", "subject": "Subject",
                     "body": "Message text", "filename": "Filename"}
    _filter_flags = {"unread": "Unread", "flagged": "Starred", "attachments": "Has attachments"}

    def _build_filters(self, root, toolbar):
        self.active_criteria = {}
        self.filter_button = QToolButton()
        self.filter_button.setText("Filters")
        self.filter_button.setToolTip("Combine search conditions and save named filters")
        self.filter_button.setStyleSheet(self.search_submit.styleSheet() +
            " QToolButton:checked {color:white;background:#146b7b;}")
        self.filter_button.setCheckable(True)
        self.filter_button.hide()
        toolbar.addWidget(self.filter_button)
        self.filters = QFrame()
        self.filters.setObjectName("mailCriteria")
        self.filters.setStyleSheet(
            "QFrame#mailCriteria {background:#edf4f7;border-radius:6px;}"
            "QLineEdit, QPushButton, QComboBox {background:white;color:#183a4d;"
            "border:1px solid #c8d9e0;border-radius:4px;padding:5px;}"
            "QPushButton:hover {background:#dceff2;} QLineEdit:focus {border-color:#147687;}"
            "QPushButton#applyCriteria {background:#146b7b;color:white;padding:5px 14px;}")
        root.addWidget(self.filters)
        self.filters.hide()
        self.filter_button.toggled.connect(self.filters.setVisible)
        stack = QVBoxLayout(self.filters)
        stack.setContentsMargins(8, 7, 8, 7)
        fields = QHBoxLayout()
        stack.addLayout(fields)
        self.criteria_edits = {}
        for key, title in self._filter_names.items():
            edit = QLineEdit()
            edit.setClearButtonEnabled(True)
            edit.setMaxLength(120)
            edit.setPlaceholderText(title + " contains…")
            edit.setAccessibleName(title + " contains")
            edit.returnPressed.connect(self._apply_filters)
            fields.addWidget(edit, 1)
            self.criteria_edits[key] = edit
        row = QHBoxLayout()
        stack.addLayout(row)
        self.criteria_checks = {}
        for key, title in self._filter_flags.items():
            check = QCheckBox(title)
            row.addWidget(check)
            self.criteria_checks[key] = check
        row.addStretch()
        self.saved_filters = QComboBox()
        self.saved_filters.setAccessibleName("Saved filters for this mailbox")
        self.saved_filters.setMinimumContentsLength(14)
        self.saved_filters.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.saved_filters.activated.connect(self._restore_filter)
        row.addWidget(self.saved_filters)
        for title, slot in (("Save as…", self._save_filter), ("Delete", self._delete_filter),
                            ("Clear", self._clear_filters), ("Apply", self._apply_filters)):
            button = QPushButton(title)
            button.clicked.connect(slot)
            row.addWidget(button)
            if title == "Apply":
                button.setObjectName("applyCriteria")
                button.setToolTip("Match all conditions across saved conversations in this account")
            if title == "Delete":
                self.delete_filter = button
                button.setEnabled(False)
                self.saved_filters.currentIndexChanged.connect(lambda i: self.delete_filter.setEnabled(i > 0))
        self.filter_button.toggled.connect(self._refresh_filters)
        self.filters.setToolTip("All fields must match the same saved message. Searches use cached content only.")

    def _filter_key(self):
        return self._account_preferences() + "filters/" + str(self.selected_mailbox)

    def _named_filters(self):
        if not self._mailboxes or self.selected_mailbox not in ("all", "support", "direction"):
            return {}
        try:
            data = json.loads(self.preferences.value(self._filter_key(), "{}", type=str))
        except (ValueError, TypeError):
            return {}
        valid = {}
        if not isinstance(data, dict):
            return valid
        for name, spec in list(data.items())[:30]:
            if not name.strip() or len(name) > 50 or not isinstance(spec, dict):
                continue
            criteria = spec.get("criteria")
            if not isinstance(criteria, dict) or not all(
                    (k in self._filter_names and isinstance(v, str) and v.strip() and len(v) <= 120)
                    or (k in self._filter_flags and v is True) for k, v in criteria.items()):
                continue
            term = spec.get("term")
            if (isinstance(term, str) and len(term) <= 120 and (term.strip() or criteria or spec.get("quick"))
                    and all(type(spec.get(k)) is int and 0 <= spec[k] < control.count()
                            for k, control in (("scope", self.search_scope), ("quick", self.quick_filter),
                                               ("sort", self.mail_sort)))):
                valid[name] = spec
        return valid

    def _refresh_filters(self, *_):
        selected = self.saved_filters.currentData()
        self.saved_filters.clear()
        self.saved_filters.addItem("Saved filters")
        for name in sorted(self._named_filters(), key=str.casefold):
            self.saved_filters.addItem(name, name)
        self.saved_filters.setCurrentIndex(max(0, self.saved_filters.findData(selected)))

    def _filter_spec(self):
        criteria = {key: edit.text().strip() for key, edit in self.criteria_edits.items()
                    if edit.text().strip()}
        criteria.update({key: True for key, check in self.criteria_checks.items() if check.isChecked()})
        return dict(criteria=criteria, term=self.search.text().strip(), scope=self.search_scope.currentIndex(),
                    quick=self.quick_filter.currentIndex(), sort=self.mail_sort.currentIndex())

    def _save_filter(self):
        spec = self._filter_spec()
        if not (spec["criteria"] or spec["term"] or spec["quick"]):
            QMessageBox.information(self, "Save filter", "Enter a search term or select a condition first.")
            return
        key = self._filter_key()
        name, ok = QInputDialog.getText(self, "Save filter",
            "Name (up to 50 characters). Search terms will be stored locally in plain text.")
        name = name.strip()
        if not ok or not name or key != self._filter_key():
            return
        entries = self._named_filters()
        if len(name) > 50 or len(entries) >= 30 or name.casefold() in {n.casefold() for n in entries}:
            QMessageBox.warning(self, "Save filter", "Use a unique name of up to 50 characters. Limit 30 per mailbox.")
            return
        entries[name] = spec
        self.preferences.setValue(key, json.dumps(entries))
        self._refresh_filters()
        self.saved_filters.setCurrentIndex(self.saved_filters.findData(name))

    def _delete_filter(self):
        name = self.saved_filters.currentData()
        key = self._filter_key()
        entries = self._named_filters()
        if name in entries and QMessageBox.question(self, "Delete filter",
                "Delete the selected saved filter? Messages are unchanged.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes and key == self._filter_key():
            del entries[name]
            self.preferences.setValue(key, json.dumps(entries))
            self._refresh_filters()

    def _restore_filter(self, index):
        spec = self._named_filters().get(self.saved_filters.itemData(index))
        if spec:
            self._run_filter(spec)

    def _apply_filters(self):
        self._run_filter(self._filter_spec())

    def _clear_filters(self):
        self._run_filter(dict(criteria={}, term="", scope=0, quick=0, sort=self.mail_sort.currentIndex()))
        self.saved_filters.setCurrentIndex(0)

    def _set_criteria(self, criteria):
        self.active_criteria = dict(criteria)
        for key, edit in self.criteria_edits.items():
            edit.setText(criteria.get(key, ""))
        for key, check in self.criteria_checks.items():
            check.setChecked(bool(criteria.get(key)))
        self.filter_button.setText(f"Filters ({len(criteria)})" if criteria else "Filters")
        self.filter_button.setAccessibleName(self.filter_button.text())
        self.filter_button.setToolTip(
            "Active across saved folders · " + ", ".join(
                title for key, title in {**self._filter_names, **self._filter_flags}.items()
                if key in criteria) if criteria else "Combine search conditions and save named filters")

    def _run_filter(self, spec):
        if (not self.local_mode or self.connection_state != "connected" or not self._mailboxes
                or self._folder in ("sent", "drafts") or self._grouping or self._batch_pending
                or not self._confirm_inline_reply_discard()):
            return
        self.hide_reply_editor()
        self._set_criteria(spec["criteria"])
        for control, key in ((self.search_scope, "scope"), (self.quick_filter, "quick"), (self.mail_sort, "sort")):
            with QSignalBlocker(control):
                control.setCurrentIndex(spec[key])
        with QSignalBlocker(self.search):
            self.search.setText(spec["term"])
        self.localSearchRequested.emit(spec["term"])

    def _search_menu(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        account = self.selected_mailbox
        entries = self._searches.setdefault(account, [])
        active = (account is not None and self.connection_state == "connected"
                  and self._folder not in ("sent", "drafts") and not self._batch_pending)
        query = self.search.text().strip()
        spec = (query, self.search_scope.currentIndex(), self.quick_filter.currentIndex())
        save = menu.addAction("Save current search for this session")
        save.setEnabled(active and bool(query) and not self.active_criteria and spec not in entries and len(entries) < 20)
        menu.addSeparator()
        choices = {}
        for term, scope, quick in entries:
            label = f"{self.search_scope.itemText(scope)} · {self.quick_filter.tabText(quick)} · {term}"
            item = menu.addAction(label.replace("&", "&&"))
            item.setEnabled(active)
            choices[item] = (term, scope, quick)
        clear = menu.addAction("Clear saved searches")
        clear.setEnabled(bool(entries))
        menu.addSeparator()
        persistent = menu.addAction("Open saved filters…")
        persistent.setEnabled(active and not self._grouping)
        chosen = menu.exec(self.shortcuts_button.mapToGlobal(self.shortcuts_button.rect().bottomLeft()))
        if account != self.selected_mailbox:
            return
        if chosen == persistent:
            self.filter_button.setChecked(True)
            self.saved_filters.setFocus()
        elif chosen == save:
            entries.append(spec)
        elif chosen == clear:
            entries.clear()
        elif chosen in choices:
            self._open_search(choices[chosen])

    def _open_search(self, spec):
        if (self.connection_state != "connected" or self._folder in ("sent", "drafts")
                or self._batch_pending or not self._confirm_inline_reply_discard()):
            return
        self.hide_reply_editor()
        self._set_criteria({})
        term, scope, quick = spec
        with QSignalBlocker(self.search_scope), QSignalBlocker(self.quick_filter), QSignalBlocker(self.search):
            self.search_scope.setCurrentIndex(scope)
            self.quick_filter.setCurrentIndex(quick)
            self.search.setText(term)
        self.localSearchRequested.emit(term)

    _palette = {"Blue": "#2469bc", "Red": "#ce394d", "Orange": "#d76a14",
                "Green": "#22845e", "Purple": "#8056bc", "Teal": "#007d91",
                "Pink": "#c14585", "Grey": "#667588"}

    def _color_icon(self, colors):
        pixmap = QPixmap(14, 14)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        for index, color in enumerate(colors[:4]):
            start = index * 14 // min(len(colors), 4)
            end = (index + 1) * 14 // min(len(colors), 4)
            painter.fillRect(0, start, 14, end-start, QColor(self._palette.get(color, "#2469bc")))
        painter.end()
        return QIcon(pixmap)

    def _color(self, ident):
        return self.preferences.value("colors/" + ident, "Blue", type=str)

    def _paint_categories(self, item, record):
        ids = record.get("category_ids") or []
        if ids and isinstance(ids, list) and hasattr(self, "preferences"):
            item.setIcon(self._color_icon([self._color(k) for k in ids if isinstance(k, str)]))

    def _categories(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Mail categories")
        form = QFormLayout(dialog)
        category, color = QComboBox(), QComboBox()
        category.addItem("New category…", None)
        for entry in self.local_labels:
            category.addItem(self._color_icon([self._color(entry["id"])]), entry["name"], entry["id"])
        name = QLineEdit()
        name.setMaxLength(50)
        for value in self._palette:
            color.addItem(self._color_icon([value]), value)
        form.addRow("Category", category)
        form.addRow("Name", name)
        form.addRow("Color on this computer", color)
        save = QPushButton("Create category")
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dialog.reject)
        form.addRow(cancel, save)

        def select():
            ident = category.currentData()
            name.setEnabled(not ident)
            name.setText(category.currentText() if ident else "")
            color.setCurrentText(self._color(ident) if ident else "Blue")
            save.setText("Save color" if ident else "Create category")
        category.currentIndexChanged.connect(select)
        save.clicked.connect(dialog.accept)
        if not dialog.exec():
            return
        if category.currentData():
            self.set_category_color(category.currentData(), color.currentText())
        elif name.text().strip():
            self.categoryRequested.emit(name.text().strip(), color.currentText())

    def set_category_color(self, ident, color):
        if color not in self._palette or not isinstance(ident, str) or not _MAIL_UUID.fullmatch(ident):
            return
        self.preferences.setValue("colors/" + ident, color)
        for index in range(self.thread_list.count()):
            item = self.thread_list.item(index)
            i = item.data(Qt.ItemDataRole.UserRole + 2)
            if isinstance(i, int) and 0 <= i < len(self.items):
                self._paint_categories(item, self.items[i])

    def _steps(self):
        if not self._mailboxes:
            return []
        try:
            data = json.loads(self.preferences.value(self._account_preferences() + "steps", "[]"))
        except (ValueError, TypeError):
            return []
        if not isinstance(data, list):
            return []
        return [s for s in data if isinstance(s, dict) and isinstance(s.get("name"), str)
                and s["name"].strip() and set(s) <= {"name", "folder", "label_id", "flagged"}
                and isinstance(s.get("folder", ""), str) and isinstance(s.get("label_id", ""), str)
                and (s.get("folder") or s.get("label_id") or s.get("flagged") is True)]

    def _step_menu(self):
        self.step_menu.clear()
        for step in self._steps():
            action = self.step_menu.addAction(step["name"].replace("&", "&&"))
            if step.get("label_id"):
                action.setIcon(self._color_icon([self._color(step["label_id"])]))
            action.triggered.connect(lambda checked=False, s=step: self._run_step(s))
        self.step_menu.addSeparator()
        self.step_menu.addAction("Manage Quick Steps…", self._edit_steps)
        self.step_menu.addAction("Manage categories…", self._categories)

    def _step_caption(self):
        steps = self._steps()
        title = steps[0]["name"] if steps else "Quick Steps…"
        self.step_button.setText(self.step_button.fontMetrics().elidedText(
            title, Qt.TextElideMode.ElideRight, 135).replace("&", "&&"))
        self.step_button.setToolTip("Quick Steps · " + title + " · Use the arrow to manage actions")

    def _edit_steps(self):
        if not self._mailboxes:
            return
        path = self._account_preferences() + "steps"
        steps = self._steps()
        dialog = QDialog(self)
        dialog.setWindowTitle("Quick Steps")
        form = QFormLayout(dialog)
        choice, category, folder = QComboBox(), QComboBox(), QComboBox()
        choice.addItem("Create a Quick Step")
        for step in steps:
            choice.addItem(step["name"])
        name = QLineEdit()
        name.setMaxLength(40)
        name.setPlaceholderText("e.g. Important client")
        category.addItem("No category change", "")
        for entry in self.local_labels:
            category.addItem(self._color_icon([self._color(entry["id"])]), entry["name"], entry["id"])
        folder.addItem("Keep current folder", "")
        for entry in self.local_folders:
            if entry.get("key") == "archive" or str(entry.get("key")).startswith("user_"):
                folder.addItem(entry["name"], entry["key"])
        flag = QCheckBox("Flag for follow-up")
        pin = QCheckBox("Show as the one-click button")
        form.addRow("Quick Step", choice)
        form.addRow("Name", name)
        form.addRow("Add category", category)
        form.addRow("Move to", folder)
        form.addRow(flag)
        form.addRow(pin)
        note = QLabel("Add colors via Folder → Categories. Changes affect local mail only.")
        form.addRow(note)
        actions = QHBoxLayout()
        remove, cancel, save = QPushButton("Delete"), QPushButton("Cancel"), QPushButton("Save")
        for b in (remove, cancel, save):
            b.setAutoDefault(False)
            actions.addWidget(b)
        form.addRow(actions)

        def select(index):
            step = steps[index-1] if index else {}
            name.setText(step.get("name", ""))
            category.setCurrentIndex(category.findData(step.get("label_id", "")))
            folder.setCurrentIndex(folder.findData(step.get("folder", "")))
            flag.setChecked(bool(step.get("flagged")))
            pin.setChecked(index == 1 or not steps)
            remove.setEnabled(index > 0)

        def finish(delete=False):
            index = choice.currentIndex()
            step = {"name": name.text().strip()}
            if not delete:
                if category.currentIndex() < 0 or folder.currentIndex() < 0:
                    note.setText("Select a replacement for the missing category or folder.")
                    return
                if not step["name"] or any(s["name"].casefold() == step["name"].casefold()
                                           for i, s in enumerate(steps, 1) if i != index):
                    note.setText("Enter a unique name.")
                    return
                if category.currentData():
                    step["label_id"] = category.currentData()
                if folder.currentData():
                    step["folder"] = folder.currentData()
                if flag.isChecked():
                    step["flagged"] = True
                if len(step) == 1:
                    note.setText("Choose at least one action.")
                    return
            if index:
                steps.pop(index-1)
            if not delete:
                steps.insert(0 if pin.isChecked() else index-1 if index > 1 else len(steps), step)
            if path == self._account_preferences() + "steps":
                self.preferences.setValue(path, json.dumps(steps))
                self._step_caption()
            dialog.accept()

        choice.currentIndexChanged.connect(select)
        select(0)
        cancel.clicked.connect(dialog.reject)
        save.clicked.connect(lambda: finish())
        remove.clicked.connect(lambda: finish(True))
        dialog.exec()

    def _run_step(self, step=None):
        steps = self._steps()
        if not steps:
            self._edit_steps()
            return
        step = step or steps[0]
        row = self._reader_selection()
        if (step not in steps or self._step_busy or self._grouping or self._batch_pending
                or self.connection_state != "connected" or row is None or row.isHidden()
                or not self.reply_editor.isHidden() or self._reader_record() is None):
            self.connection_label.setText("Select one conversation and finish any open reply first.")
            self.connection_label.show()
            return
        source = row.data(Qt.ItemDataRole.UserRole + 1)
        if source in ("drafts", "sent", "hidden") or not source:
            return
        self._step_busy = True
        self.step_button.setEnabled(False)
        self.quickStepRequested.emit(dict(mailbox=self.current_thread_mailbox,
            thread_id=self.current_thread_id, source=source,
            quick_step={k: v for k, v in step.items() if k != "name"}))


    def _quick_move(self):
        if self._grouping or self._batch_pending or not self.reply_editor.isHidden():
            return
        row = self._reader_selection()
        if row is None or row.isHidden() or self.connection_state != "connected":
            return
        target = row.data(Qt.ItemDataRole.UserRole)
        source = row.data(Qt.ItemDataRole.UserRole + 1)
        if source in ("sent", "drafts", "hidden"):
            return
        favorites = self._favorites()
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        destinations = {}
        for folder in self.local_folders:
            key = folder.get("key")
            if key in favorites and key not in (source, "hidden", "drafts", "sent"):
                destinations[menu.addAction(folder["name"].replace("&", "&&"))] = key
        if not destinations:
            menu.addAction("Pin another folder via Folder → Add to Favorites").setEnabled(False)
        chosen = menu.exec(self.quick_move.mapToGlobal(self.quick_move.rect().topRight()))
        if (chosen in destinations and self._reader_selection() is row
                and target == (self.current_thread_mailbox, self.current_thread_id)
                and not self._grouping and not self._batch_pending and self.connection_state == "connected"):
            self._reader_move(destinations[chosen])

    def _local_folder_rows(self, folders):
        current = self._folder
        self.local_folders = list(folders)
        if not self.local_mode:
            return
        self.folder_tree.blockSignals(True)
        self.folder_tree._highlight_folder(None)
        self.folder_tree.clear()
        selected = None
        favorites = self._favorites()
        self.pin_folder.setText("Remove from Favorites" if current in favorites else "Add to Favorites")
        # Virtual, never offered as a move or drop destination.
        visible = list(self.local_folders)
        for i, entry in enumerate(visible):
            if isinstance(entry, dict) and entry.get("key") == "sent":
                visible.insert(i + 1, {"key": "scheduled", "name": "Scheduled"})
                break
        for folder in sorted(visible, key=lambda f: not isinstance(f, dict) or f.get("key") not in favorites):
            if not isinstance(folder, dict):
                continue
            key = folder.get("key")
            name = folder.get("name")
            if not isinstance(key, str) or not isinstance(name, str):
                continue
            unread = folder.get("unread_count")
            count = unread if isinstance(unread, int) and 0 <= unread <= 1000000 else 0
            display = name + ("  (" + str(count) + ")" if count else "")
            item = QTreeWidgetItem([("★  " if key in favorites else "") + display])
            if count:
                font = QFont(item.font(0))
                font.setBold(True)
                item.setFont(0, font)
            item.setToolTip(0, name + (" — " + str(count) + " unread" if count else ""))
            item.setIcon(0, _folder_icon(key))
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            # Larger Qt hit area so a drop does not require pixel-perfect aim.
            item.setSizeHint(0, QSize(0, 30))
            self.folder_tree.addTopLevelItem(item)
            if key == current:
                selected = item
        if selected:
            self.folder_tree.setCurrentItem(selected)
        self.folder_tree.blockSignals(False)
        self._folder_commands()

    def _folder_context_menu(self, pos):
        """Rename or remove only user-created folders, never provider mail."""
        if not self.local_mode:
            return
        item = self.folder_tree.itemAt(pos)
        if item is None:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        folder = next((f for f in self.local_folders
                       if isinstance(f, dict) and f.get("key") == key), None)
        if folder and folder.get("key") == "trash":
            menu = QMenu(self)
            clear = menu.addAction("Empty Trash (local view; audit retained)…")
            selected = menu.exec(self.folder_tree.viewport().mapToGlobal(pos))
            if selected == clear:
                self.localTrashClearRequested.emit()
            return
        if not folder or folder.get("system") is not False:
            return
        menu = QMenu(self)
        rename = menu.addAction("Rename folder…")
        delete = menu.addAction("Delete empty folder…")
        selected = menu.exec(self.folder_tree.viewport().mapToGlobal(pos))
        if selected in (rename, delete):
            self._edit_folder(key, delete=selected == delete)

    def _edit_folder(self, key, delete=False):
        folder = next((f for f in self.local_folders if isinstance(f, dict)
                       and f.get("key") == key and f.get("system") is False), None)
        if not self.local_mode or not folder:
            return
        if not delete:
            name, accepted = QInputDialog.getText(
                self, "Rename local folder", "Folder name:",
                text=str(folder.get("name") or ""))
            if accepted and name.strip() and name.strip() != folder.get("name"):
                self.localRenameFolderRequested.emit(key, name.strip())
        elif QMessageBox.question(self, "Delete empty folder",
                "Delete the selected empty local folder?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            # The server additionally refuses deletion when messages remain.
            self.localDeleteFolderRequested.emit(key)

    def set_local_folders(self, folders):
        if isinstance(folders, list):
            self._local_folder_rows(folders)

    def set_local_labels(self, labels):
        self.local_labels = labels if isinstance(labels, list) else []

    def select_local_folder(self, item, _column):
        self.activate_local_folder(item.data(0, Qt.ItemDataRole.UserRole))

    def _restore_local_folder_selection(self):
        if not self.local_mode:
            return
        for row in range(self.folder_tree.topLevelItemCount()):
            item = self.folder_tree.topLevelItem(row)
            if item.data(0, Qt.ItemDataRole.UserRole) == self._folder:
                self.folder_tree.blockSignals(True)
                self.folder_tree.setCurrentItem(item)
                self.folder_tree.blockSignals(False)
                break

    def activate_local_folder(self, folder):
        """Navigate with one folder tree, with no secondary Sent/Drafts pages."""
        if not self.local_mode or not isinstance(folder, str):
            return
        if folder == "scheduled":
            self._restore_local_folder_selection()
            self.scheduledRequested.emit()
            return
        keys = {f.get("key") for f in self.local_folders if isinstance(f, dict)}
        if folder not in keys:
            self._restore_local_folder_selection()
            return
        if folder == self._folder:
            return
        if not self._confirm_inline_reply_discard():
            self._restore_local_folder_selection()
            return
        self._folder = folder
        self.pin_folder.setText("Remove from Favorites" if folder in self._favorites() else "Add to Favorites")
        self._folder_commands()
        self.quick_filter.blockSignals(True)
        self.quick_filter.setCurrentIndex(0)
        self.quick_filter.blockSignals(False)
        self.quick_filter.setEnabled(folder not in ("sent", "drafts"))
        self.search_scope.setEnabled(folder not in ("sent", "drafts"))
        self.search_submit.setVisible(folder not in ("sent", "drafts"))
        self.filter_button.setVisible(folder not in ("sent", "drafts"))
        self.empty_trash_button.setVisible(folder == "trash")
        for row in range(self.folder_tree.topLevelItemCount()):
            node = self.folder_tree.topLevelItem(row)
            if node.data(0, Qt.ItemDataRole.UserRole) == folder:
                self.folder_tree.blockSignals(True)
                self.folder_tree.setCurrentItem(node)
                self.folder_tree.blockSignals(False)
                break
        self._clear_threads("No saved messages in this folder.")
        if self.selected_mailbox is not None:
            self.folderChanged.emit(folder)

    def create_folder_prompt(self):
        if not self.local_mode:
            return
        name, accepted = QInputDialog.getText(
            self, "New local folder", "Folder name:")
        if accepted and name.strip():
            self.localCreateFolderRequested.emit(name.strip())

    def _local_context_menu(self, item, pos):
        record = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(record, tuple) or len(record) != 2:
            return
        mailbox, thread_id = record
        if mailbox == "filed-record":
            records = self._filed_records
            if not isinstance(thread_id, int) or not 0 <= thread_id < len(records):
                return
            entry = records[thread_id]
            original = entry.get("original_kind")
            draft_id = entry.get("draft_id")
            if original not in ("sent", "drafts") or not isinstance(draft_id, str):
                return
            menu = QMenu(self)
            open_action = menu.addAction("Open saved message")
            open_action.triggered.connect(
                lambda _checked=False: self.filedRecordOpenRequested.emit(draft_id)
            )
            menu.addSeparator()
            if self._folder != original:
                restore = menu.addAction("Restore to " + original.title())
                restore.triggered.connect(
                    lambda _checked=False:
                    self.filedRecordMoveRequested.emit(draft_id, self._folder, original)
                )
            if self._folder != "trash":
                trash = menu.addAction("Move to Trash")
                trash.triggered.connect(
                    lambda _checked=False:
                    self.filedRecordMoveRequested.emit(draft_id, self._folder, "trash")
                )
            if self._folder not in ("archive", "trash"):
                archive = menu.addAction("Archive")
                archive.triggered.connect(
                    lambda _checked=False:
                    self.filedRecordMoveRequested.emit(draft_id, self._folder, "archive")
                )
            move = menu.addMenu("Move to folder")
            for target in ("archive", "spam", "trash"):
                if target == self._folder:
                    continue
                action = move.addAction(target.title())
                action.triggered.connect(
                    lambda _checked=False, destination=target:
                    self.filedRecordMoveRequested.emit(draft_id, self._folder, destination)
                )
            if self._folder == "trash":
                menu.addSeparator()
                clear = menu.addAction("Empty Trash…")
                clear.triggered.connect(self.localTrashClearRequested.emit)
            menu.exec(self.thread_list.mapToGlobal(pos))
            return
        if mailbox in ("local-sent", "local-drafts"):
            menu = QMenu(self)
            action = menu.addAction(
                "Open sent message" if mailbox == "local-sent" else "Edit draft"
            )
            action.triggered.connect(
                lambda _checked=False: self.localRecordOpenRequested.emit(
                    mailbox.removeprefix("local-"), thread_id
                )
            )
            if mailbox == "local-sent":
                entry = self.items[thread_id] if 0 <= thread_id < len(self.items) else {}
                linked_id = entry.get("company_id")
                if isinstance(linked_id, str) and _MAIL_UUID.fullmatch(linked_id):
                    linked = menu.addAction(
                        "Open CRM: " + str(entry.get("company_name") or "Linked company")[:50]
                    )
                    linked.triggered.connect(
                        lambda _checked=False, cid=linked_id,
                               draft=entry.get("draft_id"):
                        self.linkedCompanyOpenRequested.emit(
                            cid, "drafts",
                            draft if isinstance(draft, str)
                            and _MAIL_UUID.fullmatch(draft) else ""
                        )
                    )
                elif linked_id:
                    unavailable = menu.addAction("CRM link unavailable")
                    unavailable.setEnabled(False)
                elif entry.get("draft_id"):
                    link = menu.addAction("Link to CRM…")
                    link.triggered.connect(
                        lambda _checked=False: self.localRecordLinkRequested.emit(thread_id)
                    )
                else:
                    unavailable = menu.addAction("CRM link unavailable")
                    unavailable.setEnabled(False)
            menu.addSeparator()
            trash = menu.addAction("Move to Trash")
            trash.triggered.connect(
                lambda _checked=False: self.localRecordMoveRequested.emit(
                    mailbox.removeprefix("local-"), thread_id, "trash"
                )
            )
            archive = menu.addAction("Archive")
            archive.triggered.connect(
                lambda _checked=False: self.localRecordMoveRequested.emit(
                    mailbox.removeprefix("local-"), thread_id, "archive"
                )
            )
            move = menu.addMenu("Move to folder")
            for target in ("archive", "spam", "trash"):
                action = move.addAction(target.title())
                action.triggered.connect(
                    lambda _checked=False, destination=target:
                    self.localRecordMoveRequested.emit(
                        mailbox.removeprefix("local-"), thread_id, destination
                    )
                )
            menu.exec(self.thread_list.mapToGlobal(pos))
            return
        if mailbox not in self._mailboxes:
            return
        menu = QMenu(self)
        open_action = menu.addAction("Open message")
        open_action.triggered.connect(
            lambda _checked=False:
            self.threadOpenRequested.emit(mailbox, thread_id)
        )
        if self._folder == "inbox":
            reply_action = menu.addAction("Reply")
            reply_action.triggered.connect(
                lambda _checked=False:
                self.replyRequested.emit(mailbox, thread_id)
            )
        menu.addSeparator()
        entry_index = item.data(Qt.ItemDataRole.UserRole + 2)
        if not isinstance(entry_index, int):
            entry_index = self.thread_list.row(item)
        entry = self.items[entry_index] if 0 <= entry_index < len(self.items) else {}
        # Copy only the exact selected conversation, never a stale row.
        if (isinstance(entry, dict) and str(entry.get("id") or "") == thread_id
                and entry.get("mailbox", mailbox) == mailbox):
            for title, value in (("Copy subject", entry.get("subject")),
                                 ("Copy sender address", self._filing_address(
                                     str(entry.get("sender") or "")))):
                if isinstance(value, str) and value.strip():
                    action = menu.addAction(title)
                    action.triggered.connect(
                        lambda _checked=False, text=value:
                        QGuiApplication.clipboard().setText(text))
            menu.addSeparator()
        if self._folder == "inbox" and self.reply_editor.isHidden():
            deferred = self._deferred_entries().get(self._deferred_key(mailbox, thread_id))
            if deferred == "ignored" or (type(deferred) is int and deferred > QDateTime.currentMSecsSinceEpoch()):
                menu.addAction("Restore conversation to view", lambda: self._set_deferred(mailbox, thread_id, None))
            else:
                menu.addAction("Snooze locally…", lambda: self._snooze_conversation(mailbox, thread_id))
                menu.addAction("Ignore locally", lambda: self._set_deferred(mailbox, thread_id, "ignored"))
        flagged = bool(isinstance(entry, dict) and entry.get("flagged") is True)
        unread = bool(isinstance(entry, dict) and entry.get("unread") is True)
        if self._folder == "inbox" and isinstance(entry, dict):
            subject = str(entry.get("subject") or "")[:80]
            sender = str(entry.get("sender") or "")
            menu.addAction("Create rule…", lambda: self._manage_rules(mailbox, subject, sender))
            if self._filing_address(sender):
                menu.addAction("Keep sender in Inbox…",
                               lambda: self._manage_keep_senders(mailbox, sender))
        read_action = menu.addAction("Mark as read" if unread else "Mark as unread")
        read_action.triggered.connect(
            lambda _checked=False: self.localReadRequested.emit(
                mailbox, thread_id, not unread))
        menu.addSeparator()
        action = menu.addAction("Remove follow-up flag" if flagged else "Flag for follow-up")
        action.triggered.connect(
            lambda _checked=False: self.localFlagRequested.emit(
                mailbox, thread_id, not flagged))
        menu.addSeparator()
        if self._folder in ("trash", "archive", "spam", "sent"):
            restore = menu.addAction("Restore to Inbox")
            restore.triggered.connect(
                lambda _checked=False:
                self.localMoveRequested.emit(mailbox, thread_id, "inbox")
            )
        if self._folder == "trash":
            clear = menu.addAction("Empty Trash…")
            clear.triggered.connect(self.localTrashClearRequested.emit)
        else:
            trash = menu.addAction("Move to Trash")
            trash.triggered.connect(
                lambda _checked=False:
                self.localMoveRequested.emit(mailbox, thread_id, "trash")
            )
            if self._folder != "archive":
                archive = menu.addAction("Archive")
                archive.triggered.connect(
                    lambda _checked=False:
                    self.localMoveRequested.emit(mailbox, thread_id, "archive")
                )
        move = menu.addMenu("Move to folder")
        actual_folder = (
            entry.get("folder_key") if isinstance(entry, dict) else None
        ) or self._folder
        for folder in self.local_folders:
            key = folder.get("key")
            if key in ("drafts", actual_folder, "hidden") or (key == "sent" and actual_folder != "inbox"):
                continue
            action = move.addAction(folder.get("name") or key)
            action.triggered.connect(
                lambda _checked=False, destination=key:
                self.localMoveRequested.emit(mailbox, thread_id, destination)
            )
        self._category_menu(menu.addMenu("Categories"), (mailbox, thread_id), entry)
        menu.exec(self.thread_list.mapToGlobal(pos))

    def _ribbon_categories(self):
        menu = self.categorize.menu()
        menu.clear()
        record = self._reader_record()
        if record is None or self._grouping:
            return
        ref = (self.current_thread_mailbox, self.current_thread_id)
        self._category_menu(menu, ref, record, lambda: (
            not self._grouping and self.categorize.isEnabled()
            and ref == (self.current_thread_mailbox, self.current_thread_id)
            and self._reader_record() is record))

    def _category_menu(self, labels, ref, record, valid=lambda: True):
        for entry in self.local_labels:
            ident = entry.get("id")
            action = labels.addAction(self._color_icon([self._color(ident)]), str(entry.get("name") or "Label").replace("&", "&&"))
            action.setCheckable(True)
            applied = ident in (record.get("category_ids") or [])
            action.setChecked(applied)
            action.triggered.connect(
                lambda checked=False, label=ident:
                valid() and self.localAssignLabelRequested.emit(*ref, label, checked)
            )
        labels.addSeparator()
        labels.addAction("Manage categories…", self._categories)

    def create_label_prompt(self):
        name, accepted = QInputDialog.getText(
            self, "New mail label", "Label name:")
        if accepted and name.strip():
            self.localCreateLabelRequested.emit(name.strip())

    def set_filing_mailboxes(self, keys):
        # Read-only presentation hint, not a security permission grant.
        self._filing_mailboxes = set(keys or []) & {'direction','support'}

    def set_owner_mailboxes(self, card):
        """Labels supplied by trusted Owner card; no permission derived in Qt."""
        entries = card.get("mailboxes", []) if isinstance(card, dict) else []
        validated = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            key, address = entry.get("key"), entry.get("address")
            if key not in ("direction", "support") or not isinstance(address, str):
                continue
            if len(address) > 254 or "@" not in address or "\n" in address:
                continue
            validated.append((key, address))
        if hasattr(self, "_searches") and dict(validated) != self._mailboxes:
            self._searches.clear()
        if {key for key, _ in validated} != {"direction", "support"} or len(validated) != 2:
            self._mailboxes = {}
            if hasattr(self, "step_button"):
                self._step_caption()
            self.account_picker.blockSignals(True)
            self.account_picker.clear()
            self.account_picker.blockSignals(False)
            self._clear_threads("Email accounts unavailable.")
            return
        previous = self.selected_mailbox
        self._mailboxes = dict(validated)
        if hasattr(self, "preferences"):
            self._step_caption()
            self._local_folder_rows(self.local_folders)
        self.account_picker.blockSignals(True)
        self.account_picker.clear()
        self.account_picker.addItem("All mail", "all")
        for key, address in validated:
            self.account_picker.addItem(address, key)
        idx = self.account_picker.findData(previous)
        self.account_picker.setCurrentIndex(idx if idx >= 0 else 0)
        self.account_picker.blockSignals(False)
        self._accepted_mailbox = self.selected_mailbox
        self._sync_caption()
        self._clear_threads("No messages yet.")

    def set_connection_state(self, state, explanation=None):
        """Display only. Never grants any authorization or sends mail."""
        if state not in ("disconnected", "loading", "connected", "error"):
            raise ValueError("Invalid mail connection state")
        self.hover_actions.hide()
        self.connection_state = state
        defaults = {
            "disconnected": "Email is offline. Connect the mail service to receive messages.",
            "loading": "Loading conversations…",
            "connected": "",
            "error": "Unable to load conversations. Try Refresh.",
        }
        self.connection_label.setText(str(explanation or defaults[state])[:180])
        if state in ("disconnected", "error"):
            self.set_inbox_status(self.connection_label.text())
        self.connection_label.setVisible(state != "connected")
        active = state in ("connected", "error") and bool(self._mailboxes)
        self.set_sync_enabled(active)
        self.search.setEnabled(state == "connected" and bool(self._mailboxes))
        if state in ("disconnected", "loading", "error"):
            # The previous loading pane must never remain visible on failure.
            self._clear_threads(str(explanation or defaults[state])[:180])

    def _batch_rows(self):
        for index in range(self.thread_list.count()):
            row = self.thread_list.item(index)
            ref = row.data(Qt.ItemDataRole.UserRole)
            source = row.data(Qt.ItemDataRole.UserRole + 1)
            if (not row.isHidden() and isinstance(ref, tuple) and len(ref) == 2
                    and ref[0] in self._mailboxes and isinstance(ref[1], str)
                    and isinstance(source, str) and source not in ("sent", "drafts", "hidden")):
                yield row, ref, source

    def _batch_mode(self, active):
        if active == self._grouping or self._batch_pending:
            return
        if active and (not self.reply_editor.isHidden() or not any(self._batch_rows())):
            return
        self.hover_actions.hide()
        self._grouping = active
        self.reader_stack.setVisible(active or self.reading_position.currentIndex() != 2)
        self.list_layout.setEnabled(not active)
        self.filters.setEnabled(not active)
        self.filter_button.setEnabled(not active)
        for button in self.view_toggles:
            button.setEnabled(not active)
        self.categorize.setEnabled(not active)
        self.selection_count.clear()
        if active:
            self._selected(None, self.thread_list.currentItem())
        self.thread_list.blockSignals(True)
        if not active:
            self.thread_list.clearSelection()
            self.thread_list.setCurrentRow(-1)
        for index in range(self.thread_list.count()):
            item = self.thread_list.item(index)
            ref = item.data(Qt.ItemDataRole.UserRole)
            if ref and ref[0] == "filed-record":
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable if active
                              else item.flags() | Qt.ItemFlag.ItemIsSelectable)
        self.thread_list.setDragEnabled(not active)
        self.thread_list.blockSignals(False)
        self.undo_batch.setEnabled(not active)
        for button in (self.flag_action, self.read_action, self.more_action):
            button.setEnabled(not active)
        if active:
            self.reader_stack.setCurrentWidget(self.batch_page)
            self._batch_count()
        else:
            self._reset_commands()
            self.reader_empty_text.setText("Select a conversation to read it")
            self.reader_stack.setCurrentIndex(0)

    def _batch_count(self):
        if not self._grouping:
            return
        rows = list(self._batch_rows())
        count = sum(row.isSelected() for row, _, _ in rows)
        self.selection_count.setText(f"{count} selected")
        self.batch_title.setText(f"{count} of {len(rows)} conversations selected"
                                 + (" · Select up to 50" if count > 50 else ""))
        self.filing_tools.setEnabled(0 < count <= 50)
        sources = {source for row, _, source in rows if row.isSelected()}
        self.archive_action.setEnabled(sources != {"archive"})
        self.trash_action.setEnabled(sources != {"trash"})
        self._spam_target = "inbox" if sources == {"spam"} else "spam"
        self.spam_action.setIcon(_folder_icon(self._spam_target))
        self.spam_action.setText("Not spam" if self._spam_target == "inbox" else "Spam")
        self.spam_action.setToolTip("Move selection to local " + self._spam_target.title())
        self.spam_action.setAccessibleName(self.spam_action.toolTip())

    def _select_visible(self):
        self._batch_mode(True)
        if not self._grouping:
            return
        self.thread_list.blockSignals(True)
        self.thread_list.clearSelection()
        for row, _, _ in self._batch_rows():
            row.setSelected(True)
        self.thread_list.blockSignals(False)
        self._batch_count()

    def _submit_batch(self, dest):
        if self._batch_pending or not self._grouping:
            return
        moves = [dict(mailbox=box, thread_id=thread, source=source, folder=dest)
                 for row, (box, thread), source in self._batch_rows()
                 if row.isSelected() and source != dest]
        if not moves or not dest:
            self.batch_title.setText("Choose a different folder")
            return
        if dest in ("trash", "spam"):
            answer = QMessageBox.question(self, "Confirm local move",
                f"Move {len(moves)} conversation(s) to local {dest.title()}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._send_batch(moves)

    def _undo_batch(self):
        if self._undo_moves and not self._grouping and self.reply_editor.isHidden():
            self._send_batch(self._undo_moves)

    def _send_batch(self, moves):
        if self._batch_pending or not 1 <= len(moves) <= 50:
            return
        self._batch_pending = True
        self.setEnabled(False)
        self.batchMoveRequested.emit(moves)

    def finish_batch(self, moves, result):
        self._batch_pending = False
        self.setEnabled(True)
        self._batch_mode(False)
        ok = (isinstance(result, dict) and result.get("moved") is True
              and result.get("count") == len(moves))
        undoing = moves is self._undo_moves
        self._undo_moves = result.get("undo", []) if ok and not undoing else []
        self.undo_batch.setVisible(bool(self._undo_moves))
        self.undo_batch.setEnabled(True)
        if not ok:
            return "Could not confirm the group move. Check the refreshed folders before retrying."
        return ("Restored" if undoing else "Moved") + f" {len(moves)} local conversation(s)."

    def _clear_threads(self, explanation, preserve_search=False):
        self._batch_mode(False)
        self.hide_reply_editor()
        self._reset_commands()
        self.full_text_button.hide()
        self.reader_actions.hide()
        self.find_bar.hide()
        self.find_query.clear()
        self.load_images_button.hide()
        self.body.reset_remote_images()
        self.crm_link_button.hide()
        self.ticket_link_button.hide()
        self.followup_task_button.hide()
        self.appointment_button.hide()
        self.attachment_button.hide()
        self._end_attachment()
        self.attachment_image_label.clear()
        self.attachment_image_scroll.hide()
        self.body.show()
        self._attachment_previous = None
        self._consented_cards = (None, None)
        self._expanded_quotes = set()
        self._attachment_snapshot = []
        self._linked_company_id = None
        self.crm_link_button.setEnabled(True)
        self.crm_link_button.setText("Link to CRM…")
        self._full_text_options = []
        self.current_thread_id = None
        self.current_thread_mailbox = None
        self.items = []
        self._filed_records = []
        self._has_more = False
        self._local_page = 0
        if not preserve_search:
            self._local_search_query = None
            self._set_criteria({})
            self.filter_button.setChecked(False)
            self.saved_filters.clear()
        self.thread_list.blockSignals(True)
        self.thread_list.clear()
        self.thread_list.blockSignals(False)
        if not preserve_search:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        if self.local_mode:
            self.local_earlier_button.hide()
            self.local_later_button.hide()
        self.count.setText("0 conversations")
        self.subject.setText("Select a message")
        self.delivery_badge.hide()
        self.delivery_notice.clear()
        self.provider_spam_warning.hide()
        self.meta.setText("")
        self.body.setPlainText(explanation)
        self.reader_stack.setCurrentIndex(0)
        if self.connection_state == "loading":
            self._show_empty("Checking for new mail", explanation)
        elif self.connection_state == "error":
            self._show_empty("Couldn't load mail", explanation)
        elif self.connection_state == "disconnected":
            self._show_empty("Mail unavailable", explanation)
        else:
            self._show_empty("Loading Sent…" if self.selected_folder == "sent" else "Inbox is empty",
                             "" if self.selected_folder == "sent" else explanation)

    def _account_changed(self, _index):
        if (self.selected_mailbox != self._accepted_mailbox
                and not self._confirm_inline_reply_discard()):
            index = self.account_picker.findData(self._accepted_mailbox)
            self.account_picker.blockSignals(True)
            self.account_picker.setCurrentIndex(index)
            self.account_picker.blockSignals(False)
            return
        self._accepted_mailbox = self.selected_mailbox
        self._sync_caption()
        self._clear_threads("No messages yet.")
        if self.selected_mailbox is not None:
            self.mailboxChanged.emit(self.selected_mailbox)

    def _folder_changed(self, _index):
        folder = self.selected_folder
        if folder not in ('inbox','archive','spam','trash'):
            return
        if folder != self._folder and not self._confirm_inline_reply_discard():
            old = self.folder_picker.findData(self._folder)
            self.folder_picker.blockSignals(True)
            self.folder_picker.setCurrentIndex(old)
            self.folder_picker.blockSignals(False)
            return
        self._folder = folder
        self._clear_threads('No conversations in this folder.')
        if self.selected_mailbox is not None:
            self.folderChanged.emit(folder)

    def _group_menu(self, point):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        sources = {src for row, _, src in self._batch_rows() if row.isSelected()}
        for folder in self.local_folders:
            key = folder.get("key")
            if key not in ("sent", "drafts", "hidden") and sources != {key}:
                action = menu.addAction("Move to " + (folder.get("name") or key))
                action.triggered.connect(lambda checked=False, dest=key: self._submit_batch(dest))
        menu.popup(point)

    def _thread_context_menu(self, pos):
        if self._grouping:
            self._group_menu(self.thread_list.viewport().mapToGlobal(pos))
            return
        item = self.thread_list.itemAt(pos)
        if item is None or self.connection_state != 'connected':
            return
        details = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(details, tuple) or len(details) != 2:
            return
        self.thread_list.setCurrentItem(item)
        if self.local_mode:
            self._local_context_menu(item, pos)
            return
        if details[0] not in self._filing_mailboxes:
            return
        menu = QMenu(self)
        current = self.selected_folder
        for label, target in [('Move to Inbox','inbox'), ('Archive','archive'),
                              ('Mark as Spam','spam'), ('Move to Trash','trash')]:
            if target == current:
                continue
            action = menu.addAction(label)
            action.triggered.connect(
                lambda checked=False, folder=target: self._request_thread_move(folder)
            )
        menu.exec(self.thread_list.mapToGlobal(pos))

    def _request_thread_move(self, target):
        if (self.connection_state != 'connected' or target not in
                ('inbox','archive','spam','trash') or target == self.selected_folder):
            return
        selected = self.thread_list.currentItem()
        if selected is None:
            return
        source = selected.data(Qt.ItemDataRole.UserRole)
        if (isinstance(source, tuple) and len(source) == 2
                and source[0] in self._filing_mailboxes):
            self.threadMoveRequested.emit(source[0], source[1],
                                          self.selected_folder, target)

    def _refresh(self, _checked=False, *, all_accounts=False):
        if not self.refresh_button.isEnabled():
            return
        if (self.connection_state in ("connected", "error")
                and (self.selected_mailbox in self._mailboxes
                     or self.selected_mailbox == "all")):
            # Manual Send / Receive may rebuild the message list. It must not
            # silently destroy a reply in the inline editor.
            if not self._confirm_inline_reply_discard():
                return
            self.hide_reply_editor()
            self.refreshRequested.emit("all" if all_accounts else self.selected_mailbox)

    def show_threads(self, mailbox, items, has_more=False, folder='inbox',
                     search_query=None, page=0, preserve_reader=False, after_action=False):
        """Provider-scoped, bounded plain-text thread listing."""
        if (self.connection_state != 'connected' or mailbox != self.selected_mailbox
                or folder != self.selected_folder):
            return False
        if not isinstance(items, list) or len(items) > (200 if self.local_mode else 50):
            return False
        # Automatic Inbox updates must not discard the selected conversation
        # or any unsent inline reply currently being typed by the operator.
        live = bool(preserve_reader and self.local_mode and folder == "inbox"
                    and page == 0 and self._local_page == 0
                    and not self.search.text().strip()
                    and not self._local_search_query and not self.active_criteria)
        if preserve_reader and (not live or self._grouping):
            return False
        # Keep the reader only when the same account and thread survive filing.
        # Restoring by row number could open an unrelated message and mark it read.
        if after_action and self.local_mode:
            if self._grouping or not self.reply_editor.isHidden():
                return False
            live = self._reader_selection() is not None and any(
                isinstance(row, dict) and row.get("mailbox", mailbox) == self.current_thread_mailbox
                and row.get("id") == self.current_thread_id for row in items)
        scroll = self.thread_list.verticalScrollBar().value()
        selected = self.thread_list.currentItem() if live else None
        selected_ref = (selected.data(Qt.ItemDataRole.UserRole)
                        if selected is not None else None)
        if live:
            self.thread_list.blockSignals(True)
            self.thread_list.clear()
            self.thread_list.blockSignals(False)
        else:
            self._clear_threads("No conversations in this folder.",
                                preserve_search=search_query is not None)
        self._local_search_query = (
            search_query.strip().casefold()
            if self.local_mode and isinstance(search_query, str) and search_query.strip()
            else None
        )
        self._local_page = page if isinstance(page, int) and page >= 0 else 0
        if self.local_mode:
            for button in (self.local_earlier_button, self.local_later_button):
                button.setVisible(self._local_page > 0 or bool(has_more))
            self.local_earlier_button.setEnabled(self._local_page > 0)
            self.local_later_button.setEnabled(bool(has_more))
        self.items = list(items)
        self._has_more = bool(has_more)
        self.thread_list.blockSignals(True)
        for record_index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            thread_id = str(item.get("id") or "")
            if not thread_id or len(thread_id) > 100:
                continue
            source = str(item.get("mailbox") or mailbox)
            if source not in self._mailboxes:
                continue
            subject = str(item.get("subject") or "(No subject)")[:300]
            date = _display_date(item.get("sort_at") or item.get("last_message_at"))
            unread = item.get("unread") is True
            label = ("● " if unread else "") + subject
            if self.local_mode and item.get("flagged") is True:
                label = "★ " + label
            if self.local_mode:
                full_sender = str(item.get("sender") or "").strip()
                if full_sender:
                    label = ("● " if unread else "") + _safe_sender_label(full_sender) + "\n" + subject
                if item.get("flagged") is True:
                    label = "★ " + label.removeprefix("★ ")
                tags = str(item.get("labels") or "").strip()
                if tags:
                    label += "   [" + tags[:80] + "]"
            details = [date] if date else []
            if self.local_mode and mailbox == "all":
                details.append(source.title())
            if self._local_search_query or self.active_criteria:
                details.append(str(item.get("folder_key") or folder))
            if item.get("replied") is True:
                details.append("Replied")
            if item.get("forwarded") is True:
                details.append("Forwarded")
            if details:
                label += "\n" + "  ·  ".join(details)
            entry = QListWidgetItem(label)
            self._paint_categories(entry, item)
            if self.local_mode:
                account = source.title() if mailbox == "all" else str(self._mailboxes[source])
                if self._local_search_query or self.active_criteria:
                    account += " · " + str(item.get("folder_key") or folder)
                _conversation_preview(entry, item)
                entry.setData(ConversationDelegate.role + 1, unread)
                entry.setData(ConversationDelegate.role + 2, item.get("flagged") is True)
                _conversation_fields(entry, _safe_sender_label(full_sender) or "Unknown sender",
                                     subject, date, account, tags[:80])
            entry.setData(Qt.ItemDataRole.UserRole, (source, thread_id))
            entry.setData(Qt.ItemDataRole.UserRole + 2, record_index)
            entry.setData(Qt.ItemDataRole.UserRole + 1,
                          item.get("folder_key") or folder)
            full_sender = str(item.get("sender") or "") if self.local_mode else ""
            entry.setToolTip((str(self._mailboxes.get(source) or source) + "\n" if mailbox == "all" else "")
                             + (full_sender + "\n" if full_sender else "")
                             + subject + ("\n" + date if date else ""))
            if unread:
                font = QFont(entry.font())
                font.setBold(True)
                entry.setFont(font)
            entry.setData(_MAIL_TIME, self._mail_time({"sort_at": item.get("sort_at"),
                                                        "last_message_at": item.get("last_message_at")})[0])
            self.thread_list.addItem(entry)
        if live and selected_ref:
            for i in range(self.thread_list.count()):
                row = self.thread_list.item(i)
                if row.data(Qt.ItemDataRole.UserRole) == selected_ref:
                    self.thread_list.setCurrentItem(row)
                    break
        self.thread_list.blockSignals(False)
        if live:
            if self._reader_selection() is None:
                self._reset_commands()
            else:
                self._update_reader_state()
        count = self.thread_list.count()
        self.count.setText(
            "{} conversation(s){}.".format(count, " · More available" if has_more else "")
        )
        self._filter(self.search.text())
        if live and after_action:
            self.thread_list.doItemsLayout()
            self.thread_list.verticalScrollBar().setValue(scroll)
        return True

    @staticmethod
    def _mail_time(record):
        # A reply may have been accepted before the next thread sync.
        for key in ("recorded_at", "completed_at", "sort_at", "last_message_at",
                    "updated_at", "created_at"):
            value = record.get(key)
            if isinstance(value, str) and value:
                try:
                    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp(), value
                except (ValueError, OverflowError, OSError):
                    continue
        return None, ""

    def _sent_reply_line(self, item, index):
        # Keep native thread navigation, but show the latest actual outbound
        # recipient, timestamp and independent delivery result.
        record = self.items[index]
        recipient = str(record.get("recipient_email") or "Recipient not set")[:120]
        subject = str(record.get("subject") or "(No subject)")[:300]
        date = _display_date(self._mail_time(record)[1])
        state, ink, _ = self._sent_status(record)
        detail = state + " · Reply"
        item.setText(recipient + "\n" + subject + "\n" + detail + (" · " + date if date else ""))
        item.setToolTip(item.text())
        _conversation_fields(item, recipient, subject, date, detail)
        _conversation_preview(item, record)
        item.setData(ConversationDelegate.role + 3, ink)
        item.setData(Qt.ItemDataRole.UserRole + 3, index)

    def show_local_records(self, kind, records, more=False, conversations=None):
        """Show Sent and Drafts in the same three-pane workspace as Inbox."""
        if not self.local_mode or kind not in ("sent", "drafts") or self._folder != kind:
            return False
        if not isinstance(records, list):
            return False
        self._clear_threads(
            "No messages in this folder.",
            preserve_search=bool(self.search.text().strip()))
        self.items = list(records[:200])
        self._has_more = bool(more or len(records) > 200)
        self.thread_list.blockSignals(True)
        # Suppress a submission only if its exact replacement conversation
        # is actually present in this folder and mailbox projection.
        visible_threads = set()
        replies = {}
        pending = []
        if kind == "sent" and isinstance(conversations, list):
            for record in conversations[:200]:
                if not isinstance(record, dict):
                    continue
                account, thread = record.get("mailbox"), record.get("id")
                if (account in self._mailboxes and isinstance(thread, str)
                        and _MAIL_UUID.fullmatch(thread)
                        and self.selected_mailbox in ("all", account)):
                    visible_threads.add((account, thread))
        for index, record in enumerate(self.items):
            if not isinstance(record, dict):
                continue
            if kind == "sent":
                key = (record.get("mailbox_key"), record.get("reply_thread_id"))
                stamp, iso = self._mail_time(record)
                if key in visible_threads:
                    # History arrives newest first. Retain that order on ties.
                    previous = replies.get(key)
                    if previous is None or (stamp is not None and
                            (previous[0] is None or stamp > previous[0])):
                        replies[key] = (stamp, index)
                    continue
            account = record.get("mailbox_key")
            # Do not attribute a draft with missing account metadata to an account.
            if self.selected_mailbox != "all" and account != self.selected_mailbox:
                continue
            subject = str(record.get("subject") or "(No subject)")[:300]
            recipient = str(record.get("recipient_email") or "Recipient not set")[:120]
            date = _display_date(iso if kind == "sent" else
                                 record.get("updated_at") or record.get("created_at") or
                                 record.get("recorded_at") or record.get("completed_at"))
            state = (str(record.get("mail_state") or "draft").replace("_", " ")
                     if kind == "drafts" else
                     self._sent_status(record)[0])
            label = recipient + "\n" + subject + "\n" + state
            if date:
                label += " · " + date
            item = QListWidgetItem(label)
            _conversation_preview(item, record)
            _conversation_fields(item, recipient, subject, date, state)
            if kind == "sent":
                item.setData(ConversationDelegate.role + 3, self._sent_status(record)[1])
            item.setData(Qt.ItemDataRole.UserRole, ("local-" + kind, index))
            item.setToolTip(subject)
            if kind == "sent":
                pending.append((stamp, item))
            else:
                item.setData(_MAIL_TIME, self._mail_time(record)[0])
                self.thread_list.addItem(item)
        if kind == "sent" and isinstance(conversations, list):
            for record in conversations[:200]:
                if not isinstance(record, dict):
                    continue
                account, thread = record.get("mailbox"), record.get("id")
                if account not in self._mailboxes or not isinstance(thread, str) or not _MAIL_UUID.fullmatch(thread):
                    continue
                if self.selected_mailbox != "all" and account != self.selected_mailbox:
                    continue
                index = len(self.items)
                self.items.append(record)
                subject = str(record.get("subject") or "(No subject)")[:300]
                sender = _safe_sender_label(str(record.get("sender") or ""))
                stamp, iso = self._mail_time(record)
                date = _display_date(iso)
                label = (sender + "\n" if sender else "") + subject + "\nAwaiting reply"
                if date:
                    label += " · " + date
                item = QListWidgetItem(label)
                _conversation_preview(item, record)
                _conversation_fields(item, sender or "Unknown sender", subject, date, "Awaiting reply")
                item.setData(Qt.ItemDataRole.UserRole, (account, thread))
                item.setData(Qt.ItemDataRole.UserRole + 1, "sent")
                item.setData(Qt.ItemDataRole.UserRole + 2, index)
                item.setToolTip(subject)
                linked = replies.get((account, thread))
                if linked is not None:
                    reply_time, submission = linked
                    if reply_time is not None:
                        stamp = reply_time
                    self._sent_reply_line(item, submission)
                pending.append((stamp, item))
        # Sort display rows only. The original history indices are used by
        # delivery callbacks, CRM linking and the saved-message reader.
        direction = 1 if self.mail_sort.currentData() == "oldest" else -1
        pending.sort(key=lambda pair: (pair[0] is None, direction * (pair[0] or 0)))
        for timestamp, item in pending:
            item.setData(_MAIL_TIME, timestamp)
            self.thread_list.addItem(item)
        self.thread_list.blockSignals(False)
        self.count.setText("{} conversation(s) / sent records".format(self.thread_list.count()))
        self._filter(self.search.text())
        return True

    def append_filed_records(self, folder, records):
        """Show locally filed Sent/Drafts alongside cached conversations."""
        if not self.local_mode or folder != self._folder or folder not in (
                "archive", "spam", "trash"):
            return False
        if not isinstance(records, list):
            return False
        self._filed_records = list(records[:100])
        self.thread_list.blockSignals(True)
        for index, record in enumerate(self._filed_records):
            if not isinstance(record, dict):
                continue
            if (self.selected_mailbox != "all"
                    and record.get("mailbox_key") != self.selected_mailbox):
                continue
            label = "{} · {}\n{}\n{}".format(
                (record.get("original_kind") or "Saved").title(),
                str(record.get("recipient_email") or "Recipient not set")[:100],
                str(record.get("subject") or "(No subject)")[:300],
                "Locally filed record — provider unchanged"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, ("filed-record", index))
            item.setToolTip("Right-click to move or restore this saved record")
            item.setData(_MAIL_TIME, self._mail_time(record)[0])
            if self._grouping:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.thread_list.addItem(item)
        self.thread_list.blockSignals(False)
        if self.by_date.isChecked() and not self._grouping:
            self._filter(self.search.text())
        else:
            self.count.setText("{} conversation(s) / filed record(s)".format(
                self.thread_list.count()))
        return True

    @staticmethod
    def _sent_status(record):
        event = record.get("_delivery_event")
        if event == "delivered":
            return "✓ Delivered", "#146846", "#dff5ea"
        if event in ("failed", "bounced", "suppressed", "complained"):
            return "× " + event.capitalize(), "#a42636", "#fce5e8"
        if event in ("canceled", "cancelled"):
            return "Cancelled", "#496479", "#edf3f7"
        if event in ("delivery_delayed", "scheduled"):
            return ("Delivery delayed" if event == "delivery_delayed" else "Scheduled"), "#86530b", "#fff1d6"
        if record.get("outcome") != "accepted":
            return "Submission uncertain", "#86530b", "#fff1d6"
        if record.get("_verification_unavailable"):
            return "Delivery unverified", "#86530b", "#fff1d6"
        return "Submitted to Resend", "#496479", "#edf3f7"

    def _show_delivery(self, record):
        label, ink, bg = self._sent_status(record)
        self.delivery_badge.setText(label)
        self.delivery_notice.present(record)
        self.delivery_badge.setToolTip(self.delivery_notice.note.text() or (
            "Delivery confirmed by Resend" if record.get("_delivery_event") == "delivered"
            else "Delivery not confirmed. Check the status before resending."))
        self.delivery_badge.setStyleSheet(
            f"color:{ink}; background:{bg}; padding:4px 8px; border-radius:5px; font-weight:600;")
        self.delivery_badge.show()

    def update_local_sent_delivery(self, index, status):
        """Expose verified provider state in the same Sent message list."""
        if not self.local_mode or self._folder != "sent":
            return False
        if not 0 <= index < len(self.items):
            return False
        record = self.items[index]
        if not isinstance(record, dict):
            return False
        for row in range(self.thread_list.count()):
            item = self.thread_list.item(row)
            if (item.data(Qt.ItemDataRole.UserRole + 3) == index
                    and item.data(Qt.ItemDataRole.UserRole) ==
                    (record.get("mailbox_key"), record.get("reply_thread_id"))):
                self._sent_reply_line(item, index)
                if self.thread_list.currentItem() is item and not self.delivery_badge.isHidden():
                    self._show_delivery(record)
                return True
            if item.data(Qt.ItemDataRole.UserRole) != ("local-sent", index):
                continue
            if self.thread_list.currentItem() is item:
                self._show_saved_task_action()
                if record.get("_delivery_event") in ("failed", "bounced", "complained", "suppressed", "scheduled", "canceled", "cancelled"):
                    self.respond_tools.setEnabled(False)
            recipient = str(record.get("recipient_email") or "Recipient not set")[:120]
            subject = str(record.get("subject") or "(No subject)")[:300]
            date = _display_date(self._mail_time(record)[1])
            detail, ink, _ = self._sent_status(record)
            _conversation_fields(item, recipient, subject, date, detail)
            item.setData(ConversationDelegate.role + 3, ink)
            if self.thread_list.currentItem() is item and not self.delivery_badge.isHidden():
                self._show_delivery(record)
            item.setText(recipient + "\n" + subject + "\n"
                         + str(status)[:100] + (" · " + date if date else ""))
            return True
        return False

    def show_local_sent_conversation(
            self, index, mailbox, thread_id, messages):
        """Complete Sent conversation without changing the selected folder."""
        selected = self.thread_list.currentItem()
        if (not self.local_mode or self.selected_folder != "sent"
                or selected is None
                or selected.data(Qt.ItemDataRole.UserRole) != ("local-sent", index)
                or mailbox not in self._mailboxes
                or not isinstance(thread_id, str) or len(thread_id) != 36
                or not isinstance(messages, list) or len(messages) < 2):
            return False

        self.current_thread_mailbox = mailbox
        self.current_thread_id = thread_id
        self.provider_spam_warning.hide()
        self._consented_cards = (None, None)
        self._expanded_quotes = set()
        self._attachment_snapshot = messages[:50]
        self._attachment_previous = None
        self._end_attachment()
        self.attachment_image_label.clear()
        self.attachment_image_scroll.hide()
        self.body.show()
        self.body.reset_remote_images()
        self.body.setHtml(format_mail_message_cards(messages, thread_subject=self.subject.text(),
                                           expanded_quotes=self._expanded_quotes))
        self._show_delivery(self.items[index])
        self.meta.setText(
            "{} messages · Sent + Inbox · Verified conversation".format(
                len(messages[:50]))
        )
        self.reader_stack.setCurrentIndex(1)
        return True

    def show_local_record_preview(self, kind, index, body, metadata, draft=None):
        """Start with inert text. Restore only local styles matching this saved revision."""
        selected = self.thread_list.currentItem()
        if (selected is None or selected.data(Qt.ItemDataRole.UserRole)
                != ("local-" + kind, index) or kind != self._folder):
            return False
        text = str(body or "")[:20000]
        self.body.reset_remote_images()
        self.body.setPlainText(text.replace("\ufffc", "[Image]"))
        if draft and draft.get("revision") and draft.get("id"):
            editor = MailComposer()
            editor.setPlainText(text)
            editor.restore(draft)
            if editor.complete() and editor.runs() and editor.toPlainText() == text:
                for name, content in editor.pictures.items():
                    image = QImage.fromData(QByteArray.fromBase64(content.encode("ascii")), "PNG")
                    self.body.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), image)
                editor.selectAll()
                cursor = self.body.textCursor()
                cursor.select(cursor.SelectionType.Document)
                cursor.insertFragment(editor.textCursor().selection())
                cursor.movePosition(cursor.MoveOperation.Start)
                self.body.setTextCursor(cursor)
            editor.bar.deleteLater()
            editor.deleteLater()
        self.meta.setText(str(metadata or "")[:500])
        self.reader_stack.setCurrentIndex(1)
        # For an outbound message, continuing the relationship is a new
        # human-approved follow-up, not a reply to a received email.
        record = self.items[index] if 0 <= index < len(self.items) else {}
        follow_up_ready = (
            kind == "sent" and isinstance(record, dict)
            and record.get("outcome") == "accepted"
            and record.get("_delivery_event") not in ("failed", "bounced", "complained", "suppressed", "scheduled", "canceled", "cancelled")
            and bool(record.get("draft_id"))
            and bool(record.get("recipient_email"))
            and record.get("mailbox_key") in self._mailboxes
        )
        self.reply_button.setText("Follow up")
        self.reply_button.setToolTip("Write a new follow-up to this recipient")
        self.respond_tools.setEnabled(follow_up_ready)
        self.reply_all_button.setVisible(False)
        self.forward_button.setVisible(False)
        if kind == "sent":
            self._show_delivery(record)
            self._show_sent_company_link(index)
        return True

    def _expand_reader(self):
        if self.expand_action.isChecked() and self._reader_selection() is not None:
            self._split_sizes = self.splitter.sizes()
            self.reader_stack.show()
            self.folder_pane.hide()
            self.list_pane.hide()
            self.expand_action.setText("Back to list")
            self.body.setFocus()
        else:
            self._restore_panes()

    def _restore_panes(self):
        if not hasattr(self, "_split_sizes"):
            return
        self.folder_pane.setVisible(self.show_folders.isChecked())
        self.list_pane.show()
        self.reader_stack.setVisible(self.reading_position.currentIndex() != 2 or self._grouping)
        self.splitter.setSizes(self._split_sizes)
        del self._split_sizes
        self.expand_action.setChecked(False)
        self.expand_action.setText("Expand")

    def _reset_commands(self):
        self._restore_panes()
        if hasattr(self, "quick_move"):
            self.quick_move.setEnabled(False)
        self.respond_tools.setEnabled(False)
        self.filing_tools.setEnabled(False)
        self.reply_button.setText("Reply")
        self.reply_button.setToolTip("Reply to this message (Ctrl+R)")
        self.reply_all_button.show()
        self.forward_button.show()
        self.flag_action.setText("☆")
        self.read_action.setText("Mark unread")
        self.archive_action.setEnabled(True)
        self.trash_action.setEnabled(True)
        self.archive_action.show()
        self.trash_action.show()
        self._spam_target = "spam"
        self.spam_action.setIcon(_folder_icon("spam"))
        self.read_action.setIcon(_folder_icon("unread"))
        self.spam_action.setText("Spam")

    def _mail_shortcut(self, target):
        if not target.isEnabled() or target.isHidden():
            return
        if not target.isVisible() and target not in (self.reply_button, self.reply_all_button):
            return
        if target is self.search:
            self.search.setFocus()
            self.search.selectAll()
        else:
            target.click()

    def _change_search_scope(self, _index):
        if self.local_mode and self.search.text().strip() and self.reply_editor.isHidden():
            self._search_saved_mail()

    def _clear_saved_search(self, value):
        if self.local_mode and not value and self._local_search_query and self.reply_editor.isHidden():
            self.localSearchRequested.emit("")

    def _change_quick_filter(self, _index):
        if self.local_mode and self.connection_state == "connected":
            self.localPageRequested.emit(0)

    def _search_saved_mail(self):
        if self.filter_button.isChecked():
            self._apply_filters()
            return
        if self.local_mode and self.connection_state == "connected":
            # Executing a server search reloads the current thread list; a
            # typed inline reply is still UNSAVED until its submission.
            if not self._confirm_inline_reply_discard():
                return
            self.hide_reply_editor()
            self.localSearchRequested.emit(self.search.text().strip())

    def _change_sections(self, active):
        self._folded_dates.clear()
        self.expand_dates.setEnabled(active)
        if self.thread_list.count():
            self._filter(self.search.text())

    def _expand_dates(self):
        self._folded_dates.clear()
        if self.thread_list.count():
            self._filter(self.search.text())

    def _toggle_section(self, name):
        if not self.by_date.isChecked() or self._grouping or self._batch_pending:
            return
        today = datetime.now().date()
        key = (self.selected_mailbox, self.selected_folder, today, bool(self.search.text().strip()), name)
        row = self.thread_list.currentItem()
        if key in self._folded_dates:
            self._folded_dates.remove(key)
        else:
            if row is not None and _date_section(row.data(_MAIL_TIME), today) == name:
                if not self.reply_editor.isHidden():
                    self.focus_reply()
                    return
                self.thread_list.setCurrentRow(-1)
            self._folded_dates.add(key)
        self._filter(self.search.text())

    def _date_layout(self, query):
        """Change the visual order only. Never re-index records or open a reader."""
        listing = self.thread_list
        current = listing.currentItem()
        scroll = listing.verticalScrollBar().value()
        today = datetime.now().date()
        if self._section_day != today:
            self._folded_dates.clear()
            self._section_day = today
        scope = (self.selected_mailbox, self.selected_folder, today, bool(query))
        server_match = self.local_mode and self._local_search_query and query == self._local_search_query
        explicit = self.local_mode and self.search_scope.currentData() != "all"
        grouped = self.by_date.isChecked()
        with QSignalBlocker(listing):
            rows = []
            headers = []
            for i in range(listing.count()):
                item = listing.item(i)
                if item.data(_SECTION):
                    headers.append(i)
                    continue
                rows.append(item)
            # A straight list needs no model changes during ordinary searches.
            rebuild = grouped or bool(headers) or bool(rows and rows[0].data(_LIST_ORDER) is not None)
            if rebuild:
                for i in reversed(headers):
                    listing.takeItem(i)
                for i in range(len(rows) - 1, -1, -1):
                    row = listing.takeItem(i)
                    if row.data(_LIST_ORDER) is None:
                        row.setData(_LIST_ORDER, i)
                rows.sort(key=lambda row: row.data(_LIST_ORDER))
                if not grouped:
                    for row in rows:
                        row.setData(_LIST_ORDER, None)
            groups = {}
            visible = 0
            if grouped:
                direction = 1 if self.mail_sort.currentData() == "oldest" else -1
                def order(row):
                    stamp = row.data(_MAIL_TIME)
                    return stamp is None, direction * (stamp or 0)
                rows.sort(key=order)
            deferred = self._deferred_entries() if self.local_mode and self._folder == "inbox" else {}
            now = QDateTime.currentMSecsSinceEpoch()
            for item in rows:
                match = bool(server_match or explicit or query in item.text().casefold())
                ref = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(ref, tuple) and len(ref) == 2 and ref[0] in self._mailboxes:
                    state = deferred.get(self._deferred_key(*ref))
                    hidden = state == "ignored" or (type(state) is int and state > now)
                    if hidden and not self.show_deferred.isChecked() and not (
                            item is current and not self.reply_editor.isHidden()):
                        match = False
                name = _date_section(item.data(_MAIL_TIME), today) if grouped else None
                groups.setdefault(name, []).append((item, match))
                visible += match
            for name, members in groups.items():
                count = sum(match for _, match in members)
                folded = (*scope, name) in self._folded_dates
                if folded and current is not None and not self.reply_editor.isHidden() and any(
                        item is current for item, _ in members):
                    self._folded_dates.discard((*scope, name))
                    folded = False
                if name and count:
                    title = ("▸  " if folded else "▾  ") + name
                    header = QListWidgetItem(f"{title}\t{count}")
                    header.setData(_SECTION, name)
                    header.setFlags(Qt.ItemFlag.NoItemFlags)
                    header.setToolTip("Expand date group" if folded else "Collapse date group")
                    listing.addItem(header)
                for item, match in members:
                    if rebuild:
                        listing.addItem(item)
                    item.setHidden(not match or folded)
            if rebuild and current is not None:
                listing.setCurrentItem(current)
            if rebuild:
                listing.doItemsLayout()
                listing.verticalScrollBar().setValue(scroll)
        return visible, len(rows)

    def _filter(self, value):
        self.hover_actions.hide()
        query = value.strip().casefold()
        visible, total = self._date_layout(query)
        summary = (
            "{} of {} conversations".format(visible, total)
            if query or visible != total else "{} conversation(s)".format(total)
        )
        self.count.setText(
            summary + (" · more available" if self._has_more else "")
        )
        if self._grouping:
            self._batch_mode(False)
        selected = self.thread_list.currentItem()
        if selected is not None and selected.isHidden() and self.reply_editor.isHidden():
            self.thread_list.setCurrentRow(-1)
        if self.connection_state != "connected" or not self.reply_editor.isHidden():
            return
        if total == 0 and self.local_mode and (self.quick_filter.currentIndex() or query or self.active_criteria):
            self._show_empty("No matching conversations", "Clear the filter or change the search.")
        elif total == 0:
            title = {'inbox':'Inbox is empty', 'archive':'Archive is empty',
                     'spam':'No spam', 'trash':'Trash is empty',
                     'sent':'No sent mail', 'drafts':'No drafts'}.get(
                         self.selected_folder, 'Folder is empty'
                     )
            self._show_empty("No saved conversations in Inbox" if self.selected_folder == "inbox" else title,
                self.inbox_status if self.selected_folder == "inbox"
                else "No conversations in this local folder.")
        elif visible == 0:
            self._show_empty("No matching conversations",
                "Try a different search term.")
        else:
            if self.thread_list.currentItem() is None:
                self.reader_empty_text.setText(
                    "Select a conversation to read it")
                self.reader_stack.setCurrentIndex(0)
            self.mail_stack.setCurrentIndex(1)

    def _selected(self, current, _previous):
        if current is not None and self._grouping:
            return
        if (current is not _previous and
                not self._confirm_inline_reply_discard()):
            # Qt reports selection AFTER moving to the new item. Restore the
            # previous reader without emitting a second selection event.
            self.thread_list.blockSignals(True)
            if _previous is not None:
                self.thread_list.setCurrentItem(_previous)
            else:
                self.thread_list.setCurrentRow(-1)
            self.thread_list.blockSignals(False)
            return
        self.hide_reply_editor()
        self._reset_commands()
        self.full_text_button.hide()
        self.reader_actions.hide()
        self.find_bar.hide()
        self.find_query.clear()
        self.load_images_button.hide()
        self.body.reset_remote_images()
        self.crm_link_button.hide()
        self.ticket_link_button.hide()
        self.followup_task_button.hide()
        self.appointment_button.hide()
        self.attachment_button.hide()
        self._end_attachment()
        self.attachment_image_label.clear()
        self.attachment_image_scroll.hide()
        self.body.show()
        self._attachment_previous = None
        self._consented_cards = (None, None)
        self._expanded_quotes = set()
        self._attachment_snapshot = []
        self._linked_company_id = None
        self.crm_link_button.setEnabled(True)
        self.crm_link_button.setText("Link to CRM…")
        self._full_text_options = []
        self.current_thread_id = None
        self.current_thread_mailbox = None
        self.subject.setText("Select a message")
        self.body.clear()
        self.delivery_badge.hide()
        self.delivery_notice.clear()
        self.provider_spam_warning.hide()
        self.meta.setText("")
        self.reader_stack.setCurrentIndex(0)
        if not current or self.connection_state != "connected" or not self._mailboxes:
            return
        reference = current.data(Qt.ItemDataRole.UserRole)
        if not isinstance(reference, tuple) or len(reference) != 2:
            return
        source, thread_id = reference
        if self.local_mode and source in ("local-sent", "local-drafts"):
            kind = source.removeprefix("local-")
            if not isinstance(thread_id, int) or not 0 <= thread_id < len(self.items):
                return
            record = self.items[thread_id]
            self.subject.setText(str(record.get("subject") or "(No subject)")[:300])
            self.meta.setText("Loading saved message…")
            self.body.setPlainText("Loading saved message…")
            self.reader_stack.setCurrentIndex(1)
            if kind == "sent":
                self._show_sent_company_link(thread_id)
            self._show_saved_task_action()
            self.localRecordRequested.emit(kind, thread_id)
            return
        if self.local_mode and source == "filed-record":
            if not isinstance(thread_id, int) or not 0 <= thread_id < len(self._filed_records):
                return
            record = self._filed_records[thread_id]
            self.subject.setText(str(record.get("subject") or "(No subject)")[:300])
            self.meta.setText("Locally filed " + str(record.get("original_kind") or "email"))
            self.body.setPlainText(
                "Open this saved message by double-clicking or right-clicking. "
                "Moving it never changes provider delivery or CRM audit records."
            )
            self.reader_stack.setCurrentIndex(1)
            self._show_saved_task_action()
            return
        if source not in self._mailboxes:
            return
        self.current_thread_mailbox = source
        self.current_thread_id = thread_id
        row = current.data(Qt.ItemDataRole.UserRole + 2)
        if not isinstance(row, int):
            row = self.thread_list.row(current)
        record = self.items[row] if 0 <= row < len(self.items) else {}
        self.subject.setText(
            str(record.get("subject") or "(No subject)")[:300]
            if isinstance(record, dict)
            else current.text().split("\n", 1)[0].removeprefix("● ")
        )
        self.body.setPlainText("Loading conversation…")
        self.reader_stack.setCurrentIndex(1)
        self.threadRequested.emit(source, thread_id)

    def _step_conversation(self, direction, unread_only=False):
        if (direction not in (-1, 1) or self._grouping
                or self.connection_state != "connected"
                or not self.reply_editor.isHidden()):
            return
        current = self.thread_list.currentItem()
        if current is None:
            return
        index = self.thread_list.row(current) + direction
        while 0 <= index < self.thread_list.count():
            candidate = self.thread_list.item(index)
            ref = candidate.data(Qt.ItemDataRole.UserRole)
            if (not candidate.isHidden()
                    and candidate.flags() & Qt.ItemFlag.ItemIsSelectable
                    and isinstance(ref, tuple) and len(ref) == 2
                    and (ref[0] in self._mailboxes
                         or ref[0] in ("local-sent", "local-drafts", "filed-record"))):
                if unread_only:
                    row = candidate.data(Qt.ItemDataRole.UserRole + 2)
                    record = self.items[row] if isinstance(row, int) and 0 <= row < len(self.items) else None
                    if (not isinstance(record, dict) or ref[0] not in self._mailboxes
                            or str(record.get("id") or "") != ref[1]
                            or record.get("mailbox", ref[0]) != ref[0]
                            or record.get("unread") is not True):
                        index += direction
                        continue
                self.thread_list.setCurrentItem(candidate)
                self.thread_list.scrollToItem(candidate)
                return
            index += direction
        if unread_only:
            QMessageBox.information(self, "Next unread", "No further unread conversation in the current view.")

    def _open_current_thread(self, current):
        if self._grouping:
            return
        if not current or self.connection_state != "connected":
            return
        reference = current.data(Qt.ItemDataRole.UserRole)
        if not isinstance(reference, tuple) or len(reference) != 2:
            return
        source, thread_id = reference
        if self.local_mode and source in ("local-sent", "local-drafts"):
            if isinstance(thread_id, int):
                self.localRecordOpenRequested.emit(source.removeprefix("local-"), thread_id)
        elif self.local_mode and source == "filed-record":
            if isinstance(thread_id, int) and 0 <= thread_id < len(self._filed_records):
                draft_id = self._filed_records[thread_id].get("draft_id")
                if isinstance(draft_id, str):
                    self.filedRecordOpenRequested.emit(draft_id)
        elif source in self._mailboxes:
            self.threadOpenRequested.emit(source, thread_id)

    def _request_reply(self):
        current = self.thread_list.currentItem()
        reference = (current.data(Qt.ItemDataRole.UserRole)
                     if current is not None else None)
        if (self.local_mode and self.selected_folder == "sent"
                and isinstance(reference, tuple) and len(reference) == 2
                and reference[0] == "local-sent"
                and isinstance(reference[1], int)
                and 0 <= reference[1] < len(self.items)):
            if self.reply_button.isVisible():
                self.sentFollowUpRequested.emit(reference[1])
            return
        if (not self.local_mode or self.current_thread_mailbox not in self._mailboxes
                or not self.current_thread_id
                or self.selected_folder in ("sent", "drafts")):
            return
        self.replyRequested.emit(self.current_thread_mailbox, self.current_thread_id)

    def _show_sent_company_link(self, index):
        """Expose existing Sent CRM association or the reviewed link action."""
        if (not self.local_mode or self.selected_folder != "sent"
                or not isinstance(index, int) or not 0 <= index < len(self.items)):
            return
        selected = self.thread_list.currentItem()
        if (selected is None or selected.data(Qt.ItemDataRole.UserRole)
                != ("local-sent", index)):
            return
        record = self.items[index]
        if not isinstance(record, dict):
            return
        linked_id = record.get("company_id")
        self._linked_company_id = None
        if isinstance(linked_id, str) and _MAIL_UUID.fullmatch(linked_id):
            self._linked_company_id = linked_id
            self.crm_link_button.setText(
                "Open CRM: " + str(record.get("company_name") or "Linked company")[:50])
            self.crm_link_button.setEnabled(True)
            self.crm_link_button.setToolTip(
                "Open the recorded CRM company dossier; the association is not changed.")
        elif linked_id:
            self.crm_link_button.setText("CRM link unavailable")
            self.crm_link_button.setEnabled(False)
            self.crm_link_button.setToolTip("Invalid recorded company identifier.")
        elif record.get("draft_id"):
            self.crm_link_button.setText("Link to CRM…")
            self.crm_link_button.setEnabled(True)
            self.crm_link_button.setToolTip(
                "Requires an existing verified CRM contact and company; no email is sent.")
        else:
            self.crm_link_button.setText("CRM link unavailable")
            self.crm_link_button.setEnabled(False)
            self.crm_link_button.setToolTip(
                "No saved draft reference; cannot safely associate this email.")
        self.crm_link_button.show()

    def _saved_task_context(self):
        if not self.local_mode or self.connection_state != "connected":
            return None
        selected = self.thread_list.currentItem()
        reference = (selected.data(Qt.ItemDataRole.UserRole)
                     if selected is not None else None)
        if not isinstance(reference, tuple) or len(reference) != 2:
            return None
        source, index = reference
        if not isinstance(index, int):
            return None
        if source == "filed-record":
            if self.selected_folder not in ("archive", "spam", "trash"):
                return None
            records = self._filed_records
        elif source in ("local-sent", "local-drafts"):
            if self.selected_folder != source.removeprefix("local-"):
                return None
            records = self.items
        else:
            return None
        if not 0 <= index < len(records):
            return None
        record = records[index]
        if not isinstance(record, dict):
            return None
        kind = (record.get("original_kind") if source == "filed-record"
                else source.removeprefix("local-"))
        mailbox = record.get("mailbox_key")
        draft_id = record.get("draft_id")
        if (kind not in ("sent", "drafts")
                or mailbox not in self._mailboxes
                or not isinstance(draft_id, str)
                or not _MAIL_UUID.fullmatch(draft_id)):
            return None
        return {
            "source": source,
            "row": index,
            "kind": kind,
            "folder": self.selected_folder,
            "mailbox": mailbox,
            "draft_id": draft_id,
            "subject": str(record.get("subject") or "(No subject)")[:200],
            "recipient": str(record.get("recipient_email") or "")[:254],
        }

    def _request_wait(self, days):
        context = self._saved_task_context()
        if context and context["source"] == "local-sent":
            record = self.items[context["row"]]
            if record.get("outcome") == "accepted" and record.get("_delivery_event") in ("delivered", "opened", "clicked"):
                self.waitForReplyRequested.emit(context, days)

    def _show_saved_task_action(self):
        self.appointment_button.hide()
        context = self._saved_task_context()
        if context is None:
            return
        track = context["source"] == "local-sent"
        if track:
            record = self.items[context["row"]]
            self.wait_menu.setEnabled(record.get("outcome") == "accepted" and
                                      record.get("_delivery_event") in ("delivered", "opened", "clicked"))
        self.followup_task_button.setMenu(self.wait_menu if track else None)
        self.followup_task_button.setToolTip(
            "Use the arrow to track a delivered email in My Day → Waiting for reply"
            if track else "Create a Calendar task")
        self.followup_task_button.setText(
            "Create follow-up task…" if context["kind"] == "sent"
            else "Create task…")
        self.followup_task_button.show()

    def _request_followup_task(self, _checked=False, *, event=False):
        if (not self.local_mode
                or self.connection_state != "connected"
                or self.followup_task_button.isHidden()
                or self.reader_stack.currentIndex() != 1):
            return

        context = self._saved_task_context()
        if context is not None:
            if not event:
                self.taskFromSavedMailRequested.emit(context)
            return

        current = self.thread_list.currentItem()
        reference = (current.data(Qt.ItemDataRole.UserRole)
                     if current is not None else None)
        if (self.current_thread_mailbox not in self._mailboxes
                or not isinstance(self.current_thread_id, str)
                or not _MAIL_UUID.fullmatch(self.current_thread_id)
                or reference != (self.current_thread_mailbox,
                                 self.current_thread_id)):
            return

        if not self.reply_editor.isHidden():
            self.connection_label.setText("Finish your reply before opening Calendar.")
            self.connection_label.show()
            return
        signal = self.eventFromMailRequested if event else self.taskFromMailRequested
        signal.emit(
            self.current_thread_mailbox,
            self.current_thread_id,
            str((self._reader_record() or {}).get("subject") or self.subject.text()).strip()[:200]
        )

    def _request_company_link(self):
        linked_id = self._linked_company_id
        if linked_id is not None:
            selected = self.thread_list.currentItem()
            reference = (selected.data(Qt.ItemDataRole.UserRole)
                         if selected is not None else None)
            if (not self.local_mode or self.connection_state != "connected"
                    or self.crm_link_button.isHidden()
                    or not self.crm_link_button.isEnabled()
                    or not _MAIL_UUID.fullmatch(linked_id)):
                return
            if self.selected_folder == "sent":
                if (isinstance(reference, tuple) and len(reference) == 2
                        and reference[0] == "local-sent"
                        and isinstance(reference[1], int)
                        and 0 <= reference[1] < len(self.items)
                        and isinstance(self.items[reference[1]], dict)
                        and self.items[reference[1]].get("company_id") == linked_id):
                    draft_id = self.items[reference[1]].get("draft_id")
                    self.linkedCompanyOpenRequested.emit(
                        linked_id, "drafts",
                        draft_id if isinstance(draft_id, str)
                        and _MAIL_UUID.fullmatch(draft_id) else "")
            elif (self.selected_folder not in ("drafts", "spam", "trash")
                    and self.current_thread_mailbox in self._mailboxes
                    and _MAIL_UUID.fullmatch(self.current_thread_id or "")
                    and reference == (self.current_thread_mailbox,
                                      self.current_thread_id)):
                self.linkedCompanyOpenRequested.emit(
                    linked_id, "linked_mail", self.current_thread_id)
            return
        if self.local_mode and self.selected_folder == "sent":
            selected = self.thread_list.currentItem()
            reference = (selected.data(Qt.ItemDataRole.UserRole)
                         if selected is not None else None)
            if (not isinstance(reference, tuple) or len(reference) != 2
                    or reference[0] != "local-sent"
                    or not isinstance(reference[1], int)
                    or not 0 <= reference[1] < len(self.items)
                    or self.crm_link_button.isHidden()
                    or not self.crm_link_button.isEnabled()):
                return
            record = self.items[reference[1]]
            if (not isinstance(record, dict) or not record.get("draft_id")
                    or record.get("company_id")):
                return
            self.localRecordLinkRequested.emit(reference[1])
            return
        if (not self.local_mode or self.current_thread_mailbox not in self._mailboxes
                or not self.current_thread_id or self.selected_folder in
                ("sent", "drafts", "spam", "trash")
                or self.crm_link_button.isHidden()
                or not self.crm_link_button.isEnabled()):
            return
        self.localCompanyLinkRequested.emit(
            self.current_thread_mailbox, self.current_thread_id)

    def _inline_attachment_clicked(self, url):
        # Only internal generated references; never open external URLs.
        history = re.fullmatch(r"enkyron-history:([0-9]{1,2})", url.toString())
        if history:
            index = int(history[1])
            messages = self._attachment_snapshot
            if self._attachment_previous is not None or index >= len(messages):
                return
            self._expanded_quotes.symmetric_difference_update({index})
            snapshot, cards = getattr(self, "_consented_cards", (None, None))
            allowed = self.body.allow_remote_images and snapshot is messages
            scroll = self.body.verticalScrollBar()
            position = scroll.value()
            self.body.setHtml(format_mail_message_cards(
                cards if allowed else messages, allow_remote_images=allowed,
                plain_view=self.format_action.isChecked(), thread_subject=self.subject.text(),
                expanded_quotes=self._expanded_quotes))
            scroll.setValue(position)
            return
        parts = url.toString().split(":")
        if (len(parts) != 3 or parts[0] != "enkyron-attachment"
                or not parts[1].isdigit() or not parts[2].isdigit()):
            return
        midx, aidx = int(parts[1]), int(parts[2])
        messages = getattr(self, "_attachment_snapshot", [])
        if (not self.local_mode or not self.current_thread_id
                or self.current_thread_mailbox not in self._mailboxes
                or not 0 <= midx < len(messages) or not 0 <= aidx < 8):
            return
        message = messages[midx]
        if not isinstance(message, dict):
            return
        refs = message.get("attachment_previews")
        if not isinstance(refs, list) or aidx >= len(refs):
            return
        ref = refs[aidx]
        if not isinstance(ref, dict):
            return
        filename = str(ref.get("filename") or "")
        message_id = message.get("id")
        try:
            size = int(ref.get("size"))
        except (ValueError, TypeError):
            return
        ext = filename.lower().rsplit(".", 1)[-1]
        limit = (1048576 if ext in ("md", "txt") else
                 10485760 if ext in ("pdf", "png", "jpg", "jpeg") else -1)
        if (limit < 0 or not isinstance(message_id, str)
                or len(message_id) != 36 or not 0 <= size <= limit):
            return
        self.attachmentOpenRequested.emit(
            self.current_thread_mailbox, self.current_thread_id,
            message_id, filename, size)

    def _attachment_context_menu(self, pos):
        """Ordinary text context menu, plus Save As on an attachment link."""
        menu = self.body.createStandardContextMenu()
        try:
            parts = self.body.anchorAt(pos).split(":")
            if (len(parts) == 3
                    and parts[0] == "enkyron-attachment"
                    and parts[1].isdigit() and parts[2].isdigit()
                    and self.local_mode
                    and self.current_thread_mailbox in self._mailboxes
                    and self.current_thread_id):
                midx, aidx = int(parts[1]), int(parts[2])
                messages = getattr(self, "_attachment_snapshot", [])
                if 0 <= midx < len(messages) and 0 <= aidx < 8:
                    message = messages[midx]
                    refs = message.get("attachment_previews", [])
                    if isinstance(refs, list) and aidx < len(refs):
                        ref = refs[aidx]
                        name = str(ref.get("filename") or "")
                        size = int(ref.get("size"))
                        message_id = str(message.get("id") or "")
                        if (name.lower().endswith((".md", ".txt", ".pdf", ".png", ".jpg", ".jpeg"))
                                and len(message_id) == 36
                                and 0 <= size <= (1048576 if name.lower().endswith((".md", ".txt")) else 10485760)):
                            menu.addSeparator()
                            save = menu.addAction("Save As…")
                            mailbox = self.current_thread_mailbox
                            thread_id = self.current_thread_id
                            save.triggered.connect(
                                lambda checked=False:
                                self.attachmentSaveRequested.emit(
                                    mailbox, thread_id,
                                    message_id, name, size))
        except (TypeError, ValueError, KeyError, AttributeError):
            pass
        menu.exec(self.body.mapToGlobal(pos))

    def _end_attachment(self):
        self.attachment_back_button.hide()
        self.attachment_request = None
        self.pdf_tools.hide()
        self._pdf_data = None

    def show_attachment_pdf_inline(self, filename, raw):
        """Rasterise one bounded page in memory. No links or system opener."""
        self.pdf_tools.hide()
        self._pdf_data = None
        if (not isinstance(raw, bytes) or not raw.startswith(b"%PDF-")
                or len(raw) > 10485760):
            return self._pdf_failed(filename)
        self._pdf_data = (filename, raw, 0)
        return self._pdf_turn(0)

    def _pdf_turn(self, delta):
        if not self._pdf_data:
            return False
        filename, raw, index = self._pdf_data
        page = index + delta
        buf = QBuffer()
        buf.setData(QByteArray(raw))
        if not buf.open(QIODevice.OpenModeFlag.ReadOnly):
            return self._pdf_failed(filename)
        reader = QImageReader(buf, b"pdf")
        reader.setAutoDetectImageFormat(False)
        count = reader.imageCount()
        if not 0 <= page < count or (page and not reader.jumpToImage(page)):
            return self._pdf_failed(filename)
        size = reader.size()
        if size.isEmpty():
            return self._pdf_failed(filename)
        width = min(1800, max(480, self.attachment_image_scroll.width() - 28))
        size.scale(width, 2600, Qt.AspectRatioMode.KeepAspectRatio)
        if size.isEmpty():
            return self._pdf_failed(filename)
        reader.setScaledSize(size)
        image = reader.read()
        if image.isNull():
            return self._pdf_failed(filename)
        self._pdf_data = (filename, raw, page)
        self.meta.setText("PDF · Read-only preview · Not scanned")
        self.attachment_image_label.setPixmap(QPixmap.fromImage(image))
        self.body.hide()
        self.attachment_image_scroll.show()
        self.attachment_image_scroll.verticalScrollBar().setValue(0)
        self.pdf_previous.setEnabled(page > 0)
        self.pdf_next.setEnabled(page + 1 < count)
        self.pdf_page.setText(f"Page {page + 1} of {count}")
        self.pdf_tools.show()
        return True

    def _pdf_failed(self, filename):
        self.show_attachment_inline(filename,
            "PDF preview unavailable. Go back to the email and choose Attachments → Save as…")
        return False

    def show_attachment_image_inline(self, filename, raw):
        """Display PNG/JPEG in the existing reading pane."""
        if not isinstance(raw, bytes) or len(raw) > 10485760:
            return False

        buffer = QBuffer()
        buffer.setData(QByteArray(raw))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            return False

        reader = QImageReader(buffer)
        reader.setAutoTransform(True)
        dimensions = reader.size()

        if (not dimensions.isValid()
                or dimensions.width() > 10000
                or dimensions.height() > 10000
                or dimensions.width() * dimensions.height() > 25000000):
            buffer.close()
            return False

        picture = reader.read()
        buffer.close()

        if picture.isNull():
            return False

        max_width = max(
            320, self.attachment_image_scroll.viewport().width() - 25
        )
        if picture.width() > max_width:
            picture = picture.scaledToWidth(
                max_width, Qt.TransformationMode.SmoothTransformation
            )

        if self._attachment_previous is None:
            self._attachment_scroll = self.body.verticalScrollBar().value()
            self._attachment_previous = (
                self.body.toHtml(),
                self.subject.text(),
                self.meta.text()
            )

        self.subject.setText(str(filename)[:240])
        self.meta.setText("Image · Read-only preview · Not scanned")
        self.attachment_image_label.setPixmap(
            QPixmap.fromImage(picture)
        )
        self.body.hide()
        self.attachment_image_scroll.show()
        self.attachment_back_button.show()
        self.format_action.setEnabled(False)
        self.load_images_button.setEnabled(False)
        self.attachment_button.hide()
        return True

    def show_attachment_inline(self, filename, text):
        if self._attachment_previous is None:
            self._attachment_scroll = self.body.verticalScrollBar().value()
            self._attachment_previous = (
                self.body.toHtml(), self.subject.text(), self.meta.text())
        self.subject.setText(filename[:240])
        self.pdf_tools.hide()
        self._pdf_data = None
        self.meta.setText("Attachment · Read-only preview · Not scanned")
        self.attachment_image_scroll.hide()
        self.attachment_image_label.clear()
        self.body.show()
        self.body.setPlainText(text)
        self.attachment_back_button.show()
        self.format_action.setEnabled(False)
        self.load_images_button.setEnabled(False)
        self.attachment_button.hide()

    def _back_from_attachment(self):
        self.format_action.setEnabled(True)
        self.load_images_button.setEnabled(True)
        previous = getattr(self, "_attachment_previous", None)
        if previous:
            html, subject, meta = previous
            self.body.setHtml(html)
            self.body.verticalScrollBar().setValue(self._attachment_scroll)
            self.subject.setText(subject)
            self.meta.setText(meta)
        self._attachment_previous = None
        self.attachment_image_label.clear()
        self.attachment_image_scroll.hide()
        self.body.show()
        self._end_attachment()
        self.attachment_button.setVisible(self.local_mode and any(
            isinstance(m, dict) and (m.get("attachment_count") or m.get("attachment_previews"))
            for m in self._attachment_snapshot))

    def _request_attachments(self):
        if (self.local_mode and self.current_thread_id
                and self.current_thread_mailbox in self._mailboxes
                and self.attachment_button.isVisible()):
            self.attachmentRequested.emit(
                self.current_thread_mailbox,self.current_thread_id)

    def _request_ticket_link(self):
        if (not self.local_mode or self.current_thread_mailbox not in self._mailboxes
                or not self.current_thread_id or self.selected_folder in
                ("sent", "drafts", "spam", "trash")
                or self.ticket_link_button.isHidden()
                or not self.ticket_link_button.isEnabled()):
            return
        self.localTicketLinkRequested.emit(
            self.current_thread_mailbox, self.current_thread_id)

    def show_ticket_links(self, mailbox, thread_id, data):
        """Only server-confirmed links; missing migration is not an empty list."""
        if (not self.local_mode or mailbox != self.current_thread_mailbox
                or thread_id != self.current_thread_id):
            return False
        if (not isinstance(data, dict) or not data.get("available")
                or data.get("mailbox") != mailbox
                or data.get("thread_id") != thread_id
                or not isinstance(data.get("items"), list)):
            self.ticket_link_button.hide()
            self.ticket_link_button.setEnabled(False)
            return False
        total = len(data["items"])
        self.ticket_link_button.setText(
            "Linked tickets · " + str(total) if total else "Link to Ticket…")
        self.ticket_link_button.setToolTip(
            "Review existing ticket associations or explicitly link another ticket")
        self.ticket_link_button.setEnabled(True)
        return True

    def show_company_link(self, mailbox, thread_id, data):
        """Display the server-confirmed association; never infer from email sender."""
        if (not self.local_mode or mailbox != self.current_thread_mailbox
                or thread_id != self.current_thread_id):
            return False
        if not isinstance(data, dict) or data.get("mailbox") != mailbox or (
                data.get("thread_id") != thread_id):
            return False
        linked_id = data.get("company_id")
        self._linked_company_id = None
        if data.get("linked") and isinstance(linked_id, str) and _MAIL_UUID.fullmatch(linked_id):
            self._linked_company_id = linked_id
            self.crm_link_button.setText(
                "Open CRM: " + str(data.get("company_name") or "Linked company")[:50])
            self.crm_link_button.setEnabled(True)
            self.crm_link_button.setToolTip(
                "Open the recorded CRM company dossier; the association is not changed.")
        elif data.get("linked"):
            self.crm_link_button.setText("CRM link unavailable")
            self.crm_link_button.setEnabled(False)
            self.crm_link_button.setToolTip("Invalid recorded company identifier.")
        else:
            self.crm_link_button.setText("Link to CRM…")
            self.crm_link_button.setEnabled(True)
            self.crm_link_button.setToolTip(
                "Review and select one existing company; no automatic identity matching.")
        return True

    def _request_full_text(self):
        if (not self.local_mode or self.current_thread_mailbox not in self._mailboxes
                or not self.current_thread_id or not self._full_text_options):
            return
        selected = self._full_text_options[0]
        if len(self._full_text_options) > 1:
            # Identical sender/date labels must still select the exact message.
            options = tuple(self._full_text_options)
            identity = (self.current_thread_mailbox, self.current_thread_id)
            titles = [f"{n}. {item[1]}" for n, item in enumerate(options, 1)]
            title, accepted = QInputDialog.getItem(
                self, "Read full archived message", "Choose message:",
                titles, 0, False)
            if not accepted:
                return
            index = titles.index(title) if title in titles else -1
            if index < 0:
                return
            if identity != (self.current_thread_mailbox, self.current_thread_id):
                return
            selected = options[index]
            if selected not in self._full_text_options:
                return
        self.fullTextRequested.emit(
            self.current_thread_mailbox, self.current_thread_id, selected[0])

    def _request_forward(self):
        if (not self.local_mode or self.current_thread_mailbox not in self._mailboxes
                or not self.current_thread_id
                or self.selected_folder in ("sent", "drafts")):
            return
        self.forwardRequested.emit(
            self.current_thread_mailbox, self.current_thread_id)

    def toggle_reply_participants(self):
        expanded = self.reply_people_panel.isHidden()
        self.reply_people_panel.setVisible(expanded)
        self.reply_add_people.setText(
            "Hide Cc/Bcc" if expanded else "Add people…"
        )

    def focus_reply(self):
        editor = self.reply_editor
        if editor.isMinimized():
            editor.setWindowState(editor.windowState() & ~Qt.WindowState.WindowMinimized)
        editor.show()
        editor.raise_()
        editor.activateWindow()
        self.reply_body.setFocus()

    def _open_composer(self, mailbox, title):
        self.hover_actions.hide()
        self.reply_from.setText("From: " + str(self._mailboxes.get(mailbox) or mailbox or ""))
        subject = " ".join(self.subject.text().split())[:180]
        editor = self.reply_editor
        editor.setWindowTitle(f"ENKYRON · {title} — {subject}")
        if not editor.isMaximized() and self.screen():
            area = self.screen().availableGeometry()
            editor.resize(min(editor.width(), area.width() - 36),
                          min(editor.height(), area.height() - 70))
        self.focus_reply()

    def show_reply_editor(self, mailbox, thread_id, recipient):
        if (mailbox != self.current_thread_mailbox
                or thread_id != self.current_thread_id
                or not isinstance(recipient, str) or "@" not in recipient):
            return False
        if not self.reply_editor.isHidden():
            # Re-selecting Reply on the SAME conversation cannot erase
            # something the operator has already typed.
            self.focus_reply()
            return True
        self.reply_target.setText("Reply to: " + recipient)
        self.reply_body.clear()
        self.reply_body.pictures.clear()
        self.reply_body.setCurrentCharFormat(QTextCharFormat())
        self.reply_body.bar.show()
        self.reply_body.rich_enabled = True
        self.reply_signature.start(mailbox, "reply")
        self.reply_send.setText("Send reply…")
        self.reply_send.setEnabled(True)
        self.reply_add_people.show()
        self.reply_all_toggle.show()
        self.reply_preview.show()
        self.undo_batch.setEnabled(False)
        self.quick_filter.setEnabled(False)
        self.search_scope.setEnabled(False)
        self.filters.setEnabled(False)
        self.filter_button.setEnabled(False)
        self.mail_sort.setEnabled(False)
        self.thread_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._open_composer(mailbox, "Reply")
        return True

    def show_followup_editor(self, index, recipient, mailbox=None):
        current = self.thread_list.currentItem()
        reference = (current.data(Qt.ItemDataRole.UserRole)
                     if current is not None else None)
        if (not self.local_mode or self.selected_folder != "sent"
                or reference != ("local-sent", index)
                or not isinstance(recipient, str) or "@" not in recipient):
            return False
        if not self.reply_editor.isHidden():
            self.focus_reply()
            return True
        self.reply_target.setText("New follow-up to: " + recipient)
        self.reply_body.clear()
        self.reply_body.pictures.clear()
        self.reply_body.setCurrentCharFormat(QTextCharFormat())
        self.reply_body.bar.hide()
        self.reply_body.rich_enabled = False
        self.reply_signature.start(mailbox, "reply")
        self.reply_send.setText("Send follow-up…")
        self.reply_send.setEnabled(True)
        self.reply_add_people.hide()
        self.reply_all_toggle.hide()
        self.reply_preview.hide()
        self.reply_people_panel.hide()
        self.thread_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._open_composer(mailbox, "Follow-up")
        return True

    def _confirm_inline_reply_discard(self):
        """Protect inline replies and sent follow-ups before USER navigation.

        Inline text is not yet a saved PostgreSQL draft. A successful send
        uses hide_reply_editor() directly after the backend outcome is known.
        """
        # A background Mail tab is not visible, but its reply still exists.
        # Only an explicitly hidden editor has no active reply to protect.
        if self.reply_editor.isHidden():
            return True
        if not self.reply_send.isEnabled():
            QMessageBox.information(
                self, "Mail operation in progress",
                "Wait for the current reply outcome before changing conversations."
            )
            return False
        if self.reply_recovery and self.reply_recovery.path:
            return self.reply_recovery.confirm_close()
        if ((not self.reply_body.toPlainText().strip() or self.reply_body.toPlainText().strip() == self.reply_signature.block)
                and not self.reply_cc.text().strip()
                and not self.reply_bcc.text().strip()
                and not self.reply_all_toggle.isChecked()):
            return True
        decision = QMessageBox.question(
            self.reply_editor, "Discard unsent reply?",
            "This reply has not been saved or sent.\n\n"
            "Discard it and continue? Choosing No keeps the text here.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        return decision == QMessageBox.StandardButton.Yes

    def cancel_reply_editor(self):
        if self._confirm_inline_reply_discard():
            self.hide_reply_editor()

    def hide_reply_editor(self):
        """Only call directly after an intentional discard or confirmed send."""
        if self.reply_recovery:
            self.reply_recovery.stop()
        self.quick_filter.setEnabled(self._folder not in ("sent", "drafts"))
        self.search_scope.setEnabled(self._folder not in ("sent", "drafts"))
        self.filters.setEnabled(not self._grouping)
        self.filter_button.setEnabled(not self._grouping)
        self.mail_sort.setEnabled(True)
        self.reply_editor.hide()
        self.reply_files.hide()
        self.reply_from.clear()
        self.reply_editor.setWindowTitle("ENKYRON · Reply")
        if self.local_mode:
            mode = QAbstractItemView.SelectionMode
            self.thread_list.setSelectionMode(mode.SingleSelection if self._folder in ("sent", "drafts")
                                              else mode.ExtendedSelection)
        self.undo_batch.setEnabled(not self._grouping)
        self.reply_body.clear()
        self.reply_body.pictures.clear()
        self.reply_send.setEnabled(True)
        self.reply_people_panel.hide()
        self.reply_cc.clear()
        self.reply_bcc.clear()
        self.reply_all_toggle.setChecked(False)
        self.reply_add_people.setText("Add people…")
        self.reply_target.clear()

    def resizeEvent(self, event):
        if self.local_mode and hasattr(self, "notification_button"):
            self._alert_caption()
        super().resizeEvent(event)
        if hasattr(self, "sync_note"):
            self._sync_feedback()
        if hasattr(self, "filing_tools"):
            self._fit_reader_tools()

    def install_day_panel(self, panel):
        self.day_button = QPushButton("My Day")
        self.day_button.setCheckable(True)
        self.day_button.setToolTip("Show appointments and tasks next to Mail")
        self.day_button.toggled.connect(panel.setVisible)
        self.quick_access.insertWidget(self.quick_access.count() - 1, self.day_button)
        self.work_area.addWidget(panel)
        self.work_area.setStretchFactor(0, 1)
        self.work_area.setStretchFactor(1, 0)
        panel.hide()
        self._fit_reader_tools()

    def _fit_reader_tools(self):
        margins = self.command_rows.contentsMargins()
        needed = (self.primary_tools.sizeHint().width() + self.filing_tools.sizeHint().width()
                  + margins.left() + margins.right() + self.command_rows.spacing() + 12)
        self.command_rows.setDirection(QHBoxLayout.Direction.TopToBottom if self.width() < needed
                                       else QHBoxLayout.Direction.LeftToRight)

    def _switch_format(self):
        plain = self.format_action.isChecked()
        self.format_action.setText("Formatted" if plain else "Plain text")
        self.body.reset_remote_images()
        self.body.setHtml(format_mail_message_cards(
            self._attachment_snapshot, plain_view=plain, thread_subject=self.subject.text(),
            expanded_quotes=self._expanded_quotes))
        images = any(isinstance(m, dict) and (m.get("reader_images") or "<img" in str(m.get("html_inert") or "").lower())
                     for m in self._attachment_snapshot)
        self.load_images_button.setVisible(images and not plain)
        count = len(self._attachment_snapshot)
        self.meta.setText(("1 message" if count == 1 else f"{count} messages")
                          + (" · Remote images blocked" if images else ""))

    def _reader_selection(self):
        row = self.thread_list.currentItem()
        if row is None or not self.local_mode or self.current_thread_mailbox not in self._mailboxes:
            return None
        if row.data(Qt.ItemDataRole.UserRole) != (self.current_thread_mailbox, self.current_thread_id):
            return None
        return row

    def selected_sent_submission(self):
        """Return the latest outbound index linked to this exact Sent thread."""
        row = self._reader_selection()
        if row is None or self.selected_folder != "sent":
            return None
        index = row.data(Qt.ItemDataRole.UserRole + 3)
        if isinstance(index, int) and 0 <= index < len(self.items):
            record = self.items[index]
            if (record.get("mailbox_key"), record.get("reply_thread_id")) == (
                    self.current_thread_mailbox, self.current_thread_id):
                return index
        return None

    def _reader_record(self):
        row = self._reader_selection()
        if row is None:
            return None
        index = row.data(Qt.ItemDataRole.UserRole + 2)
        if isinstance(index, int) and 0 <= index < len(self.items):
            record = self.items[index]
            if (record.get("id") == self.current_thread_id and
                    record.get("mailbox", self.current_thread_mailbox) == self.current_thread_mailbox):
                return record
        return None

    def _update_reader_state(self):
        record = self._reader_record()
        if record is None:
            return
        self.read_action.setIcon(_folder_icon("read" if record.get("unread") else "unread"))
        self.flag_action.setText("★" if record.get("flagged") else "☆")
        self.flag_action.setToolTip("Remove star" if record.get("flagged") else "Star conversation")
        self.flag_action.setAccessibleName(self.flag_action.toolTip())
        self.read_action.setText("Mark read" if record.get("unread") else "Mark unread")
        self.read_action.setToolTip(self.read_action.text())
        self.read_action.setAccessibleName(self.read_action.text())

    def _toggle_state(self, key):
        record = self._reader_record()
        if record is not None:
            signal = self.localFlagRequested if key == "flagged" else self.localReadRequested
            signal.emit(self.current_thread_mailbox, self.current_thread_id, not record.get(key))

    def _request_reply_all(self):
        if self._reader_record() and self.selected_folder not in ("sent", "drafts"):
            self.replyAllRequested.emit(self.current_thread_mailbox, self.current_thread_id)

    def _choose_destination(self):
        if self._grouping:
            self._group_menu(self.move_action.mapToGlobal(self.move_action.rect().bottomLeft()))
            return
        row = self._reader_selection()
        if row is None:
            return
        target = row.data(Qt.ItemDataRole.UserRole)
        source = row.data(Qt.ItemDataRole.UserRole + 1)
        menu = QMenu(self.move_action)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        def move(folder):
            if target == (self.current_thread_mailbox, self.current_thread_id):
                self._reader_move(folder)
        for folder in self.local_folders:
            key = folder.get("key")
            if key in (source, "hidden", "drafts") or (key == "sent" and source != "inbox"):
                continue
            action = menu.addAction(folder.get("name") or key)
            action.triggered.connect(lambda _checked=False, dest=key: move(dest))
        menu.popup(self.move_action.mapToGlobal(self.move_action.rect().bottomLeft()))

    def _reader_move(self, folder):
        if self._grouping:
            self._submit_batch(folder)
            return
        row = self._reader_selection()
        if row is None or folder == row.data(Qt.ItemDataRole.UserRole + 1):
            return
        if not self.reply_editor.isHidden():
            self.connection_label.setText("Finish or discard the unsent reply before moving this conversation.")
            self.connection_label.show()
            return
        self.localMoveRequested.emit(self.current_thread_mailbox, self.current_thread_id, folder)

    def _reader_more(self):
        row = self._reader_selection()
        if row is not None:
            point = self.more_action.mapToGlobal(self.more_action.rect().bottomLeft())
            self._local_context_menu(row, self.thread_list.mapFromGlobal(point))

    def _message_details(self):
        if (self._reader_selection() is None or self._grouping
                or not self.reply_editor.isHidden()):
            return
        from PySide6.QtWidgets import QDialog, QFileDialog
        from email.message import EmailMessage
        from email.policy import SMTP
        from pathlib import Path
        messages = [m for m in self._attachment_snapshot if isinstance(m, dict)]
        if not messages:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Message details")
        dialog.resize(680, 440)
        layout = QVBoxLayout(dialog)
        notice = QLabel("Available stored metadata only. EML is reconstructed text, not original MIME; attachments and transport headers are not included.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        picker = QComboBox(dialog)
        for i, message in enumerate(messages, 1):
            picker.addItem(f"{i}. {str(message.get('subject') or '(No subject)')[:150]}")
        layout.addWidget(picker)
        details = QPlainTextEdit(dialog)
        details.setReadOnly(True)
        layout.addWidget(details)
        def fields(message):
            for key, label in (("from", "From"), ("to", "To"), ("cc", "Cc"),
                               ("subject", "Subject"), ("created_at", "Stored date"),
                               ("message_id", "Message-ID"), ("provider_message_id", "Provider ID"),
                               ("id", "Local ID")):
                value = message.get(key)
                if isinstance(value, list):
                    value = ", ".join(str(v) for v in value[:100])
                if isinstance(value, str) and value:
                    yield label, " ".join(value.splitlines())[:4000]
        def refresh(*_):
            details.setPlainText("\n".join(f"{k}: {v}" for k, v in fields(messages[picker.currentIndex()])))
        picker.currentIndexChanged.connect(refresh)
        refresh()
        def export():
            message = messages[picker.currentIndex()]
            eml = EmailMessage(policy=SMTP)
            try:
                for key, value in fields(message):
                    if key in ("From", "To", "Cc", "Subject"):
                        eml[key] = value
                eml["X-Enkyron-Export"] = "Reconstructed text; not original MIME"
                eml.set_content(format_mail_messages([message]))
                payload = eml.as_bytes()
            except (ValueError, TypeError, UnicodeError) as exc:
                QMessageBox.warning(dialog, "EML unavailable", "Stored message metadata cannot be exported safely.")
                return
            filename, _ = QFileDialog.getSaveFileName(dialog, "Export reconstructed EML",
                                                       "message.eml", "Email (*.eml)")
            if not filename:
                return
            if not filename.lower().endswith(".eml"):
                filename += ".eml"
            try:
                # Never silently overwrite an existing message export.
                with Path(filename).open("xb") as output:
                    output.write(payload)
            except OSError:
                QMessageBox.warning(dialog, "Export failed", "Choose a new writable filename.")
        button = QPushButton("Export reconstructed EML…", dialog)
        button.clicked.connect(export)
        layout.addWidget(button)
        dialog.exec()

    def _print_conversation(self, pdf=False):
        """Print only loaded, sanitized conversation text, never remote resources."""
        if (self._reader_selection() is None or self._grouping
                or not self.reply_editor.isHidden() or not self._attachment_snapshot):
            return
        from PySide6.QtPrintSupport import QPrinter, QPrintDialog
        from PySide6.QtWidgets import QFileDialog, QDialog
        document = QTextDocument()
        # Render the conversation through the existing plain-text formatter.
        source = QTextDocument()
        source.setHtml(format_mail_message_cards(
            self._attachment_snapshot, plain_view=True,
            thread_subject=self.subject.text(), expanded_quotes=self._expanded_quotes))
        document.setPlainText(self.subject.text() + "\n\n" + source.toPlainText())
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName("ENKYRON Mail")
        if pdf:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Export conversation as PDF", "conversation.pdf", "PDF (*.pdf)")
            if not filename:
                return
            if not filename.lower().endswith(".pdf"):
                filename += ".pdf"
                from pathlib import Path
                if Path(filename).exists() and QMessageBox.question(
                        self, "Replace PDF?", "The PDF already exists. Replace it?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(filename)
        elif QPrintDialog(printer, self).exec() != QDialog.DialogCode.Accepted:
            return
        document.print_(printer)
        if printer.printerState() == QPrinter.PrinterState.Error:
            QMessageBox.warning(self, "Print failed", "The conversation could not be printed or exported.")

    def _reader_find(self):
        self.find_result.clear()
        self.find_bar.show()
        self.find_query.setFocus()
        self.find_query.selectAll()

    def _reader_find_next(self):
        query = self.find_query.text()
        if not query:
            return
        self.find_result.clear()
        if not self.body.find(query):
            cursor = self.body.textCursor()
            cursor.setPosition(0)
            self.body.setTextCursor(cursor)
            if not self.body.find(query):
                self.find_result.setText("No match")

    def _reader_zoom(self, delta):
        size = max(9, min(22, self._reader_size + delta))
        self.body.setStyleSheet("QTextBrowser {font-size:%dpt; background:white; color:#20354a; border:1px solid #d5e1e8; border-radius:6px; padding:8px;}" % size)
        self._reader_size = size
        if hasattr(self, "preferences"):
            self.preferences.setValue("zoom", size)
        self.zoom.blockSignals(True)
        self.zoom.setValue(size)
        self.zoom.blockSignals(False)
        self.zoom_reset.setText(f"{round(size * 100 / 12)}%")
        self.smaller.setEnabled(size > 9)
        self.larger.setEnabled(size < 22)

    def _load_external_images(self):
        """Allow external images only after confirmation for this conversation."""
        if (not self.load_images_button.isVisible()
                or not isinstance(self._attachment_snapshot, list)
                or not self._attachment_snapshot):
            return
        snapshot = self._attachment_snapshot
        consent = QMessageBox.question(
            self, "Load external images?",
            "External image servers may learn your IP address and that this email "
            "was opened. Load them for this conversation only?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if consent != QMessageBox.StandardButton.Yes or self._attachment_snapshot is not snapshot:
            return
        if any(isinstance(m, dict) and m.get("reader_images") for m in snapshot):
            self.load_images_button.setEnabled(False)
            self.archivedImagesRequested.emit(self.current_thread_mailbox, self.current_thread_id, snapshot)
            return
        self.display_consented_images(snapshot, [])

    def display_consented_images(self, snapshot, items):
        if self._attachment_snapshot is not snapshot:
            return
        self.load_images_button.setEnabled(True)
        if self.format_action.isChecked() or self._attachment_previous is not None:
            return
        if not isinstance(items, list):
            self.meta.setText("Archived images unavailable · retry")
            return
        # Match original IDs only. Never render a new message under old consent.
        markup = {m["id"]: m["reader_markup"] for m in items
                  if isinstance(m, dict) and m.get("id") and m.get("reader_markup")}
        cards = [dict(m, reader_markup=markup[m["id"]])
                 if isinstance(m, dict) and m.get("id") in markup else m for m in snapshot]
        self.body.reset_remote_images()
        self.body.allow_remote_images = True
        self._consented_cards = (snapshot, cards)
        self.body.setHtml(format_mail_message_cards(
            cards, allow_remote_images=True, thread_subject=self.subject.text(),
            expanded_quotes=self._expanded_quotes))
        self.load_images_button.hide()
        self.meta.setText(
            "{} message(s) · External images allowed for this conversation".format(
                len(self._attachment_snapshot)))

    def show_messages(self, mailbox, thread_id, messages):
        """Render bounded HTML and HTTPS inline images; no active content."""
        if (self.connection_state != "connected" or mailbox != self.current_thread_mailbox
                or thread_id != self.current_thread_id or not isinstance(messages, list)):
            return False
        if self.newest_messages_first.isChecked():
            messages = sorted(messages[:50], key=lambda m: str(m.get("created_at") or "") if isinstance(m, dict) else "", reverse=True)
        record = self._reader_record() or {}
        self.provider_spam_warning.setVisible(
            record.get("provider_folder") == "spam" and record.get("folder_key") == "inbox")
        self._consented_cards = (None, None)
        self._expanded_quotes = set()
        self._attachment_snapshot = messages[:50]
        self._fit_reader_tools()
        self.load_images_button.setEnabled(True)
        self.format_action.setEnabled(True)
        self.format_action.setChecked(False)
        self.format_action.setText("Plain text")
        self.format_action.setVisible(any(isinstance(m, dict) and (m.get("html_inert")
                                      or m.get("reader_markup")) for m in messages[:50]))
        self.load_images_button.setVisible(any(
            isinstance(m, dict) and (m.get("reader_images") or
                                     "<img" in str(m.get("html_inert") or "").lower())
            for m in messages[:50]))
        self._attachment_previous = None
        self._end_attachment()
        self.attachment_image_label.clear()
        self.attachment_image_scroll.hide()
        self.body.show()
        cards = format_mail_message_cards(messages, thread_subject=self.subject.text(),
                                           expanded_quotes=self._expanded_quotes)
        if cards:
            self.body.reset_remote_images()
            self.body.setHtml(cards)
        else:
            self.body.reset_remote_images()
            self.body.setPlainText("No messages in this conversation.")
        row = self._reader_selection()
        submission = self.selected_sent_submission()
        if submission is not None:
            self._show_delivery(self.items[submission])
        self.reader_reply.setVisible(self.selected_folder not in ("sent", "drafts"))
        self.reader_actions.setVisible(bool(messages) and row is not None)
        if not messages or row is None:
            self._restore_panes()
        self._update_reader_state()
        self.filing_tools.setEnabled(bool(messages) and row is not None)
        if hasattr(self, "quick_move"):
            self.quick_move.setEnabled(bool(messages) and row is not None and not self._grouping)
        self.respond_tools.setEnabled(bool(messages) and row is not None
                                      and self.selected_folder not in ("sent", "drafts"))
        folder = (row.data(Qt.ItemDataRole.UserRole + 1) if row is not None else None) or self.selected_folder
        self.archive_action.setVisible(folder != "archive")
        self.trash_action.setVisible(folder != "trash")
        self._spam_target = "inbox" if folder in ("spam", "trash", "archive") else "spam"
        self.spam_action.setIcon(_folder_icon(self._spam_target))
        self.spam_action.setText("Not spam" if folder == "spam" else
                                 "Move to Inbox" if self._spam_target == "inbox" else "Spam")
        hint = "Move to local Inbox" if self._spam_target == "inbox" else "Move to local Spam"
        self.spam_action.setToolTip(hint)
        self.spam_action.setAccessibleName(hint)
        count = len(messages[:50])
        summary = "1 message" if count == 1 else f"{count} messages"
        if not self.load_images_button.isHidden():
            summary += " · Remote images blocked"
        self.meta.setText(summary)
        self.reader_stack.setCurrentIndex(1)
        self.reply_button.setText("Reply")
        self.reply_button.setToolTip("Reply to this conversation (Ctrl+R)")
        self._fit_reader_tools()
        self._full_text_options = [
            (str(m.get("id")),
             "{} · {}".format(
                 _safe_sender_label(m.get("from")),
                 _display_date(m.get("created_at")) or "Saved message"))
            for m in messages[:50]
            if (isinstance(m, dict)
                and (m.get("preview_truncated") is True
                     or (m.get("html_preview_truncated") is True
                         and m.get("archive_state") == "body_captured"))
                and isinstance(m.get("id"), str)
                and len(m["id"]) == 36)
        ]
        self.full_text_button.setVisible(
            self.local_mode and bool(self._full_text_options))
        self.crm_link_button.setText("Link to CRM…")
        self.crm_link_button.setEnabled(False)  # pending server-side link-status check
        self.crm_link_button.setVisible(
            self.local_mode and bool(messages)
            and self.selected_folder not in ("sent", "drafts", "spam", "trash"))
        self.ticket_link_button.setText("Link to Ticket…")
        self.ticket_link_button.setEnabled(False)  # server readback first
        self.ticket_link_button.setVisible(
            self.local_mode and bool(messages)
            and self.selected_folder not in ("sent", "drafts", "spam", "trash"))
        self.appointment_button.setVisible(self.local_mode and bool(messages)
            and self.selected_folder not in ("sent", "drafts"))
        self.followup_task_button.setMenu(self.calendar_menu)
        self.followup_task_button.setText("Create follow-up task…")
        self.followup_task_button.setVisible(
            self.local_mode and bool(messages))
        self.attachment_button.setVisible(self.local_mode and any(
            isinstance(m, dict) and (m.get("attachment_count") or m.get("attachment_previews"))
            for m in messages[:50]))
        # Opening a successfully rendered saved conversation marks it read.
        # Never mark unread items read on a failed/empty load or stale selection.
        if self.local_mode and messages and any(
            isinstance(record, dict)
            and record.get("id") == thread_id
            and record.get("mailbox") == mailbox
            and record.get("unread") is True
            for record in self.items
        ):
            self.localReadRequested.emit(mailbox, thread_id, False)
        self.document_dossier_button.setVisible(
            self.local_mode and bool(messages)
            and self.selected_folder not in ('sent', 'drafts')
            and any(isinstance(m, dict) and
                    (m.get('attachment_count') or
                     m.get('attachment_previews'))
                    for m in messages)
        )
        return True

    def apply_local_flag_status(self, mailbox, thread_id, flagged):
        for index in range(self.thread_list.count()):
            entry = self.thread_list.item(index)
            if entry.data(Qt.ItemDataRole.UserRole) != (mailbox, thread_id):
                continue
            idx = entry.data(Qt.ItemDataRole.UserRole + 2)
            if not isinstance(idx, int) or not 0 <= idx < len(self.items):
                return False
            self.items[idx]["flagged"] = flagged
            entry.setData(ConversationDelegate.role + 2, flagged)
            entry.setText(("★ " if flagged else "") + entry.text().removeprefix("★ "))
            self._update_reader_state()
            return True
        return False

    def apply_local_read_status(self, mailbox, thread_id, unread):
        """Apply a confirmed database readback without losing the live reader.

        Avoid reloading the folder: that would close a selected conversation
        or discard text being typed in the unsent inline reply editor.
        """
        if not self.local_mode or not isinstance(unread, bool):
            return False
        for index in range(self.thread_list.count()):
            entry = self.thread_list.item(index)
            if entry.data(Qt.ItemDataRole.UserRole) != (mailbox, thread_id):
                continue
            for record in self.items:
                if (isinstance(record, dict) and record.get("id") == thread_id
                        and record.get("mailbox") == mailbox):
                    record["unread"] = unread
            label = entry.text()
            star = "★ " if label.startswith("★ ") else ""
            body = label[len(star):].removeprefix("● ")
            entry.setData(ConversationDelegate.role + 1, unread)
            entry.setText(star + ("● " if unread else "") + body)
            font = QFont(entry.font())
            font.setBold(unread)
            entry.setFont(font)
            self._update_reader_state()
            return True
        return False
