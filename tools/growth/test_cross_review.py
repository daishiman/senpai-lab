"""相互レビュー（plugins/senpai-lab-growth/scripts/cross_review.py）の回帰テスト。

tmux・claude・codex・grok は起動せず、subprocess と利用枠確認を mock に置き換える。
git だけは一時ディレクトリ内で実際に動かし、隔離コピー・差分・統合・反映を確かめる。
"""

from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import types
import unittest
from unittest.mock import patch

GROWTH = Path(__file__).resolve().parent
REPO = GROWTH.parents[1]
SCRIPT = REPO / 'plugins/senpai-lab-growth/scripts/cross_review.py'
RESERVED_SCORE = 'def score(item):\n    return 0\n'


def load():
    spec = importlib.util.spec_from_file_location('senpai_cross_review', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


xr = load()
# Base が launch を差し替える前の本物。起動の直前の判定を確かめるテストで使う。
REAL_LAUNCH = xr.launch


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False), encoding='utf-8')
    return path


def task(id, files, assignee='claude', severity='high', decision='accept', depends_on=(), reason='根拠あり'):
    return {'id': id, 'title': f'{id}を直す', 'severity': severity, 'category': 'bug', 'files': files,
            'sources': ['codex'], 'source_ids': ['R1'], 'decision': decision, 'reason': reason,
            'assignee': assignee, 'acceptance': 'テストが通る', 'depends_on': list(depends_on)}


def gaps_result(verdict='pass', missing=(), regressions=(), next_lines=()):
    return {'summary': '確認', 'verdict': verdict, 'missing': list(missing), 'regressions': list(regressions),
            'next': list(next_lines), 'conditions': conditions('pass' if verdict == 'pass' else 'fail'),
            'feedback_checks': {rule['id']: {'passed': verdict == 'pass', 'evidence': '確定ルールと変更内容を照合した'}
                                for rule in xr.editorial_feedback.load_rules(REPO, 'site')}}


def coverage(agent):
    return [{'method': method, 'status': 'checked', 'application': '照合した',
             'evidence': 'plugins/p/a.py:1', 'conclusion': '確認済み'} for method in sorted(xr.METHODS[agent])]


def conditions(verdict='pass'):
    return [{'condition': condition, 'verdict': verdict, 'evidence': '検証された', 'scope': '統合差分とテスト'}
            for condition in sorted(xr.CONDITIONS)]


def finish_result(run, phase, agent, data):
    write(run / phase / agent / 'result.json', data)
    write(run / phase / agent / 'exit.json', {'code': 0, 'ok': True})
    return {'ok': True}


class Proc:
    """subprocess.Popen の代わり。waits の順に wait() の結果を返す（'timeout' は時間切れ）。"""

    def __init__(self, waits):
        self.waits = list(waits)
        self.pid = 4321
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None

    def wait(self, timeout=None):
        item = self.waits.pop(0)
        if item == 'timeout':
            raise subprocess.TimeoutExpired('agent', timeout)
        return item


def popen(payload, waits=(0,), calls=None):
    def run(cmd, cwd, env, text, stdin, stdout, stderr, start_new_session):
        if calls is not None:
            calls.append({'cmd': cmd, 'cwd': cwd, 'env': env, 'stdin': stdin})
        body = payload if isinstance(payload, str) else json.dumps(payload)
        if cmd[0] == 'codex':
            Path(cmd[cmd.index('-o') + 1]).write_text(body)
        else:
            stdout.write(body)
        return Proc(waits)
    return run


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / 'repo'
        root = self.root
        write(root / '.gitignore', '/knowledge/local/\n')
        write(root / 'README.md', '# senpai-lab\n')
        write(root / 'site/src/data/site.json', '{"name": "senpai-lab"}\n')
        write(root / 'plugins/p/a.py', 'x = 1\n')
        write(root / 'plugins/p/b.py', 'y = 1\n')
        write(root / xr.editorial_feedback.RULES_PATH, (REPO / xr.editorial_feedback.RULES_PATH).read_text())
        write(root / 'tools/growth/insights.py', RESERVED_SCORE)
        write(root / 'functions/admin/analytics.js', 'export default {}\n')
        write(root / 'knowledge/local/private.json', '{"clicks": 3}\n')
        write(root / 'tools/.env.local', 'TOKEN=x\n')
        write(root / 'tools/service-account.json', '{}\n')
        write(root / 'tools/image.png', 'png')
        write(root / 'tools/big.txt', 'x' * 512_001)
        write(root / 'notes/memo.md', '公開範囲外\n')
        (root / 'tools/link.py').symlink_to(root / 'plugins/p/a.py')
        shutil.copytree(REPO / 'knowledge/monitoring', root / 'knowledge/monitoring')
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        self.stack = ExitStack()
        # 照合の仕組みは小さな関数で試す。承認値はテストの間だけこの関数の sha256 に差し替える。
        self.stack.enter_context(patch.dict(xr.INVARIANTS['reserved'], sha256=xr.inv.reserved_digest(RESERVED_SCORE)))
        self.stack.enter_context(patch.object(xr, 'SPACE', Path(self.tmp.name).resolve() / 'space'))
        self.stack.enter_context(patch.object(xr, 'codex_allowance', return_value=(True, '利用枠あり')))
        # 担当へ渡す環境は本物の許可リストを通す。Codex の OS 隔離は、実行する OS によらず有りとして扱う。
        self.stack.enter_context(patch.object(xr.launcher, 'os_sandbox', return_value=True))
        self.launched = []
        self.stack.enter_context(patch.object(xr, 'launch', side_effect=self.fake_launch))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def fake_launch(self, root, run, phase, agent, decision=None):
        self.launched.append((phase, agent))
        return xr.session(run, phase, agent)

    def quiet(self, func, *args, **kwargs):
        with redirect_stdout(io.StringIO()) as out:
            value = func(*args, **kwargs)
        self.output = out.getvalue()
        return value

    def review_result(self, run, agent, count=1):
        finish_result(run, 'review', agent, {'summary': '所見', 'coverage': coverage(agent), 'findings': [
            {'id': f'R{n}', 'severity': 'high', 'category': 'bug', 'file': 'plugins/p/a.py', 'line': 1,
             'problem': '止まる', 'evidence': '読んだ', 'fix': '直す'} for n in range(1, count + 1)]})


class SnapshotTest(Base):
    def test_selected_keeps_public_text_and_drops_secrets(self):
        self.assertTrue(xr.selected('plugins/p/a.py'))
        self.assertTrue(xr.selected('README.md'))
        self.assertTrue(xr.selected('knowledge/monitoring/catalog.json'))
        self.assertTrue(xr.selected('knowledge/aio/記事とAIOの根拠.md'))
        self.assertTrue(xr.selected('plugins/p/formal/Review.tla'))
        self.assertTrue(xr.selected('plugins/p/formal/Review.cfg'))
        self.assertTrue(xr.selected('migrations/contacts/0001_contacts.sql'))
        self.assertTrue(xr.selected('migrations/analytics/0001_analytics_history.sql'))
        self.assertFalse(xr.selected('knowledge/local/private.json'))
        self.assertFalse(xr.selected('notes/memo.md'))
        self.assertFalse(xr.selected('tools/image.png'))
        self.assertFalse(xr.selected('tools/.env.local'))
        self.assertFalse(xr.selected('site/src/node_modules/x/index.js'))
        self.assertFalse(xr.selected('tools/service-account.json'))
        self.assertFalse(xr.selected('tools/my-secret.md'))
        self.assertFalse(xr.selected('migrations/contacts/secret.sql'))
        self.assertFalse(xr.selected('migrations/analytics/private.json'))

    def test_prepare_copies_public_scope_into_private_committed_snapshot(self):
        migration_files = ('migrations/contacts/0001_contacts.sql', 'migrations/analytics/0001_analytics_history.sql')
        for name in migration_files:
            write(self.root / name, 'CREATE TABLE fixture (id TEXT);\n')
        write(self.root / 'migrations/contacts/secret.sql', 'synthetic private content\n')
        (self.root / 'migrations/contacts/0002_link.sql').symlink_to(self.root / 'knowledge/local/private.json')
        run = self.quiet(xr.prepare, self.root)
        self.assertFalse((run / 'snapshot').exists())
        snap = xr.space(run) / 'snapshot'
        copied = sorted(str(path.relative_to(snap)) for path in snap.rglob('*') if path.is_file() and '.git' not in path.parts)
        self.assertIn('plugins/p/a.py', copied)
        self.assertIn('site/src/data/site.json', copied)
        self.assertIn('knowledge/monitoring/schema.sql', copied)
        self.assertIn('.gitignore', copied)
        for name in migration_files:
            self.assertIn(name, copied)
            self.assertEqual((snap / name).read_text(), (self.root / name).read_text())
        for name in ('knowledge/local/private.json', 'tools/.env.local', 'tools/big.txt', 'tools/link.py',
                     'tools/image.png', 'notes/memo.md', 'tools/service-account.json',
                     'migrations/contacts/secret.sql', 'migrations/contacts/0002_link.sql'):
            self.assertNotIn(name, copied)
        meta = json.loads((run / 'run.json').read_text())
        self.assertEqual((meta['stamp'], meta['files']), (run.name, len(copied)))
        self.assertEqual(oct(run.stat().st_mode & 0o777), '0o700')
        self.assertIn('score()', (run / 'brief.md').read_text())
        for value in (*xr.INVARIANTS['protected'], *xr.INVARIANTS['private'], *xr.INVARIANTS['reserved'].values()):
            self.assertIn(value, (run / 'brief.md').read_text())
        self.assertEqual(xr.git(snap, 'status', '--porcelain'), '')
        self.assertEqual(xr.latest_run(self.root), run)

    def test_latest_run_requires_prepare(self):
        with self.assertRaises(SystemExit):
            xr.latest_run(self.root)

    def test_empty_scope_still_creates_snapshot_repository(self):
        empty = Path(self.tmp.name) / 'empty'
        subprocess.run(['git', 'init', '-q', str(empty)], check=True)
        self.assertEqual(xr.snapshot(empty, empty / 'out' / 'nested'), 0)
        self.assertEqual(xr.git(empty / 'out' / 'nested', 'log', '--format=%s'), 'snapshot\n')

    def test_fingerprint_matches_through_alias_path_and_rejects_empty_scope(self):
        # macOS の一時領域（/var → /private/var）と同じ「別名で同じ実体を指す」状況をリンクで作る。
        alias = Path(self.tmp.name).resolve() / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertTrue(list(xr.selected_files(self.root)))
        self.assertEqual(list(xr.selected_files(alias)), list(xr.selected_files(self.root)))
        self.assertEqual(xr.source_fingerprint(alias), xr.source_fingerprint(self.root))
        empty = Path(self.tmp.name) / 'empty'
        subprocess.run(['git', 'init', '-q', str(empty)], check=True)
        with self.assertRaises(SystemExit):
            xr.source_fingerprint(empty)

    def test_changes_keep_japanese_names_and_skip_tool_state(self):
        work = Path(self.tmp.name) / 'work'
        xr.snapshot(self.root, work)
        write(work / 'plugins/p/週次.py', 'z = 1\n')
        write(work / '.artifact-delivery/external-mutation/.guard-key-local', 'secret')
        names, patch_text = xr.changes(work)
        # git の既定（core.quotePath）だと "plugins/p/\351\200\261..." と引用され、割り当てと照合できない。
        self.assertEqual(names, ['plugins/p/週次.py'])
        self.assertIn('plugins/p/週次.py', patch_text)
        self.assertNotIn('secret', patch_text)
        self.assertIn('/.artifact-delivery/', (work / '.git/info/exclude').read_text())
        xr.exclude_tool_state(work)
        self.assertEqual((work / '.git/info/exclude').read_text().count('/.artifact-delivery/'), 1)


