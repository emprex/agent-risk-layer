"""Qt acceptance checks with a synthetic desktop bridge and no database."""
import ast
import base64
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtWidgets as W
    from PySide6.QtCore import Qt
    from desktop import enkyron_ticket_files as files
    from desktop.enkyron import _received_rows, _display_date
except ModuleNotFoundError as error:
    if error.name != "PySide6":
        raise
    raise unittest.SkipTest("Requires Qt") from error


def workspace():
    # Exercise the production methods without starting the full desktop.
    path = Path(__file__).resolve().parents[1] / "desktop/enkyron.py"
    tree = ast.parse(path.read_text(encoding="utf8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "EnkyronWindow")
    methods = {"independent_work_window", "open_dossier_linked_documents",
               "open_new_ticket", "open_mail_attachments"}
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name in {"make_workspace_window", "section_title"}] + [cls]
    env = {name: getattr(W, name) for name in dir(W) if name.startswith("Q")}
    env.update(Qt=Qt, ticket_files=files, _received_rows=_received_rows, _display_date=_display_date)
    exec(compile(tree, str(path), "exec"), env)
    return env["EnkyronWindow"]()


class IndependentDocuments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.owner = w = workspace()
        w.show()
        w.current_id = "first"
        w.current_ticket = dict(id="first", ticket_number="T-01")
        w.ticket_documents_button = W.QPushButton()
        w.new_ticket_dialog = w.new_ticket_company_context = None
        w.create_ticket = Mock()
        w.mail_inbox = SimpleNamespace(current_thread_mailbox="support", current_thread_id="t")
        w.status = W.QLabel()
        w.bridge = Mock()
        self.raw = b"<p>Independent document</p>"
        self.record = dict(id="f", filename="example.html", added_by="test",
                           size=len(self.raw), added_at="2026-01-01", sha256=hashlib.sha256(self.raw).hexdigest())

        def call(action, payload, callback):
            if action == "ticket-files-get":
                callback(dict(data=base64.b64encode(self.raw).decode()), None)
            elif action == "ticket-files-add":
                callback(dict(items=[dict(self.record, added=True)]), None)
            elif action == "ticket-files-list":
                callback(dict(items=[self.record]), None)
            else:
                callback(dict(items=[]), None)
        w.bridge.call.side_effect = call

    def tearDown(self):
        for window in list(getattr(self.owner, "_independent_work_windows", {}).values()):
            window.close()
        self.owner.close()

    def test_documents_preview_and_intake(self):
        w = self.owner
        w.open_dossier_linked_documents("ticket", "first")
        docs = next(iter(w._independent_work_windows.values()))
        listing = docs.findChild(W.QListWidget)
        listing.itemDoubleClicked.emit(listing.item(0))
        preview = list(w._independent_work_windows.values())[-1]
        w.open_new_ticket()
        self.assertEqual(len(w._independent_work_windows), 3)
        self.assertIsNone(self.app.activeModalWidget())
        for window in (docs, preview, w.new_ticket_dialog):
            self.assertIsNone(window.parentWidget())
            self.assertTrue(window.isWindow() and window.isVisible())
            self.assertFalse(window.isModal())
            window.move(70, 80)
            window.resize(900, 680)
            self.assertEqual((window.x(), window.y(), window.width()), (70, 80, 900))
        w.current_id = "second"
        with patch.object(files, "choose", return_value=[self.record]):
            next(b for b in docs.findChildren(W.QPushButton) if b.text()=="Attach files…").click()
            self.assertEqual(w.bridge.call.call_args.kwargs["payload"]["ticket_id"], "first")
        docs.close()
        self.assertTrue(preview.isVisible())
        self.assertEqual(preview.findChild(W.QPlainTextEdit).toPlainText().strip(), "Independent document")
        preview.close()
        w.new_ticket_dialog.close()
        self.assertFalse(w._independent_work_windows)

    def test_mail_preview_is_nonmodal(self):
        w = self.owner
        # Current attachment entry point opens a non-modal picker before inline preview.
        w.bridge.call.side_effect = None
        w.open_mail_attachments("support", "t")
        w.bridge.call.call_args.kwargs["callback"](dict(available=True, items=[
            dict(filename="sample.txt", size=12, state="metadata_only",
                 message_id="a"*36, attachment_id="file-a")]), None)
        dialog = next(iter(w._independent_work_windows.values()))
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.isModal())
        self.assertIsNone(dialog.parent())
        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)
        dialog.resize(850, 420)
        dialog.move(100, 120)
        self.assertTrue(dialog.findChild(W.QLineEdit).isVisible())
        self.assertEqual(dialog.findChild(W.QListWidget).count(), 1)
        self.assertEqual(w.bridge.call.call_count, 1)
        self.assertIsNone(self.app.activeModalWidget())
        self.assertEqual(len(w._independent_work_windows), 1)
