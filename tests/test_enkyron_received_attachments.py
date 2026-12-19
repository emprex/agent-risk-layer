"""Received files in a synthetic workspace, without transport or external viewers."""
import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImageReader, QPdfWriter, QPainter
    from PySide6.QtWidgets import QApplication, QDialog, QListWidget, QPushButton, QMainWindow
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow
from desktop.enkyron_mail_workspace import MailInboxView


class Shell(QMainWindow):
    open_mail_attachments = EnkyronWindow.open_mail_attachments
    open_mail_attachment_inline = EnkyronWindow.open_mail_attachment_inline
    save_mail_attachment_as = EnkyronWindow.save_mail_attachment_as
    save_mail_text_attachment_as = EnkyronWindow.save_mail_text_attachment_as
    save_mail_binary_attachment_as = EnkyronWindow.save_mail_binary_attachment_as


class ReceivedFiles(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.w = Shell()
        self.v = self.w.mail_inbox = MailInboxView()
        self.v.current_thread_mailbox = "support"
        self.v.current_thread_id = "thread"
        self.v.body.setPlainText("Original message")
        self.v._attachment_snapshot = []
        self.dialog = QDialog()
        self.w.independent_work_window = Mock(return_value=self.dialog)
        self.w.bridge = Mock()
        self.item = dict(message_id="a"*36, attachment_id="first", filename="notes.txt",
                         size="4", state="metadata_only")
        self.rows = [self.item, dict(self.item, attachment_id="second")]
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.v.close)
        self.addCleanup(self.w.close)

    def callback(self):
        return self.w.bridge.call.call_args.kwargs["callback"]

    def menu(self):
        self.w.open_mail_attachments("support", "thread")
        self.options()
        return self.dialog.findChild(QListWidget)

    def options(self):
        self.callback()(dict(available=True, items=self.rows), None)

    def button(self, name):
        return next(b for b in self.dialog.findChildren(QPushButton) if b.text() == name)

    def result(self, **values):
        response = dict(available=True, mailbox="support", thread_id="thread",
                        attachment_id="second", size=4, text="demo")
        self.callback()(dict(response, **values), None)

    def test_exact_duplicate_and_back(self):
        self.menu().setCurrentRow(1)
        self.button("Preview").click()
        self.options()
        self.assertEqual(self.w.bridge.call.call_args.kwargs["payload"]["attachment_id"], "second")
        self.result()
        self.assertEqual(self.v.body.toPlainText(), "demo")
        self.v.attachment_back_button.click()
        self.assertEqual(self.v.body.toPlainText(), "Original message")

    def test_ignore_late_preview(self):
        self.menu().setCurrentRow(1)
        self.button("Preview").click()
        self.options()
        self.v.attachment_back_button.click()
        self.result()
        self.assertEqual(self.v.body.toPlainText(), "Original message")

    def test_wrong_thread_and_unsupported(self):
        self.rows.extend([dict(self.item, filename="run.exe"), dict(self.item, size=1048577)])
        listing = self.menu()
        for row in (2, 3):
            listing.setCurrentRow(row)
            self.assertFalse(self.button("Preview").isEnabled())
            self.assertFalse(self.button("Save as…").isEnabled())
            self.assertTrue(self.button("Retrieve to quarantine").isEnabled())
        listing.setCurrentRow(1)
        self.button("Preview").click()
        self.options()
        self.result(thread_id="other")
        self.assertNotIn("demo", self.v.body.toPlainText())

    def test_explicit_save(self):
        self.menu().setCurrentRow(1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"saved.txt"
            with patch("desktop.enkyron.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                self.button("Save as…").click()
            self.options()
            self.assertEqual(self.w.bridge.call.call_args.kwargs["payload"]["attachment_id"], "second")
            self.result()
            self.assertEqual(path.read_bytes(), b"demo")

    def test_pdf_pages_or_no_plugin(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        writer = QPdfWriter(buf)
        painter = QPainter(writer)
        painter.drawText(40, 60, "First")
        writer.newPage()
        painter.drawText(40, 60, "Second")
        painter.end()
        del writer
        raw = bytes(buf.data())
        self.rows = [dict(self.item, filename="file.pdf", size=len(raw))]
        self.menu()
        self.button("Preview").click()
        self.options()
        with patch("desktop.enkyron.QDesktopServices.openUrl") as system:
            self.result(attachment_id="first", size=len(raw),
                        content_base64=base64.b64encode(raw).decode())
            system.assert_not_called()
        if b"pdf" in [bytes(fmt) for fmt in QImageReader.supportedImageFormats()]:
            self.assertEqual(self.v.pdf_page.text(), "Page 1 of 2")
            self.v.pdf_next.click()
            self.assertEqual(self.v.pdf_page.text(), "Page 2 of 2")
            self.assertFalse(self.v.pdf_next.isEnabled())
            self.v.pdf_previous.click()
            self.assertFalse(self.v.pdf_previous.isEnabled())
        else:
            self.assertIn("Save as", self.v.body.toPlainText())
        self.v.attachment_back_button.click()
        self.assertIsNone(self.v._pdf_data)
        self.assertTrue(self.v.pdf_tools.isHidden())
        self.assertEqual(self.v.body.toPlainText(), "Original message")
