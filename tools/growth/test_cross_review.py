"""相互レビュー（plugins/senpai-lab-growth/scripts/cross_review.py）の回帰テスト。

tmux・claude・codex・grok は起動せず、subprocess と利用枠確認を mock に置き換える。
git だけは一時ディレクトリ内で実際に動かし、隔離コピー・差分・統合・反映を確かめる。
"""

from contextlib import ExitStack, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch

GROWTH = Path(__file__).resolve().parent
REPO = GROWTH.parents[1]
SCRIPT = REPO / 'plugins/senpai-lab-growth/scripts/cross_review.py'


def load():
    spec = importlib.util.spec_from_file_location('senpai_cross_review', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


xr = load()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False), encoding='utf-8')
    return path


def task(id, files, assignee='claude', severity='high', decision='accept'):
    return {'id': id, 'title': f'{id}を直す', 'severity': severity, 'category': 'bug', 'files': files,
            'sources': ['codex'], 'source_ids': ['R1'], 'decision': decision, 'reason': '根拠あり',
            'assignee': assignee, 'acceptance': 'テストが通る'}


def coverage(agent):
    return [{'method': method, 'status': 'checked', 'application': '照合した',
             'evidence': 'plugins/p/a.py:1', 'conclusion': '確認済み'} for method in sorted(xr.METHODS[agent])]


