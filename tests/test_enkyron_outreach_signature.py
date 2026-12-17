"""Exercise the real outreach template and desktop editor without a DB or mail service."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMainWindow
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires Qt") from exc

from desktop.enkyron import EnkyronWindow
from desktop.enkyron_mail_workspace import MailSignatures, MailComposer
from desktop.enkyron_outreach_brochure import BROCHURE_FILENAME, brochure_digest


class OutreachSignature(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        script = """
            import {prepareProspectOutreach} from './desktop/enkyron-crm-outreach.mjs';
            const ids = {company_id:'11111111-1111-4111-8111-111111111111',
                         contact_id:'22222222-2222-4222-8222-222222222222'};
            const row = {...ids, company_state:'prospect', contact_state:'active',
                         marketing_permission:'opt_in', email:'test@example.org',
                         company_name:'Example', full_name:'Test Contact'};
            const pool = {query: async () => ({rows:[row]})};
            console.log(JSON.stringify((await prepareProspectOutreach(pool,ids,'test')).draft));
        """
        cls.draft = json.loads(subprocess.check_output(
            ["node", "--input-type=module", "-e", script], cwd=Path(__file__).resolve().parents[1]))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(os.environ, {"XDG_DATA_HOME": directory.name}))
        self.settings = QSettings(directory.name + "/mail.ini", QSettings.Format.IniFormat)
        for module in ("desktop.enkyron", "desktop.enkyron_mail_workspace"):
            self.enterContext(patch(module + ".QSettings", return_value=self.settings)).Status = QSettings.Status
        pdf = Path(directory.name) / BROCHURE_FILENAME
        pdf.write_bytes(b"%PDF-1.4 synthetic test fixture")
        self.settings.setValue("outreach/brochure_path", str(pdf))
        self.settings.setValue("outreach/brochure_sha256", brochure_digest(pdf))

    def open_editor(self, **changes):
        window = EnkyronWindow.__new__(EnkyronWindow)
        QMainWindow.__init__(window)
        window.show_mail_draft_dialog({**self.draft, "_outreach_proposal": True, **changes})
        self.addCleanup(window.crm_draft_dialog.deleteLater)
        self.addCleanup(window.crm_draft_dialog.hide)
        return window

    def test_logo_and_brochure_follow_sender_change_without_duplicates(self):
        profile = MailComposer()
        profile.add_picture(True)
        profile.insertPlainText("Director")
        key = "Mail/Signatures/direction/new/"
        self.settings.setValue(key + "text", profile.toPlainText())
        self.settings.setValue(key + "styles", json.dumps(profile.runs()))
        for box in ("direction", "support"):
            self.settings.setValue(f"Mail/Signatures/{box}/new/auto", True)
        self.settings.setValue("Mail/Signatures/support/new/text", "Support")
        window = self.open_editor()
        body = self.draft["body_text"]
        self.assertTrue(body.endswith("Kind regards,"))
        self.assertIn("I will not follow up.", body)
        editor = window.crm_mail_body
        for manual in (False, True):
            if manual:
                window.crm_signature.insert()
            self.assertEqual(editor.toPlainText(), body + "\n\n" + profile.toPlainText())
            self.assertEqual(sum(run[2] == "png" for run in editor.runs()), 1)
        window.crm_mail_from.setCurrentIndex(1)
        self.assertEqual(editor.toPlainText(), body + "\n\nSupport")
        self.assertFalse(any(run[2] == "png" for run in editor.runs()))
        self.assertEqual(window.crm_mail_to.text(), self.draft["recipient_email"])
        files = window.crm_draft_dialog.m05_files_label.review_files
        self.assertEqual([f["filename"] for f in files], [BROCHURE_FILENAME])

    @patch.object(MailSignatures, "profile", return_value=("Saved", True))
    def test_preserve_saved_recovered_and_other_prefilled_text(self, profile):
        for case in ({"id": "33333333-3333-4333-8333-333333333333"},
                     {"_recovery_files_key": "new-" + "a" * 32},
                     {"_outreach_proposal": False}):
            with self.subTest(case=case):
                window = self.open_editor(body_text="Reviewed text", **case)
                self.assertEqual(window.crm_mail_body.toPlainText(), "Reviewed text")

    @patch.object(MailSignatures, "profile", return_value=("Manual", False))
    def test_automatic_insertion_disabled(self, profile):
        window = self.open_editor()
        self.assertEqual(window.crm_mail_body.toPlainText(), self.draft["body_text"])

    def test_close_cancel_discard_and_attachment_only(self):
        from PySide6.QtWidgets import QMessageBox
        window = self.open_editor(_outreach_proposal=False, body_text="", subject="",
                                  recipient_email="", recipient_contact_id=None)
        dialog = window.crm_draft_dialog
        buttons = QMessageBox.StandardButton
        with patch.object(QMessageBox, "question", return_value=buttons.Cancel) as ask:
            self.assertTrue(window.confirm_mail_draft_close())
            ask.assert_not_called()
            dialog.m05_files_label.review_files = [dict(filename="example.pdf")]
            dialog.reject()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(ask.call_args.args[-1], buttons.Cancel)
            ask.return_value = buttons.Discard
            dialog.reject()
            self.assertFalse(dialog.isVisible())

    def test_close_waits_for_save_and_keeps_late_edits(self):
        from unittest.mock import Mock
        from PySide6.QtWidgets import QMessageBox
        window = self.open_editor()
        dialog = window.crm_draft_dialog
        window.bridge = Mock()
        window.crm_tabs = Mock()
        window.crm_mail_folders = Mock()
        window.crm_draft_search = Mock()
        window.mail_inbox = Mock()
        window.load_mail_drafts = Mock()
        window.request_mail_send = Mock()
        saved = dict(id="33333333-3333-4333-8333-333333333333", revision=1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save), \
                patch.object(QMessageBox, "warning"), patch.object(QMessageBox, "information"):
            dialog.close()
            self.assertTrue(dialog.isVisible())
            self.assertFalse(window.crm_mail_send.isEnabled())
            self.assertEqual(window.bridge.call.call_args.args[0], "crm-mail-create")
            dialog.reject()
            window.bridge.call.assert_called_once()
            window.bridge.call.call_args.kwargs["callback"](None, "offline")
            self.assertTrue(dialog.isVisible())
            self.assertTrue(window.crm_mail_save.isEnabled())
            dialog.reject()
            window.crm_mail_subject.setText("Revised subject")
            window.bridge.call.call_args.kwargs["callback"](saved, None)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(window.crm_mail_subject.text(), "Revised subject")
            dialog.reject()
            self.assertEqual(window.bridge.call.call_args.args[0], "crm-mail-update")
            self.assertEqual(window.bridge.call.call_args.kwargs["payload"]["subject"], "Revised subject")
            window.bridge.call.call_args.kwargs["callback"]({**saved, "revision": 2}, None)
            self.assertFalse(dialog.isVisible())
            window.request_mail_send.assert_not_called()
