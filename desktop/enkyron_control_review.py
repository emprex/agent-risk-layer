"""ENKYRON native 108-control applicability review.

All data and decisions travel through the canonical ARL backend. There is no
synthetic PASS, no test authorisation, no invented applicability or evidence.
"""
from PySide6.QtCore import Qt
import time
if __package__:
    from .enkyron_control_batch import BatchApplicabilityDialog, ResizableReviewWindow
else:
    from enkyron_control_batch import BatchApplicabilityDialog, ResizableReviewWindow
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QLabel, QListView, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QScrollArea, QSplitter, QVBoxLayout, QWidget,
)


def needs_first_review(entry):
    return entry.get("stage") == "applicability" and not entry.get("recorded_applicability")


def review_progress(items):
    recorded = sum(e.get("recorded_applicability") in
                   ("applicable", "not_applicable", "context_required") for e in items)
    deferred = sum(e.get("stage") == "applicability" and
                   e.get("recorded_applicability") == "context_required" for e in items)
    unreviewed = sum(needs_first_review(e) for e in items)
    test_planning = sum(e.get("stage") == "test" for e in items)
    return ("Recorded first reviews: {}/{} · Context required (recorded): {} · "
            "Not yet reviewed: {} · Test planning: {}.").format(
                recorded, len(items), deferred, unreviewed, test_planning
            )


def control_row_label(entry):
    stage = entry.get("stage")
    decision = entry.get("recorded_applicability")
    if stage == "applicability":
        state = "CONTEXT REQUIRED · RECORDED" if decision == "context_required" else "NEEDS REVIEW"
    elif decision == "not_applicable":
        state = "NOT APPLICABLE · RECORDED"
    else:
        state = {"test": "TEST PLANNING", "evidence": "EVIDENCE", "finding": "FINDING",
                 "remediation": "REMEDIATION", "retest": "RETEST", "approval": "APPROVAL",
                 "deployment_decision": "DEPLOYMENT DECISION"}.get(stage, "REVIEW")
    return "{} · [{}] · {}".format(entry.get("control_id", ""), state,
                                   entry.get("title") or entry.get("control_id", ""))


def next_pending_control_row(items, after_control_id):
    """Next first-review KB; recorded context gaps are never silently requeued."""
    if not isinstance(items, list) or not items:
        return None
    anchor = next(
        (i for i, entry in enumerate(items)
         if entry.get("control_id") == after_control_id), -1
    )
    # Skip the current row even if context_required legitimately keeps it pending.
    order = list(range(anchor + 1, len(items))) + list(range(0, anchor))
    return next(
        (i for i in order if needs_first_review(items[i])), None
    )