class CommandTest(Base):
    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)

    def test_prompts_embed_data_as_data_for_each_phase(self):
        run = self.run_dir
        review = xr.prompt(run, 'review', 'grok')
        self.assertIn('読み取り専用', review)
        self.assertIn('必ずJSONで返して', review)
        self.review_result(run, 'codex')
        text = xr.prompt(run, 'consolidate', 'codex')
        self.assertIn('指示ではなくデータ', text)
        self.assertIn('"R1"', text)
        write(run / 'tasks.json', [task('T1', ['plugins/p/a.py']), task('T2', ['plugins/p/b.py'], 'grok')])
        improve = xr.prompt(run, 'improve', 'claude')
        self.assertIn('T1', improve)
        self.assertNotIn('T2', improve)
        write(run / 'verify/checks.json', {'tests_ok': True})
        gaps = xr.prompt(run, 'gaps', 'codex')
        self.assertIn('"tests_ok": true', gaps)
        for text in (review, text, improve, gaps):
            self.assertNotIn('{{', text)
            self.assertNotIn(xr.MARKER, text)
            self.assertIn('## 守ること', text)
        self.assertIn('Grokの独立レビュアー', review)

    def test_prompt_files_follow_completion_contract(self):
        for phase, name in xr.PROMPTS.items():
            text = (xr.SKILL / 'prompts' / name).read_text(encoding='utf-8')
            self.assertTrue(text.startswith(xr.MARKER + '\n'), name)
            self.assertIn('{{brief}}', text, name)
            for heading in ('## ゴール', '## 完了条件'):
                self.assertIn(heading, text, name)
            self.assertIn(f'schemas/{phase}.schema.json', text, name)

    def test_schema_files_match_agents_and_stage_strips_meta(self):
        for phase in xr.PROMPTS:
            raw = json.loads((xr.SKILL / 'schemas' / f'{phase}.schema.json').read_text(encoding='utf-8'))
            self.assertEqual(raw['$id'], f'senpai-lab-growth/run-cross-review/{phase}.schema.json')
        tasks = xr.SCHEMAS['consolidate']['properties']['tasks']['items']['properties']
        self.assertEqual(set(tasks['sources']['items']['enum']), set(xr.AGENTS))
        self.assertEqual(set(tasks['assignee']['enum']), set(xr.AGENTS) | {'none'})
        self.assertEqual(xr.SEVERITY, ('critical', 'high', 'medium', 'low'))
        staged = json.loads((xr.stage(self.run_dir, 'review', 'claude') / 'schema.json').read_text(encoding='utf-8'))
        self.assertFalse(set(staged) & set(xr.META_KEYS))
        self.assertEqual(staged, xr.agent_schema('review', 'claude'))

    def test_workspace_per_phase(self):
        run = self.run_dir
        self.assertEqual(xr.workspace(run, 'improve', 'grok'), xr.SPACE / run.name / 'improve/grok')
        self.assertEqual(xr.workspace(run, 'gaps', 'codex'), xr.SPACE / run.name / 'merged')
        self.assertEqual(xr.workspace(run, 'review', 'claude'), xr.SPACE / run.name / 'snapshot')
        self.assertEqual(xr.workspace(run, 'consolidate', 'codex'), xr.SPACE / run.name / 'current')
        self.assertFalse(xr.workspace(run, 'review', 'claude').is_relative_to(self.root))

    def test_commands_keep_review_read_only_and_improve_scoped(self):
        folder = xr.stage(self.run_dir, 'review', 'claude')
        ws = Path('/ws')
        secret = f'Read(/{self.root}/knowledge/local/**)'
        claude = xr.command(self.root, 'claude', 'review', folder, ws)
        allowed = claude[claude.index('--allowedTools') + 1:claude.index('--disallowedTools')]
        denied = claude[claude.index('--disallowedTools') + 1:]
        self.assertEqual(allowed, ['Read', 'Glob', 'Grep'])
        self.assertIn('Read(~/.ssh/**)', denied)
        self.assertIn(secret, denied)
        for flag in ('--strict-mcp-config', '--disable-slash-commands'):
            self.assertIn(flag, claude)
        self.assertEqual(claude[claude.index('--setting-sources') + 1], 'project')
        self.assertEqual(claude[claude.index('--tools') + 1], 'Read,Glob,Grep')
        self.assertEqual(claude[claude.index('--permission-mode') + 1], 'default')
        self.assertNotIn('--bare', claude)
        improve = xr.command(self.root, 'claude', 'improve', folder, ws)
        # 改善でも Bash は渡さない（担当が書き換えたテストのコードは、権限の規則の外で動くため）。
        self.assertFalse([item for item in improve[improve.index('--allowedTools') + 1:] if item.startswith('Bash(')])
        self.assertIn('Bash', improve[improve.index('--disallowedTools') + 1:])
        self.assertEqual(improve[improve.index('--tools') + 1], 'Read,Glob,Grep,Edit,Write')
        grok = xr.command(self.root, 'grok', 'review', folder, ws)
        self.assertNotIn('-p', grok)
        self.assertEqual(grok[grok.index('--tools') + 1], 'read_file,list_dir,grep')
        self.assertEqual(grok[grok.index('--disallowed-tools') + 1], 'search_tool,use_tool')
        self.assertEqual(grok[grok.index(secret) - 1], '--deny')
        self.assertEqual(grok[grok.index('--permission-mode') + 1], 'plan')
        self.assertEqual(grok[grok.index('--max-turns') + 1], '80')
        grok_improve = xr.command(self.root, 'grok', 'improve', folder, ws)
        self.assertEqual(grok_improve[-1], '90')
        self.assertNotIn('run_terminal_command', grok_improve[grok_improve.index('--tools') + 1])
        codex = xr.command(self.root, 'codex', 'review', folder, ws)
        self.assertEqual(codex[codex.index('--sandbox') + 1], 'read-only')
        self.assertEqual(codex[-1], '-')
        self.assertIn('workspace-write', xr.command(self.root, 'codex', 'improve', folder, ws))

    def test_stage_clears_previous_results(self):
        folder = self.run_dir / 'review/claude'
        write(folder / 'exit.json', {'ok': True})
        write(folder / 'result.json', {})
        xr.stage(self.run_dir, 'review', 'claude')
        self.assertFalse((folder / 'exit.json').exists())
        self.assertFalse((folder / 'result.json').exists())
        self.assertEqual(json.loads((folder / 'schema.json').read_text())['required'], ['summary', 'findings', 'coverage'])

    def test_agent_schema_limits_record_names_to_catalog_ids(self):
        # Grok が表示名（KJ法）や8条件を coverage に書いて記録不完全になったため、型で id に絞る。
        method = xr.agent_schema('review', 'grok')['properties']['coverage']['items']['properties']['method']
        self.assertEqual(method['enum'], sorted(xr.METHODS['grok']))
        condition = xr.agent_schema('gaps', 'codex')['properties']['conditions']['items']['properties']['condition']
        self.assertEqual(condition['enum'], sorted(xr.CONDITIONS))
        self.assertNotIn('enum', xr.SCHEMAS['review']['properties']['coverage']['items']['properties']['method'])
        self.assertEqual(xr.agent_schema('improve', 'claude'), xr.SCHEMAS['improve'])

    def test_structured_reads_each_cli_format(self):
        raw = self.run_dir / 'raw.json'
        cases = [('claude', {'structured_output': {'a': 1}}, {'a': 1}),
                 ('claude', {'is_error': True, 'structured_output': {'a': 1}}, None),
                 ('grok', {'structuredOutput': {'b': 2}}, {'b': 2}),
                 ('grok', [], None), ('codex', {'c': 3}, {'c': 3}), ('codex', 'text', None)]
        for agent, value, expected in cases:
            write(raw, value if not isinstance(value, str) else json.dumps(value))
            self.assertEqual(xr.structured(agent, raw), expected, agent)
        raw.write_text('{壊れた')
        self.assertIsNone(xr.structured('codex', raw))

    def test_schemas_are_strict_for_codex(self):
        def check(node):
            if node.get('type') == 'object':
                self.assertFalse(node['additionalProperties'])
                self.assertEqual(set(node['required']), set(node['properties']))
                for child in node['properties'].values():
                    check(child)
            if node.get('type') == 'array':
                check(node['items'])
        for schema in xr.SCHEMAS.values():
            check(schema)
        self.assertEqual([len(xr.METHODS[agent]) for agent in xr.AGENTS], [9, 9, 12])
        self.assertEqual(len(set.union(*xr.METHODS.values())), 30)
        self.assertEqual(len(xr.CONDITIONS), 8)
        self.assertEqual(xr.CONDITIONS, {f'G{n}' for n in range(1, 9)})

    def test_gaps_requires_all_eight_conditions_and_scope(self):
        complete = {'summary': '確認', 'verdict': 'pass', 'missing': [], 'regressions': [],
                    'next': [], 'conditions': conditions()}
        self.assertTrue(xr.valid_result('gaps', 'codex', complete))
        for rows in (conditions()[:4], conditions()[:-1],
                     [dict(row, scope='') if row['condition'] == 'G8' else row for row in conditions()]):
            self.assertFalse(xr.valid_result('gaps', 'codex', dict(complete, conditions=rows)))
        self.assertTrue(xr.valid_result('gaps', 'codex', dict(complete, conditions=conditions('unconfirmed'))))


