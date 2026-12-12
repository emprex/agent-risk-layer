"""ENKYRON T05 human source-qualification dialog for existing ARL evidence.
No tests, no new candidate batch and no automatic evidence trust promotion.
"""
import re
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)


class ReviewDispositionCombo(QComboBox):
    """Do not let scrolling the review silently change its disposition."""
    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class T05QualificationDialog(QDialog):
    """Human disposition tied to one recorded candidate and frozen snapshot."""

    def __init__(self, parent, bridge, ticket_id, control_id, evidence_id,
                 on_recorded=None, *, queue_binding=None):
        super().__init__(parent)
        self.bridge = bridge
        self.ticket_id = ticket_id
        self.control_id = control_id
        self.evidence_id = evidence_id
        self.on_recorded = on_recorded
        self.queue_binding = dict(queue_binding) if queue_binding is not None else None
        self.guided = self.queue_binding is not None
        self.queue_criterion = None
        self.shared_scope = None
        self.skip_shared_scope = False
        self.loaded_binding = None
        self.closed = False
        self.writing = False
        self.preview_request = None
        self.finished.connect(lambda _code: setattr(self, "closed", True))
        self.preview_data = None
        self.loading = False
        self.criteria_by_number = {}
        self.latest_by_number = {}
        self.other_requirements = []
        self.drafts = {}
        self.active_criterion = None
        self.setWindowTitle("Evidence Qualification · Existing candidate")
        self.setMinimumSize(760, 630)
        if self.guided and parent is not None and parent.screen() is not None:
            screen = parent.screen().availableGeometry()
            self.resize(min(1240, max(760, screen.width() - 60)),
                        min(880, max(630, screen.height() - 80)))
        layout = QVBoxLayout(self)

        self.heading = QLabel("EVIDENCE QUALIFICATION — " + (control_id or "Pending reviews"))
        self.heading.setStyleSheet("font-weight: bold; font-size: 16px;")
        layout.addWidget(self.heading)
        self.progress = QLabel("")
        self.progress.setWordWrap(True)
        self.progress.setTextFormat(Qt.TextFormat.PlainText)
        if self.guided:
            layout.addWidget(self.progress)
        self.identity = QLabel("Candidate: " + (evidence_id or "Loading"))
        self.identity.setWordWrap(True)
        layout.addWidget(self.identity)
        explanation = QLabel(
            "Review an existing recorded source candidate and its exact criterion. "
            "This is an assessment evidence review, not a Project Board task. "
            "Source observations, missing proof and tests requiring separate "
            "authorisation remain distinct. No PASS/FAIL or VERIFIED status "
            "is created here."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        form = QFormLayout()
        self.criterion = QComboBox()
        self.criterion.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.criterion.setMinimumContentsLength(36)
        self.criterion.currentIndexChanged.connect(self.select_criterion)
        form.addRow("Recorded criterion:", self.criterion)
        self.disposition = ReviewDispositionCombo()
        self.disposition.addItem("Not yet assessed — preparation incomplete", "review_pending")
        self.disposition.addItem(
            "Static source observation (criterion only)", "static_observation"
        )
        self.disposition.addItem("Insufficient evidence / gap", "evidence_gap")
        self.disposition.addItem(
            "Requires separately authorised runtime test",
            "authorised_test_required"
        )
        self.disposition.currentIndexChanged.connect(self.set_source_fields)
        form.addRow("Review disposition:", self.disposition)
        self.advisory_info = QLabel("")
        self.advisory_info.setWordWrap(True)
        self.advisory_info.setTextFormat(Qt.TextFormat.PlainText)
        preparation_row = QHBoxLayout()
        preparation_row.addWidget(self.advisory_info, 1)
        self.retry_preparation = QPushButton("Retry preparation")
        self.retry_preparation.setToolTip("Repeat read-only source and local AI preparation; no qualification is recorded.")
        self.retry_preparation.clicked.connect(self.retry_current_preparation)
        self.retry_preparation.hide()
        preparation_row.addWidget(self.retry_preparation)
        form.addRow("ARL preparation:", preparation_row)
        self.alternatives = ReviewDispositionCombo()
        self.alternatives.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.alternatives.setMinimumContentsLength(30)
        self.alternatives.currentIndexChanged.connect(self.select_alternative)
        form.addRow("Source candidates:", self.alternatives)

        self.source_path = QLineEdit()
        self.source_path.setPlaceholderText("Frozen Git path proposed by ARL, or reviewed by the engineer")
        self.source_path.setMaxLength(220)
        self.source_path.textChanged.connect(self.source_path_changed)
        form.addRow("Exact frozen Git file:", self.source_path)
        bounds = QHBoxLayout()
        self.first = QSpinBox()
        self.last = QSpinBox()
        for spin in (self.first, self.last):
            spin.setRange(0, 200000)
            spin.setSpecialValueText("N/A")
            spin.valueChanged.connect(self.invalidate_preview)
        bounds.addWidget(QLabel("Start:"))
        bounds.addWidget(self.first)
        bounds.addWidget(QLabel("End:"))
        bounds.addWidget(self.last)
        bounds.addStretch()
        form.addRow("Source line range:", bounds)
        self.rationale = QPlainTextEdit()
        self.rationale.setPlaceholderText(
            "Explain exactly what the existing criterion requires and what "
            "the selected source does or does not demonstrate (40–2000 chars)."
        )
        self.rationale.setMaximumHeight(100)
        self.rationale.textChanged.connect(self.invalidate_preview)
        form.addRow("Technical rationale:", self.rationale)
        self.limitations = QPlainTextEdit()
        self.limitations.setPlaceholderText(
            "What remains unverified, e.g. runtime outcome, permissions, "
            "test authorisation or missing owner evidence (20–1600 chars)."
        )
        self.limitations.setMaximumHeight(70)
        self.limitations.textChanged.connect(self.invalidate_preview)
        form.addRow("Evidence limitations:", self.limitations)
        layout.addLayout(form)

        self.prior = QLabel("Loading existing evidence qualification history…")
        self.prior.setWordWrap(True)
        layout.addWidget(self.prior)
        self.preview_view = QPlainTextEdit()
        self.preview_view.setReadOnly(True)
        self.preview_view.setPlaceholderText(
            "Read-only preview shows the frozen-source digest and any "
            "previous recorded disposition before a human confirmation."
        )
        layout.addWidget(self.preview_view, 1)
        self.notice = QLabel("No database write has been requested.")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)

        actions = QHBoxLayout()
        self.preview_button = QPushButton("Preview evidence qualification · read-only")
        self.preview_button.clicked.connect(self.preview)
        self.preview_button.setEnabled(False)
        actions.addWidget(self.preview_button)
        self.record_button = QPushButton(
            "Confirm && record · Next" if self.guided else "Record evidence qualification"
        )
        self.record_button.setObjectName("primary")
        self.record_button.setEnabled(False)
        self.record_button.clicked.connect(self.record)
        actions.addWidget(self.record_button)
        self.reload_button = QPushButton("Reload pending reviews")
        self.reload_button.clicked.connect(self.load_queue)
        if self.guided:
            actions.addWidget(self.reload_button)
        self.individual_button = QPushButton("Review individually")
        self.individual_button.clicked.connect(self.review_individually)
        self.individual_button.hide()
        actions.addWidget(self.individual_button)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.set_source_fields()
        if self.guided:
            self.criterion.setEnabled(False)
            self.load_queue()
        else:
            self.load()

    def same_ticket(self):
        parent = self.parent()
        return (not self.closed and parent is not None and
                getattr(parent, "current_id", self.ticket_id) == self.ticket_id)

    def matches_scope(self, result):
        binding = self.queue_binding or self.loaded_binding
        return not binding or all(result.get(k) == binding.get(k) for k in (
            "project_id", "assessment_id", "snapshot_id", "target_sha"
        ))

    def reject(self):
        if not self.writing:
            super().reject()

    def closeEvent(self, event):
        if self.writing:
            event.ignore()
            return
        super().closeEvent(event)

    def load_queue(self):
        if not self.guided or not self.same_ticket() or self.writing:
            return
        self.loading = True
        self.shared_scope = None
        self.clear_alternatives("Preparing the next criterion…")
        self.disposition.setCurrentIndex(self.disposition.findData("review_pending"))
        self.source_path.clear()
        self.first.setValue(0)
        self.last.setValue(0)
        self.individual_button.hide()
        self.record_button.setText("Confirm && record · Next")
        self.disposition.setEnabled(True)
        self.rationale.setReadOnly(False)
        self.limitations.setReadOnly(False)
        self.reload_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.record_button.setEnabled(False)
        self.preview_data = None
        self.preview_request = None
        self.active_criterion = None
        self.criteria_by_number = {}
        self.latest_by_number = {}
        self.drafts = {}
        self.criterion.blockSignals(True)
        self.criterion.clear()
        self.criterion.blockSignals(False)
        self.preview_view.clear()
        self.progress.setText("Reading the current snapshot review queue…")
        self.notice.setText("Preparing the next unreviewed criterion; no write requested.")
        self.bridge.call("t05-queue", self.ticket_id, callback=self.queue_loaded)

    def queue_loaded(self, result, error):
        if not self.same_ticket():
            return
        self.loading = False
        self.reload_button.setEnabled(True)
        if (error or not isinstance(result, dict) or result.get("available") is not True
                or result.get("ticket_id") != self.ticket_id or not self.matches_scope(result)
                or result.get("evidence_accepted") is not False
                or result.get("active_tests_executed") != 0):
            self.progress.setText("Queue unavailable")
            self.notice.setText("Review queue refused: " + str(error or "Scope mismatch"))
            return
        counts = [result.get(k) for k in (
            "criteria_total", "criteria_reviewed", "criteria_pending",
            "candidate_count", "qualified_candidates", "controls_with_candidates")]
        if (any(type(n) is not int or n < 0 for n in counts)
                or counts[0] != counts[1] + counts[2]
                or counts[4] > counts[3] or counts[5] > min(108, counts[3])):
            self.notice.setText("Review queue refused: inconsistent counts.")
            return
        total, done, pending, candidates, complete, controls = counts
        self.progress.setText(
            "{} / {} candidate criteria reviewed · {} pending · {} / {} candidates reviewed"
            " · {} controls represented. This is not compliance or evidence verification."
            .format(done, total, pending, complete, candidates, controls))
        group = result.get("shared_scope")
        if group is not None and not self.skip_shared_scope:
            if not self.show_shared_scope(group, pending):
                self.notice.setText("Shared scope review refused: inconsistent membership. Reload or review individually.")
                self.individual_button.show()
            return
        item = result.get("next")
        if pending == 0 and item is None:
            self.heading.setText("EVIDENCE QUALIFICATION — " +
                                 ("Existing candidates reviewed" if total else "No recorded candidates"))
            self.identity.setText("Snapshot: " + result["snapshot_id"])
            self.notice.setText(
                "No pending criteria in this candidate set. Close and use Evidence Requests "
                "for missing candidates, owner evidence and separately authorised test planning. "
                "No control verdict is implied.")
            return
        if (pending == 0 or not isinstance(item, dict)
                or not re.fullmatch(r"ARL-KB-(?:00[1-9]|0[1-9][0-9]|10[0-8])",
                                    str(item.get("control_id", "")))
                or not re.fullmatch(r"cei_[a-f0-9]{32}", str(item.get("evidence_id", "")))
                or type(item.get("criterion_number")) is not int
                or not 1 <= item["criterion_number"] <= 40):
            self.notice.setText("Review queue refused: invalid next criterion.")
            return
        self.control_id = item["control_id"]
        self.evidence_id = item["evidence_id"]
        self.queue_criterion = item["criterion_number"]
        self.heading.setText("EVIDENCE QUALIFICATION — " + self.control_id +
                             " · Criterion " + str(self.queue_criterion))
        self.identity.setText("Candidate: " + self.evidence_id)
        self.load()

    def show_shared_scope(self, group, pending):
        if (not isinstance(group, dict) or not self.matches_scope(group)
                or group.get("ticket_id") != self.ticket_id
                or group.get("disposition") != "evidence_gap"
                or not re.fullmatch(r"[a-f0-9]{64}", str(group.get("group_digest", "")))
                or not re.fullmatch(r"[a-f0-9]{64}", str(group.get("master_digest", "")))
                or not isinstance(group.get("rationale"), str)
                or not isinstance(group.get("limitations"), str)):
            return False
        items = group.get("items")
        if not isinstance(items, list) or not 2 <= len(items) <= pending:
            return False
        seen = set()
        for item in items:
            if (not isinstance(item, dict)
                    or not re.fullmatch(r"ARL-KB-(?:00[1-9]|0[1-9][0-9]|10[0-8])", str(item.get("control_id", "")))
                    or not re.fullmatch(r"cei_[a-f0-9]{32}", str(item.get("evidence_id", "")))
                    or not re.fullmatch(r"[a-f0-9]{64}", str(item.get("projection_sha256", "")))
                    or type(item.get("criterion_number")) is not int or not 1 <= item["criterion_number"] <= 40
                    or not isinstance(item.get("requirement"), str)):
                return False
            key = (item["evidence_id"], item["criterion_number"])
            if key in seen:
                return False
            seen.add(key)
        self.shared_scope = group
        self.heading.setText("SHARED SCOPE REVIEW — {} criteria".format(len(items)))
        self.identity.setText("Snapshot: {} · Frozen SHA: {}".format(group["snapshot_id"], group["target_sha"]))
        self.criterion.clear()
        self.criterion.addItem("Shared limitation of the existing identity candidates")
        self.disposition.setCurrentIndex(self.disposition.findData("evidence_gap"))
        self.disposition.setEnabled(False)
        self.source_path.clear()
        self.first.setValue(0)
        self.last.setValue(0)
        self.set_source_fields()
        self.rationale.setPlainText(group["rationale"] + " Shared review SHA-256: " + group["group_digest"] + ".")
        self.limitations.setPlainText(group["limitations"])
        self.rationale.setReadOnly(True)
        self.limitations.setReadOnly(True)
        self.prior.setText("Only pending matching criteria are included. Earlier qualifications are retained.")
        lines = ["SHARED CANDIDATE LIMITATION · REVIEW BEFORE RECORDING",
                 "The same gap will be recorded separately against each exact criterion.",
                 "Master SHA-256: " + group["master_digest"],
                 "Group SHA-256: " + group["group_digest"], "",
                 "If separate authoritative scope evidence changes this decision, review individually.",
                 "", "EXACT CRITERIA IN THIS GROUP ({}):".format(len(items))]
        for item in items:
            lines.append("{} · Criterion {} · {}".format(
                item["control_id"], item["criterion_number"], item["requirement"]))
            lines.append("Candidate {} · Projection {}".format(
                item["evidence_id"], item["projection_sha256"]))
        self.preview_view.setPlainText("\n".join(lines))
        self.preview_view.verticalScrollBar().setValue(0)
        self.preview_button.setEnabled(False)
        self.individual_button.show()
        self.individual_button.setEnabled(True)
        self.record_button.setText("Confirm shared gap · {} criteria".format(len(items)))
        self.record_button.setEnabled(True)
        self.notice.setText("Confirm only if the shared limitation applies to every listed candidate. No evidence verification.")
        return True

    def review_individually(self):
        if self.writing or not self.same_ticket():
            return
        self.skip_shared_scope = True
        self.load_queue()

    def record_shared_scope(self):
        group = self.shared_scope
        if (not group or not self.same_ticket() or self.writing or
                not self.record_button.isEnabled()):
            return
        self.writing = True
        self.setEnabled(False)
        self.record_button.setEnabled(False)
        self.notice.setText("Recording the explicitly confirmed shared gap atomically…")
        payload = {"ticket_id": self.ticket_id, "group_digest": group["group_digest"], "confirmed": True}

        def received(result, error):
            self.writing = False
            self.setEnabled(True)
            if not self.same_ticket():
                return
            if (error or not isinstance(result, dict) or result.get("saved") is not True
                    or result.get("ticket_id") != self.ticket_id
                    or result.get("snapshot_id") != group["snapshot_id"]
                    or result.get("group_digest") != group["group_digest"]
                    or result.get("recorded_count") != len(group["items"])
                    or result.get("candidate_verification_state") != "unverified"
                    or result.get("evidence_accepted") is not False
                    or result.get("active_tests_executed") != 0):
                self.notice.setText("Shared review not confirmed. Reload the canonical queue before retrying. " +
                                    str(error or "Unverified acknowledgement"))
                self.record_button.setEnabled(False)
                return
            if callable(self.on_recorded):
                self.on_recorded()
            self.load_queue()

        self.bridge.call("t05-shared-scope-record", payload=payload, callback=received)

    def identity_payload(self):
        return {
            "ticket_id": self.ticket_id,
            "control_id": self.control_id,
            "evidence_id": self.evidence_id,
        }

    def review_payload(self):
        payload = self.identity_payload()
        payload.update({
            "criterion_number": self.criterion.currentData(),
            "disposition": self.disposition.currentData(),
            "source_path": self.source_path.text().strip()
                if self.disposition.currentData() == "static_observation" else None,
            "source_start_line": self.first.value()
                if self.disposition.currentData() == "static_observation" else None,
            "source_end_line": self.last.value()
                if self.disposition.currentData() == "static_observation" else None,
            "rationale": self.rationale.toPlainText().strip(),
            "limitations": self.limitations.toPlainText().strip(),
        })
        return payload

    def invalidate_preview(self, *_):
        had_preview = self.preview_data is not None
        self.preview_data = None
        self.preview_request = None
        self.record_button.setEnabled(False)
        if not self.loading:
            self.preview_button.setEnabled(self.can_preview())
            if had_preview:
                self.preview_view.setPlainText(
                    "Review inputs changed. Use the read-only preview again before recording.")
            self.preview_view.setPlaceholderText("Preview again before recording.")

    def can_preview(self):
        if (self.loading or self.writing or self.shared_scope is not None or
                self.active_criterion is None):
            return False
        disposition = self.disposition.currentData()
        if disposition not in ("static_observation", "evidence_gap", "authorised_test_required"):
            return False
        if len(self.rationale.toPlainText().strip()) < 40 or len(self.limitations.toPlainText().strip()) < 20:
            return False
        if disposition == "static_observation":
            return (bool(self.source_path.text().strip()) and
                    1 <= self.first.value() <= self.last.value() <= 200000 and
                    self.last.value() - self.first.value() <= 79)
        return True

    def source_path_changed(self, *_):
        # A manually changed path invalidates the OLD file's line range. The
        # engineer must choose a new verified anchor, never inherit stale lines.
        if not self.loading:
            self.first.setValue(0)
            self.last.setValue(0)
        anchored = self.disposition.currentData() == "static_observation" and bool(self.source_path.text().strip())
        self.first.setEnabled(anchored)
        self.last.setEnabled(anchored)
        self.invalidate_preview()

    def set_source_fields(self, *_):
        supported = self.disposition.currentData() == "static_observation"
        self.source_path.setEnabled(supported)
        self.source_path.setPlaceholderText(
            "Choose an exact frozen source candidate or enter a reviewed path"
            if supported else "Not applicable — no static source selected")
        if not supported:
            self.source_path.clear()
            self.first.setValue(0)
            self.last.setValue(0)
        anchored = supported and bool(self.source_path.text().strip())
        self.first.setEnabled(anchored)
        self.last.setEnabled(anchored)
        self.invalidate_preview()

    def retry_current_preparation(self):
        if not self.guided or not self.same_ticket() or self.loading or self.writing:
            return
        # Re-read the canonical queue and exact current criterion. No write.
        self.load_queue()

    def load(self):
        self.loading = True
        self.preview_button.setEnabled(False)
        self.record_button.setEnabled(False)
        self.clear_alternatives("Searching frozen source; guided mode uses local Ollama for semantic advice.")
        self.notice.setText("ARL is preparing the existing candidate and canonical criteria (read-only)…")
        payload = self.identity_payload()
        if self.guided:
            payload["criterion_number"] = self.queue_criterion
            self.reload_button.setEnabled(False)
        self.bridge.call("t05-read", payload=payload, callback=self.loaded)

    def loaded(self, result, error):
        if not self.same_ticket():
            return
        self.loading = False
        if self.guided:
            self.reload_button.setEnabled(True)
        if error or not isinstance(result, dict) or not result.get("available"):
            self.notice.setText("Evidence qualification unavailable: " + str(error or "No response"))
            return
        if (result.get("ticket_id") != self.ticket_id or
                result.get("control_id") != self.control_id or
                result.get("evidence_id") != self.evidence_id or
                result.get("candidate_verification_state") != "unverified" or
                not self.matches_scope(result)):
            self.notice.setText("Evidence review identity/verification mismatch; refused.")
            return
        self.loaded_binding = {k: result.get(k) for k in (
            "project_id", "assessment_id", "snapshot_id", "target_sha")}
        self.loading = True
        self.active_criterion = None
        self.criteria_by_number = {}
        self.other_requirements = result.get("other_requirements", [])
        reviews = result.get("latest_reviews", [])
        self.latest_by_number = {r["criterion_number"]: r for r in reviews}
        self.criterion.blockSignals(True)
        self.criterion.clear()
        for c in result.get("criteria", []):
            n = c.get("criterion_number")
            if (isinstance(n, int) and 1 <= n <= 40 and c.get("requirement")
                    and (not self.guided or n == self.queue_criterion)):
                self.criteria_by_number[n] = c
                label = "Requirement {} — {}".format(n, c["requirement"])
                if n in self.latest_by_number:
                    label = "Recorded · " + label
                self.criterion.addItem(label, n)
                self.criterion.setItemData(self.criterion.count() - 1, c["requirement"],
                                           Qt.ItemDataRole.ToolTipRole)
        pending = [n for n in self.criteria_by_number if n not in self.latest_by_number]
        anchored = [n for n in pending if
                    (self.criteria_by_number[n].get("prepared_review") or {}).get("source_path")]
        preferred = (anchored or pending or list(self.criteria_by_number))
        if preferred:
            self.criterion.setCurrentIndex(self.criterion.findData(preferred[0]))
        self.criterion.blockSignals(False)
        self.loading = False
        if self.guided and (self.queue_criterion not in pending or
                not (self.criteria_by_number[self.queue_criterion].get("prepared_review"))):
            self.notice.setText("This queue entry changed. Reload pending reviews before recording.")
            self.preview_button.setEnabled(False)
            return
        summary = []
        for item in reviews:
            summary.append(
                "Criterion {}: {} · reviewer {} · {}".format(
                    item.get("criterion_number"),
                    item.get("disposition"),
                    item.get("recorded_by"),
                    item.get("recorded_at"),
                )
            )
        self.prior.setText(
            "Previous evidence qualifications: " + (
                "; ".join(summary) if summary else "none — this does not erase prior Work Notes"
            )
        )
        self.identity.setText(
            "Candidate: {} · Snapshot: {} · Git: {}".format(
                self.evidence_id, result.get("snapshot_id"),
                result.get("target_sha"),
            )
        )
        self.select_criterion()
        self.preview_button.setEnabled(self.can_preview())
        if self.guided and self.preview_button.isEnabled():
            self.preview()

    def select_criterion(self, *_):
        if self.loading:
            return
        number = self.criterion.currentData()
        if number not in self.criteria_by_number:
            return
        if self.active_criterion is not None and self.active_criterion != number:
            old = self.review_payload()
            old["criterion_number"] = self.active_criterion
            self.drafts[self.active_criterion] = old
        self.active_criterion = number
        criterion = self.criteria_by_number[number]
        prior = self.latest_by_number.get(number)
        prepared = criterion.get("prepared_review") or {}
        values = self.drafts.get(number) or prior or prepared
        pending = not prior and not self.drafts.get(number) and prepared.get("advisory_status") in (
            "unavailable", "invalid_draft", "disabled")
        if pending:
            # Leave the human decision unset. Tool failure is not evidence of
            # a target gap, and its diagnostic is not a technical rationale.
            values = {"disposition": "review_pending"}
        self.loading = True
        choice = self.disposition.findData(values.get("disposition") or "review_pending")
        self.disposition.blockSignals(True)
        self.disposition.setCurrentIndex(choice if choice >= 0 else
                                         self.disposition.findData("review_pending"))
        self.disposition.blockSignals(False)
        self.source_path.setText(values.get("source_path") or "")
        self.first.setValue(values.get("source_start_line") or 0)
        self.last.setValue(values.get("source_end_line") or 0)
        self.rationale.setPlainText(values.get("rationale") or "")
        self.limitations.setPlainText(values.get("limitations") or "")
        self.loading = False
        self.set_source_fields()
        self.invalidate_preview()
        self.show_alternatives(prepared, prior)
        lines = [
            "RECORDED REQUIREMENT {}".format(number),
            criterion["requirement"],
            "",
            "Stored T04 projection: " + str(criterion.get("projection_sha256")),
            "Collector route: " + ", ".join(criterion.get("collectors", [])),
            "",
        ]
        if prior:
            lines.extend(["PREVIOUS HUMAN QUALIFICATION (restored)",
                          str(prior.get("disposition")),
                          "Review digest: " + str(prior.get("review_digest")),
                          "Use the read-only preview to inspect the recorded source again."])
        else:
            lines.extend([
                "ARL PREPARED REVIEW — DRAFT ONLY",
                "Discovery: " + str(prepared.get("discovery_status") or "unavailable"),
                "Advisory diagnostic: " + str(prepared.get("advisory_reason") or "Not applicable"),
                "Source: " + str(prepared.get("source_reference") or "No proposed source anchor"),
                "Excerpt digest: " + str(prepared.get("source_excerpt_sha256") or "Not applicable"),
                "Selected source line: " + (str(prepared.get("advisory_line")) if
                    type(prepared.get("advisory_line")) is int else "Not applicable"),
                str(prepared.get("advisory_quote") or ""),
                "",
                str(prepared.get("preview_excerpt") or "No source excerpt proposed."),
                "",
                "Search matches are not a replay of T04 fingerprints or evidence of enforcement."
            ])
        if self.other_requirements:
            lines.extend(["", "OTHER REQUIREMENTS (not part of this static candidate)"])
            for item in self.other_requirements:
                lines.append("{} · {} · {}".format(item.get("criterion_number"),
                    item.get("route"), item.get("requirement")))
        self.preview_view.setPlainText("\n".join(lines))
        self.preview_view.verticalScrollBar().setValue(0)
        self.notice.setText(
            "Preparation incomplete. Retry or select an exact candidate. No evidence decision has been proposed."
            if pending else "Existing qualification restored." if prior else
            "ARL draft prepared. Review the source and edit the rationale before recording.")
        self.preview_button.setEnabled(self.can_preview())

    def clear_alternatives(self, message):
        self.alternatives.blockSignals(True)
        self.alternatives.clear()
        self.alternatives.addItem("No source candidate selected", None)
        self.alternatives.blockSignals(False)
        self.alternatives.setEnabled(False)
        self.retry_preparation.hide()
        self.advisory_info.setText(message)

    def show_alternatives(self, prepared, prior):
        status = prepared.get("advisory_status")
        if prior:
            label = "Restored human decision."
        elif status == "unverified_local_ai_draft":
            label = "Local AI draft (" + str(prepared.get("advisory_model") or "Ollama") + ") — human review required."
            if type(prepared.get("advisory_line")) is int:
                label += " Source anchor L{} resolved from frozen Git.".format(prepared["advisory_line"])
        elif status in ("unavailable", "invalid_draft", "disabled"):
            reason = str(prepared.get("advisory_reason") or "local_adviser_unavailable")
            diagnostics = {
                "ollama_timeout": "Local model timed out",
                "ollama_unavailable": "Local Ollama service unreachable",
                "ollama_empty_response": "Local model returned no content",
                "ollama_output_truncated": "Local model output exceeded its token bound",
                "ollama_http_404": "Ollama returned HTTP 404 (model or endpoint unavailable)",
                "invalid_json": "Local model returned invalid JSON",
                "invalid_schema": "Local model response did not meet the review schema",
                "quote_or_candidate_mismatch": "Local model did not ground its observation in the selected source",
                "unknown_evidence_ref": "Local model selected an unknown source-line identifier",
                "disabled_by_configuration": "Local AI is disabled by configuration",
                "discovery_incomplete": "Bounded frozen-source discovery did not complete",
                "no_search_terms": "No sufficiently specific search terms",
                "context_budget_exceeded": "No complete relevant line fits the local advisory context budget",
            }
            detail = diagnostics.get(reason, reason if re.fullmatch(r"ollama_http_[1-5][0-9]{2}", reason)
                                     else "Local preparation unavailable")
            model = prepared.get("advisory_model")
            label = "Preparation incomplete: " + detail + (" (" + str(model) + ")" if model else "") + ". No gap or observation has been decided."
        elif status == "not_needed":
            label = "Deterministic preparation; no local model required."
        else:
            label = "Bounded deterministic discovery — human review required."
        metrics = prepared.get("advisory_metrics")
        if not prior and isinstance(metrics, dict):
            parts = []
            if type(metrics.get("elapsed_ms")) is int:
                parts.append("{:.1f}s total".format(metrics["elapsed_ms"] / 1000))
            if type(metrics.get("sampled_count")) is int and type(metrics.get("candidate_count")) is int:
                parts.append("{}/{} sources sampled".format(metrics["sampled_count"], metrics["candidate_count"]))
            if type(metrics.get("input_bytes")) is int:
                parts.append("{:.1f} KB input".format(metrics["input_bytes"] / 1024))
            if type(metrics.get("prompt_tokens")) is int:
                parts.append("{} prompt tokens".format(metrics["prompt_tokens"]))
            if type(metrics.get("prompt_ms")) is int:
                parts.append("{:.1f}s prompt".format(metrics["prompt_ms"] / 1000))
            if type(metrics.get("output_tokens")) is int:
                parts.append("{} output tokens".format(metrics["output_tokens"]))
            if type(metrics.get("output_ms")) is int:
                parts.append("{:.1f}s generation".format(metrics["output_ms"] / 1000))
            if parts:
                label += " · " + " · ".join(parts)
        self.clear_alternatives(label)
        if prior:
            return
        if self.guided and status in ("unavailable", "invalid_draft", "disabled"):
            self.retry_preparation.show()
        self.alternatives.blockSignals(True)
        selected_index = 0
        for item in (prepared.get("alternatives") or [])[:4]:
            if (not isinstance(item, dict) or not isinstance(item.get("source_path"), str)
                    or type(item.get("source_start_line")) is not int
                    or type(item.get("source_end_line")) is not int
                    or not isinstance(item.get("preview_excerpt"), str)):
                continue
            label = "{} · L{}–{} · {}".format(item["source_path"], item["source_start_line"],
                item["source_end_line"], item.get("source_kind") or "context")
            self.alternatives.addItem(label, item)
            if (item["source_path"] == self.source_path.text() and
                    item["source_start_line"] == self.first.value() and
                    item["source_end_line"] == self.last.value()):
                selected_index = self.alternatives.count() - 1
        count = self.alternatives.count() - 1
        self.alternatives.setItemText(0, "Choose one of {} exact source candidates".format(count)
                                      if count else "No exact source candidate available")
        self.alternatives.setCurrentIndex(selected_index)
        self.alternatives.blockSignals(False)
        self.alternatives.setEnabled(count > 0)

    def select_alternative(self, *_):
        if self.loading or self.writing or self.shared_scope is not None or self.active_criterion is None:
            return
        item = self.alternatives.currentData()
        if not isinstance(item, dict):
            return
        self.loading = True
        self.disposition.setCurrentIndex(self.disposition.findData("static_observation"))
        self.source_path.setText(item["source_path"])
        self.first.setValue(item["source_start_line"])
        self.last.setValue(item["source_end_line"])
        # Exact source selection is automated, but a lexical candidate alone
        # must not silently become a completed semantic review.
        self.rationale.clear()
        self.limitations.setPlainText(str(item.get("limitations") or ""))
        self.loading = False
        self.set_source_fields()
        self.advisory_info.setText("Exact alternative selected. Review its content before describing relevance; no lines need to be guessed.")
        self.preview_view.setPlainText(
            "FROZEN SOURCE CANDIDATE (read-only)\n" +
            str(item.get("source_reference") or item["source_path"]) +
            "\nExcerpt SHA-256: " + str(item.get("source_excerpt_sha256") or "Not recorded") +
            "\n\n" + str(item["preview_excerpt"]))
        self.preview_view.verticalScrollBar().setValue(0)
        self.notice.setText("Read the exact candidate and supply a criterion-specific rationale before previewing.")
        self.preview_button.setEnabled(self.can_preview())

    def preview(self):
        if not self.same_ticket() or not self.can_preview():
            return
        self.invalidate_preview()
        self.preview_button.setEnabled(False)
        self.notice.setText("Reading this criterion and optional exact frozen source…")
        request = self.review_payload()
        self.bridge.call("t05-preview", payload=request,
                         callback=lambda result, error: self.preview_loaded(result, error, request))

    def preview_loaded(self, result, error, request):
        if not self.same_ticket():
            return
        self.preview_button.setEnabled(self.can_preview())
        self.record_button.setEnabled(False)
        if request != self.review_payload():
            self.invalidate_preview()
            self.notice.setText("Review changed while preview was loading. Preview the current criterion again.")
            return
        if error or not isinstance(result, dict) or not result.get("available"):
            self.notice.setText(
                "Evidence preview refused: " + str(error or "No verified preview")
            )
            return
        if (result.get("evidence_id") != self.evidence_id or
                result.get("control_id") != self.control_id or
                result.get("ticket_id") != self.ticket_id or
                result.get("criterion_number") != request["criterion_number"] or
                result.get("disposition") != request["disposition"] or
                not self.matches_scope(result) or
                result.get("evidence_accepted") is not False):
            self.notice.setText("Evidence preview did not match the selected record.")
            return
        self.preview_data = result
        self.preview_request = request
        lines = [
            "DISPOSITION: " + str(result.get("disposition")),
            "CRITERION: " + str(result.get("criterion_number")),
            str(self.criteria_by_number.get(result.get("criterion_number"), {}).get("requirement", "")),
            "SOURCE PROJECTION: " + str(result.get("projection_sha256")),
            "FROZEN SHA: " + str(result.get("target_sha")),
            "SOURCE: " + str(result.get("source_reference") or "No static proof"),
            "EXCERPT SHA-256: " + str(
                result.get("source_excerpt_sha256") or "Not applicable"
            ),
            "PREVIEW DIGEST: " + str(result.get("preview_digest")),
            "PREVIOUS REVIEW: " + str(
                result.get("previous_disposition") or "None"
            ),
            "",
            "FROZEN SOURCE EXCERPT (read-only):",
            str(result.get("preview_excerpt") or "Not applicable"),
            "",
            "TECHNICAL RATIONALE:",
            str(result.get("rationale")),
            "",
            "LIMITATIONS:",
            str(result.get("limitations")),
            "",
            "No evidence trust promotion, PASS/FAIL or dynamic test.",
        ]
        self.preview_view.setPlainText("\n".join(lines))
        self.record_button.setEnabled(True)
        self.notice.setText(
            "Review the disposition, source and rationale. Confirm & record moves to the next pending criterion."
            if self.guided else "Ready for explicit human confirmation.")

    def record(self):
        if self.shared_scope is not None:
            self.record_shared_scope()
            return
        preview = self.preview_data
        if (not self.same_ticket() or not preview or not self.record_button.isEnabled()
                or self.preview_request != self.review_payload()):
            return
        question = (
            "Record this evidence qualification in the append-only "
            "assessment review ledger?\n\n"
            "The existing candidate remains UNVERIFIED.\n"
            "No tests, security finding, PASS/FAIL or Master revision."
        )
        # In guided mode the primary action is itself the explicit human
        # confirmation of the exact, visible read-only preview.
        if not self.guided and QMessageBox.question(
            self, "Confirm evidence qualification", question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        payload = self.review_payload()
        payload.update({
            "preview_digest": preview["preview_digest"],
            "expected_previous_id": preview["expected_previous_id"],
            "confirmed": True,
        })
        self.record_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.notice.setText("Recording confirmed source qualification…")
        self.writing = True
        self.setEnabled(False)
        self.bridge.call("t05-record", payload=payload,
                         callback=lambda result, error: self.recorded(result, error, payload))

    def recorded(self, result, error, request):
        self.writing = False
        self.setEnabled(True)
        if not self.same_ticket():
            self.record_button.setEnabled(False)
            self.preview_button.setEnabled(False)
            return
        if error or not isinstance(result, dict) or not (
            result.get("saved") is True or result.get("already_recorded") is True
        ):
            self.notice.setText(
                "Evidence qualification was NOT confirmed: " + str(error or "No recorded response")
                + ". Reopen preview before retrying."
            )
            self.preview_button.setEnabled(not self.guided)
            self.invalidate_preview()
            if self.guided:
                self.notice.setText("Record not confirmed. Reload the canonical queue before retrying.")
            return
        if (result.get("candidate_verification_state") != "unverified" or
                result.get("evidence_accepted") is not False or
                result.get("control_id") != self.control_id or
                result.get("evidence_id") != self.evidence_id or
                result.get("snapshot_id") != (self.loaded_binding or {}).get("snapshot_id") or
                result.get("criterion_number") != request["criterion_number"]):
            self.notice.setText(
                "Unexpected qualification acknowledgement. Check existing records."
            )
            return
        self.notice.setText(
            "Already recorded; no duplicate." if result.get("already_recorded")
            else "Evidence qualification recorded. Candidate remains UNVERIFIED."
        )
        self.preview_data = None
        self.drafts.pop(request["criterion_number"], None)
        self.preview_view.setPlainText(
            "Qualification ID: " + str(result.get("review_id"))
            + "\nNo evidence trust promotion or security verdict."
        )
        if callable(self.on_recorded):
            self.on_recorded()
        if self.guided:
            self.load_queue()
        else:
            self.load()
