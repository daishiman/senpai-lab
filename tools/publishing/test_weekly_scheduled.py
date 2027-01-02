from contextlib import redirect_stderr
import importlib.util
from datetime import datetime
from io import StringIO
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('weekly_scheduled', Path(__file__).with_name('run-weekly-scheduled.py'))
weekly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weekly)


class WeeklyScheduledTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # 公開設定の確認は GitHub へ問い合わせるため、すべてのテストで差し替える。
        ready = patch.object(weekly, 'deployment_ready', return_value=True)
        self.deployment_ready = ready.start()
        self.addCleanup(ready.stop)
        # 共通ロックは本物の定期ジョブと同じ場所を使うため、すべてのテストで差し替える。
        self.private = Path(self.temp.name) / 'private'
        private = patch.object(weekly, 'PRIVATE', self.private)
        private.start()
        self.addCleanup(private.stop)
        self.path = Path(self.temp.name) / 'release.json'
        self.record = {'status': 'submitted', 'branch': 'feat/weekly-2026-12-20', 'commit': 'abcd',
                       'pr': 'https://github.com/daishiman/senpai-lab/pull/99'}
        self.path.write_text(json.dumps(self.record))
        self.info = {'state': 'OPEN', 'baseRefName': 'main', 'headRefName': self.record['branch'],
                     'headRefOid': 'abcd', 'files': [{'path': 'site/src/data/weekly-readings.json'}], 'mergedAt': None}

    def test_merge_requires_exact_head_and_required_checks(self):
        merged = {**self.info, 'state': 'MERGED', 'mergedAt': '2026-12-20T00:00:00Z'}
        with patch.object(weekly, 'command', side_effect=[json.dumps(self.info), '', '', json.dumps(merged)]) as cmd, \
             patch.object(weekly, 'synchronize') as sync, patch.object(weekly, 'verify_reading') as verify:
            weekly.merge_article_pr(self.path)
        verify.assert_called_once()
        self.assertIn('--required', cmd.call_args_list[1].args)
        self.assertIn('--match-head-commit', cmd.call_args_list[2].args)
        self.assertEqual(json.loads(self.path.read_text())['mergedAt'], merged['mergedAt'])
        sync.assert_called_once()

    def test_refuses_unrelated_files_and_wrong_head(self):
        for change in ({'headRefOid': 'other'}, {'files': [{'path': 'site/src/data/site.json'}]}):
            with patch.object(weekly, 'command', return_value=json.dumps({**self.info, **change})) as cmd:
                with self.assertRaises(ValueError):
                    weekly.merge_article_pr(self.path)
                cmd.assert_called_once()

    def test_new_article_cannot_merge_after_owner_withdraws_permission(self):
        import owner_interview
        base = Path(self.temp.name)
        history = base / 'knowledge/local'
        self.record['branch'] = 'feat/weekly-2026-12-21'
        self.info['headRefName'] = self.record['branch']
        self.path.write_text(json.dumps(self.record))
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'command', return_value=json.dumps(self.info)) as cmd:
            with self.assertRaisesRegex(ValueError, '本人確認'):
                weekly.merge_article_pr(self.path)
            cmd.assert_called_once()
        interview = owner_interview.request(history, 'weekly-article', '2026-12-21', '記事', {
            'services': {'workflows': '支援'}, 'article_targets': {}, 'sources': {'source-a': {}}})
        confirmed = owner_interview.record_answers(history, interview['id'], {'approved': True,
            'confirmation': 'テスト本人確認', 'answers': dict.fromkeys(interview['questions'], '確認済み'),
            'public_answer_keys': ['intent'], 'public_scope': {'description': '記事公開', 'service': 'workflows',
                'article_target': None, 'sources': ['source-a']}})
        version = owner_interview.publication_version(confirmed, owner_interview.approved_context(history, confirmed))
        self.record['interview_authorizations'] = {'site/src/data/weekly-readings.json': {'interview_id': interview['id'], 'interview_version': version}}
        self.path.write_text(json.dumps(self.record))
        def command(*args, **kwargs):
            if args[1:3] == ('pr', 'view'):
                return json.dumps(self.info)
            if args[1:3] == ('pr', 'checks'):
                owner_interview.record_answers(history, interview['id'], {'approved': False})
                return ''
            raise AssertionError('撤回後に外部統合を実行しました')
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'command', side_effect=command) as cmd:
            with self.assertRaisesRegex(ValueError, '本人確認'):
                weekly.merge_article_pr(self.path)
            self.assertEqual(cmd.call_count, 2)
        self.assertEqual(json.loads(self.path.read_text())['status'], 'submitted')

    def test_skips_older_records_and_non_article_improvements(self):
        self.path.write_text(json.dumps({'status': 'submitted'}))
        with patch.object(weekly, 'command') as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_not_called()
        self.path.write_text(json.dumps(self.record))
        self.info['files'] = [{'path': 'site/src/data/seo-overrides.json'}]
        with patch.object(weekly, 'command', return_value=json.dumps(self.info)) as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_called_once()

    def daily_record(self, **extra):
        record={**self.record,'branch':'feat/daily-2026-12-20','date':'2026-12-20','origin':'https://senpai-lab.com',**extra}
        self.path.write_text(json.dumps(record))
        return record

    def test_daily_merge_and_required_CI(self):
        self.enterContext(patch.object(weekly,'require_reviewed_commit'))
        rec=self.daily_record();info={**self.info,'headRefName':rec['branch'],'files':[{'path':'site/src/data/seo-overrides.json'}]};merged={**info,'state':'MERGED','mergedAt':'2026-12-20T00:00:00Z'}
        with patch.object(weekly,'command',side_effect=[json.dumps(info),'','',json.dumps(merged)]) as cmd, \
             patch.object(weekly,'synchronize'),patch.object(weekly,'verify_daily_publication') as verify:
            weekly.merge_daily_pr(self.path)
        self.assertIn('--required',cmd.call_args_list[1].args);self.assertIn('--match-head-commit',cmd.call_args_list[2].args)
        verify.assert_called_once();self.assertEqual(json.loads(self.path.read_text())['mergedAt'],merged['mergedAt'])
        self.daily_record()
        failure=subprocess.CalledProcessError(1,'checks')
        # 不合格の検査が見つからない失敗（接続の失敗）は、不合格として数えない。
        # gh は不合格があると、終了コード1とともにタブ区切りの一覧を返す。
        listed=subprocess.CalledProcessError(1,'checks',output='公開前検査\tfail\t4m\thttps://example.com/1\n配信\tpass\t1m\thttps://example.com/2')
        lost=subprocess.CalledProcessError(1,'gh')
        for answers,error,text in ((['公開前検査\tpass\t4m\thttps://example.com/1'],subprocess.CalledProcessError,''),([lost,lost],subprocess.CalledProcessError,''),
                                   # 検査の一覧がないときは、GitHubへ届くことを確かめてから、待っても進まない失敗とする。
                                   ([lost,weekly.REPO],ValueError,'必須CIの結果がありません'),([listed],ValueError,'必須CIが不合格（公開前検査）')):
            with patch.object(weekly,'command',side_effect=[json.dumps(info),failure,*answers]) as cmd, self.assertRaisesRegex(error,text):
                weekly.merge_daily_pr(self.path)
            self.assertEqual(cmd.call_count,2+len(answers))
        for invalid in ({'files':[{'path':'site/src/data/site.json'}]},{'headRefOid':'different'}):
            with patch.object(weekly,'command',return_value=json.dumps({**info,**invalid})),self.assertRaises(ValueError):weekly.merge_daily_pr(self.path)
        self.daily_record(origin='https://other.example');self.assertRaises(ValueError,weekly.merge_daily_pr,self.path)
        self.daily_record(status='published');weekly.merge_daily_pr(self.path)

    def test_retry_daily_push_reuses_or_creates_the_exact_PR(self):
        self.enterContext(patch.object(weekly,'require_reviewed_commit'))
        for existing in ([],[{'url':self.record['pr'],'headRefOid':'abcd','state':'OPEN'}]):
            rec=self.daily_record(status='awaiting_push'); info={**self.info,'headRefName':rec['branch'],'files':[{'path':'site/src/data/seo-overrides.json'}],'state':'MERGED','mergedAt':'t'}
            values=['abcd','',json.dumps(existing)]+([] if existing else [rec['pr']])+[json.dumps(info),'']
            with patch.object(weekly,'command',side_effect=values),patch.object(weekly,'synchronize'),patch.object(weekly,'verify_daily_publication'):
                weekly.merge_daily_pr(self.path)
            self.assertEqual(json.loads(self.path.read_text())['status'],'submitted')
        self.daily_record(status='awaiting_push')
        with patch.object(weekly,'command',return_value='wrong'),self.assertRaises(ValueError):weekly.merge_daily_pr(self.path)
        with patch.object(weekly,'command',side_effect=['abcd','',json.dumps([{'url':self.record['pr'],'headRefOid':'wrong'}])]),self.assertRaises(ValueError):weekly.merge_daily_pr(self.path)

    def test_daily_verifies_actual_publication_and_updates_cycle(self):
        base=Path(self.temp.name);rec=self.daily_record(); history=base/'knowledge/local';improvement=history/'improvements/2026-12-20';improvement.mkdir(parents=True)
        (improvement/'status.json').write_text(json.dumps({'status':'updated','path':'/services/training/','after':{'title':'研修'},'recommendation_id':'top-point-20261219-1','top_page_points':{'given':['20261219-1','20261219-2'],'used':['20261219-1']}}))
        cycle=history/'search-cycle/2026-12-20/status.json';cycle.parent.mkdir(parents=True);cycle.write_text('{}')
        sys.path.insert(0,str(weekly.ROOT / 'tools/growth'))
        import improve,search_cycle
        with patch.object(weekly,'ROOT',base),patch.object(improve,'published_change',side_effect=[False,True]),patch.object(weekly,'sleep'),patch.object(search_cycle,'sync_dashboard',return_value=({},True)) as sync:
            weekly.verify_daily_publication(self.path,rec)
        self.assertEqual(json.loads(self.path.read_text())['status'],'published');self.assertTrue((improvement/'publication.json').exists());self.assertTrue(json.loads(self.path.read_text())['admin_synced']);self.assertEqual(json.loads(cycle.read_text())['release']['status'],'published');self.assertEqual(sync.call_count,2)
        published=json.loads((history/'search-cycle/publication/2026-12-20.json').read_text())
        self.assertEqual((published['recommendation_id'],published['top_page_points']),('top-point-20261219-1',['20261219-1']))
        # 本番確認完了後に同期が止まっても、確認日を上書きせず再試行する。
        verified=json.loads((improvement/'publication.json').read_text())['verified_at']
        with patch.object(weekly,'ROOT',base),patch.object(improve,'published_change') as fetch,patch.object(search_cycle,'sync_dashboard',return_value=({},False)),self.assertRaises(ValueError):weekly.verify_daily_publication(self.path,rec)
        self.assertFalse(json.loads(self.path.read_text())['admin_synced']);fetch.assert_not_called()
        with patch.object(weekly,'ROOT',base),patch.object(search_cycle,'sync_dashboard',return_value=({},True)):
            weekly.merge_daily_pr(self.path)
        self.assertTrue(json.loads(self.path.read_text())['admin_synced']);self.assertEqual(json.loads(self.path.read_text())['verified_at'],verified)
        proof = json.loads((improvement/'publication.json').read_text())
        (improvement/'publication.json').write_text(json.dumps({**proof, 'commit':'old'}))
        with patch.object(weekly,'ROOT',base),patch.object(improve,'published_change',return_value=True) as fetch,patch.object(search_cycle,'sync_dashboard',return_value=({},True)):
            weekly.verify_daily_publication(self.path,rec)
        fetch.assert_called_once()
        (improvement/'publication.json').unlink()
        with patch.object(weekly,'ROOT',base),patch.object(improve,'published_change',return_value=False),patch.object(weekly,'monotonic',side_effect=[0,901]),self.assertRaises(ValueError):weekly.verify_daily_publication(self.path,rec)
        (improvement/'status.json').write_text('{}')
        with patch.object(weekly,'ROOT',base),self.assertRaises(ValueError):weekly.verify_daily_publication(self.path,rec)

    def test_daily_entry_and_recovery(self):
        base=Path(self.temp.name); history=base/'knowledge/local/releases';history.mkdir(parents=True); rec=self.daily_record();(history/'2026-12-20-daily.json').write_text(json.dumps(rec))
        with patch.object(weekly,'command',side_effect=[rec['branch'],'', 'abcd','']) as cmd:
            weekly.recover_branch(history);self.assertEqual(cmd.call_args_list[-1].args,('git','switch','main'))
        with patch.object(weekly,'command',return_value='other'),self.assertRaises(ValueError):weekly.recover_branch(history)
        with patch.object(weekly,'command',side_effect=[rec['branch'],'','wrong']),self.assertRaises(ValueError):weekly.recover_branch(history)
        with patch.object(weekly,'ROOT',base),patch.object(weekly,'recover_branch'),patch.object(weekly,'synchronize') as sync,patch.object(weekly,'merge_daily_pr') as merge,patch.object(weekly,'prepare_pages') as pages,patch.object(weekly.subprocess,'run') as run:
            # 準備は作業場所だけ、再開は公開の続きだけを進め、どちらも新しい評価を作らない。
            weekly.daily_publication(prepare=True)
            self.assertEqual((sync.call_count,merge.call_count),(1,0))
            weekly.daily_publication()
            self.assertEqual((sync.call_count,merge.call_count),(1,1))
            run.assert_not_called();pages.assert_not_called()
            # ページの実物を用意できないときは、根拠のない評価を始めない。
            pages.side_effect=ValueError('build')
            with self.assertRaises(ValueError):weekly.daily_publication(13)
            run.assert_not_called();pages.side_effect=None
            weekly.daily_publication(13);self.assertEqual(run.call_args.args[0][-3:],['search-improve','--slot','13'])
        for option,expected in ((['--prepare'],((None,),{'prepare':True})),(['--recover-only'],((None,),{'prepare':False})),(['--slot','13'],((13,),{'prepare':False}))):
            with patch.object(sys,'argv',['scheduled','--daily',*option]),patch.object(weekly,'daily_publication') as run:
                self.assertEqual(weekly.main(),0);self.assertEqual((run.call_args.args,run.call_args.kwargs),expected)
        # 何をするか決まらない実行と、定点にない時刻は受け付けない。
        for option in (['--daily'],['--daily','--slot','8'],['--daily','--prepare','--slot','13'],['--prepare','--vault','x']):
            with self.subTest(option=option),patch.object(sys,'argv',['scheduled',*option]),patch.object(weekly,'daily_publication') as run,patch('sys.stderr'),self.assertRaises(SystemExit):
                weekly.main()
            run.assert_not_called()
        for error,code in ((subprocess.CalledProcessError(75,'x'),75),(BlockingIOError(),75),(subprocess.CalledProcessError(1,'x'),1)):
            with patch.object(sys,'argv',['scheduled','--daily','--slot','13']),patch.object(weekly,'daily_publication',side_effect=error):
                self.assertEqual(weekly.main(),code)

    def busy(self, folder, name='run.lock'):
        try:
            weekly.acquire(folder, 0, name).close()
        except BlockingIOError:
            return True
        return False

    def test_ci_and_live_checks_never_hold_the_lock_of_the_search(self):
        self.enterContext(patch.object(weekly, 'require_reviewed_commit'))
        import improve
        import search_cycle
        base = Path(self.temp.name)
        folder = base / 'knowledge/local/improvements/2026-12-20'
        folder.mkdir(parents=True)
        (folder / 'status.json').write_text(json.dumps({'status': 'updated', 'path': '/', 'after': {'description': '説明'}}))
        record = self.daily_record()
        info = {**self.info, 'headRefName': record['branch'], 'files': [{'path': weekly.SEO_FILE}]}
        merged = {**info, 'state': 'MERGED', 'mergedAt': '2026-12-20T00:00:00Z'}
        held = {}
        def note(name, value):
            held[name] = self.busy(self.private)
            return value
        def command(*args, **kwargs):
            return note(args[2], json.dumps(merged if 'merge' in held else info) if args[2] == 'view' else '')
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'command', side_effect=command), \
                patch.object(improve, 'published_change', side_effect=lambda *args: note('live', True)), \
                patch.object(search_cycle, 'sync_dashboard', side_effect=lambda *args: note('sync', ({}, True))):
            weekly.merge_daily_pr(self.path)
        self.assertEqual(held, {'view': False, 'checks': False, 'merge': False, 'live': False, 'sync': True})
        self.assertEqual(json.loads(self.path.read_text())['status'], 'published')

    def test_version_changes_only_while_no_search_is_running(self):
        releases = Path(self.temp.name) / 'knowledge/local/releases'
        held = []
        with patch.object(weekly, 'recover_branch'), patch.object(weekly, 'settle_pending'), \
                patch.object(weekly, 'synchronize', side_effect=lambda: held.append(self.busy(self.private))) as sync:
            self.assertEqual(weekly.prepare_workspace(releases), [])
            self.assertEqual(held, [True])
            # 検索・評価・集計が動いている間は、専用コピーの版を変えない。
            with weekly.acquire(self.private), patch.object(weekly, 'patience', return_value=0), self.assertRaises(BlockingIOError):
                weekly.prepare_workspace(releases)
            sync.assert_called_once()

    def test_checks_stop_waiting_before_the_day_ends(self):
        self.enterContext(patch.object(weekly, 'require_reviewed_commit'))
        for time, wait, expected in (((8, 0), None, 1200), ((23, 50), None, 600), ((23, 59, 30), None, 60), ((8, 0), 60, 60)):
            record = self.daily_record()
            info = {**self.info, 'headRefName': record['branch'], 'files': [{'path': weekly.SEO_FILE}]}
            with self.subTest(time=time, wait=wait), patch.object(weekly, 'datetime', wraps=datetime) as current, \
                    patch.object(weekly, 'command', side_effect=[json.dumps(info), subprocess.TimeoutExpired('checks', 1)]) as cmd:
                current.now.return_value = datetime(2026, 12, 24, *time, tzinfo=weekly.JST)
                with self.assertRaises(weekly.Waiting):
                    weekly.merge_daily_pr(self.path, wait)
                self.assertEqual(cmd.call_args.kwargs['timeout'], expected)
            self.assertEqual(json.loads(self.path.read_text())['status'], 'submitted')

    def test_evaluation_starts_while_another_process_waits_for_a_publication(self):
        base = Path(self.temp.name)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'prepare_workspace', return_value=[]), patch.object(weekly, 'prepare_pages'), \
                patch.object(weekly, 'merge_publications', return_value=[]) as merge, patch.object(weekly.subprocess, 'run') as run:
            with weekly.publishing(0):
                weekly.daily_publication(13)
                merge.assert_not_called()
                run.assert_called_once()
                with patch.object(weekly, 'patience', return_value=0), self.assertRaises(BlockingIOError):
                    weekly.daily_publication()
            # 空いていれば、CIの済んだ公開を先に統合する。待つのは短い時間だけ。
            weekly.daily_publication(13)
            self.assertEqual(merge.call_args.args[1], weekly.GLANCE)

    def test_commit_already_sent_by_the_evaluation_is_not_sent_again(self):
        self.enterContext(patch.object(weekly, 'require_reviewed_commit'))
        record = self.daily_record(status='awaiting_push')
        info = {**self.info, 'headRefName': record['branch'], 'files': [{'path': weekly.SEO_FILE}], 'state': 'MERGED', 'mergedAt': 't'}
        actual = weekly.exclusive
        def waited():
            # ロックを待つ間に、評価の処理が送信を終えた。
            self.path.write_text(json.dumps({**record, 'status': 'submitted'}))
            return actual()
        with patch.object(weekly, 'exclusive', side_effect=waited), patch.object(weekly, 'command', return_value=json.dumps(info)) as cmd, \
                patch.object(weekly, 'verify_daily_publication'):
            weekly.merge_daily_pr(self.path)
        self.assertEqual([call.args[:3] for call in cmd.call_args_list], [('gh', 'pr', 'view'), ('gh', 'pr', 'checks')])

    def test_round_records_keep_their_own_branch_and_journal(self):
        record={'date':'2026-12-24','slot':13,'cycle_id':'2026-12-24-13'}
        self.assertEqual(weekly.daily_identifier(record),'2026-12-24-13')
        self.assertEqual(weekly.daily_identifier({'date':'2026-12-20'}),'2026-12-20')
        for wrong in ({**record,'cycle_id':'2026-12-24-07'},{'date':'2026-12-24','slot':13},{**record,'slot':8},{**record,'date':'../x'}):
            with self.assertRaises(ValueError):weekly.daily_identifier(wrong)

    def test_resume_before_and_after_daily_commit(self):
        for boundary in ('main-dirty', 'branch-staged', 'committed'):
            with self.subTest(boundary=boundary), TemporaryDirectory() as directory:
                base = Path(directory)
                history = base / '.git/releases'
                seo = 'site/src/data/seo-overrides.json'
                path = base / seo
                path.parent.mkdir(parents=True)
                path.write_text('{}')
                with patch.object(weekly, 'ROOT', base):
                    cmd = weekly.command
                    cmd('git', 'init', '-b', 'main')
                    cmd('git', 'config', 'user.name', 'Test')
                    cmd('git', 'config', 'user.email', 'test@example.com')
                    cmd('git', 'add', '--', seo)
                    cmd('git', 'commit', '-m', 'Base')
                    parent = cmd('git', 'rev-parse', 'HEAD')
                    data = dict([('/services/', dict(description='改善'))])
                    path.write_text(json.dumps(data))
                    self.improvement(history, '2026-12-20', data)
                    blob = cmd('git', 'hash-object', seo)
                    history.mkdir()
                    journal = history / '2026-12-20-daily.json'
                    branch = 'feat/daily-2026-12-20'
                    journal.write_text(json.dumps({'status': 'preparing', 'date': '2026-12-20', 'origin': 'https://senpai-lab.com', 'branch': branch, 'base': parent, 'blob': blob}))
                    if boundary != 'main-dirty':
                        cmd('git', 'switch', '-c', branch)
                        cmd('git', 'add', '--', seo)
                    if boundary == 'committed':
                        cmd('git', 'commit', '-m', 'Daily')
                    weekly.recover_branch(history)
                    record = json.loads(journal.read_text())
                    self.assertEqual(record['status'], 'awaiting_push')
                    self.assertEqual(record['commit'], cmd('git', 'rev-parse', branch))
                    self.assertEqual(cmd('git', 'rev-parse', f'{branch}:{seo}'), blob)
                    self.assertEqual(cmd('git', 'branch', '--show-current'), 'main')
                    self.assertEqual(cmd('git', 'status', '--porcelain'), '')

    def workspace(self):
        """公開用コピーと同じ形の作業場所。記録の置き場所はGitの対象外にする。"""
        base = Path(self.temp.name) / 'repo'
        seo = base / weekly.SEO_FILE
        seo.parent.mkdir(parents=True)
        seo.write_text('{}')
        (base / '.gitignore').write_text('knowledge/\n')
        with patch.object(weekly, 'ROOT', base):
            for args in (('init', '-b', 'main'), ('config', 'user.name', 'Test'), ('config', 'user.email', 'test@example.com'), ('add', '.'), ('commit', '-m', 'Base')):
                weekly.command('git', *args)
        releases = base / 'knowledge/local/releases'
        releases.mkdir(parents=True)
        return base, seo, releases

    def improvement(self, releases, name, data):
        path = releases.parent / 'improvements' / name / 'status.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'status': 'updated', 'path': '/services/', 'origin': 'https://senpai-lab.com', 'period_end': name[:10], 'slot': int(name[-2:]),
                                    'before': None, 'after': data.get('/services/'),
                                    'interview_id': 'a' * 64, 'interview_version': 'b', 'output_version': weekly.fingerprint(data)}))

    def test_held_change_moves_to_its_branch_and_frees_the_workspace(self):
        data = {'/services/': {'description': '改善'}}
        for held in ({'status': 'pending'}, {'status': 'pending', 'resolution': {'status': 'no_unpublished_changes'}}, None):
            with self.subTest(held=held):
                self.temp.cleanup()
                Path(self.temp.name).mkdir()
                base, seo, releases = self.workspace()
                seo.write_text(json.dumps(data))
                self.improvement(releases, '2026-12-24-13', data)
                path = releases / '2026-12-24-13-daily.json'
                if held:
                    path.write_text(json.dumps({**held, 'date': '2026-12-24', 'slot': 13, 'cycle_id': '2026-12-24-13', 'origin': 'https://senpai-lab.com'}))
                with patch.object(weekly, 'ROOT', base):
                    weekly.recover_branch(releases)
                    record = json.loads(path.read_text())
                    self.assertEqual((record['status'], record['branch'], record['slot']), ('awaiting_push', 'feat/daily-2026-12-24-13', 13))
                    self.assertNotIn('resolution', record)
                    self.assertEqual(record['interview_authorizations'][weekly.SEO_FILE]['interview_version'], 'b')
                    self.assertEqual(weekly.command('git', 'show', f'{record["branch"]}:{weekly.SEO_FILE}'), json.dumps(data))
                    self.assertEqual((weekly.command('git', 'branch', '--show-current'), weekly.command('git', 'status', '--porcelain')), ('main', ''))
                    # 承認を確かめられない変更は、コミットしても送信しない。
                    with self.assertRaisesRegex(ValueError, '本人確認'):
                        weekly.merge_daily_pr(path)
                    self.deployment_ready.return_value = False
                    with self.assertRaisesRegex(ValueError, '接続待ち'):
                        weekly.merge_daily_pr(path)
                    self.deployment_ready.return_value = True

    def test_unreviewed_change_is_never_committed_but_does_not_stop_the_evaluation(self):
        base, seo, releases = self.workspace()
        self.improvement(releases, '2026-12-24-13', {'/services/': {'description': '検収した文'}})
        seo.write_text('{"/services/": {"description": "検収していない文"}}')
        (releases / '2026-12-23-07-daily.json').write_text('{')
        (releases / '2026-12-23-13-daily.json').write_text(json.dumps({'status': 'submitted', 'date': '2026-12-23', 'slot': 13}))
        actual, started = subprocess.run, []
        def run(args, **kwargs):
            if args[0] == 'git':
                return actual(args, **kwargs)
            started.append(args)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'prepare_pages') as pages, patch.object(weekly.subprocess, 'run', side_effect=run):
            weekly.daily_publication(19)
            pages.assert_called_once()
            self.assertEqual(started[0][-3:], ['search-improve', '--slot', '19'])
            self.assertEqual(weekly.command('git', 'log', '--format=%s'), 'Base')
            self.assertIn('検収していない文', seo.read_text())
            # 準備と再開は、進められなかったものを失敗として知らせる。
            with self.assertRaisesRegex(ValueError, '作業場所、mainとの同期'):
                weekly.daily_publication(prepare=True)
            with self.assertRaisesRegex(ValueError, '（2026-12-23-07-daily、2026-12-23-13-daily）'):
                weekly.daily_publication()
            self.assertEqual(len(started), 1)
        failed = json.loads((releases / '2026-12-23-13-daily.json').read_text())
        self.assertEqual(failed['status'], 'submitted')
        self.assertIn('次の実行で続けます', failed['detail'])
        self.assertTrue(failed['failed_at'])
        self.assertEqual((releases / '2026-12-23-07-daily.json').read_text(), '{')

    def body_workspace(self):
        """本文の1つの文だけを検収した回の、公開用の作業場所。"""
        base, seo, releases = self.workspace()
        site, before, after = base / weekly.DAILY_FILES[1], '同じ作業を繰り返している', '同じ作業を繰り返しているので、手順を見直したい'
        site.write_text(json.dumps({'services': [{'slug': 'workflows', 'price': '月額5万円', 'description': before}]}, ensure_ascii=False, indent=2))
        with patch.object(weekly, 'ROOT', base):
            weekly.command('git', 'add', '.')
            weekly.command('git', 'commit', '-m', 'Site')
        name, reviewed = '2026-12-24-13', site.read_text().replace(before, after)
        self.reviewed = {'place': 'services.workflows.description', 'before': {'body': before}, 'after': {'body': after}}
        self.body_improvement(releases, name, reviewed)
        return base, site, releases, releases / f'{name}-daily.json', reviewed

    def body_improvement(self, releases, name, text):
        self.improvement(releases, name, json.loads(text))
        status = releases.parent / 'improvements' / name / 'status.json'
        status.write_text(json.dumps({**json.loads(status.read_text()), **self.reviewed}))

    def test_body_change_is_published_only_when_it_is_the_one_reviewed_sentence(self):
        base, site, releases, path, reviewed = self.body_workspace()
        site.write_text(reviewed)
        with patch.object(weekly, 'ROOT', base):
            weekly.recover_branch(releases)
            record = json.loads(path.read_text())
            self.assertEqual((record['status'], record['file']), ('awaiting_push', weekly.DAILY_FILES[1]))
            self.assertEqual(list(record['interview_authorizations']), [weekly.DAILY_FILES[1]])
            self.assertEqual(weekly.command('git', 'show', f'{record["branch"]}:{record["file"]}'), reviewed)
            weekly.require_reviewed_commit(releases.parent, record, record['commit'])
            # 送信する前と統合する前にも、コミットの中身を検収した1つの文と照合する。
            weekly.command('git', 'switch', record['branch'])
            site.write_text(reviewed.replace('月額5万円', '月額3万円'))
            weekly.command('git', 'commit', '--amend', '-a', '--no-edit')
            changed = {**record, 'commit': weekly.command('git', 'rev-parse', 'HEAD')}
            actual = weekly.command
            info = {'state': 'OPEN', 'headRefOid': changed['commit'], 'headRefName': record['branch'], 'baseRefName': 'main', 'files': [{'path': record['file']}]}
            for state in ({'status': 'awaiting_push'}, {'status': 'submitted', 'pr': self.record['pr']}):
                path.write_text(json.dumps({**changed, **state}))
                sent = []

                def run(*args, **kwargs):
                    if args[0] == 'gh' or 'push' in args:
                        sent.append(args)
                        return json.dumps(info)
                    return actual(*args, **kwargs)
                with self.subTest(state=state['status']), patch.object(weekly, 'command', side_effect=run), self.assertRaisesRegex(ValueError, '検収した変更と、公開する内容が一致しません'):
                    weekly.merge_daily_pr(path)
                self.assertEqual([args for args in sent if args[:3] != ('gh', 'pr', 'view')], [])

    def test_body_change_with_anything_else_stays_uncommitted(self):
        base, site, releases, path, reviewed = self.body_workspace()
        extra = reviewed.replace('月額5万円', '月額3万円')
        site.write_text(extra)
        # 記録した版と一致しても、検収した文のほかに違いがあれば公開しない。
        self.body_improvement(releases, '2026-12-24-13', extra)
        with patch.object(weekly, 'ROOT', base):
            with self.assertRaisesRegex(ValueError, '検収した変更と、公開する内容が一致しません'):
                weekly.recover_branch(releases)
            # 2つのファイルが同時に変わった作業場所は、どの検収の記録とも一致しない。
            self.body_improvement(releases, '2026-12-24-13', reviewed)
            site.write_text(reviewed)
            (base / weekly.SEO_FILE).write_text('{"/": {}}')
            with self.assertRaises(ValueError):
                weekly.recover_branch(releases)
            self.assertEqual(weekly.command('git', 'log', '--format=%s'), 'Site\nBase')
            self.assertEqual(weekly.command('git', 'branch', '--show-current'), 'main')
        self.assertRaises(ValueError, weekly.daily_file, {'file': 'site/src/data/faq.ts'})

    def test_one_failed_publication_does_not_stop_the_next_one(self):
        base = Path(self.temp.name)
        releases = base / 'knowledge/local/releases'
        releases.mkdir(parents=True)
        for name in ('2026-12-23-07', '2026-12-23-13'):
            (releases / f'{name}-daily.json').write_text('{"status": "submitted"}')
        seen = []
        def merge(path, wait):
            seen.append(path.name)
            if '-07-' in path.name:
                raise subprocess.CalledProcessError(1, 'checks')
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'merge_daily_pr', side_effect=merge):
            self.assertEqual(weekly.resume_publications(releases), ['2026-12-23-07-daily'])
            self.assertEqual(seen, ['2026-12-23-07-daily.json', '2026-12-23-13-daily.json'])
            # 公開を続けられなかったときは、成功として終えない。
            with self.assertRaises(ValueError):
                weekly.daily_publication()

    def test_failed_dashboard_sync_is_retried_without_search_or_ai(self):
        import open_items
        import search_cycle
        base = Path(self.temp.name)
        releases = base / 'knowledge/local/releases'
        releases.mkdir(parents=True)
        now = datetime.now(weekly.JST)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'recover_branch'), patch.object(weekly, 'synchronize'), \
                patch.object(weekly, 'settle_pending'), patch.object(weekly.subprocess, 'run') as run, patch.object(search_cycle, 'sync_dashboard') as sync:
            weekly.daily_publication()
            open_items.record_sync(releases.parent, now, True)
            weekly.daily_publication()
            sync.assert_not_called()
            open_items.record_sync(releases.parent, now, False)
            sync.return_value = ({}, False)
            with self.assertRaisesRegex(ValueError, '管理画面への同期'):
                weekly.daily_publication()
            sync.return_value = ({}, True)
            weekly.daily_publication()
            self.assertEqual(sync.call_count, 2)
            # ロックを待つ間にほかの処理が同期を終えていれば、送り直さない。
            open_items.record_sync(releases.parent, now, True)
            weekly.resync(releases.parent)
            self.assertEqual(sync.call_count, 2)
            run.assert_not_called()

    def test_sync_does_not_overwrite_dirty_workspace(self):
        with patch.object(weekly, 'command', side_effect=['main', ' M file']) as cmd:
            with self.assertRaises(ValueError):
                weekly.synchronize()
            self.assertEqual(cmd.call_count, 2)

    def test_sync_fast_forwards_clean_main_and_refreshes_dependencies(self):
        base = Path(self.temp.name)
        site = base / 'site'
        site.mkdir()
        (site / 'package-lock.json').write_text('lock')
        (site / 'package.json').write_text(json.dumps({'volta': {'node': '24', 'npm': '10'}}))
        for use_volta in (True, False):
            with patch.object(weekly, 'ROOT', base), patch.object(weekly.shutil, 'which', return_value=use_volta), \
                 patch.object(weekly, 'command', side_effect=['main', '', f'https://github.com/{weekly.REPO}.git', '', '', '']) as cmd:
                weekly.synchronize()
                self.assertEqual(cmd.call_args_list[4].args, ('git', 'merge', '--ff-only', 'origin/main'))
                self.assertIn('ci', cmd.call_args_list[5].args)
        (site / 'node_modules').mkdir()
        with patch.object(weekly, 'ROOT', base), \
             patch.object(weekly, 'command', side_effect=['main', '', f'https://github.com/{weekly.REPO}', '', '']) as cmd:
            weekly.synchronize()
            self.assertEqual(cmd.call_count, 5)

    def test_pages_are_built_only_when_they_do_not_match_the_source(self):
        # 公開用コピーに一度もビルドがなく、どの回の評価も「確認待ち」で終わっていた。
        base = Path(self.temp.name)
        info = base / 'site/dist/build-info.json'
        info.parent.mkdir(parents=True)
        (base / 'site/package.json').write_text(json.dumps({'volta': {'node': '24', 'npm': '10'}}))
        for current, result, builds in ((None, 'new', 1), ('old', 'new', 1), ('new', 'new', 0), ('old', 'old', 1)):
            info.unlink(missing_ok=True)
            if current:
                info.write_text(json.dumps({'sourceFingerprint': current}))
            calls = []

            def command(*args, timeout=120):
                calls.append(args)
                if 'build' in args:
                    info.write_text(json.dumps({'sourceFingerprint': result}))
                return 'new'
            with self.subTest(current=current, result=result), patch.object(weekly, 'ROOT', base), patch.object(weekly, 'command', side_effect=command):
                if result == 'new':
                    weekly.prepare_pages()
                else:
                    with self.assertRaises(ValueError):
                        weekly.prepare_pages()
                self.assertEqual(sum('build' in args for args in calls), builds)

    def test_sync_rejects_wrong_remote_and_branch(self):
        for responses in (['other'], ['main', '', 'https://example.com/unknown']):
            with patch.object(weekly, 'command', side_effect=responses) as cmd:
                with self.assertRaises(ValueError):
                    weekly.synchronize()
                self.assertEqual(cmd.call_count, len(responses))

    def test_merge_resume_already_merged_and_closed(self):
        merged = {**self.info, 'state': 'MERGED', 'mergedAt': '2026-12-20T00:00:00Z'}
        with patch.object(weekly, 'command', return_value=json.dumps(merged)) as cmd, \
             patch.object(weekly, 'synchronize') as sync, patch.object(weekly, 'verify_reading') as verify:
            weekly.merge_article_pr(self.path)
            sync.assert_called_once()
            self.assertEqual([call.args[2] for call in cmd.call_args_list], ['view', 'checks'])
            # 統合した後の実行は、本番との照合だけを続ける。
            weekly.merge_article_pr(self.path)
            sync.assert_called_once()
            self.assertEqual(verify.call_count, 2)
        self.path.write_text(json.dumps(self.record))
        base = Path(self.temp.name)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'PRIVATE', base / 'private'), \
             patch.object(weekly, 'command', return_value=json.dumps({**self.info, 'state': 'CLOSED'})):
            weekly.merge_article_pr(self.path)
        self.assertEqual(json.loads(self.path.read_text())['resolution']['status'], 'pull_request_closed')
        self.path.write_text(json.dumps({**self.record, 'branch': 'not-weekly'}))
        with patch.object(weekly, 'command') as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_not_called()

    def test_scheduled_main_runs_pending_and_current_release(self):
        base = Path(self.temp.name)
        history = base / 'knowledge/local/releases'
        history.mkdir(parents=True)
        today = history / '2026-12-24.json'
        today.write_text('{}')
        private = base / 'private'
        self.enterContext(patch.object(weekly, 'PRIVATE', private))
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'recover_branch'), patch.object(weekly, 'synchronize'), \
             patch.object(weekly, 'datetime') as current, \
             patch.object(weekly, 'merge_article_pr', return_value=False) as merge, patch.object(weekly.subprocess, 'run') as run, \
             patch.object(weekly, 'prepare_pages') as pages, \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            current.now.return_value = datetime(2026, 12, 24, 8, tzinfo=weekly.JST)
            self.assertEqual(weekly.main(), 0)
            self.assertEqual(merge.call_count, 2)
            self.assertIn('weekly', run.call_args.args[0])
            pages.assert_called_once()
        today.unlink()
        status = private / 'weekly-readings/2026-12-24/status.json'
        status.parent.mkdir(parents=True)
        status.write_text('{"status": "pending"}')
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'recover_branch'), patch.object(weekly, 'synchronize'), \
             patch.object(weekly, 'datetime') as current, \
             patch.object(weekly, 'merge_article_pr') as merge, patch.object(weekly.subprocess, 'run') as run, \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            current.now.return_value = datetime(2026, 12, 25, 8, tzinfo=weekly.JST)
            self.assertEqual(weekly.main(), 0)
            merge.assert_not_called()
            run.assert_not_called()
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'recover_branch'), \
             patch.object(weekly, 'synchronize', side_effect=ValueError('not clean')), \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            self.assertEqual(weekly.main(), 1)

    def run_main(self, day, allowance=(True, '利用可'), waiting=None):
        base = Path(self.temp.name)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'PRIVATE', base / 'private'), \
             patch.object(weekly, 'recover_branch'), patch.object(weekly, 'synchronize'), patch.object(weekly, 'prepare_pages'), \
             patch.object(weekly, 'datetime', wraps=datetime) as current, \
             patch.object(weekly, 'included_allowance', return_value=allowance), \
             patch.object(weekly.article_queue, 'waiting_draft', return_value=waiting), \
             patch.object(weekly.subprocess, 'run') as run, \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            current.now.return_value = datetime(2026, 12, day, 8, tzinfo=weekly.JST)
            self.assertEqual(weekly.main(), 0)
        return run

    def test_approved_draft_runs_on_any_day_and_waiting_for_allowance_is_not_a_failure(self):
        base = Path(self.temp.name)
        for end in ('2026-12-24', '2026-12-27'):
            status = base / 'private/weekly-readings' / end / 'status.json'
            status.parent.mkdir(parents=True)
            status.write_text('{"status": "pending"}')
        self.run_main(25).assert_not_called()
        record = {'id': 'a' * 64, 'target': '2026-12-24'}
        self.run_main(25, (False, '利用枠の回復待ち'), record).assert_not_called()
        for folder in (base / 'private/weekly-readings', base / 'knowledge/local/readings'):
            saved = json.loads((folder / '2026-12-24/status.json').read_text())
            self.assertEqual((saved['status'], saved['interview_id']), ('pending', record['id']))
            self.assertIn('利用枠の回復待ち', saved['detail'])
            self.assertNotIn('pending_reason', saved)
        self.run_main(28, waiting=record).assert_called_once()

    def test_period_missed_on_its_due_day_is_started_the_next_day(self):
        self.run_main(25).assert_called_once()

    def test_does_not_publish_another_article_on_recovery_day(self):
        base = Path(self.temp.name)
        history = base / 'knowledge/local/releases'; history.mkdir(parents=True)
        previous = history / '2026-12-21.json'; previous.write_text(json.dumps(self.record))
        second = history / '2026-12-24.json'; second.write_text(json.dumps(self.record))
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'recover_branch'), patch.object(weekly, 'synchronize'), \
             patch.object(weekly, 'datetime', wraps=datetime) as current, \
             patch.object(weekly, 'merge_article_pr') as merge, patch.object(weekly.subprocess, 'run') as run, \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            current.now.return_value = datetime(2026, 12, 24, 8, tzinfo=weekly.JST)
            merge.side_effect = lambda path: path.write_text(json.dumps({**self.record, 'mergedAt': '2026-12-23T23:00:00Z', 'verified_at': None}))
            self.assertEqual(weekly.main(), 0)
            merge.assert_called_once_with(previous)
            run.assert_not_called()
            # 同じ日の次の実行は、統合した記事の照合だけを続ける。
            self.assertEqual(weekly.main(), 0)
            self.assertEqual([call.args for call in merge.call_args_list], [(previous,), (previous,)])
            run.assert_not_called()

    def test_one_failed_reading_does_not_stop_the_later_ones(self):
        import search_cycle
        base = Path(self.temp.name)
        history = base / 'knowledge/local/releases'; history.mkdir(parents=True)
        broken, failing, later = (history / f'2026-12-{day}.json' for day in (18, 21, 24))
        broken.write_text('{')
        for path in (failing, later):
            path.write_text(json.dumps({**self.record, 'files': {weekly.READINGS_FILE: 'b'}}))
        merged = []

        def merge(path):
            json.loads(path.read_text())
            if path == failing:
                raise ValueError('公開範囲の承認が必要です')
            merged.append(path)
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'PRIVATE', base / 'private'), patch.object(weekly, 'recover_branch'), \
             patch.object(weekly, 'synchronize'), patch.object(weekly, 'prepare_pages'), patch.object(weekly, 'datetime', wraps=datetime) as current, \
             patch.object(weekly, 'merge_article_pr', side_effect=merge), patch.object(weekly.subprocess, 'run') as run, \
             patch.object(search_cycle, 'sync_dashboard', return_value=({}, False)), \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]), redirect_stderr(StringIO()) as output:
            current.now.return_value = datetime(2026, 12, 27, 8, tzinfo=weekly.JST)
            for count in range(1, weekly.CHECK_LIMIT + 1):
                # 後の公開と新しい編集まで進めたうえで、残った失敗を終了コードで知らせる。
                self.assertEqual(weekly.main(), 1)
                self.assertEqual((merged, run.call_count), ([later] * count, count))
        self.assertIn('終わっていない公開があります（2026-12-18、2026-12-21）', output.getvalue())
        record = json.loads(failing.read_text())
        self.assertEqual(record['check_failures']['count'], weekly.CHECK_LIMIT)
        self.assertIn('公開するには、本人がもう一度許可します', record['detail'])
        self.assertIn(weekly.HAND_MERGE, record['detail'])

    def test_command_returns_stripped_output(self):
        with patch.object(weekly.subprocess, 'check_output', return_value=' ok\n') as command:
            self.assertEqual(weekly.command('example'), 'ok')
            self.assertEqual(command.call_args.kwargs['cwd'], weekly.ROOT)

if __name__ == '__main__':
    unittest.main()
