"""定額認証・下書きの入力検査・失敗時の再送を合成データで検証する。"""

from io import BytesIO
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
from urllib.error import HTTPError, URLError

import contact_codex as worker
import integration_http


class CodexReplyTest(unittest.TestCase):
    draft = {'subject': 'お問い合わせの件', 'body': 'ご相談ありがとうございます。'}
    job = {'id': 'example-job', 'leaseToken': 'lease-token', 'input': {'subject': '相談', 'inquiry': '合成内容', 'guidance': ''}}

    def setUp(self):
        self.job = {**self.job, 'leaseExpiresAt': (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()}
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.private = Path(tmp.name)
        secret = self.private / 'secret'
        secret.write_text('t' * 40)
        secret.chmod(0o600)
        self.settings = {'codex_enabled': True, 'codex_auto_reload_off_confirmed': True, 'codex_worker_secret_file': str(secret)}
        self.marker = self.private / 'contact-codex-pending.json'

    def test_secret_is_private_and_valid(self):
        path = Path(self.settings['codex_worker_secret_file'])
        self.assertEqual(worker.secret_at(str(path)), 't' * 40)
        path.chmod(0o644)
        with self.assertRaises(ValueError): worker.secret_at(str(path))
        path.chmod(0o600)
        for invalid in ('short', 'a' * 35 + ' space'):
            path.write_text(invalid)
            with self.assertRaises(ValueError): worker.secret_at(str(path))
        with self.assertRaises(ValueError): worker.secret_at(str(self.private))

    def test_post_uses_fixed_endpoint_and_rejects_unconfirmed_response(self):
        opener = Mock()
        accepted = b'{"ok":true,"job":null}'
        at_limit = accepted + b' ' * (131072 - len(accepted))
        opener.open.side_effect = [BytesIO(accepted), BytesIO(b'{"ok":false}'), BytesIO(b'[]'),
                                   BytesIO(at_limit), BytesIO(at_limit + b' ')]
        with patch.object(integration_http, 'build_opener', return_value=opener) as make:
            self.assertEqual(worker.post('secret', {'action':'claim'}), {'ok':True,'job':None})
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, worker.ENDPOINT)
            self.assertEqual(request.get_header('X-contact-ai-worker-secret'), 'secret')
            self.assertEqual(opener.open.call_args.kwargs['timeout'], 20)
            self.assertIsInstance(make.call_args.args[0], integration_http.NoRedirect)
            for _ in range(2):
                with self.assertRaises(ValueError): worker.post('secret', {})
            self.assertEqual(worker.post('secret', {}), {'ok':True,'job':None})
            with self.assertRaises(ValueError): worker.post('secret', {})
        self.assertIsNone(integration_http.NoRedirect().redirect_request(None,None,302,'',{},'https://example.invalid'))

    def test_draft_contract_and_command(self):
        self.assertTrue(worker.valid_draft(self.draft))
        for data in (None, {}, {'subject': 'x\n', 'body': 'a'}, {'subject': 'x', 'body': ''},
                     {'subject': 'x'*201, 'body':'text'}, {'subject': 'x', 'body': 'b'*10001},
                     {'subject': '😀'*101, 'body':'text'}, {'subject':'x','body':'😀'*5001},
                     {'subject': 1, 'body':'a'}, {'subject':'x', 'body':3}):
            self.assertFalse(worker.valid_draft(data))

        def fake_run(cmd, **kwargs):
            self.assertIn('--ephemeral', cmd)
            self.assertIn('--ignore-user-config', cmd)
            self.assertNotIn('OPENAI_API_KEY', kwargs['env'])
            self.assertIn('合成内容', kwargs['input'])
            Path(cmd[cmd.index('-o')+1]).write_text(json.dumps(self.draft))
            return subprocess.CompletedProcess(cmd, 0)

        with patch.object(worker.subprocess, 'run', side_effect=fake_run):
            self.assertEqual(worker.generate_draft(self.job['input']), (self.draft, None, False))
        for result in (1, 0):
            with patch.object(worker.subprocess, 'run', return_value=subprocess.CompletedProcess([], result)):
                self.assertEqual(worker.generate_draft({}), (None, 'runner_error', True))
        with patch.object(worker.subprocess, 'run', side_effect=subprocess.TimeoutExpired([], 180)):
            self.assertEqual(worker.generate_draft({}), (None, 'timeout', True))
        for text in ('not JSON', '{}'):
            def malformed(cmd, **kwargs):
                Path(cmd[cmd.index('-o')+1]).write_text(text)
                return subprocess.CompletedProcess(cmd, 0)
            with patch.object(worker.subprocess, 'run', side_effect=malformed):
                self.assertEqual(worker.generate_draft({}), (None, 'invalid_output', True))

    def test_draft_uses_current_price_and_rejects_unapproved_old_amount(self):
        business = {'services':[{'prices':[{'amount':598000}]}], 'initial_consultation':'無料', 'usage_fee_note':'別途'}
        def fake_run(command, **kwargs):
            self.assertIn('598000',kwargs['input'])
            Path(command[command.index('-o')+1]).write_text(json.dumps({'subject':'ご案内','body':'月額29.8万円からです。'}))
            return subprocess.CompletedProcess(command,0)
        with patch.object(worker,'current_business',return_value=business), patch.object(worker.subprocess,'run',side_effect=fake_run):
            self.assertEqual(worker.generate_draft(self.job['input']), (None,'invalid_output',True))
            self.assertIsNotNone(worker.generate_draft({**self.job['input'],'guidance':'個別見積もりの金額は298,000円です。'})[0])\n            for guidance in ('298,000円の単品は撤廃。案内しない。','個別見積もりの金額は298,000円ではありません。'):\n                self.assertIsNone(worker.generate_draft({**self.job['input'],'guidance':guidance})[0])

    def test_terminal_no_paid_usage_and_invalid_job(self):
        for bad in (None, {'subject':'x'}, {'subject': 'a'*10001, 'inquiry':'', 'guidance':''}):
            self.assertEqual(worker.terminal_result({**self.job, 'input':bad})['errorCode'], 'invalid_output')
        for reason, code in [('ログインなし', 'auth'), ('利用枠がありません', 'rate_limit')]:
            with patch.object(worker, 'included_allowance', return_value=(False,reason)), patch.object(worker,'generate_draft') as gen:
                result = worker.terminal_result(self.job)
                self.assertEqual(result['errorCode'], code)
                self.assertFalse(result['retryable'])
                gen.assert_not_called()
        with patch.object(worker, 'included_allowance', return_value=(True,'')):
            with patch.object(worker,'generate_draft', return_value=(None,'timeout',True)):
                self.assertEqual(worker.terminal_result(self.job)['errorCode'], 'timeout')
            with patch.object(worker,'generate_draft', side_effect=OSError):
                self.assertEqual(worker.terminal_result(self.job)['errorCode'], 'runner_error')
            with patch.object(worker,'generate_draft', return_value=(self.draft,None,False)):
                self.assertEqual(worker.terminal_result(self.job)['draft'],self.draft)

    def test_terminal_avoids_generation_when_lease_cannot_cover_execution(self):
        with patch.object(worker, 'included_allowance') as allowed, patch.object(worker, 'generate_draft') as generate:
            for expiry in (None, 'invalid', '2026-12-19T00:00:00', (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()):
                job = {**self.job, 'leaseExpiresAt': expiry}
                result = worker.terminal_result(job)
                self.assertEqual((result['errorCode'], result['retryable']), ('timeout', True))
            allowed.assert_not_called()
            generate.assert_not_called()
        with patch.object(worker, 'lease_allows_generation', side_effect=[True, False]), patch.object(worker, 'included_allowance', return_value=(True, '')), patch.object(worker, 'generate_draft') as generate:
            self.assertEqual(worker.terminal_result(self.job)['errorCode'], 'timeout')
            generate.assert_not_called()

    def test_run_no_jobs_and_unconfigured(self):
        with patch.object(worker, 'post', return_value={'ok':True,'job':None}) as post:
            self.assertEqual(worker.run(self.private, {}),0)
            self.assertEqual(worker.run(self.private, {'codex_enabled':True}),0)
            post.assert_not_called()
            self.assertEqual(worker.run(self.private, self.settings),0)
            post.assert_called_once()
        for bad in ({'id':'a'}, 'bad'):
            with patch.object(worker,'post',return_value={'job':bad}):
                self.assertEqual(worker.run(self.private,self.settings),1)
        self.assertEqual(worker.run(self.private,{**self.settings,'codex_worker_secret_file':'/missing'}),1)

    def test_ambiguous_delivery_is_retried_without_new_generation(self):
        done = {'action':'complete','id':self.job['id'],'leaseToken':self.job['leaseToken'],'draft':self.draft}
        with patch.object(worker,'post',side_effect=[{'job':self.job}, URLError('timeout')]), patch.object(worker,'terminal_result',return_value=done) as draft:
            self.assertEqual(worker.run(self.private,self.settings),1)
            draft.assert_called_once()
        self.assertEqual(json.loads(self.marker.read_text()),{**done, "business_version":worker.business_version()})
        self.assertEqual(self.marker.stat().st_mode & 0o777,0o600)
        with patch.object(worker,'post',return_value={'ok':True,'status':'completed'}) as post, patch.object(worker,'terminal_result') as generate:
            self.assertEqual(worker.run(self.private,self.settings),0)
            self.assertEqual(post.call_args.args[1],done)
            generate.assert_not_called()
        self.assertFalse(self.marker.exists())
        with patch.object(worker,'post',side_effect=[{'job':self.job},{'ok':True,'status':'completed'}]),patch.object(worker,'terminal_result',return_value=done):
            self.assertEqual(worker.run(self.private,self.settings),0)

    def test_pending_draft_with_changed_price_is_archived_and_requeued(self):
        done = {'action':'complete','id':self.job['id'],'leaseToken':self.job['leaseToken'],'draft':self.draft,
                'business_version':'previous'}
        self.marker.write_text(json.dumps(done))
        with patch.object(worker,'post',return_value={'ok':True,'status':'queued'}) as post, patch.object(worker,'terminal_result') as generate:
            self.assertEqual(worker.run(self.private,self.settings),0)
            self.assertEqual(post.call_args.args[1]['action'],'fail')
            self.assertTrue(post.call_args.args[1]['retryable'])
            generate.assert_not_called()
        self.assertFalse(self.marker.exists())
        archive = next(self.private.glob('contact-codex-stale-*.json'))
        self.assertEqual(json.loads(archive.read_text()),done)

    def test_expired_and_unconfirmed_result(self):
        self.marker.write_text('{}')
        for status in (503,409):
            with patch.object(worker,'post',side_effect=HTTPError(worker.ENDPOINT,status,'fixture',None,None)):
                self.assertEqual(worker.run(self.private,self.settings),1 if status == 503 else 0)
        self.assertFalse(self.marker.exists())
        self.marker.write_text('{}')
        with patch.object(worker,'post',return_value={'ok':True,'status':'unknown'}):
            self.assertEqual(worker.run(self.private,self.settings),1)
        self.assertTrue(self.marker.exists())
