"""マイグレーション正本の同期と、一意制約の実効性を検証する。"""

from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import migrations


class MigrationContractsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(migrations.ROOT / 'migrations', self.root / 'migrations')
        for target in migrations.COMPATIBILITY_FILES:
            (self.root / target).parent.mkdir(parents=True, exist_ok=True)
        migrations.sync_compatibility(self.root)

    def test_compatibility_has_one_source_of_truth(self):
        migrations.verify(self.root)
        target = self.root / 'tools/admin-analytics/contact-schema.sql'
        target.write_text(target.read_text() + '-- accidental edit\n')
        with self.assertRaisesRegex(ValueError, '正本との差分'):
            migrations.verify(self.root)
        migrations.sync_compatibility(self.root)
        migrations.verify(self.root)
        target.unlink()
        with self.assertRaisesRegex(ValueError, '正本との差分'):
            migrations.verify(self.root)

    def test_lost_unique_index_detected_even_when_compatibility_is_synced(self):
        path = self.root / 'migrations/contacts/0001_contacts.sql'
        path.write_text(path.read_text().replace('CREATE UNIQUE INDEX IF NOT EXISTS idx_contacts_source',
                                                'CREATE INDEX IF NOT EXISTS idx_contacts_source'))
        migrations.sync_compatibility(self.root)
        with self.assertRaisesRegex(ValueError, 'contacts の一意制約'):
            migrations.verify(self.root)

    def test_changed_partial_index_detected_even_with_unchanged_columns(self):
        path = self.root / 'migrations/contacts/0003_contact_replies.sql'
        path.write_text(path.read_text().replace("WHERE status IN ('queued','running')", "WHERE status IN ('running')"))
        migrations.sync_compatibility(self.root)
        with self.assertRaisesRegex(ValueError, 'contact_ai_requests の一意制約'):
            migrations.verify(self.root)

    def test_incomplete_and_out_of_order_migrations(self):
        path = self.root / 'migrations/contacts/9999_later.sql'
        path.write_text('CREATE TABLE IF NOT EXISTS extra (id TEXT);')
        with self.assertRaisesRegex(ValueError, '連番が欠けています'):
            migrations.verify(self.root)
        path.rename(path.with_name('bad.sql'))
        with self.assertRaisesRegex(ValueError, '連番を確認'):
            migrations.verify(self.root)
        with self.assertRaisesRegex(ValueError, '未完了'):
            list(migrations.statements('CREATE TABLE IF NOT EXISTS extra (id TEXT)'))

    def test_not_null_addition_requires_a_default(self):
        sql = self.root / 'invalid.sql'
        with sqlite3.connect(':memory:') as db:
            for default in ('', ' DEFAULT NULL', ' DEFAULT (NULL)'):
                sql.write_text(f'ALTER TABLE people ADD COLUMN required TEXT NOT NULL{default};')
                with self.assertRaisesRegex(ValueError, '既存行を保持'):
                    migrations.apply_migrations(db, [sql])

    def test_immutable_migrations(self):
        with patch.object(migrations.subprocess, 'check_output') as git:
            migrations.verify_immutable('0' * 40, self.root)
            migrations.verify_immutable('', self.root)
            git.assert_not_called()
            git.return_value = 'A\tmigrations/contacts/0004_new.sql\n'
            migrations.verify_immutable('base', self.root)
            git.return_value = 'M\tmigrations/contacts/0001_contacts.sql\n'
            with self.assertRaisesRegex(ValueError, '適用済み'):
                migrations.verify_immutable('base', self.root)
