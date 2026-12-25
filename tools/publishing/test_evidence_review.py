import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evidence_review as review


class EvidenceReviewTest(unittest.TestCase):
    def setUp(self):
        self.packet = {'sources': [{'id': 'video', 'status': 'confirmed', 'text': '1:25 業務の流れを聞きます'}],
                       'claims': [{'id': claim, 'sourceId': 'video', 'kind': 'evidence'} for claim in ('one', 'two')]}

    def result(self, claim, quote='業務の流れを聞きます'):
        return {'id': claim, 'verdict': 'supported', 'reason': '発言と一致', 'quote': quote, 'suggestion': ''}

    def test_missing_rows_are_not_a_complete_review(self):
        with self.assertRaisesRegex(ValueError, '漏れ'):
            review.validate({'judgements': [self.result('one')]}, self.packet)

    def test_inexact_quote_is_unverified(self):
        rows = review.validate({'judgements': [self.result('one', '原典にない発言'), self.result('two')]}, self.packet)
        self.assertEqual([row['verdict'] for row in rows], ['unverified', 'supported'])

    def test_retry_only_missing_claim(self):
        with TemporaryDirectory() as folder:
            step = Path(folder)
            (step / 'raw.json').write_text(json.dumps({'structured_output': {'judgements': [self.result('one')]}}))
            (step / 'schema.json').write_text('{}')
            with patch.object(review, 'allowed', return_value=(True, '利用可')), patch.object(review.subprocess, 'run') as process:
                process.return_value.returncode = 0
                process.return_value.stdout = json.dumps({'structured_output': {'judgements': [self.result('two')]}})
                rows = review.review_batch('claude', self.packet, step, step / 'schema.json', step, {})
                sent = json.loads(process.call_args.kwargs['input'].removeprefix(review.PROMPT))
                self.assertEqual([claim['id'] for claim in sent['claims']], ['two'])
                self.assertEqual({row['id'] for row in rows}, {'one', 'two'})

    def test_three_reviewers_need_same_corpus_and_all_rows(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            corpus = run / 'corpus.json'
            corpus.write_text(json.dumps(self.packet))
            for provider in review.PROVIDERS:
                directory = run / provider
                directory.mkdir()
                review.write_json(directory / 'exit.json', {'ok': True})
                hash_value = review.digest(corpus) if provider != 'grok' else '別の版'
                review.write_json(directory / 'result.json', {'corpus_sha256': hash_value, 'judgements': [self.result('one'), self.result('two')]})
            report = review.summarize(run)
            self.assertEqual(report['counts']['supported'], 0)
            self.assertEqual(report['counts']['unverified'], 2)

    def test_batching_preserves_each_claim_and_reuses_sources(self):
        def claims(source_id, count):
            return [{'id': f'{source_id}-{index}', 'sourceId': source_id} for index in range(count)]

        first = {'id': 'first', 'text': '短い原典'}
        second = {'id': 'second', 'text': '長い原典' * 25_000}
        corpus = {'sources': [first, second],
                  'claims': [*claims('first', 60), *claims('second', 1), *claims('absent', 1)]}
        packets = list(review.batches(corpus))
        self.assertEqual([claim for packet in packets for claim in packet['claims']], corpus['claims'])
        self.assertEqual([len(packet['claims']) for packet in packets], [60, 1, 1])
        self.assertEqual(packets[0]['sources'], [first])
        self.assertEqual(packets[-1]['sources'], [{'id': 'absent', 'status': 'unverified'}])
        corpus['claims'] = claims('first', 61)
        self.assertEqual([len(packet['claims']) for packet in review.batches(corpus)], [50, 11])
        corpus['claims'] = []
        self.assertEqual(list(review.batches(corpus)), [])

    def test_provider_commands_and_structured_output(self):
        with TemporaryDirectory() as folder:
            step = Path(folder) / 'リンク'
            real = Path(folder).resolve() / '実体'
            real.mkdir()
            step.symlink_to(real, target_is_directory=True)
            schema, prompt, output = (step / name for name in ('schema.json', 'prompt.txt', 'raw.json'))
            schema.write_text('{}', encoding='utf-8')
            with patch.object(review.launcher, 'codex_args', return_value=['codex', 'exec']) as codex_args:
                command = review.command('codex', prompt, schema, output)
            codex_args.assert_called_once_with(False, effort='medium')
            self.assertEqual(command[:2], ['codex', 'exec'])
            self.assertEqual(command[command.index('--output-schema') + 1], str(real / 'schema.json'))
            self.assertEqual(command[command.index('-o') + 1], str(real / 'raw.json'))
            self.assertEqual(command[-1], '-')
            claude = review.command('claude', prompt, schema, output)
            self.assertEqual(claude[0], 'claude')
            self.assertIn('--no-session-persistence', claude)
            self.assertIn('--json-schema', claude)
            grok = review.command('grok', prompt, schema, output)
            self.assertEqual(grok[0], 'grok')
            self.assertIn('--disable-web-search', grok)
            self.assertIn(str(prompt), grok)
        result = {'judgements': []}
        self.assertEqual(review.structured('codex', result), result)
        self.assertEqual(review.structured('claude', {'structured_output': result}), result)
        self.assertEqual(review.structured('grok', {'structuredOutput': result}), result)

    def test_video_quote_can_span_transcript_time_codes(self):
        text = '文字起こし\n0:000 秒 最初に\n0:088 秒 業務の\n1:001 分 流れを\n1:251 分25 秒 聞きます'
        self.assertEqual(review.spoken_text(text), '文字起こし最初に業務の流れを聞きます')
        spaced = '0:00 0 秒 最初に\n1:25 1 分 25 秒 業務の\n1:27 流れを聞きます'
        self.assertEqual(review.spoken_text(spaced), '最初に業務の流れを聞きます')
        self.packet['sources'][0].update(medium='youtube', text=text)
        rows = review.validate({'judgements': [self.result('one'), self.result('two')]}, self.packet)
        self.assertEqual([row['verdict'] for row in rows], ['supported', 'supported'])

    def test_source_metadata_supports_listing_but_not_substantive_claim(self):
        self.packet['sources'][0].update(title='公開動画の題名', text='説明本文', medium='note')
        self.packet['claims'][0]['kind'] = 'listing'
        rows = review.validate({'judgements': [self.result('one', '公開動画の題名'), self.result('two', '公開動画の題名')]}, self.packet)
        self.assertEqual([row['verdict'] for row in rows], ['supported', 'unverified'])

    def test_no_confirmed_source_or_exact_quote_means_unverified(self):
        self.packet['sources'][0]['status'] = 'unverified'
        rows = review.validate({'judgements': [self.result('one'), self.result('two', '')]}, self.packet)
        self.assertTrue(all(row['verdict'] == 'unverified' for row in rows))
        self.packet['sources'][0]['status'] = 'confirmed'
        rows = review.validate({'judgements': [self.result('one', ''), {**self.result('two', ''), 'verdict': 'mismatch'}]}, self.packet)
        self.assertEqual([row['verdict'] for row in rows], ['unverified', 'mismatch'])

    def test_duplicate_ids_invalid_verdict_or_empty_reason_rejected(self):
        with self.assertRaisesRegex(ValueError, '漏れ'):
            review.validate({'judgements': [self.result('one'), self.result('one')]}, self.packet)
        for fields in ({'verdict': 'unknown'}, {'reason': ' '}):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, '不正'):
                review.validate({'judgements': [{**self.result('one'), **fields}, self.result('two')]}, self.packet)

    def test_grok_duplicate_and_unknown_ids_are_not_adopted(self):
        with TemporaryDirectory() as folder:
            step = Path(folder)
            schema = step / 'schema.json'
            schema.write_text('{}')
            first = {'structuredOutput': {'judgements': [self.result('one'), self.result('one'), self.result('two'), self.result('unknown')]}}
            second = {'structuredOutput': {'judgements': [self.result('one')]}}
            with patch.object(review, 'allowed', return_value=(True, '利用可')), patch.object(review.subprocess, 'run', side_effect=[
                subprocess.CompletedProcess([], 0, stdout=json.dumps(first)),
                subprocess.CompletedProcess([], 0, stdout=json.dumps(second)),
            ]) as process:
                rows = review.review_batch('grok', self.packet, step, schema, step, {})
            self.assertEqual({row['id'] for row in rows}, {'one', 'two'})
            self.assertEqual(process.call_count, 2)
            self.assertIsNone(process.call_args.kwargs['input'])
            sent = json.loads((step / 'prompt-retry-1.txt').read_text().removeprefix(review.PROMPT))
            self.assertEqual([claim['id'] for claim in sent['claims']], ['one'])

    def test_codex_writes_result_file_and_exit_failure_is_reported(self):
        with TemporaryDirectory() as folder:
            step = Path(folder)
            schema = step / 'schema.json'
            schema.write_text('{}')

            def write_result(args, **kwargs):
                output = Path(args[args.index('-o') + 1])
                output.write_text(json.dumps({'judgements': [self.result('one'), self.result('two')]}))
                return subprocess.CompletedProcess(args, 0)

            with patch.object(review.subprocess, 'run', side_effect=write_result):
                rows = review.review_batch('codex', self.packet, step, schema, step, {})
            self.assertEqual(len(rows), 2)
            (step / 'raw.json').unlink()
            with patch.object(review.subprocess, 'run', return_value=subprocess.CompletedProcess([], 17, stdout='')):
                with self.assertRaisesRegex(RuntimeError, '17'):
                    review.review_batch('claude', self.packet, step, schema, step, {})

    def test_retry_limit_leaves_unresolved_ids(self):
        with TemporaryDirectory() as folder:
            step = Path(folder)
            schema = step / 'schema.json'
            schema.write_text('{}')
            empty = json.dumps({'structured_output': {'judgements': []}})
            with patch.object(review, 'allowed', return_value=(True, '利用可')), patch.object(review.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=empty)) as process:
                with self.assertRaisesRegex(ValueError, '2件'):
                    review.review_batch('claude', self.packet, step, schema, step, {})
            self.assertEqual(process.call_count, 3)

    def test_agent_saves_completes_and_resumes_cached_batches(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            review.write_json(run / 'corpus.json', self.packet)
            rows = [self.result('one'), self.result('two')]
            with patch.object(review, 'allowed', return_value=(True, '利用可')), \
                 patch.object(review.launcher, 'subscription_env', return_value={'LANG': 'ja_JP.UTF-8'}), \
                 patch.object(review, 'review_batch', return_value=rows) as run_batch:
                self.assertEqual(review.run_agent(run, 'claude'), 0)
                self.assertEqual(review.run_agent(run, 'claude'), 0)
            run_batch.assert_called_once()
            agent = run / 'claude'
            self.assertTrue(review.read(agent / 'allowance.json')['permitted'])
            self.assertTrue(review.read(agent / 'exit.json')['ok'])
            result = review.read(agent / 'result.json')
            self.assertEqual(result['judgements'], rows)
            self.assertEqual(result['corpus_sha256'], review.digest(run / 'corpus.json'))

    def test_agent_stops_when_allowance_denied_times_out_or_errors(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            review.write_json(run / 'corpus.json', self.packet)
            with patch.object(review, 'allowed', return_value=(False, '利用枠なし')), patch.object(review, 'review_batch') as run_batch:
                self.assertEqual(review.run_agent(run, 'claude'), 1)
            run_batch.assert_not_called()
            self.assertIn('利用枠なし', review.read(run / 'claude' / 'exit.json')['reason'])
            for provider, failure, message in (
                ('codex', subprocess.TimeoutExpired(['codex'], 600), '600秒'),
                ('grok', ValueError('形式不明'), '形式不明'),
            ):
                with self.subTest(provider=provider), patch.object(review, 'allowed', return_value=(True, '利用可')), patch.object(review, 'review_batch', side_effect=failure):
                    self.assertEqual(review.run_agent(run, provider), 1)
                exit_record = review.read(run / provider / 'exit.json')
                self.assertFalse(exit_record['ok'])
                self.assertIn(message, exit_record['reason'])

    def test_retry_does_not_start_when_the_allowance_ran_out_and_resumes_only_the_missing_claim(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            review.write_json(run / 'corpus.json', self.packet)

            def answer(*claims):
                def write_result(args, **kwargs):
                    Path(args[args.index('-o') + 1]).write_text(json.dumps({'judgements': [self.result(claim) for claim in claims]}))
                    return subprocess.CompletedProcess(args, 0)
                return write_result

            with patch.object(review.launcher, 'subscription_env', return_value={}):
                with patch.object(review, 'allowed', side_effect=[(True, '利用可'), (False, 'Codexの週間利用枠が80%を超えています')]), \
                     patch.object(review.subprocess, 'run', side_effect=answer('one')) as process:
                    self.assertEqual(review.run_agent(run, 'codex'), 1)
                process.assert_called_once()
                self.assertEqual(review.read(run / 'codex/exit.json'), {'ok': False, 'reason': 'Codexの週間利用枠が80%を超えています'})
                self.assertIsNone(review.completed_result(run, 'codex'))
                # 枠が戻った回は、保存済みの判定を使い、抜けた分だけを聞き直す。
                with patch.object(review, 'allowed', return_value=(True, '利用可')), patch.object(review.subprocess, 'run', side_effect=answer('two')) as process:
                    self.assertEqual(review.run_agent(run, 'codex'), 0)
                process.assert_called_once()
            self.assertEqual({row['id'] for row in review.completed_result(run, 'codex')}, {'one', 'two'})

    def test_start_copies_corpus_skips_complete_or_running_sessions_and_starts_failed_sessions(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            corpus = root / 'input.json'
            review.write_json(corpus, self.packet)
            run = root / 'run'
            (run / 'claude').mkdir(parents=True)
            review.write_json(run / 'claude' / 'exit.json', {'ok': True})
            review.write_json(run / 'claude' / 'result.json', {'corpus_sha256': review.digest(corpus),
                             'judgements': [self.result('one'), self.result('two')]})
            (run / 'grok').mkdir()
            review.write_json(run / 'grok' / 'exit.json', {'ok': False})

            def session(args, **kwargs):
                running = args[1] == 'has-session' and args[-1].endswith('-codex')
                status = 0 if running or args[1] == 'new-session' else 1
                return subprocess.CompletedProcess(args, status)

            with patch.object(review.subprocess, 'run', side_effect=session) as process:
                review.start(corpus, run)
            self.assertEqual(review.read(run / 'corpus.json'), self.packet)
            launches = [call.args[0] for call in process.call_args_list if call.args[0][1] == 'new-session']
            self.assertEqual(len(launches), 1)
            self.assertIn(review.session_name(run, 'grok'), launches[0])
            self.assertFalse((run / 'grok' / 'exit.json').exists())
            self.assertTrue((run / 'claude' / 'exit.json').exists())
            with patch.object(review.subprocess, 'run', side_effect=session):
                review.start(corpus, run)
            review.write_json(corpus, {'sources': [], 'claims': []})
            with self.assertRaisesRegex(ValueError, '別の原典'):
                review.start(corpus, run)

    def test_wait_records_missing_sessions_and_returns_after_completion(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            with patch.object(review.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), \
                 patch.object(review.time, 'sleep') as sleep:
                review.wait_for(run, timeout=60)
            sleep.assert_called_once()
            for provider in review.PROVIDERS:
                status = review.read(run / provider / 'exit.json')
                self.assertFalse(status['ok'])
                self.assertIn('終了しました', status['reason'])
            with patch.object(review.subprocess, 'run') as process:
                review.wait_for(run, timeout=60)
                process.assert_not_called()

    def test_wait_does_not_mark_still_running_session_as_failed(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            with patch.object(review.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as process, \
                 patch.object(review.time, 'monotonic', side_effect=[0, 1, 61]), patch.object(review.time, 'sleep'):
                review.wait_for(run, timeout=60)
            self.assertEqual(process.call_count, 3)
            self.assertFalse(any(run.iterdir()))

    def test_summary_compares_all_reviewers_including_disagreements_and_partial_progress(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            corpus = run / 'corpus.json'
            review.write_json(corpus, self.packet)
            for provider in review.PROVIDERS:
                directory = run / provider
                directory.mkdir()
                review.write_json(directory / 'exit.json', {'ok': True})
                second = self.result('two')
                if provider == 'grok':
                    second['verdict'] = 'partial'
                review.write_json(directory / 'result.json', {'corpus_sha256': review.digest(corpus), 'judgements': [self.result('one'), second]})
            report = review.summarize(run)
            self.assertEqual(report['counts'], {'supported': 1, 'review': 1, 'unverified': 0})
            self.assertEqual(review.read(run / 'comparison.json'), report)
            grok = run / 'grok'
            (grok / 'result.json').unlink()
            (grok / 'exit.json').unlink()
            (grok / '001').mkdir()
            review.write_json(grok / '001' / 'result.json', {'judgements': [self.result('two')]})
            report = review.summarize(run)
            self.assertFalse(report['status']['grok']['ok'])
            self.assertEqual(report['counts']['unverified'], 2)

    def test_completed_result_requires_success_matching_hash_and_every_id_once(self):
        with TemporaryDirectory() as folder:
            run = Path(folder)
            review.write_json(run / 'corpus.json', self.packet)
            directory = run / 'claude'
            directory.mkdir()
            output = directory / 'result.json'
            status = directory / 'exit.json'
            digest = review.digest(run / 'corpus.json')
            self.assertIsNone(review.completed_result(run, 'claude'))
            valid = [self.result('one'), self.result('two')]
            review.write_json(output, {'corpus_sha256': digest, 'judgements': valid})
            review.write_json(status, {'ok': False})
            self.assertIsNone(review.completed_result(run, 'claude'))
            review.write_json(status, {'ok': True})
            self.assertEqual(review.completed_result(run, 'claude'), valid)
            for wrong_hash, rows in [('wrong', valid), (digest, valid[:1]), (digest, [valid[0], valid[0]])]:
                with self.subTest(hash=wrong_hash, rows=rows):
                    review.write_json(output, {'corpus_sha256': wrong_hash, 'judgements': rows})
                    self.assertIsNone(review.completed_result(run, 'claude'))

    def test_cli_modes_without_running_external_programs(self):
        run = Path('isolated-test-run').resolve()
        done = {'status': {provider: {'ok': True} for provider in review.PROVIDERS}, 'counts': {}}
        pending = {'status': {provider: {'ok': False} for provider in review.PROVIDERS}, 'counts': {}}

        def cli(*arguments):
            with patch.object(sys, 'argv', ['evidence_review.py', *arguments, '--run', str(run)]):
                return review.main()

        with patch.object(review, 'run_agent', return_value=7) as agent:
            self.assertEqual(cli('agent', '--provider', 'grok'), 7)
            agent.assert_called_once_with(run, 'grok')
            with self.assertRaises(SystemExit) as error:
                cli('agent')
            self.assertEqual(error.exception.code, 2)
            agent.assert_called_once()
        with self.assertRaises(SystemExit) as error:
            cli('start')
        self.assertEqual(error.exception.code, 2)
        with patch.object(review, 'start') as start, patch.object(review, 'wait_for') as wait, \
             patch.object(review, 'summarize', return_value=pending):
            self.assertEqual(cli('start', '--corpus', 'input.json'), 0)
            start.assert_called_once_with(Path('input.json').resolve(), run)
            wait.assert_not_called()
            self.assertEqual(cli('status'), 1)
        with patch.object(review, 'start'), patch.object(review, 'wait_for') as wait, patch.object(review, 'summarize', return_value=done):
            self.assertEqual(cli('start', '--corpus', 'input.json', '--wait'), 0)
            wait.assert_called_once_with(run)
            self.assertEqual(cli('status'), 0)

if __name__ == '__main__':
    unittest.main()
