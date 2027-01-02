#!/usr/bin/env python3
# /// script
# name: ai_launch
# purpose: AIの担当（Claude Code・Codex・Grok）を起動する直前の共通判定。通常の利用枠、APIキーへの切替の禁止、読み書きの境界を1か所で決める
# inputs:
#   - env: 呼出元の環境変数（許可した名前だけを担当へ渡す。値は記録しない）
#   - process: Codex のときだけ codex login status と codex app-server の利用枠の応答
# outputs:
#   - return: 起動の判定（担当・可否・理由・確認方法・確認時刻・外した鍵らしい変数名）、Codex の共通の起動引数、境界の問題の一覧
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: true（Codex の利用枠を確かめるときだけ、Codex の公式アプリ経由で問い合わせる）
# write-scope: なし（判定の記録は呼出元が非公開の場所に書く）
# ///
"""AIの担当を起動する直前の共通判定。

呼出元（tools/monitoring/ai_review.py と scripts/cross_review.py）は、担当を起動する前に必ず gate() を通す。
Codex は ChatGPT のサブスクの利用枠を応答で確かめ、余裕があるときだけ起動する。
Claude Code と Grok には利用枠を確かめる方法がない。判定には「確認方法なし（利用者の判断待ち）」と明記して残す。
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
from threading import Thread
from time import monotonic

AGENTS = ('claude', 'codex', 'grok')
# ChatGPTログインを使う。APIキーや独自接続先による自動実行を防ぐため、この名前以外は担当へ渡さない。
ENV_ALLOWED = frozenset({'HOME', 'PATH', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR', 'SHELL', 'TERM'})
# 外した変数のうち、鍵・接続先の切替に使われうる名前だけを記録する（値は記録しない）。
KEY_LIKE = re.compile(r'API_?KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|PROXY|BASE_URL', re.IGNORECASE)
# 利用枠の使用率がこの値以上なら止める（週次・5時間の両方の窓に適用する）。
USAGE_LIMIT = 80
UNCHECKED = '残量の確認方法なし（利用者の判断待ち）'
# 担当に読ませない利用者の秘密の場所。呼出元はここに作業ツリーと他担当のコピーを足す。
DENY_READ = ('Read(~/.ssh/**)', 'Read(~/.senpai-lab/**)', 'Read(~/.codex/**)', 'Read(~/.grok/**)',
             'Read(~/.config/**)', 'Read(~/.aws/**)', 'Read(~/.claude/**)', 'Read(~/.cursor/**)')
SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')


def subscription_env(environ=None, tmpdir=None):
    """担当へ渡す環境変数。許可した名前だけを残し、一時フォルダーは指定があれば差し替える。"""
    source = os.environ if environ is None else environ
    env = {key: value for key, value in source.items() if key in ENV_ALLOWED}
    if tmpdir is not None:
        env['TMPDIR'] = str(tmpdir)
    return env


def removed_env(environ=None):
    """外した変数のうち、鍵らしい名前の一覧。APIキーへの切替を防いだ記録に使う。"""
    source = os.environ if environ is None else environ
    return sorted(name for name in source if name not in ENV_ALLOWED and KEY_LIKE.search(name))


def allowance_decision(usage):
    """Codex の利用枠の応答から、通常の利用枠で動かせるかを決める。"""
    if not isinstance(usage, dict) or usage.get('ordinaryUsageAllowed') is not True:
        return False, '通常のサブスク利用枠が利用できないためAIを停止'
    limits = usage.get('rateLimitsByLimitId') or {}
    if not isinstance(limits, dict):
        return False, 'サブスク利用枠の応答形式を確認できないためAIを停止'
    limit = limits.get('codex') or usage.get('rateLimits') or {}
    if not isinstance(limit, dict):
        return False, 'サブスク利用枠の応答形式を確認できないためAIを停止'
    if limit.get('spendControlReached') is True or limit.get('rateLimitReachedType') is not None:
        return False, '利用上限に達しているためAIを停止'
    windows = [window for window in (limit.get('primary'), limit.get('secondary')) if window]
    if not windows or any(not isinstance(window, dict) or type(window.get('usedPercent')) not in (float, int)
                          or not 0 <= window['usedPercent'] < USAGE_LIMIT for window in windows):
        return False, '利用枠に十分な余裕がないためAIを停止'
    return True, 'サブスク利用余裕を確認'


def codex_allowance(decide=None, env=None):
    """Codex の ChatGPT ログインと利用枠を確かめる。応答の判定は decide（既定は allowance_decision）。"""
    decide = decide or allowance_decision
    env = subscription_env() if env is None else env
    if not shutil.which('codex'):
        return False, 'Codex CLIが見つかりません'
    try:
        login = subprocess.run(['codex', 'login', 'status'], env=env, capture_output=True, text=True, timeout=12)
        if login.returncode or 'Logged in using ChatGPT' not in login.stdout + login.stderr:
            return False, 'ChatGPTログインではありません'
        proc = subprocess.Popen(['codex', 'app-server', '--listen', 'stdio://', '-c', 'model_provider="openai"'],
                                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except (OSError, subprocess.SubprocessError):
        return False, 'サブスク利用状況を確認できません'
    messages = queue.Queue()

    def reader():
        for line in proc.stdout:
            messages.put(line)
        messages.put(None)

    Thread(target=reader, daemon=True).start()

    def exchange(message):
        proc.stdin.write(json.dumps(message) + '\n')
        proc.stdin.flush()

    def result(identifier):
        deadline = monotonic() + 15
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise queue.Empty
            line = messages.get(timeout=remaining)
            if line is None:
                raise ValueError('利用状況の応答なし')
            message = json.loads(line)
            if message.get('id') == identifier:
                return message['result']

    try:
        exchange({'id': 1, 'method': 'initialize', 'params': {'clientInfo': {
            'name': 'senpai-lab-monitor', 'title': 'senpai-lab monitor', 'version': '1.0.0'}}})
        result(1)
        exchange({'method': 'initialized'})
        exchange({'id': 2, 'method': 'account/rateLimits/read', 'params': {'excludeResetCreditDetails': True}})
        return decide(result(2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, queue.Empty):
        return False, '利用枠を確認できないためAIを停止'
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def gate(agent, *, codex=None, environ=None):
    """起動直前の共通判定。ok が True のときだけ起動してよい。

    codex は Codex の利用枠を確かめる関数（(可否, 理由) を返す）。確認中の例外は止める側に倒す。
    Claude Code と Grok は確かめる方法がないので、確認方法なしと明記し、利用者の判断待ちの印を付ける。
    """
    record = {'agent': agent, 'ok': False, 'reason': '', 'method': 'none',
              'checked_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'removed_env': removed_env(environ)}
    if agent == 'codex':
        record['method'] = 'codex-app-server'
        try:
            permitted, reason = (codex or codex_allowance)()
        except Exception as error:  # 確認できないときは起動しない
            permitted, reason = False, f'利用枠を確認できないためAIを停止（{type(error).__name__}）'
        record.update(ok=permitted is True, reason=str(reason))
    elif agent in AGENTS:
        record.update(ok=True, reason=UNCHECKED, pending_user=True)
    else:
        record['reason'] = f'未知の担当のため起動しません: {agent}'
    return record


def linked_dirs(root):
    """非公開の記録と資料がリンクのとき、その実体の場所。作業ツリーの外にあるので、ツリーを禁じるだけでは守れない。"""
    root = Path(root)
    found = [(root / name).resolve() for name in ('knowledge/local', 'docs')]
    return [path for path in found if not path.is_relative_to(root.resolve())]


def read_denies(root, others=()):
    """読ませない場所。利用者の秘密、作業ツリー（実データを含む）とリンク先の実体、他担当のコピー。"""
    root = Path(root)
    return [*DENY_READ, f'Read(/{root}/knowledge/local/**)', f'Read(/{root}/**)',
            *(f'Read(/{Path(path)}/**)' for path in (*linked_dirs(root), *others))]


def edit_denies(paths):
    """書かせない場所。利用者の秘密の場所と、呼出元が挙げた場所。Edit 規則は Write を含むファイル編集の全道具に効く。"""
    return [*(rule.replace('Read(', 'Edit(', 1) for rule in DENY_READ), *(f'Edit(/{Path(path)}/**)' for path in paths)]


def codex_args(write, *, effort, writable=()):
    """Codex の共通の起動引数。通信とAI側のウェブ検索を切り、一時領域（$TMPDIR と /tmp）は書き込み先から外す。

    改善のときだけ writable に挙げた非公開の一時フォルダーを書き込み先に足す（テストの一時ファイル用）。
    """
    args = ['codex', 'exec', '--ignore-user-config', '--sandbox', 'workspace-write' if write else 'read-only', '--ephemeral',
            '-c', 'model_provider="openai"', '-c', 'approval_policy="never"', '-c', f'model_reasoning_effort="{effort}"', '-c', 'web_search="disabled"',
            '-c', 'sandbox_workspace_write.network_access=false',
            '-c', 'sandbox_workspace_write.exclude_tmpdir_env_var=true',
            '-c', 'sandbox_workspace_write.exclude_slash_tmp=true']
    if write and writable:
        args += ['-c', 'sandbox_workspace_write.writable_roots=' + json.dumps([str(path) for path in writable])]
    return args


def codex_files(output, schema=None):
    """Codex に渡す結果の保存先と出力形式の引数。親フォルダーは実体のパスにして渡す。

    Codex は保存先の途中にシンボリックリンクがあると「Not a directory」で起動直後に終了する。
    定期処理の knowledge/local はリンクなので、呼出元のパスをそのまま渡さない。
    ファイル自体がリンクのときは解決せず、Codex の拒否に任せる。
    """
    def real(path):
        path = Path(path)
        return str(path.parent.resolve() / path.name)
    return [*(['--output-schema', real(schema)] if schema is not None else []), '-o', real(output)]


def os_sandbox():
    """Codex の書き込みの閉じ込めに使う OS の隔離があるか。確かめられるのは macOS の sandbox-exec だけ。"""
    return sys.platform == 'darwin' and SANDBOX_EXEC.is_file()


def boundary_problems(agent, ws, *, root, space, env):
    """起動してよい境界か。問題の文の一覧を返す（空なら起動してよい）。

    作業コピーは隔離領域の中の実体で、作業ツリーと重ならない。環境変数は許可した名前だけで、
    一時フォルダーも隔離領域の中にある。Codex は OS の隔離を確かめられないときは止める。
    """
    problems = []
    ws, root, space = Path(ws), Path(root).resolve(), Path(space).resolve()
    if ws.is_symlink() or not ws.is_dir():
        problems.append(f'作業コピーがありません: {ws}')
    else:
        real = ws.resolve()
        if not real.is_relative_to(space):
            problems.append('作業コピーが隔離領域の外にあります')
        if real.is_relative_to(root) or root.is_relative_to(real):
            problems.append('作業コピーが作業ツリーと重なっています')
    extra = sorted(set(env) - ENV_ALLOWED)
    if extra:
        problems.append('許可していない環境変数を渡そうとしています: ' + '、'.join(extra))
    tmp = Path(env.get('TMPDIR') or '')
    if not env.get('TMPDIR') or tmp.is_symlink() or not tmp.is_dir() or not tmp.resolve().is_relative_to(space):
        problems.append('一時フォルダーが隔離領域の中にありません')
    if agent == 'codex' and not os_sandbox():
        problems.append('CodexのOS隔離（sandbox-exec）を確認できません')
    return problems
