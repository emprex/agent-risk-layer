"""Native batch applicability review; no write before explicit human confirmation."""
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QGroupBox, QHBoxLayout,
    QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)


class ResizableReviewWindow(QDialog):
    """Normal top-level window, constrained initially to the current monitor."""

    def __init__(self, parent, title, width=1100, height=720):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
            Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinMaxButtonsHint |
            Qt.WindowType.WindowCloseButtonHint
        )
        self.setWindowModality(Qt.WindowModality.NonModal)
        screen = parent.screen() if parent is not None else QApplication.primaryScreen()
        geometry = screen.availableGeometry() if screen else None
        if geometry:
            w = min(width, max(320, geometry.width() - 64))
            h = min(height, max(300, geometry.height() - 80))
            self.setMinimumSize(min(620, w), min(400, h))
            self.resize(w, h)
            self.move(geometry.center().x() - w // 2, geometry.center().y() - h // 2)
        else:
            self.setMinimumSize(620, 400)
            self.resize(width, height)

    def maximise_control(self):
        self.expand_button = QPushButton("Maximise window")
        self.expand_button.clicked.connect(self.toggle_maximised)
        return self.expand_button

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


class ReviewTextWindow(ResizableReviewWindow):
    """Editable brief or JSON; no static QInputDialog width constraints."""

    def __init__(self, parent, title, instruction, initial="", action="OK"):
        super().__init__(parent, title, width=960, height=620)
        root = QVBoxLayout(self)
        label = QLabel(instruction)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(label)
        self.editor = QPlainTextEdit()
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.editor.setPlainText(initial)
        root.addWidget(self.editor, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.maximise_control())
        buttons.addStretch()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.submit_button = QPushButton(action)
        self.submit_button.setObjectName("primary")
        self.submit_button.clicked.connect(self.accept)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.submit_button)
        root.addLayout(buttons)
        self.editor.setFocus()

    def text(self):
        return self.editor.toPlainText()


def parse_batch_drafts(text, snapshot, sha, allowed_ids):
    obj = json.loads(text)
    if not isinstance(obj, dict) or obj.get("snapshot_id") != snapshot or obj.get("target_sha") != sha:
        raise ValueError("Drafts do not match this exact frozen snapshot and Git SHA.")
    rows = obj.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10:
        raise ValueError("Paste 1–10 proposals.")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid draft row.")
        cid = row.get("control_id")
        reason = row.get("reason")
        if (not isinstance(cid, str) or cid not in allowed_ids or cid in seen
                or row.get("decision") not in ("applicable", "context_required")
                or not isinstance(reason, str) or not 20 <= len(reason.strip()) <= 1000):
            raise ValueError("Invalid, duplicate or out-of-scope draft.")
        seen.add(cid)
    return rows


