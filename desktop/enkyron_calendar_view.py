"""Local ENKYRON Calendar / Tasks, no remote invitations or external sync.

Qt's date/time widgets produce wall-clock input. Europe/London timezone is
converted to an explicit offset-aware timestamp before submitting to backend.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from PySide6.QtCore import QSettings, QDate, Qt, QTime, Signal, QTimer, QMimeData
from PySide6.QtWidgets import (
    QCalendarWidget, QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QTableWidget,
    QTableWidgetItem, QTimeEdit, QVBoxLayout, QWidget, QHeaderView,
    QAbstractItemView, QMenu, QListWidget, QListWidgetItem, QToolButton,
)

TZ = ZoneInfo("Europe/London")


def _utc_string(date_value):
    return date_value.isoformat(timespec="seconds")


def _local_datetime(day, hour):
    naive = datetime(day.year(), day.month(), day.day(),
                     hour.hour(), hour.minute())
    result = naive.replace(tzinfo=TZ, fold=0)
    # Never silently shift an appointment that falls into the DST gap, nor
    # guess which of two repeated local hours the user intended.
    round_trip = result.astimezone(timezone.utc).astimezone(TZ)
    if round_trip.replace(tzinfo=None) != naive:
        raise ValueError("This local time does not exist due to the clock change.")
    other = naive.replace(tzinfo=TZ, fold=1)
    if other.utcoffset() != result.utcoffset():
        raise ValueError("This local time occurs twice due to the clock change.")
    return result



MAIL_SOURCE_UUID = re.compile(
    r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I
)


def parse_task_mail_source(notes):
    """Recognise references created by ENKYRON; not a relational DB link."""
    if not isinstance(notes, str) or len(notes) > 4000:
        return None
    lines = notes.splitlines()
    if not lines:
        return None

    def field(index, prefix):
        if index >= len(lines) or not lines[index].startswith(prefix):
            return None
        return lines[index][len(prefix):].strip()

    if lines[0] == "Source: ENKYRON Mail conversation (local reference only)":
        mailbox = field(1, "Mailbox: ")
        thread = field(2, "Thread ID: ")
        subject = field(3, "Subject: ")
        if (mailbox in ("direction", "support")
                and isinstance(thread, str)
                and MAIL_SOURCE_UUID.fullmatch(thread)
                and subject is not None):
            return {"kind": "thread", "mailbox": mailbox,
                    "thread_id": thread, "subject": subject[:200]}
        return None

    kinds = {
        "Source: ENKYRON saved sent message": "sent",
        "Source: ENKYRON saved unsent draft": "drafts",
    }
    saved_kind = kinds.get(lines[0])
    if saved_kind is None or field(1, "Reference type: ") != "local saved-mail record":
        return None

    folder = field(2, "Folder: ")
    mailbox = field(3, "Mailbox: ")
    draft = field(4, "Saved draft ID: ")
    recipient = field(5, "Recipient: ")
    subject = field(6, "Subject: ")
    if (folder not in ("sent", "drafts", "archive", "spam", "trash")
            or mailbox not in ("direction", "support")
            or not isinstance(draft, str)
            or not MAIL_SOURCE_UUID.fullmatch(draft)
            or recipient is None or subject is None):
        return None

    return {"kind": "saved", "source_kind": saved_kind,
            "mailbox": mailbox, "draft_id": draft,
            "folder": folder, "recipient": recipient[:254],
            "subject": subject[:200]}


def waiting_source(row):
    notes = row.get("notes") if isinstance(row, dict) else None
    ref = parse_task_mail_source(notes)
    if (ref and ref.get("source_kind") == "sent"
            and notes.splitlines()[7:8] == ["Waiting for reply: v1"]):
        return ref
    return None


class CalendarEntryDialog(QDialog):
    """Free-standing editor; no implicit mail send or meeting invitation."""

    def __init__(self, selected_date, kind="event", edit_record=None):
        super().__init__(None)
        self.kind = kind
        self.edit_record = edit_record if kind == "task" else None
        self.setWindowTitle("ENKYRON · Edit task" if self.edit_record else
                            "ENKYRON · New appointment" if kind == "event"
                            else "ENKYRON · New task")
        self.resize(540, 360)
        self.setMinimumWidth(420)
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title_input = QLineEdit()
        self.title_input.setMaxLength(200)
        form.addRow("Title *", self.title_input)
        self.date_input = QDateEdit(selected_date)
        self.date_input.setCalendarPopup(True)
        self.date_input.setDisplayFormat("dd MMM yyyy")
        form.addRow("Date", self.date_input)
        self.start_input = QTimeEdit(QTime(9, 0))
        self.start_input.setDisplayFormat("HH:mm")
        self.end_input = QTimeEdit(QTime(10, 0))
        self.end_input.setDisplayFormat("HH:mm")
        if kind == "event":
            form.addRow("Starts", self.start_input)
            form.addRow("Ends", self.end_input)
            self.location_input = QLineEdit()
            self.location_input.setMaxLength(254)
            form.addRow("Location", self.location_input)
            self.notes_input = QPlainTextEdit()
            self.notes_input.setPlaceholderText("Optional notes")
            self.notes_input.setMaximumHeight(90)
            form.addRow("Notes", self.notes_input)
        else:
            self.due_input = QTimeEdit(QTime(17, 0))
            self.due_input.setDisplayFormat("HH:mm")
            form.addRow("Due by", self.due_input)
            presets = QHBoxLayout()
            def choose_day(offset):
                today = datetime.now(TZ).date()
                day = today + timedelta(days=offset if offset is not None else 7 - today.weekday())
                if self.edit_record is not None:
                    self.has_due_date.setChecked(True)
                self.date_input.setDate(QDate(day.year, day.month, day.day))
            for label, offset in (("Today", 0), ("Tomorrow", 1), ("Next Monday", None)):
                button = QPushButton(label)
                button.setAutoDefault(False)
                button.clicked.connect(lambda checked=False, n=offset: choose_day(n))
                presets.addWidget(button)
            form.addRow("", presets)
            if self.edit_record is not None:
                self.has_due_date = QCheckBox("Task has a due date")
                self.has_due_date.setChecked(bool(self.edit_record.get("due_at")))
                self.has_due_date.toggled.connect(self.date_input.setEnabled)
                self.has_due_date.toggled.connect(self.due_input.setEnabled)
                form.addRow("", self.has_due_date)
                self.date_input.setEnabled(self.has_due_date.isChecked())
                self.due_input.setEnabled(self.has_due_date.isChecked())
            self.notes_input = QPlainTextEdit()
            self.notes_input.setPlaceholderText("Optional task notes")
            self.notes_input.setMaximumHeight(90)
            form.addRow("Notes", self.notes_input)
        layout.addLayout(form)
        helper = QLabel("Local calendar only. No invitation or email will be sent.")
        helper.setStyleSheet("color: #617184;")
        helper.setWordWrap(True)
        layout.addWidget(helper)
        if self.edit_record is not None:
            original = self.edit_record
            self.title_input.setText(str(original.get("title") or ""))
            self.notes_input.setPlainText(str(original.get("notes") or ""))
            if original.get("due_at"):
                stamp = datetime.fromisoformat(str(original["due_at"]).replace(
                    "Z", "+00:00")).astimezone(TZ)
                self.date_input.setDate(QDate(stamp.year, stamp.month, stamp.day))
                self.due_input.setTime(QTime(stamp.hour, stamp.minute))
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("Save changes" if self.edit_record else "Save")
        self.save_button.setObjectName("enkyronCalendarSave")
        self.save_button.clicked.connect(self._validated_accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

    def _validated_accept(self):
        try:
            self.build_payload()
        except ValueError as exc:
            QMessageBox.warning(self, "Check entry", str(exc))
            return
        self.accept()

    def build_payload(self):
        title = self.title_input.text().strip()
        if not title:
            raise ValueError("Title is required.")
        day = self.date_input.date()
        if self.kind == "task":
            notes = self.notes_input.toPlainText()
            if len(notes) > 4000:
                raise ValueError("Task notes must contain at most 4000 characters.")
            return {
                "title": title,
                "due_at": (None if self.edit_record is not None and
                           not self.has_due_date.isChecked() else
                           _utc_string(_local_datetime(day, self.due_input.time()))),
                "notes": notes
            }
        starts = _local_datetime(day, self.start_input.time())
        ends = _local_datetime(day, self.end_input.time())
        if ends <= starts:
            raise ValueError("End time must be after start time.")
        return {"title": title, "starts_at": _utc_string(starts),
                "ends_at": _utc_string(ends), "timezone": "Europe/London",
                "location": self.location_input.text(),
                "notes": self.notes_input.toPlainText()[:4000]}


class CalendarReminders(QDialog):
    """One non-modal reminder list. No calendar writes or external notifications."""

    waitChanged = Signal()

    def __init__(self, calendar, bridge, settings=None):
        super().__init__(calendar)
        self.calendar_view = calendar
        self.bridge = bridge
        self.settings = settings if settings is not None else QSettings("AgentRiskLayer", "ENKYRON")
        self.settings.beginGroup("Calendar/Reminders")
        self.sequence = 0
        self.active = {}
        self.stopped = False
        self.setWindowTitle("ENKYRON · Reminders")
        self.resize(550, 325)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        self.status = QLabel("Checking reminders…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.listing = QListWidget()
        self.listing.setAccessibleName("Due tasks and upcoming appointments")
        self.listing.setStyleSheet(
            "QListWidget {background:white; border:1px solid #d3e1e8; border-radius:6px;}"
            "QListWidget::item {padding:9px 7px; border-bottom:1px solid #e5edf1;}"
            "QListWidget::item:selected {background:#deeff7; color:#173d55; border-left:3px solid #176c7b;}")
        self.listing.itemDoubleClicked.connect(lambda *_: self.open_item())
        layout.addWidget(self.listing)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.open_button = QPushButton("Open")
        self.open_button.clicked.connect(self.open_item)
        actions.addWidget(self.open_button)
        actions.addStretch()
        self.delay = QComboBox()
        self.delay.setAccessibleName("Snooze duration")
        for name, minutes in (("5 minutes", 5), ("10 minutes", 10), ("15 minutes", 15),
                              ("30 minutes", 30), ("1 hour", 60), ("1 day", 1440)):
            self.delay.addItem(name, minutes)
        self.delay.setCurrentIndex(1)
        actions.addWidget(self.delay)
        self.snooze = QPushButton("Snooze")
        self.snooze.clicked.connect(lambda: self.resolve(self.delay.currentData()))
        actions.addWidget(self.snooze)
        self.dismiss = QPushButton("Dismiss")
        self.dismiss.setToolTip("Stop this reminder without completing the task")
        self.dismiss.clicked.connect(lambda: self.resolve(0))
        actions.addWidget(self.dismiss)
        for button in (self.open_button, self.dismiss, self.snooze):
            button.setAutoDefault(False)
        self.popups = QCheckBox("Show reminders automatically while ENKYRON is running")
        self.popups.setChecked(self.settings.value("popups", True, type=bool))
        self.popups.toggled.connect(lambda value: self.settings.setValue("popups", value))
        layout.addWidget(self.popups)
        calendar.reminder_button.clicked.connect(self.reveal)
        calendar.reminder_button.show()
        self.timer = QTimer(self)
        self.timer.setInterval(60000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.startup = QTimer(self)
        self.startup.setSingleShot(True)
        self.startup.timeout.connect(self.refresh)
        self.startup.start(2000)
        self.render()

    def wait_status(self, mailbox, draft_id):
        return self.settings.value(f"waiting/{mailbox}/{draft_id}", "", type=str)

    def stop_wait(self, mailbox, draft_id, reason):
        if (mailbox not in ("direction", "support") or not MAIL_SOURCE_UUID.fullmatch(str(draft_id))
                or reason not in ("replied", "failed", "bounced", "suppressed", "complained")
                or self.wait_status(mailbox, draft_id)):
            return
        self.settings.setValue(f"waiting/{mailbox}/{draft_id}", reason)
        for key, (_, kind, row) in list(self.active.items()):
            ref = waiting_source(row) if kind == "Task" else None
            if ref and (ref["mailbox"], ref["draft_id"]) == (mailbox, draft_id):
                del self.active[key]
        self.render()
        if not self.active:
            self.hide()
        self.waitChanged.emit()

    def check_one_wait(self, rows):
        # One read per cycle, rotating through active reminders. No task writes.
        if getattr(self, "_checking_wait", False):
            return
        refs = [ref for row in rows if (ref := waiting_source(row))
                and not self.wait_status(ref["mailbox"], ref["draft_id"])]
        if not refs:
            return
        index = getattr(self, "_wait_index", 0) % len(refs)
        self._wait_index = index + 1
        ref = refs[index]
        mailbox, draft_id = ref["mailbox"], ref["draft_id"]
        self._checking_wait = True

        def checked(data, error):
            self._checking_wait = False
            if (not self.stopped and not error and isinstance(data, dict)
                    and data.get("replied") is True and data.get("mailbox") == mailbox
                    and data.get("draft_id") == draft_id):
                self.stop_wait(mailbox, draft_id, "replied")
        self.bridge.call("mail-thread-conversation", payload={
            "draft_id": draft_id, "mailbox": mailbox, "check_reply": True}, callback=checked)

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def stop(self):
        self.stopped = True
        self.sequence += 1
        self.timer.stop()
        self.startup.stop()
        self.close()

    def refresh(self):
        if self.stopped:
            return
        self.startup.stop()
        self.sequence += 1
        sequence = self.sequence
        today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        def received(data, error):
            if self.stopped or sequence != self.sequence:
                return
            if (error or not isinstance(data, dict) or
                    not all(isinstance(data.get(k), list) for k in ("events", "tasks"))):
                self.status.setText("Calendar unavailable · Showing last known reminders. Retrying in one minute.")
                self.calendar_view.reminder_button.setText("Reminders · !")
                return
            self.update_items(data, datetime.now(TZ))
            self.check_one_wait(data.get("waiting", []))
        self.bridge.call("calendar-list", payload={
            "waiting_for_reply": True, "start": (today - timedelta(days=7)).isoformat(),
            "end": (today + timedelta(days=2)).isoformat()}, callback=received)

    def update_items(self, data, now):
        import hashlib
        epoch = now.timestamp()
        cutoff = (now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=7)).timestamp()
        for key in self.settings.childKeys():
            if key.startswith("item-") and self.settings.value(key, 0.0, type=float) < cutoff:
                self.settings.remove(key)
        items = {}
        for group, kind, field in (("tasks", "Task", "due_at"), ("events", "Appointment", "starts_at")):
            for row in data[group]:
                if not isinstance(row, dict) or not row.get("id") or row.get("completed_at"):
                    continue
                ref = waiting_source(row) if kind == "Task" else None
                if ref and self.wait_status(ref["mailbox"], ref["draft_id"]):
                    continue
                stamp = self.calendar_view._local_stamp(row.get(field))
                if not stamp or stamp.timestamp() < cutoff:
                    continue
                due = stamp.timestamp()
                if kind == "Appointment":
                    end = self.calendar_view._local_stamp(row.get("ends_at"))
                    if not end or end.timestamp() <= epoch or due > epoch + 900:
                        continue
                elif due > epoch:
                    continue
                token = f"{kind}/{row['id']}/{due}"
                key = "item-" + hashlib.sha256(token.encode()).hexdigest()
                if self.settings.value(key, 0.0, type=float) > epoch:
                    continue
                items[key] = (stamp, kind, row)
        new = items.keys() - self.active.keys()
        self.active = items
        self.render()
        if len(data["tasks"]) >= 300 or len(data["events"]) >= 500:
            self.status.setText("Calendar result limit reached. Check individual days for additional items.")
        if new and self.popups.isChecked() and not self.isVisible():
            self.show()

    def render(self):
        selected = self.current_key()
        scroll = self.listing.verticalScrollBar()
        position = scroll.value()
        self.listing.clear()
        for key, (stamp, kind, row) in sorted(self.active.items(), key=lambda pair: pair[1][0].timestamp()):
            title = " ".join(str(row.get("title") or "Untitled").split())[:200]
            item = QListWidgetItem(f"{stamp:%a %d %b · %H:%M}   {kind}   {title}")
            item.setToolTip(item.text())
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.listing.addItem(item)
            if key == selected:
                self.listing.setCurrentItem(item)
        if self.active and self.listing.currentRow() < 0:
            self.listing.setCurrentRow(0)
        scroll.setValue(position)
        for control in (self.delay, self.snooze, self.dismiss, self.open_button):
            control.setEnabled(bool(self.active))
        self.calendar_view.reminder_button.setText(
            f"Reminders ({len(self.active)})" if self.active else "Reminders")
        self.status.setText(("No reminders due. " if not self.active else "") +
                            "Tasks due since last week · Appointments 15 minutes before start · London time")

    def current_key(self):
        item = self.listing.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def open_item(self):
        item = self.active.get(self.current_key())
        if item:
            self.calendar_view._show_item_details(item[1], item[2])

    def resolve(self, minutes):
        key = self.current_key()
        if key not in self.active:
            return
        now = datetime.now(TZ).timestamp()
        # A dismissal outlives the seven-day lookback. A reschedule gets a new key.
        until = now + (minutes * 60 if minutes else 9 * 86400)
        stamp, kind, record = self.active[key]
        if minutes:
            limit = (self.calendar_view._local_stamp(record["ends_at"]) if kind == "Appointment"
                     else stamp.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=8))
            if until >= limit.timestamp():
                self.status.setText("That delay is beyond the reminder period. Choose a shorter time or dismiss.")
                return
        self.settings.setValue(key, until)
        self.settings.sync()
        del self.active[key]
        self.render()
        if not self.active:
            self.hide()


class MailCalendarView(QWidget):
    detachRequested = Signal()
    rangeRequested = Signal(dict)
    eventCreateRequested = Signal(dict)
    taskCreateRequested = Signal(dict)
    taskCompleteRequested = Signal(dict)
    taskUpdateRequested = Signal(dict)
    sourceMailRequested = Signal(dict)
    companyFollowupRequested = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dialogs = []
        self._task_editors = {}
        self._pending_task_updates = {}
        self._focus_saved_task_id = None
        self.task_rows = []
        self.event_rows = []
        self.crm_followup_rows = []
        self._agenda_records = []
        self._window_start = None
        self._window_end = None
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        top = QHBoxLayout()
        title = QLabel("Calendar")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        top.addWidget(title)
        top.addStretch()
        self.previous_button = QPushButton("◀")
        self.previous_button.setObjectName("enkyronCalendarPrevious")
        self.previous_button.setToolTip("Previous day, week or month")
        self.previous_button.clicked.connect(lambda: self._move_period(-1))
        top.addWidget(self.previous_button)
        self.today_button = QPushButton("Today")
        self.today_button.setObjectName("enkyronCalendarToday")
        self.today_button.clicked.connect(self._go_today)
        top.addWidget(self.today_button)
        self.next_button = QPushButton("▶")
        self.next_button.setObjectName("enkyronCalendarNext")
        self.next_button.setToolTip("Next day, week or month")
        self.next_button.clicked.connect(lambda: self._move_period(1))
        top.addWidget(self.next_button)
        self.view_picker = QComboBox()
        self.view_picker.setObjectName("enkyronCalendarViewMode")
        for label, key in (("Day", "day"), ("Week", "week"), ("Month", "month")):
            self.view_picker.addItem(label, key)
        self.view_picker.setCurrentIndex(2)  # Preserve the existing month overview.
        self.view_picker.currentIndexChanged.connect(self.request_range)
        top.addWidget(self.view_picker)
        self.detach_button = QPushButton("Open in window")
        self.detach_button.setObjectName("enkyronCalendarDetach")
        self.detach_button.clicked.connect(self.detachRequested.emit)
        top.addWidget(self.detach_button)
        self.add_event_button = QPushButton("New appointment")
        self.add_event_button.clicked.connect(lambda: self.open_editor("event"))
        self.add_task_button = QPushButton("New task")
        self.add_task_button.clicked.connect(lambda: self.open_editor("task"))
        top.addWidget(self.add_event_button)
        top.addWidget(self.add_task_button)
        root.addLayout(top)
        self.status = QLabel("Your appointments and tasks are stored locally.")
        self.status.setStyleSheet("color: #5f7182;")
        status_line = QHBoxLayout()
        status_line.addWidget(self.status, 1)
        self.reminder_button = QPushButton("Reminders")
        self.reminder_button.hide()
        status_line.addWidget(self.reminder_button)
        root.addLayout(status_line)
        self.period_label = QLabel()
        self.period_label.setObjectName("enkyronCalendarVisiblePeriod")
        self.period_label.setStyleSheet("font-weight: 600; color: #20354a;")
        root.addWidget(self.period_label)
        content = QHBoxLayout()
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setObjectName("enkyronCalendarMonth")
        self.calendar.setMaximumWidth(420)
        self.calendar.selectionChanged.connect(self._date_changed)
        self.calendar.clicked.connect(self._date_clicked)
        self.calendar.currentPageChanged.connect(self._page_changed)
        content.addWidget(self.calendar, 1)
        right = QVBoxLayout()
        self.month_grid = QTableWidget(6, 7)
        self.month_grid.setObjectName("enkyronCalendarMonthGrid")
        self.month_grid.setHorizontalHeaderLabels(
            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        self.month_grid.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.month_grid.verticalHeader().hide()
        self.month_grid.verticalHeader().setDefaultSectionSize(66)
        self.month_grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.month_grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.month_grid.cellClicked.connect(self._open_month_day)
        right.addWidget(self.month_grid, 2)
        self.agenda_table = QTableWidget(0, 4)
        self.agenda_table.setObjectName("enkyronCalendarAgenda")
        self.agenda_table.setHorizontalHeaderLabels(["Date", "Time", "Type", "Item"])
        self.agenda_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch)
        self.agenda_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.agenda_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.agenda_table.cellDoubleClicked.connect(
            lambda r, _c: self.open_agenda_details(r))
        right.addWidget(self.agenda_table, 2)
        self.tabs = QTabWidget()
        self.events_table = QTableWidget(0, 3)
        self.events_table.setHorizontalHeaderLabels(["When", "Appointment", "Location"])
        self.events_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        self.events_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.events_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tasks_table = QTableWidget(0, 4)
        self.tasks_table.setHorizontalHeaderLabels(["Due", "Task", "Status", "Notes"])
        self.tasks_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        self.tasks_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch)
        self.tasks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tasks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tasks_table.cellDoubleClicked.connect(
            lambda row, _col: self.open_task_details(row)
        )
        self.events_table.cellDoubleClicked.connect(
            lambda r, _c: self.open_appointment_details(r))
        self.tabs.addTab(self.events_table, "Appointments")
        self.tabs.addTab(self.tasks_table, "Tasks")
        right.addWidget(self.tabs, 1)
        self.complete_task_button = QPushButton("Mark selected task complete")
        self.complete_task_button.clicked.connect(
            lambda: self.complete_task_row(self.tasks_table.currentRow()))
        self.complete_task_button.setVisible(False)
        self.tabs.currentChanged.connect(
            lambda i: self.complete_task_button.setVisible(i == 1))
        right.addWidget(self.complete_task_button)
        content.addLayout(right, 2)
        root.addLayout(content, 1)

    def _window(self):
        day = self.calendar.selectedDate()
        mode = self.view_picker.currentData()
        if mode == "day":
            first, last = day, day.addDays(1)
        elif mode == "week":
            first = day.addDays(1 - day.dayOfWeek())  # Monday, Europe/London.
            last = first.addDays(7)
        else:
            first = QDate(day.year(), day.month(), 1)
            last = first.addMonths(1)
        return (_local_datetime(first, QTime(0, 0)),
                _local_datetime(last, QTime(0, 0)))

    def _set_date_without_switching_view(self, day):
        self.calendar.blockSignals(True)
        try:
            self.calendar.setSelectedDate(day)
        finally:
            self.calendar.blockSignals(False)
        self.request_range()

    def _go_today(self):
        self._set_date_without_switching_view(QDate.currentDate())

    def _move_period(self, amount):
        day = self.calendar.selectedDate()
        mode = self.view_picker.currentData()
        if mode == "month":
            day = day.addMonths(amount)
        else:
            day = day.addDays(amount * (7 if mode == "week" else 1))
        self._set_date_without_switching_view(day)

    def _date_changed(self):
        # Selecting a day opens that day, rather than retaining a whole-month list.
        if self.view_picker.currentData() == "month":
            self.view_picker.setCurrentIndex(0)
        else:
            self.request_range()

    def _date_clicked(self, _date):
        # Also handle clicking the already-selected day (no selectionChanged).
        if self.view_picker.currentData() == "month":
            self.view_picker.setCurrentIndex(0)

    def _page_changed(self, year, month):
        day = self.calendar.selectedDate()
        if day.year() != year or day.month() != month:
            shown = QDate(year, month, 1)
            target = QDate(year, month, min(day.day(), shown.daysInMonth()))
            self._set_date_without_switching_view(target)

    def request_range(self, *_ignored):
        start, end = self._window()
        self._window_start, self._window_end = start, end
        mode = self.view_picker.currentData()
        if mode == "day":
            label = start.strftime("%A %d %B %Y")
        elif mode == "week":
            label = start.strftime("Week of %d %B") + " – " + (
                end - timedelta(days=1)).strftime("%d %B %Y")
        else:
            label = start.strftime("%B %Y")
        self.period_label.setText(label)
        self.month_grid.setVisible(mode == "month")
        self.agenda_table.setVisible(mode != "month")
        # Do not display the previous date's tasks while a new query is pending.
        self.agenda_table.setRowCount(0)
        self._agenda_records = []
        self.events_table.setRowCount(0)
        self.tasks_table.setRowCount(0)
        self.event_rows, self.task_rows, self.crm_followup_rows = [], [], []
        self.status.setText("Loading " + mode + " agenda…")
        self.rangeRequested.emit({
            "start": _utc_string(start), "end": _utc_string(end)
        })

    @staticmethod
    def _crm_followup_day(record):
        """Validate a canonical CRM date and IDs; never invent a time of day."""
        if not isinstance(record, dict) or record.get("status") != "open":
            return None
        pattern = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
        if (not isinstance(record.get("id"), str)
                or re.fullmatch(pattern, record["id"], re.I) is None
                or not isinstance(record.get("company_id"), str)
                or re.fullmatch(pattern, record["company_id"], re.I) is None
                or not isinstance(record.get("action_text"), str)
                or not record["action_text"].strip()
                or not isinstance(record.get("due_date"), str)
                or re.fullmatch(r"\d{4}-\d{2}-\d{2}",
                                record["due_date"]) is None):
            return None
        due = QDate.fromString(record["due_date"], "yyyy-MM-dd")
        return date(due.year(), due.month(), due.day()) if due.isValid() else None

    @staticmethod
    def _local_stamp(value):
        if not value:
            return None
        try:
            stamp = (value if isinstance(value, datetime) else
                     datetime.fromisoformat(str(value).replace("Z", "+00:00")))
            return stamp.astimezone(TZ) if stamp.tzinfo else None
        except (ValueError, TypeError, OverflowError):
            return None

    def _month_grid_start(self):
        selected = self.calendar.selectedDate()
        first = QDate(selected.year(), selected.month(), 1)
        return first.addDays(1 - first.dayOfWeek())

    def _open_month_day(self, row, column):
        if self.view_picker.currentData() != "month":
            return
        selected = self.calendar.selectedDate()
        clicked = self._month_grid_start().addDays(row * 7 + column)
        if clicked.month() != selected.month() or clicked.year() != selected.year():
            return
        self.calendar.blockSignals(True)
        try:
            self.calendar.setSelectedDate(clicked)
        finally:
            self.calendar.blockSignals(False)
        self.view_picker.setCurrentIndex(0)  # One fresh request for the clicked day.

    def _show_month_grid(self):
        selected = self.calendar.selectedDate()
        start = self._month_grid_start()
        by_day = {}
        for event in self.event_rows:
            stamp = self._local_stamp(event.get("starts_at"))
            if stamp:
                by_day.setdefault(stamp.date(), []).append(
                    stamp.strftime("%H:%M") + " " + str(event.get("title") or ""))
        for task in self.task_rows:
            stamp = self._local_stamp(task.get("due_at"))
            if stamp:
                by_day.setdefault(stamp.date(), []).append(
                    ("✓ " if task.get("completed_at") else "□ ")
                    + stamp.strftime("%H:%M") + " " + str(task.get("title") or ""))
        for followup in self.crm_followup_rows:
            due = self._crm_followup_day(followup)
            if due:
                by_day.setdefault(due, []).append(
                    "CRM · " + str(followup.get("action_text") or "")[:70])
        for row in range(6):
            for column in range(7):
                day = start.addDays(row * 7 + column)
                entries = by_day.get(date(day.year(), day.month(), day.day()), [])
                if day.month() != selected.month() or day.year() != selected.year():
                    label = ""
                else:
                    label = str(day.day())
                    if entries:
                        label += "\n" + "\n".join(entries[:2])
                        if len(entries) > 2:
                            label += "\n+{} more".format(len(entries) - 2)
                item = QTableWidgetItem(label)
                if entries:
                    item.setToolTip("\n".join(entries))
                self.month_grid.setItem(row, column, item)

    def show_data(self, data):
        if not isinstance(data, dict):
            return
        start, end = self._window()
        mode = self.view_picker.currentData()
        self.event_rows = []
        for record in data.get("events") or []:
            if not isinstance(record, dict):
                continue
            begins = self._local_stamp(record.get("starts_at"))
            finishes = self._local_stamp(record.get("ends_at"))
            if begins and begins < end and (finishes > start if finishes else begins >= start):
                self.event_rows.append(record)
        self.task_rows = []
        for record in data.get("tasks") or []:
            if not isinstance(record, dict):
                continue
            due = self._local_stamp(record.get("due_at"))
            if (due and start <= due < end) or (due is None and
                    record.get("due_at") is None and mode == "month"):
                self.task_rows.append(record)
        self.crm_followup_rows = []
        for record in data.get("company_followups") or []:
            due = self._crm_followup_day(record)
            if due is not None and start.date() <= due < end.date():
                self.crm_followup_rows.append(record)
        self.events_table.setRowCount(len(self.event_rows))
        agenda = []
        for index, entry in enumerate(self.event_rows):
            stamp = self._local_stamp(entry.get("starts_at"))
            when = stamp.strftime("%d %b %H:%M") if stamp else ""
            for col, value in enumerate([when, entry.get("title") or "",
                                         entry.get("location") or ""]):
                self.events_table.setItem(index, col, QTableWidgetItem(str(value)))
            if stamp:
                agenda.append((stamp, "Appointment", str(entry.get("title") or ""), entry))
        self.tasks_table.setRowCount(len(self.task_rows))
        for index, entry in enumerate(self.task_rows):
            stamp = self._local_stamp(entry.get("due_at"))
            when = stamp.strftime("%d %b %H:%M") if stamp else "No due date"
            notes = str(entry.get("notes") or "")
            preview = " ".join(notes.split())[:160]
            for col, value in enumerate([when, entry.get("title") or "",
                                         "Done" if entry.get("completed_at") else "Open",
                                         preview]):
                item = QTableWidgetItem(str(value))
                if col == 3 and notes:
                    item.setToolTip(notes)
                self.tasks_table.setItem(index, col, item)
            agenda.append((stamp, "Task", str(entry.get("title") or ""), entry))
        for followup in self.crm_followup_rows:
            due = self._crm_followup_day(followup)
            label = (str(followup.get("company_name") or "CRM company")[:75]
                     + " · " + followup["action_text"][:200])
            agenda.append((due, "CRM follow-up", label, followup))
        # A CRM DATE has no fabricated clock time; sorting must safely combine
        # date-only follow-ups with offset-aware appointments and tasks.
        agenda.sort(key=lambda row: (
            row[0] is None,
            row[0].isoformat()[:10] if row[0] is not None else "9999-12-31",
            row[0].isoformat()[11:] if isinstance(row[0], datetime) else "",
            row[1], row[2]))
        display_rows = []
        if mode == "week":
            # Seven visible days, including days with nothing scheduled.
            for offset in range(7):
                target = (start + timedelta(days=offset)).date()
                on_day = [row for row in agenda if row[0] and
                          (row[0].date() if isinstance(row[0], datetime)
                           else row[0]) == target]
                if on_day:
                    display_rows.extend(on_day)
                else:
                    display_rows.append((target, "", "No items", None))
        else:
            display_rows = agenda
        self.agenda_table.setRowCount(len(display_rows))
        self._agenda_records = [
            (kind, record) for _, kind, _, record in display_rows]
        for index, (stamp, kind, title, _record) in enumerate(display_rows):
            if isinstance(stamp, datetime):
                date_text, time_text = stamp.strftime("%a %d %b"), stamp.strftime("%H:%M")
            elif isinstance(stamp, date):
                date_text, time_text = stamp.strftime("%a %d %b"), ""
            else:
                date_text, time_text = "Unscheduled", ""
            for col, value in enumerate((date_text, time_text, kind, title)):
                self.agenda_table.setItem(index, col, QTableWidgetItem(value))
        if mode == "month":
            self._show_month_grid()
        crm_status = (
            "CRM follow-ups unavailable (schema 105 required)"
            if data.get("company_followups_available") is False else
            "{} CRM follow-up(s) · read-only{}".format(
                len(self.crm_followup_rows),
                " · first 200 only" if data.get("company_followups_more") else "")
        )
        self.status.setText(
            "{} appointment(s) · {} task(s) · {} · {} view · Stored in ENKYRON.".format(
                len(self.event_rows), len(self.task_rows), crm_status,
                mode.capitalize())
        )
        focus_id = self._focus_saved_task_id
        self._focus_saved_task_id = None
        if focus_id is not None:
            matching = next(
                (index for index, row in enumerate(self.task_rows)
                 if row.get("id") == focus_id), None)
            if matching is not None:
                self.tasks_table.selectRow(matching)
                cell = self.tasks_table.item(matching, 1)
                if cell is not None:
                    self.tasks_table.scrollToItem(cell)
                self.status.setText(
                    "Saved task selected · " + self.status.text())
            else:
                self.status.setText(
                    "The saved task was not in this Calendar page. "
                    "It still exists; refresh or search other periods.")

    def open_editor(self, kind, prefill=None, edit_record=None, details_dialog=None):
        chosen_date = (QDate.currentDate() if prefill is not None
                       else self.calendar.selectedDate())
        if kind == "task" and isinstance(prefill, dict) and "wait_days" in prefill:
            day = datetime.now(TZ).date() + timedelta(days=prefill["wait_days"] or 1)
            chosen_date = QDate(day.year, day.month, day.day)
        dialog = CalendarEntryDialog(chosen_date, kind, edit_record=edit_record)
        if kind in ("task", "event") and isinstance(prefill, dict):
            dialog.title_input.setText(
                str(prefill.get("title") or "")[:200])
            dialog.notes_input.setPlainText(
                str(prefill.get("notes") or "")[:4000])
        self._dialogs.append(dialog)
        def submit():
            try:
                payload = dialog.build_payload()
            except ValueError as exc:
                QMessageBox.warning(dialog, "Check entry", str(exc))
                return
            if kind == "event":
                self.eventCreateRequested.emit(payload)
            else:
                self.taskCreateRequested.emit(payload)
        if edit_record is None:
            dialog.accepted.connect(submit)
        else:
            task_id = edit_record.get("id")
            if task_id in self._task_editors:
                self._dialogs.remove(dialog)
                dialog.deleteLater()
                existing = self._task_editors[task_id]
                existing.raise_()
                existing.activateWindow()
                return
            self._task_editors[task_id] = dialog
            dialog.save_button.clicked.disconnect()

            def save_changes():
                try:
                    values = dialog.build_payload()
                except ValueError as exc:
                    QMessageBox.warning(dialog, "Check task", str(exc))
                    return
                old_ref = parse_task_mail_source(edit_record.get("notes"))
                if old_ref is not None and old_ref != parse_task_mail_source(values["notes"]):
                    answer = QMessageBox.question(
                        dialog, "Change Mail source reference",
                        "The saved Mail reference was changed or removed. "
                        "Continue with this explicit change?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No)
                    if answer != QMessageBox.StandardButton.Yes:
                        return
                payload = {"id": task_id, **values, "expected": {
                    "title": edit_record.get("title"),
                    "due_at": edit_record.get("due_at"),
                    "notes": edit_record.get("notes") or "",
                    "completed_at": edit_record.get("completed_at")
                }}
                dialog.save_button.setEnabled(False)
                dialog.save_button.setText("Saving…")
                self._pending_task_updates[task_id] = (dialog, details_dialog)
                self.taskUpdateRequested.emit(payload)

            dialog.save_button.clicked.connect(save_changes)
            dialog.finished.connect(
                lambda _result, tid=task_id: self._task_editors.pop(tid, None))
        dialog.finished.connect(lambda _result: self._dialogs.remove(dialog)
                                if dialog in self._dialogs else None)
        dialog.show()
        dialog.raise_()

    def finish_task_update(self, task_id, fresh_record=None, error=None):
        pending = self._pending_task_updates.pop(task_id, None)
        if pending is None:
            return
        editor, details_dialog = pending
        if error is not None:
            editor.save_button.setText("Refresh before retrying")
            QMessageBox.warning(
                editor, "Edit task", str(error) +
                "\nThe editor remains open. Verify the task in Calendar "
                "before attempting another save.")
            return
        editor.accept()
        if details_dialog is not None:
            details_dialog.accept()
        self._show_item_details("Task", fresh_record)

    def reveal_saved_task(self, task):
        """Navigate to the persisted task's due month, then select its exact ID."""
        if not isinstance(task, dict):
            return False
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id:
            return False
        stamp = self._local_stamp(task.get("due_at"))
        if task.get("due_at") is not None and stamp is None:
            return False
        day = (QDate(stamp.year, stamp.month, stamp.day)
               if stamp else QDate.currentDate())
        self._focus_saved_task_id = task_id
        self.calendar.blockSignals(True)
        try:
            self.calendar.setSelectedDate(day)
        finally:
            self.calendar.blockSignals(False)
        self.view_picker.blockSignals(True)
        try:
            self.view_picker.setCurrentIndex(2)  # Month shows undated tasks too.
        finally:
            self.view_picker.blockSignals(False)
        self.tabs.setCurrentIndex(1)  # Tasks, never silently mark complete.
        self.request_range()
        return True

    def open_task_details(self, row):
        if 0 <= row < len(self.task_rows):
            self._show_item_details("Task", self.task_rows[row])

    def open_appointment_details(self, row):
        if 0 <= row < len(self.event_rows):
            self._show_item_details("Appointment", self.event_rows[row])

    def open_agenda_details(self, row):
        if 0 <= row < len(self._agenda_records):
            kind, record = self._agenda_records[row]
            if kind in ("Task", "Appointment") and isinstance(record, dict):
                self._show_item_details(kind, record)
            elif kind == "CRM follow-up" and self._crm_followup_day(record):
                # Open the canonical CRM follow-up, never create a Calendar task.
                self.companyFollowupRequested.emit(
                    record["company_id"], record["id"])

    def _show_item_details(self, kind, record):
        dialog = QDialog(None)
        dialog.setWindowTitle("ENKYRON · " + kind + " details")
        dialog.setObjectName("enkyronCalendarDetails")
        dialog.resize(570, 420)
        layout = QVBoxLayout(dialog)

        stamp = self._local_stamp(record.get(
            "due_at" if kind == "Task" else "starts_at"))
        when = stamp.strftime("%d %B %Y, %H:%M") if stamp else "Unscheduled"

        fields = [
            ("Title", record.get("title") or ""),
            ("Due" if kind == "Task" else "Starts", when),
            ("Status", "Done" if record.get("completed_at") else "Open")
            if kind == "Task" else
            ("Location", record.get("location") or "")
        ]

        for title, value in fields:
            label = QLabel(str(value))
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(QLabel(title))
            layout.addWidget(label)

        layout.addWidget(QLabel("Notes"))

        notes = QPlainTextEdit(dialog)
        notes.setObjectName("enkyronCalendarDetailsNotes")
        notes.setReadOnly(True)
        notes.setPlainText(str(record.get("notes") or ""))
        layout.addWidget(notes, 1)

        if kind == "Task":
            edit = QPushButton("Edit task")
            edit.setObjectName("enkyronTaskEdit")
            edit.clicked.connect(lambda: self.open_editor(
                "task", edit_record=record, details_dialog=dialog))
            layout.addWidget(edit)
        reference = parse_task_mail_source(record.get("notes"))
        if reference is not None:
            source_button = QPushButton("Open source email")
            source_button.setObjectName("enkyronTaskOpenSourceMail")
            source_button.setToolTip(
                "Read the exact referenced message from ENKYRON Mail")
            source_button.clicked.connect(
                lambda _checked=False, ref=reference:
                self.sourceMailRequested.emit(ref))
            layout.addWidget(source_button)

        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)

        self._dialogs.append(dialog)
        dialog.finished.connect(
            lambda _: self._dialogs.remove(dialog)
            if dialog in self._dialogs else None)

        dialog.show()

    def complete_task_row(self, index):
        if index<0 or index>=len(self.task_rows):
            return
        self.confirm_completion(self.task_rows[index])

    def confirm_completion(self, task):
        if task.get("completed_at") or not task.get("id"):
            return
        response=QMessageBox.question(self, "Complete task",
            "Mark this task complete?",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if response==QMessageBox.StandardButton.Yes:
            self.taskCompleteRequested.emit({"id":task["id"],"completed":True})

    def close_editors(self):
        self._pending_task_updates.clear()
        self._task_editors.clear()
        for dialog in list(self._dialogs):
            dialog.close()
        self._dialogs.clear()


class DayList(QListWidget):
    """Accept only internal sources. A drop prepares an editor, never a write."""

    def __init__(self, panel, kind):
        super().__init__(panel)
        self.panel = panel
        self.kind = kind
        self.setAccessibleName(kind + "s today")
        self.setDragDropMode(self.DragDropMode.DragDrop)
        self.setDragEnabled(kind == "Task")
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setAcceptDrops(True)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.itemActivated.connect(self.open_details)

    def mimeData(self, items):
        # Never export task notes through the default Qt model MIME format.
        mime = QMimeData()
        if self.kind == "Task" and len(items) == 1:
            mime.setData("application/x-enkyron-day-task", b"1")
        return mime

    def open_details(self, item):
        record = item.data(Qt.ItemDataRole.UserRole)
        if record:
            self.panel.calendar._show_item_details(self.kind, record)

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        record = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not record or self.kind != "Task":
            return
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        schedule = menu.addAction("Schedule in Calendar…")
        schedule.triggered.connect(lambda: self.panel.calendar.open_editor(
            "event", prefill=dict(title=record.get("title"), notes=record.get("notes"))))
        done = menu.addAction("Mark complete…")
        done.triggered.connect(lambda: self.panel.calendar.confirm_completion(record))
        menu.popup(event.globalPos())

    def _accept(self, event):
        if (event.possibleActions() & Qt.DropAction.CopyAction
                and self.panel.prefill(event.source(), self.kind)):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return True
        event.ignore()
        return False

    def dragEnterEvent(self, event):
        self._accept(event)

    def dragMoveEvent(self, event):
        self._accept(event)

    def dropEvent(self, event):
        if self._accept(event):
            self.panel.prepare(event.source(), self.kind)


class MailDayPanel(QWidget):
    """Read the current London day independently of Calendar navigation."""

    def __init__(self, mail, calendar, bridge):
        super().__init__()
        self.mail, self.calendar, self.bridge = mail, calendar, bridge
        self.sequence = 0
        self.setMinimumWidth(236)
        self.resize(292, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 4, 4, 4)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-weight:bold;color:#146b7b;")
        top = QHBoxLayout()
        top.addWidget(self.status, 1)
        reload_button = QToolButton()
        reload_button.setText("↻")
        reload_button.setAccessibleName("Refresh My Day")
        reload_button.clicked.connect(self.refresh)
        top.addWidget(reload_button)
        layout.addLayout(top)
        self.events = DayList(self, "Appointment")
        self.tasks = DayList(self, "Task")
        for target, title, kind in ((self.events, "Calendar", "event"), (self.tasks, "Tasks", "task")):
            header = QHBoxLayout()
            header.addWidget(QLabel(title), 1)
            add = QToolButton()
            add.setText("+")
            add.setAccessibleName("New " + target.kind.lower())
            add.setToolTip(add.accessibleName())
            add.clicked.connect(lambda checked=False, key=kind: calendar.open_editor(key, prefill={}))
            header.addWidget(add)
            layout.addLayout(header)
            layout.addWidget(target, 1)
        self.wait_status = lambda mailbox, draft_id: ""
        self.wait_header = QLabel("Waiting for reply")
        self.waiting = DayList(self, "Task")
        self.waiting.setAccessibleName("Waiting for reply")
        self.waiting.setDragDropMode(self.waiting.DragDropMode.NoDragDrop)
        self.waiting.setAcceptDrops(False)
        layout.addWidget(self.wait_header)
        layout.addWidget(self.waiting, 1)
        help_text = QLabel("Drag a conversation here, or drag a task to Calendar to schedule it.")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.setStyleSheet("QListWidget {border:1px solid #d8e2ea;border-radius:6px;}"
                           "QListWidget::item {padding:8px;border-bottom:1px solid #edf2f6;}"
                           "QToolButton {padding:3px 8px;}")
        self.timer = QTimer(self)
        self.timer.setInterval(300000)
        self.timer.timeout.connect(self.refresh)

    def prefill(self, source, kind):
        if source is self.tasks and kind == "Appointment":
            item = self.tasks.currentItem()
            record = item.data(Qt.ItemDataRole.UserRole) if item and item.isSelected() else None
            if record:
                return dict(title=record.get("title"), notes=record.get("notes"))
        if source is not self.mail.thread_list or self.mail._grouping:
            return None
        selected = source.selectedItems()
        if len(selected) != 1 or selected[0].isHidden():
            return None
        row = selected[0]
        index = row.data(Qt.ItemDataRole.UserRole + 2)
        if not isinstance(index, int) or not 0 <= index < len(self.mail.items):
            return None
        record = self.mail.items[index]
        box, thread = record.get("mailbox") or self.mail.selected_mailbox, record.get("id")
        if (box not in self.mail._mailboxes or not isinstance(thread, str)
                or not MAIL_SOURCE_UUID.fullmatch(thread)
                or row.data(Qt.ItemDataRole.UserRole) != (box, thread)
                or row.data(Qt.ItemDataRole.UserRole + 1) in ("drafts", "sent", "hidden")):
            return None
        return mail_entry_prefill(box, thread, record.get("subject"), kind == "Appointment")

    def prepare(self, source, kind):
        values = self.prefill(source, kind)
        if values:
            self.calendar.open_editor("event" if kind == "Appointment" else "task", prefill=values)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        self.sequence += 1
        self.events.clear()
        self.tasks.clear()
        self.waiting.clear()
        super().hideEvent(event)

    def refresh(self):
        if not self.isVisible():
            return
        self.sequence += 1
        sequence = self.sequence
        start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        self.status.setText("Loading My Day…")
        self.events.clear()
        self.tasks.clear()
        self.waiting.clear()

        def received(data, error):
            if sequence != self.sequence or not self.isVisible():
                return
            if (error or not isinstance(data, dict)
                    or not all(isinstance(data.get(k), list) for k in ("events", "tasks"))):
                self.status.setText("Calendar unavailable")
                return
            self.status.setText(start.strftime("Today · %a %d %b"))
            count = 0
            for row in data.get("waiting", []):
                ref = waiting_source(row)
                if not ref or row.get("completed_at"):
                    continue
                stamp = self.calendar._local_stamp(row.get("due_at"))
                if not stamp:
                    continue
                reason = self.wait_status(ref["mailbox"], ref["draft_id"])
                if reason:
                    continue
                overdue = stamp < datetime.now(TZ)
                label = ("Overdue · " if overdue else "") + stamp.strftime("%d %b %H:%M")
                item = QListWidgetItem(label + "\n" + ref["recipient"] + "\n" + ref["subject"])
                item.setData(Qt.ItemDataRole.UserRole, row)
                item.setToolTip("Open task to edit, complete or view the original email")
                if overdue:
                    item.setForeground(Qt.GlobalColor.darkRed)
                self.waiting.addItem(item)
                count += 1
            self.wait_header.setText(f"Waiting for reply ({count})" + (" · first 300" if data.get("waiting_more") else ""))
            if data.get("waiting_unavailable"):
                self.waiting.addItem("Reply tracking unavailable")
            elif not count:
                self.waiting.addItem("No active reply reminders")
            for target, key, field, empty in (
                    (self.events, "events", "starts_at", "No appointments today"),
                    (self.tasks, "tasks", "due_at", "No open tasks due today")):
                entries = []
                for row in data[key]:
                    if not isinstance(row, dict) or row.get("completed_at"):
                        continue
                    if key == "tasks" and waiting_source(row) and "waiting" in data and not data.get("waiting_more"):
                        continue
                    stamp = self.calendar._local_stamp(row.get(field))
                    finish = self.calendar._local_stamp(row.get("ends_at")) if key == "events" else None
                    if stamp and stamp < end and (stamp >= start or (finish and finish > start)):
                        entries.append((stamp, row))
                for stamp, row in sorted(entries, key=lambda pair: pair[0]):
                    when = stamp.strftime("%H:%M") if stamp >= start else "Ongoing"
                    title = " ".join(str(row.get("title") or "Untitled").split())[:200]
                    item = QListWidgetItem(when + "   " + title)
                    item.setData(Qt.ItemDataRole.UserRole, row)
                    target.addItem(item)
                if not entries:
                    item = QListWidgetItem(empty)
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                    target.addItem(item)
        self.bridge.call("calendar-list", payload={"waiting_for_reply": True, "start": start.isoformat(),
                                                 "end": end.isoformat()}, callback=received)


def mail_entry_prefill(mailbox, thread_id, subject, appointment=False):
    subject = " ".join(str(subject or "").split())[:150] or "Mail conversation"
    notes = ("Source: ENKYRON Mail conversation (local reference only)\n"
             f"Mailbox: {mailbox}\nThread ID: {thread_id}\nSubject: {subject}\n\n"
             + ("Agenda:\n" if appointment else "Follow-up instructions:\n"))
    return {"title": subject if appointment else "Follow up: " + subject, "notes": notes}