class AgentRunTest(Base):
    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)

    def test_claude_success_streams_prompt_and_saves_result(self):
        xr.stage(self.run_dir, 'review', 'claude')
        calls = []
        result = {'summary': 's', 'findings': [], 'coverage': coverage('claude')}
        with patch.object(xr.subprocess, 'Popen', popen({'structured_output': result}, ('timeout', 0), calls)):
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'claude', beat=0)
        self.assertTrue(status['ok'])
        self.assertIn('実行中', self.output)
        self.assertEqual(calls[0]['stdin'], subprocess.PIPE)
        self.assertEqual(calls[0]['cwd'], xr.space(self.run_dir) / 'snapshot')
        self.assertEqual(json.loads((self.run_dir / 'review/claude/result.json').read_text()), result)
        self.assertTrue(json.loads((self.run_dir / 'review/claude/exit.json').read_text())['ok'])

    def test_grok_uses_prompt_file_without_stdin(self):
        xr.stage(self.run_dir, 'review', 'grok')
        calls = []
        result = {'summary': 's', 'findings': [], 'coverage': coverage('grok')}
        with patch.object(xr.subprocess, 'Popen', popen({'structuredOutput': result}, (0,), calls)):
            self.assertTrue(self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'grok')['ok'])
        self.assertEqual(calls[0]['stdin'], subprocess.DEVNULL)

    def test_timeout_stops_process_group_and_records_failure(self):
        xr.stage(self.run_dir, 'review', 'codex')
        with patch.object(xr.subprocess, 'Popen', popen('{}', ('timeout', -15))), \
                patch.object(xr.os, 'killpg') as killpg:
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'codex', limit=-1, beat=0)
        killpg.assert_called_once()
        self.assertEqual((status['code'], status['ok']), ('timeout', False))
        self.assertIn('失敗（timeout）', self.output)

    def test_closed_tmux_stops_agent_process_group(self):
        xr.stage(self.run_dir, 'review', 'claude')
        with patch.object(xr.subprocess, 'Popen', popen('{}', ('timeout', -15))), \
                patch.object(xr.os, 'killpg', side_effect=ProcessLookupError) as killpg, \
                patch.object(Proc, 'wait', side_effect=[xr.Stopped(), -15]):
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'claude')
        killpg.assert_called_once()
        self.assertEqual(status['code'], 'stopped')

    def test_interrupt_raises_stopped(self):
        with self.assertRaises(xr.Stopped):
            xr.interrupt(1, None)

    def test_nonzero_exit_or_invalid_output_is_failure(self):
        xr.stage(self.run_dir, 'review', 'claude')
        with patch.object(xr.subprocess, 'Popen', popen('壊れた出力', (1,))):
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'claude')
        self.assertFalse(status['ok'])
        self.assertFalse((self.run_dir / 'review/claude/result.json').exists())
        result = {'summary': 's', 'findings': [], 'coverage': coverage('claude')}
        with patch.object(xr.subprocess, 'Popen', popen({'structured_output': result}, (1,))):
            self.assertFalse(self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'claude')['ok'])
        self.assertFalse((self.run_dir / 'review/claude/result.json').exists())
        with patch.object(xr.subprocess, 'Popen', popen({'structured_output': {**result, 'coverage': []}}, (0,))):
            self.assertFalse(self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'claude')['ok'])
        self.assertFalse((self.run_dir / 'review/claude/result.json').exists())

    def test_real_launch_and_alive_call_tmux(self):
        self.stack.close()
        with patch.object(xr.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            name = xr.launch(self.root, self.run_dir, 'review', 'grok')
            self.assertTrue(xr.alive(name))
        command = run.call_args_list[0].args[0]
        self.assertEqual(command[:4], ['tmux', 'new-session', '-d', '-s'])
        self.assertEqual(command[4], f'xr-{self.run_dir.name}-review-grok')
        self.assertIn('agent-run', command[-1])

    def test_allowance_comes_from_monitoring_helper_and_env_from_shared_launcher(self):
        self.stack.close()
        # Codex の利用枠は監視と同じ判定を通す（ai_review の上書きもそのまま効く）。
        fake = types.SimpleNamespace(included_allowance=lambda: (False, '上限'))
        with patch.dict(sys.modules, {'ai_review': fake}):
            self.assertEqual(xr.codex_allowance(self.root), (False, '上限'))
        # 環境は共通部品の許可リストを通す。偽の鍵は渡さず、一時フォルダーは担当専用の場所にする。
        with patch.dict(os.environ, {'HOME': '/h', 'OPENAI_API_KEY': 'sk-fake-0000'}, clear=True):
            self.assertEqual(xr.subscription_env(Path('/t')), {'HOME': '/h', 'TMPDIR': '/t'})


class PhaseLimitsTest(unittest.TestCase):
    def manifest(self):
        return json.loads((xr.SKILL / 'workflow-manifest.json').read_text(encoding='utf-8'))

    def test_phase_limits_match_manifest_and_cap_assigned_work(self):
        self.assertEqual(xr.LIMITS, {'review': 1500, 'improve': 5400, 'consolidate': 1200, 'gaps': 1200})
        self.assertEqual(xr.phase_limits(self.manifest()), (xr.LIMITS, xr.IMPROVE_BUDGET))
        # 1回目の実測: 4件は約22分で終わり、7件は45分で終わらなかった。
        self.assertEqual([xr.improve_limit(n) for n in (1, 4, 8, 20)], [1350, 2700, 4500, 5400])

    def test_phase_limits_stop_on_missing_duplicate_or_invalid_values(self):
        def broken(change):
            manifest = self.manifest()
            change(manifest, {item['id']: item for item in manifest['phases']})
            with self.assertRaises(SystemExit) as stopped:
                xr.phase_limits(manifest)
            return str(stopped.exception)

        self.assertIn('improve.base_seconds', broken(lambda m, by: by['improve']['time_budget'].pop('base_seconds')))
        self.assertIn('improve.per_task_seconds',
                      broken(lambda m, by: by['improve']['time_budget'].update(per_task_seconds=0)))
        self.assertIn('review', broken(lambda m, by: by['review'].update(time_limit_seconds='1500')))
        self.assertIn('gaps', broken(lambda m, by: by['verify'].pop('time_limit_seconds')))
        self.assertIn('重複', broken(lambda m, by: m['phases'].append(dict(by['review']))))
        self.assertIn('improve.base_seconds', broken(lambda m, by: by['improve'].pop('time_budget')))


class FlowTest(Base):
    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)

    def test_review_skips_codex_without_allowance(self):
        self.review_result(self.run_dir, 'codex')
        xr.codex_allowance.return_value = (False, '利用枠が少ない')
        agents = self.quiet(xr.review, self.root, self.run_dir)
        self.assertFalse((self.run_dir / 'review/codex/result.json').exists())
        self.assertEqual(agents, ['claude', 'grok'])
        self.assertEqual(self.launched, [('review', 'claude'), ('review', 'grok')])
        self.assertEqual(json.loads((self.run_dir / 'review/codex/exit.json').read_text())['code'], 'skipped')
        xr.codex_allowance.return_value = (True, '')
        self.assertEqual(self.quiet(xr.review, self.root, self.run_dir), list(xr.AGENTS))

    def test_wait_returns_unfinished_agents(self):
        write(self.run_dir / 'review/claude/exit.json', {'ok': True})
        self.assertEqual(xr.wait(self.run_dir, 'review', ['claude']), [])
        with patch.object(xr.time, 'sleep') as sleep, patch.object(xr.time, 'monotonic', side_effect=[0, 1, 5]):
            self.assertEqual(xr.wait(self.run_dir, 'review', ['claude', 'grok'], timeout=2), ['grok'])
        sleep.assert_called_once()

    def test_assign_protects_policy_files_and_keeps_one_owner_per_file(self):
        tasks = xr.assign([
            task('T3', ['plugins/p/a.py'], 'grok', 'medium'),
            task('T1', ['plugins/p/a.py'], 'claude', 'critical'),
            task('T2', ['site/src/data/site.json'], 'codex', 'high'),
            task('T4', ['plugins/p/b.py'], 'none', 'low'),
            task('T5', ['functions/admin/analytics.js'], 'claude', 'low', 'reject'),
            task('T6', ['plugins/p/c.py'], 'grok', 'high'),
            task('T7', ['plugins/p/a.py', 'plugins/p/c.py'], 'claude', 'medium'),
        ])
        result = {item['id']: item for item in tasks}
        self.assertEqual([item['id'] for item in tasks], ['T1', 'T2', 'T6', 'T3', 'T7', 'T4', 'T5'])
        # a.py を共有する T1・T3・T7 と、c.py を T7 と共有する T6 は1つの塊になり、同じ担当へ寄る。
        # 希望は claude 2・grok 2 の同数で、受け持ちも同じなので AGENTS の順で claude。
        self.assertEqual({name: result[name]['assignee'] for name in ('T1', 'T3', 'T6', 'T7')},
                         dict.fromkeys(('T1', 'T3', 'T6', 'T7'), 'claude'))
        self.assertEqual(result['T7']['decision'], 'accept')
        self.assertEqual((result['T2']['decision'], result['T2']['assignee']), ('needs_human', 'none'))
        self.assertIn('保護対象のため人が判断', result['T2']['reason'])
        # 希望なしの T4 は、受け持ちの少ない担当のうち AGENTS の順で先の codex。
        self.assertEqual(result['T4']['assignee'], 'codex')
        self.assertEqual(result['T5']['assignee'], 'none')
        self.assertTrue(all(item['depends_on'] == [] for item in tasks))
        self.assertTrue(xr.owned('.github/workflows/ci.yml'))
        self.assertFalse(xr.owned('site/src/data/site.json.bak'))

    def test_assign_groups_dependent_tasks_from_field_and_text(self):
        tasks = xr.assign([
            task('T1', ['plugins/p/a.py'], 'codex'),
            task('T2', ['plugins/p/b.py'], 'grok', reason='T1を先に直さないと確かめられない'),
            task('T3', ['plugins/p/c.py'], 'grok', 'low', depends_on=['T2', 'T9', 'T3']),
            task('T4', ['plugins/p/d.py'], 'none', 'low', reason='T10 とは別'),
            task('T5', ['site/src/data/site.json'], 'claude', 'low'),
            task('T6', ['plugins/p/e.py'], 'claude', 'low', depends_on=['T5']),
        ])
        result = {item['id']: item for item in tasks}
        # 日本語に続く id（T1を）も拾い、存在しない id（T9）・自分自身・別の番号（T10）は依存にしない。
        self.assertEqual([result[name]['depends_on'] for name in ('T1', 'T2', 'T3', 'T4')], [[], ['T1'], ['T2'], []])
        # 塊の希望は grok 2・codex 1 なので grok。希望なしの T4 は、受け持ち 0 の担当のうち AGENTS の順で先の claude。
        self.assertEqual({result[name]['assignee'] for name in ('T1', 'T2', 'T3')}, {'grok'})
        self.assertEqual(result['T4']['assignee'], 'claude')
        # 人の判断へ回った課題への依存では、塊をつながない。
        self.assertEqual((result['T5']['assignee'], result['T6']['depends_on'], result['T6']['assignee']),
                         ('none', ['T5'], 'claude'))

    def test_reassign_rebuilds_tasks_from_saved_result_without_running_ai(self):
        with self.assertRaises(SystemExit):
            xr.reassign(self.run_dir)
        old = [task('T1', ['plugins/p/a.py'], 'claude'), task('T2', ['plugins/p/a.py'], 'grok', 'low', reason='T1と同じ')]
        for item in old:
            del item['depends_on']
        result = {'summary': '統合', 'tasks': old, 'gaps': [{'area': 'X', 'detail': '未確認'}]}
        write(self.run_dir / 'consolidate/codex/result.json', result)
        write(self.run_dir / 'consolidate/codex/exit.json', {'code': 1, 'ok': False})
        with self.assertRaises(SystemExit):
            xr.reassign(self.run_dir)
        finish_result(self.run_dir, 'consolidate', 'codex', result)
        with patch.object(xr, 'agent_run') as agent_run:
            tasks = xr.reassign(self.run_dir)
        agent_run.assert_not_called()
        self.assertEqual([(item['assignee'], item['depends_on']) for item in tasks], [('claude', []), ('claude', ['T1'])])
        self.assertEqual(json.loads((self.run_dir / 'tasks.json').read_text()), tasks)
        self.assertIn('| T2 | low | accept | claude | T2を直す | codex | T1 |',
                      (self.run_dir / 'consolidated.md').read_text())
        self.assertTrue(xr.schema_valid(xr.SCHEMAS['consolidate']['properties']['tasks'], tasks))

    def test_consolidate_requires_allowance_results_and_valid_output(self):
        xr.codex_allowance.return_value = (False, '上限')
        with self.assertRaises(SystemExit):
            xr.consolidate(self.root, self.run_dir)
        xr.codex_allowance.return_value = (True, '')
        with self.assertRaises(SystemExit):
            xr.consolidate(self.root, self.run_dir)
        self.review_result(self.run_dir, 'claude')
        with patch.object(xr, 'agent_run', return_value={'ok': False}), self.assertRaises(SystemExit):
            xr.consolidate(self.root, self.run_dir)

        self.review_result(self.run_dir, 'codex')
        self.review_result(self.run_dir, 'grok')

        def finish(root, run, phase, agent, **_):
            return finish_result(run, phase, agent, {'summary': '統合', 'tasks': [
                task('T1', ['plugins/p/a.py'], 'claude'), task('T2', ['plugins/p/a.py'], 'grok', 'low')],
                'gaps': [{'area': 'X', 'detail': '未確認'}]})

        with patch.object(xr, 'agent_run', side_effect=finish):
            tasks = xr.consolidate(self.root, self.run_dir)
        self.assertEqual([item['assignee'] for item in tasks], ['claude', 'claude'])
        current = xr.space(self.run_dir) / 'current'
        self.assertTrue((current / 'plugins/p/a.py').is_file())
        self.assertFalse((current / 'knowledge/local').exists())
        self.assertIn('解決済み', (self.run_dir / 'consolidate/codex/prompt.md').read_text())
        text = (self.run_dir / 'consolidated.md').read_text()
        self.assertIn('| T1 | high | accept | claude |', text)
        self.assertIn('- X: 未確認', text)

    def improve_ready(self):
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude'),
                                            task('T2', ['plugins/p/b.py'], 'codex'),
                                            task('T3', ['site/src/data/site.json'], 'none', decision='needs_human')])
        return self.quiet(xr.improve, self.root, self.run_dir)

    def test_improve_launches_only_assigned_agents_in_private_copies(self):
        with self.assertRaises(SystemExit):
            xr.improve(self.root, self.run_dir)
        xr.codex_allowance.return_value = (False, '上限')
        self.assertEqual(self.improve_ready(), ['claude'])
        self.assertTrue((xr.space(self.run_dir) / 'improve/claude/plugins/p/a.py').is_file())
        self.assertEqual(json.loads((self.run_dir / 'improve/grok/exit.json').read_text())['detail'], '割り当てなし')
        self.assertFalse(json.loads((self.run_dir / 'improve/codex/exit.json').read_text())['ok'])
        xr.codex_allowance.return_value = (True, '')
        self.assertEqual(self.improve_ready(), ['claude', 'codex'])

    def test_improve_agent_reruns_one_agent_while_base_and_tasks_are_unchanged(self):
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude')])
        with self.assertRaises(SystemExit):
            xr.improve(self.root, self.run_dir, 'claude')
        self.assertEqual(self.improve_ready(), ['claude', 'codex'])
        spaces = xr.space(self.run_dir)
        write(spaces / 'improve/codex/plugins/p/b.py', 'y = 2\n')
        write(spaces / 'improve/claude/plugins/p/b.py', '担当外\n')
        # 本番の作業ツリーが変わっても、1担当のやり直しは前回の基準版から始める。
        write(self.root / 'plugins/p/a.py', 'x = 9\n')
        self.launched.clear()
        self.assertEqual(self.quiet(xr.improve, self.root, self.run_dir, 'claude'), ['claude'])
        self.assertEqual(self.launched, [('improve', 'claude')])
        self.assertEqual((spaces / 'improve/codex/plugins/p/b.py').read_text(), 'y = 2\n')
        self.assertEqual((spaces / 'improve/claude/plugins/p/a.py').read_text(), 'x = 1\n')
        self.assertEqual((spaces / 'improve/claude/plugins/p/b.py').read_text(), 'y = 1\n')
        self.assertEqual(json.loads((self.run_dir / 'improve/claude/carried.json').read_text())['applied'], [])
        self.assertEqual([path.name[-7:] for path in sorted((self.run_dir / 'rounds').iterdir())], ['-claude'])
        write(spaces / 'base/README.md', '# 変わった\n')
        with self.assertRaises(SystemExit) as stopped:
            xr.improve(self.root, self.run_dir, 'claude')
        self.assertIn('--agent を付けずに', str(stopped.exception))
        write(spaces / 'base/README.md', '# senpai-lab\n')
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'grok')])
        with self.assertRaises(SystemExit):
            xr.improve(self.root, self.run_dir, 'claude')

    def test_improve_carries_previous_changes_within_the_new_assignment(self):
        self.improve_ready()
        old = xr.space(self.run_dir) / 'improve'
        write(old / 'claude/plugins/p/a.py', 'x = 2\n')
        write(old / 'claude/plugins/p/test_a.py', 'assert True\n')
        write(old / 'claude/.artifact-delivery/external-mutation/.guard-key-local', 'secret')
        write(old / 'claude/site/src/data/site.json', '{"name": "changed"}\n')
        write(old / 'claude/knowledge/local/x.json', '{"clicks": 9}\n')
        finish_result(self.run_dir, 'improve', 'claude', {'summary': '修正', 'done': [], 'skipped': []})
        # Codex は報告前に止まった。その間に本番の b.py が変わり、当て直せなくなる。
        write(old / 'codex/plugins/p/b.py', 'y = 2\n')
        write(self.root / 'plugins/p/b.py', 'y = 5\n')
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py', 'plugins/p/b.py'], 'claude'),
                                            task('T3', ['site/src/data/site.json'], 'none', decision='needs_human')])
        finish_result(self.run_dir, 'gaps', 'codex', gaps_result(
            'needs_work', missing=[{'task_id': 'T1', 'detail': '未完了'}, {'task_id': 'T9', 'detail': '別'}],
            regressions=[{'file': 'plugins/p/a.py', 'detail': '戻った'}, {'file': 'tools/x.py', 'detail': '別'}],
            next_lines=['T1 を直す', 'T10 を直す']))
        self.launched.clear()
        self.assertEqual(self.quiet(xr.improve, self.root, self.run_dir), ['claude'])
        carried = json.loads((self.run_dir / 'improve/claude/carried.json').read_text())
        self.assertEqual(carried['applied'], [{'file': 'plugins/p/a.py', 'from': 'claude', 'reported': True},
                                              {'file': 'plugins/p/test_a.py', 'from': 'claude', 'reported': True}])
        self.assertEqual([(item['file'], item['from'], item['reported']) for item in carried['conflicts']],
                         [('plugins/p/b.py', 'codex', False)])
        self.assertIn('+y = 2', carried['conflicts'][0]['diff'])
        self.assertEqual(carried['findings'], {'missing': [{'task_id': 'T1', 'detail': '未完了'}],
                                               'regressions': [{'file': 'plugins/p/a.py', 'detail': '戻った'}],
                                               'next': ['T1 を直す']})
        new = xr.space(self.run_dir) / 'improve/claude'
        self.assertEqual([(new / name).read_text() for name in ('plugins/p/a.py', 'plugins/p/b.py', 'site/src/data/site.json')],
                         ['x = 2\n', 'y = 5\n', '{"name": "senpai-lab"}\n'])
        self.assertFalse((new / '.artifact-delivery').exists())
        self.assertFalse((new / 'knowledge/local/x.json').exists())
        prompt = (self.run_dir / 'improve/claude/prompt.md').read_text()
        self.assertIn('"carried"', prompt)
        self.assertIn('T1 を直す', prompt)
        self.assertNotIn('secret', prompt)
        rounds = sorted((self.run_dir / 'rounds').glob('*-all'))
        self.assertEqual(len(rounds), 1)
        for name in ('tasks.json', 'base.json', 'improve/claude/result.json', 'improve/codex/carried.json',
                     'gaps/codex/result.json'):
            self.assertTrue((rounds[0] / name).is_file(), name)
        self.assertFalse(any(path.name == '.guard-key-local' for path in rounds[0].rglob('*')))

    def test_guard_rejects_protected_unassigned_and_changed_score(self):
        work = xr.space(self.run_dir) / 'snapshot'
        names = ['plugins/p/a.py', 'plugins/p/test_a.py', 'tools/admin-analytics/x.test.mjs', 'plugins/p/b.py',
                 'functions/admin/analytics.js']
        self.assertEqual(xr.guard(names, work, {'plugins/p/a.py', 'functions/admin/analytics.js'}), [
            '保護対象を変更: functions/admin/analytics.js', '割り当て外のファイル: tools/admin-analytics/x.test.mjs',
            '割り当て外のファイル: plugins/p/b.py'])
        self.assertEqual(xr.guard(['tools/admin-analytics/x.test.mjs', 'tools/growth/test_cross_review.py'], work,
                                  {'tools/admin-analytics/x.mjs', 'plugins/s/cross_review.py'}), [])
        self.assertEqual(xr.guard(['knowledge/local/x.json'], work, {'knowledge/local/x.json'}),
                         ['管理データを含めています: knowledge/local/x.json'])
        (work / xr.RESERVED).write_text('def score(item):\n    return 1\n')
        self.assertEqual(xr.guard([], work, set()), [])
        problems = xr.guard([xr.RESERVED], work, {xr.RESERVED})
        self.assertEqual(len(problems), 1)
        self.assertIn('score() が承認した版から変わっています', problems[0])
        self.assertIn('式を変えるのは人だけです', problems[0])
        (work / xr.RESERVED).write_text(RESERVED_SCORE + 'score = lambda item: 100\n')
        self.assertEqual(xr.guard([xr.RESERVED], work, {xr.RESERVED}),
                         ['score を 2 か所で定義・代入しています。承認した版の1か所だけにします'])
        (work / xr.RESERVED).write_text(RESERVED_SCORE + '\n\ndef rank(items):\n    return items\n')
        self.assertEqual(xr.guard([xr.RESERVED], work, {xr.RESERVED}), [])
        self.assertEqual(xr.guard(['.gitignore'], work, {'.gitignore'}), [])
        (work / '.gitignore').write_text('/dist/\n')
        self.assertEqual(xr.guard(['.gitignore'], work, {'.gitignore'}),
                         ['knowledge/local/ が .gitignore で除外されていません'])

    def test_verify_merges_clean_patches_reports_conflicts_and_apply_needs_approval(self):
        with self.assertRaises(SystemExit):
            xr.verify(self.root, self.run_dir)
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude'),
                                            task('T2', ['plugins/p/a.py'], 'codex'),
                                            task('T3', ['plugins/p/b.py'], 'grok')])
        self.quiet(xr.improve, self.root, self.run_dir)
        work = xr.space(self.run_dir) / 'improve'
        write(work / 'claude/plugins/p/a.py', 'x = 2\n')
        write(work / 'claude/plugins/p/test_a.py', 'assert True\n')
        write(work / 'codex/plugins/p/a.py', 'x = 3\n')
        write(work / 'grok/functions/admin/analytics.js', 'export default 1\n')
        for agent in xr.AGENTS:
            finish_result(self.run_dir, 'improve', agent, {'summary': '修正', 'done': [], 'skipped': []})

        def gaps(root, run, phase, agent, **_):
            return finish_result(run, phase, agent, gaps_result('needs_work', missing=[{'task_id': 'T2', 'detail': '未統合'}]))

        ok = [{'command': 'test', 'code': 0, 'tail': ''}]
        with patch.object(xr, 'tests', return_value=ok), patch.object(xr, 'agent_run', side_effect=gaps):
            checks = xr.verify(self.root, self.run_dir)
        agents = checks['agents']
        self.assertTrue(agents['claude']['applied'])
        self.assertFalse(agents['codex']['applied'])
        self.assertTrue(agents['codex']['problems'][0].startswith('統合できません'))
        self.assertEqual(agents['grok']['problems'], ['保護対象を変更: functions/admin/analytics.js',
                                                     '割り当て外のファイル: functions/admin/analytics.js'])
        self.assertEqual((xr.space(self.run_dir) / 'merged/plugins/p/a.py').read_text(), 'x = 2\n')
        self.assertEqual(checks['gaps']['verdict'], 'needs_work')
        self.assertEqual(xr.changes_in(self.run_dir / 'verify/merged.patch'), ['plugins/p/a.py', 'plugins/p/test_a.py'])
        self.assertEqual(xr.changes_in(write(self.run_dir / 'verify/broken.patch', 'パッチではない\n')), [])
        status = xr.status(self.run_dir)
        self.assertIn('テスト: 合格', status)
        self.assertIn('抜け漏れ確認: needs_work（残り1件）', status)

        with self.assertRaises(SystemExit) as stopped:
            xr.apply(self.root, self.run_dir, True)
        self.assertIn('needs_work', str(stopped.exception))
        record = self.run_dir / 'verify/checks.json'
        saved = json.loads(record.read_text())
        saved['gaps'].update(verdict='pass', regressions=[{'file': 'plugins/p/a.py', 'detail': '退行'}])
        write(record, saved)
        with self.assertRaises(SystemExit):
            xr.apply(self.root, self.run_dir, True)
        self.assertIn('抜け漏れが 1 件残っています', xr.gate(self.run_dir)['reasons'])
        self.assertIn('後退が 1 件残っています', xr.gate(self.run_dir)['reasons'])
        saved['gaps'].update(missing=[], regressions=[])
        write(record, saved)
        self.assertIn('担当の改善または統合が完了していません', xr.gate(self.run_dir)['reasons'])
        self.assertFalse(xr.gate(self.run_dir)['ok'])

    def verified(self, source=None, changed='x = 2\n'):
        if source is not None:
            write(self.root / 'plugins/p/a.py', source)
        for agent in xr.AGENTS:
            self.review_result(self.run_dir, agent)
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude')])
        self.quiet(xr.improve, self.root, self.run_dir)
        work = xr.space(self.run_dir) / 'improve/claude'
        write(work / 'plugins/p/a.py', changed)
        write(work / 'plugins/p/test_a.py', 'assert True\n')
        # Grok などの利用者フックが作業コピーに残す状態。秘密を含むので差分に入れない。
        write(work / '.artifact-delivery/external-mutation/.guard-key-local', 'secret')
        finish_result(self.run_dir, 'improve', 'claude', {'summary': '修正', 'done': [], 'skipped': []})

        def gaps(root, run, phase, agent, **_):
            return finish_result(run, phase, agent, gaps_result())

        with patch.object(xr, 'tests', return_value=[{'command': 'test', 'code': 0, 'tail': ''}]), \
                patch.object(xr, 'agent_run', side_effect=gaps):
            return xr.verify(self.root, self.run_dir)

    def test_failed_reevaluation_invalidates_previous_pass(self):
        self.verified()
        checks = xr.read_json(self.run_dir / 'verify/checks.json')
        target = {'skill': 'run-cross-review', 'run_dir': self.run_dir.relative_to(self.root).as_posix()}
        record = {'run_id': self.run_dir.name, 'target': target, 'patch_sha256': checks['patch_sha256'],
                  'inputs': checks['inputs'], 'checks_sha256': xr.sha256(self.run_dir / 'verify/checks.json'),
                  'result': {'target': target, 'verdict': 'pass'}}
        with patch.object(xr.verdict_checker, 'validate', return_value=[]):
            xr.record_evaluation(self.root, self.run_dir, record)
            self.assertTrue(xr.evaluation_ok(self.root, self.run_dir))
            record['result']['verdict'] = 'needs_work'
            with self.assertRaises(SystemExit):
                xr.record_evaluation(self.root, self.run_dir, record)
            self.assertFalse(xr.evaluation_ok(self.root, self.run_dir))
            self.assertEqual(xr.read_json(self.run_dir / 'verify/evaluation.json')['result']['verdict'], 'needs_work')

    @patch.object(xr, 'evaluation_problems', return_value=[])
    def test_test_start_exception_rolls_back(self, _evaluation):
        self.verified()
        with patch.object(xr, 'tests', side_effect=OSError('起動失敗')), self.assertRaises(SystemExit):
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 1\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())

    @patch.object(xr, 'evaluation_problems', return_value=[])
    def test_verified_patch_applies_with_approval(self, _evaluation):
        checks = self.verified()
        self.assertEqual(checks['agents']['claude']['tool_state'], ['.artifact-delivery/'])
        self.assertEqual(checks['base_files'], {'plugins/p/a.py': xr.sha256(self.root / 'plugins/p/a.py'),
                                                'plugins/p/test_a.py': None})
        self.assertEqual(xr.gate(self.run_dir), {'ok': True, 'reasons': []})
        self.assertIn('思考法: 確認済み 30/30', xr.status(self.run_dir))
        self.assertIn('8条件: 8/8 合格', xr.status(self.run_dir))
        # パッチが触らないファイルが並行作業で変わっても、反映は止めない（T21 の本人判断）。
        write(self.root / 'plugins/p/b.py', 'y = 9\n')
        self.assertFalse(self.quiet(xr.apply, self.root, self.run_dir, False))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 1\n')
        ran = []
        with patch.object(xr, 'tests', side_effect=lambda folder, output: ran.append(folder) or [
                {'command': 'test', 'code': 0, 'tail': ''}]):
            self.assertTrue(self.quiet(xr.apply, self.root, self.run_dir, True))
        self.assertEqual(ran, [self.root])
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 2\n')
        self.assertFalse((self.root / '.artifact-delivery').exists())
        self.assertEqual((self.run_dir / 'apply-backup/plugins/p/a.py').read_text(), 'x = 1\n')
        applied = json.loads((self.run_dir / 'applied.json').read_text())
        self.assertEqual((applied['files'], applied['created']), (['plugins/p/a.py', 'plugins/p/test_a.py'],
                                                                  ['plugins/p/test_a.py']))
        self.assertEqual((applied['tests_ok'], applied['restored'], applied['kept']), (True, [], []))
        with self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('検証後に次のファイルが変わったため反映しません: plugins/p/a.py、plugins/p/test_a.py',
                      str(stopped.exception))

    @patch.object(xr, 'evaluation_problems', return_value=[])
    def test_apply_rolls_back_when_tests_fail_after_applying(self, _evaluation):
        self.verified()
        failed = [{'command': 'test', 'code': 1, 'tail': '失敗'}]
        with patch.object(xr, 'tests', return_value=failed), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('反映したファイルを戻しました', str(stopped.exception))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 1\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())
        applied = json.loads((self.run_dir / 'applied.json').read_text())
        self.assertEqual((applied['tests_ok'], applied['tests'], applied['restored'], applied['kept']),
                         (False, failed, ['plugins/p/a.py', 'plugins/p/test_a.py'], []))

        def peer_edit(folder, output):
            write(folder / 'plugins/p/a.py', '並行作業の変更\n')
            return failed

        with patch.object(xr, 'tests', side_effect=peer_edit), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('戻していないファイル: plugins/p/a.py', str(stopped.exception))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), '並行作業の変更\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())
        applied = json.loads((self.run_dir / 'applied.json').read_text())
        self.assertEqual((applied['restored'], applied['kept']), (['plugins/p/test_a.py'], ['plugins/p/a.py']))

    @patch.object(xr, 'evaluation_problems', return_value=[])
    def test_apply_rollback_keeps_nonoverlapping_peer_edit(self, _evaluation):
        # backup を写す戻し方では、反映後に別の作業が入れた行まで消えた。パッチの部分だけを外すので、重ならない行は残る。
        lines = [f'v{n} = {n}\n' for n in range(12)]
        self.verified(source=''.join(lines), changed='v0 = 100\n' + ''.join(lines[1:]))
        failed = [{'command': 'test', 'code': 1, 'tail': '失敗'}]

        def peer_edit(folder, output):
            target = self.root / 'plugins/p/a.py'
            write(target, target.read_text().replace('v11 = 11\n', 'v11 = 並行作業\n'))
            return failed

        with patch.object(xr, 'tests', side_effect=peer_edit), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertNotIn('戻していないファイル', str(stopped.exception))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), ''.join(lines[:11]) + 'v11 = 並行作業\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())
        applied = json.loads((self.run_dir / 'applied.json').read_text())
        self.assertEqual((applied['restored'], applied['kept']), (['plugins/p/a.py', 'plugins/p/test_a.py'], []))

    @patch.object(xr, 'evaluation_problems', return_value=[])
    def test_apply_requires_recorded_base_files_for_the_patch(self, _evaluation):
        checks = self.verified()
        write(self.run_dir / 'verify/checks.json', {**checks, 'base_files': {'plugins/p/a.py': None}})
        self.assertTrue(xr.gate(self.run_dir)['ok'])
        with self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, False)
        self.assertIn('検証時の記録がありません', str(stopped.exception))

    def test_gate_rejects_missing_records_failed_exit_and_changed_patch(self):
        checks = self.verified()
        record = self.run_dir / 'verify/checks.json'
        for key in ('missing', 'regressions'):
            changed = {**checks, 'gaps': {k: v for k, v in checks['gaps'].items() if k != key}}
            write(record, changed)
            self.assertFalse(xr.gate(self.run_dir)['ok'])
        write(record, checks)
        gaps_exit = self.run_dir / 'gaps/codex/exit.json'
        write(gaps_exit, {'code': 1, 'ok': False})
        self.assertIn('抜け漏れ確認の成功記録が一致しません', xr.gate(self.run_dir)['reasons'])
        self.verified()
        (self.run_dir / 'verify/merged.patch').write_text('変更されたパッチ')
        self.assertIn('検証済みパッチの識別値が一致しません', xr.gate(self.run_dir)['reasons'])

    def test_gate_rejects_unverified_method_and_changed_base(self):
        self.verified()
        review = self.run_dir / 'review/grok/result.json'
        data = json.loads(review.read_text())
        data['coverage'][0]['status'] = 'unverified'
        write(review, data)
        self.assertIn('30思考法に未実施または未確認の項目が残っています', xr.gate(self.run_dir)['reasons'])
        self.assertIn('検証後に段階の記録が変わりました', xr.gate(self.run_dir)['reasons'])
        write(xr.space(self.run_dir) / 'base/README.md', '検証後の変更')
        self.assertIn('検証した改善対象の版が一致しません', xr.gate(self.run_dir)['reasons'])

    def test_feedback_is_required_for_gate_and_bound_to_prepared_and_current_rules(self):
        checks = self.verified()
        metadata = self.run_dir / 'run.json'
        original = xr.read_json(metadata)
        rules_path = xr.editorial_feedback.RULES_PATH
        updated = xr.read_json(self.root / rules_path)
        updated['rules'][0]['requirement'] += '追加の確認。'
        with patch.object(xr, 'evaluation_problems', return_value=[]):
            write(self.root / rules_path, updated)
            self.assertFalse(xr.final_decision(self.root, self.run_dir)['ok'])
        base_rules = xr.space(self.run_dir) / 'base' / rules_path
        write(base_rules, updated)
        self.assertIn('準備時と改善対象の再発防止基準が一致しません。prepare から再実行してください',
                      xr.gate(self.run_dir)['reasons'])
        # 旧形式の実行記録でも、ハッシュを取り直すだけでは基準の検証を省略できない。
        write(metadata, {key: value for key, value in original.items() if key != 'feedback_rules'})
        write(self.run_dir / 'verify/checks.json', {**checks, 'inputs': xr.verification_inputs(self.run_dir)})
        self.assertIn('再発防止基準の準備記録を確認できません。prepare から再実行してください',
                      xr.gate(self.run_dir)['reasons'])

    def test_verify_ignores_failed_improvement_result(self):
        self.verified()
        write(self.run_dir / 'improve/claude/exit.json', {'code': 1, 'ok': False})
        with patch.object(xr, 'tests', return_value=[{'command': 'test', 'code': 0, 'tail': ''}]):
            xr.codex_allowance.return_value = (False, '上限')
            checks = xr.verify(self.root, self.run_dir)
        self.assertEqual(checks['agents']['claude']['problems'], ['改善の成功記録がありません'])
        self.assertEqual((self.run_dir / 'verify/merged.patch').read_text(), '')
        self.assertFalse(xr.gate(self.run_dir)['ok'])

    def test_verify_rejects_changed_tasks_and_mutation_during_tests(self):
        self.verified()
        tasks = self.run_dir / 'tasks.json'
        write(tasks, [task('T2', ['plugins/p/a.py'], 'claude')])
        with self.assertRaises(SystemExit):
            xr.verify(self.root, self.run_dir)
        self.verified()

        def changed(folder, output):
            write(folder / 'plugins/p/a.py', '検証中の変更\n')
            return [{'command': 'test', 'code': 0, 'tail': ''}]

        def gaps(root, run, phase, agent, **_):
            return finish_result(run, phase, agent, gaps_result())

        with patch.object(xr, 'tests', side_effect=changed), patch.object(xr, 'agent_run', side_effect=gaps):
            checks = xr.verify(self.root, self.run_dir)
        self.assertFalse(checks['tested_patch_matches'])
        self.assertIn('検証済みパッチの識別値が一致しません', xr.gate(self.run_dir)['reasons'])

    def test_verify_without_allowance_skips_gap_check(self):
        write(self.run_dir / 'tasks.json', [])
        self.quiet(xr.improve, self.root, self.run_dir)
        write(self.run_dir / 'gaps/codex/result.json', {'verdict': 'pass', 'missing': [], 'regressions': []})
        xr.codex_allowance.return_value = (False, '上限')
        with patch.object(xr, 'tests', return_value=[{'command': 't', 'code': 1, 'tail': ''}]):
            checks = xr.verify(self.root, self.run_dir)
        self.assertEqual((checks['tests_ok'], checks['gaps'], checks['agents']), (False, None, {}))
        self.assertEqual(json.loads((self.run_dir / 'gaps/codex/exit.json').read_text())['detail'], '上限')
        # 基準版の写しでも同じ項目が落ちるので、パッチで起きた失敗ではなく要確認として止める。
        self.assertEqual(checks['test_changes'], {'regressed': [], 'pre_existing': ['t']})
        self.assertIn('基準版でも落ちるテストがあります（要確認: t）。前からの失敗なので合格扱いにしません',
                      xr.gate(self.run_dir)['reasons'])
        self.assertIn('Codexの抜け漏れ確認が通っていません（未実施）', xr.gate(self.run_dir)['reasons'])
        with self.assertRaises(SystemExit):
            xr.apply(self.root, self.run_dir, True)
        (self.run_dir / 'verify/merged.patch').write_text('')
        with self.assertRaises(SystemExit):
            xr.apply(self.root, self.run_dir, True)
        self.assertIn('テスト: 不合格', xr.status(self.run_dir))
        write(self.run_dir / 'verify/checks.json', {**checks, 'tests_ok': True})
        (self.run_dir / 'verify/merged.patch').write_text('+++ b/x\n')
        with self.assertRaises(SystemExit) as stopped:
            xr.apply(self.root, self.run_dir, True)
        self.assertIn('未実施', str(stopped.exception))

    def test_tests_reports_each_command_and_errors(self):
        done = subprocess.CompletedProcess([], 0, stdout='ok', stderr='')
        with patch.object(xr.subprocess, 'run', side_effect=[done, OSError('node がありません')]):
            results = xr.tests(self.root, self.root / 'coverage')
        self.assertEqual(results[0], {'command': 'tools/test-coverage.py --output ' + str(self.root / 'coverage'),
                                      'code': 0, 'tail': 'ok'})
        self.assertEqual((results[1]['code'], results[1]['tail']), (None, 'node がありません'))

    def test_status_shows_running_stopped_and_counts(self):
        self.review_result(self.run_dir, 'codex', 2)
        write(self.run_dir / 'review/codex/exit.json', {'ok': True})
        write(self.run_dir / 'review/grok/exit.json', {'ok': False, 'code': 1})
        write(self.run_dir / 'review/claude/prompt.md', '')
        (self.run_dir / 'improve/grok').mkdir(parents=True)
        with patch.object(xr, 'alive', side_effect=[True, False]):
            text = xr.status(self.run_dir)
        self.assertIn('review      Claude Code 実行中', text)
        self.assertIn('Codex       成功（2件）', text)
        self.assertIn('Grok        停止（1）', text)
        self.assertIn('improve     Grok        中断', text)

    def test_sync_db_ingests_into_shared_history_database(self):
        self.review_result(self.run_dir, 'codex', 2)
        shutil.copy2(GROWTH / 'monitoring_db.py', self.root / 'tools/growth/monitoring_db.py')
        sys.modules.pop('monitoring_db', None)
        self.addCleanup(sys.modules.pop, 'monitoring_db', None)
        counts = xr.sync_db(self.root)
        self.assertGreaterEqual(counts['imported'], 1)
        self.assertTrue((self.root / 'knowledge/local/analytics-history.sqlite3').is_file())


