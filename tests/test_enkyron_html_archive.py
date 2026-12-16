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