class BatchApplicabilityDialog(ResizableReviewWindow):
    def __init__(self, parent, control_ids):
        super().__init__(parent, "ENKYRON · Batch applicability review", width=1200, height=850)
        self.review = parent
        self.bridge = parent.bridge
        self.control_ids = list(control_ids)
        self.snapshot = parent.context["snapshot_id"]
        self.sha = parent.context["target_sha"]
        self.snapshot_digest = None
        self.rows = {}
        self.busy = False
        self.saved = False
        self.uncertain = False
        self.last_recorded = None
        self.text_window = None
        root = QVBoxLayout(self)
        intro = QLabel("Prepare up to 10 controls together. Review and edit each proposal, then confirm the selected rows once. "
                       "Skip any uncertain draft. No PASS/FAIL, evidence acceptance or active test permission.")
        intro.setWordWrap(True)
        root.addWidget(intro)
        self.status = QLabel("Reading exact canonical control details…")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        tools = QHBoxLayout()
        self.advice = QPushButton("Prepare drafts with local AI…")
        self.advice.clicked.connect(self.request_advice)
        self.paste = QPushButton("Paste prepared JSON drafts…")
        self.paste.clicked.connect(self.paste_drafts)
        tools.addWidget(self.advice)
        tools.addWidget(self.paste)
        tools.addStretch()
        root.addLayout(tools)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.contents = QWidget()
        self.content_layout = QVBoxLayout(self.contents)
        self.scroll.setWidget(self.contents)
        root.addWidget(self.scroll, 1)
        review_notice = QLabel("Review every non-skipped decision and rationale before recording.")
        review_notice.setWordWrap(True)
        root.addWidget(review_notice)
        self.confirm = QCheckBox("I approve all selected rows after individual review.")
        self.confirm.toggled.connect(self.validate)
        root.addWidget(self.confirm)
        buttons = QHBoxLayout()
        buttons.addWidget(self.maximise_control())
        buttons.addStretch()
        self.save = QPushButton("Record reviewed batch")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.record)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.save)
        buttons.addWidget(self.close_button)
        root.addLayout(buttons)
        self.set_busy(True)
        QTimer.singleShot(0, self.load)

    def bound(self, data):
        return (isinstance(data, dict) and data.get("snapshot_id") == self.snapshot
                and data.get("target_sha") == self.sha and self.review.same_ticket())

    def payload(self, ids=None):
        return {"ticket_id": self.review.ticket_id, "snapshot_id": self.snapshot,
                "target_sha": self.sha, "control_ids": self.control_ids if ids is None else ids}

    def set_busy(self, busy):
        self.busy = busy
        editable = not busy and self.text_window is None and not self.uncertain
        self.scroll.setEnabled(editable)
        self.close_button.setEnabled(not busy)
        self.advice.setEnabled(editable and bool(self.rows))
        self.paste.setEnabled(editable and bool(self.rows))
        self.confirm.setEnabled(editable)
        self.validate()

    def open_text_window(self, title, instruction, initial, action, on_accept):
        if self.busy or self.uncertain or not self.review.same_ticket():
            return
        if self.text_window is not None:
            self.text_window.raise_()
            self.text_window.activateWindow()
            return
        window = ReviewTextWindow(self, title, instruction, initial, action)
        self.text_window = window
        self.set_busy(False)

        def finished(code):
            if self.text_window is not window:
                return
            self.text_window = None
            text = window.text()
            window.deleteLater()
            self.set_busy(False)
            if (code == QDialog.DialogCode.Accepted and self.isVisible()
                    and self.review.same_ticket() and not self.uncertain):
                on_accept(text)

        window.finished.connect(finished)
        window.show()
        window.raise_()
        window.activateWindow()

    def load(self):
        def loaded(data, error):
            if error or not self.bound(data) or data.get("available") is not True:
                self.status.setText("Batch unavailable: " + str(error or "Unverified response"))
                self.uncertain = True
                self.set_busy(False)
                return
            self.snapshot_digest = data.get("snapshot_digest")
            source_rows = data.get("rows")
            if (not isinstance(source_rows, list)
                    or any(not isinstance(row, dict) or row.get("control_id") not in self.control_ids
                           or not isinstance(row.get("evaluation_digest"), str)
                           or len(row["evaluation_digest"]) != 64
                           or row.get("snapshot_digest") != self.snapshot_digest for row in source_rows)
                    or len({row["control_id"] for row in source_rows}) != len(source_rows)):
                self.status.setText("Batch refused: invalid canonical detail.")
                self.uncertain = True
                self.set_busy(False)
                return
            for row in source_rows:
                cid = row["control_id"]
                card = QGroupBox()
                layout = QVBoxLayout(card)
                heading = QLabel(cid + " · " + row["title"])
                heading.setWordWrap(True)
                heading.setTextFormat(Qt.TextFormat.PlainText)
                heading.setStyleSheet("font-weight: 600;")
                layout.addWidget(heading)
                context = QLabel("Scope: " + ", ".join(row.get("applicability_scope") or ["Review required"])
                                 + "\n" + row.get("objective", ""))
                context.setWordWrap(True)
                layout.addWidget(context)
                decision = QComboBox()
                decision.addItem("Skip — review separately", None)
                decision.addItem("Applicable", "applicable")
                decision.addItem("Architecture information missing", "context_required")
                decision.setCurrentIndex(max(0, decision.findData(row.get("draft_decision"))))
                layout.addWidget(decision)
                reason = QPlainTextEdit(row.get("draft_reason", ""))
                reason.setPlaceholderText("Specific rationale or missing architecture information (20–1000 characters).")
                reason.setMinimumHeight(82)
                reason.setMaximumHeight(132)
                reason.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                layout.addWidget(reason)
                self.rows[cid] = (row, decision, reason)
                decision.currentIndexChanged.connect(self.edited)
                reason.textChanged.connect(self.edited)
                self.content_layout.addWidget(card)
            self.content_layout.addStretch()
            self.status.setText("{} new review rows. Previously recorded or non-pending controls skipped: {}. "
                                "For context-required rows ARL prefixes the rationale with 'Architecture information missing. Missing information: '."
                                .format(len(self.rows), ", ".join(data.get("skipped", [])) or "none"))
            self.set_busy(False)
        self.bridge.call("control-batch-preview", payload=self.payload(), callback=loaded)

    def edited(self, *_):
        self.confirm.setChecked(False)
        self.validate()

    def chosen(self):
        rows = []
        for cid, (source, decision, reason) in self.rows.items():
            value = decision.currentData()
            if value:
                rows.append({"control_id": cid, "decision": value,
                             "reason": reason.toPlainText().strip(),
                             "evaluation_digest": source["evaluation_digest"]})
        return rows

    def validate(self, *_):
        chosen = self.chosen()
        self.save.setEnabled(not self.busy and self.text_window is None and not self.uncertain and bool(self.snapshot_digest)
                             and bool(chosen) and self.confirm.isChecked()
                             and all(20 <= len(row["reason"]) <= 1000 for row in chosen))

    def apply_drafts(self, rows):
        for row in rows:
            _, decision, reason = self.rows[row["control_id"]]
            decision.setCurrentIndex(decision.findData(row["decision"]))
            reason.setPlainText(row["reason"])
        self.edited()

    def paste_drafts(self):
        self.open_text_window(
            "ENKYRON · Import proposed decisions",
            "Paste JSON containing snapshot_id, target_sha and rows (control_id, decision, reason).",
            "", "Import drafts", self.import_drafts
        )

    def import_drafts(self, raw):
        try:
            rows = parse_batch_drafts(raw, self.snapshot, self.sha, set(self.rows))
        except (ValueError, TypeError) as error:
            self.status.setText("Draft import refused: " + str(error))
            return
        self.apply_drafts(rows)
        self.status.setText("Imported {} unverified proposals. Review each selected row; nothing recorded.".format(len(rows)))

    def request_advice(self):
        self.open_text_window(
            "ENKYRON · Local AI architecture brief",
            "Enter a verified, source-grounded architecture brief for this snapshot. "
            "Do not include secrets, credentials or personal data. Only this brief and canonical control metadata "
            "will be sent to the local Ollama service at 127.0.0.1.",
            getattr(self.review, "batch_architecture_brief", ""),
            "Prepare drafts", self.prepare_advice
        )

    def prepare_advice(self, brief):
        if not 40 <= len(brief.strip()) <= 6500:
            self.status.setText("A source-grounded brief of 40–6500 characters is required.")
            return
        self.review.batch_architecture_brief = brief.strip()
        self.confirm.setChecked(False)
        self.set_busy(True)
        self.status.setText("Local model is preparing advisory drafts. No decisions are being recorded.")
        def received(data, error):
            self.set_busy(False)
            if error or not self.bound(data) or data.get("snapshot_digest") != self.snapshot_digest:
                self.status.setText("Local draft preparation unavailable: " + str(error or "Snapshot mismatch"))
                return
            try:
                rows = parse_batch_drafts(json.dumps({"snapshot_id": self.snapshot, "target_sha": self.sha,
                    "rows": data.get("drafts")}), self.snapshot, self.sha, set(self.rows))
            except (ValueError, TypeError) as failure:
                self.status.setText("Drafts refused: " + str(failure))
                return
            self.apply_drafts(rows)
            self.status.setText("Unverified local AI proposals loaded. Review or edit every selected row before recording.")
        payload = self.payload(list(self.rows))
        payload["architecture_brief"] = brief.strip()
        self.bridge.call("control-batch-advice", payload=payload, callback=received)

    def record(self):
        if not self.save.isEnabled() or not self.review.same_ticket():
            return
        rows = self.chosen()
        ids = [r["control_id"] for r in rows]
        payload = {"ticket_id": self.review.ticket_id, "snapshot_id": self.snapshot,
                   "target_sha": self.sha, "snapshot_digest": self.snapshot_digest,
                   "confirmed": True, "rows": rows}
        self.set_busy(True)
        self.status.setText("Recording the explicitly reviewed canonical batch…")
        def recorded(data, error):
            if (error or not self.bound(data) or data.get("saved") is not True
                    or data.get("count") != len(ids) or data.get("control_ids") != ids):
                self.uncertain = True
                self.set_busy(False)
                self.status.setText("Batch not confirmed: " + str(error or "Unverified response")
                                    + ". Close and reload canonical state before retrying.")
                return
            self.saved = True
            self.last_recorded = ids[-1]
            self.set_busy(False)
            self.accept()
        self.bridge.call("control-batch-save", payload=payload, callback=recorded)

    def reject(self):
        if not self.busy:
            if self.text_window is not None:
                self.text_window.reject()
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            if self.text_window is not None:
                self.text_window.reject()
            super().closeEvent(event)