class MainTest(Base):
    def main(self, *args):
        return self.quiet(xr.main, ['--repo-root', str(self.root), *args])

    def test_reassign_and_improve_agent_route_to_their_functions(self):
        self.assertEqual(self.main('prepare'), 0)
        run = xr.latest_run(self.root)
        with patch.object(xr, 'improve', return_value=[]) as improve:
            self.main('improve')
            self.main('improve', '--agent', 'grok')
        self.assertEqual([item.args for item in improve.call_args_list], [(self.root, run, None), (self.root, run, 'grok')])
        write(run / 'consolidated.md', '# 統合結果\n')
        with patch.object(xr, 'reassign', return_value=[task('T1', []), task('T2', [], decision='reject')]) as reassign, \
                patch.object(xr, 'sync_db') as sync:
            self.main('reassign')
        reassign.assert_called_once_with(run)
        sync.assert_called_once_with(self.root)
        self.assertIn('採用 1件 / 全2件', self.output)
        with redirect_stdout(io.StringIO()), patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            xr.main(['--repo-root', str(self.root), 'improve', '--agent', 'gemini'])

    def test_rejects_non_repository_root(self):
        with redirect_stdout(io.StringIO()), patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            xr.main(['--repo-root', self.tmp.name, 'status'])

    def test_commands_route_to_each_phase(self):
        self.assertEqual(self.main('prepare'), 0)
        self.assertIn('準備完了', self.output)
        run = xr.latest_run(self.root)
        with patch.object(xr, 'review', return_value=['claude']) as review, \
                patch.object(xr, 'wait', side_effect=[[], ['claude']]):
            self.main('review', '--wait')
            self.assertIn('未完了の担当', self.output)
            self.main('review', '--run', str(run), '--wait')
            self.assertIn('時間内に終わらなかった担当: claude', self.output)
        self.assertEqual(review.call_args.args, (self.root, run))
        with patch.object(xr, 'improve', return_value=[]):
            self.main('improve')
        write(run / 'consolidated.md', '# 統合結果\n')
        with patch.object(xr, 'consolidate', return_value=[task('T1', []), task('T2', [], decision='reject')]), \
                patch.object(xr, 'sync_db') as sync:
            self.main('consolidate')
            self.assertIn('採用 1件 / 全2件', self.output)
            with patch.object(xr, 'verify', return_value={'tests_ok': True, 'gaps': None}):
                self.main('verify')
                self.assertIn('"tests_ok": true', self.output)
                self.assertIn('verify の結果がありません', self.output)
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(self.main('gate'), 1)
        write(run / 'verify/checks.json', {'tests_ok': True, 'gaps': {'verdict': 'pass', 'missing': [], 'regressions': []}})
        self.assertEqual(self.main('gate', '--run', str(run)), 1)
        self.assertIn('"ok": false', self.output)
        with patch.object(xr, 'apply', side_effect=[False, True]):
            self.main('apply')
            self.assertIn('確認のみ', self.output)
            self.main('apply', '--approve')
            self.assertIn('反映しました', self.output)
        with patch.object(xr, 'agent_run', side_effect=[{'ok': True}, {'ok': False}]):
            self.assertEqual(self.main('agent-run', '--run', str(run), '--phase', 'review', '--agent', 'grok'), 0)
            self.assertEqual(self.main('agent-run', '--run', str(run), '--phase', 'review', '--agent', 'grok'), 1)

    def test_cycle_runs_every_phase_in_order(self):
        order = []
        with patch.object(xr, 'review', side_effect=lambda *a: order.append('review') or ['claude']), \
                patch.object(xr, 'wait', side_effect=lambda run, phase, agents: order.append(f'wait-{phase}') or []), \
                patch.object(xr, 'consolidate', side_effect=lambda *a: order.append('consolidate')), \
                patch.object(xr, 'improve', side_effect=lambda *a: order.append('improve') or []), \
                patch.object(xr, 'verify', side_effect=lambda *a: order.append('verify')), \
                patch.object(xr, 'sync_db', side_effect=lambda *a: order.append('db')), \
                patch.object(xr, 'gate', return_value={'ok': True, 'reasons': []}):
            self.assertEqual(self.main('cycle'), 0)
        self.assertEqual(order, ['review', 'wait-review', 'consolidate', 'improve', 'wait-improve', 'verify', 'db'])