def conditions(verdict='pass'):
    return [{'condition': condition, 'verdict': verdict, 'evidence': '検証された'}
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
        write(root / 'tools/growth/insights.py', 'def score(item):\n    # TODO(human): 実装する\n    raise NotImplementedError\n')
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
        self.stack.enter_context(patch.object(xr, 'SPACE', Path(self.tmp.name).resolve() / 'space'))
        self.stack.enter_context(patch.object(xr, 'codex_allowance', return_value=(True, '利用枠あり')))
        self.stack.enter_context(patch.object(xr, 'subscription_env', return_value={'PATH': os.environ['PATH']}))
        self.launched = []
        self.stack.enter_context(patch.object(xr, 'launch', side_effect=self.fake_launch))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def fake_launch(self, root, run, phase, agent):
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
        self.assertTrue(xr.selected('plugins/p/references/formal/Review.tla'))
        self.assertTrue(xr.selected('plugins/p/references/formal/Review.cfg'))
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
        self.assertIn('Bash(python3 -m unittest:*)', improve)
        self.assertEqual(improve[improve.index('--tools') + 1], 'Read,Glob,Grep,Edit,Write,Bash')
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
        # Grok が表示名（KJ法）や4条件を coverage に書いて記録不完全になったため、型で id に絞る。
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
        self.assertEqual(len(xr.CONDITIONS), 4)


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

    def test_allowance_and_env_come_from_monitoring_helpers(self):
        self.stack.close()
        fake = types.SimpleNamespace(subscription_env=lambda: {'HOME': '/h'}, included_allowance=lambda: (False, '上限'))
        with patch.dict(sys.modules, {'ai_review': fake}):
            self.assertEqual(xr.subscription_env(self.root), {'HOME': '/h'})
            self.assertEqual(xr.codex_allowance(self.root), (False, '上限'))


class PhaseLimitsTest(unittest.TestCase):
    def test_phase_limits_match_manifest_and_cap_assigned_work(self):
        self.assertEqual(xr.LIMITS, {'review': 1500, 'improve': 2700, 'consolidate': 1200, 'gaps': 1200})
        self.assertEqual(xr.improve_limit(1), 1500)
        self.assertEqual(xr.improve_limit(4), 2400)
        self.assertEqual(xr.improve_limit(5), 2700)
        self.assertEqual(xr.improve_limit(20), 2700)
        manifest = json.loads((xr.SKILL / 'workflow-manifest.json').read_text())
        improve = next(item for item in manifest['phases'] if item['id'] == 'improve')
        del improve['time_budget']['base_seconds']
        with self.assertRaises(SystemExit):
            xr.phase_limits(manifest)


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
        self.assertEqual((result['T7']['decision'], result['T7']['assignee']), ('needs_human', 'none'))
        self.assertIn('Claude Code・Grokの担当ファイルにまたがるため人が判断', result['T7']['reason'])
        self.assertEqual(result['T3']['assignee'], 'claude')
        self.assertEqual((result['T2']['decision'], result['T2']['assignee']), ('needs_human', 'none'))
        self.assertIn('人が判断', result['T2']['reason'])
        self.assertIn(result['T4']['assignee'], ('codex', 'grok'))
        self.assertEqual(result['T5']['assignee'], 'none')
        self.assertTrue(xr.owned('.github/workflows/ci.yml'))
        self.assertFalse(xr.owned('site/src/data/site.json.bak'))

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

        def finish(root, run, phase, agent):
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

    def test_guard_rejects_protected_unassigned_and_removed_todo(self):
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
        self.assertEqual(xr.guard([xr.RESERVED], work, {xr.RESERVED}),
                         ['score() の TODO(human) か NotImplementedError が消えています'])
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

        def gaps(root, run, phase, agent):
            return finish_result(run, phase, agent, {'summary': '確認', 'verdict': 'needs_work',
                                                        'missing': [{'task_id': 'T2', 'detail': '未統合'}],
                                                        'regressions': [], 'next': [], 'conditions': conditions('needs_work')})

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

    def verified(self):
        for agent in xr.AGENTS:
            self.review_result(self.run_dir, agent)
        write(self.run_dir / 'tasks.json', [task('T1', ['plugins/p/a.py'], 'claude')])
        self.quiet(xr.improve, self.root, self.run_dir)
        work = xr.space(self.run_dir) / 'improve/claude'
        write(work / 'plugins/p/a.py', 'x = 2\n')
        write(work / 'plugins/p/test_a.py', 'assert True\n')
        finish_result(self.run_dir, 'improve', 'claude', {'summary': '修正', 'done': [], 'skipped': []})

        def gaps(root, run, phase, agent):
            return finish_result(run, phase, agent, {'summary': '確認', 'verdict': 'pass', 'missing': [],
                                                    'regressions': [], 'next': [], 'conditions': conditions()})

        with patch.object(xr, 'tests', return_value=[{'command': 'test', 'code': 0, 'tail': ''}]), \
                patch.object(xr, 'agent_run', side_effect=gaps):
            return xr.verify(self.root, self.run_dir)

    def test_verified_patch_applies_with_approval(self):
        self.verified()
        self.assertEqual(xr.gate(self.run_dir), {'ok': True, 'reasons': []})
        self.assertIn('思考法: 確認済み 30/30', xr.status(self.run_dir))
        self.assertIn('4条件: 4/4 合格', xr.status(self.run_dir))
        self.assertFalse(self.quiet(xr.apply, self.root, self.run_dir, False))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 1\n')
        self.assertTrue(self.quiet(xr.apply, self.root, self.run_dir, True))
        self.assertEqual((self.root / 'plugins/p/a.py').read_text(), 'x = 2\n')
        self.assertEqual((self.run_dir / 'apply-backup/plugins/p/a.py').read_text(), 'x = 1\n')
        applied = json.loads((self.run_dir / 'applied.json').read_text())
        self.assertEqual((applied['files'], applied['created']), (['plugins/p/a.py', 'plugins/p/test_a.py'],
                                                                  ['plugins/p/test_a.py']))
        with self.assertRaises(SystemExit) as stopped:
            self.quiet(xr.apply, self.root, self.run_dir, True)
        self.assertIn('版が変わった', str(stopped.exception))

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

        def gaps(root, run, phase, agent):
            return finish_result(run, phase, agent, {'summary': '確認', 'verdict': 'pass', 'missing': [],
                                                    'regressions': [], 'next': [], 'conditions': conditions()})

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
        self.assertIn('統合後のテストが不合格です', xr.gate(self.run_dir)['reasons'])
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
            self.assertIn('全担当が終了しました', self.output)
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
                patch.object(xr, 'sync_db', side_effect=lambda *a: order.append('db')):
            self.assertEqual(self.main('cycle'), 0)
        self.assertEqual(order, ['review', 'wait-review', 'consolidate', 'improve', 'wait-improve', 'verify', 'db'])


if __name__ == '__main__':
    unittest.main()
