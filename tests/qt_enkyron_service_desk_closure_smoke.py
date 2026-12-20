"""ENK-05 human ticket completion: offline Qt/IPC contract, no PostgreSQL or mail."""
import gc
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog, QLabel, QPushButton

from desktop.enkyron import EnkyronWindow, DesktopBridge

TICKET="1111111a-2222-4333-8444-555555555555"
EVENT="22222222-1111-4222-8333-555555555555"
NOTE=("Reviewed the customer's original request, verified the documented "
      "internal work and confirmed that the requested support outcome is complete.")

class ServiceDeskCompletionSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.calls=[]
        self.original=DesktopBridge.call
        def fake(bridge,action,arg="",payload=None,callback=None):
            self.calls.append((action,arg,payload,callback))
        DesktopBridge.call=fake
        try:
            self.w=EnkyronWindow()
            self.w.current_id=TICKET
            self.w.current_ticket={
                "id":TICKET,"ticket_number":"ARL-2026-000999",
                "status":"pending_review","assigned_to":"emprex",
                "archived_at":None
            }
            self.w.ticket_local_operator="emprex"
            self.w.ticket_status.clear()
            self.w.ticket_status.addItem("Resolved","resolved")
            self.w.ticket_status.setEnabled(True)
            self.w.ticket_status.setCurrentIndex(0)
            self.calls.clear()
        except Exception:
            DesktopBridge.call=self.original
            raise

    def tearDown(self):
        try:
            self.w.close()
            self.w.deleteLater()
            QApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            self.app.processEvents()
            gc.collect()
        finally:
            DesktopBridge.call=self.original

    def test_compact_duplicate_dialog_uses_shared_evidence_without_retyping(self):
        from PySide6.QtWidgets import QListWidgetItem, QLineEdit, QPlainTextEdit, QCheckBox
        import hashlib
        self.w.current_ticket.update({
            "status": "in_progress", "assigned_to": "emprex", "archived_at": None
        })
        self.w.ticket_local_operator = "emprex"
        primary_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        primary_item = QListWidgetItem("ARL-2026-000018 - Primary training ticket")
        primary_item.setData(Qt.ItemDataRole.UserRole, primary_id)
        self.w.ticket_list.addItem(primary_item)
        self.w.load_ticket_duplicate_links(TICKET)
        self.calls[-1][3]({"available": True, "items": []}, None)
        self.assertTrue(self.w.ticket_duplicate_link_button.isEnabled())
        self.w.open_ticket_duplicate_link()
        dialog = self.w.ticket_duplicate_dialog
        self.assertTrue(dialog.isVisible())
        self.assertIsNone(dialog.parent())
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.NonModal)
        self.assertFalse(dialog.isModal())
        self.assertTrue(bool(dialog.windowFlags() & Qt.WindowType.Window))
        self.assertTrue(bool(dialog.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint))
        self.assertTrue(self.w.isEnabled())
        self.assertIsNot(dialog.window(), self.w.window())
        from PySide6.QtWidgets import QComboBox
        primary_choice = dialog.findChildren(QComboBox)
        self.assertEqual(len(primary_choice), 1)
        self.assertGreater(primary_choice[0].count(), 1)
        primary_choice[0].setCurrentIndex(1)
        edits = dialog.findChildren(QLineEdit)
        self.assertEqual(len(edits), 5)
        values = [
            "ENK-UAT-129-SYNTH-EVENT-001",
            "ARL-SCHOOL-TEST-OWNER",
            "ENK-UAT-129|SCHOOL|synthetic|no-production-impact",
            "SCHOOL-UAT-129-PRIMARY-000018",
            "SCHOOL-UAT-129-DUPLICATE-000019"
        ]
        for edit, value in zip(edits, values):
            edit.setText(value)
        notes = dialog.findChildren(QPlainTextEdit)
        self.assertEqual(len(notes), 1)
        notes[0].setPlainText(
            "Both internal synthetic tickets refer to the same demonstration "
            "event and the chosen evidence references are training-only."
        )
        boxes = dialog.findChildren(QCheckBox)
        self.assertEqual(len(boxes), 1)
        boxes[0].setChecked(True)
        with patch.object(QMessageBox, "question",
                          return_value=QMessageBox.StandardButton.Yes):
            for button in dialog.findChildren(QPushButton):
                if button.text() == "Record duplicate link":
                    button.click()
                    break
        self.assertEqual(self.calls[-1][0], "ticket")
        self.assertEqual(self.calls[-1][1], primary_id)
        self.calls[-1][3]({"ticket": {
            "id": primary_id, "status": "in_progress", "archived_at": None
        }}, None)
        self.assertEqual(self.calls[-1][0], "ticket-duplicate-link-save")
        payload = self.calls[-1][2]
        self.assertEqual(payload["primary_evidence"]["source_event_id"], values[0])
        self.assertEqual(payload["duplicate_evidence"]["verified_owner_id"], values[1])
        self.assertEqual(payload["primary_evidence"]["scope_digest"],
            hashlib.sha256(values[2].encode("utf-8")).hexdigest())
        self.assertEqual(payload["duplicate_evidence"]["scope_digest"],
                         payload["primary_evidence"]["scope_digest"])
        self.assertNotEqual(payload["primary_evidence"]["source_reference"],
                            payload["duplicate_evidence"]["source_reference"])
        dialog.reject()

    def test_duplicate_standalone_window_closes_with_main_workspace(self):
        from PySide6.QtWidgets import QListWidgetItem
        self.w.current_ticket.update({
            "status": "in_progress", "assigned_to": "emprex", "archived_at": None
        })
        self.w.ticket_local_operator = "emprex"
        primary = QListWidgetItem("ARL-2026-000018 - Primary test")
        primary.setData(Qt.ItemDataRole.UserRole,
                        "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
        self.w.ticket_list.addItem(primary)
        self.w.load_ticket_duplicate_links(TICKET)
        self.calls[-1][3]({"available": True, "items": []}, None)
        self.w.open_ticket_duplicate_link()
        dialog = self.w.ticket_duplicate_dialog
        self.assertTrue(dialog.isVisible())
        self.assertIsNone(dialog.parent())
        self.w.close()
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(self.w.ticket_duplicate_dialog)

    def test_duplicate_links_missing_schema_are_not_offered_as_available(self):
        self.w.load_ticket_duplicate_links(TICKET)
        self.assertEqual(self.calls[-1][0], "ticket-duplicate-links")
        self.calls[-1][3]({
            "available": False, "items": [],
            "notice": "Duplicate-link migration 129 not installed."
        }, None)
        self.assertFalse(self.w.ticket_duplicate_link_button.isEnabled())
        self.assertFalse(self.w.ticket_duplicate_close_button.isEnabled())
        self.assertIn("129", self.w.ticket_duplicate_notice.text())

    def test_duplicate_links_never_close_primary_by_display(self):
        self.w.current_ticket.update({
            "status": "resolved", "assigned_to": "emprex", "archived_at": None
        })
        self.w.ticket_local_operator = "emprex"
        self.w.load_ticket_duplicate_links(TICKET)
        self.calls[-1][3]({"available": True, "items": [{
            "id": "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
            "primary_ticket_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "duplicate_ticket_id": TICKET,
        }]}, None)
        self.assertFalse(self.w.ticket_duplicate_link_button.isEnabled())
        self.assertTrue(self.w.ticket_duplicate_close_button.isEnabled())
        self.assertIn("Linked duplicate", self.w.ticket_duplicate_notice.text())
        self.assertFalse(any(action == "ticket-duplicate-close" for action, _, _, _ in self.calls))

    def test_duplicate_close_confirmation_requests_exact_duplicate_only(self):
        self.w.current_ticket.update({
            "status": "resolved", "assigned_to": "emprex", "archived_at": None
        })
        self.w.ticket_local_operator = "emprex"
        primary = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        self.w.load_ticket_duplicate_links(TICKET)
        self.calls[-1][3]({"available": True, "items": [{
            "id": "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
            "primary_ticket_id": primary,
            "duplicate_ticket_id": TICKET
        }]}, None)
        rationale = ("The duplicate is resolved, evidence was reviewed, and "
                     "the primary investigation remains in progress.")
        with patch.object(QInputDialog, "getMultiLineText",
                          return_value=(rationale, True)), patch.object(
                QMessageBox, "question",
                return_value=QMessageBox.StandardButton.Yes):
            self.w.close_ticket_duplicate()
        self.assertEqual(self.calls[-1][0], "ticket-duplicate-close")
        payload = self.calls[-1][2]
        self.assertEqual(payload["primary_ticket_id"], primary)
        self.assertEqual(payload["duplicate_ticket_id"], TICKET)
        self.assertEqual(payload["expected_duplicate_status"], "resolved")
        self.assertTrue(payload["confirmed"])

    def test_work_notes_are_readable_and_empty_actions_collapse(self):
        """Existing widget test: no data writes, schema changes or new dossier."""
        self.assertGreaterEqual(self.w.notes_view.minimumHeight(), 340)
        self.assertGreaterEqual(self.w.notes_view.maximumHeight(), 500)
        self.w.operator_profile_state = {
            "local_operator": "synthetic-os",
            "current": {"display_name": "Synthetic Operator"}}
        self.w._display_ticket_notes([{
            "created_at": "2026-11-20T09:13:19Z",
            "entered_by": "synthetic-os",
            "source_id": None,
            "body": "Original test observation, not verified evidence."
        }])
        shown = self.w.notes_view.toPlainText()
        self.assertIn("Synthetic Operator", shown)
        self.assertNotIn("synthetic-os", shown)
        self.assertIn("Original test observation", shown)
        self.assertIn("1 · NEWEST FIRST", self.w.work_notes_heading.text())
        self.assertEqual(self.w.notes_view.verticalScrollBar().value(), 0)
        self.w._set_ticket_actions_height()
        self.assertTrue(self.w.ticket_actions_view.isHidden())
        self.assertFalse(self.w.ticket_actions_empty_notice.isHidden())
        self.w._set_ticket_actions_height(item_count=2)
        self.assertFalse(self.w.ticket_actions_view.isHidden())
        self.assertTrue(self.w.ticket_actions_empty_notice.isHidden())
        self.assertEqual(self.calls, [])

    def test_synthetic_uat04_is_clearly_labelled_in_real_native_window(self):
        with patch.dict(os.environ, {
            "ENKYRON_UAT_DATABASE": "enkyron_uat_enk05",
            "ENKYRON_UAT_GUARD": "ENK05_SYNTHETIC_ONLY",
        }):
            test_window = EnkyronWindow()
            try:
                self.assertIn("SYNTHETIC UAT-04", test_window.windowTitle())
                banner = test_window.findChild(
                    QLabel, "enkyronServiceDeskUatBanner"
                )
                self.assertIsNotNone(banner)
                self.assertIn("SERVICE DESK ONLY", banner.text())
                self.assertIn("not real company records", banner.text())
                for index in (3, 4):
                    self.assertFalse(
                        test_window.navigation.item(index).flags()
                        & Qt.ItemFlag.ItemIsEnabled
                    )
                # Workspace navigation is now only in the guarded sidebar.
                for object_name in (
                    "enkyronHomeOpenMail", "enkyronHomeOpenCalendar"
                ):
                    self.assertIsNone(
                        test_window.findChild(QPushButton, object_name))
            finally:
                test_window.close()
                test_window.deleteLater()
                self.app.processEvents()
        self.assertNotIn("SYNTHETIC UAT-04", self.w.windowTitle())

    def test_handover_notice_never_calls_assignment_an_acknowledgement(self):
        message = self.w.ticket_escalation_notice.text()
        self.assertIn("NOT a human handover acknowledgement", message)
        self.assertIn("authenticated multi-user roles", message)
        self.assertFalse(self.w.ticket_escalate_button.isEnabled())
        self.assertEqual(self.calls, [])

    def test_ticket_visual_design_uses_mail_outline_icons_and_context(self):
        self.assertFalse(self.w.archive_button.icon().isNull())
        self.assertFalse(self.w.ticket_notes_shortcut.icon().isNull())
        internal = {"status": "in_progress", "target_kind": "other"}
        review = {"request_type": "internal_training", "priority": "low"}
        self.w._apply_ticket_visual_context(internal, review, False)
        self.assertTrue(self.w.assessment_link_button.isHidden())
        self.assertTrue(self.w.assessment_heading.isHidden())
        self.assertTrue(self.w.assessment_guide.isHidden())
        self.assertTrue(self.w.ticket_escalation_notice.isHidden())
        self.assertEqual(self.w.ticket_priority_badge.text(), "Priority: Low")
        self.assertTrue(self.w.ticket_notes_shortcut.isEnabled())
        self.w.ticket_notes_shortcut.click()
        self.assertEqual(self.w.tabs.currentIndex(), 2)
        # A new assessment request must retain its guided intake even
        # before a repository target is linked.
        unlinked = {"status": "new", "target_kind": "other"}
        self.w._apply_ticket_visual_context(
            unlinked, {"request_type": "assessment_request", "priority": "normal"},
            False,
        )
        self.assertFalse(self.w.assessment_guide.isHidden())
        self.assertFalse(self.w.assessment_link_button.isHidden())
        self.assertTrue(self.w.scope_review_button.isHidden())
        assessment = {"status": "in_progress", "target_kind": "git"}
        self.w._apply_ticket_visual_context(
            assessment, {"request_type": "assessment_request", "priority": "high"},
            True,
        )
        self.assertFalse(self.w.assessment_heading.isHidden())
        self.assertFalse(self.w.assessment_link_button.isHidden())
        self.assertFalse(self.w.assessment_guide.isHidden())
        self.assertEqual(self.w.ticket_priority_badge.text(), "Priority: High")
        self.assertNotIn("background:#e7eef4", self.w.ticket_priority_badge.styleSheet())
        self.assertEqual(self.calls, [])

    def test_routine_next_step_guidance_uses_actual_authorized_workflow(self):
        """No security workflow may inherit a quick-close recommendation."""
        self.w.current_ticket["status"] = "new"
        self.w.ticket_workflow_profile = "routine_internal"
        self.w.ticket_continue_button.setEnabled(True)
        self.w.ticket_close_button.setEnabled(False)
        self.w.update_ticket_workflow_guidance()
        self.assertIn("Start Work", self.w.ticket_quick_step.text())
        self.w.ticket_continue_button.setEnabled(False)
        self.w.update_ticket_workflow_guidance()
        self.assertIn("unavailable", self.w.ticket_quick_step.text())
        self.assertFalse(self.w.ticket_quick_step.isHidden())
        self.assertTrue(self.w.ticket_escalate_button.isHidden())

        self.w.current_ticket["status"] = "in_progress"
        self.w.update_ticket_workflow_guidance()
        self.assertIn("record a Work Note", self.w.ticket_quick_step.text())
        self.w.ticket_close_button.setEnabled(True)
        self.w.update_ticket_workflow_guidance()
        self.assertIn("saved Work Note", self.w.ticket_quick_step.text())

        self.w.current_ticket["assigned_to"] = "someone-else"
        self.w.update_ticket_workflow_guidance()
        self.assertIn("assigned local operator", self.w.ticket_quick_step.text())
        self.w.current_ticket["assigned_to"] = "emprex"
        self.w.current_ticket["status"] = "closed"
        self.w.update_ticket_workflow_guidance()
        self.assertIn("Archive", self.w.ticket_quick_step.text())

        self.w.ticket_workflow_profile = "reviewed"
        self.w.update_ticket_workflow_guidance()
        self.assertTrue(self.w.ticket_quick_step.isHidden())
        self.assertFalse(self.w.ticket_escalate_button.isHidden())
        self.assertEqual(self.calls, [])

    def test_ticket_history_shows_profile_and_retains_original_actor(self):
        self.w.operator_profile_state = {
            "local_operator": "emprex",
            "current": {"display_name": "Test Analyst"},
        }
        self.assertEqual(
            self.w.ticket_history_actor_display("emprex"),
            "Test Analyst [emprex]",
        )
        self.assertEqual(
            self.w.ticket_history_actor_display("other-operator"),
            "other-operator",
        )
        self.assertEqual(
            self.w.ticket_history_actor_display(None),
            "Unknown operator",
        )
        self.assertEqual(self.calls, [])

    def test_work_note_shortcut_targets_editor_not_old_journal(self):
        self.w.ticket_notes_shortcut.setEnabled(True)
        self.w.ticket_notes_shortcut.click()
        self.assertEqual(self.w.tabs.currentIndex(), 2)
        self.assertTrue(
            self.w.ticket_notes_scroll.widget().isAncestorOf(self.w.note_editor)
        )
        self.assertEqual(self.calls, [])

    def test_routine_triage_defaults_are_editable_and_reason_has_live_counter(self):
        self.w.ticket_triage_button.setEnabled(True)
        self.w.ticket_triage_current = {}
        self.w.open_ticket_triage()
        try:
            self.assertIsNotNone(self.w.ticket_triage_dialog)
            internal = self.w.triage_type.findData("internal_training")
            self.assertGreater(internal, 0)
            self.w.triage_type.setCurrentIndex(internal)
            self.assertEqual(self.w.triage_impact.currentData(), "low")
            self.assertEqual(self.w.triage_urgency.currentData(), "low")
            self.assertEqual(self.w.triage_priority.currentData(), "normal")
            self.w.triage_priority.setCurrentIndex(
                self.w.triage_priority.findData("high"))
            self.w.triage_type.setCurrentIndex(
                self.w.triage_type.findData("internal_project"))
            self.assertEqual(self.w.triage_priority.currentData(), "high")
            self.w.triage_note.setPlainText("example note")
            self.assertEqual(self.w.triage_character_count.text(), "12 / 2000 characters")
            self.assertEqual(self.calls, [])
        finally:
            self.w.ticket_triage_dialog.reject()

    def test_routine_internal_start_uses_one_contextual_action(self):
        self.w.current_ticket["status"] = "new"
        self.w.current_ticket["assigned_to"] = None
        self.w.ticket_workflow_profile = "routine_internal"
        self.w.ticket_allowed_statuses = ["in_progress", "scoping"]
        self.w.ticket_status.clear()
        self.w.ticket_status.addItem("In Progress", "in_progress")
        self.w.ticket_status.setEnabled(True)
        self.w.ticket_continue_button.setEnabled(True)
        self.w.continue_ticket_work()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "ticket-status")
        self.assertEqual(self.calls[0][2], {
            "ticket_id": TICKET, "status": "in_progress",
            "expected_status": "new", "confirmed": True
        })

    def test_routine_internal_close_reuses_note_without_new_rationale_dialog(self):
        note_id = "44444444-5555-4666-8777-888888888888"
        self.w.current_ticket["status"] = "in_progress"
        self.w.ticket_workflow_profile = "routine_internal"
        self.w.ticket_closure_note_id = note_id
        self.w.ticket_allowed_statuses = ["closed", "pending_review"]
        self.w.ticket_status.clear()
        self.w.ticket_status.addItem("Closed", "closed")
        self.w.ticket_status.setEnabled(True)
        self.w.ticket_close_button.setEnabled(True)
        with patch.object(QInputDialog, "getMultiLineText") as rationale, patch.object(
                QMessageBox, "question",
                return_value=QMessageBox.StandardButton.Yes) as confirm:
            self.w.close_ticket_contextually()
        rationale.assert_not_called()
        self.assertEqual(confirm.call_count, 1)
        self.assertEqual(self.calls[0][0], "ticket-status")
        self.assertEqual(self.calls[0][2], {
            "ticket_id": TICKET, "status": "closed",
            "expected_status": "in_progress", "review_note": "",
            "confirmed": True,
        })
        self.calls[0][3]({
            "ticket_id": TICKET, "from": "in_progress", "status": "closed",
            "event_id": EVENT, "closure_note_id": note_id
        }, None)
        self.assertEqual(self.calls[-1][0], "ticket")
        with patch.object(self.w, "load_tickets"), patch.object(
                self.w, "ticket_changed"):
            self.calls[-1][3]({
                "ticket": {
                    "id": TICKET, "ticket_number": "ARL-2026-000999",
                    "status": "closed"
                },
                "events": [{
                    "id": EVENT, "event_type": "status_changed",
                    "detail": "in_progress -> closed\\nWork note reference: " + note_id
                }]
            }, None)
        self.assertIn("verified", self.w.status.text())
        self.assertFalse(self.w.ticket_escalate_button.isEnabled())

    def test_archive_is_one_action_without_duplicating_closure_rationale(self):
        self.w.current_ticket["status"] = "closed"
        self.w.archive_button.setEnabled(True)
        with patch.object(QInputDialog, "getText") as reason, patch.object(
                QMessageBox, "question") as confirm:
            self.w.archive_current_ticket()
        reason.assert_not_called()
        confirm.assert_not_called()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "ticket-archive")
        self.assertEqual(self.calls[0][2], {"ticket_id": TICKET})
        with patch.object(self.w, "show_ticket_index"), patch.object(
                self.w, "load_tickets"):
            self.calls[0][3]({"ticket_id": TICKET, "archived": True}, None)
        self.assertIn("archived", self.w.status.text())

    def test_restore_dispatches_only_for_the_original_archiving_operator(self):
        self.w.current_ticket["status"] = "closed"
        self.w.current_ticket["archived_at"] = "2026-11-05T12:00:00Z"
        self.w.current_ticket["archived_by"] = "other-operator"
        with patch.object(QMessageBox, "warning") as warning:
            self.w.restore_archived_ticket()
        self.assertTrue(warning.called)
        self.assertEqual(self.calls, [])
        self.w.current_ticket["archived_by"] = "emprex"
        self.w.restore_archived_ticket()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "ticket-restore")
        self.assertEqual(self.calls[0][2], {"ticket_id": TICKET})
        with patch.object(self.w, "show_ticket_index"), patch.object(
                self.w, "load_tickets"):
            self.calls[0][3]({"ticket_id": TICKET, "restored": True}, None)
        self.assertIn("restored", self.w.status.text())
        self.assertEqual(len(self.calls), 1)

    def test_work_note_templates_append_without_overwriting_existing_draft(self):
        self.w.note_editor.setPlainText("Existing technical observation")
        select = self.w.note_template.findData("training")
        self.assertGreater(select, 0)
        self.w.note_template.setCurrentIndex(select)
        draft = self.w.note_editor.toPlainText()
        self.assertTrue(draft.startswith("Existing technical observation"))
        self.assertIn("Training objective:\nActivities completed:", draft)
        self.assertEqual(self.w.note_template.currentData(), None)
        self.assertEqual(
            self.w.note_character_count.text(),
            "{} / 12000 characters".format(len(draft.strip()))
        )
        self.assertEqual(self.calls, [])

    def test_security_evidence_template_is_optional_and_preserves_draft(self):
        self.w.note_editor.setPlainText("Existing L1 observation")
        idx = self.w.note_template.findData("security_evidence")
        self.assertGreater(idx, 0)
        self.w.note_template.setCurrentIndex(idx)
        first = self.w.note_editor.toPlainText()
        self.assertTrue(first.startswith("Existing L1 observation"))
        self.assertIn("Source system / source event ID:", first)
        self.assertIn("Approved scope (if applicable):", first)
        self.assertIn("Acknowledgement / verification evidence:", first)
        self.assertIn("Evidence gaps and uncertainty:", first)
        self.assertEqual(self.w.note_template.currentData(), None)
        self.w.note_template.setCurrentIndex(idx)
        self.assertEqual(self.w.note_editor.toPlainText(), first)
        self.assertEqual(self.calls, [])

    def test_reselecting_same_template_does_not_duplicate_it(self):
        self.w.note_editor.clear()
        idx = self.w.note_template.findData("training")
        self.w.note_template.setCurrentIndex(idx)
        first = self.w.note_editor.toPlainText()
        self.assertTrue(first.startswith("Training objective:"))
        self.w.note_template.setCurrentIndex(idx)
        self.assertEqual(self.w.note_editor.toPlainText(), first)
        self.assertEqual(self.w.note_template.currentData(), None)

    def test_history_shows_multiline_review_without_changing_saved_data(self):
        source = r"in_progress -> closed\nHuman completion review: Verified"
        display = self.w.ticket_history_detail_display(source)
        self.assertIn("\n    Human completion review", display)
        self.assertEqual(source, r"in_progress -> closed\nHuman completion review: Verified")
        self.assertEqual(self.calls, [])

    def test_no_saved_draft_starts_with_no_selected_template(self):
        self.w.note_editor.clear()
        self.w.note_template.setCurrentIndex(0)
        self.w.restore_work_note_draft({
            "available": True, "draft": None
        }, self.w.current_ticket)
        self.assertEqual(self.w.note_editor.toPlainText(), "")
        self.assertIsNone(self.w.note_template.currentData())
        self.assertIn("Empty Work Note", self.w.note_draft_notice.text())
        self.assertIn("no template selected", self.w.note_draft_notice.text())
        self.assertEqual(self.calls, [])

    def test_recovered_draft_is_not_an_implicitly_selected_template(self):
        self.w.note_template.setCurrentIndex(0)
        self.w.restore_work_note_draft({
            "available": True,
            "draft": {"body": "Operator's existing note", "revision": 2},
        }, self.w.current_ticket)
        self.assertEqual(self.w.note_editor.toPlainText(), "Operator's existing note")
        self.assertIsNone(self.w.note_template.currentData())
        self.assertIn("Recovered unsent", self.w.note_draft_notice.text())
        self.assertIn("revision 2", self.w.note_draft_notice.text())
        self.assertEqual(self.calls, [])

    def test_draft_recovers_exact_note_and_autosaves_with_revision(self):
        ticket = self.w.current_ticket
        self.w.restore_work_note_draft({
            "available": True,
            "draft": {"body": "Existing unsent analyst notes", "revision": 4}
        }, ticket)
        self.assertEqual(
            self.w.note_editor.toPlainText(), "Existing unsent analyst notes")
        self.assertEqual(self.w.note_draft_revision, 4)
        self.w.note_editor.setPlainText("Further work and supporting references")
        self.w.note_draft_timer.stop()
        self.w.persist_work_note_draft()
        self.assertEqual(len(self.calls), 1)
        action, arg, payload, callback = self.calls[0]
        self.assertEqual(action, "ticket-note-draft-save")
        self.assertEqual(payload, {
            "ticket_id": TICKET,
            "body": "Further work and supporting references",
            "expected_revision": 4,
        })
        callback({
            "ticket_id": TICKET, "saved": True, "revision": 5
        }, None)
        self.assertFalse(self.w.note_draft_dirty)
        self.assertEqual(self.w.note_draft_revision, 5)
        self.assertTrue(self.w.may_leave_work_note())
        self.assertEqual(len(self.calls), 1)

    def test_draft_revision_conflict_preserves_entered_text(self):
        self.w.restore_work_note_draft({
            "available": True, "draft": None
        }, self.w.current_ticket)
        self.w.note_editor.setPlainText("Keep this analysis after a conflict")
        self.w.note_draft_timer.stop()
        self.w.persist_work_note_draft()
        self.assertEqual(self.calls[-1][0], "ticket-note-draft-save")
        self.calls[-1][3](None, "Work Note draft changed; refresh")
        self.assertEqual(
            self.w.note_editor.toPlainText(),
            "Keep this analysis after a conflict")
        self.assertIn("not saved", self.w.note_draft_notice.text())
        self.assertFalse(self.w.note_draft_available)
        # Teardown is deliberately non-interactive. The application itself
        # still guards a real operator against losing the unsaved text.
        self.w.note_editor.clear()

    def test_cancel_and_missing_rationale_never_dispatch_status(self):
        with patch.object(QInputDialog,"getMultiLineText",return_value=("",False)):
            self.w.change_ticket_status()
        self.assertEqual(self.calls,[])
        with patch.object(QInputDialog,"getMultiLineText",return_value=("short",True)),patch.object(
                QMessageBox,"warning") as warning:
            self.w.change_ticket_status()
            self.assertTrue(warning.called)
        self.assertEqual(self.calls,[])
        with patch.object(QInputDialog,"getMultiLineText",return_value=(NOTE,True)),patch.object(
                QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
            self.w.change_ticket_status()
        self.assertEqual(self.calls,[])

    def test_missing_enterprise_escalation_is_explicit_not_simulated(self):
        self.assertIn("L1–L5 escalation", self.w.ticket_escalation_notice.text())
        self.assertIn("unavailable",self.w.ticket_escalation_notice.text())
        self.assertIn("local operator",self.w.ticket_escalation_notice.text())

    def test_only_local_assignee_can_resolve_and_button_explains_why(self):
        self.w.current_ticket["assigned_to"]=None
        self.w.refresh_status_action()
        self.assertFalse(self.w.update_status_button.isEnabled())
        self.assertIn("Assign this ticket",self.w.update_status_button.toolTip())
        with patch.object(QMessageBox,"warning") as warning:
            self.w.change_ticket_status()
            self.assertTrue(warning.called)
        self.assertEqual(self.calls,[])

    def test_resolve_requires_exact_postwrite_event_readback_and_no_retry(self):
        with patch.object(QInputDialog,"getMultiLineText",return_value=(NOTE,True)),patch.object(
                QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            self.w.change_ticket_status()
        self.assertEqual(len(self.calls),1)
        action,arg,payload,cb=self.calls[0]
        self.assertEqual(action,"ticket-status")
        self.assertEqual(payload,{
            "ticket_id":TICKET,"status":"resolved",
            "expected_status":"pending_review",
            "review_note":NOTE,"confirmed":True
        })
        self.assertFalse(self.w.update_status_button.isEnabled())
        cb({"ticket_id":TICKET,"from":"pending_review",
            "status":"resolved","event_id":EVENT},None)
        self.assertEqual([x[0] for x in self.calls],["ticket-status","ticket"])
        self.assertEqual(self.calls[1][1],TICKET)
        with patch.object(self.w,"load_tickets") as refresh,patch.object(
                self.w,"ticket_changed") as reread:
            self.calls[1][3]({
                "ticket":{"id":TICKET,"ticket_number":"ARL-2026-000999","status":"resolved"},
                "events":[{"id":EVENT,"event_type":"status_changed",
                           "detail":"pending_review -> resolved\\nHuman completion review: "+NOTE}]
            },None)
            self.assertTrue(refresh.called)
            self.assertIn("verified",self.w.status.text())
        self.assertEqual(len([c for c in self.calls if c[0]=="ticket-status"]),1)

    def test_ambiguous_success_never_blindly_resends(self):
        with patch.object(QInputDialog,"getMultiLineText",return_value=(NOTE,True)),patch.object(
                QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            self.w.change_ticket_status()
        self.calls[0][3]({"ticket_id":TICKET,"from":"pending_review",
                          "status":"resolved","event_id":EVENT},None)
        self.calls[1][3]({"ticket":{"id":TICKET,"status":"resolved"},
                          "events":[]},None)
        self.assertIn("not verified",self.w.status.text())
        self.assertFalse(self.w.update_status_button.isEnabled())
        self.assertEqual(len([c for c in self.calls if c[0]=="ticket-status"]),1)

    def test_closed_ticket_reopen_requires_review_and_event_readback(self):
        self.w.current_ticket["status"]="closed"
        self.w.ticket_status.clear()
        self.w.ticket_status.addItem("In Progress","in_progress")
        self.w.ticket_status.setEnabled(True)
        self.w.ticket_status.setCurrentIndex(0)
        self.w.refresh_status_action()
        with patch.object(QInputDialog,"getMultiLineText",return_value=(NOTE,True)),patch.object(
                QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            self.w.change_ticket_status()
        self.assertEqual(self.calls[-1][0],"ticket-status")
        payload=self.calls[-1][2]
        self.assertEqual(payload["expected_status"],"closed")
        self.assertEqual(payload["status"],"in_progress")
        self.assertTrue(payload["confirmed"])
        self.assertEqual(payload["review_note"],NOTE)
        self.calls[-1][3]({
            "ticket_id":TICKET,"from":"closed",
            "status":"in_progress","event_id":EVENT
        },None)
        self.assertEqual(self.calls[-1][0],"ticket")
        with patch.object(self.w,"load_tickets"):
            self.calls[-1][3]({
                "ticket":{"id":TICKET,"ticket_number":"ARL-2026-000999","status":"in_progress"},
                "events":[{"id":EVENT,"event_type":"status_changed","detail":"Human reopen review: "+NOTE}]
            },None)
        self.assertIn("verified",self.w.status.text())

    def test_my_tickets_readonly_queue_filter_priority_due_and_empty_state(self):
        self.w.my_tickets.setChecked(True)
        self.assertEqual(self.calls[-1][0], "tickets-mine")
        self.assertEqual(self.calls[-1][2], None)
        receive = self.calls[-1][3]
        receive({"items":[{
            "id":TICKET,"ticket_number":"ARL-2026-000999",
            "title":"Synthetic support","client_name":"Example Co",
            "status":"in_progress","archived_at":None,
            "assigned_to":"emprex","priority":"high",
            "next_due_on":"2026-11-16","next_action_title":"Call customer"
        }],"more":False,"priority_available":True,
        "actions_available":True},None)
        self.assertEqual(self.w.ticket_list.count(),1)
        label=self.w.ticket_list.item(0).text()
        self.assertIn("HIGH",label)
        self.assertIn("Next due 2026-11-16: Call customer",label)
        self.assertIn("Reported client: Example Co",label)
        self.w.show_archived.setChecked(True)
        self.assertEqual(self.calls[-1][0],"tickets-mine-archived")
        self.calls[-1][3]({"items":[],"more":False},None)
        self.assertIn("No tickets assigned to you",self.w.list_notice.text())
        self.assertFalse(any(c[0].endswith("-save") or c[0]=="ticket-status" for c in self.calls))

    def test_ticket_search_debounce_and_database_status_filter(self):
        self.assertIsNone(self.w.ticket_status_filter.currentData())
        self.w.search.setText("Critical training")
        self.assertTrue(self.w.ticket_search_timer.isActive())
        self.assertEqual(self.calls, [], "Typing does not send every keystroke")
        self.w.ticket_search_timer.stop()
        status = self.w.ticket_status_filter.findData("in_progress")
        self.assertGreater(status, 0)
        self.w.ticket_status_filter.setCurrentIndex(status)
        self.assertEqual(self.calls[-1][0], "ticket-list")
        self.assertEqual(self.calls[-1][2], {
            "search": "Critical training",
            "status": "in_progress",
            "mine_only": False,
            "include_archived": False,
        })
        self.w.my_tickets.setChecked(True)
        self.w.show_archived.setChecked(True)
        self.assertEqual(self.calls[-1][0], "ticket-list")
        self.assertTrue(self.calls[-1][2]["mine_only"])
        self.assertTrue(self.calls[-1][2]["include_archived"])
        self.w.ticket_clear_filters.click()
        self.assertEqual(self.w.search.text(), "")
        self.assertIsNone(self.w.ticket_status_filter.currentData())
        self.assertFalse(self.w.my_tickets.isChecked())
        self.assertFalse(self.w.show_archived.isChecked())
        self.assertEqual(self.calls[-1][0], "tickets")
        self.assertFalse(self.w.ticket_search_timer.isActive())
        self.assertFalse(any(c[0] == "ticket-status" for c in self.calls))

    def test_ticket_search_enter_flushes_debounce_once(self):
        self.w.search.setText("pending review")
        self.assertTrue(self.w.ticket_search_timer.isActive())
        self.w.search.returnPressed.emit()
        self.assertFalse(self.w.ticket_search_timer.isActive())
        self.assertEqual(self.calls[-1][0], "tickets")
        self.assertEqual(self.calls[-1][1], "pending review")
        self.assertEqual(len(self.calls), 1)

    def test_queue_toolbar_has_separate_search_and_secondary_action_rows(self):
        """Keep every existing filter accessible without one overloaded toolbar."""
        ticket_index = self.w.ticket_views.widget(0)
        layout = ticket_index.layout()
        primary = layout.itemAt(1).layout()
        secondary = layout.itemAt(2).layout()
        self.assertIsNotNone(primary)
        self.assertIsNotNone(secondary)
        primary_controls = [
            primary.itemAt(i).widget() for i in range(primary.count())
        ]
        secondary_controls = [
            secondary.itemAt(i).widget() for i in range(secondary.count())
        ]
        self.assertIn(self.w.search, primary_controls)
        self.assertIn(self.w.ticket_status_filter, primary_controls)
        self.assertNotIn(self.w.my_tickets, primary_controls)
        self.assertIn(self.w.my_tickets, secondary_controls)
        self.assertIn(self.w.show_archived, secondary_controls)
        self.assertIn(self.w.ticket_clear_filters, secondary_controls)
        self.assertTrue(any(
            isinstance(widget, QPushButton) and widget.text() == "Refresh tickets"
            for widget in secondary_controls
        ))
        self.assertEqual(self.calls, [])

    def test_routine_request_is_plain_but_assessment_context_is_preserved(self):
        """The UI may hide technical clutter; it must not rewrite ticket data."""
        ticket = {
            "scope_text": "Prepare internal training materials",
            "system_owner": "Synthetic assessment owner",
            "target_reference": "git://synthetic.example/project",
            "target_kind": "git",
        }
        original = dict(ticket)
        routine = self.w._ticket_request_display(ticket, "routine_internal")
        self.assertEqual(routine, ticket["scope_text"])
        self.assertNotIn("Target:", routine)
        reviewed = self.w._ticket_request_display(ticket, "reviewed")
        self.assertIn("System owner (historical intake)", reviewed)
        self.assertIn("git://synthetic.example/project", reviewed)
        self.assertIn(ticket["scope_text"], reviewed)
        self.assertEqual(
            self.w._ticket_request_display(ticket, None), reviewed,
            "Unknown profiles must retain full technical context",
        )
        self.assertEqual(ticket, original)
        self.assertEqual(self.calls, [])

    def test_compact_manual_ticket_intake_hides_optional_contact_until_needed(self):
        self.w.open_new_ticket()
        try:
            self.assertTrue(self.w.new_ticket_dialog.isVisible())
            self.assertEqual(self.w.intake_source.currentData(), "manual")
            self.assertEqual(self.w.intake_client_label.text(),
                             "Organisation / team *")
            self.assertTrue(self.w.intake_contact_panel.isHidden())
            self.assertLessEqual(self.w.intake_description.maximumHeight(), 165)
            self.assertEqual(self.w.intake_contact_toggle.text(),
                             "▸ Contact details (optional)")
            self.w.intake_contact_toggle.click()
            self.assertFalse(self.w.intake_contact_panel.isHidden())
            self.w.intake_phone.setText("+44 20 7000 0000")
            self.w.intake_contact_toggle.click()
            self.assertEqual(self.w.intake_phone.text(), "+44 20 7000 0000")
            self.w.intake_source.setCurrentIndex(
                self.w.intake_source.findData("phone")
            )
            self.assertFalse(self.w.intake_contact_panel.isHidden())
            self.assertEqual(self.w.intake_client_label.text(),
                             "Organisation / client *")
            self.w.intake_source.setCurrentIndex(
                self.w.intake_source.findData("manual")
            )
            self.assertFalse(self.w.intake_contact_panel.isHidden(),
                             "Existing contact data should stay accessible")
            self.assertEqual(self.calls, [])
        finally:
            self.w.new_ticket_dialog.reject()

    def test_new_ticket_resets_old_status_and_owner_filters_after_readback(self):
        self.w.ticket_status_filter.setCurrentIndex(
            self.w.ticket_status_filter.findData("closed")
        )
        self.w.my_tickets.setChecked(True)
        self.calls.clear()
        self.w.open_new_ticket()
        self.w.intake_client.setText("Internal engineering")
        self.w.intake_title.setText("Review operational checklist")
        self.w.intake_description.setPlainText(
            "Review the existing internal operational checklist"
        )
        self.w.create_ticket()
        self.assertEqual(self.calls[-1][0], "create-ticket")
        self.assertEqual(self.calls[-1][2]["source"], "manual")
        self.assertEqual(self.calls[-1][2]["client_name"], "Internal engineering")
        self.calls[-1][3]({
            "id":TICKET,"ticket_number":"ARL-2026-000999",
            "status":"new","source":"manual"
        },None)
        self.assertEqual(self.calls[-1][0], "ticket")
        self.calls[-1][3]({
            "ticket":{
                "id":TICKET,"ticket_number":"ARL-2026-000999",
                "title":"Review operational checklist",
                "client_name":"Internal engineering",
                "target_reference":"intake:manual","status":"new"
            },
            "events":[{"id":EVENT,"event_type":"created"}]
        },None)
        self.assertIsNone(self.w.ticket_status_filter.currentData())
        self.assertFalse(self.w.my_tickets.isChecked())
        self.assertEqual(self.calls[-1][0],"tickets")
        self.assertEqual(self.w.pending_ticket_id,TICKET)

    def test_new_ticket_from_company_prefills_exact_identity_but_never_auto_links(self):
        company_id="33333333-4444-4555-8666-777777777777"
        self.w.crm_company_id=company_id
        self.w.crm_company_items=[{"id":company_id,"name":"Example Synthetic Co"}]
        self.w.crm_link_ticket_button.setEnabled(True)
        self.w.open_new_company_ticket()
        self.assertTrue(self.w.new_ticket_dialog.isVisible())
        self.assertEqual(self.w.intake_client.text(),"Example Synthetic Co")
        self.assertTrue(self.w.intake_client.isReadOnly())
        self.w.intake_title.setText("Synthetic support request")
        self.w.intake_description.setPlainText("Synthetic question for an operator")
        with patch.object(self.w,"open_ticket_link_dialog") as show_review:
            self.w.create_ticket()
            self.assertEqual(self.calls[-1][0],"create-ticket")
            self.assertEqual(self.calls[-1][2]["client_name"],"Example Synthetic Co")
            self.calls[-1][3]({
                "id":TICKET,"ticket_number":"ARL-2026-000999","source":"manual"
            },None)
            self.assertEqual(self.calls[-1][0],"ticket")
            self.calls[-1][3]({
                "ticket":{
                    "id":TICKET,"ticket_number":"ARL-2026-000999",
                    "title":"Synthetic support request",
                    "client_name":"Example Synthetic Co",
                    "target_reference":"intake:phone","status":"new"
                },
                "events":[{"id":EVENT,"event_type":"created"}]
            },None)
            self.assertTrue(show_review.called)
            self.assertEqual(self.w.crm_ticket_link_prefill,"ARL-2026-000999")
        self.assertFalse(any(c[0]=="crm-link-ticket" for c in self.calls))
        self.assertIn("no automatic link",self.w.status.text())

    def test_cancel_new_company_ticket_dispatches_no_write(self):
        self.w.crm_company_id="33333333-4444-4555-8666-777777777777"
        self.w.crm_company_items=[{
            "id":self.w.crm_company_id,"name":"Example Synthetic Co"
        }]
        self.w.open_new_company_ticket()
        self.w.new_ticket_dialog.reject()
        self.assertIsNone(self.w.new_ticket_company_context)
        self.assertEqual(self.calls,[])


    def test_create_ticket_ambiguous_write_is_not_retried(self):
        self.w.open_new_ticket()
        self.w.intake_client.setText("Example Co")
        self.w.intake_title.setText("Synthetic support request")
        self.w.intake_description.setPlainText("Synthetic request to be reviewed")
        self.w.create_ticket()
        self.assertEqual(self.calls[-1][0],"create-ticket")
        with patch.object(QMessageBox,"warning") as warning:
            self.calls[-1][3](None,"Bridge timeout after possible commit")
        self.assertTrue(warning.called)
        self.assertFalse(self.w.intake_submit.isEnabled())
        self.w.create_ticket()
        self.assertEqual(len([c for c in self.calls if c[0]=="create-ticket"]),1)
        self.assertIn("NOT VERIFIED",self.w.status.text())

    def test_create_ticket_requires_exact_canonical_readback(self):
        self.w.open_new_ticket()
        self.w.intake_client.setText("Example Co")
        self.w.intake_title.setText("Synthetic support request")
        self.w.intake_description.setPlainText("Synthetic request to be reviewed")
        self.w.create_ticket()
        self.calls[-1][3]({
            "id":TICKET,"ticket_number":"ARL-2026-000999","source":"manual"
        },None)
        self.assertEqual([c[0] for c in self.calls[-2:]],["create-ticket","ticket"])
        with patch.object(QMessageBox,"warning") as warning:
            self.calls[-1][3]({
                "ticket":{"id":TICKET,"ticket_number":"ARL-2026-000999",
                          "title":"Synthetic support request","client_name":"Example Co",
                          "target_reference":"intake:phone","status":"new"},
                "events":[]
            },None)
        self.assertTrue(warning.called)
        self.assertFalse(self.w.intake_submit.isEnabled())
        self.assertIn("NOT VERIFIED",self.w.status.text())
        self.assertEqual(len([c for c in self.calls if c[0]=="create-ticket"]),1)

    def test_closed_intake_during_bridge_result_never_opens_link_review(self):
        company_id="33333333-4444-4555-8666-777777777777"
        self.w.crm_company_id=company_id
        self.w.crm_company_items=[{"id":company_id,"name":"Example Synthetic Co"}]
        self.w.crm_link_ticket_button.setEnabled(True)
        self.w.open_new_company_ticket()
        self.w.intake_title.setText("Synthetic support request")
        self.w.intake_description.setPlainText("Synthetic support request to be reviewed")
        self.w.create_ticket()
        create_cb=self.calls[-1][3]
        self.w.new_ticket_dialog.reject()
        self.assertIsNone(self.w.new_ticket_company_context)
        create_cb({"id":TICKET,"ticket_number":"ARL-2026-000999"},None)
        read_cb=self.calls[-1][3]
        with patch.object(self.w,"open_ticket_link_dialog") as review:
            read_cb({
                "ticket":{
                    "id":TICKET,"ticket_number":"ARL-2026-000999",
                    "title":"Synthetic support request",
                    "client_name":"Example Synthetic Co",
                    "target_reference":"intake:phone","status":"new"
                },
                "events":[{"id":EVENT,"event_type":"created"}]
            },None)
            self.assertFalse(review.called)
        self.assertIn("No company link was attempted",self.w.status.text())
        self.assertFalse(any(c[0]=="crm-link-ticket" for c in self.calls))

if __name__=="__main__":
    unittest.main()
