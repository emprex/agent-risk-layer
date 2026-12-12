"""Native Qt smoke: technical scope review cannot grant active tests by itself."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget, QPushButton, QTabWidget, QComboBox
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
    def __init__(self, linked=True, stale=False):
        self.operations = []
        self.linked = linked
        self.stale = stale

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
                                         "stage": "test", "recorded_applicability": "applicable"}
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
        for _ in range(7):
            self.tabs.addTab(QWidget(), "Tab")
        self.scope_review_button = QPushButton(self)
        self.engine_button = QPushButton(self)
        self.inspections = 0
        self.scope_dialogs = 0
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


class AssessmentGuideSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_resume_prepared_assessment_without_duplicate_writes(self):
        ws = GuideWorkspace(GuideBridge())
        ws.guide.advance()
        self.assertEqual(ws.inspections, 0)
        self.assertEqual(ws.pending_scope["snapshot_id"], "sys_demo")
        self.assertEqual([op[0] for op in ws.bridge.operations],
                         ["crm-ticket-company", "ticket-scope-review", "master", "control-queue"])
        ws.close()

    def test_stale_scope_returns_to_review_not_engine(self):
        ws = GuideWorkspace(GuideBridge(stale=True))
        ws.guide.advance()
        self.assertEqual(ws.scope_dialogs, 1)
        self.assertEqual(ws.inspections, 0)
        self.assertEqual([op[0] for op in ws.bridge.operations],
                         ["crm-ticket-company", "ticket-scope-review"])
        ws.close()

    def test_company_match_does_not_auto_select_or_write(self):
        ws = GuideWorkspace(GuideBridge(linked=False))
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
        ws = GuideWorkspace(GuideBridge())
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
