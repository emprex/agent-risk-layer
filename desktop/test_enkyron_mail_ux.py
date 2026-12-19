"""Offline Qt UX checks for Mail sorting, unread counts and safe drag/drop."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QListWidgetItem
from desktop.enkyron_mail_workspace import MailInboxView, MailThreadList, MailFolderTree, _mail_item_ref

THREAD = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class MailUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = MailInboxView()
        self.view.set_owner_mailboxes({"mailboxes": [
            {"key": "support", "address": "support@agentrisklayer.com"},
            {"key": "direction", "address": "owner@agentrisklayer.com"},
        ]})
        self.view.set_local_mode()

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_attachment_drop_zone_accepts_local_batch_only(self):
        from PySide6.QtCore import QMimeData, QUrl
        from desktop.enkyron_mail_workspace import AttachmentDropZone
        batches = []
        zone = AttachmentDropZone(batches.append)
        try:
            def drop(urls):
                mime = QMimeData()
                mime.setUrls(urls)
                event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
                zone.dropEvent(event)
                return event.isAccepted()
            local = [QUrl.fromLocalFile("/tmp/first.txt"), QUrl.fromLocalFile("/tmp/second.txt")]
            self.assertTrue(drop(local))
            self.assertEqual(batches, [["/tmp/first.txt", "/tmp/second.txt"]])
            self.assertFalse(drop(local + [QUrl("https://example.invalid/file.txt")]))
            self.assertFalse(drop([]))
            zone.setEnabled(False)
            self.assertFalse(drop(local))
            zone.setEnabled(True)
            zone.setAcceptDrops(False)
            self.assertFalse(drop(local))
            self.assertEqual(len(batches), 1)
        finally:
            zone.deleteLater()

    def test_folder_counts_reuse_live_db_metadata(self):
        self.view.set_local_folders([
            {"key":"inbox","name":"Inbox","system":True,"unread_count":2},
            {"key":"sent","name":"Sent","system":True,"unread_count":0},
            {"key":"user_mission","name":"Mission inquiries","system":False,"unread_count":1},
        ])
        labels={self.view.folder_tree.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole):
                self.view.folder_tree.topLevelItem(i).text(0)
                for i in range(self.view.folder_tree.topLevelItemCount())}
        self.assertEqual(labels["inbox"],"Inbox  (2)")
        self.assertEqual(labels["sent"],"Sent")
        self.assertEqual(labels["user_mission"],"Mission inquiries  (1)")
        self.view.set_local_folders([
            {"key":"inbox","name":"Inbox","system":True,"unread_count":0}])
        self.assertEqual(self.view.folder_tree.topLevelItem(0).text(0),"Inbox")

    def test_sort_control_is_available_and_emits_bounded_selection(self):
        selections=[]
        self.view.localSortRequested.connect(selections.append)
        self.assertEqual(self.view.mail_sort.currentData(),"newest")
        self.view.mail_sort.setCurrentIndex(1)
        self.assertEqual(selections,["oldest"])

    def test_qvariant_identity_normalization_retains_validation(self):
        self.assertEqual(_mail_item_ref(['support', THREAD]), ('support', THREAD))
        self.assertEqual(_mail_item_ref(('support', THREAD)), ('support', THREAD))
        for value in (None, 'support', ['support'], ['support', 123], ['support', THREAD, 'extra']):
            self.assertEqual(_mail_item_ref(value), value)
        for ref, source in ((['other', THREAD], 'inbox'), (['support', 'bad-id'], 'inbox'),
                            (['support', THREAD], 'sent'), (['support', THREAD], 'drafts'),
                            (['support', THREAD], 'hidden')):
            item = QListWidgetItem('Synthetic invalid drag')
            item.setData(Qt.ItemDataRole.UserRole, ref)
            item.setData(Qt.ItemDataRole.UserRole + 1, source)
            self.assertFalse(self.view.thread_list.mimeData([item]).hasFormat(
                'application/x-enkyron-local-mail-thread'))

    def test_drag_inbox_thread_to_user_folder_uses_existing_move_signal(self):
        self.view.set_local_folders([
            {"key":"inbox","name":"Inbox","system":True,"unread_count":1},
            {"key":"user_mission","name":"Mission inquiries","system":False,"unread_count":0},
        ])
        self.assertTrue(self.view.show_threads("all",[{
            "mailbox":"support","id":THREAD,"subject":"Invitation",
            "folder_key":"inbox","unread":True,
            "last_message_at":"2026-11-17T07:41:00Z"}]))
        # QVariant may return a tuple or list; identity, not visual row number,
        # selects the exact conversation. Headers remain non-draggable.
        rows=[self.view.thread_list.item(i) for i in range(self.view.thread_list.count())]
        messages=[item for item in rows if _mail_item_ref(item.data(Qt.ItemDataRole.UserRole))==("support",THREAD)]
        self.assertEqual(len(messages),1)
        item=messages[0]
        for other in rows:
            if other is not item:
                self.assertFalse(self.view.thread_list.mimeData([other]).hasFormat(
                    "application/x-enkyron-local-mail-thread"))
        preview=self.view.thread_list.compact_drag_preview(item)
        self.assertEqual((preview.width(),preview.height()),(206,46))
        mime=self.view.thread_list.mimeData([item])
        self.assertTrue(mime.hasFormat("application/x-enkyron-local-mail-thread"))
        folder=self.view.folder_tree.topLevelItem(1)
        self.view.resize(900,600)
        self.view.show()
        self.app.processEvents()
        rect=self.view.folder_tree.visualItemRect(folder)
        self.assertGreater(rect.width(),0)
        self.assertGreaterEqual(rect.height(),30)
        at=rect.center()
        self.assertEqual(self.view.folder_tree._drop_target(mime,at),("support",THREAD,"user_mission"))
        self.view.folder_tree._highlight_folder(folder)
        self.assertIs(self.view.folder_tree._hover_folder,folder)
        self.view.folder_tree._highlight_folder(None)
        self.assertIsNone(self.view.folder_tree._hover_folder)
        dropped=[]
        self.view.localMoveRequested.connect(lambda *args: dropped.append(args))
        event=QDropEvent(QPointF(at),Qt.DropAction.MoveAction,mime,
                         Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
        self.view.folder_tree.dropEvent(event)
        self.assertEqual(dropped,[("support",THREAD,"user_mission")])
        self.assertEqual(self.view.folder_tree._drop_target(mime,
            self.view.folder_tree.visualItemRect(self.view.folder_tree.topLevelItem(0)).center()),None)
        remaining=[_mail_item_ref(self.view.thread_list.item(i).data(Qt.ItemDataRole.UserRole))
                   for i in range(self.view.thread_list.count())]
        self.assertEqual(remaining.count(("support",THREAD)),1)
        self.assertEqual(self.view.thread_list.count(),len(rows))

    def test_loaded_inbox_never_claims_empty(self):
        self.assertTrue(self.view.show_threads("all", [{
            "mailbox": "support", "id": THREAD,
            "subject": "Security discussion", "folder_key": "inbox"
        }]))
        messages=[self.view.thread_list.item(i) for i in range(self.view.thread_list.count())
                  if _mail_item_ref(self.view.thread_list.item(i).data(Qt.ItemDataRole.UserRole)) == ('support', THREAD)]
        self.assertEqual(len(messages), 1)
        self.assertEqual(self.view.reader_empty_text.text(),"Select a conversation to read it")
        self.view.search.setText("no-match-xyz")
        self.assertIn("No matching", self.view.reader_empty_text.text())
        self.view.search.clear()
        self.assertEqual(self.view.reader_empty_text.text(),"Select a conversation to read it")

    def test_non_mail_items_cannot_be_dragged(self):
        self.view.show_local_records("sent",[],False)
        self.assertIsInstance(self.view.thread_list,MailThreadList)
        self.assertIsInstance(self.view.folder_tree,MailFolderTree)


class AttachmentRecoveryTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pathlib import Path
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env = patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.key = "new-" + "a" * 32
        self.saved = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    def test_multiple_files_survive_reopen_and_binding(self):
        from desktop.enkyron_mail_outgoing import add_outgoing, bind_outgoing, verified_outgoing
        paths = [self.root / "first.txt", self.root / "second.txt"]
        for index, path in enumerate(paths):
            path.write_bytes(("synthetic-" + str(index)).encode())
        records = add_outgoing(self.key, paths)
        expected = [path.read_bytes() for path in paths]
        for path in paths:
            path.unlink()
        self.assertEqual(verified_outgoing(self.key)[0], records)
        self.assertEqual(bind_outgoing(self.key, self.saved), self.saved)
        manifest, files = verified_outgoing(self.saved)
        self.assertEqual(manifest, records)
        self.assertEqual([item[2] for item in files], expected)

    def test_missing_manifest_is_not_empty_draft(self):
        from desktop.enkyron_mail_outgoing import list_outgoing, add_outgoing, _m05_outgoing_folder
        self.assertEqual(list_outgoing(self.key), [])
        source = self.root / "first.txt"
        source.write_text("synthetic")
        add_outgoing(self.key, [source])
        (_m05_outgoing_folder(self.key) / "manifest.json").unlink()
        with self.assertRaises(ValueError):
            list_outgoing(self.key)
        with self.assertRaises(ValueError):
            add_outgoing(self.key, [source])

    def test_invalid_batch_does_not_replace_existing_files(self):
        from desktop.enkyron_mail_outgoing import add_outgoing, verified_outgoing
        source = self.root / "first.txt"
        source.write_text("synthetic")
        records = add_outgoing(self.key, [source])
        invalid = self.root / "invalid.exe"
        invalid.write_bytes(b"synthetic")
        with self.assertRaises(ValueError):
            add_outgoing(self.key, [source, invalid])
        self.assertEqual(verified_outgoing(self.key)[0], records)

    def test_reply_snapshot_roundtrip_with_recipients_and_files(self):
        from types import SimpleNamespace
        from desktop.enkyron_reply_recovery import ReplyRecovery
        from desktop.enkyron_mail_outgoing import add_outgoing, list_outgoing
        from PySide6.QtWidgets import QLabel
        app = QApplication.instance() or QApplication([])
        source = self.root / "reply.txt"
        source.write_text("synthetic attachment")
        records = add_outgoing(self.key, [source])
        snapshot = self.root / "recovery" / "reply.json"

        def make_view():
            view = MailInboxView()
            view.m05_reply_file_label = QLabel(view)
            view.m05_reply_file_label.review_files = []
            window = SimpleNamespace(mail_inbox=view, _m05_reply_file_key=self.key)
            def show(key, label):
                label.review_files = list_outgoing(key)
            window._m05_outgoing_show = show
            recovery = ReplyRecovery(window)
            recovery.threaded = True
            recovery.sender = "From: synthetic"
            recovery.path = snapshot
            view.reply_send.setEnabled(True)
            return view, recovery

        first, writer = make_view()
        second = None
        try:
            original = "  Synthetic reply\\nSecond line  "
            first.reply_body.setPlainText(original)
            first.reply_cc.setText("cc@example.invalid")
            first.reply_bcc.setText("bcc@example.invalid")
            first.m05_reply_file_label.review_files = records
            self.assertTrue(writer.save())
            writer.stop()
            source.unlink()
            import json
            second, reader = make_view()
            reader.restore(json.loads(snapshot.read_text()))
            self.assertEqual(second.reply_body.toPlainText(), original)
            self.assertEqual(second.reply_cc.text(), "cc@example.invalid")
            self.assertEqual(second.reply_bcc.text(), "bcc@example.invalid")
            self.assertEqual(second.m05_reply_file_label.review_files, records)
            reader.stop()
        finally:
            for view in (first, second):
                if view is not None:
                    view.close()
                    view.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_reply_snapshot_survives_abrupt_process_exit(self):
        import subprocess
        import sys
        import json
        from desktop.enkyron_mail_outgoing import verified_outgoing
        source = self.root / "crash-reply.txt"
        source.write_bytes(b"synthetic attachment")
        snapshot = self.root / "reply.json"
        script = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication, QLabel
from desktop.enkyron_mail_workspace import MailInboxView
from desktop.enkyron_reply_recovery import ReplyRecovery
from desktop.enkyron_mail_outgoing import add_outgoing
app = QApplication([])
view = MailInboxView()
view.m05_reply_file_label = QLabel(view)
view.m05_reply_file_label.review_files = add_outgoing(sys.argv[1], [sys.argv[2]])
window = SimpleNamespace(mail_inbox=view, _m05_reply_file_key=sys.argv[1])
recovery = ReplyRecovery(window)
recovery.threaded = True
recovery.sender = "From: synthetic"
recovery.path = Path(sys.argv[3])
view.reply_send.setEnabled(True)
view.reply_body.setPlainText("Synthetic crash reply")
view.reply_cc.setText("cc@example.invalid")
view.reply_bcc.setText("bcc@example.invalid")
if not recovery.save():
    sys.exit(2)
os._exit(73)
"""
        result = subprocess.run([sys.executable, "-c", script, self.key,
                                 str(source), str(snapshot)], timeout=45, check=False)
        self.assertEqual(result.returncode, 73)
        source.unlink()
        data = json.loads(snapshot.read_text())
        self.assertEqual(data["text"], "Synthetic crash reply")
        self.assertEqual(data["cc"], "cc@example.invalid")
        self.assertEqual(data["bcc"], "bcc@example.invalid")
        records, files = verified_outgoing(data["key"])
        self.assertEqual(records, data["files"])
        self.assertEqual(files[0][2], b"synthetic attachment")

    def test_staged_files_survive_abrupt_process_exit(self):
        import subprocess
        import sys
        from desktop.enkyron_mail_outgoing import verified_outgoing
        source = self.root / "crash.txt"
        source.write_bytes(b"synthetic crash recovery")
        script = (
            "import os, sys; "
            "from desktop.enkyron_mail_outgoing import add_outgoing; "
            "add_outgoing(sys.argv[1], [sys.argv[2]]); "
            "os._exit(73)"
        )
        result = subprocess.run([sys.executable, "-c", script, self.key, str(source)],
                                timeout=30, check=False)
        self.assertEqual(result.returncode, 73)
        source.unlink()
        records, files = verified_outgoing(self.key)
        self.assertEqual(len(records), 1)
        self.assertEqual(files[0][2], b"synthetic crash recovery")

    def test_corrupted_blob_is_rejected(self):
        from desktop.enkyron_mail_outgoing import add_outgoing, verified_outgoing, _m05_outgoing_folder
        source = self.root / "first.txt"
        source.write_bytes(b"original")
        record = add_outgoing(self.key, [source])[0]
        (_m05_outgoing_folder(self.key) / (record["id"] + ".blob")).write_bytes(b"modified")
        with self.assertRaises(ValueError):
            verified_outgoing(self.key)


if __name__ == "__main__":
    unittest.main()

# Include L05 tests in the existing mail CI suite.
from desktop.test_enkyron_mail_templates import TemplateTests, AdvancedSendTests
