"""Regression coverage for ENKYRON 108-control confirmation and fast advancement.

Run: QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_enkyron_control_review_gui
Skipped on hosts without PySide6; no PostgreSQL, Git target or external service needed.
"""
import os
import unittest
import json
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import (
        QApplication, QDialog, QDialogButtonBox, QListWidgetItem, QWidget,
    )
    from desktop.enkyron_control_review import ControlReviewDialog
    from desktop.enkyron_control_batch import (
        BatchApplicabilityDialog, ReviewTextWindow, parse_batch_drafts,
    )
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class FakeBridge:
    def __init__(self):
        self.calls = []

    def call(self, operation, *args, **kwargs):
        self.calls.append((operation, args, kwargs))


@unittest.skipUnless(HAVE_QT, "PySide6 is required for the GUI tests")
class ControlReviewGuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ticket = "11111111-2222-3333-4444-555555555555"
        self.parent = QWidget()
        self.parent.current_id = self.ticket
        self.bridge = FakeBridge()
        self.notifications = []
        self.view = ControlReviewDialog(
            self.parent, self.bridge, self.ticket,
            on_recorded=lambda: self.notifications.append("refresh"),
        )

    def tearDown(self):
        self.view.reject()
        self.view.close()
        self.parent.close()

    def test_direct_desktop_launcher_imports_without_repository_on_pythonpath(self):
        # The installed desktop shortcut runs the script directly, not as
        # python -m desktop.enkyron. Exercise that import mode independently
        # of the repository-root package path used by the Qt smoke suite.
        directory = Path(__file__).resolve().parents[1] / "desktop"
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import enkyron; "
            "from enkyron_control_review import ControlReviewDialog; "
            "from enkyron_control_batch import BatchApplicabilityDialog; "
            "assert enkyron.ControlReviewDialog is ControlReviewDialog"
        )
        with tempfile.TemporaryDirectory() as working_directory:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", code, str(directory)],
                cwd=working_directory, capture_output=True, text=True, timeout=20,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_review_window_resizes_and_maximises_without_losing_work(self):
        self.view.show()
        self.app.processEvents()
        self.assertTrue(self.view.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertIs(self.view.parent(), self.parent)
        self.assertTrue(self.view.same_ticket())
        self.assertTrue(self.view.controls.wordWrap())
        self.assertEqual(self.view.controls.textElideMode(), Qt.TextElideMode.ElideNone)
        self.assertEqual(self.view.detail_splitter.count(), 2)
        self.assertFalse(self.view.detail_splitter.childrenCollapsible())
        self.assertTrue(self.view.form_scroll.widgetResizable())
        self.assertNotIn("miniagent", self.view.reason.placeholderText().lower())
        rationale = "Specific target architecture evidence, not a test verdict."
        self.view.reason.setPlainText(rationale)
        self.view.expand_button.click()
        self.app.processEvents()
        self.assertTrue(self.view.isMaximized())
        self.assertEqual(self.view.expand_button.text(), "Restore window")
        self.assertEqual(self.view.reason.toPlainText(), rationale)
        self.assertTrue(self.view.save.isVisible())
        self.view.expand_button.click()
        self.app.processEvents()
        self.assertFalse(self.view.isMaximized())
        self.assertEqual(self.view.reason.toPlainText(), rationale)
        self.assertFalse(self.view.save.isEnabled())
        self.assertEqual(self.bridge.calls, [])

    def test_text_window_fits_screen_and_preserves_draft_when_maximised(self):
        self.view.show()
        brief = "Architecture context. " * 100
        window = ReviewTextWindow(self.view, "Local AI", "Long instruction. " * 100,
                                  brief, "Prepare drafts")
        # A long label must wrap rather than drive the minimum window width.
        # Use a realistic instruction length for available-height checks.
        window.layout().itemAt(0).widget().setText("Long instruction. " * 20)
        window.show()
        self.app.processEvents()
        geometry = window.screen().availableGeometry()
        self.assertEqual(window.windowModality(), Qt.WindowModality.NonModal)
        self.assertTrue(window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertLessEqual(window.width(), geometry.width())
        self.assertLessEqual(window.height(), geometry.height())
        self.assertTrue(window.rect().contains(window.submit_button.mapTo(
            window, window.submit_button.rect().bottomRight())))
        window.expand_button.click()
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        self.assertEqual(window.text(), brief)
        window.expand_button.click()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())
        self.assertEqual(window.text(), brief)
        self.assertEqual(self.bridge.calls, [])
        window.reject()

    def test_nonmodal_batch_editor_locks_edits_and_cancel_is_read_only(self):
        self.view.show()
        self.view.context = {"snapshot_id": "sys_synthetic_123", "target_sha": "a" * 40,
                             "items": [{"control_id": "ARL-KB-037", "stage": "applicability"}]}
        self.view.open_batch()
        dialog = self.view.batch_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.NonModal)
        self.assertFalse(self.view.form_scroll.isEnabled())
        self.assertFalse(self.view.refresh.isEnabled())
        self.app.processEvents()
        request = self.bridge.calls[-1][2]
        row = {"control_id": "ARL-KB-037", "title": "Long title " * 16,
               "objective": "Review exact target.", "snapshot_digest": "c" * 64,
               "evaluation_digest": "b" * 64, "draft_decision": None, "draft_reason": ""}
        request["callback"]({"available": True, "snapshot_id": dialog.snapshot,
                             "target_sha": dialog.sha, "snapshot_digest": "c" * 64,
                             "rows": [row], "skipped": []}, None)
        self.app.processEvents()
        dialog.request_advice()
        editor = dialog.text_window
        self.assertIsInstance(editor, ReviewTextWindow)
        self.assertTrue(editor.isVisible())
        self.assertFalse(dialog.scroll.isEnabled())
        self.assertFalse(dialog.save.isEnabled())
        self.assertEqual(editor.windowModality(), Qt.WindowModality.NonModal)
        editor.editor.setPlainText("Unsubmitted source-grounded architecture brief.")
        editor.reject()
        self.assertIsNone(dialog.text_window)
        self.assertTrue(dialog.scroll.isEnabled())
        self.assertEqual([call[0] for call in self.bridge.calls], ["control-batch-preview"])
        dialog.reject()
        self.assertIsNone(self.view.batch_dialog)
        self.assertTrue(self.view.form_scroll.isEnabled())
        self.assertTrue(self.view.refresh.isEnabled())

    def test_advice_prepares_small_groups_keeps_results_and_never_saves(self):
        self.view.show()
        self.view.context = {"snapshot_id": "sys_synthetic_123", "target_sha": "a" * 40}
        ids = ["ARL-KB-037", "ARL-KB-038", "ARL-KB-039", "ARL-KB-040", "ARL-KB-041"]
        dialog = BatchApplicabilityDialog(self.view, ids)
        dialog.show()
        self.app.processEvents()
        rows = [
            {"control_id": cid, "title": cid, "objective": "Inspect exact scope.",
             "snapshot_digest": "c" * 64, "evaluation_digest": "b" * 64,
             "draft_decision": None, "draft_reason": ""}
            for cid in ids
        ]
        bound = {"available": True, "snapshot_id": dialog.snapshot,
                 "target_sha": dialog.sha, "snapshot_digest": "c" * 64}
        self.bridge.calls[-1][2]["callback"]({**bound, "rows": rows, "skipped": []}, None)
        dialog.prepare_advice("A verified source-grounded architectural description for the assessed agent.")
        op, _, request = self.bridge.calls[-1]
        self.assertEqual(op, "control-batch-advice")
        self.assertEqual(request["payload"]["control_ids"], ids[:2])
        self.assertFalse(dialog.save.isEnabled())
        self.assertTrue(dialog.progress.isVisible())
        drafts = [{"control_id": cid, "decision": "applicable",
                   "reason": "Specific source-grounded advisory rationale."} for cid in ids[:2]]
        request["callback"]({**bound, "rows": rows[:2], "drafts": drafts,
                             "advisory_status": "unverified_local_ai_drafts"}, None)
        self.assertEqual(dialog.rows[ids[0]][2].toPlainText(), drafts[0]["reason"])
        self.assertEqual(dialog.progress.value(), 2)
        self.app.processEvents()
        request = self.bridge.calls[-1][2]
        self.assertEqual(request["payload"]["control_ids"], ids[2:4])
        dialog.cancel_advice()
        request["callback"]({**bound, "rows": rows[2:4], "drafts": [],
                             "advisory_status": "invalid_drafts",
                             "advisory_error": "Incomplete local AI response"}, None)
        self.app.processEvents()
        self.assertIsNone(dialog.advice_run)
        self.assertFalse(dialog.busy)
        self.assertEqual(dialog.rows[ids[0]][2].toPlainText(), drafts[0]["reason"])
        self.assertIn("2 failed", dialog.status.text())
        self.assertIn("1 not attempted", dialog.status.text())
        self.assertIn("Incomplete local AI response", dialog.status.text())
        self.assertFalse(dialog.save.isEnabled())
        self.assertEqual(len(self.bridge.calls), 3)
        dialog.reject()

    def test_batch_requires_review_and_preserves_exact_snapshot(self):
        self.view.show()
        self.view.context = {"snapshot_id": "sys_synthetic_123", "target_sha": "a" * 40}
        dialog = BatchApplicabilityDialog(self.view, ["ARL-KB-037", "ARL-KB-038"])
        dialog.show()
        self.app.processEvents()
        operation, _, request = self.bridge.calls[-1]
        self.assertEqual(operation, "control-batch-preview")
        rows = [
            {"control_id": cid, "title": cid, "objective": "Inspect applicable scope.",
             "snapshot_digest": "c" * 64, "evaluation_digest": "b" * 64,
             "draft_decision": None, "draft_reason": ""}
            for cid in ("ARL-KB-037", "ARL-KB-038")
        ]
        request["callback"]({"available": True, "snapshot_id": "sys_synthetic_123",
                             "target_sha": "a" * 40, "snapshot_digest": "c" * 64,
                             "rows": rows, "skipped": []}, None)
        drafts = [
            {"control_id": row["control_id"], "decision": "applicable",
             "reason": "Specific source-grounded human applicability rationale."}
            for row in rows
        ]
        packet = {"snapshot_id": "sys_synthetic_123", "target_sha": "a" * 40, "rows": drafts}
        with self.assertRaises(ValueError):
            parse_batch_drafts(json.dumps({**packet, "target_sha": "f" * 40}),
                               dialog.snapshot, dialog.sha, set(dialog.rows))
        dialog.apply_drafts(parse_batch_drafts(json.dumps(packet), dialog.snapshot,
                                               dialog.sha, set(dialog.rows)))
        self.assertFalse(dialog.save.isEnabled())
        dialog.confirm.setChecked(True)
        self.assertTrue(dialog.save.isEnabled())
        dialog.rows["ARL-KB-037"][2].setPlainText("Edited specific human rationale for the exact control.")
        self.assertFalse(dialog.save.isEnabled())
        dialog.confirm.setChecked(True)
        dialog.save.click()
        self.assertEqual(self.bridge.calls[-1][0], "control-batch-save")
        request = self.bridge.calls[-1][2]
        self.assertTrue(request["payload"]["confirmed"])
        self.assertEqual(request["payload"]["snapshot_digest"], "c" * 64)
        self.assertEqual(len(request["payload"]["rows"]), 2)
        request["callback"]({"saved": True, "snapshot_id": dialog.snapshot,
                             "target_sha": dialog.sha, "count": 2,
                             "control_ids": ["ARL-KB-037", "ARL-KB-038"]}, None)
        self.assertTrue(dialog.saved)
        self.assertEqual(dialog.last_recorded, "ARL-KB-038")

    def test_full_length_rationale_scrolls_without_hiding_confirmation(self):
        self.view.show()
        inspection = []

        def cancel_visible_dialog():
            modal = QApplication.activeModalWidget()
            self.assertIsInstance(modal, QDialog)
            buttons = modal.findChild(QDialogButtonBox)
            self.assertIsNotNone(buttons)
            yes = buttons.button(QDialogButtonBox.StandardButton.Yes)
            no = buttons.button(QDialogButtonBox.StandardButton.No)
            self.assertTrue(yes.isVisible())
            self.assertTrue(no.isVisible())
            self.assertTrue(modal.rect().contains(
                buttons.mapTo(modal, buttons.rect().bottomRight())
            ))
            self.assertTrue(no.isDefault())
            inspection.append(True)
            no.click()

        QTimer.singleShot(0, cancel_visible_dialog)
        accepted = self.view.confirm_decision(
            {"control_id": "ARL-KB-005", "snapshot_id": "sys_example"},
            "applicable", "Detailed rationale. " * 90,
        )
        self.assertFalse(accepted)
        self.assertEqual(inspection, [True])
        self.assertEqual(self.bridge.calls, [])

    def test_verified_save_advances_without_reloading_all_108(self):
        self.view.show()
        items = [
            {"control_id": f"ARL-KB-{n:03d}",
             "stage": "test" if n <= 4 else "applicability"}
            for n in range(1, 109)
        ]
        self.view.context = {
            "snapshot_id": "sys_example",
            "items": items,
            "stages": {"applicability": 104, "test": 4},
        }
        for n in range(1, 109):
            self.view.controls.addItem(QListWidgetItem(f"ARL-KB-{n:03d}"))
            self.view.controls.item(n - 1).setData(
                Qt.ItemDataRole.UserRole, f"ARL-KB-{n:03d}",
            )
        self.view._advance_after_saved_revision({
            "snapshot_id": "sys_example", "control_id": "ARL-KB-005",
            "decision": "applicable", "revision_id": "rev_test",
            "next_stage": "test",
        }, 0.2)
        self.assertEqual(items[4]["stage"], "test")
        self.assertEqual(self.view.context["stages"]["applicability"], 103)
        self.assertEqual(self.view.controls.currentRow(), 5)
        self.assertNotIn("control-queue", [call[0] for call in self.bridge.calls])
        self.assertIn("103 still need", self.view.status.text())


    def test_queue_load_shows_backend_per_stage_timings(self):
        self.view.show()
        self.view.load_queue()
        self.assertEqual(self.bridge.calls[-1][0], "control-queue")
        items = [
            {"control_id": f"ARL-KB-{n:03d}", "title": f"Control {n}",
             "stage": "applicability"}
            for n in range(1, 109)
        ]
        self.bridge.calls[-1][2]["callback"]({
            "available": True, "total": 108, "items": items,
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "stages": {"applicability": 108, "test": 0},
            "load_timings_ms": {
                "scope_binding": 1250, "canonical_graph": 8700,
                "evidence_preparation": 420, "final_verification": 1130,
            },
        }, None)
        self.assertIn("binding 1.2s", self.view.status.text())
        self.assertIn("graph 8.7s", self.view.status.text())
        self.assertIn("checklists 0.4s", self.view.status.text())
        self.assertIn("final check 1.1s", self.view.status.text())

    def test_kb013_advances_to_014_not_pending_012(self):
        self.view.show()
        items = [
            {"control_id": f"ARL-KB-{n:03d}",
             "stage": "applicability" if n >= 12 else "test"}
            for n in range(1, 109)
        ]
        self.view.context = {
            "snapshot_id": "sys_example",
            "items": items,
            "stages": {"applicability": 97, "test": 11},
        }
        for n in range(1, 109):
            item = QListWidgetItem(f"ARL-KB-{n:03d}")
            item.setData(Qt.ItemDataRole.UserRole, f"ARL-KB-{n:03d}")
            self.view.controls.addItem(item)
        self.view.controls.setCurrentRow(12)  # Human selected KB-013.
        self.view._advance_after_saved_revision({
            "snapshot_id": "sys_example", "control_id": "ARL-KB-013",
            "decision": "applicable", "revision_id": "cap_013",
            "next_stage": "test",
        }, 0.2)
        self.assertEqual(self.view.controls.currentRow(), 13)  # KB-014.
        self.assertEqual(items[11]["stage"], "applicability")  # KB-012 stays.
        self.assertEqual(items[12]["stage"], "test")
        self.assertNotIn("control-queue", [c[0] for c in self.bridge.calls])

    def test_context_required_records_without_reloading_or_losing_stage(self):
        self.view.show()
        items = [
            {"control_id": f"ARL-KB-{n:03d}",
             "stage": "applicability" if n >= 12 else "test"}
            for n in range(1, 109)
        ]
        self.view.context = {
            "snapshot_id": "sys_example",
            "items": items,
            "stages": {"applicability": 97, "test": 11},
        }
        for n in range(1, 109):
            item = QListWidgetItem(f"ARL-KB-{n:03d}")
            item.setData(Qt.ItemDataRole.UserRole, f"ARL-KB-{n:03d}")
            self.view.controls.addItem(item)
        self.view.controls.setCurrentRow(11)  # KB-012.
        self.view._advance_after_saved_revision({
            "snapshot_id": "sys_example", "control_id": "ARL-KB-012",
            "decision": "context_required", "revision_id": "cap_012",
            "next_stage": "applicability",
        }, 0.2)
        self.assertEqual(self.view.controls.currentRow(), 12)  # KB-013.
        self.assertEqual(items[11]["stage"], "applicability")
        self.assertEqual(self.view.context["stages"]["applicability"], 97)
        self.assertIn("Architecture context still required", self.view.status.text())
        self.assertNotIn("control-queue", [c[0] for c in self.bridge.calls])

    def test_recorded_context_gaps_are_visible_and_not_queued_again(self):
        from desktop.enkyron_control_review import next_pending_control_row
        self.view.show()
        self.view.load_queue()
        items = [
            {"control_id": f"ARL-KB-{n:03d}", "title": f"Control {n}",
             "stage": "test" if n <= 75 else "applicability",
             "recorded_applicability": "applicable" if n <= 75 else "context_required"}
            for n in range(1, 109)
        ]
        self.bridge.calls[-1][2]["callback"]({
            "available": True, "total": 108, "items": items,
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "stages": {"applicability": 33, "test": 75},
        }, None)
        self.assertIn("Recorded first reviews: 108/108", self.view.status.text())
        self.assertIn("Context required (recorded): 33", self.view.status.text())
        self.assertIn("Not yet reviewed: 0", self.view.status.text())
        self.assertIn("Test planning: 75", self.view.status.text())
        self.assertIn("TEST PLANNING", self.view.controls.item(0).text())
        self.assertIn("CONTEXT REQUIRED · RECORDED", self.view.controls.item(107).text())
        self.assertFalse(self.view.batch_button.isEnabled())
        self.assertIsNone(next_pending_control_row(items, "ARL-KB-108"))

    def test_recorded_rationale_visible_consistently_and_no_automatic_revision(self):
        self.view.show()
        cases = [
            ("ARL-KB-001", "test", "applicable", True, "Manual review rationale preserved."),
            ("ARL-KB-108", "applicability", "context_required", False,
             "Batch review rationale preserved. Production procedures remain unverified."),
            ("ARL-KB-002", "evidence", "applicable", False, "Earlier recorded rationale remains visible."),
            ("ARL-KB-003", "deployment_decision", "not_applicable", False, "Recorded exclusion rationale remains visible."),
            ("ARL-KB-004", "applicability", None, False, "Initial evaluation text, not a human review."),
        ]
        self.view.context = {
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "items": [{"control_id": cid, "stage": stage, "recorded_applicability": decision}
                      for cid, stage, decision, _, _ in cases],
        }
        for cid, _, _, _, _ in cases:
            item = QListWidgetItem(cid)
            item.setData(Qt.ItemDataRole.UserRole, cid)
            self.view.controls.addItem(item)
        for row, (cid, stage, decision, correction, reason) in enumerate(cases):
            with self.subTest(control=cid):
                self.view.controls.setCurrentRow(row)
                request = next(call[2] for call in reversed(self.bridge.calls)
                               if call[0] == "control-detail" and
                               call[2]["payload"]["control_id"] == cid)
                request["callback"]({
                    "available": True, "control_id": cid, "snapshot_id": "sys_example",
                    "target_sha": "a" * 40, "stage": stage,
                    "applicability_status": decision or "context_required",
                    "recorded_applicability": decision, "applicability_reason": reason,
                    "correction_allowed": correction, "evaluation_digest": "b" * 64,
                }, None)
                self.assertEqual(self.view.reason.toPlainText(), reason if decision else "")
                self.assertEqual(self.view.decision.currentData(), decision)
                self.assertEqual(self.view.reason.isReadOnly(), stage != "applicability" and not correction)
                self.assertFalse(self.view.confirm.isChecked())
                self.assertFalse(self.view.save.isEnabled())
                self.view.confirm.setChecked(True)
                self.assertFalse(self.view.save.isEnabled())
                if decision == "context_required":
                    self.view.reason.setPlainText(reason + " Newly verified context.")
                    self.assertTrue(self.view.save.isEnabled())
                    self.view.reason.setPlainText(reason)
                    self.assertFalse(self.view.save.isEnabled())
                self.view.confirm.setChecked(False)
        self.assertTrue(all(call[0] == "control-detail" for call in self.bridge.calls))

    def test_saved_context_rationale_does_not_block_reviewing_other_controls(self):
        self.view.show()
        self.view.context = {
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "items": [
                {"control_id": "ARL-KB-107", "stage": "applicability",
                 "recorded_applicability": "context_required"},
                {"control_id": "ARL-KB-108", "stage": "applicability"},
            ],
        }
        self.view.detail = {"stage": "applicability", "recorded_applicability": "context_required",
                            "applicability_reason": "Recorded context rationale."}
        self.view.decision.setCurrentIndex(self.view.decision.findData("context_required"))
        self.view.reason.setPlainText("Recorded context rationale.")
        self.view.open_batch()
        self.assertIsNotNone(self.view.batch_dialog)
        # Batch loads via QTimer.singleShot(0); drain the Qt event loop first.
        self.app.processEvents()
        self.assertEqual(self.bridge.calls[-1][0], "control-batch-preview")
        self.view.batch_dialog.reject()

    def test_next_pending_wraps_only_after_reaching_end(self):
        from desktop.enkyron_control_review import next_pending_control_row
        items = [
            {"control_id": f"ARL-KB-{n:03d}",
             "stage": "applicability" if n in (12, 13, 14) else "test"}
            for n in range(1, 109)
        ]
        self.assertEqual(next_pending_control_row(items, "ARL-KB-013"), 13)
        self.assertEqual(next_pending_control_row(items, "ARL-KB-014"), 11)
        items[11]["stage"] = "test"
        items[12]["stage"] = "test"
        self.assertIsNone(next_pending_control_row(items, "ARL-KB-014"))

    def test_canonical_fallback_reloads_relative_to_last_selected_control(self):
        self.view.show()
        self.view.selected_control_id = "ARL-KB-013"
        self.view.load_queue(select_next=True)
        self.assertEqual(self.bridge.calls[-1][0], "control-queue")
        items = [
            {"control_id": f"ARL-KB-{n:03d}",
             "title": f"Control {n}",
             "stage": "applicability" if n >= 12 else "test"}
            for n in range(1, 109)
        ]
        self.bridge.calls[-1][2]["callback"]({
            "available": True, "total": 108,
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "items": items, "stages": {"applicability": 97, "test": 11},
        }, None)
        self.assertEqual(self.view.controls.currentRow(), 13)  # KB-014.

    def test_next_detail_prefetch_requires_matching_snapshot_and_sha(self):
        self.view.show()
        items = [
            {"control_id": "ARL-KB-006", "stage": "applicability"},
            {"control_id": "ARL-KB-007", "stage": "applicability"},
        ]
        self.view.context = {
            "snapshot_id": "sys_example",
            "target_sha": "a" * 40,
            "items": items,
        }
        self.view._prefetch_next_control("ARL-KB-006")
        self.assertEqual(len(self.bridge.calls), 1)
        op, args, params = self.bridge.calls[0]
        self.assertEqual(op, "control-detail")
        self.assertEqual(params["payload"]["control_id"], "ARL-KB-007")
        params["callback"]({
            "available": True, "control_id": "ARL-KB-007",
            "snapshot_id": "sys_wrong", "target_sha": "a" * 40,
            "stage": "applicability",
        }, None)
        self.assertNotIn("ARL-KB-007", self.view.detail_cache)
        self.view._prefetch_next_control("ARL-KB-006")
        self.assertEqual(len(self.bridge.calls), 2)
        self.bridge.calls[1][2]["callback"]({
            "available": True, "control_id": "ARL-KB-007",
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "stage": "applicability", "evaluation_digest": "a" * 64,
        }, None)
        self.assertIn("ARL-KB-007", self.view.detail_cache)

    def test_recorded_control_can_be_corrected_without_overwriting_history(self):
        self.view.show()
        items = [
            {"control_id": f"ARL-KB-{n:03d}", "stage": "test"}
            for n in range(1, 109)
        ]
        self.view.context = {
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "items": items,
            "stages": {"applicability": 0, "test": 108},
        }
        for n in range(1, 109):
            item = QListWidgetItem(f"ARL-KB-{n:03d}")
            item.setData(Qt.ItemDataRole.UserRole, f"ARL-KB-{n:03d}")
            self.view.controls.addItem(item)
        self.view.controls.setCurrentRow(7)
        self.assertEqual(self.bridge.calls[-1][0], "control-detail")
        self.bridge.calls[-1][2]["callback"]({
            "available": True, "control_id": "ARL-KB-008",
            "snapshot_id": "sys_example", "target_sha": "a" * 40,
            "title": "Personal data", "category": "Governance",
            "stage": "test", "applicability_status": "applicable",
            "recorded_applicability": "applicable",
            "applicability_reason": "Wrong KB-009 explanation pasted here.",
            "evaluation_digest": "a" * 64,
            "correction_allowed": True,
        }, None)
        self.assertIn("corrected", self.view.save.text())
        self.assertFalse(self.view.save.isEnabled())  # unchanged reason
        self.view.reason.setPlainText("Corrected KB-008 specific privacy rationale.")
        self.view.confirm.setChecked(True)
        self.assertTrue(self.view.save.isEnabled())
        self.view.confirm_decision = lambda *_: True
        self.view.save_decision()
        self.assertEqual(self.bridge.calls[-1][0], "control-applicability-save")
        payload = self.bridge.calls[-1][2]["payload"]
        self.assertEqual(payload["control_id"], "ARL-KB-008")
        self.assertEqual(payload["decision"], "applicable")
        self.assertIs(payload["correction"], True)
        self.bridge.calls[-1][2]["callback"]({
            "saved": True, "correction": True,
            "control_id": "ARL-KB-008", "snapshot_id": "sys_example",
            "decision": "applicable", "next_stage": "test",
            "revision_id": "cap_corrected",
        }, None)
        self.assertEqual(self.view.context["stages"]["test"], 108)
        self.assertEqual(self.view.controls.currentRow(), 7)
        self.assertIn("Corrective revision", self.view.status.text())
        self.assertNotIn("control-queue", [c[0] for c in self.bridge.calls])
        self.assertEqual(self.bridge.calls[-1][0], "control-detail")

    def test_correction_can_revert_to_context_required_without_auto_testing(self):
        self.view.show()
        self.view.context = {
            "snapshot_id": "sys_example",
            "items": [
                {"control_id": f"ARL-KB-{n:03d}",
                 "stage": "test" if n <= 9 else "applicability"}
                for n in range(1, 109)
            ],
            "stages": {"applicability": 99, "test": 9},
        }
        self.view.controls.addItem(QListWidgetItem("ARL-KB-008"))
        self.view.controls.item(0).setData(
            Qt.ItemDataRole.UserRole, "ARL-KB-008"
        )
        self.view._complete_corrective_revision({
            "correction": True, "snapshot_id": "sys_example",
            "control_id": "ARL-KB-008", "next_stage": "applicability",
            "revision_id": "cap_context",
        }, 0.1)
        self.assertEqual(self.view.context["stages"]["applicability"], 100)
        self.assertEqual(self.view.context["stages"]["test"], 8)
        self.assertEqual(self.view.context["items"][7]["stage"], "applicability")
        self.assertIn("Prior revision preserved", self.view.status.text())
        self.assertNotIn("control-queue", [c[0] for c in self.bridge.calls])

    def test_stale_snapshot_requires_canonical_reload(self):
        self.view.show()
        self.view.context = {
            "snapshot_id": "sys_old", "items": [],
            "stages": {"applicability": 1},
        }
        reloads = []
        self.view.load_queue = lambda select_next=False: reloads.append(select_next)
        self.view._advance_after_saved_revision({
            "snapshot_id": "sys_new", "control_id": "ARL-KB-005",
            "decision": "applicable", "revision_id": "rev_test",
            "next_stage": "test",
        }, 0.2)
        self.assertEqual(reloads, [True])

    def test_parent_evidence_refreshes_only_after_closing(self):
        self.view.show()
        self.view.recorded_any = True
        self.assertEqual(self.notifications, [])
        self.view.reject()
        self.assertEqual(self.notifications, ["refresh"])


if __name__ == "__main__":
    unittest.main()
