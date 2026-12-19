"""L04 pure validation and clipboard tests. No Qt, services or personal data."""
import copy
from html.parser import HTMLParser
import unittest
from desktop.enkyron_mail_format import (
    MAX_BODY, table_plain_text, validate_runs, validate_mail_link,
    safe_compose_html, utf16_length, utf16_slice,
)


def cell(text, runs=None):
    return {"text": text, "runs": runs or []}


def table(rows):
    text = table_plain_text(rows)
    return text, [[0, utf16_length(text), "table", rows]]


class TextReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = ""
        self.tags = []
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
    def handle_data(self, value):
        self.text += value


class MailFormatTests(unittest.TestCase):
    def test_legacy_styles(self):
        stats = validate_runs("Bold plain", [[0, 4, 1, 1, 3, 1]])
        self.assertEqual((stats.runs, stats.images, stats.tables), (1, 0, 0))
        self.assertEqual(validate_runs("plain", []).runs, 0)

    def test_exact_table_unicode_and_empty_edges(self):
        text, runs = table([[cell(""), cell("")], [cell("caf\u00e9\n\U0001f680"), cell("a | b")]])
        before = copy.deepcopy(runs)
        stats = validate_runs(text, runs)
        self.assertEqual(text, text.strip())
        self.assertEqual((stats.tables, stats.cells), (1, 4))
        self.assertEqual(runs, before)

    def test_rejects_changed_text_and_unknown_cell_fields(self):
        text, runs = table([[cell("reviewed")]])
        runs[0][3][0][0]["text"] = "other"
        with self.assertRaises(ValueError):
            validate_runs(text, runs)
        with self.assertRaises(ValueError):
            table_plain_text([[{"text": "a", "runs": [], "html": "<script/>"}]])

    def test_table_dimensions_rectangularity_and_nesting(self):
        for rows in ([], [[]], [[cell("")] * 9], [[cell("")]] * 21,
                     [[cell("")], [cell(""), cell("")]]):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                table_plain_text(rows)
        text, runs = table([[cell("inner")]])
        outer, records = table([[cell(text, runs)]])
        with self.assertRaises(ValueError):
            validate_runs(outer, records)

    def test_total_cell_budget_not_per_table(self):
        text, records = table([[cell("")] * 8] * 20)
        body = "\n".join([text] * 3)
        runs = [[i * (len(text) + 1), i * (len(text) + 1) + len(text), *records[0][2:]] for i in range(3)]
        with self.assertRaises(ValueError):
            validate_runs(body, runs)

    def test_nested_style_records_share_budget(self):
        inner = "a" * 300
        styles = [[i, i + 1, 1, 0, 0, 0] for i in range(300)]
        body, runs = table([[cell(inner, styles)]])
        with self.assertRaises(ValueError):
            validate_runs(body, runs)

    def test_text_size_is_utf16(self):
        with self.assertRaises(ValueError):
            validate_runs("\U0001f680" * (MAX_BODY // 2 + 1), [])
        with self.assertRaises(ValueError):
            table_plain_text([[cell("x" * MAX_BODY)]])

    def test_utf16_ranges_must_not_split_emoji(self):
        text = "A\U0001f680B"
        self.assertEqual(utf16_length(text), 4)
        self.assertEqual(utf16_slice(text, 1, 3), "\U0001f680")
        validate_runs(text, [[1, 3, 1, 0, 0, 0]])
        for a, b in ((1, 2), (2, 3)):
            with self.assertRaises((ValueError, UnicodeError)):
                validate_runs(text, [[a, b, 1, 0, 0, 0]])

    def test_reject_invalid_ranges_enums_and_types(self):
        for runs in (None, [[True, 2, 1, 0, 0, 0]], [[0, 9, 1, 0, 0, 0]],
                     [[0, 1, 8, 0, 0, 0]], [[0, 1, 1, 9, 0, 0]],
                     [[0, 2, 1, 0, 0, 0], [1, 3, 2, 0, 0, 0]]):
            with self.subTest(runs=runs), self.assertRaises(ValueError):
                validate_runs("abc", runs)

    def test_link_targets_and_labels(self):
        validate_runs("Site", [[0, 4, "link", "https://example.invalid/?a=1&b=2", 5, 1, 3, 1]])
        for href in ("http://example.invalid", "javascript:alert(1)", "file:///tmp/x",
                     "https://user@example.invalid", "https://@example.invalid",
                     "https://example.invalid/%0d", "https://example.invalid/\u202e", "https://example.invalid:99999"):
            with self.subTest(href=href), self.assertRaises(ValueError):
                validate_mail_link(href)
        with self.assertRaises(ValueError):
            validate_runs("A\nB", [[0, 3, "link", "https://example.invalid", 4, 0, 0, 0]])

    def test_missing_and_malformed_images(self):
        with self.assertRaises(ValueError):
            validate_runs("\ufffc", [])
        with self.assertRaises(ValueError):
            validate_runs("\ufffc", [[0, 1, "png", "not-png"]])

    def test_clipboard_preserves_unicode_and_allowlisted_styles(self):
        markup = safe_compose_html('<p style="font-weight:700;font-family:Georgia;font-size:14pt;color:rgb(21,101,192)">caf\u00e9 \u4e2d\u6587 \U0001f680</p>')
        self.assertIn('font-weight:bold', markup)
        self.assertIn('font-size:14pt', markup)
        self.assertIn('color:#1565c0', markup)
        reader = TextReader(); reader.feed(markup)
        self.assertEqual(reader.text, "caf\u00e9 \u4e2d\u6587 \U0001f680")

    def test_clipboard_never_retains_resources_or_active_markup(self):
        source = '<head><style>body{background:url(https://bad.invalid)}</style></head><p onclick="run()" style="background:url(x);position:absolute;color:#1565c0">Hello</p><img src="https://bad.invalid/a" alt="logo"><script>bad()</script><iframe src="file:///etc/passwd">secret</iframe>'
        markup = safe_compose_html(source)
        for forbidden in ('src=', 'onclick', 'url(', '<script', 'bad()', 'secret', 'position:'):
            self.assertNotIn(forbidden, markup)
        reader = TextReader(); reader.feed(markup)
        self.assertEqual(reader.text, "Hellologo")

    def test_clipboard_safe_named_links(self):
        markup = safe_compose_html('<a href="https://example.invalid/?a=1&amp;b=2" target="_blank">Site</a><a href="javascript:x()">No</a>')
        self.assertIn('href="https://example.invalid/?a=1&amp;b=2"', markup)
        self.assertNotIn('javascript:', markup)
        self.assertNotIn('target=', markup)
        self.assertIn('>No</span>', markup)

    def test_clipboard_tables_and_lists(self):
        markup = safe_compose_html('<table><tr><td>A</td><td>B</td></tr></table><ol><li>First</li><li>Second</li></ol>')
        self.assertIn('<table border="1"', markup)
        self.assertIn('1. First', markup)
        self.assertIn('2. Second', markup)
        self.assertNotIn('<li>', markup)

    def test_unsupported_clipboard_falls_back_without_truncating(self):
        for source in ('<table><tr><td colspan="2">merged</td></tr></table>',
                       '<table><tr><td><table><tr><td>x</td></tr></table></td></tr></table>',
                       '<div>' * 65 + 'text' + '</div>' * 65,
                       'x' * 200001):
            self.assertIsNone(safe_compose_html(source))


if __name__ == '__main__':
    unittest.main()
