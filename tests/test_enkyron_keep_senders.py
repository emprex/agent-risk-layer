"""Exercise mailbox-scoped filing preferences with synthetic identities only."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QComboBox, QToolButton
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc
from desktop.enkyron_mail_workspace import MailInboxView


class KeepSenders(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.view = MailInboxView()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.view.close)
        self.view.set_owner_mailboxes({"mailboxes": [
            dict(key=key, address=key+"@example.org") for key in ("support", "direction")]})
        self.view.set_local_mode()
        self.view.preferences = QSettings(folder.name + "/mail.ini", QSettings.Format.IniFormat)

    def edit(self, sender, actions):
        errors = []
        def run():
            dialog = self.app.activeModalWidget()
            try:
                for action in actions:
                    if isinstance(action, str):
                        next(b for b in dialog.findChildren(QPushButton) if b.text() == action).click()
                    else:
                        action(dialog)
            except Exception as error:
                errors.append(error)
            finally:
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(0, run)
        self.view._manage_keep_senders("support", sender)
        if errors:
            raise errors[0]

    def test_save_cancel_remove_and_rule_payload(self):
        address = "Demo <Team@Example.org>"
        self.edit(address, ["Add", "Cancel"])
        self.assertEqual(self.view._keep_senders(), {})
        self.edit(address, ["Save"])
        self.edit(address, ["Add", "Save"])
        self.assertEqual(self.view._keep_senders(), {"support":["team@example.org"]})
        self.assertEqual(self.view.automatic_filing(), {"rules":[]})
        rule = dict(mailbox="support", contains="Review", folder="user_"+"a"*32)
        self.view.preferences.setValue(self.view._account_preferences()+"rules", json.dumps([rule]))
        self.assertEqual(self.view.automatic_filing(), dict(rules=[rule], keep_senders={
            "support":["team@example.org"]}))
        self.edit(address, ["Remove", "Save"])
        self.assertEqual(self.view._keep_senders(), {})

    def test_scope_and_validation(self):
        for bad in ["info@example.org <other@example.org>", "a@b.org\nc@d.org",
                    "@example.org", "a@example.org,b@example.org", "*@example.org"]:
            self.assertFalse(self.view._filing_address(bad))
        self.edit("a@example.org", ["Add",
            lambda d: d.findChild(QComboBox).setCurrentIndex(1),
            lambda d: d.findChild(QLineEdit).setText("b@example.org"), "Save"])
        self.assertEqual(self.view._keep_senders(), {
            "support":["a@example.org"], "direction":["b@example.org"]})
        self.view.set_owner_mailboxes({})
        self.assertEqual(self.view._keep_senders(), {})

    def test_folder_command_visible(self):
        self.view.resize(1050, 680)
        self.view.show()
        self.view.ribbon_tabs.setCurrentIndex(2)
        self.app.processEvents()
        button = next(b for b in self.view.findChildren(QToolButton) if b.text() == "Keep in Inbox…")
        self.assertTrue(button.isVisible())
        self.assertLessEqual(button.geometry().right(), button.parentWidget().width())
