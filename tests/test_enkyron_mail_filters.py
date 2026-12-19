"""Isolated Mail filter requests, saved settings and attachment metadata."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QInputDialog,
                                   QLineEdit, QListWidget, QMessageBox, QPushButton)
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow
from desktop.enkyron_mail_workspace import MailInboxView


class MailFiltersTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ini = tmp.name + "/filters.ini"
        self.v = self.make_view()

    def make_view(self):
        v = MailInboxView()
        self.addCleanup(v.close)
        v.set_owner_mailboxes({"mailboxes": [
            dict(key=k, address=k+"@example.org") for k in ("direction", "support")]})
        with patch("desktop.enkyron_mail_workspace.QSettings",
                   return_value=QSettings(self.ini, QSettings.Format.IniFormat)):
            v.set_local_mode()
        v.resize(1050, 720)
        v.show()
        v.filter_button.click()
        self.app.processEvents()
        return v

    def test_named_filter_survives_restart_and_is_scoped_and_deletable(self):
        v = self.v
        v.search_scope.setCurrentIndex(3)
        v.search.setText("Audit")
        v.mail_sort.setCurrentIndex(1)
        v.quick_filter.setCurrentIndex(1)
        v.criteria_edits["from"].setText("example.org")
        v.criteria_edits["filename"].setText(".pdf")
        v.criteria_checks["flagged"].setChecked(True)
        expected = v._filter_spec()
        with patch.object(QInputDialog, "getText", return_value=("Reports", True)):
            v._save_filter()
        v.preferences.sync()
        v.close()
        other = self.make_view()
        self.assertEqual(other.saved_filters.itemText(1), "Reports")
        submitted = []
        other.localSearchRequested.connect(submitted.append)
        other.saved_filters.setCurrentIndex(1)
        other.saved_filters.activated.emit(1)
        self.assertEqual(submitted, ["Audit"])
        self.assertEqual(other._filter_spec(), expected)
        self.assertEqual(other.active_criteria, expected["criteria"])
        other.account_picker.setCurrentIndex(1)
        self.assertEqual(other._named_filters(), {})
        self.assertEqual(other.active_criteria, {})
        other.account_picker.setCurrentIndex(0)
        other.filter_button.click()
        other.saved_filters.setCurrentIndex(1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            other.delete_filter.click()
        self.assertEqual(other._named_filters(), {})

    def test_paging_stale_results_and_clear(self):
        v = self.v
        owner = Mock(mail_inbox=v, mail_provider_ready=True, _mail_auto_running=False,
                     _mail_sync_running=False)
        def load(term):
            EnkyronWindow.load_local_mail(owner, search=term)
        v.localSearchRequested.connect(load)
        v.criteria_edits["from"].setText("client")
        v.criteria_checks["unread"].setChecked(True)
        v._apply_filters()
        first = owner.bridge.call.call_args.kwargs
        criteria = {"from":"client", "unread":True}
        self.assertEqual(first["payload"]["criteria"], criteria)
        self.assertEqual(first["payload"]["folder"], "all")
        first["callback"](dict(items=[], has_more=True), None)
        EnkyronWindow.load_local_mail(owner, page=1)
        call = owner.bridge.call.call_args.kwargs
        self.assertEqual(call["payload"]["page"], 1)
        self.assertEqual(call["payload"]["criteria"], criteria)
        v._clear_filters()
        request = owner.bridge.call.call_args.kwargs
        self.assertNotIn("criteria", request["payload"])
        self.assertEqual(request["payload"]["folder"], "inbox")
        with patch.object(v, "show_threads") as display:
            call["callback"](dict(items=[]), None)
            display.assert_not_called()
            request["callback"](dict(items=[]), None)
            display.assert_called_once()

    def test_no_overwrite_when_navigation_cancelled_or_invalid_settings(self):
        v = self.v
        v.preferences.setValue(v._filter_key(), '{"broken":{"criteria":{"from":false}}}')
        self.assertEqual(v._named_filters(), {})
        v.criteria_edits["subject"].setText("Review")
        events = []
        v.localSearchRequested.connect(events.append)
        with patch.object(v, "_confirm_inline_reply_discard", return_value=False):
            v._apply_filters()
        self.assertEqual(v.active_criteria, {})
        self.assertEqual(events, [])
        v.activate_local_folder("drafts")
        self.assertTrue(v.filter_button.isHidden())
        self.assertTrue(v.filters.isHidden())

    def test_received_file_search_keeps_exact_reference_and_blocks_empty_selection(self):
        v = self.v
        v.current_thread_mailbox, v.current_thread_id = "support", "thread"
        owner = Mock(mail_inbox=v)
        dialog = QDialog()
        self.addCleanup(dialog.close)
        owner.independent_work_window.return_value = dialog
        EnkyronWindow.open_mail_attachments(owner, "support", "thread")
        base = dict(message_id="a"*36, size=1024, state="metadata_only")
        rows = [dict(base, filename="notes.txt", attachment_id="first"),
                dict(base, filename="Report.PDF", attachment_id="second",
                     state="quarantined_unscanned")]
        owner.bridge.call.call_args.kwargs["callback"](dict(available=True, items=rows), None)
        files = dialog.findChild(QListWidget)
        search = dialog.findChild(QLineEdit)
        kind, state = dialog.findChildren(QComboBox)
        preview = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Preview")
        search.setText("report")
        self.assertEqual(files.currentRow(), 1)
        kind.setCurrentIndex(1)
        state.setCurrentIndex(1)
        self.assertFalse(preview.isEnabled())
        self.assertEqual(files.currentRow(), -1)
        state.setCurrentIndex(2)
        self.assertTrue(preview.isEnabled())
        self.assertEqual(owner.bridge.call.call_count, 1)
        preview.click()
        self.assertEqual(owner.open_mail_attachment_inline.call_args.args[-1], "second")

    def test_cancel_rule_edit_preserves_existing_rule_and_allows_save(self):
        v = self.v
        import json
        rule = dict(mailbox="direction", contains="Original subject",
                    folder="user_" + "a"*32)
        v.local_folders = [dict(key=rule["folder"], name="Reports")]
        path = v._account_preferences() + "rules"
        v.preferences.setValue(path, json.dumps([rule]))

        def exercise(dialog):
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            listing = dialog.findChild(QListWidget)
            term = dialog.findChild(QLineEdit)
            listing.setCurrentRow(0)
            buttons["Edit"].click()
            self.assertFalse(listing.isEnabled())
            term.setText("Discard this change")
            buttons["Cancel edit"].click()
            self.assertTrue(listing.isEnabled())
            self.assertEqual(term.text(), "")
            self.assertIn("Original subject", listing.item(0).text())
            buttons["Save rules"].click()
            return dialog.result()

        with patch.object(QDialog, "exec", exercise):
            v._manage_rules()
        self.assertEqual(v.inbox_rules(), [rule])

    def test_l07_favorite_order_survives_fresh_view(self):
        v = self.v
        folders = [dict(key="user_" + c*32, name=name, system=False)
                   for c, name in (("a", "Reports"), ("b", "Clients"))]
        keys = [f["key"] for f in folders]
        v.set_local_folders(folders)
        for key in keys:
            v._folder = key
            v._toggle_favorite()
        v._reorder_favorite(keys[1], -1)
        v._reorder_favorite(keys[1], -1)  # Boundary must be a no-op.
        self.assertEqual(v._favorites(), keys[::-1])
        v.preferences.sync()
        v.close()
        other = self.make_view()
        other.set_local_folders(folders)
        self.assertEqual(other._favorites(), keys[::-1])
        self.assertEqual([other.folder_tree.topLevelItem(i).data(
            0, Qt.ItemDataRole.UserRole) for i in range(2)], keys[::-1])

    def test_l07_rule_order_and_disabled_state_survive_fresh_view(self):
        import json
        v = self.v
        folder = "user_" + "a"*32
        v.local_folders = [dict(key=folder, name="Reports")]
        rules = [dict(mailbox="direction", contains=term, folder=folder)
                 for term in ("Audit", "Report")]
        path = v._account_preferences() + "rules"
        v.preferences.setValue(path, json.dumps(rules))

        def exercise(dialog):
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            listing = dialog.findChild(QListWidget)
            listing.setCurrentRow(1)
            buttons["Move up"].click()
            listing.item(0).setCheckState(Qt.CheckState.Unchecked)
            buttons["Save rules"].click()
            return dialog.result()

        with patch.object(QDialog, "exec", exercise):
            v._manage_rules()
        expected = [dict(rules[1], enabled=False), rules[0]]
        self.assertEqual(v.inbox_rules(), expected)
        v.preferences.sync()
        v.close()
        other = self.make_view()
        self.assertEqual(other.inbox_rules(), expected)
