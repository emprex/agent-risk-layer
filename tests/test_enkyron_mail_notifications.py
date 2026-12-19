"""Offline ENK-MAIL-06N checks. Never contact the desktop notification service."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QProcess, QSettings
from PySide6.QtWidgets import QApplication
from desktop.enkyron_mail_workspace import MailInboxView


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        prefs = QSettings(folder.name + "/test.ini", QSettings.Format.IniFormat)
        settings = patch("desktop.enkyron_mail_workspace.QSettings", return_value=prefs)
        self.addCleanup(settings.stop)
        settings.start()
        self.view = MailInboxView()
        self.addCleanup(self.view.close)
        self.view.set_owner_mailboxes({"mailboxes": [
            dict(key=k, address=k+"@example.org") for k in ("support", "direction")]})
        self.view.set_local_mode()
        self.account = self.view._account_preferences()
        self.rows = [dict(mailbox=k, thread_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee"+str(i),
                          subject="<Test>\n& demo", timestamp=self.view.notify_since+i)
                     for i, k in enumerate(("support", "direction"))]
        self.folders = [dict(key="inbox", unread_count=73)]

    def send(self):
        self.view.notify_arrivals(self.rows, self.folders, self.account)

    def test_hidden_by_default_and_explicit_preview(self):
        with patch.object(self.view, "_send_notification") as send:
            self.send()
            title, body, target, _ = send.call_args.args
            self.assertIn("73 unread", title)
            self.assertEqual(body, "2 new conversations")
            self.assertEqual(target[:2], ("direction", self.rows[1]["thread_id"]))
            self.view.subject_preview.setChecked(True)
            self.send()
            self.assertIn("&lt;Test&gt; &amp; demo", send.call_args.args[1])
            self.assertTrue(self.view.preferences.value("notifySubject", type=bool))
            self.view.alerts.setChecked(False)
            self.send()
            self.assertEqual(send.call_count, 2)

    def test_invalid_stale_and_revoked(self):
        with patch.object(self.view, "_send_notification") as send:
            self.view.notify_arrivals(self.rows, self.folders, "previous account")
            self.view.notify_arrivals(self.rows, [], self.account)
            self.view.notify_arrivals([dict(self.rows[0], timestamp=0),
                                       dict(self.rows[1], thread_id="bad")], self.folders, self.account)
            self.view.set_owner_mailboxes({})
            self.send()
            send.assert_not_called()

    def test_native_action_is_bound_to_original_thread(self):
        opened = []
        self.view.notificationOpened.connect(lambda *args: opened.append(args))
        real_start = QProcess.start
        def simulate(process, executable, args):
            self.assertEqual(executable, "/usr/bin/notify-send")
            self.assertNotIn("Test", str(args))
            real_start(process, sys.executable, ["-c", "print('default')"])
        with patch.object(QProcess, "start", simulate):
            self.send()
            self.rows.reverse()
            child = next(iter(self.view._notifiers))
            self.assertTrue(child.waitForFinished(5000))
            self.assertEqual(opened[0][:2], ("direction", self.rows[0]["thread_id"]))
            self.assertFalse(self.view._notifiers)
            self.send()
            self.view.set_owner_mailboxes({})
            next(iter(self.view._notifiers)).waitForFinished(5000)
            self.assertEqual(len(opened), 1)

    def test_notification_menu_stays_visible_and_shares_layout_settings(self):
        from PySide6.QtWidgets import QWidget
        v = self.view
        v.install_day_panel(QWidget())
        v.show()
        button = v.notification_button
        self.assertEqual(button.menu().actions(), [v.alerts, v.subject_preview])
        self.assertIn(v.alerts, v.list_layout.menu().actions())
        self.assertFalse(button.icon().isNull())
        for width in (1370, 1050):
            v.resize(width, 740)
            for index in range(v.ribbon_tabs.count()):
                v.ribbon_tabs.setCurrentIndex(index)
                self.app.processEvents()
                self.assertTrue(button.isVisible())
                self.assertLess(button.geometry().right(), v.new_email_button.geometry().left())
                self.assertGreater(button.geometry().left(), v.ribbon_tabs.geometry().right())
                self.assertLess(v.collapse.geometry().right(), width)
                self.assertEqual(button.text(), "Notifications On" if width >= 1100 else "Alerts On")
        v.collapse.click()
        self.assertTrue(button.isVisible())
        button.menu().actions()[0].trigger()
        self.assertEqual(button.accessibleName(), "Notifications Off")
        self.assertFalse(v.subject_preview.isEnabled())
        v.alerts.trigger()
        self.assertEqual(button.accessibleName(), "Notifications On")
        self.assertTrue(v.subject_preview.isEnabled())
