"""Synthetic Qt reply recovery with no live transport or database."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtTest import QTest
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow
from desktop.enkyron_mail_workspace import MailInboxView
from desktop.enkyron_mail_outgoing import add_outgoing, _m05_outgoing_folder
from desktop.enkyron_reply_recovery import ReplyRecovery

B = QMessageBox.StandardButton


class Shell:
    _m05_outgoing_reply_open = EnkyronWindow._m05_outgoing_reply_open
    _m05_outgoing_show = EnkyronWindow._m05_outgoing_show


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = patch.dict(os.environ, XDG_DATA_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.w = Shell()
        self.w.bridge = Mock()
        self.v = self.w.mail_inbox = MailInboxView()
        self.addCleanup(self.v.close)
        self.addCleanup(self.v.hide_reply_editor)
        self.r = self.v.reply_recovery = ReplyRecovery(self.w)
        self.ctx = dict(mailbox="support", thread_id="thread", email_id="source",
                        recipient="test@example.org")
        self.v.current_thread_mailbox = "support"
        self.v.current_thread_id = "thread"
        self.open()

    def open(self):
        self.v.show_reply_editor("support", "thread", self.ctx["recipient"])
        self.w._m05_outgoing_reply_open("support", "thread")
        self.r.begin(self.ctx)

    def attach(self):
        file = self.home/"sample.txt"
        file.write_text("demo")
        key = self.w._m05_reply_file_key
        add_outgoing(key, [file])
        self.w._m05_outgoing_show(key, self.v.m05_reply_file_label)
        return key

    def test_debounce_restore_and_discard(self):
        self.r.timer.setInterval(10)
        self.v.reply_body.setPlainText("Hello 🌎\n\nTest Team")
        self.v.reply_signature.block = "Test Team"
        self.v.reply_cc.setText("copy@example.org")
        self.v.reply_bcc.setText("private@example.org")
        self.v.reply_all_toggle.setChecked(True)
        QTest.qWait(60)
        path = self.r.path
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.v.reply_body.add_picture(True)
        runs = self.v.reply_body.runs()
        self.assertTrue(runs)
        key = self.attach()
        self.v.hide_reply_editor()
        with patch.object(QMessageBox, "question", return_value=B.Yes):
            self.open()
        self.assertEqual(self.v.reply_body.runs(), runs)
        self.assertEqual(self.v.reply_body.toPlainText().count("Test Team"), 1)
        self.assertEqual(self.v.reply_signature.block, "Test Team")
        self.assertEqual(self.v.reply_bcc.text(), "private@example.org")
        self.assertFalse(self.v.reply_people_panel.isHidden())
        self.assertTrue(self.v.reply_all_toggle.isChecked())
        self.assertEqual(self.w._m05_reply_file_key, key)
        with patch.object(QMessageBox, "question", return_value=B.Discard):
            self.v.cancel_reply_editor()
        self.assertFalse(path.exists())
        self.assertFalse(_m05_outgoing_folder(key).exists())
        self.w.bridge.call.assert_not_called()

    def test_context_and_close(self):
        self.v.reply_body.setPlainText("Unsaved reply")
        path = self.r.path
        with patch.object(QMessageBox, "question", return_value=B.Cancel):
            self.v.cancel_reply_editor()
        self.assertFalse(self.v.reply_editor.isHidden())
        with patch.object(QMessageBox, "question", return_value=B.Save):
            self.v.cancel_reply_editor()
        self.assertTrue(path.exists())
        for field in self.ctx:
            self.r.begin(dict(self.ctx, **{field:"other"}))
            self.assertNotEqual(self.r.path, path)
        self.r.stop()
        with patch.object(QMessageBox, "question", return_value=B.Cancel):
            self.open()
        self.assertTrue(path.exists())
        self.assertTrue(self.v.reply_editor.isHidden())

    def test_follow_up_and_transfer(self):
        ctx = dict(mailbox="direction", draft_id="saved", recipient="test@example.org")
        self.r.begin(ctx)
        self.v.reply_body.setPlainText("Follow-up")
        self.assertTrue(self.r.save())
        path = self.r.path
        self.v.reply_body.clear()
        with patch.object(QMessageBox, "question", return_value=B.Yes):
            self.r.begin(dict(ctx, index=42))
        self.assertEqual(self.v.reply_body.toPlainText(), "Follow-up")
        self.v.reply_body.insertPlainText("!")
        self.assertTrue(self.r.forget())
        self.assertFalse(self.r.timer.isActive())
        self.assertFalse(path.exists())
        self.assertFalse(self.r.save())

    def test_failure_preserves_existing_copy(self):
        key = self.attach()
        path = self.r.path
        previous = path.read_bytes()
        self.v.reply_body.setPlainText("New text")
        with patch("os.replace", side_effect=OSError), patch.object(
                QMessageBox, "question", return_value=B.Save):
            self.v.cancel_reply_editor()
        self.assertFalse(self.v.reply_editor.isHidden())
        self.assertEqual(path.read_bytes(), previous)
        next(_m05_outgoing_folder(key).glob("*.blob")).write_bytes(b"fake")
        self.v.hide_reply_editor()
        with patch.object(QMessageBox, "warning") as warn, patch.object(
                QMessageBox, "question", return_value=B.Yes):
            self.open()
        warn.assert_called_once()
        self.assertTrue(self.v.reply_editor.isHidden())
        self.assertTrue(path.exists())
        self.w.bridge.call.assert_not_called()

    def test_discard_at_reopen_and_signature_only(self):
        self.v.reply_body.setPlainText("Test signature")
        self.v.reply_signature.block = "Test signature"
        self.assertTrue(self.r.save())
        path = self.r.path
        self.assertFalse(path.exists())
        key = self.attach()
        self.assertTrue(path.exists())
        self.v.hide_reply_editor()
        with patch.object(QMessageBox, "question", return_value=B.Discard):
            self.open()
        self.assertFalse(path.exists())
        self.assertFalse(_m05_outgoing_folder(key).exists())
        self.assertFalse(self.v.reply_editor.isHidden())
        self.assertNotEqual(key, self.w._m05_reply_file_key)