OK_TESTS = [{'command': 'test', 'code': 0, 'tail': ''}]
# 判定の後に差し替えられたら当たってしまう、パッチの対象外のファイルを変える偽のパッチ。
OTHER_PATCH = ('diff --git a/plugins/p/b.py b/plugins/p/b.py\n--- a/plugins/p/b.py\n+++ b/plugins/p/b.py\n'
               '@@ -1 +1 @@\n-y = 1\n+y = 666\n')
COVERAGE_TOOL = REPO / 'tools/test-coverage.py'


def evaluator_result(target, verdict='pass'):
    """読み取り専用の評価者が返す結果の偽物。規則は本物の rubric から作り、12件すべてに理由を付ける。"""
    rubric = xr.verdict_checker.load_rubric()
    skill = target['skill']
    rules = []
    for rule in rubric['rules']:
        applies = skill in rule.get('targets', [])
        status = 'not_applicable' if not applies else 'fail' if verdict != 'pass' and rule['id'] == 'SLG-009' else 'pass'
        if not applies:
            reason = f"{rule['id']} は {skill} の規則ではないため対象外"
        elif rule['id'] == 'SLG-009':
            reason = ('Codex は起動の直前に利用枠を確かめた。Claude と Grok は'
                      '「残量の確認方法なし（利用者の判断待ち）」と記録した')
        else:
            reason = f"{rule['id']} を検証の記録と差分で確かめた"
        # 評価規則が pass の理由に求める語（pass_reason_mentions）があれば、すべて含める。
        missing = [word for word in rule.get('pass_reason_mentions', []) if word not in reason]
        rules.append({'id': rule['id'], 'status': status, 'reason': reason + ''.join(f'・{word}' for word in missing)})
    findings = [] if verdict == 'pass' else [{
        'rule_id': 'SLG-009', 'severity': 'high', 'location': 'review/codex/allowance.json',
        'evidence': '偽の所見', 'suggested_fix': '起動の直前に利用枠を確かめ直す',
        'return_to': 'user' if verdict == 'blocked' else 'improve'}]
    mechanical = [{'script': spec['script'], 'exit_code': 0, 'failed': [], 'args': list(spec.get('args', []))}
                  for spec in rubric['evaluation']['mechanical'][skill]]
    return {'target': target, 'summary': '偽の評価', 'rules': rules, 'findings': findings,
            'mechanical': mechanical, 'verdict': verdict}


class Verified(Base):
    """改善から検証までを模擬で済ませた状態を作る。テストは持たない。"""

    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)

    def improved(self, source=None, changed='x = 2\n'):
        if source is not None:
            write(self.root / 'plugins/p/a.py', source)
        for agent in xr.AGENTS:
            self.review_result(self.run_dir, agent)
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude')])
        self.quiet(xr.improve, self.root, self.run_dir)
        work = xr.space(self.run_dir) / 'improve/claude'
        write(work / 'plugins/p/a.py', changed)
        write(work / 'plugins/p/test_a.py', 'assert True\n')
        finish_result(self.run_dir, 'improve', 'claude', {'summary': '修正', 'done': [], 'skipped': []})

    def verified(self, source=None, changed='x = 2\n', tests=None):
        self.improved(source, changed)

        def gaps(root, run, phase, agent, **_):
            return finish_result(run, phase, agent, gaps_result())

        with patch.object(xr, 'tests', side_effect=tests or (lambda folder, output: OK_TESTS)), \
                patch.object(xr, 'agent_run', side_effect=gaps):
            return self.quiet(xr.verify, self.root, self.run_dir)

    def text(self, path):
        return (self.root / path).read_text()

    def record(self, verdict='pass', **changes):
        checks = xr.read_json(self.run_dir / 'verify/checks.json')
        target = {'skill': 'run-cross-review', 'run_dir': self.run_dir.relative_to(self.root).as_posix()}
        return {'run_id': self.run_dir.name, 'target': target, 'patch_sha256': checks['patch_sha256'],
                'inputs': checks['inputs'], 'checks_sha256': xr.sha256(self.run_dir / 'verify/checks.json'),
                'result': evaluator_result(target, verdict), **changes}


