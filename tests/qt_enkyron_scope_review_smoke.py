"""Native Qt smoke: technical scope review cannot grant active tests by itself."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint, QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget, QPushButton, QTabWidget, QComboBox, QDialog
from shiboken6 import isValid
from desktop.enkyron_scope_review import ScopeReviewDialog
from desktop.enkyron_assessment_guide import AssessmentGuide


TICKET = "3385aa99-e08a-4471-b8e5-9d0b36a8412b"
SHA = "129a20f42321742229ba78c3f1b13ea925ea7622"


class Owner(QWidget):
    def __init__(self):
        super().__init__()
        self.current_id = TICKET


class Bridge:
    def __init__(self):
        self.operations = []

    def call(self, action, arg="", payload=None, callback=None):
        self.operations.append((action, arg, payload))
        if action == "ticket-scope-review":
            callback({
                "available": True,
                "ticket_id": TICKET,
                "project_id": "prj_synthetic",
                "assessment_id": "asm_synthetic",
                "snapshot_id": "sys_synthetic_scope",
                "target_sha": SHA,
                "latest": None,
                "expected_revision": 0,
                "tests_authorised": False,
                "current_revision_binding": None,
            }, None)
        else:
            raise AssertionError("No save should occur without confirmation")


class SavingBridge(Bridge):
    """Synthetic successful/failed database acknowledgements; no DB writes."""
    def __init__(self, saved, error=None):
        super().__init__()
        self.saved = saved
        self.error = error

    def call(self, action, arg="", payload=None, callback=None):
        if action != "ticket-scope-save":
            return super().call(action, arg, payload, callback)
        self.operations.append((action, arg, payload))
        callback(self.saved, self.error)


class ScopeReviewSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_open_read_only_and_refuse_unconfirmed_save(self):
        owner = Owner()
        bridge = Bridge()
        dialog = ScopeReviewDialog(owner, bridge, TICKET)
        dialog.show()
        dialog.load()
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertIsNone(dialog.parentWidget())
        self.assertEqual(dialog.windowType(), Qt.WindowType.Window)
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.NonModal)
        self.assertFalse(dialog.isModal())
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowCloseButtonHint)
        main_pos = owner.pos()
        dialog.move(QPoint(110, 90))
        self.app.processEvents()
        self.assertEqual(owner.pos(), main_pos)
        self.assertEqual(dialog.pos(), QPoint(110, 90))
        self.assertTrue(dialog.same_ticket())
        self.assertEqual(bridge.operations[0][0], "ticket-scope-review")
        self.assertTrue(dialog.save.isEnabled())
        self.assertFalse(dialog.confirm.isChecked())
        self.assertIn("snapshot", dialog.status.text().lower())
        dialog.record()
        self.assertIn("explicit confirmation", dialog.status.text())
        self.assertEqual(len(bridge.operations), 1)
        dialog.confirm.setChecked(True)
        with patch(
            "desktop.enkyron_scope_review.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            dialog.record()
        self.assertEqual(len(bridge.operations), 1)
        owner.current_id = "other-ticket"
        self.assertFalse(dialog.same_ticket())
        dialog.close()
        owner.close()

    def test_new_scope_defaults_are_proposals_not_authorisation(self):
        owner = Owner()
        bridge = Bridge()
        dialog = ScopeReviewDialog(owner, bridge, TICKET)
        dialog.show()
        dialog.load()
        self.app.processEvents()
        self.assertIn(SHA, dialog.fields["included_scope"].toPlainText())
        self.assertIn("No target execution", dialog.fields["prohibited_methods"].toPlainText())
        self.assertEqual(dialog.fields["technical_owner"].text(), "")
        self.assertEqual(dialog.fields["owner_authority_basis"].toPlainText(), "")
        self.assertEqual(dialog.fields["owner_permission_reference"].text(), "")
        self.assertEqual(dialog.decision.currentData(), "scope_draft")
        self.assertFalse(dialog.confirm.isChecked())
        dialog.fields["included_scope"].setPlainText("Operator-specific reviewed scope")
        dialog.confirm.setChecked(True)
        dialog.apply_read_only_template()
        self.assertEqual(dialog.fields["included_scope"].toPlainText(),
                         "Operator-specific reviewed scope")
        self.assertFalse(dialog.confirm.isChecked())
        self.assertEqual(len(bridge.operations), 1)
        dialog.close()
        owner.close()

    def test_verified_save_closes_only_this_form_and_notifies_ticket(self):
        owner = Owner()
        bridge = SavingBridge({
            "saved": True, "revision": 1,
            "snapshot_id": "sys_synthetic_scope",
            "decision": "read_only_scope_reviewed",
            "tests_authorised": False,
        })
        receipts = []
        dialog = ScopeReviewDialog(owner, bridge, TICKET, on_saved=receipts.append)
        dialog.show()
        dialog.load()
        dialog.confirm.setChecked(True)
        with patch(
            "desktop.enkyron_scope_review.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            dialog.record()
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["revision"], 1)
        self.assertTrue(owner.isEnabled())
        # Do not load another revision or issue a second save automatically.
        self.assertEqual(
            [entry[0] for entry in bridge.operations],
            ["ticket-scope-review", "ticket-scope-save"],
        )
        owner.close()

    def test_failed_save_does_not_close_form_or_claim_success(self):
        owner = Owner()
        bridge = SavingBridge(None, "Synthetic PostgreSQL error")
        receipts = []
        dialog = ScopeReviewDialog(owner, bridge, TICKET, on_saved=receipts.append)
        dialog.show()
        dialog.load()
        dialog.confirm.setChecked(True)
        with patch(
            "desktop.enkyron_scope_review.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            dialog.record()
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertIn("NOT recorded", dialog.status.text())
        self.assertIn("Synthetic PostgreSQL error", dialog.status.text())
        self.assertTrue(dialog.save.isEnabled())
        self.assertEqual(receipts, [])
        dialog.close()
        owner.close()


class GuideBridge:
    def __init__(self, linked=True, stale=False, pending_first=False):
        self.operations = []
        self.linked = linked
        self.stale = stale
        self.pending_first = pending_first

    def call(self, action, arg="", payload=None, callback=None):
        self.operations.append((action, arg, payload))
        responses = {
            "crm-ticket-company": {
                "available": True, "link": {"company_id": "company"} if self.linked else None,
            },
            "ticket-scope-review": {
                "available": True, "ticket_id": TICKET, "project_id": "prj_demo",
                "assessment_id": "asm_demo", "snapshot_id": "sys_demo",
                "target_sha": SHA, "tests_authorised": False,
                "current_revision_binding": not self.stale,
                "latest": {"decision": "read_only_scope_reviewed", "revision": 1},
            },
            "master": {"available": True, "snapshot_id": "sys_demo", "target_sha": SHA,
                       "project_id": "prj_demo", "assessment_id": "asm_demo",
                       "integrity": "verified", "snapshot_status": "current"},
            "control-queue": {"available": True, "snapshot_id": "sys_demo",
                              "target_sha": SHA, "project_id": "prj_demo",
                              "assessment_id": "asm_demo", "tests_executed": 0,
                              "items": [{"control_id": "ARL-KB-{:03d}".format(n),
                                         "stage": "applicability" if n <= 33 else "test",
                                         "recorded_applicability": (
                                             None if n == 1 and self.pending_first else
                                             "context_required" if n <= 33 else "applicable")}
                                        for n in range(1, 109)]},
            "crm-ticket-options": {
                "available": True, "items": [{"ticket_id": TICKET,
                    "ticket_number": "ARL-2026-000002", "client_name": "Synthetic lab"}]
            },
            "crm-companies": {"available": True, "items": [
                {"id": "8fd1222a-131a-4c1e-a386-f07b1b39b627", "name": "Synthetic lab"}
            ]},
        }
        if action not in responses:
            raise AssertionError("Unexpected write or other operation: " + action)
        callback(responses[action], None)


class GuideWorkspace(QWidget):
    def __init__(self, bridge):
        super().__init__()
        self.current_id = TICKET
        self.current_ticket = {
            "id": TICKET, "status": "in_progress", "assigned_to": "emprex",
            "ticket_number": "ARL-2026-000002", "title": "Synthetic assessment",
            "client_name": "Synthetic lab", "target_kind": "git",
            "linked_project_id": "prj_demo", "linked_assessment_id": "asm_demo",
        }
        self.nav_index = 1
        self.navigation = self
        self.bridge = bridge
        self.tabs = QTabWidget(self)
        # Explicit ownership and strong Python references matter with older
        # Shiboken/Qt bindings. Never transfer a temporary, unparented widget.
        self.tab_pages = [QWidget(self.tabs) for _ in range(7)]
        for page in self.tab_pages:
            self.tabs.addTab(page, "Tab")
        self.scope_review_button = QPushButton(self)
        self.engine_button = QPushButton(self)
        self.inspections = 0
        self.scope_dialogs = 0
        self.control_dialogs = 0
        self.guide = AssessmentGuide(self)
        self.pending_scope = None
        self.guide.open_pending_qualification = lambda scope: setattr(self, "pending_scope", scope)
        self.guide.load_ticket(self.current_ticket,
            {"id": "review", "request_type": "assessment_request"}, "emprex")

    def currentRow(self):
        return self.nav_index

    def inspect_engine(self):
        self.inspections += 1

    def open_technical_scope_review(self):
        self.scope_dialogs += 1

    def open_control_review(self):
        self.control_dialogs += 1


class AssessmentGuideSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_workspace(self, bridge):
        ws = GuideWorkspace(bridge)
        self.addCleanup(self.dispose_workspace, ws)
        return ws

    def dispose_workspace(self, ws):
        # QWidget.close() normally only hides the widget. Destroy each
        # synthetic dialog and workspace on the GUI thread before a later
        # test allocates widgets. Keep Python wrappers alive until Qt has
        # processed the deletion, rather than relying on cyclic GC.
        if not isValid(ws):
            return
        for dialog in ws.findChildren(QDialog):
            if isValid(dialog):
                dialog.close()
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
        ws.close()
        ws.deleteLater()
        QCoreApplication.sendPostedEvents(ws, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.assertFalse(isValid(ws), "Synthetic workspace was not destroyed")

    def test_resume_prepared_assessment_without_duplicate_writes(self):
        ws = self.make_workspace(GuideBridge())
        ws.guide.advance()
        self.assertEqual(ws.inspections, 0)
        self.assertEqual(ws.control_dialogs, 0)
        self.assertEqual(ws.pending_scope["snapshot_id"], "sys_demo")
        self.assertEqual([op[0] for op in ws.bridge.operations],
                         ["crm-ticket-company", "ticket-scope-review", "master", "control-queue"])
        ws.close()

    def test_unreviewed_control_still_routes_to_first_applicability_review(self):
        ws = self.make_workspace(GuideBridge(pending_first=True))
        ws.guide.advance()
        self.assertEqual(ws.control_dialogs, 1)
        self.assertIsNone(ws.pending_scope)
        ws.close()

    def test_guided_dialog_previews_then_advances_only_after_confirmation(self):
        class QueueBridge(GuideBridge):
            def __init__(self):
                super().__init__()
                self.done = 0
                self.writes = []
                self.binding = {"project_id": "prj_demo", "assessment_id": "asm_demo",
                                "snapshot_id": "sys_demo", "target_sha": SHA}

            def item(self):
                return {"control_id": "ARL-KB-{:03d}".format(self.done + 2),
                        "evidence_id": "cei_" + str(self.done + 2) * 32,
                        "criterion_number": 1}

            def call(self, action, arg="", payload=None, callback=None):
                if not action.startswith("t05-"):
                    return super().call(action, arg, payload, callback)
                self.operations.append((action, arg, payload))
                common = {**self.binding, "available": True, "ticket_id": TICKET,
                          "evidence_accepted": False}
                if action == "t05-queue":
                    result = {**common, "active_tests_executed": 0, "criteria_total": 2,
                              "criteria_reviewed": self.done, "criteria_pending": 2-self.done,
                              "candidate_count": 2, "qualified_candidates": self.done,
                              "controls_with_candidates": 2,
                              "next": self.item() if self.done < 2 else None}
                elif action == "t05-read":
                    assert payload["control_id"] == self.item()["control_id"]
                    result = {**common, **payload, "candidate_verification_state": "unverified",
                              "latest_reviews": [], "other_requirements": [],
                              "criteria": [{"criterion_number": 1, "requirement": "Document scope",
                                  "projection_sha256": "b"*64, "collectors": ["target_identity"],
                                  "prepared_review": {"disposition": "evidence_gap",
                                      "rationale": "The frozen revision is known but the complete scope is missing.",
                                      "limitations": "Independent documentary confirmation is required."}}]}
                elif action == "t05-preview":
                    result = {**common, **payload, "preview_digest": "c"*64,
                              "expected_previous_id": None}
                elif action == "t05-record":
                    assert payload["confirmed"] is True
                    self.writes.append(payload)
                    self.done += 1
                    result = {**common, **payload, "saved": True,
                              "candidate_verification_state": "unverified", "review_id": "test"}
                else:
                    raise AssertionError(action)
                callback(result, None)

        bridge = QueueBridge()
        ws = self.make_workspace(bridge)
        del ws.guide.open_pending_qualification
        ws.guide.advance()
        dialog = ws.t05_dialog
        self.assertTrue(dialog.record_button.isEnabled())
        self.assertEqual(dialog.control_id, "ARL-KB-002")
        self.assertIn("Criterion 1", dialog.heading.text())
        self.assertEqual(dialog.disposition.currentData(), "evidence_gap")
        self.assertEqual(bridge.writes, [])
        dialog.record_button.click()
        self.assertEqual(len(bridge.writes), 1)
        self.assertEqual(dialog.control_id, "ARL-KB-003")
        self.assertTrue(dialog.record_button.isEnabled())
        dialog.record_button.click()
        self.assertEqual(len(bridge.writes), 2)
        self.assertFalse(dialog.record_button.isEnabled())
        self.assertIn("2 / 2", dialog.progress.text())
        dialog.close()
        ws.close()

    def test_incomplete_source_preparation_is_not_a_gap_and_anchors_are_explicit(self):
        from desktop.enkyron_t05_dialog import T05QualificationDialog
        ws = self.make_workspace(GuideBridge())
        binding = {"project_id": "prj_demo", "assessment_id": "asm_demo",
                   "snapshot_id": "sys_demo", "target_sha": SHA}
        item = {"control_id": "ARL-KB-005", "evidence_id": "cei_" + "5"*32,
                "criterion_number": 2}
        alternative = {"source_path": "docs/architecture.rst", "source_start_line": 17,
                       "source_end_line": 31, "source_kind": "bounded_context",
                       "preview_excerpt": "The API service is a separate trust boundary.",
                       "source_reference": "frozen-git:" + SHA + ":docs/architecture.rst#L17-L31",
                       "source_excerpt_sha256": "f"*64,
                       "limitations": "Runtime deployment and enforcement remain unverified."}
        operations = []
        def call(action, arg="", payload=None, callback=None):
            operations.append(action)
            common = {**binding, "available": True, "ticket_id": TICKET,
                      "evidence_accepted": False, "active_tests_executed": 0}
            if action == "t05-queue":
                callback({**common, "criteria_total": 1, "criteria_reviewed": 0,
                          "criteria_pending": 1, "candidate_count": 1,
                          "qualified_candidates": 0, "controls_with_candidates": 1,
                          "next": item}, None)
            elif action == "t05-read":
                callback({**common, **item, "candidate_verification_state": "unverified",
                          "latest_reviews": [], "other_requirements": [],
                          "criteria": [{"criterion_number": 2, "requirement": "Versioned architecture and trust boundaries",
                                         "projection_sha256": "b"*64,
                                         "prepared_review": {"disposition": None,
                                             "advisory_status": "unavailable", "advisory_reason": "ollama_timeout",
                                             "advisory_model": "qwen3:4b-instruct",
                                             "alternatives": [alternative]}}]}, None)
            else:
                raise AssertionError("Incomplete preparation must not preview or write: " + action)
        ws.bridge.call = call
        dialog = T05QualificationDialog(ws, ws.bridge, TICKET, None, None, queue_binding=binding)
        dialog.show()
        self.assertEqual(dialog.disposition.currentData(), "review_pending")
        self.assertIn("timed out", dialog.advisory_info.text())
        self.assertEqual(dialog.first.text(), "N/A")
        self.assertEqual(dialog.last.text(), "N/A")
        self.assertFalse(dialog.first.isEnabled())
        self.assertFalse(dialog.preview_button.isEnabled())
        self.assertFalse(dialog.record_button.isEnabled())
        self.assertEqual(operations, ["t05-queue", "t05-read"])
        dialog.retry_preparation.click()
        self.assertEqual(operations, ["t05-queue", "t05-read"]*2)
        dialog.alternatives.setCurrentIndex(1)
        self.assertEqual(dialog.source_path.text(), "docs/architecture.rst")
        self.assertEqual((dialog.first.value(), dialog.last.value()), (17, 31))
        self.assertIn("separate trust boundary", dialog.preview_view.toPlainText())
        self.assertFalse(dialog.record_button.isEnabled())
        self.assertFalse(dialog.preview_button.isEnabled())
        dialog.source_path.setText("docs/another.rst")
        self.assertEqual((dialog.first.text(), dialog.last.text()), ("N/A", "N/A"))
        self.assertFalse(dialog.preview_button.isEnabled())
        dialog.disposition.setCurrentIndex(dialog.disposition.findData("evidence_gap"))
        self.assertIsNone(dialog.review_payload()["source_start_line"])
        self.assertEqual(dialog.first.text(), "N/A")
        self.assertFalse(dialog.record_button.isEnabled())
        dialog.close()
        ws.close()

    def test_shared_scope_gap_requires_explicit_confirmation_and_reloads(self):
        from desktop.enkyron_t05_dialog import T05QualificationDialog
        ws = self.make_workspace(GuideBridge())
        binding = {"project_id": "prj_demo", "assessment_id": "asm_demo",
                   "snapshot_id": "sys_demo", "target_sha": SHA}
        items = [{"control_id": "ARL-KB-{:03d}".format(n), "evidence_id": "cei_" + str(n)*32,
                  "criterion_number": 1, "projection_sha256": "b"*64,
                  "requirement": "ARL-KB-{:03d} assessed system, version, environment and scope".format(n)}
                 for n in (2, 3)]
        group = {**binding, "ticket_id": TICKET, "group_digest": "c"*64, "master_digest": "d"*64,
                 "disposition": "evidence_gap", "items": items,
                 "rationale": "These frozen identity candidates do not establish complete scope.",
                 "limitations": "Separate accountable evidence is still required."}
        writes = []
        def call(action, arg="", payload=None, callback=None):
            if action == "t05-queue":
                done = len(items) if writes else 0
                callback({**binding, "available": True, "ticket_id": TICKET,
                          "evidence_accepted": False, "active_tests_executed": 0,
                          "criteria_total": 2, "criteria_reviewed": done,
                          "criteria_pending": 2-done, "candidate_count": 2,
                          "qualified_candidates": done, "controls_with_candidates": 2,
                          "next": items[0] if not done else None,
                          "shared_scope": group if not done else None}, None)
            elif action == "t05-shared-scope-record":
                self.assertEqual(payload, {"ticket_id": TICKET, "group_digest": "c"*64, "confirmed": True})
                writes.append(payload)
                callback({"saved": True, "ticket_id": TICKET, "snapshot_id": "sys_demo",
                          "group_digest": "c"*64, "recorded_count": 2,
                          "candidate_verification_state": "unverified",
                          "evidence_accepted": False, "active_tests_executed": 0}, None)
            else:
                raise AssertionError(action)
        ws.bridge.call = call
        dialog = T05QualificationDialog(ws, ws.bridge, TICKET, None, None, queue_binding=binding)
        dialog.show()
        self.assertIn("2 criteria", dialog.heading.text())
        self.assertIn("ARL-KB-003", dialog.preview_view.toPlainText())
        self.assertEqual(writes, [])
        self.assertTrue(dialog.record_button.isEnabled())
        dialog.record_button.click()
        self.assertEqual(len(writes), 1)
        self.assertIn("2 / 2", dialog.progress.text())
        self.assertFalse(dialog.record_button.isEnabled())
        dialog.close()
        ws.close()

    def test_stale_scope_returns_to_review_not_engine(self):
        ws = self.make_workspace(GuideBridge(stale=True))
        ws.guide.advance()
        self.assertEqual(ws.scope_dialogs, 1)
        self.assertEqual(ws.inspections, 0)
        self.assertEqual([op[0] for op in ws.bridge.operations],
                         ["crm-ticket-company", "ticket-scope-review"])
        ws.close()

    def test_company_match_does_not_auto_select_or_write(self):
        ws = self.make_workspace(GuideBridge(linked=False))
        ws.guide.advance()
        self.app.processEvents()
        dialog = ws.guide.crm_dialog
        self.assertTrue(dialog.isVisible())
        choice = dialog.findChild(QComboBox)
        self.assertIsNone(choice.currentData())
        self.assertFalse(dialog.findChild(QPushButton, "primary").isEnabled())
        self.assertEqual([op[0] for op in ws.bridge.operations],
                         ["crm-ticket-company", "crm-ticket-options", "crm-companies"])
        dialog.close()
        ws.close()

    def test_navigation_invalidates_old_response_and_allows_resume(self):
        ws = self.make_workspace(GuideBridge())
        callbacks = []
        ws.bridge.call = lambda action, arg="", payload=None, callback=None: callbacks.append(callback)
        ws.guide.advance()
        self.assertFalse(ws.guide.button.isEnabled())
        ws.nav_index = 2
        ws.guide.navigation_changed(2)
        callbacks[0]({"available": True, "link": {"company_id": "company"}}, None)
        self.assertEqual(ws.inspections, 0)
        ws.nav_index = 1
        ws.guide.navigation_changed(1)
        self.assertTrue(ws.guide.button.isEnabled())
        ws.close()


if __name__ == "__main__":
    unittest.main()
