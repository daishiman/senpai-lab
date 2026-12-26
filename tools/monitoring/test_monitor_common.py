"""複数の処理が共有する、時刻・記録の読み書き・退避名の回帰テスト。"""

from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from monitor_common import free_name, moment, read_json, store_json  # noqa: E402


class SharedRecordTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_store_creates_a_private_folder_and_reads_back(self):
        path = self.folder / 'new/記録.json'
        store_json(path, {'名前': '確認'})
        self.assertEqual(read_json(path), {'名前': '確認'})
        self.assertIn('確認', path.read_text(encoding='utf-8'))
        self.assertEqual((path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777), (0o600, 0o700))
        self.assertEqual([item.name for item in path.parent.iterdir()], ['記録.json'])

    def test_missing_broken_and_wrong_type_records_become_the_default(self):
        path = self.folder / 'record.json'
        self.assertIsNone(read_json(path))
        self.assertEqual(read_json(path, {}), {})
        for content in (b'{"broken":', b'\xff\xfe', b'[1]', b'null'):
            path.write_bytes(content)
            self.assertEqual(read_json(path, {}), {}, content)
        path.write_text(json.dumps([1]))
        self.assertEqual(read_json(path), [1])

    def test_free_name_never_points_to_an_existing_file(self):
        self.assertEqual(free_name(self.folder, 'a.json').name, 'a.json')
        (self.folder / 'a.json').touch()
        self.assertEqual(free_name(self.folder, 'a.json').name, 'a-1.json')
        (self.folder / 'a-1.json').touch()
        self.assertEqual(free_name(self.folder, 'a.json').name, 'a-2.json')

    def test_moment_reads_naive_times_as_japan_time(self):
        self.assertEqual(moment('2026-12-26T11:00:00').utcoffset(), timedelta(hours=9))
        self.assertEqual(moment('2026-12-26T02:00:00+00:00'), moment('2026-12-26T11:00:00'))
        self.assertIsInstance(moment('2026-12-26'), datetime)
        for value in (None, '', '未記録', 20261226):
            self.assertIsNone(moment(value), value)


if __name__ == '__main__':
    unittest.main()