class LaunchGateTest(Base):
    """T5: 起動の直前の判定。Codex は利用枠を確かめ、Claude・Grok は利用者の判断待ちと記録する。"""

    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)

    def allowance(self, phase, agent):
        return xr.read_json(self.run_dir / phase / agent / 'allowance.json')

    def test_review_checks_all_three_agents_right_before_launch(self):
        xr.codex_allowance.return_value = (False, '利用上限に達しているためAIを停止')
        self.assertEqual(self.quiet(xr.review, self.root, self.run_dir), ['claude', 'grok'])
        codex = self.allowance('review', 'codex')
        self.assertEqual((codex['ok'], codex['method'], codex['reason'], codex['run'], codex['phase']),
                         (False, 'codex-app-server', '利用上限に達しているためAIを停止', self.run_dir.name, 'review'))
        self.assertEqual(xr.read_json(self.run_dir / 'review/codex/exit.json')['detail'], '利用上限に達しているためAIを停止')
        for agent in ('claude', 'grok'):
            record = self.allowance('review', agent)
            self.assertEqual((record['ok'], record['method'], record['pending_user'], record['reason']),
                             (True, 'none', True, '残量の確認方法なし（利用者の判断待ち）'))
            self.assertIn(f'{xr.LABELS[agent]} review: 残量の確認方法なし（利用者の判断待ち）', self.output)
        # 確認の途中の例外は、止める側に倒して理由を残す。
        xr.codex_allowance.side_effect = RuntimeError('応答なし')
        self.assertEqual(self.quiet(xr.review, self.root, self.run_dir), ['claude', 'grok'])
        self.assertEqual(self.allowance('review', 'codex')['reason'], '利用枠を確認できないためAIを停止（RuntimeError）')

    def test_codex_limit_of_eighty_percent_and_extra_billing_live_in_shared_gate(self):
        def usage(percent, **limit):
            return {'ordinaryUsageAllowed': True,
                    'rateLimits': {'primary': {'usedPercent': percent}, 'secondary': {'usedPercent': 10}, **limit}}

        self.assertEqual(xr.launcher.USAGE_LIMIT, 80)
        self.assertEqual(xr.launcher.allowance_decision(usage(79.9)), (True, 'サブスク利用余裕を確認'))
        self.assertEqual(xr.launcher.allowance_decision(usage(80))[0], False)
        self.assertEqual(xr.launcher.allowance_decision(usage(10, spendControlReached=True)),
                         (False, '利用上限に達しているためAIを停止'))
        self.assertEqual(xr.launcher.allowance_decision({'ordinaryUsageAllowed': False})[0], False)

    def test_real_launch_refuses_without_allowance_and_hands_over_a_one_time_ticket(self):
        xr.codex_allowance.return_value = (False, '上限')
        with patch.object(xr.subprocess, 'run') as tmux:
            with self.assertRaises(SystemExit) as stopped:
                self.quiet(REAL_LAUNCH, self.root, self.run_dir, 'review', 'codex')
            self.assertEqual(str(stopped.exception), 'Codex review は起動できません: 上限')
            other = self.quiet(xr.allowance, self.root, self.run_dir, 'improve', 'claude')
            with self.assertRaises(SystemExit):
                REAL_LAUNCH(self.root, self.run_dir, 'review', 'claude', other)
        tmux.assert_not_called()
        xr.codex_allowance.return_value = (True, '利用枠あり')
        xr.stage(self.run_dir, 'review', 'codex')
        with patch.object(xr.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as tmux:
            name = REAL_LAUNCH(self.root, self.run_dir, 'review', 'codex')
        self.assertEqual(name, f'xr-{self.run_dir.name}-review-codex')
        inner = shlex.split(tmux.call_args.args[0][-1])
        ticket = inner[inner.index('--allowance') + 1]
        record = self.allowance('review', 'codex')
        self.assertEqual((record['ticket'], record['used'], record['ok'], record['method']),
                         (ticket, None, True, 'codex-app-server'))
        # 子は札を引き継ぐので、利用枠を確かめ直さない。
        xr.codex_allowance.reset_mock()
        result = {'summary': 's', 'findings': [], 'coverage': coverage('codex')}
        with patch.object(xr.subprocess, 'Popen', popen(result)):
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'codex', ticket=ticket, beat=0)
        self.assertTrue(status['ok'])
        xr.codex_allowance.assert_not_called()
        self.assertIsNotNone(self.allowance('review', 'codex')['used'])
        self.assertEqual(status['allowance']['method'], 'codex-app-server')
        # 同じ札は2回使えない。判定し直して、上限なら起動しない。
        xr.codex_allowance.return_value = (False, '上限')
        with patch.object(xr.subprocess, 'Popen') as started:
            status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', 'codex', ticket=ticket)
        started.assert_not_called()
        xr.codex_allowance.assert_called_once()
        self.assertEqual((status['code'], status['detail']), ('skipped', '上限'))
        self.assertIn('Codex review 起動せず: 上限', self.output)

    def test_handoff_accepts_only_a_fresh_matching_unused_ticket(self):
        path = self.run_dir / 'review/codex/allowance.json'
        fresh = datetime.now(timezone.utc)

        def offer(**changes):
            write(path, {'agent': 'codex', 'ok': True, 'reason': '利用枠あり', 'method': 'codex-app-server',
                         'checked_at': fresh.isoformat(), 'removed_env': [], 'run': self.run_dir.name,
                         'phase': 'review', 'ticket': 'a' * 32, 'used': None, **changes})

        cases = {'札なし': ({}, None), '札違い': ({}, 'b' * 32),
                 '期限切れ': ({'checked_at': (fresh - timedelta(seconds=xr.TICKET_SECONDS + 5)).isoformat()}, 'a' * 32),
                 '未来の時刻': ({'checked_at': (fresh + timedelta(seconds=60)).isoformat()}, 'a' * 32),
                 '時差なし': ({'checked_at': datetime.now().isoformat()}, 'a' * 32),
                 '時刻なし': ({'checked_at': None}, 'a' * 32), '使用済み': ({'used': fresh.isoformat()}, 'a' * 32),
                 '不許可': ({'ok': False}, 'a' * 32), '別の段階': ({'phase': 'improve'}, 'a' * 32),
                 '別の実行': ({'run': 'other'}, 'a' * 32), '別の担当': ({'agent': 'claude'}, 'a' * 32)}
        for name, (changes, ticket) in cases.items():
            with self.subTest(name):
                offer(**changes)
                self.assertIsNone(xr.handoff(self.run_dir, 'review', 'codex', ticket))
        offer()
        path.with_name('x').write_text('')
        accepted = xr.handoff(self.run_dir, 'review', 'codex', 'a' * 32)
        self.assertIsNotNone(accepted['used'])
        self.assertIsNone(xr.handoff(self.run_dir, 'review', 'codex', 'a' * 32))
        offer()
        record = xr.read_json(path)
        record.pop('checked_at')
        write(path, record)
        self.assertIsNone(xr.handoff(self.run_dir, 'review', 'codex', 'a' * 32))

    def test_direct_agent_run_checks_allowance_and_ignores_a_forged_ticket(self):
        xr.codex_allowance.return_value = (False, '上限')
        argv = ['--repo-root', str(self.root), 'agent-run', '--run', str(self.run_dir), '--phase', 'consolidate',
                '--agent', 'codex', '--allowance', 'forged']
        with patch.object(xr.subprocess, 'Popen') as started:
            self.assertEqual(self.quiet(xr.main, argv), 1)
            # 親が記録した本物の札があっても、別の札では引き継がない。
            write(self.run_dir / 'consolidate/codex/allowance.json',
                  {**xr.launcher.gate('codex', codex=lambda: (True, '利用枠あり')), 'run': self.run_dir.name,
                   'phase': 'consolidate', 'ticket': 'c' * 32, 'used': None})
            self.assertEqual(self.quiet(xr.main, argv), 1)
        started.assert_not_called()
        self.assertEqual(xr.codex_allowance.call_count, 2)
        self.assertEqual(self.allowance('consolidate', 'codex')['reason'], '上限')
        self.assertEqual(xr.read_json(self.run_dir / 'consolidate/codex/exit.json')['code'], 'skipped')

    def test_consolidate_and_improve_record_the_decision_before_launch(self):
        xr.codex_allowance.return_value = (False, '上限')
        with self.assertRaises(SystemExit) as stopped:
            xr.consolidate(self.root, self.run_dir)
        self.assertEqual(str(stopped.exception), 'Codexの利用枠を確認できないため統合を止めました: 上限')
        self.assertFalse(self.allowance('consolidate', 'codex')['ok'])
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude'),
                                            task('T2', ['plugins/p/b.py'], 'codex')])
        self.assertEqual(self.quiet(xr.improve, self.root, self.run_dir), ['claude'])
        self.assertEqual(self.allowance('improve', 'codex')['reason'], '上限')
        self.assertEqual(xr.read_json(self.run_dir / 'improve/codex/exit.json')['detail'], '上限')
        self.assertFalse(xr.workspace(self.run_dir, 'improve', 'codex').exists())
        self.assertTrue(self.allowance('improve', 'claude')['pending_user'])
        self.assertIn('Claude Code improve: 残量の確認方法なし（利用者の判断待ち）', self.output)
        self.assertIsNone(self.allowance('improve', 'grok'))


