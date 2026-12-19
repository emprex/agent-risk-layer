"""Mail address book and calendar, using synthetic CRM responses only."""
import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QMainWindow
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow
from desktop.enkyron_calendar_view import MailCalendarView


class DirectoryTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.owner = w = EnkyronWindow.__new__(EnkyronWindow)
        QMainWindow.__init__(w)
        w.bridge = Mock()
        w.mail_inbox = Mock(selected_mailbox="support")
        w.calendar_view = MailCalendarView()
        self.addCleanup(w.calendar_view.close_editors)
        w.crm_draft_dialog = None
        w.show_mail_draft_dialog = Mock()
        w.open_mail_workspace_target("Contacts")
        self.book = w._mail_directory
        self.addCleanup(self.book.close)
        self.addCleanup(w.deleteLater)
        self.app.processEvents()

    def search(self, text):
        self.book.query.setText(text)
        self.book.timer.stop()
        self.book._search()
        self.assertEqual(self.owner.bridge.call.call_args.args, ("crm-mail-recipients", text))
        return self.owner.bridge.call.call_args.kwargs["callback"]

    def populate(self):
        self.search("Example")(dict(available=True, items=[
            dict(full_name="First", email="first@example.org"),
            dict(full_name="Second", email="second@example.org")]), None)
        self.book.results.setCurrentRow(0)

    def test_nonmodal_singleton_and_late_callback(self):
        book, w = self.book, self.owner
        self.assertTrue(book.isVisible())
        self.assertFalse(book.isModal())
        self.assertIsNone(book.parent())
        self.assertTrue(book.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)
        book.resize(670, 380)
        book.move(140, 100)
        w.open_mail_workspace_target("Contacts")
        self.assertIs(w._mail_directory, book)
        self.assertTrue(book.query.hasFocus())
        late = self.search("late")
        self.populate()
        late(dict(available=True, items=[]), None)
        self.assertEqual(book.results.count(), 2)
        final = self.search("final")
        self.assertFalse(book.add.isEnabled())
        book.close()
        final(dict(available=True, items=[dict(email="late@example.org")]), None)
        self.assertFalse(w._independent_work_windows)
        self.assertIsNone(w._mail_directory)
        self.assertEqual(book.results.count(), 0)

    def test_compose_does_not_replace_an_existing_draft(self):
        self.populate()
        w = self.owner
        w.crm_draft_dialog = QDialog()
        w.crm_draft_dialog.show()
        self.book.add.click()
        w.show_mail_draft_dialog.assert_not_called()
        w.crm_draft_dialog.close()
        self.book.results.setCurrentRow(1)
        self.book.add.click()
        w.show_mail_draft_dialog.assert_called_once()
        draft = w.show_mail_draft_dialog.call_args.args[0]
        self.assertEqual(draft["to_recipients"], ["second@example.org"])
        self.assertEqual(draft["mailbox_key"], "support")
        w.bridge.call.assert_called_once()

    def test_calendar_isolated_drafts_and_no_submission(self):
        self.populate()
        cal = self.owner.calendar_view
        created = []
        cal.taskCreateRequested.connect(created.append)
        cal.eventCreateRequested.connect(created.append)
        self.book.contact_buttons["task"].click()
        self.book.results.setCurrentRow(1)
        self.book.contact_buttons["event"].click()
        task, event = cal._dialogs
        self.book.close()
        self.assertTrue(task.isVisible() and event.isVisible())
        self.assertEqual(task.notes_input.toPlainText(), "Contact: first@example.org")
        self.assertEqual(event.notes_input.toPlainText(), "Contact: second@example.org")
        task.reject()
        event.reject()
        self.assertFalse(created)
        self.owner.bridge.call.assert_called_once()
