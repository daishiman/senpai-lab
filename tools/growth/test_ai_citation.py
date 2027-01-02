"""公式CLIの代わりに、空の作業場所に回答と検索の記録を返す。"""
from collections import Counter
from datetime import datetime, timedelta
import fcntl
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import patch

import ai_citation as ai
from admin_analytics import citation_summary

NOW = datetime(2027, 1, 2, 7, 30, tzinfo=ai.JST)
# 公式CLIの実測（2027-01-02）: 検索結果は利用者側の行、回答は最後の行で届く。一覧の後ろに要約文も混ざる。
HITS = {'type': 'user', 'tool_use_result': {'query': '検索語の原文', 'results': [
    {'tool_use_id': 'x', 'content': [{'title': '例', 'url': 'https://other.invalid/'}]}, '要約文']}}


def claude_log(answer, *events, **changes):
    final = {'type': 'result', 'subtype': 'success', 'is_error': False, 'stop_reason': 'end_turn', 'result': answer, **changes}
    return '\n'.join(json.dumps(event, ensure_ascii=False) for event in (*events, final))


def codex_log(*items):
    return '\n'.join([*(json.dumps({'type': 'item.completed', 'item': {'type': 'web_search', **item}}, ensure_ascii=False)
                        for item in items), '{"type":"turn.completed"}'])


def found(*hosts, **changes):
    return {'action': {'type': 'search'}, 'results': [{'domain': host} for host in hosts], **changes}


class CitationTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.history = Path(scratch.name)
        self.folder = self.history / 'ai-citation'
        self.latest = self.folder / 'latest.json'
        self.gate = self.enterContext(patch.object(ai.ai_launch, 'gate', return_value={'ok': True}))
        self.clock = self.enterContext(patch.object(ai, 'datetime', wraps=datetime))
        self.clock.now.return_value = NOW
        self.enterContext(patch.object(ai.subprocess, 'run', side_effect=AssertionError('実際のCLIは呼ばない')))
        self.calls = []
        self.prompts = ai.regional_discovery.comparison_catalog()[1]

    def summary(self):
        return citation_summary(self.history, self.prompts)

    def reply(self, command, **options):
        agent, work = command[0], options['cwd']
        self.assertEqual(list(work.iterdir()), [])
        self.assertEqual(options['env'], ai.ai_launch.subscription_env(tmpdir=work))
        self.assertTrue(0 < options['timeout'] <= 180)
        self.calls.append((agent, options['input'], work))
        if agent == 'codex':
            self.assertEqual(command[1:6], ['exec', '--ignore-user-config', '--sandbox', 'read-only', '--ephemeral'])
            self.assertIn('web_search="live"', command)
            self.assertEqual(command[-5:-2], ['--disable', 'shell_tool', '-o'])
            self.assertEqual(command[-1], '-')
            self.assertEqual(Path(command[-2]).parent, work)
            Path(command[-2]).write_text('回答原文 https://other.invalid/ [根拠](https://senpai-lab.com/services/?secret#部分)')
            log = codex_log(found('other.invalid', query='検索語の原文'), {'action': {'type': 'open_page'}})
        else:
            self.assertEqual(command[0], 'claude')
            self.assertIn('--no-session-persistence', command)
            self.assertEqual(command[command.index('--model') + 1], 'sonnet')
            self.assertIn('--verbose', command)
            self.assertEqual(command[command.index('--output-format') + 1], 'stream-json')
            self.assertEqual(command[-4:], ['--tools', 'WebSearch', '--allowedTools', 'WebSearch'])
            log = claude_log('回答原文 SenpAI Lab', HITS)
        return subprocess.CompletedProcess(command, 0, log)

    def test_answers_use_exact_hosts_and_the_existing_brand(self):
        self.assertEqual(ai.classify('（HTTPS://WWW.SENPAI-LAB.COM/services/workflows/?a#b）', True),
                         {'outcome': 'cited', 'cited_path': '/services/workflows/', 'found': True})
        origin = 'https://senpai-lab.com'
        film = 'https://ja.wikipedia.org/wiki/作品_(映画_(日本))'
        cited = {'outcome': 'cited', 'cited_path': '/', 'found': None}
        absent = {'outcome': 'absent', 'found': True}
        for answer, links, expected in (
                (origin + '。', [origin], cited),
                (f'[公式]({origin})です。', [origin], cited),
                (f'[公式]({origin}): 一覧', [origin], cited),
                (f'[公式]({origin}).', [origin], cited),
                (f'**[公式]({origin})**、一覧', [origin], cited),
                (f'**{origin}**, 次へ', [origin], cited),
                (f'**{origin}**: 一覧', [origin], cited),
                (f'**{origin}**：一覧', [origin], cited),
                (f'[他社](https://other.invalid)[公式]({origin})', ['https://other.invalid', origin], cited),
                (f'（{origin}）を参照、次へ。', [origin], cited),
                (f'{origin}（公式）です。', [origin], cited),
                (f'[作品]({film})：解説', [film], absent),
                (f'[作品]({film}.html).', [film + '.html'], absent),
                (f'{origin}).example/', [origin + ').example/'], absent),
                (f'{origin}（公式）.例え.テスト/', [origin + '（公式）.例え.テスト/'], absent),
                (f'{origin})user@other.invalid/', [origin + ')user@other.invalid/'], absent),
                ('https://user@senpai-lab.com/', ['https://user@senpai-lab.com/'], absent)):
            with self.subTest(answer=answer):
                self.assertEqual(ai.urls_in(answer), links)
                self.assertEqual(ai.classify(answer, expected['found']), expected)
        for value in ('https://senpai-lab.com.example/', 'https://example.org/?url=https://senpai-lab.com/',
                      'https://not-senpai-lab.com/', 'https://senpai-lab.com@other.invalid/',
                      'https://senpai-lab.com(foo)@other.invalid/', 'https://senpai-lab.com:', 'https://senpai-lab.com:fake.invalid/',
                      'https://senpai-lab.com（公式）.example/', 'https://blog.senpai-lab.com/',
                      'https://example.org/senpai-lab/', 'https://[壊れたURL'):
            self.assertEqual(ai.classify(value, True), {'outcome': 'absent', 'found': True}, value)
        self.assertEqual(ai.classify('SenpAI – Lab https://other.invalid/', False), {'outcome': 'named', 'found': False})

    def test_week_uses_each_region_and_the_same_registered_questions(self):
        by_id = {row['id']: row for row in self.prompts}
        areas = []
        for offset in range(7):
            questions = ai.questions(NOW.date() + timedelta(days=offset))
            self.assertEqual(len(questions), 20)
            regions = {by_id[key]['region'] for key in questions}
            self.assertIn('明石', regions)
            self.assertEqual(len(regions), 2)
            areas.extend(regions - {'明石'})
            for region in regions:
                self.assertEqual([by_id[key]['topic'] for key in questions if by_id[key]['region'] == region],
                                 list(ai.free_rank.TOPICS))
            for identifier, question in questions.items():
                self.assertEqual(question, by_id[identifier]['question'] + ai.SUFFIX)
                self.assertNotRegex(question, ai.BRAND)
                self.assertNotIn('senpai-lab.com', question)
        self.assertCountEqual(areas, ai.regional_discovery.REGIONS[1:])

    def test_fresh_sessions_private_summary_and_no_repeat(self):
        self.assertTrue(ai.collect(self.history, execute=self.reply))
        self.assertFalse(ai.collect(self.history, execute=self.reply))
        self.assertEqual(self.gate.call_count, 40)
        self.assertCountEqual([(agent, text) for agent, text, _ in self.calls],
                              [(agent, text) for agent in ('claude', 'codex') for text in ai.questions(NOW.date()).values()])
        self.assertEqual(len({work for _, _, work in self.calls}), 40)
        self.assertFalse(any(work.exists() for _, _, work in self.calls))
        auto = self.summary()
        self.assertEqual((auto['target'], auto['done'], auto['issues']), (40, 40, []))
        for row in auto['results']:
            if row['provider'] == 'codex-cli':
                self.assertEqual((row['outcome'], row['found'], row['cited_path']), ('cited', False, '/services/'))
            else:
                self.assertEqual((row['outcome'], row['found']), ('named', None))
                self.assertNotIn('cited_path', row)
        monthly = self.folder / '2027-01.jsonl'
        self.assertEqual(len([json.loads(line) for line in monthly.read_text().splitlines()]), 40)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        for path in (self.latest, monthly):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotRegex(path.read_text(), '回答原文|検索語の原文|other.invalid|secret|部分|SenpAI|ウェブで調べ')
        self.clock.now.return_value += timedelta(days=1)
        self.assertTrue(ai.collect(self.history, execute=self.reply))
        auto = self.summary()
        self.assertEqual((auto['target'], auto['done']), (40, 40))
        self.assertEqual(Counter(row['checked_on'] for row in auto['results']), {'2027-01-02': 20, '2027-01-03': 40})

    def test_damaged_pairs_are_held_without_losing_other_results(self):
        ids = list(ai.questions(NOW.date()))[:5]
        keys = [name + ':codex-cli' for name in ids]
        self.folder.mkdir()
        attempts = dict(zip(keys, [None, {'count': -1}, {'count': 1}, {'count': 1, 'reason': 'timeout'}, {'count': 1}]))
        wrong = {'prompt_id': ids[0], 'provider': 'claude-cli', 'checked_on': NOW.date().isoformat(),
                 'outcome': 'absent', 'found': None}
        state = {'day': NOW.date().isoformat(), 'updated_at': NOW.isoformat(), 'attempts': attempts,
                 'results': {keys[2]: None, keys[3]: wrong}}
        self.latest.write_text(json.dumps(state))
        with patch.object(ai, 'questions', return_value=dict.fromkeys(ids, '質問')):
            self.assertTrue(ai.collect(self.history, execute=self.reply))
            self.assertFalse(ai.collect(self.history, execute=self.reply))
        self.assertEqual([call[0] for call in self.calls], ['claude'] * 5)
        auto = self.summary()
        self.assertEqual((auto['done'], auto['target'], len(auto['results'])), (5, 10, 5))
        self.assertIn({'provider': 'codex-cli', 'reason': ai.REASONS['timeout'], 'count': 1}, auto['issues'])
        with patch.object(ai, 'HISTORY', self.history), patch('sys.argv', ['ai_citation', '--status']), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            ai.main()
            self.assertEqual(output.getvalue(), '予定10件、取得5件、未取得5件。\n')

    def test_gate_stops_once_and_retry_only_asks_that_provider(self):
        self.gate.side_effect = lambda agent: {'ok': agent == 'claude', 'reason': '内部情報'}
        ai.collect(self.history, execute=self.reply)
        self.assertEqual(sum(call.args == ('codex',) for call in self.gate.call_args_list), 1)
        self.assertEqual([agent for agent, _, _ in self.calls], ['claude'] * 20)
        self.assertEqual(self.summary()['issues'], [{'provider': 'codex-cli', 'reason': ai.REASONS['blocked'], 'count': 20}])
        self.assertNotIn('内部情報', self.latest.read_text())
        # 送っていない分は上限に数えず、何度止まっても枠が戻れば確認できる。
        for _ in range(3):
            self.assertFalse(ai.collect(self.history, execute=self.reply))
        self.gate.side_effect = None
        ai.collect(self.history, execute=self.reply)
        self.assertEqual([agent for agent, _, _ in self.calls[20:]], ['codex'] * 20)
        self.assertEqual(self.summary()['done'], 40)

    def test_failures_do_not_become_absent_and_stop_at_three(self):
        identifier, question = next(iter(ai.questions(NOW.date()).items()))
        calls = Counter()

        def fail(command, **options):
            agent = command[0]
            calls[agent] += 1
            if agent == 'codex':
                raise subprocess.TimeoutExpired(command, 180)
            if calls[agent] == 1:
                return subprocess.CompletedProcess(command, 1, '非公開')
            return self.reply(command, **options)

        with patch.object(ai, 'questions', return_value={identifier: question}):
            for run in range(1, 5):
                # 3回目は前回と同じ未取得理由だけ。試行は記録し、再同期はしない。
                self.assertEqual(ai.collect(self.history, execute=fail), run <= 2)
                self.assertEqual(calls['codex'], min(run, 3))
                auto = self.summary()
                self.assertEqual(len(auto['results']), int(run > 1))
                self.assertEqual(auto['done'], int(run > 1))
            self.assertEqual(calls, {'claude': 2, 'codex': 3})
            self.assertEqual(auto['issues'], [{'provider': 'codex-cli', 'reason': ai.REASONS['timeout'], 'count': 1}])
            self.clock.now.return_value += timedelta(days=1)
            ai.collect(self.history, execute=self.reply)
            self.assertEqual(self.summary()['done'], 2)

    def test_empty_error_and_unused_search_are_not_observations(self):
        for agent, log, reason in (
            ('claude', claude_log('   ', HITS), 'empty'),
            ('claude', claude_log('回答', HITS, is_error=True), 'error'),
            ('claude', claude_log('回答', HITS, subtype='error_max_turns'), 'error'),
            ('claude', json.dumps(HITS), 'error'),
            ('claude', claude_log('回答の途中', HITS, stop_reason='max_tokens'), 'incomplete'),
            ('claude', claude_log('回答'), 'no_search'),
            # 検索を頼んだ回数があっても、結果の一覧が届いていなければ数えない。
            ('claude', claude_log('回答', {'type': 'user', 'tool_use_result': 'Error: 検索に失敗'},
                                  modelUsage={'m': {'webSearchRequests': 1}}), 'no_search'),
            ('claude', claude_log('回答', {'type': 'user', 'tool_use_result': {'results': [{'content': []}, '要約文']}}), 'no_search'),
            ('claude', claude_log('回答', {'type': 'user', 'tool_use_result': {'results': None}}), 'no_search'),
            ('claude', claude_log('回答', {'type': 'user', 'tool_use_result': {'results': [{'content': [{'url': True}]}]}}), 'no_search'),
            # ページを開いただけの記録は検索に数えない。
            ('codex', codex_log({'action': {'type': 'open_page'}}, {'action': {'type': 'other'}}), 'no_search'),
            ('codex', '{"type":"turn.completed"}', 'no_search'),
            ('codex', '{"item":{"type":"web_search"}}', 'no_search'),
            # 検索を始めただけ・失敗した検索の後の回答は、掲載なしにしない。
            ('codex', '{"type":"item.started","item":{"type":"web_search"}}\n{"type":"turn.completed"}', 'no_search'),
            ('codex', codex_log(found('other.invalid', status='failed')), 'no_search'),
            ('codex', codex_log(found('other.invalid', error={'message': 'x'})), 'no_search'),
            ('codex', codex_log({'action': {'type': 'search'}}), 'no_search'),
            ('codex', codex_log(found()), 'no_search'),
            ('codex', codex_log(found(None)), 'no_search'),
        ):
            def execute(command, **options):
                if agent == 'codex':
                    Path(command[-2]).write_text('回答')
                return subprocess.CompletedProcess(command, 0, log)
            with self.subTest(agent=agent, reason=reason):
                self.assertEqual(ai.ask(agent, '質問', 180, execute), {'reason': reason})
        self.assertEqual(ai.codex_search('{"item":{"type":"web_search","query":"senpai-lab.com"}}'), (False, None))
        for items, expected in (
            ([found('www.senpai-lab.com')], True),
            ([found('other.invalid')], False),
            ([found('senpai-lab.com', status='failed'), found('other.invalid')], None),
            # 一覧の一部でも読めなければ、自社が見つかった場合を除いて不明にする。
            ([found('other.invalid', None)], None),
            ([found(None, 'senpai-lab.com')], True),
            ([found('other.invalid'), {'action': {'type': 'search'}}], None),
            ([found('other.invalid'), {'action': {'type': 'open_page'}}], False),
        ):
            with self.subTest(items=items):
                self.assertEqual(ai.codex_search(codex_log(*items)), (True, expected))

    def test_claude_stops_at_the_first_missing_answer_while_codex_continues(self):
        for index, (reason, log) in enumerate((('error', None), ('timeout', None), ('empty', claude_log('', HITS)),
                                               ('no_search', claude_log('回答')),
                                               ('incomplete', claude_log('回答の途中', HITS, stop_reason='max_tokens')))):
            def limited(command, **options):
                if command[0] == 'claude':
                    self.calls.append(('claude', options['input'], None))
                    # 最初の回答を待つ間も、Codexだけは次の質問へ進める。
                    if options['input'] == first:
                        self.assertTrue(codex_started_last.wait(5))
                    if reason == 'timeout':
                        raise subprocess.TimeoutExpired(command, 180)
                    return subprocess.CompletedProcess(command, int(log is None), log or '')
                if options['input'] == last:
                    codex_started_last.set()
                return self.reply(command, **options)

            with self.subTest(reason=reason):
                self.calls.clear()
                self.clock.now.return_value = NOW + timedelta(days=index)
                first, *_, last = ai.questions(self.clock.now.return_value.date()).values()
                codex_started_last = Event()
                ai.collect(self.history, execute=limited)
                sent = Counter(agent for agent, _, _ in self.calls)
                self.assertEqual(sent['codex'], 20)
                self.assertEqual(sent['claude'], 1)
                reasons = {row['reason']: row['count'] for row in self.summary()['issues']}
                self.assertEqual(reasons[ai.REASONS[reason]], sent['claude'])
                self.assertEqual(reasons[ai.REASONS['blocked']], 20 - sent['claude'])
                ai.collect(self.history, execute=self.reply)
                self.assertEqual(self.summary()['done'], 40)

    def test_day_change_before_sending_keeps_the_previous_attempts(self):
        tomorrow = NOW + timedelta(days=1)

        def checked(agent):
            self.clock.now.return_value = tomorrow
            return {'ok': True}

        self.gate.side_effect = checked
        self.assertFalse(ai.collect(self.history, execute=self.reply))
        real = ai.write_json

        def saved(path, state):
            real(path, state)
            if any(row['reason'] == 'interrupted' for row in state['attempts'].values()):
                self.clock.now.return_value = tomorrow

        self.gate.side_effect = None
        self.clock.now.return_value = NOW
        with patch.object(ai, 'write_json', side_effect=saved):
            self.assertFalse(ai.collect(self.history, execute=self.reply))
        self.assertFalse(self.calls)
        attempts = json.loads(self.latest.read_text())['attempts'].values()
        self.assertEqual({(row['count'], row['reason']) for row in attempts}, {(0, 'pending')})

    def test_deadline_leaves_unsent_questions_for_resume(self):
        first = Barrier(3, timeout=5)
        with patch.object(ai, 'monotonic', return_value=0) as clock:
            def wait_for_three(command, **options):
                first.wait()
                clock.return_value = ai.RUN_SECONDS
                return self.reply(command, **options)

            ai.collect(self.history, execute=wait_for_three)
        self.assertEqual(self.summary()['done'], 3)
        self.assertEqual(sum(row['count'] for row in self.summary()['issues']), 37)
        ai.collect(self.history, execute=self.reply)
        self.assertEqual(self.summary()['done'], 40)
        self.assertEqual(len(self.calls), 40)

    def test_lock_and_status_never_start_an_agent(self):
        self.folder.mkdir()
        with (self.folder / 'run.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                ai.collect(self.history, execute=self.reply)
        with patch.object(ai, 'HISTORY', self.history), patch('sys.argv', ['ai_citation', '--status']), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            ai.main()
            self.assertEqual(output.getvalue(), '予定0件、取得0件、未取得0件。\n')
        self.gate.assert_not_called()
        self.assertFalse(self.latest.exists())
        self.latest.write_text('{')
        with patch.object(ai, 'HISTORY', self.history), patch('sys.argv', ['ai_citation', '--status']), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            ai.main()
            self.assertIn('確認できません', output.getvalue())
        self.assertEqual(self.latest.read_text(), '{')

    def test_manual_run_keeps_search_hits_separate_from_citations(self):
        identifier, question = next(iter(ai.questions(NOW.date()).items()))

        def reply(command, **options):
            if command[0] == 'codex':
                Path(command[-2]).write_text('別の候補 https://example.org/')
                log = codex_log(found('senpai-lab.com'))
            else:
                log = claude_log('別の候補', HITS)
            return subprocess.CompletedProcess(command, 0, log)

        with patch.object(ai, 'HISTORY', self.history), patch('sys.argv', ['ai_citation', '--run']), \
                patch.object(ai, 'questions', return_value={identifier: question}), \
                patch.object(ai.subprocess, 'run', side_effect=reply) as execute, \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            ai.main()
            ai.main()
            self.assertEqual(output.getvalue(), '予定2件、取得2件、未取得0件。\n' * 2)
            self.assertEqual(execute.call_count, 2)
        self.assertEqual({row['provider']: (row['outcome'], row['found']) for row in self.summary()['results']},
                         {'codex-cli': ('absent', True), 'claude-cli': ('absent', None)})


if __name__ == '__main__':
    unittest.main()
