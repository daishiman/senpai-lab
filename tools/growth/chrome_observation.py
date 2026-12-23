#!/usr/bin/env python3
"""仕事用ChromeとのNative Messaging。Chrome拡張が取得した公開検索だけを受け渡す。"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import struct
import sys
from time import time, sleep
from uuid import uuid4

HOST = 'com.senpai.search_observations'
PROVIDERS = {'google', 'google-ai-mode', 'chatgpt-web', 'claude-web', 'gemini-web', 'grok-web', 'bing', 'copilot-web'}
JOB_ID = re.compile(r'[a-f0-9]{32}')
ROW_LEASE = 190
NO_SOURCE = "回答は確認しましたがWeb検索表示または引用元URLを確認できません"
DIAGNOSTICS = {
    'tab-open-unconfirmed': '検索タブ作成未確認',
    'input-unconfirmed': '質問入力未確認',
    'send-unconfirmed': '質問送信未確認',
    'google-account-unconfirmed': 'Google画面の仕事用アカウント照合未確認',
    'ai-mode-navigation-unconfirmed': 'AIモードへの遷移未確認',
    'search-results-unconfirmed': '検索結果の表示・安定確認未達',
    'answer-unconfirmed': '回答本文の検出未確認',
    'answer-completion-unconfirmed': '回答生成完了・安定確認未達',
    'answer-length-insufficient': '回答の確認条件（80文字）未達',
    'search-and-citation-unconfirmed': 'Web検索表示・引用元URLとも未確認',
    'search-display-unconfirmed': 'Web検索表示未確認',
    'citation-links-unconfirmed': '引用元URL未確認',
}


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write(path, data):
    temporary = path.with_name(f'.{path.name}.{uuid4().hex}')
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(data, file, ensure_ascii=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def locked(root):
    with (root / 'queue.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def finish(state, detail):
    state.update(status='partial', detail=detail, claim=None)


def failure_diagnostics(state):
    """質問の順序と固定診断だけを、結果を返す際の欠測理由に加える。"""
    details = [f'{index}問目: {DIAGNOSTICS[row["diagnostic"]]}' for index, row in enumerate(state['records'], 1)
               if row.get('diagnostic') in DIAGNOSTICS]
    diagnostic = state.get('failure_diagnostic')
    if diagnostic in DIAGNOSTICS:
        details.append(f'{len(state["records"]) + 1}問目: {DIAGNOSTICS[diagnostic]}')
    return '、'.join(details)


def handle(root, message, now=None):
    """ネイティブホストから任意のコマンド・ファイル・URLを実行させない。"""
    now = time() if now is None else now
    config = read(root / 'config.json', {})
    if not isinstance(message, dict) or not isinstance(message.get('account'), str) or not config.get('account'):
        return {'error': '仕事用プロファイル確認待ち'}
    if message['account'].casefold() != config['account'].casefold():
        return {'error': '仕事用プロファイルが一致しません'}
    action = message.get('action')
    with locked(root):
        if action == 'poll':
            write(root / 'heartbeat.json', {'at': now})
            for job_dir in sorted((root / 'jobs').iterdir(), key=lambda path: path.stat().st_mtime):
                if not JOB_ID.fullmatch(job_dir.name) or not job_dir.is_dir():
                    continue
                request = read(job_dir / 'request.json', {})
                state_path = job_dir / 'state.json'
                state = read(state_path, {})
                if state.get('status') != 'pending' or request.get('provider') not in PROVIDERS:
                    continue
                if now >= request['expires']:
                    finish(state, '仕事用Chromeの検索期限を超過しました')
                    write(state_path, state)
                    continue
                if state.get('claim'):
                    if now < state['claim']['expires']:
                        # 前の拡張処理が実行中。同じ質問を送信し直さない。
                        return {}
                    finish(state, '仕事用Chromeの途中処理が中断されました')
                    write(state_path, state)
                    continue
                index = len(state['records'])
                token = uuid4().hex
                state['claim'] = {'token': token, 'expires': now + ROW_LEASE}
                write(state_path, state)
                return {'task': {'job': job_dir.name, 'token': token, 'provider': request['provider'], 'text': request['texts'][index]}}
            return {}
        if action == 'result':
            identifier = message.get('job')
            if not isinstance(identifier, str) or not JOB_ID.fullmatch(identifier):
                return {'error': '観測IDが不正です'}
            job_dir = root / 'jobs' / identifier
            request = read(job_dir / 'request.json', {})
            state_path = job_dir / 'state.json'
            state = read(state_path, {})
            claim = state.get('claim') or {}
            if (state.get('status') != 'pending' or not claim or claim['token'] != message.get('token')
                    or now >= request['expires'] or now >= claim['expires']):
                return {'error': '観測の有効期限または照合IDが一致しません'}
            result = message.get('result')
            if not isinstance(result, dict):
                return {'error': '観測結果の形式が不正です'}
            error = result.get('error')
            diagnostic = result.get('diagnostic')
            diagnostic = diagnostic if isinstance(diagnostic, str) and diagnostic in DIAGNOSTICS else None
            unsupported = error == NO_SOURCE and request['provider'] not in ('google', 'bing')
            if error and not unsupported:
                # 認証・利用制限・接続不明のときは従来どおり停止する。
                if diagnostic:
                    state['failure_diagnostic'] = diagnostic
                finish(state, str(error)[:200])
            else:
                # 回答が完了しているが出典が無い質問は未確認の行として保持し、
                # 次の予定質問を試す。同じ媒体で連続して失敗したときは早めに終了する。
                previous = state['records'][-1] if state['records'] else {}
                record = {'error': NO_SOURCE} if unsupported else {key: value for key, value in result.items() if key != 'diagnostic'}
                if unsupported and diagnostic:
                    record['diagnostic'] = diagnostic
                state['records'].append({**record, 'captured_at': now})
                state['claim'] = None
                if unsupported and previous.get('error') == NO_SOURCE:
                    finish(state, NO_SOURCE + '（2問連続）')
                elif len(state['records']) == len(request['texts']):
                    if any(row.get('error') for row in state['records']):
                        finish(state, '一部の質問はWeb検索表示または引用元URLが未確認です')
                    else:
                        state.update(status='ok', detail='仕事用Chromeで検索結果を取得しました')
            write(state_path, state)
            return {'ok': True}
    return {'error': '観測操作が不正です'}


def run_request(root, provider, texts, deadline_seconds, checkpoint):
    """ブラウザの部分成功を保存し、未接続時は長時間止まらずに既存補完へ渡す。"""
    if not texts:
        return {'status': 'ok', 'records': [], 'detail': '観測対象なし'}
    job_dir = root / 'jobs' / uuid4().hex
    job_dir.mkdir(mode=0o700, parents=True)
    started = time()
    expires = started + deadline_seconds
    state_path = job_dir / 'state.json'
    state = {'status': 'pending', 'records': [], 'claim': None, 'detail': '仕事用Chromeの接続待ち'}
    write(job_dir / 'request.json', {'provider': provider, 'texts': texts, 'expires': expires})
    write(state_path, state)
    received = 0
    try:
        while time() < expires:
            state = read(state_path, state)
            if len(state['records']) > received:
                received = len(state['records'])
                checkpoint(state['records'])
            if state['status'] != 'pending':
                break
            now = time()
            if state.get('claim') and now >= state['claim']['expires']:
                finish(state, '仕事用Chromeの途中処理が中断されました')
                break
            heartbeat = read(root / 'heartbeat.json', {})
            if not state.get('claim') and now - started > 45 and now - heartbeat.get('at', 0) > 45:
                # 他の要求が実行中なら順番を待つ。処理期限の切れた要求は接続中と見なさない。
                claims = [(read(other / 'state.json', {}).get('claim') or {}) for other in (root / 'jobs').iterdir()]
                if not any(claim.get('expires', 0) > now for claim in claims):
                    finish(state, '指定の仕事用Chromeから接続を確認できません。Chromeと検索観測の拡張機能をご確認ください')
                    break
            sleep(1)
    finally:
        # ロック下で要求を取り消し、期限切れのジョブに後から送信させない。
        with locked(root):
            # 制限時刻と同時に届いた確定済みの行も回収する。
            latest = read(state_path, state)
            (job_dir / 'request.json').unlink(missing_ok=True)
            state_path.unlink(missing_ok=True)
            job_dir.rmdir()
    if len(latest['records']) > received:
        checkpoint(latest['records'])
    if latest['status'] == 'pending':
        finish(latest, state['detail'] if state['status'] == 'partial' else '仕事用Chromeの検索期限を超過しました')
    diagnostics = failure_diagnostics(latest)
    if diagnostics:
        latest['detail'] += '（段階別確認: ' + diagnostics + '）'
    return latest


def native_main(root, origin, inp, out):
    config = read(root / 'config.json', {})
    if origin != config.get('extension_origin'):
        return 1
    # Chrome Native Messagingはホストネイティブの4バイト長＋UTF-8 JSON。
    header = inp.read(4)
    if len(header) != 4:
        return 1
    size = struct.unpack('=I', header)[0]
    if size > 1024 * 1024:
        return 1
    data = inp.read(size)
    if len(data) != size:
        return 1
    try:
        response = handle(root, json.loads(data))
    except (OSError, ValueError, KeyError, TypeError):
        response = {'error': 'ローカル検索連携を確認できません'}
    payload = json.dumps(response, ensure_ascii=False).encode('utf-8')
    out.write(struct.pack('=I', len(payload)) + payload)
    out.flush()
    return 0


if __name__ == '__main__':
    raise SystemExit(native_main(Path(sys.argv[1]), sys.argv[2], sys.stdin.buffer, sys.stdout.buffer))
