import os
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QInputDialog
    from desktop.enkyron_mail_workspace import MailInboxView
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    raise unittest.SkipTest("Requires Qt") from exc


class ArchivedReader(unittest.TestCase):
    def test_full_message_selection(self):
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.connection_state = 'connected'
        view.local_mode = True
        view._mailboxes = {'support': 'Support'}
        view.current_thread_mailbox = 'support'
        view.current_thread_id = thread = '00000000-0000-0000-0000-000000000001'
        seen = []
        view.fullTextRequested.connect(lambda *args: seen.append(args))
        msg = dict(id=thread[:-1]+'2', html_inert='<p>Preview</p>',
                   html_preview_truncated=True, preview_truncated=False,
                   archive_state='body_captured')
        other = dict(msg, id=thread[:-1]+'3')
        view.show_messages('support', thread, [msg])
        self.assertFalse(view.full_text_button.isHidden())
        view.full_text_button.click()
        self.assertEqual(seen, [('support', thread, msg['id'])])
        view.show_messages('support', thread, [msg, other])
        with patch.object(QInputDialog, 'getItem', side_effect=lambda *a: (a[3][1], True)):
            view.full_text_button.click()
        self.assertEqual(seen[-1][-1], other['id'])
        view.show_messages('support', thread, [dict(msg, html_preview_truncated=False)])
        self.assertTrue(view.full_text_button.isHidden())

    def test_inline_reader_and_spam_action(self):
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes':[dict(key=k, address=k+'@example.org') for k in ('support','direction')]})
        view.set_local_mode()
        view.show()
        view.activate_local_folder('spam')
        thread = '00000000-0000-0000-0000-000000000001'
        row = dict(id=thread, mailbox='support', folder_key='spam', subject='News')
        view.show_threads('all', [row], folder='spam')
        view.thread_list.setCurrentRow(0)
        msg = dict(row, html_inert='<img src="https://example.invalid/t">',
                   reader_text='First\nLast <b>literal</b>', html_preview_truncated=True)
        self.assertTrue(view.show_messages('support', thread, [msg]))
        self.assertIn('Last <b>literal</b>', view.body.toPlainText())
        self.assertNotIn('Image blocked', view.body.toPlainText())
        self.assertNotIn('example.invalid', view.body.toHtml())
        view.find_action.click()
        view.find_query.setText('Last')
        view.find_query.returnPressed.emit()
        self.assertEqual(view.body.textCursor().selectedText(), 'Last')
        view.larger.click()
        self.assertEqual(view.body.document().defaultFont().pointSize(), 13)
        moves = []
        view.localMoveRequested.connect(lambda *args: moves.append(args))
        self.assertEqual(view.spam_action.text(), 'Not spam')
        view.spam_action.click()
        self.assertEqual(moves, [('support', thread, 'inbox')])
        view.current_thread_id = None
        view.trash_action.click()
        self.assertEqual(len(moves), 1)

    def test_short_html_in_plain_reader(self):
        from desktop.enkyron_mail_workspace import format_mail_messages
        body = format_mail_messages([dict(html_only=True, html_inert=
            '<script>hidden</script><p>Report</p><img alt="Results" src="https://example.invalid">')])
        self.assertIn('Report', body)
        self.assertIn('Results', body)
        self.assertNotIn('hidden', body)
        self.assertNotIn('example.invalid', body)
