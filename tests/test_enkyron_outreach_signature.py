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

    def test_autosave_text_only_with_signature_then_update_during_save(self):
        from unittest.mock import Mock
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        self.settings.setValue("Mail/Signatures/direction/new/text", "Test signature")
        self.settings.setValue("Mail/Signatures/direction/new/auto", True)
        window = self.open_editor(_outreach_proposal=False, body_text="", subject="",
                                  recipient_email="", recipient_contact_id=None)
        window.bridge = Mock()
        dialog = window.crm_draft_dialog
        self.assertEqual(dialog.autosave.interval(), 5000)
        self.assertFalse(dialog.autosave.isActive())
        self.assertTrue(window.crm_signature.signature_only())
        window._autosave_mail_draft(dialog)
        window.bridge.call.assert_not_called()
        dialog.autosave.setInterval(25)
        window.crm_mail_body.insertPlainText("Example")
        self.assertTrue(dialog.autosave.isActive())
        QTest.qWait(100)
        window.bridge.call.assert_called_once()
        call = window.bridge.call.call_args
        self.assertEqual(call.args[0], "crm-mail-create")
        payload = call.kwargs["payload"]
        self.assertEqual(payload["subject"], "")
        self.assertEqual(payload["recipient_email"], "")
        self.assertIn("Example", payload["body_text"])
        self.assertEqual(payload["body_text"].count("Test signature"), 1)
        saved = dict(id="33333333-3333-4333-8333-333333333333", revision=1)
        window.crm_mail_subject.setText("New subject")
        with patch.object(QMessageBox, "information") as info:
            call.kwargs["callback"](saved, None)
            info.assert_not_called()
        QTest.qWait(100)
        update = window.bridge.call.call_args
        self.assertEqual(update.args[0], "crm-mail-update")
        self.assertEqual(update.kwargs["payload"]["expected_revision"], 1)
        self.assertEqual(update.kwargs["payload"]["id"], saved["id"])
        update.kwargs["callback"]({**saved, "revision": 2}, None)
        self.assertIn("Saved to Drafts", dialog.save_status.text())
        self.assertTrue(dialog.isVisible())
        with patch.object(QMessageBox, "question") as ask:
            dialog.close()
            ask.assert_not_called()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(window.bridge.call.call_count, 2)

    def test_autosave_failure_and_explicit_review_of_saved_revision(self):
        from unittest.mock import Mock
        from PySide6.QtWidgets import QMessageBox
        window = self.open_editor()
        window.bridge = Mock()
        window._m03_review_professional_mail = Mock()
        window.submit_mail_send = Mock()
        window.mail_provider_ready = True
        dialog = window.crm_draft_dialog
        window.crm_mail_cc.setText("unfinished@")
        with patch.object(QMessageBox, "warning") as warn:
            window._autosave_mail_draft(dialog)
            window.bridge.call.assert_not_called()
            window.crm_mail_cc.setText("copy@example.org")
            window._autosave_mail_draft(dialog)
            window.bridge.call.call_args.kwargs["callback"](None, "offline")
            warn.assert_not_called()
        self.assertIn("Not saved", dialog.save_status.text())
        self.assertTrue(window.crm_mail_save.isEnabled())
        self.assertTrue(dialog.isVisible())
        window._autosave_mail_draft(dialog)
        saved = dict(id="33333333-3333-4333-8333-333333333333", revision=1)
        window.bridge.call.call_args.kwargs["callback"](saved, None)
        self.assertEqual(dialog.m05_files_key, saved["id"])
        self.assertEqual(dialog.m05_files_label.review_files[0]["filename"], BROCHURE_FILENAME)
        window._m03_review_professional_mail.assert_not_called()
        window.request_mail_send()
        window._m03_review_professional_mail.assert_called_once_with(saved["id"], 1)
        window.submit_mail_send.assert_not_called()
        self.assertEqual(window.bridge.call.call_count, 2)

    def test_autosave_existing_draft_logo_reopens_once_and_discard_stops_timer(self):
        from unittest.mock import Mock
        from PySide6.QtWidgets import QMessageBox
        draft_id = "33333333-3333-4333-8333-333333333333"
        window = self.open_editor(_outreach_proposal=False, id=draft_id, revision=4)
        dialog = window.crm_draft_dialog
        window.bridge = Mock()
        self.assertFalse(dialog.autosave.isActive())
        window.crm_mail_body.add_picture(True)
        window._autosave_mail_draft(dialog)
        call = window.bridge.call.call_args
        self.assertEqual(call.args[0], "crm-mail-update")
        self.assertEqual(call.kwargs["payload"]["expected_revision"], 4)
        call.kwargs["callback"](dict(id=draft_id, revision=5), None)
        window.crm_mail_subject.setText("Discard this edit")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            dialog.reject()
        self.assertFalse(dialog.autosave.isActive())
        window.bridge.call.assert_called_once()
        reopened = self.open_editor(_outreach_proposal=False, id=draft_id, revision=5,
                                    body_text=call.kwargs["payload"]["body_text"])
        self.assertEqual(sum(run[2] == "png" for run in reopened.crm_mail_body.runs()), 1)
        self.assertFalse(reopened.crm_draft_dialog.autosave.isActive())

    def test_schedule_london_boundaries(self):
        from datetime import datetime, timezone
        utc = EnkyronWindow.schedule_utc
        now = datetime(2027, 3, 20, tzinfo=timezone.utc)
        self.assertEqual(utc(datetime(2027, 3, 21, 9), now), "2027-03-21T09:00:00.000Z")
        self.assertEqual(utc(datetime(2027, 3, 29, 9), now), "2027-03-29T08:00:00.000Z")
        for date in [datetime(2027, 3, 28, 1, 30), datetime(2027, 10, 31, 1, 30)]:
            with self.assertRaisesRegex(ValueError, "clock change"):
                utc(date, now)
        for date in [datetime(2027, 3, 19), datetime(2027, 4, 21)]:
            with self.assertRaisesRegex(ValueError, "30 days"):
                utc(date, now)

    def test_schedule_requires_review_and_preserves_exact_time(self):
        from unittest.mock import Mock
        from PySide6.QtWidgets import QDialog, QPushButton
        window = self.open_editor()
        window.bridge = Mock()
        window.mail_provider_ready = True
        dialog = window.crm_draft_dialog
        button = dialog.findChild(QPushButton, "enkyronMailSchedule")
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            button.click()
            window.bridge.call.assert_not_called()
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            button.click()
        call = window.bridge.call.call_args
        self.assertEqual(call.args[0], "crm-mail-create")
        saved = dict(id="33333333-3333-4333-8333-333333333333", revision=1)
        call.kwargs["callback"](saved, None)
        review = window.bridge.call.call_args
        self.assertEqual(review.args[0], "mail-professional-review")
        stamp = review.kwargs["payload"]["scheduled_at"]
        self.assertIn("09:00", window.schedule_label(stamp))
        data = dict(draft_id=saved["id"], revision=1, confirmation_sha256="a"*64,
                    payload={"from":"sender@example.org", "to":["test@example.org"], "cc":[], "bcc":[],
                             "text":"Example", "subject":"Example", "scheduled_at":stamp,
                             "scheduled_files":[{"filename":"example.pdf"}]})
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            review.kwargs["callback"](data, None)
        self.assertEqual(window.bridge.call.call_count, 2)
        self.assertTrue(window.crm_mail_send.isEnabled())
        window.request_mail_send(scheduled_at=stamp)
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            window.bridge.call.call_args.kwargs["callback"](data, None)
        final = window.bridge.call.call_args
        self.assertEqual(final.args[0], "mail-send-draft")
        self.assertEqual(final.kwargs["payload"]["scheduled_at"], stamp)
        self.assertEqual(final.kwargs["payload"]["confirmation_sha256"], "a"*64)

    def test_scheduled_folder_requires_explicit_confirmation(self):
        from unittest.mock import Mock
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QTableWidget, QMessageBox, QPushButton
        from desktop.enkyron import GuardedCompanyWindow
        from desktop.enkyron_mail_workspace import MailInboxView
        window = EnkyronWindow.__new__(EnkyronWindow)
        QMainWindow.__init__(window)
        self.addCleanup(window.deleteLater)
        view = window.mail_inbox = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes(dict(mailboxes=[dict(key=k,address=k+'@example.org') for k in ('direction','support')]))
        window.bridge = Mock()
        view.scheduledRequested.connect(window.open_scheduled_mail)
        row = dict(draft_id="33333333-3333-4333-8333-333333333333", mailbox="direction",
                   subject="Example", recipient="test@example.org", can_manage=True,
                   scheduled_at="2030-06-01T09:00:00.000Z")
        def show(dialog):
            dialog.show()
            self.app.processEvents()
            initial = window.bridge.call.call_args
            self.assertEqual(initial.args[0], "mail-scheduled")
            self.assertEqual(initial.kwargs["payload"]["action"], "list")
            initial.kwargs["callback"](dict(items=[row], after=None), None)
            table = dialog.findChild(QTableWidget)
            self.assertIn("10:00 BST", table.item(0, 0).text())
            table.selectRow(0)
            buttons = {b.text():b for b in dialog.findChildren(QPushButton)}
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
                buttons["Cancel delivery…"].click()
            window.bridge.call.assert_called_once()
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                buttons["Cancel delivery…"].click()
            command = window.bridge.call.call_args.kwargs
            self.assertEqual(command["payload"]["expected_at"], row["scheduled_at"])
            self.assertEqual(command["payload"]["action"], "cancel")
            self.assertFalse(buttons["Reschedule…"].isEnabled())
            command["callback"](dict(verified=True), None)
            self.assertEqual(window.bridge.call.call_args.kwargs["payload"]["action"], "list")
            return 0
        tree = view.folder_tree
        entry = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                     if tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == "scheduled")
        with patch.object(GuardedCompanyWindow, "exec", show):
            view.select_local_folder(entry, 0)
        self.assertEqual(window.bridge.call.call_count, 3)
        self.assertEqual(view.selected_folder, "inbox")
        self.assertNotIn("scheduled", [r["key"] for r in view.local_folders])