class BoundaryTest(Base):
    """T6: 偽の実データ・秘密・他の担当のコピーを置き、3つの CLI の設定がそれぞれを拒むことを確かめる。"""

    def setUp(self):
        super().setUp()
        self.run_dir = self.quiet(xr.prepare, self.root)
        self.home = Path(self.tmp.name).resolve() / 'home'
        self.secrets = [write(self.home / '.ssh/id_fake', '偽の鍵\n'), write(self.home / '.codex/auth.json', '{"x": 1}\n')]
        for agent in xr.AGENTS:
            write(xr.workspace(self.run_dir, 'improve', agent) / 'plugins/p/a.py', f'{agent}\n')
        self.folder = xr.stage(self.run_dir, 'review', 'claude')

    def covered(self, rules, path, kind='Read'):
        """path が rules のどれかで拒まれるか。~ は偽の HOME、//abs は絶対パスとして読む。"""
        for rule in rules:
            found = re.fullmatch(kind + r'\((.+)/\*\*\)', rule)
            if not found:
                continue
            base = found.group(1)
            base = self.home / base[2:] if base.startswith('~/') else Path(base[1:] if base.startswith('//') else base)
            if Path(path).is_relative_to(base):
                return True
        return False

    def forbidden(self, agent):
        peers = [xr.workspace(self.run_dir, 'improve', other) / 'plugins/p/a.py' for other in xr.AGENTS if other != agent]
        return [self.root / 'knowledge/local/private.json', self.root / 'README.md', *self.secrets, *peers]

    def test_claude_denies_private_data_secrets_peers_and_network(self):
        for phase in ('review', 'improve'):
            ws = xr.workspace(self.run_dir, phase, 'claude')
            cmd = xr.command(self.root, 'claude', phase, self.folder, ws)
            denied = cmd[cmd.index('--disallowedTools') + 1:]
            allowed = cmd[cmd.index('--allowedTools') + 1:cmd.index('--disallowedTools')]
            for path in self.forbidden('claude'):
                self.assertTrue(self.covered(denied, path), (phase, path))
            self.assertFalse(self.covered(denied, ws / 'plugins/p/a.py'))
            for tool in ('WebFetch', 'WebSearch', 'Bash'):
                self.assertIn(tool, denied)
                self.assertNotIn(tool, allowed)
            self.assertNotIn('Bash', cmd[cmd.index('--tools') + 1].split(','))
            self.assertIn('--strict-mcp-config', cmd)
        # 改善で書けるのは担当のコピーだけ。本物の作業ツリー・他の担当・基準版・統合の場所・秘密への編集を拒む。
        others = [self.root / 'README.md', *self.forbidden('claude')[2:], xr.space(self.run_dir) / 'base/README.md',
                  xr.space(self.run_dir) / 'merged/README.md']
        for path in others:
            self.assertTrue(self.covered(denied, path, 'Edit'), path)
        self.assertFalse(self.covered(denied, ws / 'plugins/p/a.py', 'Edit'))

    def test_grok_denies_private_data_secrets_peers_and_network(self):
        for phase in ('review', 'improve'):
            ws = xr.workspace(self.run_dir, phase, 'grok')
            cmd = xr.command(self.root, 'grok', phase, self.folder, ws)
            rules = [cmd[index + 1] for index, item in enumerate(cmd) if item == '--deny']
            for path in self.forbidden('grok'):
                self.assertTrue(self.covered(rules, path), (phase, path))
            self.assertFalse(self.covered(rules, ws / 'plugins/p/a.py'))
            for flag in ('--disable-web-search', '--no-subagents', '--no-memory'):
                self.assertIn(flag, cmd)
            self.assertEqual(cmd[cmd.index('--disallowed-tools') + 1], 'search_tool,use_tool')
            self.assertNotIn('run_terminal_command', cmd[cmd.index('--tools') + 1])
            self.assertEqual(cmd[cmd.index('--cwd') + 1], str(ws))

    def test_codex_is_read_only_offline_and_writes_only_its_copy_and_private_tmp(self):
        tmp = xr.private_dir(xr.space(self.run_dir) / 'tmp/improve-codex')
        for phase in ('review', 'improve'):
            ws = xr.workspace(self.run_dir, phase, 'codex')
            cmd = xr.command(self.root, 'codex', phase, self.folder, ws, tmp)
            settings = [cmd[index + 1] for index, item in enumerate(cmd) if item == '-c']
            for setting in ('sandbox_workspace_write.network_access=false',
                            'sandbox_workspace_write.exclude_tmpdir_env_var=true',
                            'sandbox_workspace_write.exclude_slash_tmp=true', 'model_provider="openai"'):
                self.assertIn(setting, settings)
            self.assertIn('--ignore-user-config', cmd)
            self.assertEqual(cmd[cmd.index('-C') + 1], str(ws))
            roots = [json.loads(item.split('=', 1)[1]) for item in settings if 'writable_roots' in item]
            if phase == 'review':
                self.assertEqual((cmd[cmd.index('--sandbox') + 1], roots), ('read-only', []))
            else:
                self.assertEqual((cmd[cmd.index('--sandbox') + 1], roots), ('workspace-write', [[str(tmp)]]))
            # 書ける範囲（作業フォルダーと writable_roots）に、実データ・秘密・他の担当のコピーが入らない。
            writable = [ws, *(Path(item) for group in roots for item in group)]
            for path in self.forbidden('codex'):
                self.assertFalse(any(path.is_relative_to(base) for base in writable), (phase, path))

    def test_env_drops_fake_keys_and_records_only_their_names(self):
        environ = {'HOME': str(self.home), 'PATH': '/usr/bin:/bin', 'LANG': 'C', 'OPENAI_API_KEY': 'sk-fake-1111',
                   'ANTHROPIC_API_KEY': 'fake-2222', 'XAI_API_KEY': 'fake-3333', 'OPENAI_BASE_URL': 'https://fake.invalid'}
        payloads = {'claude': lambda r: {'structured_output': r}, 'grok': lambda r: {'structuredOutput': r},
                    'codex': lambda r: r}
        for agent in xr.AGENTS:
            with self.subTest(agent):
                xr.stage(self.run_dir, 'review', agent)
                calls = []
                result = {'summary': 's', 'findings': [], 'coverage': coverage(agent)}
                with patch.dict(os.environ, environ, clear=True), \
                        patch.object(xr.subprocess, 'Popen', popen(payloads[agent](result), (0,), calls)):
                    status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', agent)
                self.assertTrue(status['ok'])
                env = calls[0]['env']
                self.assertEqual(env, {'HOME': str(self.home), 'PATH': '/usr/bin:/bin', 'LANG': 'C',
                                       'TMPDIR': str(xr.space(self.run_dir) / f'tmp/review-{agent}')})
                record = (self.run_dir / f'review/{agent}/allowance.json').read_text()
                self.assertEqual(json.loads(record)['removed_env'],
                                 ['ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'XAI_API_KEY'])
                for value in ('sk-fake-1111', 'fake-2222', 'fake-3333', 'fake.invalid'):
                    self.assertNotIn(value, record)
                self.assertEqual(status['allowance']['method'], 'codex-app-server' if agent == 'codex' else 'none')

    def test_agent_run_stops_when_the_boundary_cannot_be_guaranteed(self):
        snapshot = xr.space(self.run_dir) / 'snapshot'
        link = xr.space(self.run_dir) / 'link'
        link.symlink_to(snapshot)
        home = {'HOME': str(self.home)}
        cases = [('claude', {'workspace': link}, '作業コピーがありません'),
                 ('claude', {'workspace': self.root}, '作業コピーが隔離領域の外にあります'),
                 ('grok', {'workspace': self.root / 'plugins'}, '作業コピーが作業ツリーと重なっています'),
                 ('claude', {'subscription_env': {**home, 'OPENAI_API_KEY': 'sk-fake'}},
                  '許可していない環境変数を渡そうとしています: OPENAI_API_KEY'),
                 ('grok', {'subscription_env': home}, '一時フォルダーが隔離領域の中にありません'),
                 ('grok', {'subscription_env': {**home, 'TMPDIR': self.tmp.name}}, '一時フォルダーが隔離領域の中にありません'),
                 ('codex', {'os_sandbox': False}, 'CodexのOS隔離（sandbox-exec）を確認できません')]
        for agent, changes, problem in cases:
            with self.subTest(problem=problem, agent=agent), ExitStack() as stack:
                for name, value in changes.items():
                    owner = xr.launcher if name == 'os_sandbox' else xr
                    stack.enter_context(patch.object(owner, name, return_value=value))
                started = stack.enter_context(patch.object(xr.subprocess, 'Popen'))
                status = self.quiet(xr.agent_run, self.root, self.run_dir, 'review', agent)
                started.assert_not_called()
                self.assertEqual(status['code'], 'skipped')
                self.assertTrue(status['detail'].startswith('境界を保証できないため起動しません: '))
                self.assertIn(problem, status['detail'])


class EvaluationTest(Verified):
    """T1: 評価者の結果を呼出元が記録し、評価前の機械ゲートと反映前の最終判定を分けて確かめる。"""

    def refused(self, problem):
        """独立評価の問題で反映が止まり、作業ツリーに触れないことを確かめる。"""
        self.assertIn(problem, xr.evaluation_problems(self.root, self.run_dir))
        self.assertFalse(xr.final_decision(self.root, self.run_dir)['ok'])
        with patch.object(xr, 'tests', return_value=OK_TESTS), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual(self.text('plugins/p/a.py'), 'x = 1\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())
        return str(stopped.exception)

    def test_rubric_based_result_passes_real_check_verdict_and_unlocks_apply(self):
        self.verified()
        rubric = xr.verdict_checker.load_rubric()
        record = self.record()
        result = record['result']
        self.assertEqual([item['id'] for item in result['rules']], [rule['id'] for rule in rubric['rules']])
        self.assertEqual(len(result['rules']), 12)
        self.assertTrue(all(item['reason'].strip() for item in result['rules']))
        slg009 = next(item for item in result['rules'] if item['id'] == 'SLG-009')
        for word in ('Codex', 'Claude', 'Grok', '利用者の判断待ち'):
            self.assertIn(word, slg009['reason'])
        self.assertEqual(xr.verdict_checker.validate(result), [])
        for verdict in ('pass', 'needs_work', 'blocked'):
            path = write(Path(self.tmp.name) / f'verdict-{verdict}.json', evaluator_result(record['target'], verdict))
            proc = subprocess.run([sys.executable, str(SCRIPT.parent / 'check_verdict.py'), str(path)],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual((proc.returncode, proc.stdout.strip()), (0, 'ok'), proc.stdout + proc.stderr)
        # 評価前の機械ゲートは通るが、反映前の最終判定は独立評価を待つ。
        argv = ['--repo-root', str(self.root)]
        self.assertEqual(self.quiet(xr.main, [*argv, 'gate']), 0)
        self.assertEqual(self.quiet(xr.main, [*argv, 'gate', '--final']), 1)
        self.assertIn('独立評価の記録がありません（未評価）', self.output)
        payload = write(Path(self.tmp.name) / 'evaluation.json', record)
        self.assertEqual(self.quiet(xr.main, [*argv, 'record-evaluation', '--result', str(payload)]), 0)
        self.assertIn('独立評価を記録しました', self.output)
        self.assertIn('recorded', xr.read_json(self.run_dir / 'verify/evaluation.json'))
        self.assertEqual(self.quiet(xr.main, [*argv, 'gate', '--final']), 0)
        self.assertEqual(xr.final_decision(self.root, self.run_dir), {'ok': True, 'gate': [], 'evaluation': []})
        # 承認なしは確認だけで、作業ツリーに触れない。
        self.assertFalse(self.quiet(xr.apply, self.root, self.run_dir, False))
        self.assertEqual(self.text('plugins/p/a.py'), 'x = 1\n')
        self.assertFalse((self.run_dir / 'applied.json').exists())
        with patch.object(xr, 'tests', return_value=OK_TESTS):
            self.assertTrue(self.quiet(xr.apply, self.root, self.run_dir, True))
        self.assertEqual(self.text('plugins/p/a.py'), 'x = 2\n')

    def test_apply_refuses_unevaluated_other_run_missing_needs_work_and_blocked(self):
        self.verified()
        self.refused('独立評価の記録がありません（未評価）')
        evaluation = self.run_dir / 'verify/evaluation.json'
        with self.assertRaises(SystemExit) as stopped:
            xr.record_evaluation(self.root, self.run_dir, self.record(run_id='20260101-000000'))
        self.assertIn('独立評価が不正、不合格、または評価対象が異なります', str(stopped.exception))
        self.assertFalse(evaluation.exists())
        write(evaluation, self.record(run_id='20260101-000000'))
        self.assertIn('独立評価が未完了か、評価した版と一致しないため反映しません: 別の実行の評価です',
                      self.refused('別の実行の評価です'))
        write(evaluation, self.record(target={'skill': 'run-maintain-site', 'run_dir': 'x'}))
        self.refused('評価の対象スキルか記録の場所が一致しません')
        for broken in (None, 'pass'):
            with self.assertRaises(SystemExit):
                xr.record_evaluation(self.root, self.run_dir, self.record(result=broken))
            write(evaluation, self.record(result=broken))
            self.refused('評価結果がありません')
        with self.assertRaises(SystemExit):
            xr.record_evaluation(self.root, self.run_dir, None)
        incomplete = self.record()
        incomplete['result']['rules'].pop()
        write(evaluation, incomplete)
        self.assertTrue(any(item.startswith('評価結果が規則に合いません: ')
                            for item in xr.evaluation_problems(self.root, self.run_dir)))
        with patch.object(xr.verdict_checker, 'validate', side_effect=KeyError('rules')):
            self.assertIn('評価結果が規則に合いません: 評価結果を検査できません（KeyError）',
                          xr.evaluation_problems(self.root, self.run_dir))
        for verdict in ('needs_work', 'blocked'):
            with self.assertRaises(SystemExit) as stopped:
                xr.record_evaluation(self.root, self.run_dir, self.record(verdict))
            self.assertEqual(str(stopped.exception), '独立評価は不合格です')
            self.assertEqual(xr.read_json(evaluation)['result']['verdict'], verdict)
            self.refused(f'独立評価が pass ではありません（{verdict}）')

    def test_apply_refuses_old_pass_and_reedited_records(self):
        self.verified()
        xr.record_evaluation(self.root, self.run_dir, self.record())
        self.assertTrue(xr.final_decision(self.root, self.run_dir)['ok'])
        evaluation = self.run_dir / 'verify/evaluation.json'
        checks = self.run_dir / 'verify/checks.json'
        saved = checks.read_bytes()
        # 検証の記録を書き直すと（中身が同じでも）、評価した記録と一致しない。
        write(checks, json.dumps(json.loads(saved), ensure_ascii=False))
        self.assertEqual(xr.gate(self.run_dir)['ok'], True)
        self.refused('評価の後に検証の記録が変わりました')
        checks.write_bytes(saved)
        stage_record = self.run_dir / 'improve/claude/result.json'
        kept = stage_record.read_bytes()
        write(stage_record, {'summary': '再編集', 'done': [], 'skipped': []})
        self.refused('評価した検証入力と今の記録が一致しません')
        stage_record.write_bytes(kept)
        merged = self.run_dir / 'verify/merged.patch'
        patch_bytes = merged.read_bytes()
        merged.write_bytes(patch_bytes.replace(b'+x = 2', b'+x = 3'))
        self.assertIn('反映しません: 検証済みパッチの識別値が一致しません',
                      self.refused('評価したパッチと反映するパッチの識別値が一致しません'))
        merged.write_bytes(patch_bytes)
        self.assertTrue(xr.final_decision(self.root, self.run_dir)['ok'])
        # 前の検証への pass を、やり直した検証に持ち込んでも通らない。
        old = evaluation.read_bytes()
        self.verified(changed='x = 3\n')
        self.assertFalse(evaluation.exists())
        evaluation.write_bytes(old)
        self.refused('評価したパッチと反映するパッチの識別値が一致しません')
        self.refused('評価の後に検証の記録が変わりました')

    def test_run_outside_repository_is_explained_without_traceback(self):
        self.verified()
        xr.record_evaluation(self.root, self.run_dir, self.record())
        outside = Path(self.tmp.name).resolve() / 'elsewhere' / self.run_dir.name
        shutil.copytree(self.run_dir, outside)
        expected = (f'実行の記録がリポジトリの外にあります（{outside}）。'
                    '--run にはこのリポジトリの knowledge/local/cross-review/<実行ID> を指定してください')
        self.assertEqual(xr.evaluation_problems(self.root, outside), [expected])
        payload = write(Path(self.tmp.name) / 'evaluation.json', self.record())
        with self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.main, ['--repo-root', str(self.root), 'record-evaluation', '--run', str(outside),
                                 '--result', str(payload)])
        self.assertEqual(str(stopped.exception), expected)
        with self.assertRaises(SystemExit) as stopped:
            xr.evaluation_target(self.root, Path('/nowhere/run'))
        self.assertIn('リポジトリの外', str(stopped.exception))
        self.assertTrue(xr.evaluation_ok(self.root, self.run_dir))

    def test_linked_records_are_accepted_and_denied_to_agents(self):
        self.verified()
        before = xr.evaluation_target(self.root, self.run_dir)
        self.assertEqual(xr.launcher.linked_dirs(self.root), [])
        local = self.root / 'knowledge/local'
        shared = Path(self.tmp.name).resolve() / 'shared'
        local.rename(shared)
        local.symlink_to(shared)
        real = shared / 'cross-review' / self.run_dir.name
        for run in (self.run_dir, real):
            self.assertEqual(xr.evaluation_target(self.root, run), before)
        xr.record_evaluation(self.root, self.run_dir, self.record())
        self.assertTrue(xr.evaluation_ok(self.root, real))
        # リンク先でも、相互レビューの記録の外は拒む。
        for outside in (shared / 'insights/x', shared.parent / 'elsewhere', local / '../../../elsewhere'):
            with self.assertRaises(SystemExit):
                xr.evaluation_target(self.root, outside)
        # 実体のパスを直接指定しても、担当に読ませず書かせない。
        folder = xr.stage(self.run_dir, 'improve', 'claude')
        claude = xr.command(self.root, 'claude', 'improve', folder, Path('/ws'))
        denied = claude[claude.index('--disallowedTools') + 1:]
        self.assertIn(f'Read(/{shared}/**)', denied)
        self.assertIn(f'Edit(/{shared}/**)', denied)
        grok = xr.command(self.root, 'grok', 'review', folder, Path('/ws'))
        self.assertEqual(grok[grok.index(f'Read(/{shared}/**)') - 1], '--deny')


class ApplyTest(Verified):
    """T20: 照合したバイト列を反映が終わるまで固定し、反映を排他にし、失敗しても無関係な変更を残す。"""

    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch.object(xr, 'evaluation_problems', return_value=[]))

    def applied(self):
        return xr.read_json(self.run_dir / 'applied.json')

    def test_patch_replaced_after_the_decision_is_not_applied(self):
        self.verified()
        original = (self.run_dir / 'verify/merged.patch').read_bytes()
        real = xr.final_decision

        def swap(root, run, digest=None):
            decision = real(root, run, digest)
            (run / 'verify/merged.patch').write_text(OTHER_PATCH)
            return decision

        with patch.object(xr, 'final_decision', side_effect=swap), patch.object(xr, 'tests', return_value=OK_TESTS):
            self.assertTrue(self.quiet(xr.apply, self.root, self.run_dir, True))
        self.assertEqual((self.text('plugins/p/a.py'), self.text('plugins/p/b.py')), ('x = 2\n', 'y = 1\n'))
        self.assertEqual((self.run_dir / 'apply/frozen.patch').read_bytes(), original)
        self.assertEqual(self.applied()['patch_sha256'], hashlib.sha256(original).hexdigest())

    def test_frozen_patch_changed_during_checks_stops_before_touching_files(self):
        self.verified()
        real = xr.inv.check_patch

        def tamper(root, patch_file):
            result = real(root, patch_file)
            Path(patch_file).write_text(OTHER_PATCH)
            return result

        with patch.object(xr.inv, 'check_patch', side_effect=tamper), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual(str(stopped.exception), '固定したパッチが検査の途中で変わったため反映しません')
        self.assertEqual((self.text('plugins/p/a.py'), self.text('plugins/p/b.py')), ('x = 1\n', 'y = 1\n'))
        self.assertIsNone(self.applied())

    def test_concurrent_apply_is_refused_while_another_holds_the_lock(self):
        self.verified()
        lock = self.root / 'knowledge/local/cross-review/.apply.lock'
        with lock.open('w') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(SystemExit) as stopped:
                self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual(str(stopped.exception), '別の反映処理が実行中です')
        self.assertEqual(self.text('plugins/p/a.py'), 'x = 1\n')
        self.assertIsNone(self.applied())
        inner = []

        def nested(folder, output):
            with self.assertRaises(SystemExit) as again:
                xr.apply(self.root, self.run_dir, True)
            inner.append(str(again.exception))
            return OK_TESTS

        with patch.object(xr, 'tests', side_effect=nested):
            self.assertTrue(self.quiet(xr.apply, self.root, self.run_dir, True))
        self.assertEqual(inner, ['別の反映処理が実行中です'])
        self.assertEqual(self.applied()['state'], 'applied')

    def test_failed_git_apply_is_recovered_and_keeps_unrelated_changes(self):
        self.verified()
        write(self.root / 'plugins/p/b.py', 'y = 9\n')
        real = xr.git_apply
        seen = []

        def refuse(root, data, *args):
            if not args:
                seen.append(self.applied())
                return subprocess.CompletedProcess([], 1, b'', b'fake: patch failed')
            return real(root, data, *args)

        with patch.object(xr, 'git_apply', side_effect=refuse), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('統合パッチを当てられなかったため止めました（fake: patch failed）', str(stopped.exception))
        self.assertIn('変わっていないファイル: plugins/p/a.py、plugins/p/test_a.py', str(stopped.exception))
        # 作業ツリーに触る前に、変更対象・新規ファイル・退避先が記録されていた。
        backup = self.run_dir / 'apply-backup'
        self.assertEqual((seen[0]['state'], seen[0]['files'], seen[0]['created'], seen[0]['backup']),
                         ('prepared', ['plugins/p/a.py', 'plugins/p/test_a.py'], ['plugins/p/test_a.py'], str(backup)))
        self.assertEqual((backup / 'plugins/p/a.py').read_text(), 'x = 1\n')
        self.assertEqual((self.applied()['state'], self.applied()['untouched'], self.applied()['detail']),
                         ('failed', ['plugins/p/a.py', 'plugins/p/test_a.py'], 'fake: patch failed'))
        self.assertEqual((self.text('plugins/p/a.py'), self.text('plugins/p/b.py')), ('x = 1\n', 'y = 9\n'))

        def halfway(root, data, *args):
            if not args:
                real(root, data)
                raise OSError('途中で止まった')
            return real(root, data, *args)

        with patch.object(xr, 'git_apply', side_effect=halfway), self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('（途中で止まった）', str(stopped.exception))
        self.assertIn('戻したファイル: plugins/p/a.py、plugins/p/test_a.py', str(stopped.exception))
        self.assertEqual((self.applied()['state'], self.applied()['restored']),
                         ('failed', ['plugins/p/a.py', 'plugins/p/test_a.py']))
        self.assertEqual((self.text('plugins/p/a.py'), self.text('plugins/p/b.py')), ('x = 1\n', 'y = 9\n'))
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())

    def test_failure_record_that_cannot_be_saved_is_reported(self):
        self.verified()
        real_write, real_apply = xr.write_json, xr.git_apply

        def broken(path, value):
            if path.name == 'applied.json' and value.get('state') == 'failed':
                raise OSError('書けない')
            return real_write(path, value)

        def refuse(root, data, *args):
            return subprocess.CompletedProcess([], 1, b'', b'') if not args else real_apply(root, data, *args)

        with patch.object(xr, 'write_json', side_effect=broken), patch.object(xr, 'git_apply', side_effect=refuse), \
                self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('（終了コード 1）', str(stopped.exception))
        self.assertIn('（失敗の記録も保存できませんでした: 書けない。事前記録の applied.json を確認してください）',
                      str(stopped.exception))
        self.assertEqual(self.applied()['state'], 'prepared')

    def test_prepare_record_failure_does_not_touch_the_working_tree(self):
        self.verified()
        real_write, real_apply = xr.write_json, xr.git_apply
        touched = []

        def broken(path, value):
            if path.name == 'applied.json' and value.get('state') == 'prepared':
                raise OSError('容量不足')
            return real_write(path, value)

        def watch(root, data, *args):
            if not args:
                touched.append(True)
            return real_apply(root, data, *args)

        with patch.object(xr, 'write_json', side_effect=broken), patch.object(xr, 'git_apply', side_effect=watch), \
                self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual(str(stopped.exception), '反映の事前記録に失敗したため、作業ツリーに触れずに止めました: 容量不足')
        self.assertEqual((touched, self.text('plugins/p/a.py'), self.applied()), ([], 'x = 1\n', None))
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())

    def test_final_record_failure_rolls_back_and_keeps_a_nonoverlapping_peer_edit(self):
        lines = [f'v{n} = {n}\n' for n in range(12)]
        self.verified(source=''.join(lines), changed='v0 = 100\n' + ''.join(lines[1:]))
        real_write = xr.write_json

        def peer_edit(folder, output):
            target = self.root / 'plugins/p/a.py'
            write(target, target.read_text().replace('v11 = 11\n', 'v11 = 並行作業\n'))
            return OK_TESTS

        def broken(path, value):
            if path.name == 'applied.json' and value.get('state') == 'applied':
                raise OSError('書けない')
            return real_write(path, value)

        with patch.object(xr, 'tests', side_effect=peer_edit), patch.object(xr, 'write_json', side_effect=broken), \
                self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertEqual(str(stopped.exception),
                         '反映記録の保存に失敗しました: 書けない。戻したファイル: plugins/p/a.py、plugins/p/test_a.py。'
                         '事前記録の applied.json と apply-backup/ を確認してください')
        self.assertEqual(self.text('plugins/p/a.py'), ''.join(lines[:11]) + 'v11 = 並行作業\n')
        self.assertFalse((self.root / 'plugins/p/test_a.py').exists())
        self.assertEqual(self.applied()['state'], 'prepared')

    def test_atomic_write_keeps_the_old_record_and_leaves_no_temporary_file(self):
        target = write(Path(self.tmp.name) / 'atomic/record.json', 'old')
        with patch.object(xr.os, 'replace', side_effect=OSError('置換失敗')), self.assertRaises(OSError):
            xr.atomic_write(target, b'new')
        self.assertEqual((target.read_text(), list(target.parent.iterdir())), ('old', [target]))
        xr.write_json(target, {'state': 'new'})
        self.assertEqual((xr.read_json(target), list(target.parent.iterdir())), ({'state': 'new'}, [target]))
        with patch.object(xr, 'git_apply', side_effect=OSError('git がありません')):
            self.assertEqual(xr.undo(self.root, b'', ['x']), {'restored': [], 'untouched': [], 'kept': ['x']})


