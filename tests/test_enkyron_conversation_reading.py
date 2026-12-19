"""Local-only tests of history folding and verified attachment groups."""
import base64
import copy
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication, QDialog, QListWidget, QCheckBox
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow, _remember_attachment, _received_rows
from desktop.enkyron_mail_workspace import MailInboxView, MailSignatures, format_mail_message_cards


class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_citations_and_spacing(self):
        for heading in ("On Tue, 12 Jan 2027, Example <demo@example.org> wrote:",
                        "---- On 12 Jan 2027 Example wrote ----",
                        "Le 12 janvier 2027, Exemple a écrit :",
                        "-----Original Message-----\nFrom: Demo"):
            items = [dict(text="Reply\n\n\n\nNewest\n" + heading + "\nOld signature")]
            before = copy.deepcopy(items)
            result = format_mail_message_cards(items, expanded_quotes=set())
            self.assertIn("Reply<br><br>Newest", result)
            self.assertIn("Show quoted message", result)
            self.assertNotIn("Old signature", result)
            self.assertIn("Old signature", format_mail_message_cards(items, expanded_quotes={0}))
            self.assertEqual(before, items)

    def test_toggle_one_message_in_place(self):
        view = MailInboxView()
        self.addCleanup(view.close)
        view.current_thread_mailbox = "direction"
        view.current_thread_id = "thread"
        view.connection_state = "connected"
        items = [dict(text="Hi\nOn 2 Jan 2027 Demo wrote:\nPrevious"),
                 dict(html_inert="<div>Hello<br><br><br><br>World</div>"
                      "<div>On 3 Jan 2027 Demo wrote:</div><blockquote>Quoted</blockquote>")]
        self.assertTrue(view.show_messages("direction", "thread", items))
        self.assertNotIn("Quoted", view.body.toPlainText())
        view.body.anchorClicked.emit(QUrl("enkyron-history:1"))
        self.assertIn("Quoted", view.body.toPlainText())
        self.assertNotIn("Previous", view.body.toPlainText())
        self.assertFalse(view.body.allow_remote_images)
        view.body.anchorClicked.emit(QUrl("enkyron-history:1"))
        self.assertNotIn("Quoted", view.body.toPlainText())

    def test_preserve_code_and_standalone_quotes(self):
        for html in ("<pre>Test<br><br><br>On 1 Jan 2027 Demo wrote:<br>Keep</pre>",
                     "<blockquote>Keep</blockquote>", "On 1 Jan 2027 Demo wrote:<br>Keep",
                     "Reply<br>On this subject we wrote:<br>Keep"):
            out = format_mail_message_cards([dict(html_inert=html)], expanded_quotes=set())
            self.assertIn("Keep", out)
            self.assertNotIn("enkyron-history:", out)

    def test_metadata_alone_does_not_merge(self):
        w = QDialog()
        rec = dict(filename="image-0.png", size=4, state="metadata_only", message_id="m")
        rows = [dict(rec, attachment_id=i) for i in ("a", "b")]
        def groups():
            return list(_received_rows(w, "direction", "t", rows))
        with patch.object(MailSignatures, "styles", return_value=[
                [0, 1, "png", base64.b64encode(b"logo").decode()]]):
            self.assertEqual(len(groups()), 2)
            self.assertIn("Possible", groups()[0][0][1])
            _remember_attachment(w, "direction", "t", rows[0], b"logo")
            _remember_attachment(w, "direction", "t", rows[1], b"diff")
            self.assertEqual(len(groups()), 2)
            self.assertEqual(groups()[0][0][1], "Signature image match")
            _remember_attachment(w, "direction", "t", rows[1], b"logo")
            self.assertEqual(len(groups()), 1)
            self.assertEqual(len(list(_received_rows(w, "support", "t", rows))), 2)

    def test_verified_copies_are_reversible(self):
        w = QDialog()
        w.mail_inbox = Mock(current_thread_mailbox="direction", current_thread_id="t")
        w.bridge = Mock()
        dialog = QDialog()
        self.addCleanup(dialog.close)
        w.independent_work_window = Mock(return_value=dialog)
        EnkyronWindow.open_mail_attachments(w, "direction", "t")
        rec = dict(filename="notes.txt", size=12, digest="a"*64,
                   state="quarantined_unscanned", message_id="m"*36)
        w.bridge.call.call_args.kwargs["callback"](dict(available=True,
            items=[dict(rec, attachment_id=i) for i in ("a", "b")]), None)
        listing = dialog.findChild(QListWidget)
        self.assertTrue(listing.item(1).isHidden())
        toggle = dialog.findChild(QCheckBox)
        toggle.click()
        self.assertFalse(listing.item(1).isHidden())
        listing.setCurrentRow(1)
        toggle.click()
        self.assertEqual(listing.currentRow(), 0)
        self.assertEqual(w.bridge.call.call_count, 1)
