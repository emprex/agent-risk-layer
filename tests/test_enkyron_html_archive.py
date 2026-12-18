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


def choose_menu_item(index):
    from PySide6.QtWidgets import QMenu
    class TestMenu(QMenu):
        def exec(self, pos):
            return self.actions()[index]
    return patch('desktop.enkyron_mail_workspace.QMenu', TestMenu)


class ArchivedReader(unittest.TestCase):
    def test_local_calendar_sections(self):
        from datetime import datetime, timedelta
        from desktop.enkyron_mail_workspace import _date_section
        today = datetime(2026, 1, 7, 12)
        def name(age):
            return _date_section((today - timedelta(days=age)).timestamp(), today.date())
        self.assertEqual([name(n) for n in (-1, 0, 1, 2, 3, 9, 10)],
                         ['Future', 'Today', 'Yesterday', 'This week', 'Last week', 'Last week', 'Older'])
        self.assertEqual(_date_section(None, today.date()), 'No date')
        monday = datetime(2026, 1, 5)
        self.assertEqual(_date_section((monday - timedelta(minutes=5)).timestamp(), monday.date()), 'Yesterday')

    def test_date_sections_collapse_filter_and_batch(self):
        from datetime import datetime, timedelta
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        view, rows = self._hover_view()
        listing = view.thread_list
        today = datetime.now().replace(hour=12)
        rows[0].update(sort_at=today.isoformat(), subject='One')
        rows[1].update(sort_at=(today-timedelta(days=1)).isoformat(), subject='Two')
        view.show_threads('all', rows)
        view.by_date.setChecked(True)
        self.app.processEvents()
        self.assertEqual(listing.count(), 4)
        self.assertIn('2 conversation', view.count.text())
        header = listing.item(2)
        self.assertIn('Yesterday', header.text())
        self.assertFalse(header.flags() & Qt.ItemFlag.ItemIsSelectable)
        QTest.mouseClick(listing.viewport(), Qt.MouseButton.LeftButton,
                         pos=listing.visualItemRect(header).center())
        self.assertTrue(listing.item(3).isHidden())
        self.assertIsNone(view.current_thread_id)
        view.search.setText('Two')
        self.assertIn('1 of 2', view.count.text())
        self.assertEqual([listing.item(i).text() for i in range(listing.count())
                          if not listing.item(i).isHidden()][0], '▾  Yesterday\t1')
        view.search.clear()
        view._select_visible()
        self.assertEqual(len(listing.selectedItems()), 1)
        self.assertEqual(listing.selectedItems()[0].data(Qt.ItemDataRole.UserRole)[1], rows[0]['id'])
        view._batch_mode(False)
        view.expand_dates.trigger()
        self.assertFalse(listing.item(3).isHidden())

    def test_date_sections_compact_keep_reply_and_preferences(self):
        view, rows = self._hover_view()
        self.addCleanup(view.hide_reply_editor)
        listing = view.thread_list
        view.show_threads('all', [dict(row, preview='Summary') for row in rows])
        listing.setCurrentRow(1)
        self.assertTrue(view.show_reply_editor('support', rows[1]['id'], 'a@example.org'))
        view.reply_body.setPlainText('Unsent')
        before = listing.sizeHintForRow(1)
        view.by_date.setChecked(True)
        view.compact_list.setChecked(True)
        self.app.processEvents()
        self.assertIn('No date', listing.item(0).text())
        self.assertLess(listing.sizeHintForRow(2), before)
        view._toggle_section('No date')
        self.assertFalse(listing.currentItem().isHidden())
        self.assertTrue(view.show_threads('all', rows[::-1], preserve_reader=True))
        self.assertEqual(view.current_thread_id, rows[1]['id'])
        self.assertEqual(view.reply_body.toPlainText(), 'Unsent')
        other = MailInboxView()
        self.addCleanup(other.close)
        other.set_local_mode()
        self.assertTrue(other.by_date.isChecked())
        self.assertTrue(other.compact_list.isChecked())
        view._reset_layout()
        self.assertEqual(listing.count(), 2)
        self.assertEqual(listing.currentRow(), 0)
        self.assertEqual(view.reply_body.toPlainText(), 'Unsent')

    def test_date_sections_use_sent_submission_time_and_draft_indices(self):
        from datetime import datetime, timedelta
        from PySide6.QtCore import Qt
        view, rows = self._hover_view()
        listing = view.thread_list
        view.by_date.setChecked(True)
        now = datetime.now()
        old = (now - timedelta(days=30)).isoformat()
        view.activate_local_folder('sent')
        thread = rows[1]['id']
        latest = dict(mailbox_key='support', recipient_email='person@example.org', outcome='accepted',
                      reply_thread_id=thread, recorded_at=now.isoformat())
        view.show_local_records('sent', [latest], conversations=[dict(rows[1], last_message_at=old)])
        self.assertIn('Today', listing.item(0).text())
        self.assertEqual(listing.item(1).data(Qt.ItemDataRole.UserRole), ('support', thread))
        latest['_delivery_event'] = 'delivered'
        self.assertTrue(view.update_local_sent_delivery(0, 'Delivered'))
        self.assertIn('Delivered', listing.item(1).text())
        view.activate_local_folder('drafts')
        view.show_local_records('drafts', [dict(mailbox_key='support', updated_at=value)
                                           for value in (old, now.isoformat())])
        self.assertEqual(listing.item(1).data(Qt.ItemDataRole.UserRole), ('local-drafts', 1))
        view.by_date.setChecked(False)
        self.assertEqual(listing.item(0).data(Qt.ItemDataRole.UserRole), ('local-drafts', 0))

    def test_sent_reply_order_and_delivery_use_original_submission(self):
        from desktop.enkyron_mail_workspace import ConversationDelegate, Qt, _display_date
        view, rows = self._hover_view()
        view.activate_local_folder('sent')
        thread = rows[1]['id']
        conversation = dict(rows[1], folder_key='sent', sender='Original <info@example.org>',
                            last_message_at='2026-01-02T09:00:00Z')
        latest = dict(mailbox_key='support', recipient_email='team@example.net',
                      subject='Re: Planning', reply_thread_id=thread, outcome='accepted',
                      recorded_at='2026-01-02T22:05:00Z', preview='Our response')
        others = [dict(mailbox_key='direction', recipient_email='other@example.org',
                       subject='Earlier '+str(i), outcome='accepted',
                       recorded_at='2026-01-02T15:26:00Z') for i in range(84)]
        history = [latest, *others]
        listing = view.thread_list
        role = Qt.ItemDataRole.UserRole
        view.show_local_records('sent', history, conversations=[conversation])
        self.assertEqual(listing.count(), 85)
        item = listing.item(0)
        self.assertEqual(item.data(role), ('support', thread))
        self.assertIn('team@example.net', item.text())
        self.assertIn(_display_date(latest["recorded_at"]), item.text())
        self.assertEqual(item.data(ConversationDelegate.role+4), 'Our response')
        self.assertEqual(listing.item(1).data(role), ('local-sent', 1))
        history.append(dict(latest, recorded_at="2026-01-02T10:00:00Z"))
        view.show_local_records("sent", history, conversations=[conversation])
        self.assertEqual(listing.count(), 85)
        item = listing.item(0)
        self.assertFalse(view.update_local_sent_delivery(85, "× Failed"))
        latest['_delivery_event'] = 'delivered'
        self.assertTrue(view.update_local_sent_delivery(0, '✓ Delivered'))
        self.assertIn('Delivered', item.data(ConversationDelegate.role)[3])
        self.assertEqual(item.data(role), ('support', thread))
        listing.setCurrentRow(0)
        self.assertEqual(view.current_thread_id, thread)
        view.mail_sort.setCurrentIndex(view.mail_sort.findData('oldest'))
        view.show_local_records('sent', history, conversations=[conversation])
        self.assertEqual(listing.item(84).data(role), ('support', thread))
        self.assertEqual(listing.item(0).data(role), ('local-sent', 1))

    def test_sent_fallback_missing_dates_and_same_id_other_account(self):
        from PySide6.QtCore import Qt
        view, rows = self._hover_view()
        view.activate_local_folder('sent')
        thread = rows[0]['id']
        records = [dict(mailbox_key='support', subject='No date', recorded_at='invalid',
                        reply_thread_id=thread), dict(mailbox_key='direction', subject='Earlier',
                        recorded_at='2026-01-02T11:00:00+02:00')]
        other = dict(rows[0], folder_key='sent', sort_at='2026-01-02T10:00:00Z')
        view.show_local_records('sent', records, conversations=[other])
        listing = view.thread_list
        self.assertEqual([listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count())],
                         [('direction', thread), ('local-sent', 1), ('local-sent', 0)])
        view.show_local_records('sent', records, conversations=None)
        self.assertEqual(listing.count(), 2)

    def test_saved_logo_signature_in_support_reply_keeps_sender(self):
        from desktop.enkyron_mail_workspace import MailComposer, MailSignatures, QSettings
        import json
        view, rows = self._hover_view()
        self.addCleanup(view.hide_reply_editor)
        profile = MailComposer()
        profile.setPlainText("Founder")
        profile.selectAll()
        profile.toggle(1)
        profile.moveCursor(profile.textCursor().MoveOperation.End)
        profile.add_picture(True)
        settings = QSettings("AgentRiskLayer", "ENKYRON")
        key = "Mail/Signatures/direction/new/"
        settings.setValue(key+'text', profile.toPlainText())
        settings.setValue(key+'styles', json.dumps(profile.runs()))
        settings.sync()
        view.thread_list.setCurrentRow(1)
        self.assertTrue(view.show_reply_editor('support', rows[1]['id'], 'team@example.org'))
        body, button = view.reply_body, view.reply_signature
        body.setPlainText('Hello 🐧\n\nBest regards,')
        button._choices()
        choices = button.saved.actions()
        self.assertEqual(len(choices), 1)
        self.assertIn('New messages', choices[0].text())
        for _ in range(2):
            choices[0].trigger()
            self.assertEqual(body.toPlainText(), 'Hello 🐧\n\nBest regards,\n\n' + profile.toPlainText())
            self.assertTrue(body.complete())
            self.assertEqual(sum(x[2] == 'png' for x in body.runs()), 1)
        self.assertEqual(button.box, 'support')
        self.assertEqual(view.current_thread_mailbox, 'support')
        self.assertEqual(MailSignatures.profile('support', 'reply'), ('', False))
        button.remove()
        self.assertEqual(body.toPlainText(), 'Hello 🐧\n\nBest regards,')

    def test_copy_signature_only_to_selected_reply_profile(self):
        from desktop.enkyron_mail_workspace import MailSignatures, QSettings
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QToolButton, QCheckBox, QPushButton
        view, rows = self._hover_view()
        prefs = QSettings('AgentRiskLayer', 'ENKYRON')
        prefs.setValue('Mail/Signatures/direction/new/text', 'Saved signature')
        prefs.sync()
        def copy():
            dialog = self.app.activeModalWidget()
            try:
                button = next(b for b in dialog.findChildren(QToolButton)
                              if b.text() == 'Copy from saved signature…')
                button.menu().aboutToShow.emit()
                button.menu().actions()[0].trigger()
                dialog.findChild(QCheckBox).setChecked(True)
                next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Save signatures').click()
            finally:
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(0, copy)
        self.assertTrue(MailSignatures.configure(view, 'support', 'reply'))
        self.assertEqual(MailSignatures.profile('support', 'reply'), ('Saved signature', True))
        self.assertEqual(MailSignatures.profile('support', 'new'), ('', False))
        self.assertEqual(MailSignatures.profile('direction', 'new'), ('Saved signature', False))

    def test_reply_window_keeps_reader_and_controls_visible(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        view, rows = self._hover_view()
        view.resize(1140, 555)
        self.app.processEvents()
        reader_size = view.body.size()
        self.addCleanup(view.hide_reply_editor)
        self.assertTrue(view.show_reply_editor('direction', rows[0]['id'], 'team@example.org'))
        editor = view.reply_editor
        self.assertTrue(editor.isWindow())
        self.assertFalse(editor.isModal())
        self.assertIn('direction@example.org', view.reply_from.text())
        self.assertIn('team@example.org', view.reply_target.text())
        view.toggle_reply_participants()
        sent = []
        view.replySubmitRequested.connect(lambda: sent.append(True))
        for width, height in ((960, 680), (620, 460), (1100, 720)):
            editor.resize(width, height)
            self.app.processEvents()
            self.app.processEvents()
            self.assertEqual(reader_size, view.body.size())
            self.assertGreaterEqual(view.reply_body.height(), 130)
            self.assertLess(view.reply_body.geometry().bottom(), view.reply_preview.y())
            self.assertLess(view.reply_preview.geometry().bottom(), view.reply_send.y())
            for button in (view.reply_preview, view.reply_send, view.reply_add_people):
                self.assertTrue(button.isVisible())
                self.assertTrue(editor.rect().contains(button.geometry()))
        self.assertFalse(any(b.isDefault() for b in editor.findChildren(QPushButton)))
        QTest.keyClick(view.reply_cc, Qt.Key.Key_Return)
        self.assertFalse(sent)
        self.assertTrue(editor.isVisible())

    def test_reply_window_restores_same_draft_and_guards_exit(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        view, rows = self._hover_view()
        self.addCleanup(view.hide_reply_editor)
        target = ('direction', rows[0]['id'], 'team@example.org')
        view.show_reply_editor(*target)
        editor = view.reply_editor
        editor.move(30, 40)
        editor.showMaximized()
        self.app.processEvents()
        self.assertTrue(editor.isMaximized())
        editor.showNormal()
        view.reply_body.setPlainText('Keep this text')
        editor.showMinimized()
        self.assertTrue(view.show_reply_editor(*target))
        self.app.processEvents()
        self.assertFalse(editor.isMinimized())
        self.assertTrue(view.reply_body.hasFocus())
        self.assertFalse(view.show_reply_editor('support', rows[1]['id'], 'other@example.org'))
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.assertFalse(editor.close())
            QTest.keyClick(view.reply_body, Qt.Key.Key_Escape)
            view.thread_list.setCurrentRow(1)
        self.assertTrue(editor.isVisible())
        self.assertEqual(view.current_thread_id, rows[0]['id'])
        self.assertEqual(view.reply_body.toPlainText(), 'Keep this text')
        self.assertIn('team@example.org', view.reply_target.text())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(editor.close())
        self.assertTrue(editor.isHidden())
        self.assertFalse(view.reply_body.toPlainText())

    def test_recovered_spam_warning_follows_thread(self):
        view, rows = self._hover_view()
        rows[0]["provider_folder"] = "spam"
        for i, row in enumerate(rows):
            view.thread_list.setCurrentRow(i)
            self.app.processEvents()
            self.assertTrue(view.show_messages(row["mailbox"], row["id"], [dict(text="Example")]))
            self.assertEqual(view.provider_spam_warning.isHidden(), i != 0)

    def test_waiting_menu_dates_and_bounce(self):
        from datetime import datetime, timedelta
        from types import SimpleNamespace
        from unittest.mock import Mock
        from desktop.enkyron import EnkyronWindow
        from desktop.enkyron_calendar_view import MailCalendarView, TZ, waiting_source
        view, rows = self._hover_view()
        view.activate_local_folder("sent")
        record = dict(draft_id=rows[0]["id"], mailbox_key="direction", outcome="accepted",
                      recipient_email="test@example.org", subject="Review", _delivery_event="delivered")
        view.show_local_records("sent", [record])
        view.thread_list.setCurrentRow(0)
        view.show_local_record_preview("sent", 0, "Hello", "Example")
        calendar = MailCalendarView()
        self.addCleanup(calendar.close)
        self.addCleanup(calendar.close_editors)
        owner = SimpleNamespace(mail_inbox=view, calendar_view=calendar, calendar_reminders=Mock())
        owner.calendar_reminders.wait_status.return_value = ""
        view.waitForReplyRequested.connect(lambda context, days:
            EnkyronWindow.open_saved_mail_followup_task(owner, context, days))
        self.assertIs(view.followup_task_button.menu(), view.wait_menu)
        view.wait_menu.actions()[2].trigger()
        self.assertEqual(len(calendar._dialogs), 1)
        editor = calendar._dialogs[0]
        self.assertEqual(editor.date_input.date().toPython(), datetime.now(TZ).date() + timedelta(days=3))
        self.assertEqual(waiting_source(dict(notes=editor.notes_input.toPlainText()))["draft_id"], record["draft_id"])
        record["_delivery_event"] = "bounced"
        view.update_local_sent_delivery(0, "Bounced")
        self.assertFalse(view.respond_tools.isEnabled())
        view._request_wait(1)
        self.assertEqual(len(calendar._dialogs), 1)

    def test_waiting_panel_and_verified_reply_only_pause_tracked_reminder(self):
        from datetime import datetime, timedelta
        import tempfile
        from unittest.mock import Mock
        from PySide6.QtCore import QSettings
        from desktop.enkyron_calendar_view import CalendarReminders, MailCalendarView, MailDayPanel, TZ
        view, rows = self._hover_view()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        calendar, bridge = MailCalendarView(), Mock()
        self.addCleanup(calendar.close)
        reminders = CalendarReminders(calendar, bridge, QSettings(directory.name+"/test.ini", QSettings.Format.IniFormat))
        self.addCleanup(reminders.stop)
        reminders.popups.setChecked(False)
        panel = MailDayPanel(view, calendar, bridge)
        panel.wait_status = reminders.wait_status
        self.addCleanup(panel.close)
        panel.show()
        now = datetime.now(TZ)
        draft = rows[0]["id"]
        task = dict(id=draft, title="Wait", due_at=(now-timedelta(minutes=1)).isoformat(),
                    notes="Source: ENKYRON saved sent message\nReference type: local saved-mail record\n"
                          "Folder: sent\nMailbox: direction\nSaved draft ID: "+draft+
                          "\nRecipient: test@example.org\nSubject: Review\nWaiting for reply: v1")
        ordinary = dict(task, id=rows[1]["id"], notes=task["notes"].split("Waiting for reply")[0])
        data = dict(waiting=[task], events=[], tasks=[task, ordinary])
        bridge.call.call_args.kwargs["callback"](data, None)
        self.assertIn("Overdue", panel.waiting.item(0).text())
        reminders.update_items(data, now)
        self.assertEqual(len(reminders.active), 2)
        reminders.check_one_wait([task])
        callback = bridge.call.call_args.kwargs["callback"]
        callback(dict(replied=True, draft_id=draft, mailbox="support"), None)
        self.assertEqual(len(reminders.active), 2)
        callback(dict(replied=True, draft_id=draft, mailbox="direction"), None)
        reminders.update_items(data, now)
        self.assertEqual(len(reminders.active), 1)
        panel.refresh()
        bridge.call.call_args.kwargs["callback"](data, None)
        self.assertEqual(panel.wait_header.text(), "Waiting for reply (0)")
        self.assertFalse(any("send" in c.args[0] for c in bridge.call.call_args_list))

    def _hover_view(self):
        self.app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes': [dict(key=k, address=k+'@example.org')
                                               for k in ('direction', 'support')]})
        view.resize(1200, 700)
        view.show()
        rows = [dict(id='12345678-1234-4321-8000-123456789ab'+str(i),
                     mailbox=box, subject='Planning', unread=True, folder_key='inbox')
                for i, box in enumerate(('direction', 'support'))]
        view.show_threads('all', rows)
        view.thread_list.setCurrentRow(0)
        self.app.processEvents()
        return view, rows

    def test_hover_inbox_does_not_open_or_retarget(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        view, rows = self._hover_view()
        listing, bar = view.thread_list, view.hover_actions
        flags, reads = [], []
        view.localFlagRequested.connect(lambda *args: flags.append(args))
        view.localReadRequested.connect(lambda *args: reads.append(args))
        for width in (220, 385):
            view.reading_split.setSizes([width, 630])
            self.app.processEvents()
            rect = listing.visualItemRect(listing.item(1))
            QTest.mouseMove(listing.viewport(), rect.center())
            self.app.processEvents()
            self.assertTrue(bar.isVisible())
            self.assertTrue(rect.contains(bar.geometry()))
            self.assertTrue(all(b.toolTip() for b in bar.buttons.values()))
            QTest.mouseClick(bar.buttons['star'], Qt.MouseButton.LeftButton)
        self.assertEqual(flags, [('support', rows[1]['id'], True)] * 2)
        self.assertEqual(reads, [])
        view.apply_local_flag_status('support', rows[1]['id'], True)
        bar.present(listing.model().index(1, 0))
        self.assertEqual(bar.buttons['star'].toolTip(), 'Remove star')
        bar.buttons['read'].click()
        self.assertEqual(reads, [('support', rows[1]['id'], False)])
        self.assertEqual(listing.currentRow(), 0)
        self.assertEqual(view.current_thread_id, rows[0]['id'])

    def test_hover_move_confirmation_and_reload(self):
        from PySide6.QtWidgets import QMessageBox
        view, rows = self._hover_view()
        listing, bar = view.thread_list, view.hover_actions
        moves = []
        view.batchMoveRequested.connect(moves.extend)
        bar.present(listing.model().index(1, 0))
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            bar.buttons['trash'].click()
        self.assertFalse(moves)
        bar.present(listing.model().index(1, 0))
        def refresh(*args):
            view.show_threads('all', rows[::-1], after_action=True)
            return QMessageBox.StandardButton.Yes
        with patch.object(QMessageBox, 'question', side_effect=refresh):
            bar.buttons['trash'].click()
        self.assertFalse(moves)
        self.assertEqual(listing.currentRow(), 1)
        bar.present(listing.model().index(0, 0))
        bar.buttons['archive'].click()
        self.assertEqual(moves, [dict(mailbox='support', thread_id=rows[1]['id'],
                                      source='inbox', folder='archive')])
        view.finish_batch(moves, dict(moved=True, count=1))
        view.show_threads('all', rows[:1], after_action=True)
        self.assertEqual(listing.currentRow(), 0)
        self.assertEqual(view.current_thread_id, rows[0]['id'])
        view.show_threads('all', [], after_action=True)
        self.assertIsNone(view.current_thread_id)

    def test_hover_categories_reply_and_folders(self):
        from PySide6.QtWidgets import QMenu
        view, rows = self._hover_view()
        listing, bar = view.thread_list, view.hover_actions
        labels = []
        view.localAssignLabelRequested.connect(lambda *args: labels.append(args))
        label = '12345678-1234-4321-8000-123456789aaa'
        view.set_local_labels([dict(id=label, name='Business')])
        bar.present(listing.model().index(1, 0))
        class PickFirst(QMenu):
            def exec(self, pos):
                self.actions()[0].trigger()
        with patch('desktop.enkyron_mail_workspace.QMenu', PickFirst):
            bar.buttons['categories'].click()
        self.assertEqual(labels, [('support', rows[1]['id'], label, True)])
        self.assertTrue(view.show_reply_editor('direction', rows[0]['id'], 'a@example.org'))
        view.reply_body.setPlainText('Keep my reply')
        bar.present(listing.model().index(1, 0))
        for key in ('archive', 'trash', 'categories'):
            self.assertTrue(bar.buttons[key].isHidden())
        self.assertFalse(view.show_threads('all', [], after_action=True))
        self.assertEqual(view.reply_body.toPlainText(), 'Keep my reply')
        view.hide_reply_editor()
        for folder in ('archive', 'trash'):
            view.activate_local_folder(folder)
            view.show_threads('all', [dict(rows[0], folder_key=folder)], folder=folder)
            self.app.processEvents()
            bar.present(listing.model().index(0, 0))
            self.assertTrue(bar.isVisible())
            self.assertTrue(bar.buttons['archive'].isHidden())
            self.assertEqual(bar.buttons['trash'].isHidden(), folder == 'trash')
        for folder in ('sent', 'drafts'):
            view.activate_local_folder(folder)
            view.show_local_records(folder, [dict(mailbox_key='support', subject='Record')])
            self.app.processEvents()
            self.assertEqual(listing.count(), 1)
            bar.present(listing.model().index(0, 0))
            self.assertTrue(bar.isHidden())

    def setUp(self):
        import tempfile
        from PySide6.QtCore import QSettings
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        def settings(*args):
            return QSettings(directory.name + '/mail.ini', QSettings.Format.IniFormat)
        settings.Status = QSettings.Status
        isolated = patch('desktop.enkyron_mail_workspace.QSettings', settings)
        isolated.start()
        self.addCleanup(isolated.stop)

    def test_favorites_quick_move_and_layout(self):
        app = QApplication.instance() or QApplication([])
        def open_view():
            view = MailInboxView()
            self.addCleanup(view.close)
            view.set_local_mode()
            view.set_owner_mailboxes({'mailboxes': [
                dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
            return view
        view = open_view()
        view.activate_local_folder('archive')
        view.pin_folder.click()
        view.zoom.setValue(17)
        view.reading_position.setCurrentIndex(1)
        view.show_folders.setChecked(False)
        view.collapse.setChecked(True)
        view.preferences.sync()
        view.close()
        view = open_view()
        self.assertEqual(view.folder_tree.topLevelItem(0).text(0), '★  Archive')
        self.assertTrue(view.folder_pane.isHidden())
        self.assertTrue(view.collapse.isChecked())
        self.assertEqual(view.zoom.value(), 17)
        self.assertEqual(view.reading_position.currentIndex(), 1)
        view._reset_layout()
        self.assertEqual(view._favorites(), ['archive'])
        thread = '00000000-0000-0000-0000-000000000001'
        row = dict(id=thread, mailbox='direction', folder_key='inbox', subject='Review')
        view.show_threads('all', [row], folder='inbox')
        view.thread_list.setCurrentRow(0)
        view.show_messages('direction', thread, [dict(row, text='Reading')])
        moves = []
        view.localMoveRequested.connect(lambda *args: moves.append(args))
        with choose_menu_item(0):
            view.quick_move.click()
            view.show_reply_editor('direction', thread, 'user@example.org')
            self.addCleanup(view.hide_reply_editor)
            view.reply_body.setPlainText('Unsaved')
            view.quick_move.click()
        self.assertEqual(moves, [('direction', thread, 'archive')])
        self.assertEqual(view.reply_body.toPlainText(), 'Unsaved')

    def test_search_folders(self):
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        view.search_scope.setCurrentIndex(3)
        view.quick_filter.setCurrentIndex(1)
        view.search.setText('Review')
        with choose_menu_item(0):
            view.shortcuts_button.click()
        view.search.clear()
        view.quick_filter.setCurrentIndex(0)
        view.search_scope.setCurrentIndex(0)
        events = []
        view.localSearchRequested.connect(events.append)
        view.localPageRequested.connect(events.append)
        with choose_menu_item(2):
            view.shortcuts_button.click()
        self.assertEqual(events, ['Review'])
        self.assertEqual(view.search_scope.currentData(), 'subject')
        self.assertEqual(view.quick_filter.currentData(), 'unread')
        view.account_picker.setCurrentIndex(1)
        self.assertNotIn(view.selected_mailbox, view._searches)
        view.set_owner_mailboxes({})
        self.assertFalse(view._searches)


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

    def test_reader_subject_keeps_height_and_plain_text_on_resize(self):
        view, rows = self._hover_view()
        row = rows[0]
        self.assertTrue(view.show_messages(row['mailbox'], row['id'], [
            dict(row, reader_text='Visible message', reader_images=True, preview_truncated=True,
                 reader_markup='<b>Visible message</b>')]))
        for width in (1080, 1440):
            view.resize(width, 610)
            view.subject.setText('Short')
            self.app.processEvents()
            available = view.body.height()
            title = '<img src="https://example.invalid/tracker"> ' + 'Report ' * 36
            view.subject.setText(title)
            self.app.processEvents()
            self.assertEqual(view.subject.text(), title)
            self.assertNotIn('<img', view.subject.toolTip())
            self.assertIn('&lt;img', view.subject.toolTip())
            self.assertEqual(view.body.height(), available)
            self.assertGreater(available, 150)
            self.assertTrue(view.full_text_button.isVisible())
            self.assertTrue(view.load_images_button.isVisible())
            self.assertGreaterEqual(view.subject.width(), 96)
            self.assertFalse(view.subject.geometry().intersects(view.full_text_button.geometry()))
            self.assertFalse(view.meta.geometry().intersects(view.reader_actions.geometry()))
            self.assertIn('Remote images blocked', view.meta.text())
            self.assertTrue(view.find_action.isVisible())
            self.assertFalse(view.body.allow_remote_images)
        view.show_attachment_inline('notes.txt', 'Text preview')
        self.assertEqual(view.subject.text(), 'notes.txt')
        view._back_from_attachment()
        self.assertEqual(view.subject.text(), title)
        self.assertIn('Visible message', view.body.toPlainText())

    def test_reader_reply_uses_current_thread_with_ribbon_collapsed(self):
        view, rows = self._hover_view()
        replies = []
        view.replyRequested.connect(lambda *args: replies.append(args))
        view.collapse.setChecked(True)
        for index, row in enumerate(rows):
            view.thread_list.setCurrentRow(index)
            self.app.processEvents()
            self.assertFalse(view.reader_reply.isVisible())
            self.assertTrue(view.show_messages(row['mailbox'], row['id'], [dict(row, text='Hello')]))
            self.assertTrue(view.reader_reply.isVisible())
            view.reader_reply.click()
            self.assertEqual(replies[-1], (row['mailbox'], row['id']))
        self.assertEqual(len(replies), 2)

    def test_reader_headers_escape_addresses_and_preserve_cc(self):
        view, rows = self._hover_view()
        row = rows[0]
        message = {'from': 'Demo & Co <demo@example.org>', 'to': ['team@example.org'],
                   'cc': ['cc@example.org', '<img src="https://example.org/track">'],
                   'text': 'Hello', 'created_at': '2026-12-18T10:00:00Z'}
        self.assertTrue(view.show_messages(row['mailbox'], row['id'], [message]))
        text = view.body.toPlainText()
        self.assertIn('Demo & Co <demo@example.org>', text)
        self.assertIn('Cc: cc@example.org', text)
        self.assertIn('2026', text)
        self.assertNotIn('<img ', view.body.toHtml())
        self.assertFalse(view.body.allow_remote_images)

    def test_reader_thread_headers_and_attachment_reference(self):
        from PySide6.QtCore import QUrl
        view, rows = self._hover_view()
        row = rows[0]
        second = '00000000-0000-0000-0000-000000000009'
        messages = [dict(row, text='First message'), {
            'id': second, 'subject': 'Re: Planning', 'from': 'Test <test@example.org>',
            'to': ['team@example.org'], 'reader_text': 'Second message',
            'reader_markup': '<p>Second message</p>', 'attachment_count': 1,
            'attachment_previews': [dict(filename='Review.pdf', size=1024)]}]
        self.assertTrue(view.show_messages(row['mailbox'], row['id'], messages))
        for plain in (False, True):
            if plain:
                view.format_action.click()
            text = view.body.toPlainText()
            self.assertEqual(text.count('Planning'), 1)
            self.assertIn('Re: Planning', text)
            self.assertIn('Test <test@example.org>', text)
            self.assertIn('To: team@example.org', text)
            self.assertIn('file NOT downloaded', text)
            self.assertLess(text.index('First message'), text.index('Review.pdf'))
            self.assertLess(text.index('Review.pdf'), text.index('Second message'))
            self.assertIn('enkyron-attachment:1:0', view.body.toHtml())
        calls = []
        view.attachmentOpenRequested.connect(lambda *args: calls.append(args))
        view.body.anchorClicked.emit(QUrl('enkyron-attachment:1:0'))
        self.assertEqual(calls, [(row['mailbox'], row['id'], second, 'Review.pdf', 1024)])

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

    def test_reader_actions_and_image_consent(self):
        from PySide6.QtWidgets import QMessageBox
        from desktop.enkyron_mail_workspace import format_mail_message_cards
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.resize(1250, 680)
        view.set_owner_mailboxes({'mailboxes': [dict(key=k, address=k+'@example.org')
                                                for k in ('support','direction')]})
        view.set_local_mode()
        view.show()
        calls = []
        view.localPageRequested.connect(lambda n: calls.append((view.quick_filter.currentData(), n)))
        view.quick_filter.setCurrentIndex(1)
        self.assertEqual(calls, [('unread', 0)])
        key = '00000000-0000-0000-0000-000000000001'
        row = dict(id=key, mailbox='direction', folder_key='inbox', subject='Test')
        view.show_threads('all', [row], folder='inbox')
        view.thread_list.setCurrentRow(0)
        msg = dict(row, reader_images=True, reader_text='Plain copy',
                   reader_markup='<h2>News</h2><script>hidden</script>')
        self.assertTrue(view.show_messages('direction', key, [msg]))
        self.assertIn('News', view.body.toPlainText())
        self.assertNotIn('hidden', view.body.toPlainText())
        view.format_action.click()
        self.assertIn('Plain copy', view.body.toPlainText())
        self.assertTrue(view.load_images_button.isHidden())
        view.format_action.click()
        actions = []
        for signal in (view.localFlagRequested, view.localReadRequested,
                       view.threadOpenRequested, view.replyAllRequested):
            signal.connect(lambda *args: actions.append(args))
        view.flag_action.click()
        self.assertEqual(view.flag_action.text(), '☆')
        view.apply_local_flag_status('direction', key, True)
        self.assertEqual(view.flag_action.text(), '★')
        view.read_action.click()
        view.open_action.click()
        view.reply_all_button.click()
        self.assertEqual(actions, [('direction', key, True)]*2+[('direction', key)]*2)
        images = []
        view.archivedImagesRequested.connect(lambda *args: images.append(args))
        app.processEvents()
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            view.load_images_button.click()
        self.assertFalse(images)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            view.load_images_button.click()
        self.assertEqual(images[0][:2], ('direction', key))
        late = dict(msg, reader_markup='<img src="https://images.example.org/test">')
        self.assertNotIn('<img ', format_mail_message_cards([late]))
        self.assertIn('<img ', format_mail_message_cards([late], allow_remote_images=True))
        view.show_messages('direction', key, [msg])
        view.display_consented_images(images[0][2], [late])
        self.assertFalse(view.body.allow_remote_images)
        self.assertTrue(view.show_reply_editor('direction', key, 'a@example.org'))
        view.reply_body.setPlainText('Unsent text')
        self.assertFalse(view.quick_filter.isEnabled())
        view.apply_local_flag_status('direction', key, False)
        self.assertEqual(view.reply_body.toPlainText(), 'Unsent text')
        view.hide_reply_editor()
        self.assertTrue(view.quick_filter.isEnabled())

    def test_persistent_commands_search_and_expand(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.resize(1450, 720)
        view.set_owner_mailboxes({'mailboxes': [dict(key=k, address=k+'@example.org')
                                                for k in ('support', 'direction')]})
        view.set_local_mode()
        view.show()
        app.processEvents()
        for button in (view.reply_button, view.forward_button, view.reply_all_button,
                       view.trash_action, view.archive_action, view.move_action):
            self.assertTrue(button.isVisible())
            self.assertFalse(button.isEnabled())
        self.assertEqual([view.quick_filter.tabText(i) for i in range(4)],
                         ['All', 'Unread', 'Starred', 'Attachments'])
        actions = []
        view.newEmailRequested.connect(lambda: actions.append('compose'))
        view.refreshRequested.connect(lambda key: actions.append(key))
        view.localSearchRequested.connect(lambda q: actions.append((view.search_scope.currentData(), q)))
        view.new_email_button.click()
        view.refresh_button.click()
        view.search_scope.setCurrentIndex(1)
        view.search.setText('demo@example.org')
        view.search_submit.click()
        self.assertEqual(actions, ['compose', 'all', ('from', 'demo@example.org')])
        key = '00000000-0000-0000-0000-000000000001'
        row = dict(id=key, mailbox='direction', folder_key='inbox', subject='Review')
        view.show_threads('all', [row], folder='inbox')
        view.thread_list.setCurrentRow(0)
        self.assertTrue(view.show_messages('direction', key, [dict(row, text='Example')]))
        self.assertTrue(view.reply_button.isEnabled())
        view.expand_action.click()
        self.assertTrue(view.list_pane.isHidden())
        self.assertTrue(view.folder_pane.isHidden())
        self.assertIn('Example', view.body.toPlainText())
        QTest.keyClick(view.body, Qt.Key.Key_F8)
        self.assertTrue(view.list_pane.isVisible())
        view.expand_action.click()
        view._clear_threads('New mailbox')
        self.assertTrue(view.folder_pane.isVisible())
        self.assertFalse(view.trash_action.isEnabled())

    def test_select_page_confirm_and_undo_without_reading(self):
        from PySide6.QtWidgets import QMessageBox
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        keys = ('direction', 'support')
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in keys]})
        view.set_local_mode()
        view.show()
        app.processEvents()
        rows = [dict(id=f'00000000-0000-0000-0000-{i:012d}', mailbox=k,
                     subject='Example', unread=True, folder_key='inbox')
                for i, k in enumerate(keys, 1)]
        batches, reads = [], []
        view.batchMoveRequested.connect(batches.append)
        view.threadRequested.connect(lambda *args: reads.append(args))
        view.show_threads('all', rows, folder='inbox')
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        QTest.keyClick(view.thread_list, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(view.show_threads('all', [], preserve_reader=True))
        for folder in ('trash', 'spam'):
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as ask:
                getattr(view, folder + "_action").click()
                ask.assert_called_once()
        self.assertEqual(batches, [])
        view.archive_action.click()
        self.assertEqual(reads, [])
        self.assertCountEqual(batches[0], [dict(mailbox=r['mailbox'], thread_id=r['id'],
                              source='inbox', folder='archive') for r in rows])
        undo = [dict(m, source='archive', folder='inbox', version='42') for m in batches[0]]
        view.finish_batch(batches[0], dict(moved=True, count=2, undo=undo))
        view.show_threads('all', [], folder='inbox')
        view.set_inbox_status('Sync paused')
        self.assertEqual(view.empty_explanation.text(), 'Sync paused')
        view.undo_batch.click()
        self.assertEqual(batches[1], undo)
        view.finish_batch(batches[1], dict(moved=True, count=2, undo=batches[0]))
        self.assertTrue(view.undo_batch.isHidden())

    def test_native_click_range_and_calendar(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton
        from desktop.enkyron_calendar_view import MailCalendarView
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        view.resize(1500, 800)
        view.show()
        rows = [dict(id=f'00000000-0000-0000-0000-{i:012d}', mailbox='direction',
                     subject='Meeting', unread=True, folder_key='inbox') for i in range(1, 5)]
        reads, events, tasks = [], [], []
        view.threadRequested.connect(lambda *args: reads.append(args))
        view.eventFromMailRequested.connect(lambda *args: events.append(args))
        view.taskFromMailRequested.connect(lambda *args: tasks.append(args))
        view.show_threads('all', rows, folder='inbox')
        app.processEvents()
        listing = view.thread_list
        def click(index, modifiers=Qt.KeyboardModifier.NoModifier):
            point = listing.visualItemRect(listing.item(index)).center()
            QTest.mouseClick(listing.viewport(), Qt.MouseButton.LeftButton, modifiers, point)
        def selected():
            return sorted(listing.row(item) for item in listing.selectedItems())
        ctrl = Qt.KeyboardModifier.ControlModifier
        click(0)
        self.assertEqual(len(reads), 1)
        click(2, ctrl)
        self.assertEqual(selected(), [0, 2])
        click(2, ctrl)
        self.assertEqual(selected(), [0])
        click(0)
        click(3, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(selected(), [0, 1, 2, 3])
        self.assertEqual(len(reads), 2)
        QTest.keyClick(listing, Qt.Key.Key_Escape)
        self.assertEqual(selected(), [])
        click(1, ctrl)
        self.assertEqual(selected(), [1])
        self.assertEqual(len(reads), 2)
        click(1)
        self.assertEqual(len(reads), 3)
        box, thread = reads[-1]
        self.assertTrue(view.show_messages(box, thread, [dict(text='Example', subject='Meeting')]))
        view.followup_task_button.click()
        self.assertTrue(view.appointment_button.isVisible())
        view.show_attachment_inline("notes.txt", "Preview")
        view.appointment_button.click()
        self.assertEqual(events, [(box, thread, 'Meeting')])
        self.assertEqual(tasks, events)
        calendar = MailCalendarView()
        self.addCleanup(calendar.close)
        saved, links = [], []
        calendar.eventCreateRequested.connect(saved.append)
        calendar.sourceMailRequested.connect(links.append)
        notes = ('Source: ENKYRON Mail conversation (local reference only)\n'
                 f'Mailbox: {box}\nThread ID: {thread}\nSubject: Meeting\n\nAgenda:\n')
        calendar.open_editor('event', prefill=dict(title='Meeting', notes=notes))
        editor = calendar._dialogs[-1]
        self.addCleanup(editor.close)
        self.assertEqual(editor.title_input.text(), 'Meeting')
        self.assertEqual(editor.notes_input.toPlainText(), notes)
        self.assertEqual(saved, [])
        editor.save_button.click()
        self.assertEqual(len(saved), 1)
        calendar._show_item_details('Appointment', saved[0])
        details = calendar._dialogs[-1]
        self.addCleanup(details.close)
        details.findChild(QPushButton, 'enkyronTaskOpenSourceMail').click()
        self.assertEqual(links[0]['mailbox'], box)
        self.assertIn(thread, links[0].values())

    def test_my_day_refresh_scope_and_drop(self):
        from unittest.mock import Mock
        from desktop.enkyron_calendar_view import MailDayPanel, MailCalendarView, parse_task_mail_source
        app = QApplication.instance() or QApplication([])
        mail, calendar, bridge = MailInboxView(), MailCalendarView(), Mock()
        self.addCleanup(mail.close)
        self.addCleanup(calendar.close_editors)
        self.addCleanup(calendar.close)
        mail.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        mail.set_local_mode()
        panel = MailDayPanel(mail, calendar, bridge)
        mail.install_day_panel(panel)
        mail.show()
        app.processEvents()
        bridge.call.assert_not_called()
        mail.day_button.click()
        self.assertEqual(bridge.call.call_args.args[0], "calendar-list")
        first = bridge.call.call_args.kwargs
        panel.refresh()
        current = bridge.call.call_args.kwargs
        start, end = current['payload']['start'], current['payload']['end']
        current['callback'](dict(events=[dict(title='Call', starts_at=start)],
            tasks=[dict(title='Plan', due_at=start), dict(title='Tomorrow', due_at=end),
                   dict(title='Done', due_at=start, completed_at=start)]), None)
        first['callback'](None, 'late error')
        self.assertIn('Today', panel.status.text())
        self.assertEqual(panel.tasks.count(), 1)
        self.assertIn('Plan', panel.tasks.item(0).text())
        self.assertIn('Call', panel.events.item(0).text())
        thread = '00000000-0000-0000-0000-000000000001'
        mail.show_threads('all', [dict(id=thread, mailbox='support', subject='Follow up')])
        mail.thread_list.setCurrentRow(0)
        self.assertIsNone(panel.prefill(object(), 'Task'))
        panel.prepare(mail.thread_list, 'Task')
        task = calendar._dialogs[-1]
        self.assertEqual(task.kind, 'task')
        self.assertIn(thread, parse_task_mail_source(task.notes_input.toPlainText()).values())
        panel.tasks.setCurrentRow(0)
        panel.prepare(panel.tasks, 'Appointment')
        appointment = calendar._dialogs[-1]
        self.assertEqual(appointment.kind, 'event')
        self.assertEqual(appointment.title_input.text(), 'Plan')
        self.assertEqual(bridge.call.call_count, 2)
        panel.refresh()
        bridge.call.call_args.kwargs['callback'](None, 'offline')
        self.assertIn('unavailable', panel.status.text())
        mail.day_button.click()
        self.assertFalse(panel.timer.isActive())
        self.assertEqual(panel.tasks.count(), 0)

    def test_ribbon_categories_are_bound_to_the_open_conversation(self):
        view, rows = self._hover_view()
        key = '12345678-1234-4321-8000-123456789aaa'
        view.set_local_labels([dict(id=key, name='Research & sales')])
        emitted = []
        view.localAssignLabelRequested.connect(lambda *args: emitted.append(args))
        menu = view.categorize.menu()
        self.assertFalse(view.categorize.isEnabled())
        for i, row in enumerate(rows):
            view.thread_list.setCurrentRow(i)
            view.show_messages(row['mailbox'], row['id'], [dict(row, text='Review')])
            if i:
                menu.actions()[0].trigger()
                self.assertEqual(len(emitted), 1)
            self.assertTrue(view.categorize.isEnabled())
            menu.aboutToShow.emit()
            menu.actions()[0].trigger()
            self.assertEqual(emitted[-1], (row['mailbox'], row['id'], key, True))
        self.assertEqual(len(emitted), 2)

    def test_ribbon_view_uses_layout_settings_and_respects_batch_selection(self):
        view, rows = self._hover_view()
        view.ribbon_tabs.setCurrentIndex(3)
        view._reset_layout()
        for width in (1050, 1370):
            view.resize(width, 700)
            self.app.processEvents()
            for button, setting in zip(view.view_toggles, (view.compact_list, view.by_date)):
                self.assertTrue(button.isVisible())
                self.assertLessEqual(button.geometry().right(), button.parentWidget().width())
                button.click()
                self.assertTrue(setting.isChecked())
                setting.trigger()
                self.assertFalse(button.isChecked())
        view._batch_mode(True)
        self.assertTrue(view._grouping)
        self.assertFalse(view.categorize.isEnabled())
        self.assertTrue(all(not button.isEnabled() for button in view.view_toggles))
        view._batch_mode(False)
        self.assertTrue(all(button.isEnabled() for button in view.view_toggles))

    def test_ribbon_layout_zoom_and_unsent_reply(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox, QToolButton
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        view.resize(1450, 800)
        view.show()
        app.processEvents()
        navigate, synced = [], []
        view.workspaceRequested.connect(navigate.append)
        view.refreshRequested.connect(synced.append)
        for button in view.status_row.findChildren(QToolButton):
            if button.text() in ('Calendar', 'Tasks', 'Contacts'):
                button.click()
        self.assertEqual(navigate, ['Calendar', 'Tasks', 'Contacts'])
        view.account_picker.setCurrentIndex(view.account_picker.findData('direction'))
        view.ribbon_tabs.setCurrentIndex(1)
        view.sync_current.click()
        view.sync_all.click()
        self.assertEqual(synced, ['direction', 'all'])
        view.set_sync_enabled(False)
        view.sync_all.click()
        self.assertEqual(len(synced), 2)
        view.set_sync_enabled(True)
        thread = '00000000-0000-0000-0000-000000000001'
        row = dict(id=thread, mailbox='direction', folder_key='inbox', subject='Review')
        view.show_threads('direction', [row], folder='inbox')
        view.thread_list.setCurrentRow(0)
        self.assertTrue(view.show_messages('direction', thread, [dict(row, text='Reading')]))
        view.ribbon_tabs.setCurrentIndex(3)
        view.reading_position.setCurrentIndex(1)
        self.assertEqual(view.reading_split.orientation(), Qt.Orientation.Vertical)
        self.assertEqual(view.splitter.orientation(), Qt.Orientation.Horizontal)
        view.show_folders.click()
        view.expand_action.click()
        view.expand_action.click()
        self.assertTrue(view.folder_pane.isHidden())
        self.assertTrue(view.list_pane.isVisible())
        view.zoom.setValue(18)
        self.assertEqual(view.zoom_reset.text(), '150%')
        self.assertEqual(view.body.font().pointSize(), 18)
        view.zoom_reset.click()
        self.assertEqual(view.body.font().pointSize(), 12)
        QTest.keyClick(view.body, Qt.Key.Key_F1, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(view.ribbon.isHidden())
        self.assertTrue(view.new_email_button.isVisible())
        self.assertTrue(view.show_reply_editor('direction', thread, 'user@example.org'))
        self.addCleanup(view.hide_reply_editor)
        view.reply_body.setPlainText('Keep this reply')
        view._reset_layout()
        self.assertTrue(view.folder_pane.isVisible())
        self.assertEqual(view.reading_split.orientation(), Qt.Orientation.Horizontal)
        view.ribbon_tabs.setCurrentIndex(1)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            view.sync_all.click()
        self.assertEqual(view.reply_body.toPlainText(), 'Keep this reply')
        self.assertEqual(synced, ['direction', 'all'])
        self.assertEqual(view.current_thread_id, thread)

    def test_folder_commands_only_for_custom_folders(self):
        from PySide6.QtWidgets import QMessageBox
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_local_folders([dict(key='inbox', name='Inbox', system=True),
                                dict(key='user_a', name='Clients', system=False)])
        view.ribbon_tabs.setCurrentIndex(2)
        self.assertFalse(view.rename_folder.isEnabled())
        self.assertFalse(view.delete_folder.isEnabled())
        view.activate_local_folder('user_a')
        writes = []
        view.localRenameFolderRequested.connect(lambda *args: writes.append(args))
        view.localDeleteFolderRequested.connect(writes.append)
        with patch.object(QInputDialog, 'getText', return_value=('Sales', True)):
            view.rename_folder.click()
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            view.delete_folder.click()
        self.assertEqual(writes, [('user_a', 'Sales')])

    def test_address_book_stale_matches_and_duplicates(self):
        from desktop.enkyron_mail_workspace import RecipientPicker
        from PySide6.QtCore import Qt
        from unittest.mock import Mock
        app = QApplication.instance() or QApplication([])
        bridge = Mock()
        picker = RecipientPicker(None, bridge, 'BCC', ['FIRST@example.org'])
        self.addCleanup(picker.close)
        picker.show()
        def search(term):
            picker.query.setText(term)
            picker.timer.stop()
            picker._search()
            return bridge.call.call_args.kwargs['callback']
        first = search('first')
        second = search('second')
        data = dict(available=True, items=[dict(email=e+'@example.org') for e in
                                          ['first', 'second', 'SECOND', 'a,b']])
        first(data, None)
        self.assertEqual(picker.results.count(), 0)
        second(data, None)
        self.assertEqual(picker.results.count(), 2)
        self.assertFalse(picker.results.item(0).flags() & Qt.ItemFlag.ItemIsEnabled)
        picker.results.item(1).setCheckState(Qt.CheckState.Checked)
        search('third')(dict(available=True, items=[dict(email='third@example.org')]), None)
        picker.results.item(0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(list(picker.chosen.values()), ['second@example.org', 'third@example.org'])
        picker.clear.click()
        self.assertFalse(picker.add.isEnabled())

    def test_task_shortcuts(self):
        from desktop.enkyron_calendar_view import CalendarEntryDialog, TZ
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QPushButton
        from datetime import datetime, timedelta
        app = QApplication.instance() or QApplication([])
        task = CalendarEntryDialog(QDate.currentDate(), 'task')
        self.addCleanup(task.close)
        today = datetime.now(TZ).date()
        buttons = {b.text(): b for b in task.findChildren(QPushButton)}
        for name, days in [('Today', 0), ('Tomorrow', 1), ('Next Monday', 7-today.weekday())]:
            buttons[name].click()
            self.assertEqual(task.date_input.date().toPython(), today + timedelta(days=days))

    def test_rule_dialog_save_and_cancel(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QPushButton
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        key = 'user_' + 'a'*32
        view.set_local_folders([dict(key=key, name='Projects', system=False)])
        def click(name):
            dialog = app.activeModalWidget()
            next(b for b in dialog.findChildren(QPushButton) if b.text() == name).click()
        QTimer.singleShot(0, lambda: click('Save rules'))
        view._manage_rules('support', 'Project')
        QTimer.singleShot(0, lambda: click('Cancel'))
        view._manage_rules('direction', 'Other')
        self.assertEqual(view.inbox_rules(), [dict(mailbox='support', contains='Project', folder=key)])
        view.set_owner_mailboxes({})
        self.assertEqual(view.inbox_rules(), [])

    def reminder_fixture(self):
        from unittest.mock import Mock
        from desktop.enkyron_calendar_view import CalendarReminders, MailCalendarView
        from PySide6.QtCore import QSettings
        import tempfile
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        def create():
            calendar = MailCalendarView()
            self.addCleanup(calendar.close)
            self.addCleanup(calendar.close_editors)
            settings = QSettings(directory.name + '/reminders.ini', QSettings.Format.IniFormat)
            dialog = CalendarReminders(calendar, Mock(), settings)
            self.addCleanup(dialog.stop)
            return dialog
        return create

    def test_reminder_snooze_dismiss_restart_reschedule(self):
        from desktop.enkyron_calendar_view import datetime, timedelta, TZ
        app = QApplication.instance() or QApplication([])
        create = self.reminder_fixture()
        now = datetime.now(TZ).replace(microsecond=0)
        task = dict(id='one', title='Review proposal', due_at=(now-timedelta(hours=1)).isoformat())
        data = dict(events=[], tasks=[task, dict(task, id='two', completed_at=now.isoformat()),
                                     dict(task, id='three', due_at=None),
                                     dict(task, id='four', due_at=(now+timedelta(hours=3)).isoformat())])
        dialog = create()
        dialog.update_items(data, now)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.listing.count(), 1)
        dialog.snooze.click()
        dialog.stop()
        dialog = create()
        dialog.update_items(data, now + timedelta(minutes=8))
        self.assertFalse(dialog.active)
        dialog.update_items(data, now + timedelta(minutes=11))
        self.assertEqual(dialog.listing.count(), 1)
        dialog.dismiss.click()
        dialog.stop()
        dialog = create()
        dialog.update_items(data, now + timedelta(minutes=12))
        self.assertFalse(dialog.active)
        self.assertNotIn("completed_at", task)
        task['due_at'] = now.isoformat()
        dialog.update_items(data, now + timedelta(minutes=13))
        self.assertEqual(dialog.listing.count(), 1)
        dialog.open_button.click()
        self.assertTrue(dialog.calendar_view._dialogs[-1].isVisible())
        task['completed_at'] = now.isoformat()
        dialog.update_items(data, now + timedelta(minutes=14))
        self.assertFalse(dialog.active)
        dialog.bridge.call.assert_not_called()

    def test_reminder_window_and_late_callbacks(self):
        from desktop.enkyron_calendar_view import datetime, timedelta, TZ
        app = QApplication.instance() or QApplication([])
        dialog = self.reminder_fixture()()
        now = datetime.now(TZ)
        event = dict(id='call', title='Call', starts_at=(now+timedelta(minutes=14)).isoformat(),
                     ends_at=(now+timedelta(minutes=30)).isoformat())
        data = dict(tasks=[], events=[event, dict(event, id='later',
                    starts_at=(now+timedelta(minutes=18)).isoformat()),
                    dict(event, id='ended', ends_at=now.isoformat())])
        dialog.popups.setChecked(False)
        dialog.refresh()
        first = dialog.bridge.call.call_args.kwargs['callback']
        dialog.refresh()
        second = dialog.bridge.call.call_args.kwargs['callback']
        second(data, None)
        first(dict(tasks=[], events=[]), None)
        self.assertEqual(dialog.listing.count(), 1)
        self.assertFalse(dialog.isVisible())
        dialog.calendar_view.reminder_button.click()
        self.assertTrue(dialog.isVisible())
        dialog.resolve(60)
        self.assertEqual(dialog.listing.count(), 1)
        callback = dialog.bridge.call.call_args.kwargs['callback']
        callback(None, 'offline')
        self.assertIn('unavailable', dialog.status.text())
        dialog.refresh()
        callback = dialog.bridge.call.call_args.kwargs['callback']
        dialog.stop()
        callback(data, None)
        self.assertFalse(dialog.isVisible())
        self.assertFalse(dialog.timer.isActive())
        self.assertTrue(all(c.args == ('calendar-list',) for c in dialog.bridge.call.call_args_list))

    def test_color_and_quick_step_editor(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QComboBox, QCheckBox, QLineEdit, QPushButton
        app = QApplication.instance() or QApplication([])
        ident = '00000000-0000-0000-0000-000000000002'
        dest = 'user_' + 'b'*32
        def create():
            v = MailInboxView()
            self.addCleanup(v.close)
            v.set_owner_mailboxes({'mailboxes': [
                dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
            v.set_local_mode()
            v.set_local_labels([dict(id=ident, name='Priority, client')])
            v.set_local_folders([dict(key='inbox', name='Inbox'), dict(key=dest, name='Clients')])
            return v
        v = create()
        def edit():
            d = app.activeModalWidget()
            try:
                choice, category, folder = d.findChildren(QComboBox)
                category.setCurrentIndex(1)
                folder.setCurrentIndex(1)
                d.findChild(QLineEdit).setText('Important client')
                d.findChildren(QCheckBox)[0].setChecked(True)
                next(b for b in d.findChildren(QPushButton) if b.text() == 'Save').click()
            finally:
                if d.isVisible():
                    d.reject()
        QTimer.singleShot(0, edit)
        v.step_button.click()
        self.assertEqual(v.step_button.text(), 'Important client')
        v.set_category_color(ident, "Red")
        v = create()
        self.assertEqual(v._color(ident), "Red")
        thread = '00000000-0000-0000-0000-000000000001'
        row = dict(id=thread, mailbox='support', folder_key='inbox', subject='Review',
                   labels='Priority, client', category_ids=[ident])
        v.show_threads('all', [row], folder='inbox')
        item = v.thread_list.item(0)
        self.assertEqual(item.icon().pixmap(14,14).toImage().pixelColor(5,5).name(), '#ce394d')
        requests = []
        v.quickStepRequested.connect(requests.append)
        v.thread_list.setCurrentRow(0)
        v.show_messages('support', thread, [dict(row, text='Review')])
        v.show_reply_editor('support', thread, 'user@example.org')
        v.reply_body.setPlainText('Unsent')
        v.step_button.click()
        self.assertEqual(requests, [])
        self.assertEqual(v.reply_body.toPlainText(), 'Unsent')
        v.hide_reply_editor()
        v.step_button.click()
        v.step_button.click()
        self.assertEqual(requests, [dict(mailbox='support', thread_id=thread, source='inbox',
            quick_step=dict(label_id=ident, folder=dest, flagged=True))])
        v.set_owner_mailboxes({})
        self.assertFalse(v._steps())

    def test_step_change_delete_and_category_dialog(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        requested = []
        view.categoryRequested.connect(lambda *args: requested.append(args))

        def respond(action):
            d = app.activeModalWidget()
            try:
                combos = d.findChildren(QComboBox)
                if action == 'Create category':
                    d.findChild(QLineEdit).setText('Priority')
                    combos[1].setCurrentText('Purple')
                else:
                    combos[0].setCurrentIndex(1)
                    d.findChild(QLineEdit).setText('Follow up')
                next(b for b in d.findChildren(QPushButton) if b.text() == action).click()
            finally:
                if d.isVisible():
                    d.reject()
        QTimer.singleShot(0, lambda: respond('Create category'))
        view._categories()
        self.assertEqual(requested, [('Priority','Purple')])
        view.preferences.setValue(view._account_preferences() + 'steps',
                                  '[{"name":"Flag","flagged":true}]')
        for action, expected in [('Save', 'Follow up'), ('Delete', 'Quick Steps…')]:
            QTimer.singleShot(0, lambda: respond(action))
            view._edit_steps()
            self.assertEqual(view.step_button.text(), expected)
        self.assertEqual(view._steps(), [])

    def test_address_rules_priority_disable_and_edit(self):
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget, QPushButton
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        key = 'user_' + 'a'*32
        view.set_local_folders([dict(key=key, name='Projects', system=False)])
        def configure():
            dialog = app.activeModalWidget()
            try:
                buttons = {b.text():b for b in dialog.findChildren(QPushButton)}
                listing = dialog.findChild(QListWidget)
                field = dialog.findChildren(QComboBox)[1]
                buttons['Add rule'].click()
                field.setCurrentIndex(field.findData('domain'))
                buttons['Add rule'].click()
                buttons['Move up'].click()
                listing.item(0).setCheckState(Qt.CheckState.Unchecked)
                buttons['Edit'].click()
                dialog.findChild(QLineEdit).setText('example.net')
                buttons['Save rules'].click()
            finally:
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(0, configure)
        view._manage_rules('support', 'Project', 'Sales <sales@example.org>')
        self.assertEqual(view.inbox_rules(), [
            dict(mailbox='support',field='domain',contains='example.net',enabled=False,folder=key),
            dict(mailbox='support',field='sender',contains='sales@example.org',folder=key)])

    def test_rule_category_preview_and_history(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QComboBox, QPushButton, QListWidget
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_owner_mailboxes({'mailboxes': [
            dict(key=k, address=k+'@example.org') for k in ('direction', 'support')]})
        view.set_local_mode()
        category = '00000000-0000-0000-0000-000000000003'
        view.set_local_labels([dict(id=category, name='Priority')])
        calls, refreshed, seen = [], [], []
        class Bridge:
            def call(self, command, payload, callback):
                calls.append((command, payload))
                callback(dict(items=[dict(subject='Review')], token='preview', examined=3, applied=1), None)
        view.rule_bridge = Bridge()
        view.rulesApplied.connect(lambda: refreshed.append(True))

        def click(d, name):
            next(b for b in d.findChildren(QPushButton) if b.text() == name).click()

        def create():
            d = app.activeModalWidget()
            try:
                d.findChildren(QComboBox)[-1].setCurrentIndex(1)
                click(d, 'Save rules')
            finally:
                if d.isVisible():
                    d.reject()
        QTimer.singleShot(0, create)
        view._manage_rules('support', 'Review')
        rule = dict(mailbox='support', contains='Review', label_id=category, folder='')
        self.assertEqual(view.inbox_rules(), [rule])

        def inspect(apply=False):
            d = app.activeModalWidget()
            try:
                seen.append(d.findChild(QListWidget).item(0).text())
                if apply:
                    click(d, 'Apply to 1 conversation')
            finally:
                d.reject()
        for mode in ('cancel', 'apply', 'history'):
            QTimer.singleShot(0, lambda: inspect(mode == 'apply'))
            view._rule_review(view, 'support', None if mode == 'history' else rule)
        self.assertEqual([cmd for cmd, _ in calls], ['mail-rule-preview','mail-rule-preview',
                                                    'mail-rule-apply','mail-rule-history'])
        self.assertTrue(calls[2][1]['confirmed'])
        self.assertEqual(calls[2][1]['token'], 'preview')
        self.assertEqual(refreshed, [True])
        self.assertTrue(all('Review' in line for line in seen))

    def test_signatures_per_account_and_reply_settings(self):
        from desktop.enkyron_mail_workspace import MailSignatures, SignatureButton
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QComboBox, QTabBar, QPlainTextEdit, QPushButton, QCheckBox
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        def fill():
            dialog = app.activeModalWidget()
            try:
                account = dialog.findChild(QComboBox)
                tabs = dialog.findChild(QTabBar)
                from desktop.enkyron_mail_workspace import MailComposer
                body = dialog.findChild(MailComposer)
                auto = dialog.findChild(QCheckBox)
                body.setPlainText('Direction 📨')
                body.selectAll()
                body.toggle(1)
                auto.setChecked(True)
                tabs.setCurrentIndex(1)
                body.setPlainText('Short reply')
                auto.setChecked(True)
                account.setCurrentIndex(1)
                tabs.setCurrentIndex(0)
                body.setPlainText('Support team')
                auto.setChecked(True)
                next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Save signatures').click()
            finally:
                if dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(0, fill)
        view.signatures_button.click()
        self.assertEqual(MailSignatures.profile('direction', 'new'), ('Direction 📨', True))
        self.assertEqual(MailSignatures.profile('support', 'reply'), ('', False))
        from desktop.enkyron_mail_workspace import MailComposer
        rich = MailComposer()
        signature = SignatureButton(rich)
        signature.start('direction', 'new')
        self.assertEqual(rich.runs(), [[0, 12, 1, 0, 0, 0]])
        rich.insertPlainText('Hello')
        self.assertEqual(rich.runs(), [[7, 19, 1, 0, 0, 0]])
        body = QPlainTextEdit()
        button = SignatureButton(body)
        box = QComboBox()
        box.addItem('Direction', 'direction')
        box.addItem('Support', 'support')
        box.currentIndexChanged.connect(button.switch)
        button.start('direction', 'new')
        self.assertTrue(button.signature_only())
        body.insertPlainText('Hello 🐧')
        self.assertFalse(button.signature_only())
        button.click()
        self.assertEqual(body.toPlainText(), 'Hello 🐧\n\nDirection 📨')
        box.setCurrentIndex(1)
        self.assertEqual(body.toPlainText(), 'Hello 🐧\n\nSupport team')
        button.remove()
        self.assertEqual(body.toPlainText(), 'Hello 🐧')
        box.setCurrentIndex(0)
        self.assertEqual(body.toPlainText(), 'Hello 🐧')
        button.insert()
        self.assertEqual(body.toPlainText().count('Direction 📨'), 1)
        saved = body.toPlainText()
        button.start('direction', 'new', automatic=False)
        self.assertEqual(saved, body.toPlainText())
        body.setReadOnly(True)
        button.remove()
        self.assertEqual(saved, body.toPlainText())
        body.setReadOnly(False)
        body.setPlainText('\n\n' + MailSignatures.forward + '\nOriginal\n-- \nOther person')
        button.start('direction', 'reply')
        self.assertFalse(button.signature_only())
        self.assertIn('Short reply\n\n' + MailSignatures.forward, body.toPlainText())
        self.assertTrue(body.toPlainText().endswith('Other person'))

    def test_reply_signature_preserves_edited_text(self):
        from desktop.enkyron_mail_workspace import MailSignatures
        from PySide6.QtWidgets import QMessageBox
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.current_thread_mailbox = 'direction'
        view.current_thread_id = 'thread'
        with patch.object(MailSignatures, 'profile', return_value=('Kind regards', True)):
            view.show_reply_editor('direction', 'thread', 'a@example.org')
            self.assertTrue(view.reply_signature.signature_only())
            self.assertTrue(view._confirm_inline_reply_discard())
            view.reply_body.insertPlainText('My reply')
            view.show_reply_editor('direction', 'thread', 'a@example.org')
            self.assertEqual(view.reply_body.toPlainText(), 'My reply\n\nKind regards')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
                self.assertFalse(view._confirm_inline_reply_discard())
            view.hide_reply_editor()
            self.assertFalse(view.reply_body.toPlainText())

    def test_compose_styles_round_trip(self):
        from desktop.enkyron_mail_workspace import MailComposer
        app = QApplication.instance() or QApplication([])
        editor = MailComposer()
        editor.setPlainText('  Hi 📨\nNext  ')
        c = editor.textCursor()
        c.setPosition(2)
        c.setPosition(7, c.MoveMode.KeepAnchor)
        editor.setTextCursor(c)
        editor.toggles[0].click()
        editor.toggle(2)
        editor.toggle(4)
        editor.apply(1, 2)
        editor.apply(2, 4)
        editor.apply(3, 1)
        runs = [[0, 5, 7, 2, 4, 1]]
        self.assertEqual(editor.runs(), runs)
        text = editor.toPlainText().strip()
        self.assertTrue(editor.persist('example', 2, text, runs))
        restored = MailComposer()
        restored.setPlainText(text)
        restored.restore(dict(id='example', revision=1))
        self.assertEqual(restored.runs(), [])
        restored.restore(dict(id='example', revision=2))
        self.assertEqual(restored.runs(), runs)
        restored.selectAll()
        restored.clear_style()
        self.assertEqual(restored.runs(), [])
        restored.list_lines(True)
        self.assertEqual(restored.toPlainText(), '1. Hi 📨\n2. Next')
        restored.undo()
        self.assertEqual(restored.toPlainText(), text)

    def test_compose_link_and_plain_paste(self):
        from desktop.enkyron_mail_workspace import MailComposer, QMimeData
        app = QApplication.instance() or QApplication([])
        editor = MailComposer()
        mime = QMimeData()
        mime.setHtml('<b>hidden</b>')
        mime.setText('Hello ')
        editor.insertFromMimeData(mime)
        self.assertEqual(editor.runs(), [])
        address = 'https://example.org'
        with patch.object(QInputDialog, 'getText', return_value=(address, True)):
            editor.link()
        self.assertEqual(editor.toPlainText(), 'Hello ' + address)
        self.assertEqual(editor.runs(), [[6, 6 + len(address), 4, 0, 0, 1]])

    def test_embedded_logo_draft_restore_and_preview(self):
        from desktop.enkyron_mail_workspace import MailComposer, QUrl, QTextDocument
        app = QApplication.instance() or QApplication([])
        editor = MailComposer()
        editor.insertPlainText('Team 📨')
        editor.add_picture(True)
        text = editor.toPlainText()
        self.assertEqual(text, 'Team 📨\n\ufffc')
        runs = editor.runs()
        self.assertEqual(runs[0][:3], [8, 9, 'png'])
        self.assertTrue(editor.persist('photo', 2, text, runs))
        restored = MailComposer()
        restored.setPlainText(text)
        self.assertFalse(restored.complete())
        restored.restore(dict(id='photo', revision=2))
        self.assertEqual(restored.runs(), runs)
        self.assertTrue(restored.complete())
        restored.selectAll()
        restored.clear_style()
        self.assertEqual(restored.runs(), runs)
        preview = MailComposer.preview({'html':'<img src="cid:test">',
            'attachments':[{'content_id':'test','content':runs[0][3]}]})
        image = preview.document().resource(QTextDocument.ResourceType.ImageResource, QUrl('cid:test'))
        self.assertFalse(image.isNull())
        self.assertLessEqual(image.height(), 80)

    def test_inline_reply_styles_and_picture(self):
        from desktop.enkyron_mail_workspace import MailSignatures
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.current_thread_mailbox = 'support'
        view.current_thread_id = 'thread'
        view.show_reply_editor('support','thread','client@example.org')
        self.addCleanup(view.hide_reply_editor)
        self.assertFalse(view.reply_body.bar.isHidden())
        view.reply_body.insertPlainText('Reply')
        view.reply_body.add_picture(True)
        self.assertTrue(view.reply_body.complete())
        self.assertEqual(view.reply_body.runs()[0][2], 'png')

    def test_compose_toolbar_wrap_and_expand(self):
        from desktop.enkyron_mail_workspace import MailComposer, QToolButton
        app = QApplication.instance() or QApplication([])
        editor = MailComposer()
        bar = editor.bar
        self.addCleanup(bar.close)
        bar.show()
        for width in (1000, 430, 1000):
            bar.resize(width, 180)
            app.processEvents()
            self.assertEqual(bar.width(), width)
            self.assertEqual(max(bar.arrangement) == 0, width == 1000)
            for button in bar.findChildren(QToolButton):
                self.assertGreaterEqual(button.width(), button.sizeHint().width())
                self.assertLessEqual(button.mapTo(bar, button.rect().topRight()).x(), width)

    def test_conversation_visual_state_and_folders(self):
        from desktop.enkyron_mail_workspace import ConversationDelegate, _sender_badge
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        view.resize(1200, 700)
        view.show()
        thread = '12345678-1234-4321-8000-123456789abc'
        row = dict(id=thread, mailbox='support', subject='Planning', unread=True,
                   sender='Ada Lima <ada@example.org>', labels='Project', category_ids=['a'])
        view.show_threads('all',[row], folder='inbox')
        entry = view.thread_list.item(0)
        role = ConversationDelegate.role
        self.assertEqual(_sender_badge(row['sender'])[0], 'AL')
        self.assertEqual(entry.data(role)[0], 'Ada Lima')
        self.assertEqual(entry.data(role)[4], 'Project')
        self.assertFalse(entry.icon().isNull())
        self.assertTrue(entry.data(role + 1))
        self.assertFalse(entry.data(role + 2))
        view.thread_list.setCurrentRow(0)
        view.apply_local_flag_status('support',thread,True)
        view.apply_local_read_status('support',thread,False)
        self.assertFalse(entry.data(role + 1))
        self.assertTrue(entry.data(role + 2))
        self.assertIn('Planning',entry.text())
        self.assertFalse(view.folder_tree.topLevelItem(0).icon(0).isNull())
        for width in (220, 385):
            view.reading_split.setSizes([width,650])
            app.processEvents()
            self.assertFalse(view.thread_list.grab().isNull())
        self.assertEqual(view.current_thread_id,thread)

    def test_empty_reader_and_safe_initials(self):
        from desktop.enkyron_mail_workspace import format_mail_message_cards
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        view.show_threads('all',[],folder='inbox')
        view.set_inbox_status('Sync paused')
        self.assertEqual(view.reader_empty_text.text(), 'No saved conversations in Inbox')
        self.assertEqual(view.sync_note.toolTip(),'Sync paused')
        cards = format_mail_message_cards([{'from':'<img src="bad">','text':'<private>'}])
        self.assertNotIn('<img', cards)
        self.assertIn('&lt;private&gt;',cards)

    def test_delivery_notice_verified_only_and_stale_callbacks(self):
        from unittest.mock import Mock
        from desktop.enkyron import EnkyronWindow
        from desktop.enkyron_mail_workspace import DeliveryNotice
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        view, rows = self._hover_view()
        view.activate_local_folder("sent")
        records = [dict(draft_id=row['id'], mailbox_key=row['mailbox'], outcome='accepted',
                        recipient_email='test@example.org', subject='Test',
                        provider_message_id=row['id']) for row in rows]
        view.show_local_records("sent", records)
        view.thread_list.setCurrentRow(0)
        view.show_local_record_preview("sent", 0, "Sample", "To: test@example.org")
        notice = view.delivery_notice
        self.assertTrue(notice.isHidden())
        owner = Mock(mail_sent_items=records, mail_sent_verifying=False,
                     mail_sent_generation=1, mail_sent_verified_rows=set(),
                     mail_sent_table=QTableWidget(2, 4), mail_inbox=view)
        owner.mail_sent_table.setItem(0, 3, QTableWidgetItem())

        def request():
            owner.mail_sent_verification_queue = [0]
            owner.mail_sent_verified_rows.clear()
            EnkyronWindow._verify_next_sent_mail(owner)
            self.assertEqual(owner.bridge.call.call_args.args,
                             ('mail-provider-status', records[0]['draft_id']))
            return owner.bridge.call.call_args.kwargs['callback']

        provider = records[0]['provider_message_id']
        def respond(event, ident=provider):
            request()(dict(verified=True, last_event=event, provider_message_id=ident), None)

        for event in DeliveryNotice.guidance:
            respond(event)
            self.assertTrue(notice.isVisible())
            self.assertTrue(notice.note.text())
        respond('bounced')
        self.assertIn("See Details", notice.note.text())
        with patch('desktop.enkyron_mail_workspace.QGuiApplication') as gui, \
                patch('desktop.enkyron_mail_workspace.QDesktopServices') as desktop:
            desktop.openUrl.assert_not_called()
            notice.copy_id.click()
            gui.clipboard.return_value.setText.assert_called_once_with(provider)
            notice.dashboard.click()
            self.assertEqual(desktop.openUrl.call_args.args[0].toString(), 'https://resend.com/emails')
        respond('bounced', records[1]['provider_message_id'])
        self.assertTrue(notice.isHidden())
        self.assertEqual(view.delivery_badge.text(), 'Delivery unverified')
        respond('delivery_delayed')
        self.assertEqual(view.delivery_badge.text(), 'Delivery delayed')
        respond('delivered')
        self.assertTrue(notice.isHidden())
        self.assertFalse(notice.provider_id)
        callback = request()
        view.thread_list.setCurrentRow(1)
        view.show_local_record_preview("sent", 1, "Other", "To: other@example.org")
        callback(dict(verified=True, last_event='bounced', provider_message_id=provider), None)
        self.assertTrue(notice.isHidden())
        self.assertEqual(view.body.toPlainText(), "Other")
        view.thread_list.setCurrentRow(0)
        view.show_local_record_preview("sent", 0, "Sample", "To: test@example.org")
        self.assertEqual(notice.provider_id, provider)
        callback = request()
        owner.mail_sent_generation += 1
        callback(dict(verified=True, last_event='delivered', provider_message_id=provider), None)
        self.assertEqual(notice.provider_id, provider)
        view.activate_local_folder("inbox")
        self.assertTrue(notice.isHidden())
        self.assertFalse(notice.provider_id)

    def test_older_sent_lookup_uses_current_record_and_serial_queue(self):
        from unittest.mock import Mock
        from desktop.enkyron import EnkyronWindow
        item = dict(provider_message_id="test", draft_id="local")
        owner = Mock(mail_sent_items=[{} for _ in range(15)] + [item],
                     mail_sent_verified_rows=set(), _verifying_sent_row=None,
                     mail_sent_verification_queue=[1, 2])
        check = EnkyronWindow._prioritize_sent_check
        check(owner, 15, dict(item))
        owner._verify_next_sent_mail.assert_not_called()
        check(owner, 15, item)
        self.assertEqual(owner.mail_sent_verification_queue, [15, 1, 2])
        owner._verifying_sent_row = 15
        check(owner, 15, item)
        owner._verifying_sent_row = None
        owner.mail_sent_verified_rows.add(15)
        check(owner, 15, item)
        owner._verify_next_sent_mail.assert_called_once_with()

    def test_sent_reply_notice_bound_to_latest_submission(self):
        view, rows = self._hover_view()
        view.activate_local_folder("sent")
        thread = rows[0]['id']
        sent = dict(mailbox_key='direction', reply_thread_id=thread, outcome='accepted',
                    provider_message_id='invalid', _delivery_event='failed')
        view.show_local_records('sent', [sent], conversations=[dict(rows[0], folder_key='sent')])
        view.thread_list.setCurrentRow(0)
        self.assertTrue(view.show_messages('direction', thread, [dict(text='Reply')]))
        self.assertTrue(view.delivery_notice.isVisible())
        self.assertTrue(view.delivery_notice.copy_id.isHidden())
        sent['_delivery_event'] = 'delivered'
        self.assertTrue(view.update_local_sent_delivery(0, 'Delivered'))
        self.assertTrue(view.delivery_notice.isHidden())
        view.show_local_records('sent', [sent])
        view.thread_list.setCurrentRow(0)
        sent['_delivery_event'] = 'suppressed'
        self.assertTrue(view.show_local_sent_conversation(
            0, 'direction', thread, [dict(text='Request'), dict(text='Reply')]))
        self.assertIn('suppression', view.delivery_notice.note.text())

    def test_sent_badge_follows_verification_not_selection_order(self):
        from desktop.enkyron_mail_workspace import ConversationDelegate, MailComposer
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        view.activate_local_folder('sent')
        records = [dict(draft_id=str(i), mailbox_key='direction', outcome='accepted',
                        recipient_email='test@example.org', subject='Review') for i in range(2)]
        view.show_local_records('sent',records)
        view.thread_list.setCurrentRow(0)
        editor = MailComposer()
        editor.insertPlainText('<literal>')
        editor.add_picture(True)
        text = editor.toPlainText()
        self.assertTrue(editor.persist('0', 1, text, editor.runs()))
        view.show_local_record_preview('sent', 0, text, 'To: test@example.org', dict(id='0',revision=1))
        self.assertEqual(view.body.toPlainText(), text)
        self.assertFalse(view.body.allow_remote_images)
        self.assertEqual(view.delivery_badge.text(),'Submitted to Resend')
        records[1]['_delivery_event'] = 'bounced'
        view.update_local_sent_delivery(1,'× Bounced')
        self.assertEqual(view.delivery_badge.text(),'Submitted to Resend')
        records[0]['_delivery_event'] = 'delivered'
        view.update_local_sent_delivery(0,'✓ Delivered')
        self.assertEqual(view.delivery_badge.text(),'✓ Delivered')
        self.assertEqual(view.thread_list.item(0).data(ConversationDelegate.role)[3],'✓ Delivered')
        view.thread_list.setCurrentRow(1)
        self.assertTrue(view.delivery_badge.isHidden())
        view.show_local_record_preview('sent', 1, text, 'To: test@example.org', dict(id='0',revision=2))
        self.assertEqual(view.delivery_badge.text(),'× Bounced')
        self.assertEqual(view.body.toPlainText(), '<literal>\n[Image]')

    def test_paging_controls_only_for_multiple_pages(self):
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        pages = []
        view.localPageRequested.connect(pages.append)
        view.show_threads('all', [], True)
        self.assertFalse(view.local_later_button.isHidden())
        self.assertFalse(view.local_earlier_button.isEnabled())
        view.local_later_button.click()
        view.show_threads('all', [], False, page=1)
        self.assertFalse(view.local_earlier_button.isHidden())
        view.local_earlier_button.click()
        self.assertEqual(pages, [1, 0])
        view.show_threads('all', [], False)
        self.assertTrue(view.local_earlier_button.isHidden())
        self.assertTrue(view.local_later_button.isHidden())

    def test_preview_layout_and_initials_preserve_selection(self):
        from desktop.enkyron_mail_workspace import ConversationDelegate
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        view.resize(1100,600)
        view.show()
        data = dict(id='12345678-1234-4321-8000-123456789abc', mailbox='support',
                    subject='Planning', unread=True, preview='Hello 📨\n' + 'request ' * 40)
        view.show_threads('all',[data],folder='inbox')
        view.thread_list.setCurrentRow(0)
        entry = view.thread_list.item(0)
        self.assertNotIn('request', entry.text())
        self.assertLessEqual(len(entry.data(ConversationDelegate.role+4)),240)
        sizes = []
        for n in range(3):
            view.preview_lines.setCurrentIndex(n)
            app.processEvents()
            sizes.append(view.thread_list.sizeHintForRow(0))
            self.assertFalse(view.thread_list.grab().isNull())
        self.assertLess(sizes[0],sizes[1])
        self.assertLess(sizes[1],sizes[2])
        view.show_initials.setChecked(False)
        self.assertIs(view.thread_list.currentItem(), entry)
        self.assertTrue(entry.data(ConversationDelegate.role+1))
        view.preferences.sync()
        other = MailInboxView()
        self.addCleanup(other.close)
        other.set_local_mode()
        self.assertFalse(other.conversation_delegate.show_initials)
        self.assertEqual(other.conversation_delegate.preview_lines, 2)
        other._reset_layout()
        self.assertTrue(other.conversation_delegate.show_initials)
        self.assertEqual(other.conversation_delegate.preview_lines, 1)

    def test_sent_read_error_is_not_an_empty_folder(self):
        app = QApplication.instance() or QApplication([])
        view = MailInboxView()
        self.addCleanup(view.close)
        view.set_local_mode()
        view.set_owner_mailboxes({'mailboxes':[dict(key=k,address=k+'@example.org') for k in ('direction','support')]})
        view.activate_local_folder('sent')
        view.sent_load_failed()
        self.assertIn('Could not load Sent', view.reader_empty_text.text())
        self.assertNotIn('0 conversation', view.count.text())
        reloads = []
        view.localPageRequested.connect(reloads.append)
        view.retry_sent.click()
        self.assertEqual(reloads,[0])
        records = [dict(draft_id=str(i),mailbox_key='support',recipient_email='person@example.org',
                        subject='Saved mail '+str(i),outcome='accepted') for i in range(84)]
        view.show_local_records('sent',records)
        self.assertEqual(view.thread_list.count(),84)
        self.assertTrue(view.retry_sent.isHidden())
        view.activate_local_folder('inbox')
        view.sent_load_failed()
        self.assertTrue(view.retry_sent.isHidden())
        view.activate_local_folder('sent')
        view.show_local_records('sent',[])
        self.assertIn('No sent mail',view.reader_empty_text.text())
