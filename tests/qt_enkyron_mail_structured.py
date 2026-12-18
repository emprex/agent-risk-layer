"""Real offscreen Qt tests for the shared composer, no database or provider."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
TEMP = tempfile.TemporaryDirectory(prefix='enkyron-l04-test-')
os.environ['XDG_CONFIG_HOME'] = TEMP.name
os.environ['XDG_DATA_HOME'] = TEMP.name
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QSettings, Qt
from PySide6.QtGui import QFont, QGuiApplication, QTextCharFormat, QTextCursor, QTextTable
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from desktop.enkyron_mail_workspace import MailComposer, SignatureButton
from desktop.enkyron_mail_document import insert_document_png
from desktop.enkyron_mail_format import validate_runs

APP = QApplication.instance() or QApplication([])
PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNQcGj4DwADRAHgMqq/hAAAAABJRU5ErkJggg=='
KEY = '11111111-2222-4333-8444-555555555555'


def drain_deferred_deletes():
    # unittest has no QApplication.exec() loop. processEvents alone does not
    # deliver DeferredDelete, so explicitly finish the native object lifetime.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    APP.processEvents()


def tearDownModule():
    # The offscreen clipboard owns the QMimeData handed to it. Release that
    # native object while Python and QApplication are both still alive.
    QGuiApplication.clipboard().clear()
    drain_deferred_deletes()


def tables(editor):
    return [frame for frame in editor.document().rootFrame().childFrames() if isinstance(frame, QTextTable)]


def fill(table, values):
    for row, cells in enumerate(values):
        for column, value in enumerate(cells):
            table.cellAt(row, column).firstCursorPosition().insertText(value)


class StructuredComposerTests(unittest.TestCase):
    def setUp(self):
        QSettings('AgentRiskLayer', 'ENKYRON').clear()
        self.editors = []

    def editor(self, text=''):
        editor = MailComposer()
        editor.setPlainText(text)
        self.editors.append(editor)
        return editor

    def tearDown(self):
        QGuiApplication.clipboard().clear()
        for editor in self.editors:
            editor.set_spell_language(None)
            if editor._spell_process is not None:
                editor._spell_process.kill()
                editor._spell_process.waitForFinished(3000)
            # In the application this toolbar belongs to the compose window's
            # layout. Standalone test editors have no such owning window.
            editor.bar.close()
            editor.bar.deleteLater()
            editor.close()
            editor.deleteLater()
        drain_deferred_deletes()
        self.editors.clear()

    def roundtrip(self, editor):
        self.assertTrue(editor.complete(), editor.toolTip())
        text, runs = editor.toPlainText().strip(), editor.runs()
        clone = self.editor(text)
        clone.apply_runs(json.loads(json.dumps(runs)))
        self.assertEqual(clone.toPlainText().strip(), text)
        self.assertEqual(clone.runs(), runs)
        self.assertTrue(clone.complete(), clone.toolTip())
        return clone

    def test_native_table_insert_edit_undo_roundtrip(self):
        editor = self.editor()
        self.assertTrue(editor.create_table(2, 2))
        table = tables(editor)[0]
        fill(table, [['Product', 'Amount'], ['Audit', '42']])
        self.assertEqual(editor.toPlainText(), '| Product | Amount |\n| Audit | 42 |')
        self.assertEqual(len(tables(self.roundtrip(editor))), 1)
        editor.setTextCursor(table.cellAt(0, 0).firstCursorPosition())
        before = editor.toPlainText()
        editor.edit_table('row-after')
        self.assertEqual(table.rows(), 3)
        editor.undo()
        self.assertEqual(editor.toPlainText(), before)
        editor.redo()
        self.assertEqual(tables(editor)[0].rows(), 3)
        self.roundtrip(editor)

    def test_column_operations_and_deletion(self):
        editor = self.editor(); editor.create_table(2, 2)
        fill(tables(editor)[0], [['A', 'B'], ['C', 'D']])
        editor.edit_table('column-after')
        self.assertEqual(tables(editor)[0].columns(), 3)
        editor.edit_table('column-delete')
        self.assertEqual(tables(editor)[0].columns(), 2)
        self.roundtrip(editor)
        editor.edit_table('delete')
        self.assertEqual(tables(editor), [])
        editor.undo()
        self.assertEqual(len(tables(editor)), 1)

    def test_two_tables_with_paragraphs_unicode_and_blank_cells(self):
        editor = self.editor('Before\n')
        cursor = editor.textCursor(); cursor.movePosition(QTextCursor.MoveOperation.End); editor.setTextCursor(cursor)
        editor.create_table(2, 2)
        fill(tables(editor)[0], [['', 'caf\u00e9\n\U0001f680'], ['', '']])
        cursor = editor.textCursor(); cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText('\nBetween\n'); editor.setTextCursor(cursor)
        editor.create_table(1, 1); fill(tables(editor)[1], [['\u4e2d\u6587']])
        cursor = editor.textCursor(); cursor.movePosition(QTextCursor.MoveOperation.End); cursor.insertText('\nAfter')
        clone = self.roundtrip(editor)
        self.assertEqual(len(tables(clone)), 2)

    def test_native_table_at_middle_of_paragraph_keeps_text(self):
        editor = self.editor('BeforeAfter')
        cursor = editor.textCursor(); cursor.setPosition(6); editor.setTextCursor(cursor)
        editor.create_table(1, 1); fill(tables(editor)[0], [['Cell']])
        self.assertIn('Before', editor.toPlainText()); self.assertIn('After', editor.toPlainText())
        self.roundtrip(editor)

    def test_multiline_cell_style_link_and_image_roundtrip(self):
        editor = self.editor(); editor.create_table(1, 2)
        table = tables(editor)[0]
        cursor = table.cellAt(0, 0).firstCursorPosition()
        fmt = QTextCharFormat(); fmt.setFontWeight(QFont.Weight.Bold)
        cursor.insertText('Bold\n', fmt)
        editor.setTextCursor(cursor); editor.set_named_link('Site', 'https://example.invalid/?a=1&b=2')
        cursor = table.cellAt(0, 1).firstCursorPosition()
        insert_document_png(editor.document(), editor.pictures, cursor, PNG)
        clone = self.roundtrip(editor)
        self.assertEqual(validate_runs(clone.toPlainText(), clone.runs()).images, 1)
        self.assertIn('link', json.dumps(clone.runs()))

    def test_link_edit_remove_undo_keeps_text_style(self):
        editor = self.editor('Bold Site')
        cursor = editor.textCursor(); cursor.setPosition(5); cursor.setPosition(9, QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat(); fmt.setFontWeight(QFont.Weight.Bold); cursor.mergeCharFormat(fmt)
        editor.set_named_link('Site', 'https://example.invalid/a', cursor)
        cursor = editor.textCursor(); cursor.setPosition(6); editor.setTextCursor(cursor)
        editor.set_named_link('Site', 'https://example.invalid/b')
        self.assertEqual(editor.toPlainText(), 'Bold Site')
        self.assertIn('https://example.invalid/b', json.dumps(editor.runs()))
        cursor.setPosition(6); editor.remove_named_link(cursor)
        self.assertNotIn('link', json.dumps(editor.runs()))
        editor.undo()
        self.assertIn('https://example.invalid/b', json.dumps(editor.runs()))
        self.roundtrip(editor)

    def test_unlink_literal_https_url_does_not_reactivate_legacy_link(self):
        editor = self.editor()
        editor.set_named_link('https://example.invalid', 'https://example.invalid')
        cursor = editor.textCursor(); cursor.setPosition(4)
        editor.remove_named_link(cursor)
        self.assertNotIn('link', json.dumps(editor.runs()))
        self.assertTrue(all(not (row[2] & 4) for row in editor.runs()))

    def test_failed_restore_is_atomic(self):
        editor = self.editor('Original')
        before = editor.toHtml()
        with self.assertRaises(ValueError):
            editor.apply_runs([[0, 4, 1, 0, 0, 0], [4, 99, 1, 0, 0, 0]])
        self.assertEqual(editor.toHtml(), before)
        with self.assertRaises(ValueError):
            editor.apply_runs([[0, 8, 'table', [[{'text': 'Different', 'runs': []}]]]])
        self.assertEqual(editor.toHtml(), before)

    def test_settings_revision_and_digest_guard(self):
        editor = self.editor(); editor.create_table(1, 1); fill(tables(editor)[0], [['Saved']])
        text, runs = editor.toPlainText().strip(), editor.runs()
        self.assertTrue(editor.persist(KEY, 3, text, runs))
        reopened = self.editor(text); reopened.restore({'id': KEY, 'revision': 3})
        self.assertEqual(reopened.runs(), runs); self.assertEqual(len(tables(reopened)), 1)
        stale = self.editor(text); stale.restore({'id': KEY, 'revision': 4})
        self.assertEqual(stale.toPlainText(), text); self.assertFalse(stale.complete())
        self.assertEqual(tables(stale), [])
        modified = self.editor(text + ' changed'); modified.restore({'id': KEY, 'revision': 3})
        self.assertFalse(modified.complete()); self.assertEqual(tables(modified), [])

    def test_explicit_plain_text_recovery_keeps_visible_content(self):
        editor = self.editor('Visible \ufffc')
        editor._formatting_restore_error = 'Unavailable sidecar'
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            editor.discard_unavailable_formatting()
        self.assertFalse(editor.complete())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            editor.discard_unavailable_formatting()
        self.assertEqual(editor.toPlainText(), 'Visible [Image unavailable]')
        self.assertTrue(editor.complete())

    def test_rich_paste_is_safe_and_keeps_table_structure(self):
        editor = self.editor()
        mime = QMimeData()
        mime.setText('Fallback complete text')
        mime.setHtml('<p style="font-weight:bold;color:#1565c0">caf\u00e9 \U0001f680</p><table><tr><td>A</td><td><a href="https://example.invalid">Site</a></td></tr></table><script>bad()</script><img src="https://bad.invalid/tracker" alt="logo">')
        QGuiApplication.clipboard().setMimeData(mime)
        editor.paste_supported()
        self.assertEqual(len(tables(editor)), 1)
        self.assertNotIn('bad()', editor.toPlainText()); self.assertNotIn('tracker', editor.toHtml())
        self.assertIn('caf\u00e9 \U0001f680', editor.toPlainText())
        self.roundtrip(editor)
        editor.undo(); self.assertEqual(editor.toPlainText(), '')

    def test_unsupported_paste_keeps_complete_plain_text(self):
        editor = self.editor()
        mime = QMimeData(); text = 'All \u4e2d\u6587 text including tail'
        mime.setText(text); mime.setHtml('<table><tr><td colspan="2">Partial</td></tr></table>')
        QGuiApplication.clipboard().setMimeData(mime); editor.paste_supported()
        self.assertEqual(editor.toPlainText(), text)

    def test_read_only_and_plain_mode_refuse_structured_actions(self):
        editor = self.editor('Untouched'); editor.setReadOnly(True)
        self.assertFalse(editor.create_table(1, 1)); self.assertFalse(editor.set_named_link('New', 'https://example.invalid'))
        self.assertEqual(editor.toPlainText(), 'Untouched')
        editor.setReadOnly(False); editor.rich_enabled = False
        self.assertFalse(editor.create_table(1, 1)); self.assertFalse(editor.set_named_link('New', 'https://example.invalid'))

    def test_table_bounds_and_keyboard_cannot_add_row_21(self):
        editor = self.editor(); editor.create_table(20, 1)
        table = tables(editor)[0]; editor.setTextCursor(table.cellAt(19, 0).firstCursorPosition())
        with self.assertRaises(ValueError): editor.edit_table('row-after')
        QTest.keyClick(editor, Qt.Key.Key_Tab)
        self.assertEqual(tables(editor)[0].rows(), 20)
        self.assertIsNone(editor.textCursor().currentTable())

    def test_clear_style_preserves_inline_image_and_undo(self):
        editor = self.editor('Bold ')
        cursor = editor.textCursor(); cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextCharFormat(); fmt.setFontWeight(QFont.Weight.Bold); cursor.mergeCharFormat(fmt)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        insert_document_png(editor.document(), editor.pictures, cursor, PNG)
        cursor.select(QTextCursor.SelectionType.Document); editor.setTextCursor(cursor)
        before = editor.runs(); editor.clear_style()
        self.assertEqual(validate_runs(editor.toPlainText().strip(), editor.runs()).images, 1)
        editor.undo(); self.assertEqual(editor.runs(), before)

    def test_signature_uses_native_positions_after_table(self):
        prefs = QSettings('AgentRiskLayer', 'ENKYRON')
        key = 'Mail/Signatures/direction/new/'
        prefs.setValue(key + 'text', 'Name\nCompany'); prefs.setValue(key + 'auto', False)
        editor = self.editor(); editor.create_table(1, 1); fill(tables(editor)[0], [['Cell']])
        button = SignatureButton(editor); button.start('direction', 'new', automatic=False)
        self.assertTrue(button._replace('Name\nCompany'))
        self.assertEqual(len(tables(editor)), 1)
        self.assertIn('Name\nCompany', editor.toPlainText())
        self.assertEqual(tables(editor)[0].cellAt(0, 0).firstCursorPosition().block().text(), 'Cell')
        self.assertTrue(button._replace('Changed\nCompany'))
        self.assertNotIn('Name\nCompany', editor.toPlainText())
        self.roundtrip(editor)

    def test_spelling_marks_do_not_modify_wire_format(self):
        editor = self.editor(); editor.create_table(1, 1); fill(tables(editor)[0], [['mispelled']])
        before = (editor.toPlainText(), editor.runs())
        editor._show_spelling_marks({'mispelled'})
        self.assertEqual(len(editor.extraSelections()), 1)
        self.assertEqual((editor.toPlainText(), editor.runs()), before)
        editor.set_spell_language(None); self.assertEqual(editor.extraSelections(), [])

    def test_cpp_snapshot_roundtrip_through_node_renderer_and_preview(self):
        editor = self.editor(); editor.create_table(1, 2)
        fill(tables(editor)[0], [['One', 'Two']]); self.roundtrip(editor)
        code = "import {mailPresentation} from './desktop/enkyron-mail-professional-payload.mjs';let s='';for await(const c of process.stdin)s+=c;const x=JSON.parse(s);console.log(JSON.stringify(mailPresentation(x.text,x.runs)));"
        result = subprocess.run(['node', '--input-type=module', '-e', code],
            input=json.dumps({'text': editor.toPlainText().strip(), 'runs': editor.runs()}),
            text=True, capture_output=True, check=True, timeout=10,
            cwd=Path(__file__).resolve().parents[1])
        payload = json.loads(result.stdout)
        self.assertIn('<table ', payload['html'])
        preview = MailComposer.preview(payload)
        self.assertEqual(len([x for x in preview.document().rootFrame().childFrames() if isinstance(x, QTextTable)]), 1)
        preview.deleteLater()


if __name__ == '__main__':
    unittest.main(verbosity=2)
