"""日次判断の独立セッション。認証は通常枠の既存ランナーに任せ、プロンプトは引数に置かない。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys
import time
import uuid


def in_tmux(folder, prompt, schema, config, *, provider):
    """1呼び出し1サーバー。前回の結果・利用者のtmux環境や別の担当の会話を引き継がない。"""
    from ai_review import subscription_env, AIReviewUnavailable, AIReviewExecutionError
    if provider not in ('claude', 'codex'):
        raise ValueError('独立評価の担当が不明です')
    session = f'seo-{provider}-{uuid.uuid4().hex[:12]}'
    tmux = ['tmux', '-L', session, '-f', '/dev/null']
    folder = Path(folder).resolve()
    with TemporaryDirectory(prefix='daily-judgment-') as temp:
        work = Path(temp)
        source = work / 'input.json'
        source.write_text(json.dumps([str(folder), prompt, schema, config, provider], ensure_ascii=False))
        receipt = work / 'complete.json'
        env = subscription_env()
        try:
            command = [*tmux, 'new-session', '-d', '-s', session, '-c', str(work),
                       sys.executable, '-B', str(Path(__file__).resolve()), str(source), session]
            subprocess.run(command, check=True, capture_output=True, env=env, timeout=45)
            for _ in range(340):
                if receipt.exists():
                    result = json.loads(receipt.read_text())
                    if result.get('session') != session or result.get('provider') != provider or not isinstance(result.get('answer'), dict):
                        raise ValueError('独立セッションの担当または回答が一致しません')
                    return result['answer']
                if (work / 'failure.json').exists():
                    reason = json.loads((work / 'failure.json').read_text())['kind']
                    if reason == AIReviewUnavailable.__name__:
                        raise AIReviewUnavailable(f'{provider}の通常枠の確認待ちです')
                    raise AIReviewExecutionError(f'{provider}の独立評価待ち（{reason}）')
                time.sleep(1)
            raise AIReviewExecutionError(f'{provider}の独立評価の時間上限です')
        finally:
            # 評価終了と同時に専用サーバーも閉じる。失敗・時間超過時だけ回収する。
            if not receipt.exists() and not (work / 'failure.json').exists():
                with suppress(OSError, subprocess.SubprocessError):
                    subprocess.run([*tmux, 'kill-server'], capture_output=True, env=env, timeout=30)


def pair(folder, prompt, schema, config):
    """両者が同じ材料に独立して答えた時だけ、既存の引用検証に渡す。"""
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = {provider: pool.submit(in_tmux, folder / provider, prompt, schema, config, provider=provider)
                 for provider in ('claude', 'codex')}
        return {provider: task.result() for provider, task in tasks.items()}


def worker(source, session):
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / part) for part in ('tools/monitoring', 'tools/growth', 'plugins/senpai-lab-growth/scripts')]
    from search_cycle import daily_ai_json, AIReviewUnavailable, AIReviewExecutionError
    folder, prompt, schema, config, provider = json.loads(source.read_text())
    if os.environ.get('TMUX') is None or not session.startswith(f'seo-{provider}-'):
        raise RuntimeError('担当のtmuxセッションが必要です')
    record = {'provider': provider, 'session': session, 'pid': os.getpid()}
    try:
        answer = daily_ai_json(Path(folder), prompt, schema, config, provider=provider)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, AIReviewUnavailable, AIReviewExecutionError) as error:
        source.with_name('failure.json').write_text(json.dumps({'kind': type(error).__name__}))
        raise
    (Path(folder) / 'session.json').write_text(json.dumps(record))
    saved = source.with_name('result.tmp')
    saved.write_text(json.dumps({**record, 'answer': answer}))
    saved.replace(source.with_name('complete.json'))


if __name__ == '__main__':
    worker(Path(sys.argv[1]), sys.argv[2])
