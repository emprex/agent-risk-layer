"""Regression for the public signature insertion action after native tables."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox
from desktop.enkyron_mail_workspace import MailComposer, SignatureButton
from qt_enkyron_mail_structured import APP, fill, tables, drain_deferred_deletes


class SignatureCursorTests(unittest.TestCase):
    def test_insert_saved_signature_places_cursor_after_native_content(self):
        prefs = QSettings('AgentRiskLayer', 'ENKYRON')
        key = 'Mail/Signatures/direction/new/'
        prefs.setValue(key + 'text', 'Synthetic name\nSynthetic company')
        prefs.setValue(key + 'auto', False)
        prefs.sync()
        editor = MailComposer()
        try:
            editor.create_table(1, 2)
            fill(tables(editor)[0], [['Cell A', 'Cell B']])
            button = SignatureButton(editor)
            button.start('direction', 'new', automatic=False)
            # Unexpected interactive paths fail immediately rather than hanging
            # a headless runner. Successful insertion must need no dialog.
            with patch.object(QMessageBox, 'information', side_effect=AssertionError('Unexpected signature information dialog')), \
                 patch.object(QMessageBox, 'warning', side_effect=AssertionError('Unexpected signature warning dialog')), \
                 patch.object(button, '_settings', side_effect=AssertionError('Configured signature was not found')):
                button._insert_saved('direction', 'new')
                self.assertIn('Synthetic name\nSynthetic company', editor.toPlainText())
                self.assertIsNone(editor.textCursor().currentTable())
                self.assertTrue(editor.textCursor().atEnd())
                before = editor.toPlainText()
                button._insert_saved('direction', 'new')
                self.assertEqual(editor.toPlainText(), before)
                self.assertTrue(editor.complete())
        finally:
            editor.bar.deleteLater()
            editor.deleteLater()
            drain_deferred_deletes()
            prefs.remove('Mail/Signatures/direction/new')


if __name__ == '__main__':
    unittest.main()
