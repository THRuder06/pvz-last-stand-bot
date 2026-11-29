import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from main import write_json


class PersistenceTests(unittest.TestCase):
    def test_transient_windows_reader_lock(self):
        original = Path.replace
        attempts = []
        def replace(source, destination):
            attempts.append(1)
            if len(attempts) < 3:
                raise PermissionError('reader holds destination')
            return original(source, destination)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'stats.json'
            path.write_text('{"completed": 0}')
            with patch.object(Path, 'replace', replace), patch('main.time.sleep'):
                write_json(path, {'completed': 1})
            self.assertEqual(json.loads(path.read_text()), {'completed': 1})
            self.assertEqual(len(attempts), 3)

    def test_persistent_lock_keeps_previous_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'stats.json'
            path.write_text('{"completed": 0}')
            with patch.object(Path, 'replace', side_effect=PermissionError) as replace, patch('main.time.sleep'):
                with self.assertRaises(PermissionError):
                    write_json(path, {'completed': 1})
            self.assertEqual(replace.call_count, 6)
            self.assertEqual(json.loads(path.read_text()), {'completed': 0})
