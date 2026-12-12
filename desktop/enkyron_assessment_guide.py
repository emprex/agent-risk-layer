"""One ticket-centric navigation surface; no independent assessment authority."""
import re
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QDialog,
    QLineEdit, QComboBox, QPlainTextEdit, QCheckBox, QMessageBox,
)
if __package__:
    from .enkyron_assessment_guide_state import intake_step, after_crm, scope_step
    from .enkyron_t05_dialog import T05QualificationDialog
    from .enkyron_control_review import needs_first_review
else:
    from enkyron_assessment_guide_state import intake_step, after_crm, scope_step
    from enkyron_t05_dialog import T05QualificationDialog
    from enkyron_control_review import needs_first_review


class AssessmentGuide(QWidget):
    """Route to existing human gates and verified canonical readbacks."""

    def __init__(self, workspace):
        super().__init__(workspace)
        self.workspace = workspace
        self.ticket = None
        self.triage = {}
        self.operator = None
        self.generation = 0
        self.action = None
        self.crm_dialog = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel("Assessment preparation: select a ticket.")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.button = QPushButton("Continue assessment")
        self.button.setToolTip("Resume the next pending step from the recorded assessment. "
                               "Manual applicability review is a separate tool.")
        self.button.setObjectName("primary")
        self.button.clicked.connect(self.advance)
        self.button.setEnabled(False)
        row.addWidget(self.button)

    def reset(self):
        self.generation += 1
        if self.crm_dialog and self.crm_dialog.isVisible():
            self.crm_dialog.reject()
        self.ticket = None
        self.triage = {}
        self.operator = None
        self.set_action(None, "Checking ticket preparation…")

    def navigation_changed(self, index):
        # A pending response from a previously visible ticket must never
        # navigate a different module. Re-enable safe resumption on return.
        self.generation += 1
        if index != 1:
            if self.crm_dialog and self.crm_dialog.isVisible():
                self.crm_dialog.reject()
            return
        current = self.workspace.current_ticket
        if (self.ticket and current
                and current.get("id") == self.ticket.get("id")
                and self.workspace.current_id == self.ticket.get("id")):
            self.load_ticket(current, self.triage, self.operator)

    def set_action(self, action, message, button="Continue assessment"):
        self.action = action
        self.label.setText(message)
        self.button.setText(button)
        self.button.setEnabled(action is not None)

    def load_ticket(self, ticket, triage, operator):
        self.ticket = dict(ticket)
        self.triage = dict(triage or {})
        self.operator = operator
        step = intake_step(self.ticket, self.triage, operator)
        options = {
            "assign": ("assign", "1 · Assign this ticket to yourself.", "Assign to me"),
            "qualify": ("qualify", "2 · Qualify the recorded request.", "Qualify request"),
            "check": ("check", "Preparation · Continue from verified records; no duplicate intake or assessment.", "Continue assessment"),
            "other_operator": (None, "Assigned to another operator; guided changes unavailable.", "Continue assessment"),
            "manual_status": (None, "Review the existing ticket status; the guide does not reopen or close tickets.", "Continue assessment"),
            "not_assessment": (None, "This request is not classified as an assessment.", "Continue assessment"),
            "unavailable": (None, "Ticket or accountable operator unavailable.", "Continue assessment"),
        }
        self.set_action(*options[step])

    def same_ticket(self, token):
        return (
            token == self.generation and self.ticket is not None
            and self.workspace.current_id == self.ticket.get("id")
            and self.workspace.navigation.currentRow() == 1
            and self.workspace.current_ticket is not None
        )

    def retry(self, message):
        self.set_action("check", message + " Check the current records before continuing.", "Check preparation")

    def move_status(self, status):
        ws = self.workspace
        index = ws.ticket_status.findData(status)
        if index < 0 or not ws.ticket_status.isEnabled():
            self.retry("Requested status transition is unavailable.")
            return
        ws.ticket_status.setCurrentIndex(index)
        if ws.update_status_button.isEnabled():
            ws.change_ticket_status()

    def advance(self):
        if not self.same_ticket(self.generation):
            return
        ws = self.workspace
        action = self.action
        if action == "assign":
            if ws.assign_button.isEnabled():
                ws.change_ticket_assignment()
            return
        if action == "qualify":
            if ws.ticket_triage_button.isEnabled():
                ws.open_ticket_triage()
            return
        if action == "scoping":
            self.move_status("scoping")
            return
        if action == "start":
            self.move_status("in_progress")
            return
        if action == "target":
            if ws.assessment_link_button.isEnabled():
                ws.open_assessment_link_dialog()
            return
        if action == "company":
            self.open_company_dialog()
            return
        if action != "check":
            return
        self.generation += 1
        token = self.generation
        self.button.setEnabled(False)
        self.label.setText("Checking the reviewed company association…")

        def received(data, error):
            if not self.same_ticket(token):
                return
            if error or not isinstance(data, dict) or data.get("available") is not True:
                self.retry("CRM association unavailable.")
                return
            link = data.get("link")
            if not link:
                self.set_action("company", "3 · Associate an existing CRM company with this exact ticket.",
                                "Review company association")
                self.open_company_dialog()
                return
            if not isinstance(link, dict) or not link.get("company_id"):
                self.retry("CRM association could not be verified.")
                return
            self.after_company(token)

        ws.bridge.call("crm-ticket-company", self.ticket["id"], callback=received)

    def after_company(self, token):
        if not self.same_ticket(token):
            return
        ws = self.workspace
        step = after_crm(self.ticket)
        if step == "scoping":
            self.set_action("scoping", "4 · Request qualified. Begin technical scoping.", "Begin scoping")
            return
        if step == "target":
            self.set_action("target", "5 · Select the existing local Git target and verify its SHA.", "Connect Git target")
            if ws.assessment_link_button.isEnabled():
                ws.open_assessment_link_dialog()
            return
        if step != "scope":
            self.retry("Linked assessment identifiers are inconsistent.")
            return
        self.label.setText("Checking the current technical scope revision…")

        def scope_loaded(data, error):
            if not self.same_ticket(token):
                return
            step = scope_step(self.ticket, data) if not error else "binding_error"
            if step == "binding_error":
                self.retry("Technical scope or canonical binding unavailable.")
                return
            if step == "review_scope":
                self.set_action("check", "6 · Review the documentary scope. Active tests remain separately gated.")
                if ws.scope_review_button.isEnabled():
                    ws.open_technical_scope_review()
                return
            latest = data["latest"]
            self.label.setText("Scope revision {} · {} · no active-test grant.".format(
                latest.get("revision", "?"), latest.get("decision", "")))
            if step == "start":
                self.set_action("start", self.label.text() + " Move ticket to In progress.",
                                "Move to In progress")
                return
            self.check_master(token, data)

        ws.bridge.call("ticket-scope-review", self.ticket["id"], callback=scope_loaded)

    def check_master(self, token, scope):
        ws = self.workspace
        self.label.setText(self.label.text() + " Checking the Master Dossier…")

        def received(data, error):
            if not self.same_ticket(token):
                return
            if error or not isinstance(data, dict):
                self.retry("Master Dossier read unavailable.")
                return
            if data.get("available") is not True:
                if data.get("reason") != "No recorded master dossier":
                    self.retry("Master Dossier requires review.")
                    return
                self.set_action("check", "7 · Preview and confirm the initial Master Dossier.")
                if ws.tabs.currentIndex() == 1:
                    ws.load_master()
                else:
                    ws.tabs.setCurrentIndex(1)
                return
            if (data.get("integrity") != "verified" or data.get("snapshot_status") != "current"
                    or any(data.get(k) != scope.get(k) for k in (
                        "project_id", "assessment_id", "snapshot_id", "target_sha"))):
                self.retry("Master Dossier refers to another snapshot; inspect its history.")
                return
            self.check_review_progress(token, scope)

        ws.bridge.call("master", self.ticket["id"], callback=received)

    def check_review_progress(self, token, scope):
        ws = self.workspace
        self.label.setText("Checking the current control review queue…")

        def received(data, error):
            if not self.same_ticket(token):
                return
            if (error or not isinstance(data, dict) or data.get("available") is not True
                    or any(data.get(k) != scope.get(k) for k in (
                        "project_id", "assessment_id", "snapshot_id", "target_sha"))
                    or data.get("tests_executed") != 0):
                self.retry("Canonical control queue unavailable or stale.")
                return
            items = data.get("items")
            if (not isinstance(items, list) or len(items) != 108
                    or not all(isinstance(x, dict) for x in items)
                    or {x.get("control_id") for x in items} !=
                       {"ARL-KB-{:03d}".format(n) for n in range(1, 109)}):
                self.retry("Incomplete control queue.")
                return
            if any(needs_first_review(x) for x in items):
                self.set_action("check", "Initial applicability review remains. Continue in the existing review window.")
                ws.open_control_review()
                return
            self.set_action("check", "Initial review complete. Continue pending source qualifications.")
            self.open_pending_qualification(scope)

        ws.bridge.call("control-queue", self.ticket["id"], callback=received)

    def open_pending_qualification(self, scope):
        ws = self.workspace
        existing = getattr(ws, "t05_dialog", None)
        if existing is not None and existing.isVisible():
            if (existing.ticket_id != self.ticket["id"] or not existing.guided
                    or any(existing.queue_binding.get(k) != scope.get(k) for k in (
                        "project_id", "assessment_id", "snapshot_id", "target_sha"))):
                self.retry("Close the existing evidence qualification window before resuming.")
            existing.raise_()
            existing.activateWindow()
            return
        dialog = T05QualificationDialog(
            ws, ws.bridge, self.ticket["id"], None, None,
            queue_binding={k: scope[k] for k in (
                "project_id", "assessment_id", "snapshot_id", "target_sha")}
        )
        ws.t05_dialog = dialog
        dialog.show()

    def scope_saved(self, result):
        if self.same_ticket(self.generation):
            self.set_action("check", "Scope revision {} recorded. Continue to the next step; active tests not authorised.".format(result.get("revision", "?")))

    def master_saved(self):
        if self.same_ticket(self.generation):
            self.set_action("check", "Master recorded. Continue to the next pending assessment review.")

    def open_company_dialog(self):
        """Review an existing company without leaving the ticket; existing CRM API."""
        if not self.same_ticket(self.generation):
            return
        if self.crm_dialog and self.crm_dialog.isVisible():
            self.crm_dialog.raise_()
            return
        ws = self.workspace
        token = self.generation
        ticket = dict(self.ticket)
        dialog = QDialog(ws)
        dialog.setWindowTitle("ENKYRON · Review ticket company")
        dialog.setMinimumWidth(620)
        layout = QVBoxLayout(dialog)
        summary = QLabel("{} · {}\nRecorded client: {}".format(
            ticket.get("ticket_number", ""), ticket.get("title", ""), ticket.get("client_name", "")))
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        search = QLineEdit(str(ticket.get("client_name") or "")[:100])
        search.setMaxLength(100)
        layout.addWidget(search)
        find = QPushButton("Find existing companies")
        layout.addWidget(find)
        notice = QLabel("Verifying whether this ticket can be linked.")
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.setWordWrap(True)
        layout.addWidget(notice)
        choice = QComboBox()
        layout.addWidget(choice)
        note = QPlainTextEdit()
        note.setPlaceholderText("Explain the verified relationship (20–1000 characters).")
        note.setMaximumHeight(100)
        layout.addWidget(note)
        confirm = QCheckBox("I reviewed the exact ticket and selected company.")
        layout.addWidget(confirm)
        save = QPushButton("Record reviewed association")
        save.setObjectName("primary")
        layout.addWidget(save)
        cancel = QPushButton("Close")
        layout.addWidget(cancel)
        cancel.clicked.connect(dialog.reject)
        state = {"eligible": False, "query": 0, "saving": False, "uncertain": False}

        def current():
            return dialog.isVisible() and self.same_ticket(token)

        def enable():
            save.setEnabled(current() and state["eligible"] and not state["saving"]
                and not state["uncertain"] and isinstance(choice.currentData(), dict)
                and confirm.isChecked() and 20 <= len(note.toPlainText().strip()) <= 1000)

        def selection_changed(*_):
            confirm.setChecked(False)
            enable()

        def search_companies():
            if not current() or state["saving"] or state["uncertain"]:
                return
            state["query"] += 1
            generation = state["query"]
            query = search.text().strip()
            choice.clear()
            selection_changed()

            def got(data, error):
                if not current() or generation != state["query"] or query != search.text().strip():
                    return
                if error or not isinstance(data, dict) or data.get("available") is not True:
                    notice.setText("Company search unavailable. Nothing changed.")
                    return
                choice.addItem("Select a company after review…", None)
                for company in data.get("items", []):
                    if isinstance(company, dict) and re.fullmatch(
                        r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}",
                        str(company.get("id", ""))
                    ):
                        choice.addItem("{} · {}".format(
                            company.get("name") or "", company.get("id")), company)
                notice.setText(
                    "Select the exact company; similar names do not prove identity."
                    if choice.count() > 1 else
                    "No matching company. Create it in CRM, then resume this ticket."
                )
                if data.get("more"):
                    notice.setText(notice.text() + " Narrow the search if needed.")
                enable()

            ws.bridge.call("crm-companies", query, callback=got)

        def eligible(data, error):
            if not current():
                return
            items = data.get("items", []) if isinstance(data, dict) else []
            state["eligible"] = bool(
                not error and isinstance(data, dict) and data.get("available") is True
                and any(isinstance(row, dict) and row.get("ticket_id") == ticket["id"]
                        and row.get("ticket_number") == ticket["ticket_number"]
                        and row.get("client_name") == ticket["client_name"] for row in items))
            if not state["eligible"]:
                notice.setText("Ticket is not verified as never-linked. Use the existing CRM reassignment workflow if needed.")
                find.setEnabled(False)
                enable()
                return
            search_companies()

        def submit():
            if not save.isEnabled() or not current():
                return
            company = dict(choice.currentData())
            if QMessageBox.question(dialog, "Confirm exact association",
                "Link this ticket to {}? No contact or assessment is created.".format(company.get("name")),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if not current():
                return
            state["saving"] = True
            for control in (search, find, choice, note, confirm, cancel, save):
                control.setEnabled(False)

            def readback(data, error):
                if not current():
                    return
                link = data.get("link") if isinstance(data, dict) else None
                if (not error and isinstance(data, dict) and data.get("available") is True
                        and isinstance(link, dict) and link.get("company_id") == company["id"]):
                    dialog.accept()
                    ws.load_current_ticket_company(ticket["id"])
                    self.set_action("check", "Reviewed company association verified. Continue preparation.")
                    return
                state["uncertain"] = True
                state["saving"] = False
                cancel.setEnabled(True)
                notice.setText("Association not verified. Close and check existing records before retrying; do not submit again.")
                self.retry("Company link outcome not verified.")
                enable()

            def saved(_data, _error):
                if current():
                    ws.bridge.call("crm-ticket-company", ticket["id"], callback=readback)

            ws.bridge.call("crm-link-ticket", payload={
                "company_id": company["id"], "ticket_id": ticket["id"],
                "ticket_client_name_at_review": ticket["client_name"],
                "review_note": note.toPlainText().strip(), "reviewed": True
            }, callback=saved)

        def search_edited(*_):
            choice.clear()
            selection_changed()

        find.clicked.connect(search_companies)
        search.returnPressed.connect(search_companies)
        search.textChanged.connect(search_edited)
        choice.currentIndexChanged.connect(selection_changed)
        confirm.toggled.connect(enable)
        note.textChanged.connect(selection_changed)
        save.clicked.connect(submit)
        self.crm_dialog = dialog
        save.setEnabled(False)
        dialog.open()
        ws.bridge.call("crm-ticket-options", ticket["ticket_number"], callback=eligible)