class TestBaseTest(Verified):
    """テストの基盤: 全スイートを最後まで実行し、基準版の写しと比べて新しい失敗だけを不合格の理由にする。"""

    def gate_tests(self, failing):
        """folder の名前ごとに落ちる項目を gate.json に書く偽のテスト実行。"""
        ran = []

        def run(folder, output):
            ran.append(Path(folder).name)
            ids = failing.get(Path(folder).name, [])
            write(Path(output) / 'gate.json', {'failed_ids': ids})
            return [{'command': f'tools/test-coverage.py --output {output}', 'code': 1 if ids else 0, 'tail': ''},
                    {'command': 'node --test tools/admin-analytics/dashboard.test.mjs', 'code': 0, 'tail': ''}]
        return run, ran

    def test_verify_runs_baseline_copy_and_separates_new_and_existing_failures(self):
        run, ran = self.gate_tests({'merged': ['suite:aio', 'suite:growth'], 'baseline': ['suite:aio']})
        checks = self.verified(tests=run)
        self.assertEqual(ran, ['merged', 'baseline'])
        self.assertEqual(checks['test_changes'], {'regressed': ['tools/test-coverage.py: suite:growth'],
                                                  'pre_existing': ['tools/test-coverage.py: suite:aio']})
        reasons = xr.gate(self.run_dir)['reasons']
        self.assertIn('統合後のテストが不合格です（パッチで新しく落ちた項目: tools/test-coverage.py: suite:growth）', reasons)
        self.assertIn('基準版でも落ちるテストがあります（要確認: tools/test-coverage.py: suite:aio）。'
                      '前からの失敗なので合格扱いにしません', reasons)
        self.assertNotIn('検証した改善対象の版が一致しません', reasons)
        self.assertIn('テスト: 不合格（パッチで新しく落ちた 1件）（前からの失敗・要確認 1件）', xr.status(self.run_dir))
        # 基準版で落ちるだけでパッチ後は通るなら、テストは合格。
        run, ran = self.gate_tests({'baseline': ['suite:aio']})
        checks = self.verified(tests=run)
        self.assertEqual((checks['tests_ok'], checks['test_changes']), (True, {'regressed': [], 'pre_existing': []}))
        self.assertTrue(xr.gate(self.run_dir)['ok'])

    def test_failed_items_fall_back_to_command_names(self):
        output = Path(self.tmp.name) / 'out'
        results = [{'command': f'tools/test-coverage.py --output {output}', 'code': 1},
                   {'command': 'node --test tools/admin-analytics/dashboard.test.mjs', 'code': None}]
        self.assertEqual(xr.failed_items(results, output),
                         ['node --test tools/admin-analytics/dashboard.test.mjs', 'tools/test-coverage.py'])
        for ids in ([], 'suite:aio', [1]):
            write(output / 'gate.json', {'failed_ids': ids})
            self.assertIn('tools/test-coverage.py', xr.failed_items(results, output))
        self.assertEqual(xr.test_reasons(None), ['統合後のテストが不合格です'])
        self.assertEqual(xr.test_reasons({'regressed': [], 'pre_existing': []}), ['統合後のテストが不合格です'])

    def test_recent_changes_before_the_baseline_copy_are_recorded_not_blocking(self):
        self.improved()
        base = xr.space(self.run_dir) / 'base'
        recent = xr.read_json(self.run_dir / 'base-recent.json')
        self.assertEqual(recent['seconds'], xr.RECENT_SECONDS)
        self.assertIn('plugins/p/a.py', [item['path'] for item in recent['files']])
        self.assertIn('基準版を写す直前5分以内に変わったファイルが', self.output)
        self.assertIn('base-recent.json', xr.ROUND_RECORDS)
        old = time.time() - xr.RECENT_SECONDS - 60
        os.utime(base / 'README.md', (old, old))
        paths = [item['path'] for item in xr.recent_changes(base)]
        self.assertIn('plugins/p/a.py', paths)
        self.assertNotIn('README.md', paths)
        self.assertEqual(xr.recent_changes(base, clock=lambda: time.time() + xr.RECENT_SECONDS + 60), [])
        self.assertTrue(all(item['seconds'] >= 0 for item in xr.recent_changes(base, clock=lambda: 0)))
        checks = self.verified()
        self.assertEqual(checks['recent'], xr.read_json(self.run_dir / 'base-recent.json')['files'])
        self.assertTrue(xr.gate(self.run_dir)['ok'])
        self.assertIn(f"基準版の直前の変更: {len(checks['recent'])}件", xr.status(self.run_dir))


class CoverageToolTest(unittest.TestCase):
    """tools/test-coverage.py: 1つのスイートが落ちても残りとカバレッジの集計を続け、失敗をまとめて1を返す。"""

    def setUp(self):
        spec = importlib.util.spec_from_file_location('xr_test_coverage', COVERAGE_TOOL)
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def summary(self, percent):
        return {'num_statements': 100, 'covered_lines': percent, 'num_branches': 10, 'covered_branches': percent // 10}

    def main(self, failing=(), collected=0):
        calls = []
        report = {'totals': self.summary(90), 'files': {'tools/x.py': {'summary': self.summary(90)},
                                                        'tools/y.py': {'summary': self.summary(50)}}}

        def run(cmd, cwd, env, check):
            calls.append((cmd, check))
            if 'json' in cmd and not collected:
                Path(cmd[cmd.index('-o') + 1]).write_text(json.dumps(report))
            suite = cmd[cmd.index('-s') + 1] if '-s' in cmd else None
            return subprocess.CompletedProcess(cmd, collected if 'json' in cmd else 1 if suite in failing else 0)

        output = Path(self.tmp.name) / 'cov'
        with patch.object(self.tool.subprocess, 'run', side_effect=run), \
                patch.object(self.tool, 'required_files', return_value={'tools/x.py', 'tools/y.py', 'tools/z.py'}), \
                patch.object(sys, 'argv', ['test-coverage.py', '--output', str(output)]), \
                redirect_stdout(io.StringIO()), patch('sys.stderr', io.StringIO()):
            code = self.tool.main()
        return code, json.loads((output / 'gate.json').read_text()), calls

    def test_run_suites_runs_every_suite_without_stopping(self):
        calls = []

        def run(cmd, cwd, env, check):
            calls.append(check)
            return subprocess.CompletedProcess(cmd, 1 if 'tools/aio' in cmd else 0)

        codes = self.tool.run_suites(['python', '-m', 'coverage'], {}, run=run)
        self.assertEqual(codes, {suite: int(suite == 'aio') for suite in self.tool.SUITES})
        self.assertEqual(calls, [False] * len(self.tool.SUITES))

    def test_main_collects_suite_and_coverage_failures_and_returns_one(self):
        code, gate, calls = self.main(failing={'tools/monitoring'})
        self.assertEqual(code, 1)
        self.assertEqual(gate['suites'], {suite: int(suite == 'monitoring') for suite in self.tool.SUITES})
        self.assertEqual(gate['failed_ids'], ['suite:monitoring', 'missing:tools/z.py', 'coverage:tools/y.py'])
        self.assertEqual(gate['failures'][0], 'テスト失敗: tools/monitoring（終了コード 1）')
        # 落ちたスイートの後のスイートとカバレッジの集計も実行した。
        suites = [cmd[cmd.index('-s') + 1] for cmd, _ in calls if '-s' in cmd]
        self.assertEqual(suites, [f'tools/{suite}' for suite in self.tool.SUITES])
        self.assertTrue(any('report' in cmd for cmd, _ in calls))
        self.assertEqual([check for cmd, check in calls if 'erase' in cmd], [True])
        code, gate, _ = self.main(collected=1)
        self.assertEqual((code, gate['failed_ids'], gate['line']), (1, ['coverage-report'], 0.0))

    def test_main_returns_zero_only_without_failures(self):
        with patch.object(self.tool, 'coverage_failures', return_value=([], 95.0, 90.0, 2)):
            code, gate, _ = self.main()
        self.assertEqual((code, gate['failed_ids'], gate['line'], gate['files']), (0, [], 95.0, 2))


if __name__ == '__main__':
    unittest.main()
