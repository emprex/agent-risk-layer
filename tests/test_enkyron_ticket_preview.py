import unittest
from types import SimpleNamespace
from unittest.mock import Mock

try:
    from desktop.enkyron_ticket_files import readable, refresh_count
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    raise unittest.SkipTest('Qt unavailable') from error


class TicketPreview(unittest.TestCase):
    def test_html_is_only_text(self):
        raw = (b'<style>CSS</style><script>JS</script><h1>Title</h1>'
               b'<img src="https://example.invalid/pixel"><p>A &amp; B</p>')
        self.assertEqual(readable(raw, '.html').split(), ['Title', 'A', '&', 'B'])

    def test_plain_text_preserves_literal_markup(self):
        self.assertEqual(readable(b'<b>literal</b>', '.txt'), '<b>literal</b>')

    def test_count_ignores_previous_ticket(self):
        owner = SimpleNamespace(current_id='first', bridge=Mock(), ticket_documents_button=Mock())
        refresh_count(owner, 'first')
        owner.current_id = 'second'
        owner.bridge.call.call_args.kwargs['callback']({'items': [{}]}, None)
        owner.ticket_documents_button.setText.assert_not_called()
