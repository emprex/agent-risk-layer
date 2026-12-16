import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from desktop.enkyron_mail_outgoing import add_outgoing, copy_outgoing, list_outgoing, _m05_outgoing_folder

class RecoveryAttachments(unittest.TestCase):
    def test_copy_preserves_original_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'XDG_DATA_HOME': tmp}):
            file=Path(tmp)/'brochure.pdf'
            file.write_bytes(b'original brochure')
            source='01234567-0123-0123-0123-0123456789ab'
            target='new-'+'a'*32
            add_outgoing(source,[str(file)])
            original=list_outgoing(source)
            copy_outgoing(source,target)
            copied=list_outgoing(target)
            self.assertEqual(copied[0]['filename'],original[0]['filename'])
            self.assertEqual(copied[0]['sha256'],original[0]['sha256'])
            self.assertEqual(list_outgoing(source),original)
            with self.assertRaises(ValueError):
                copy_outgoing(source,target)
            (_m05_outgoing_folder(source)/(original[0]['id']+'.blob')).write_bytes(b'changed')
            with self.assertRaises(ValueError):
                copy_outgoing(source,'new-'+'b'*32)

    def test_missing_manifest_blocks_recovery_without_changing_original(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'XDG_DATA_HOME': tmp}):
            source = '01234567-0123-0123-0123-0123456789ab'
            target = 'new-' + 'b'*32
            file = Path(tmp)/'brief.pdf'
            file.write_bytes(b'brief')
            record = add_outgoing(source, [str(file)])[0]
            folder = _m05_outgoing_folder(source)
            (folder/'manifest.json').unlink()
            with self.assertRaisesRegex(ValueError, 'manifest'):
                copy_outgoing(source, target)
            self.assertFalse(_m05_outgoing_folder(target).exists())
            self.assertEqual((folder/(record['id']+'.blob')).read_bytes(), b'brief')

    def test_plain_message_needs_no_attachment_folder(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'XDG_DATA_HOME': tmp}):
            target = 'new-' + 'b'*32
            copy_outgoing('01234567-0123-0123-0123-0123456789ab', target)
            self.assertFalse(_m05_outgoing_folder(target).exists())

    def test_oversized_manifest_blocks_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'XDG_DATA_HOME': tmp}):
            source = '01234567-0123-0123-0123-0123456789ab'
            folder = _m05_outgoing_folder(source)
            folder.mkdir(parents=True)
            (folder/'manifest.json').write_bytes(b'{"files":[]}' + b' '*8192)
            with self.assertRaisesRegex(ValueError, 'manifest'):
                copy_outgoing(source, 'new-' + 'b'*32)

if __name__=='__main__':
    unittest.main()
