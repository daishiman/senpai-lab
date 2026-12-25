#!/usr/bin/env python3
"""仕事用ChromeとのNative Messaging。Chrome拡張が取得した公開検索だけを受け渡す。"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import struct
import sys
from time import time, sleep
from uuid import uuid4

HOST = 'com.senpai.search_observations'
PROVIDERS = {'google-incognito', 'google-incognito-tokyo', 'google-ai-mode', 'chatgpt-web', 'gemini-web', 'claude-web', 'grok-web', 'bing'}
JOB_ID = re.compile(r'[a-f0-9]{32}')
BUILD = re.compile(r'[0-9.]{1,20}-[a-f0-9]{12}')
ROW_LEASE = 190
RELOAD_RETRY = 3600
# 1問も回答本文が見つからないまま続いたら、残りの質問を送らずに止める。
UNANSWERED_LIMIT = 2
# 拡張機能の自動再読み込みを待つ秒数。
BUILD_WAIT = 300
EXTENSION_SOURCE = Path(__file__).resolve().parent / 'chrome-observation-extension'
# 仕事用Chromeが閉じているなどで、検索を1件も始められなかった理由。
UNREACHABLE = '指定の仕事用Chromeから接続を確認できません。Chromeと検索観測の拡張機能をご確認ください'
STALE_EXTENSION = '仕事用Chromeの検索観測は更新前の版で動作中です。chrome://extensions で一度だけ再読み込みしてください'
# 拡張機能（worker.js）の TOKYO_UNCONFIRMED と同じ文言にする。
LOCATION_UNCONFIRMED = 'Google検索フッターの東京・デバイス位置情報を確認できません'
# 拡張機能（worker.js）の UNCONFIRMED と同じ文言にする。
RESULTS_UNCONFIRMED = '検索画面・回答を確認できません'
ANSWER_UNCONFIRMED = '検索結果の回答完了または出典URLを確認できません'
NO_SOURCE = "回答は確認しましたがWeb検索表示または引用元URLを確認できません"
DIAGNOSTICS = {
    'tab-open-unconfirmed': '検索タブ作成未確認',
    'input-unconfirmed': '質問入力未確認',
    'send-unconfirmed': '質問送信未確認',
    'session-unconfirmed': 'ログイン状態の表示未確認',
    'ai-mode-navigation-unconfirmed': 'AIモードへの遷移未確認',
    'search-results-unconfirmed': '検索結果の表示・安定確認未達',
    'search-results-hidden': '検索結果が画面に表示されない',
    'location-unconfirmed': '東京の位置表示未確認',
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


def extension_files(key, source=EXTENSION_SOURCE):
    """導入するファイル一式。版の識別子は中身から作り、番号の上げ忘れでも更新を検出する。"""
    worker = (source / 'worker.js').read_text(encoding='utf-8')
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256((worker + json.dumps(manifest, sort_keys=True)).encode()).hexdigest()[:12]
    return worker, {**manifest, 'version_name': f'{manifest["version"]}-{digest}', 'key': key}


def write_extension(folder, worker, manifest):
    # 版の識別子を持つmanifestを最後に置き、途中の状態を新しい版と見なさない。
    temporary = folder / f'.worker.js.{uuid4().hex}'
    try:
        temporary.write_text(worker, encoding='utf-8')
        temporary.replace(folder / 'worker.js')
    finally:
        temporary.unlink(missing_ok=True)
    write(folder / 'manifest.json', manifest)


def sync_extension(root, source=EXTENSION_SOURCE):
    """導入済みの拡張機能を現在のソースへそろえる。権限が変わる更新は本人の導入操作に残す。"""
    folder = root / 'extension'
    installed = read(folder / 'manifest.json', {})
    if not installed.get('key'):
        return False
    worker, manifest = extension_files(installed['key'], source)
    if installed == manifest or any(installed.get(name) != manifest.get(name) for name in ('permissions', 'host_permissions')):
        return False
    write_extension(folder, worker, manifest)
    return True


def host_command(root):
    """ホストの起動文。ログインシェルのPATHやPlaywrightに依存せず、このフォルダのプログラムだけを起動する。"""
    command = ' '.join(shlex.quote(str(part)) for part in (sys.executable, Path(__file__).resolve(), root))
    return f'#!/bin/sh\nexec {command} "$@"\n'


def write_host(root):
    temporary = root / f'.native-host.{uuid4().hex}'
    try:
        temporary.write_text(host_command(root), encoding='utf-8')
        temporary.chmod(0o700)
        temporary.replace(root / 'native-host')
    finally:
        temporary.unlink(missing_ok=True)


def sync_host(root):
    """導入済みのホスト側プログラムを、検索を動かすフォルダのものへそろえる。拡張機能と版を分けない。"""
    host = root / 'native-host'
    if not host.is_file() or host.read_text(encoding='utf-8') == host_command(root):
        return False
    write_host(root)
    return True


def required_build(root):
    """この作業フォルダの検索条件で動く拡張機能の版。未導入なら照合しない。"""
    key = read(root / 'extension/manifest.json', {}).get('key')
    return extension_files(key)[1]['version_name'] if key else None


def stale_extension(root, heartbeat):
    """接続中の拡張機能が、導入済みの版と違うか。"""
    expected = read(root / 'extension/manifest.json', {}).get('version_name')
    return bool(expected and heartbeat.get('at') and heartbeat.get('build') != expected)


def reload_requested(root, build, now):
    """再読み込みに対応した版だけに、同じ更新について1時間に1回まで指示する。"""
    expected = read(root / 'extension/manifest.json', {}).get('version_name')
    if not build or not expected or build == expected:
        return False
    requested = read(root / 'reload.json', {})
    if requested.get('build') == expected and now - requested.get('at', 0) < RELOAD_RETRY:
        return False
    write(root / 'reload.json', {'build': expected, 'at': now})
    return True


def active_claims(root):
    return [read(job / 'state.json', {}).get('claim') or {} for job in (root / 'jobs').iterdir()]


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
            build = message.get('build')
            build = build if isinstance(build, str) and BUILD.fullmatch(build) else None
            write(root / 'heartbeat.json', {'at': now, 'build': build})
            if not any(claim.get('expires', 0) > now for claim in active_claims(root)) and reload_requested(root, build, now):
                return {'reload': True}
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
                if not state.get('claim') and request.get('build') and request['build'] != build:
                    # 版の違う拡張機能には渡さない。別の作業フォルダの条件で検索した結果を混ぜないため。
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
            # 1問が45秒を超えても、回答が届いたことを接続の証拠にする。次の受け取りの前に接続切れと誤らない。
            write(root / 'heartbeat.json', {**read(root / 'heartbeat.json', {}), 'at': now})
            result = message.get('result')
            if not isinstance(result, dict):
                return {'error': '観測結果の形式が不正です'}
            error = result.get('error')
            diagnostic = result.get('diagnostic')
            diagnostic = diagnostic if isinstance(diagnostic, str) and diagnostic in DIAGNOSTICS else None
            # 回答・検索結果の確認に限った欠測は、その質問だけを未確認として順序を保つ。
            # 媒体の条件と違うログイン状態、ログインや本人確認の要求、接続を照合できない場合は停止する。
            unsupported = error == NO_SOURCE and request['provider'] not in ('google-incognito', 'google-incognito-tokyo', 'bing')
            answer_unconfirmed = (error == ANSWER_UNCONFIRMED
                                  and diagnostic in DIAGNOSTICS and diagnostic.startswith(('answer-', 'search-', 'citation-')))
            # 位置の更新中に出た本人確認も同じ診断名になるため、文言まで一致したときだけ次の語へ進む。
            # 位置の表示は1語だけの一時的な失敗があり得る。続けて2語なら残りを検索せずに止める。
            location_unconfirmed = (error == LOCATION_UNCONFIRMED and diagnostic == 'location-unconfirmed' and request['provider'] == 'google-incognito-tokyo'
                                    and not (state['records'] and state['records'][-1].get('error')))
            # Bingの結果の表示も同じ扱いにする。本人確認やログインの案内は文言が違うため、ここには入らない。
            results_unconfirmed = (error == RESULTS_UNCONFIRMED and diagnostic in ('search-results-unconfirmed', 'search-results-hidden') and request['provider'] == 'bing'
                                   and not (state['records'] and state['records'][-1].get('error')))
            if error and not (unsupported or answer_unconfirmed or location_unconfirmed or results_unconfirmed):
                if diagnostic:
                    state['failure_diagnostic'] = diagnostic
                finish(state, str(error)[:200])
            else:
                record = {'error': error} if error else {key: value for key, value in result.items() if key != 'diagnostic'}
                if error and diagnostic:
                    record['diagnostic'] = diagnostic
                state['records'].append({**record, 'captured_at': now})
                state['claim'] = None
                if len(state['records']) == len(request['texts']):
                    if any(row.get('error') for row in state['records']):
                        finish(state, '一部の検索語は東京のデバイス位置情報が未確認です' if request['provider'] == 'google-incognito-tokyo'
                               else '一部の検索語は検索表示が未確認です' if request['provider'] == 'bing'
                               else '一部の質問は回答完了・Web検索表示または引用元URLが未確認です')
                    else:
                        state.update(status='ok', detail='仕事用Chromeで検索結果を取得しました')
                elif (len(state['records']) >= UNANSWERED_LIMIT
                      and all(row.get('error') == ANSWER_UNCONFIRMED and row.get('diagnostic') == 'answer-unconfirmed' for row in state['records'])):
                    finish(state, '回答本文を確認できない状態が続いたため、残りの質問は送りませんでした')
            write(state_path, state)
            return {'ok': True}
    return {'error': '観測操作が不正です'}


def run_request(root, provider, texts, deadline_seconds, checkpoint):
    """ブラウザの部分成功を保存し、未接続時は長時間止まらずに未取得として返す。"""
    if not texts:
        return {'status': 'ok', 'records': [], 'detail': '観測対象なし'}
    sync_extension(root)
    sync_host(root)
    required = required_build(root)
    job_dir = root / 'jobs' / uuid4().hex
    job_dir.mkdir(mode=0o700, parents=True)
    started = time()
    expires = started + deadline_seconds
    state_path = job_dir / 'state.json'
    state = {'status': 'pending', 'records': [], 'claim': None, 'detail': '仕事用Chromeの接続待ち'}
    write(job_dir / 'request.json', {'provider': provider, 'texts': texts, 'expires': expires, 'build': required})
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
            if not state.get('claim') and now - started > 45 and now - heartbeat.get('at', 0) > 45 and now >= heartbeat.get('busy_until', 0):
                # 他の要求が実行中なら順番を待つ。処理期限の切れた要求は接続中と見なさない。
                if not any(claim.get('expires', 0) > now for claim in active_claims(root)):
                    finish(state, UNREACHABLE)
                    break
            if (required and not state.get('claim') and heartbeat.get('build') != required and now - started > BUILD_WAIT
                    and not state['records'] and not any(claim.get('expires', 0) > now for claim in active_claims(root))):
                finish(state, '検索条件に合う版の拡張機能が動いていないため、検索しませんでした')
                break
            sleep(1)
    finally:
        # ロック下で要求を取り消し、期限切れのジョブに後から送信させない。
        with locked(root):
            # 制限時刻と同時に届いた確定済みの行も回収する。
            latest = read(state_path, state)
            # 打ち切った質問を拡張機能がまだ実行している間は、次の要求を接続切れと判定しない。次の受け取りで消える。
            if (latest.get('claim') or {}).get('expires', 0) > time():
                write(root / 'heartbeat.json', {**read(root / 'heartbeat.json', {}), 'busy_until': latest['claim']['expires']})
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
    if latest['status'] != 'ok' and stale_extension(root, read(root / 'heartbeat.json', {})):
        latest['detail'] += '（' + STALE_EXTENSION + '）'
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