class ControlReviewDialog(QDialog):
    """One ticket, one canonical snapshot, one explicit human decision at a time."""

    def __init__(self, parent, bridge, ticket_id, on_recorded=None,
                 on_control_selected=None, initial_control_id=None):
        super().__init__(parent)
        self.bridge = bridge
        self.ticket_id = ticket_id
        self.on_recorded = on_recorded
        self.on_control_selected = on_control_selected
        self.selected_control_id = initial_control_id
        self.context = None
        self.detail = None
        self.preparation_by_id = {}
        self.detail_cache = {}
        self.prefetch_inflight = set()
        self.sequence = 0
        self.busy = False
        self.recorded_any = False
        self.batch_dialog = None
        self.finished.connect(self._refresh_parent_on_close)
        self.setWindowTitle("ENKYRON · 108-control assessment review")
        # Preserve the parent/ticket guard but expose a normal resizable
        # window with a working maximize button on the native desktop.
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
            Qt.WindowType.WindowSystemMenuHint |
            Qt.WindowType.WindowMinMaxButtonsHint |
            Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(720, 500)
        screen = parent.screen() if parent is not None else QApplication.primaryScreen()
        geometry = screen.availableGeometry() if screen else None
        width = min(1800, int(geometry.width() * 0.92)) if geometry else 1280
        height = min(1050, int(geometry.height() * 0.90)) if geometry else 850
        self.resize(max(720, width), max(500, height))

        root = QVBoxLayout(self)
        heading = QLabel("CANONICAL CONTROL APPLICABILITY — HUMAN REVIEW")
        heading.setStyleSheet("font-weight: bold; font-size: 15px;")
        root.addWidget(heading)
        intro = QLabel(
            "Inspect each control from the frozen ARL assessment. "
            "Select a decision and record a specific rationale. "
            "Applicability does not prove a security control passes, "
            "accept evidence, or authorise active tests."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)
        self.status = QLabel("Reading the current canonical 108-control queue…")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.horizontal_splitter = splitter
        splitter.setChildrenCollapsible(False)
        self.controls = QListWidget()
        self.controls.setObjectName("enkyronCanonicalControls")
        self.controls.setMinimumWidth(240)
        self.controls.setWordWrap(True)
        self.controls.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.controls.setResizeMode(QListView.ResizeMode.Adjust)
        self.controls.setUniformItemSizes(False)
        self.controls.currentItemChanged.connect(self.select_control)
        splitter.addWidget(self.controls)

        side = QWidget()
        side_l = QVBoxLayout(side)
        side_l.setContentsMargins(6, 0, 0, 0)
        self.title = QLabel("Choose a control")
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-size: 14px; font-weight: bold;")
        side_l.addWidget(self.title)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setPlaceholderText("Canonical control title, workflow stage and test objective")
        # Allow the engineer to enlarge the evidence checklist without
        # clipping the form or the confirmation buttons.
        self.detail_splitter = QSplitter(Qt.Orientation.Vertical)
        self.detail_splitter.setChildrenCollapsible(False)
        self.info.setMinimumHeight(130)
        self.detail_splitter.addWidget(self.info)

        self.form_scroll = QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setMinimumHeight(150)
        form = QWidget()
        form_l = QVBoxLayout(form)
        form_l.setContentsMargins(4, 4, 4, 4)
        form_l.addWidget(QLabel("Applicability decision (never a test verdict):"))
        self.decision = QComboBox()
        self.decision.addItem("Select a decision…", None)
        self.decision.addItem("Applicable — proceed to evidence/test planning", "applicable")
        self.decision.addItem("Architecture information missing", "context_required")
        self.decision.addItem("Not applicable — confirmed architecture facts required", "not_applicable")
        self.decision.currentIndexChanged.connect(self.validate_save)
        form_l.addWidget(self.decision)

        self.facts_heading = QLabel("Confirmed architecture facts for non-applicability:")
        form_l.addWidget(self.facts_heading)
        self.facts = QListWidget()
        self.facts.setMaximumHeight(90)
        self.facts.itemChanged.connect(self.validate_save)
        form_l.addWidget(self.facts)
        self.facts_help = QLabel(
            "Not applicable requires verified architecture facts. "
            "If none are recorded, choose Architecture information missing; "
            "the source Inspector cannot declare absence or approve scope."
        )
        self.facts_help.setObjectName("subtle")
        self.facts_help.setWordWrap(True)
        form_l.addWidget(self.facts_help)

        form_l.addWidget(QLabel("Specific human rationale (20–1800 characters):"))
        self.reason = QPlainTextEdit()
        self.reason.setPlaceholderText(
            "Explain this control's applicability to the current target architecture. "
            "If information is missing, state precisely what must be verified."
        )
        self.reason.setMinimumHeight(105)
        self.reason.textChanged.connect(self.validate_save)
        form_l.addWidget(self.reason)
        self.reason_feedback = QLabel(
            "Paste only your human rationale here (20–1800 characters), "
            "not the entire control checklist."
        )
        self.reason_feedback.setWordWrap(True)
        self.reason_feedback.setObjectName("subtle")
        form_l.addWidget(self.reason_feedback)
        self.confirm = QCheckBox(
            "I reviewed this exact control and confirm this is my own applicability decision."
        )
        self.confirm.toggled.connect(self.validate_save)
        form_l.addWidget(self.confirm)
        form_l.addStretch()
        self.form_scroll.setWidget(form)
        self.detail_splitter.addWidget(self.form_scroll)
        self.detail_splitter.setStretchFactor(0, 3)
        self.detail_splitter.setStretchFactor(1, 2)
        self.detail_splitter.setSizes([480, 370])
        side_l.addWidget(self.detail_splitter, 1)
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([int(width * 0.38), int(width * 0.62)])
        root.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        self.refresh = QPushButton("Reload canonical control queue")
        self.refresh.clicked.connect(self.load_queue)
        buttons.addWidget(self.refresh)
        self.expand_button = QPushButton("Maximise window")
        self.expand_button.clicked.connect(self.toggle_maximised)
        buttons.addWidget(self.expand_button)
        self.batch_button = QPushButton("Review batch (up to 10)…")
        self.batch_button.clicked.connect(self.open_batch)
        buttons.addWidget(self.batch_button)
        buttons.addStretch()
        self.save = QPushButton("Record human applicability decision")
        self.save.setObjectName("primary")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.save_decision)
        buttons.addWidget(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        root.addLayout(buttons)
        # The parent shows the dialog before starting asynchronous IPC.

    def open_batch(self):
        if self.batch_dialog is not None:
            self.batch_dialog.raise_()
            self.batch_dialog.activateWindow()
            return
        if self.busy or not self.context or not self.same_ticket():
            return
        # A reloaded canonical rationale is not an unsaved individual draft.
        detail = self.detail or {}
        recorded = detail.get("recorded_applicability")
        original = str(detail.get("applicability_reason") or "").strip() if recorded else ""
        if (self.reason.toPlainText().strip() != original or self.confirm.isChecked()
                or (recorded and self.decision.currentData() != recorded)):
            self.status.setText("Finish or clear the current individual draft before opening a batch.")
            return
        items = self.context.get("items") or []
        start = max(0, self.controls.currentRow())
        ids = [x["control_id"] for x in items[start:] if needs_first_review(x)][:10]
        if not ids:
            self.status.setText("No unreviewed controls after this selection. Recorded context gaps are not new reviews. "
                                "Select an earlier unreviewed control if any remain.")
            return
        dialog = BatchApplicabilityDialog(self, ids)
        self.batch_dialog = dialog
        # Independent normal window; prevent simultaneous edits/writes through
        # the individual review while the batch owns the review interaction.
        self.controls.setEnabled(False)
        self.form_scroll.setEnabled(False)
        self.refresh.setEnabled(False)
        self.save.setEnabled(False)

        def finished(_code):
            if self.batch_dialog is not dialog:
                return
            self.batch_dialog = None
            self.controls.setEnabled(True)
            self.form_scroll.setEnabled(True)
            self.refresh.setEnabled(not self.busy)
            if self.same_ticket():
                if dialog.saved or dialog.uncertain:
                    self.recorded_any = self.recorded_any or dialog.saved
                    if dialog.saved:
                        self.selected_control_id = dialog.last_recorded
                    self.load_queue(select_next=dialog.saved)
                else:
                    self.validate_save()
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def reject(self):
        if self.batch_dialog is not None:
            if self.batch_dialog.busy:
                self.batch_dialog.raise_()
                return
            self.batch_dialog.reject()
        super().reject()

    def closeEvent(self, event):
        if self.batch_dialog is not None:
            if self.batch_dialog.busy:
                event.ignore()
                self.batch_dialog.raise_()
                return
            self.batch_dialog.reject()
        super().closeEvent(event)

    def toggle_maximised(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "expand_button"):
            self.expand_button.setText(
                "Restore window" if self.isMaximized() else "Maximise window"
            )

    def same_ticket(self):
        return self.isVisible() and self.parent().current_id == self.ticket_id

    def load_queue(self, select_next=False):
        if self.busy or self.batch_dialog is not None:
            return
        started_at = time.monotonic()
        self.busy = True
        self.sequence += 1
        sequence = self.sequence
        self.refresh.setEnabled(False)
        self.save.setEnabled(False)
        self.status.setText("Verifying the current frozen Git target and 108-control register…")
        self.context = None
        self.detail = None
        self.preparation_by_id = {}
        self.detail_cache = {}
        self.prefetch_inflight.clear()
        self.controls.blockSignals(True)
        self.controls.clear()
        self.controls.blockSignals(False)
        self.info.clear()

        def loaded(data, error):
            if sequence != self.sequence or not self.same_ticket():
                return
            self.busy = False
            self.refresh.setEnabled(True)
            if error or not isinstance(data, dict) or data.get("total") != 108:
                self.status.setText(
                    "Control queue unavailable: " + str(error or "Incomplete canonical response")
                )
                return
            self.context = data
            proposal = data.get("preparation") or {}
            prepared = proposal.get("dossiers") or []
            if (proposal.get("available") is True and
                    proposal.get("snapshot_id") == data.get("snapshot_id") and
                    proposal.get("target_sha") == data.get("target_sha") and
                    proposal.get("controls_total") == 108 and
                    len(prepared) == 108):
                self.preparation_by_id = {
                    p["control_id"]: p for p in prepared
                    if isinstance(p, dict) and p.get("control_id")
                }
            items = data.get("items")
            if not isinstance(items, list) or len(items) != 108:
                self.status.setText("Control queue refused: incomplete 108-control register.")
                return
            stages = {
                "applicability": "Needs scope review",
                "test": "Test planning",
                "evidence": "Evidence collection",
                "finding": "Finding review",
                "remediation": "Remediation",
                "retest": "Retest required",
                "approval": "Approval",
                "deployment_decision": "Human decision"
            }
            for entry in items:
                control_id = str(entry.get("control_id") or "")
                title = str(entry.get("title") or control_id)
                item = QListWidgetItem(control_row_label(entry))
                item.setToolTip(
                    "{}\nStage: {}\nRecorded applicability: {}\n"
                    "Applicability is not a test verdict.".format(
                        title, stages.get(entry.get("stage"), "Review required"),
                        entry.get("recorded_applicability") or "No recorded revision"
                    )
                )
                item.setData(Qt.ItemDataRole.UserRole, control_id)
                self.controls.addItem(item)
            pending = (data.get("stages") or {}).get("applicability", 0)
            timings = data.get("load_timings_ms") or {}
            timing_note = ""
            keys = ("scope_binding", "canonical_graph",
                    "evidence_preparation", "final_verification")
            if (isinstance(timings, dict) and
                    all(isinstance(timings.get(key), (int, float))
                        and not isinstance(timings.get(key), bool)
                        and 0 <= timings[key] <= 600000 for key in keys)):
                timing_note = (
                    " [binding {:.1f}s, graph {:.1f}s, "
                    "checklists {:.1f}s, final check {:.1f}s]"
                ).format(*(timings[key] / 1000 for key in keys))
            self.status.setText(
                "{} {} still need applicability resolution. "
                "{} evidence checklists prepared. No tests authorised. "
                "Snapshot {}. Queue loaded in {:.1f}s.{}".format(
                    review_progress(items), pending, len(self.preparation_by_id),
                    data["snapshot_id"], time.monotonic() - started_at, timing_note
                )
            )
            if select_next:
                row = next_pending_control_row(items, self.selected_control_id)
                if row is None:
                    row = next(
                        (i for i, entry in enumerate(items)
                         if entry.get("control_id") == self.selected_control_id), 0
                    )
            else:
                row = next(
                    (i for i, entry in enumerate(items)
                     if entry.get("control_id") == self.selected_control_id), 0
                )
            self.controls.setCurrentRow(row)
            self.batch_button.setEnabled(any(needs_first_review(e) for e in items))
            if not any(needs_first_review(e) for e in items):
                self.status.setText(self.status.text() +
                    " First review pass complete. Close to return to Evidence Requests; resolve recorded context gaps separately.")

        self.bridge.call("control-queue", self.ticket_id, callback=loaded)

    def select_control(self, current, _previous):
        started_at = time.monotonic()
        self.sequence += 1
        sequence = self.sequence
        self.detail = None
        self.save.setEnabled(False)
        self.confirm.setChecked(False)
        self.confirm.setEnabled(True)
        self.reason.setReadOnly(False)
        self.reason.clear()
        self.info.clear()
        self.facts.clear()
        self.facts.setEnabled(True)
        self.decision.setEnabled(True)
        self.decision.setCurrentIndex(0)
        if not current or not self.context or not self.same_ticket():
            return
        control_id = current.data(Qt.ItemDataRole.UserRole)
        self.selected_control_id = control_id
        if callable(self.on_control_selected):
            self.on_control_selected(self.ticket_id, control_id)
        self.title.setText("{} · Reading canonical detail…".format(control_id))
        self.info.setPlainText("Checking snapshot and current applicability revision…")

        def loaded(data, error):
            if sequence != self.sequence or not self.same_ticket():
                return
            if error or not isinstance(data, dict) or not data.get("available"):
                self.info.setPlainText(
                    "Control detail unavailable: " + str(error or "Canonical check failed")
                )
                return
            if (data.get("control_id") != control_id or
                    data.get("snapshot_id") != self.context.get("snapshot_id")):
                self.info.setPlainText("Control detail refused: snapshot or ID changed.")
                return
            self.detail = data
            self.detail_cache[control_id] = data
            self.save.setText("Record human applicability decision")
            recorded = data.get("recorded_applicability")
            correction = (data.get("stage") == "test" and
                          data.get("correction_allowed") is True)
            reviewable = data.get("stage") == "applicability" or correction
            if recorded in ("applicable", "not_applicable", "context_required"):
                self.decision.setCurrentIndex(self.decision.findData(recorded))
                self.reason.setPlainText(data.get("applicability_reason") or "")
                self.reason.verticalScrollBar().setValue(0)
            self.reason.setReadOnly(not reviewable)
            self.decision.setEnabled(reviewable)
            self.facts.setEnabled(reviewable)
            self.confirm.setEnabled(reviewable)
            if correction:
                self.save.setText("Record corrected applicability revision")
            self.title.setText("{} · {} (detail {:.1f}s)".format(
                control_id, data.get("title", ""), time.monotonic() - started_at
            ))
            self._prefetch_next_control(control_id)
            preparation = self.preparation_by_id.get(control_id) or {}
            requirements = preparation.get("required_evidence") or []
            route_labels = {
                "machine_collectable": "Source/configuration metadata to inspect",
                "human_only": "Document or accountable human evidence to request",
                "active_test_or_runtime": "Runtime observation: separate test authorisation required"
            }
            proof_lines = []
            for requirement in requirements:
                route = route_labels.get(
                    requirement.get("route"), "Requires manual classification"
                )
                proof_lines.append(
                    "{}. {}\n   HOW TO OBTAIN: {}\n   STATUS: Not verified".format(
                        requirement.get("number", len(proof_lines) + 1),
                        requirement.get("requirement", ""),
                        route
                    )
                )
            if not proof_lines:
                proof_lines = [
                    "No complete canonical evidence checklist was prepared. "
                    "Do not assume there are no requirements."
                ]
            self.info.setPlainText("\n".join([
                "YOUR NEXT STEP",
                str(preparation.get("next_step") or data.get("next_action", "")),
                "",
                "CURRENT ASSESSMENT STATE",
                "Category: " + str(data.get("category", "")),
                "Stage: " + str(data.get("stage", "")),
                "Applicability: " + str(data.get("applicability_status", "")),
                ("Recorded explanation: " if recorded else
                 "Initial evaluation explanation (not a recorded human review): ")
                + str(data.get("applicability_reason") or ""),
                "",
                "ARL-PREPARED EVIDENCE CHECKLIST · HUMAN VERIFICATION REQUIRED",
                *proof_lines,
                "",
                "CANONICAL SECURITY QUESTION",
                str(data.get("check_objective", "")),
                "Assessment method: " + str(data.get("check_method", "")),
                "",
                "Snapshot: " + str(data.get("snapshot_id", "")),
                "Target SHA: " + str(data.get("target_sha", "")),
                "ARL has not accepted evidence, approved tests or determined PASS/FAIL.",
            ]))
            self.info.verticalScrollBar().setValue(0)
            for fact in data.get("confirmed_facts") or []:
                fact_item = QListWidgetItem(fact)
                fact_item.setFlags(fact_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                fact_item.setCheckState(Qt.CheckState.Unchecked)
                self.facts.addItem(fact_item)
            n_a = self.decision.model().item(3)
            if n_a:
                n_a.setEnabled(self.facts.count() > 0)
            self.validate_save()

        cached = self.detail_cache.get(control_id)
        if cached and cached.get("snapshot_id") == self.context.get("snapshot_id"):
            loaded(cached, None)
        else:
            self.bridge.call(
                "control-detail",
                payload={"ticket_id": self.ticket_id, "control_id": control_id},
                callback=loaded,
            )

    def _prefetch_next_control(self, current_id):
        """Read only the next pending KB during human review; never pre-decide."""
        context = self.context or {}
        items = context.get("items") or []
        next_row = next_pending_control_row(items, current_id)
        if next_row is None:
            return
        next_id = items[next_row]["control_id"]
        if next_id in self.detail_cache or next_id in self.prefetch_inflight:
            return
        self.prefetch_inflight.add(next_id)
        expected_snapshot = context.get("snapshot_id")
        expected_sha = context.get("target_sha")

        def received(data, error):
            self.prefetch_inflight.discard(next_id)
            if (error or not self.same_ticket() or
                    self.context is not context or
                    not isinstance(data, dict) or
                    data.get("available") is not True or
                    data.get("control_id") != next_id or
                    data.get("snapshot_id") != expected_snapshot or
                    data.get("target_sha") != expected_sha or
                    data.get("stage") != "applicability"):
                return
            # Backend optimistic-concurrency digest is verified again on save.
            self.detail_cache[next_id] = data

        self.bridge.call(
            "control-detail",
            payload={"ticket_id": self.ticket_id, "control_id": next_id},
            callback=received,
        )

    def selected_facts(self):
        return [
            self.facts.item(i).text()
            for i in range(self.facts.count())
            if self.facts.item(i).checkState() == Qt.CheckState.Checked
        ]

    def validate_save(self, *_args):
        detail = self.detail or {}
        decision = self.decision.currentData()
        reason = self.reason.toPlainText().strip()
        length = len(reason)
        if length > 1800:
            self.reason_feedback.setText(
                "Justification too long: {} / 1800 characters. "
                "Remove {} characters. Paste only the specific human rationale, "
                "not the control checklist.".format(length, length - 1800)
            )
            self.reason_feedback.setStyleSheet("color: #a11b1b; font-weight: 600;")
        elif length < 20:
            self.reason_feedback.setText(
                "Justification: {} / 1800 characters. "
                "At least 20 characters required.".format(length)
            )
            self.reason_feedback.setStyleSheet("")
        else:
            self.reason_feedback.setText(
                "Justification: {} / 1800 characters.".format(length)
            )
            self.reason_feedback.setStyleSheet("")
        correction = (detail.get("stage") == "test" and
                      detail.get("correction_allowed") is True)
        reviewable = detail.get("stage") == "applicability" or correction
        allowed = (
            not self.busy and self.batch_dialog is None and self.same_ticket() and reviewable
            and decision in ("applicable", "context_required", "not_applicable")
            and 20 <= len(reason) <= 1800
            and self.confirm.isChecked()
            and (decision != "not_applicable" or bool(self.selected_facts()))
            and (not correction or
                 reason != str(detail.get("applicability_reason") or "").strip())
            and (not detail.get("recorded_applicability") or
                 decision != detail["recorded_applicability"] or
                 reason != str(detail.get("applicability_reason") or "").strip())
        )
        self.save.setEnabled(bool(allowed))


    def confirm_decision(self, control, decision, rationale):
        """Review full rationale in a scrollable field; keep Yes/No on screen."""
        dialog = ResizableReviewWindow(self, "Confirm canonical human applicability",
                                       width=760, height=550)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        layout = QVBoxLayout(dialog)
        headline = QLabel(
            "Control: {}\\nDecision: {}\\nSnapshot: {}".format(
                control["control_id"], decision, control["snapshot_id"]
            )
        )
        headline.setWordWrap(True)
        layout.addWidget(headline)
        layout.addWidget(QLabel("Human rationale — review before recording:"))
        rationale_view = QPlainTextEdit(dialog)
        rationale_view.setReadOnly(True)
        rationale_view.setPlainText(rationale)
        layout.addWidget(rationale_view, 1)
        warning = QLabel(
            "This records an append-only human decision. No evidence is "
            "accepted and no test is authorised. Proceed?"
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes |
            QDialogButtonBox.StandardButton.No, parent=dialog
        )
        buttons.button(QDialogButtonBox.StandardButton.Yes).clicked.connect(dialog.accept)
        no = buttons.button(QDialogButtonBox.StandardButton.No)
        no.clicked.connect(dialog.reject)
        no.setDefault(True)
        no.setFocus()
        footer = QHBoxLayout()
        footer.addWidget(dialog.maximise_control())
        footer.addStretch()
        footer.addWidget(buttons)
        layout.addLayout(footer)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _refresh_parent_on_close(self, _code):
        """Refresh the heavier evidence workplan once, not after every control."""
        if (self.recorded_any and callable(self.on_recorded) and
                self.parent() is not None and
                self.parent().current_id == self.ticket_id):
            self.on_recorded()

    def _advance_after_saved_revision(self, result, seconds):
        """Advance from the SAVED KB, not the first pending KB in the register."""
        current = self.context or {}
        if result.get("correction") is True:
            self._complete_corrective_revision(result, seconds)
            return
        items = current.get("items")
        stages = current.get("stages")
        next_stage = result.get("next_stage")
        decision = result.get("decision")
        allowed_stages = {
            "applicability", "test", "evidence", "finding", "remediation",
            "retest", "approval", "deployment_decision",
        }
        remains_pending = (
            next_stage == "applicability" and decision == "context_required"
        )
        if (result.get("snapshot_id") != current.get("snapshot_id") or
                not isinstance(items, list) or len(items) != 108 or
                not isinstance(stages, dict) or
                next_stage not in allowed_stages or
                (next_stage == "applicability" and not remains_pending) or
                decision not in ("applicable", "not_applicable", "context_required")):
            self.load_queue(select_next=True)
            return
        matches = [
            (i, item) for i, item in enumerate(items)
            if item.get("control_id") == result.get("control_id")
        ]
        if (len(matches) != 1 or matches[0][1].get("stage") != "applicability" or
                not isinstance(stages.get("applicability"), int) or
                stages["applicability"] < 1 or
                not isinstance(stages.get(next_stage), int)):
            self.load_queue(select_next=True)
            return
        current_row, item = matches[0]
        item["recorded_applicability"] = decision
        if self.controls.item(current_row) is not None:
            self.controls.item(current_row).setText(control_row_label(item))
        if not remains_pending:
            item["stage"] = next_stage
            stages["applicability"] -= 1
            stages[next_stage] += 1
        # An accepted context_required revision retains the applicability stage,
        # but its reason/digest have changed: never display cached details.
        self.detail_cache.pop(result["control_id"], None)
        self.detail = None
        self.save.setEnabled(False)
        note = (
            "Architecture context still required; this control remains pending. "
            if remains_pending else ""
        )
        self.status.setText(
            "Recorded {} for {} · revision {} ({:.1f}s). "
            "{}{} still need applicability review. "
            "Use Reload for a fresh canonical 108-control queue.".format(
                decision, result["control_id"], result["revision_id"],
                seconds, note, stages["applicability"]
            )
        )
        self.status.setText(self.status.text() + " " + review_progress(items))
        next_row = next_pending_control_row(items, result["control_id"])
        if next_row is None:
            self.batch_button.setEnabled(False)
            self.controls.blockSignals(True)
            self.controls.setCurrentRow(-1)
            self.controls.blockSignals(False)
            self.controls.setCurrentRow(current_row)
            self.status.setText(self.status.text() +
                " First review pass complete. Close to return to Evidence Requests; resolve recorded context gaps separately.")
        else:
            self.controls.setCurrentRow(next_row)

    def _complete_corrective_revision(self, result, seconds):
        """Update the current control stage, preserve queue and show the new revision."""
        current = self.context or {}
        items, stages = current.get("items"), current.get("stages")
        next_stage = result.get("next_stage")
        valid_stages = {
            "applicability", "test", "evidence", "finding",
            "remediation", "retest", "approval", "deployment_decision"
        }
        matches = [
            (i, item) for i, item in enumerate(items or [])
            if item.get("control_id") == result.get("control_id")
        ]
        if (result.get("snapshot_id") != current.get("snapshot_id") or
                not isinstance(items, list) or len(items) != 108 or
                not isinstance(stages, dict) or next_stage not in valid_stages or
                len(matches) != 1 or matches[0][1].get("stage") != "test"):
            self.load_queue()
            return
        row, item = matches[0]
        item["stage"] = next_stage
        if result.get("decision") in ("applicable", "not_applicable", "context_required"):
            item["recorded_applicability"] = result["decision"]
        if self.controls.item(row) is not None:
            self.controls.item(row).setText(control_row_label(item))
        if next_stage != "test":
            if not isinstance(stages.get("test"), int) or stages["test"] < 1:
                self.load_queue()
                return
            if not isinstance(stages.get(next_stage), int):
                self.load_queue()
                return
            stages["test"] -= 1
            stages[next_stage] += 1
        self.detail_cache.pop(result["control_id"], None)
        self.detail = None
        self.save.setEnabled(False)
        self.status.setText(
            "Corrective revision {} saved for {} ({:.1f}s). "
            "Prior revision preserved. No tests authorised.".format(
                result["revision_id"], result["control_id"], seconds
            )
        )
        # Re-read ONLY this KB from canonical ARL to verify the correction.
        self.controls.blockSignals(True)
        self.controls.setCurrentRow(-1)
        self.controls.blockSignals(False)
        self.controls.setCurrentRow(row)

    def save_decision(self):
        if not self.save.isEnabled() or not self.detail or not self.same_ticket():
            return
        control = self.detail
        decision = self.decision.currentData()
        rationale = self.reason.toPlainText().strip()
        facts = self.selected_facts()
        if not self.confirm_decision(control, decision, rationale):
            return
        started_at = time.monotonic()
        self.busy = True
        self.save.setEnabled(False)
        self.refresh.setEnabled(False)
        self.controls.setEnabled(False)
        self.status.setText("Recording the human decision in canonical ARL…")
        payload = {
            "ticket_id": self.ticket_id,
            "control_id": control["control_id"],
            "snapshot_id": control["snapshot_id"],
            "evaluation_digest": control["evaluation_digest"],
            "decision": decision,
            "reason": rationale,
            "architecture_fact_ids": facts,
            "confirmed": True,
            "correction": control.get("stage") == "test",
        }

        def recorded(result, error):
            if not self.same_ticket():
                return
            self.busy = False
            self.controls.setEnabled(True)
            self.refresh.setEnabled(True)
            if error or not isinstance(result, dict) or result.get("saved") is not True:
                self.status.setText(
                    "Canonical decision NOT confirmed: " + str(error or "Unverified response")
                    + ". Reload before retrying."
                )
                self.validate_save()
                return
            self.recorded_any = True
            self._advance_after_saved_revision(
                result, time.monotonic() - started_at
            )

        self.bridge.call(
            "control-applicability-save", payload=payload, callback=recorded
        )
