"""公式CLIのウェブ検索で地域の質問を確認する。画面の回答とは別の参考値。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from knowledge import HISTORY
import free_rank
import regional_discovery
from ai_review import launcher as ai_launch
from aio_quality import BRAND, official_hosts, urls_in, without_urls
from monitor_common import JST, atomic_write, write_json

PROVIDERS = {'codex-cli': 'Codex（ウェブ検索）', 'claude-cli': 'Claude Code（ウェブ検索）'}
SUFFIX = '最新の情報をウェブで調べ、根拠にしたページのURLを本文に付けてください。'
HOSTS = official_hosts(free_rank.ORIGIN)
PAGE = re.compile(r'/(?:[a-z0-9-]+/)*[a-z0-9-]*')
REASONS = {
    'invalid': '保存した記録を確認できない',
    'pending': '次の実行で確認予定',
    'interrupted': '回答の取得が終わっていない',
    'blocked': '利用枠の確認で停止した',
    'timeout': '時間内に回答が届かなかった',
    'error': 'CLIの実行に失敗した',
    'empty': '回答が空だった',
    'no_search': 'ウェブ検索の結果を受け取れたことを確認できなかった',
    'incomplete': '回答が途中で終わった',
}
MAX_ATTEMPTS = 3
RUN_SECONDS = 15 * 60
QUESTION_SECONDS = 180


def questions(day):
    others = [place for place in regional_discovery.REGIONS if place != free_rank.FIRST]
    _, prompts = regional_discovery.comparison_catalog()
    return {row['id']: row['question'] + SUFFIX
            for area in (free_rank.FIRST, others[day.weekday()])
            for row in prompts if row['region'] == area and row['topic'] in free_rank.TOPICS}


def web_link(value):
    if isinstance(value, str) and not re.search(r'\s', value):
        try:
            parts = urlsplit(value)
            if (parts.scheme in ('http', 'https') and parts.hostname and parts.username is None
                    and (':' not in parts.netloc or parts.port)):
                return parts
        except ValueError:
            pass


def classify(answer, found):
    for link in urls_in(answer):
        if not (parts := web_link(link)) or parts.hostname not in HOSTS:
            continue
        path = parts.path or '/'
        result = {'outcome': 'cited', 'found': found}
        if PAGE.fullmatch(path):
            result['cited_path'] = path
        return result
    return {'outcome': 'named' if BRAND.search(without_urls(answer)) else 'absent', 'found': found}


def codex_search(log):
    """質問文や検索語の中のドメインは数えない。結果が見えないときは不明。"""
    searched = completed = False
    found = False
    for line in log.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get('type') == 'turn.failed':
            raise ValueError('回答の取得に失敗')
        if event.get('type') == 'turn.completed':
            completed = True
        item = event.get('item') or {}
        # ページの閲覧やページ内の検索も web_search で届く。検索だけを action で見分ける（2027-01-02に実測）。
        if (item.get('type') != 'web_search' or event.get('type') != 'item.completed'
                or (item.get('action') or {}).get('type') != 'search'):
            continue
        # 完了通知だけではなく、検索結果のドメインを1件以上確認する。
        rows = item.get('results')
        if item.get('status') not in (None, 'completed') or item.get('error') or not isinstance(rows, list):
            rows = []
        hosts = [row['domain'].lower() for row in rows if isinstance(row, dict)
                 and isinstance(row.get('domain'), str) and row['domain'].strip()]
        searched = searched or bool(hosts)
        if any(host in HOSTS for host in hosts):
            found = True
        elif not hosts or len(hosts) != len(rows):
            # 一覧の一部でも読めなければ、自社が見つかった場合を除いて不明にする。
            found = found or None
    return completed and searched, found if searched else None


def claude_answer(log):
    """(最後の記録, 検索結果の一覧を受け取れたか)。検索を頼んだ回数だけでは、失敗した検索と区別できない。"""
    final, searched = {}, False
    for line in log.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get('type') == 'result':
            final = event
        output = event.get('tool_use_result')
        if event.get('type') == 'user' and isinstance(output, dict) and isinstance(output.get('results'), list):
            searched = searched or any(isinstance(link, dict) and web_link(link.get('url'))
                                       for row in output['results'] if isinstance(row, dict)
                                       for link in (row['content'] if isinstance(row.get('content'), list) else []))
    return final, searched


def ask(agent, question, timeout, execute):
    with TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        output = work / 'answer.txt'
        if agent == 'codex':
            command = ['codex', 'exec', '--ignore-user-config', '--sandbox', 'read-only', '--ephemeral',
                       '--skip-git-repo-check', '--json', '-c', 'model_provider="openai"', '-c', 'approval_policy="never"',
                       '-c', 'model_reasoning_effort="low"', '-c', 'web_search="live"', '--disable', 'shell_tool',
                       '-o', str(output), '-']
        else:
            # 毎日20問を通常の利用枠に収めるため、軽いモデルで確かめる。
            command = ['claude', '-p', '--model', 'sonnet', '--output-format', 'stream-json', '--verbose', '--no-session-persistence',
                       '--setting-sources', 'project', '--strict-mcp-config', '--disable-slash-commands', '--tools', 'WebSearch',
                       '--allowedTools', 'WebSearch']
        proc = execute(command, cwd=work, env=ai_launch.subscription_env(tmpdir=work), input=question,
                       text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        if proc.returncode:
            return {'reason': 'error'}
        if agent == 'codex':
            answer = output.read_text(encoding='utf-8') if output.is_file() else ''
            searched, found = codex_search(proc.stdout)
        else:
            # 自社のドメインに絞った検索も混ざるため、検索結果に載ったかは判定しない。
            (data, searched), found = claude_answer(proc.stdout), None
            if data.get('is_error') is not False or data.get('subtype') != 'success':
                return {'reason': 'error'}
            answer = data.get('result')
        if not isinstance(answer, str) or not answer.strip():
            return {'reason': 'empty'}
        if agent == 'claude' and data.get('stop_reason') != 'end_turn':
            return {'reason': 'incomplete'}
        # 検索した証拠がない回答は、引用・掲載なしのどちらにも数えない。
        if not searched:
            return {'reason': 'no_search'}
        return classify(answer, found)


def load_state(path, today=None):
    """壊れた組は原本に残し、再送と集計から外す。"""
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
        day = date.fromisoformat(state['day'])
        updated = datetime.fromisoformat(state['updated_at'])
        if updated.tzinfo is None or not all(isinstance(state[key], dict) for key in ('attempts', 'results')):
            raise ValueError
        state['updated_at'] = updated.astimezone(JST).isoformat(timespec='seconds')
    except FileNotFoundError:
        return {'day': today, 'attempts': {}, 'results': {}}, {}
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return None, {}
    if today and state['day'] != today:
        state.update(day=today, attempts={})
    trials, results = state['attempts'], state['results']
    held = {}
    for key in trials.keys() | results.keys():
        trial = trials.get(key)
        reason = trial.get('reason') if isinstance(trial, dict) else None
        try:
            done = False
            if key in results:
                row = results[key]
                if (date.fromisoformat(row['checked_on']) > day or key != row['prompt_id'] + ':' + row['provider']
                        or row['provider'] not in PROVIDERS or row['outcome'] not in ('cited', 'named', 'absent')
                        or (row['found'] is not None and type(row['found']) is not bool)):
                    raise ValueError
                done = row['checked_on'] == state['day']
            if key in trials or done:
                count = trial['count']
                if type(count) is not int or not 0 <= count <= MAX_ATTEMPTS:
                    raise ValueError
                if (done and (not count or 'reason' in trial)) or (not done and reason not in REASONS):
                    raise ValueError
        except (KeyError, ValueError, TypeError):
            held[key] = reason if isinstance(reason, str) and reason in REASONS else 'invalid'
    return state, held


def unfinished(state, held):
    return {key: held[key] if key in held else trial['reason'] for key, trial in state['attempts'].items()
            if key in held or 'reason' in trial}


def collect(history, *, execute=None):
    folder = Path(history) / 'ai-citation'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    with (folder / 'run.lock').open('a') as lock:
        (folder / 'run.lock').chmod(0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return collect_locked(folder, execute or subprocess.run)


def collect_locked(folder, execute):
    deadline = monotonic() + RUN_SECONDS
    today = datetime.now(JST).date()
    day = today.isoformat()
    path = folder / 'latest.json'
    monthly = folder / f'{day[:7]}.jsonl'
    state, held = load_state(path, day)
    if state is None:
        raise ValueError('AI引用の記録を確認できません')
    attempts, results = state['attempts'], state['results']
    jobs = {provider: [] for provider in PROVIDERS}
    for identifier, question in questions(today).items():
        for provider in PROVIDERS:
            key = f'{identifier}:{provider}'
            trial = attempts.setdefault(key, {'count': 0, 'reason': 'pending'})
            if key not in held and 'reason' in trial and trial['count'] < MAX_ATTEMPTS:
                jobs[provider].append((key, question))

    writing = Lock()
    gates = {provider: Lock() for provider in PROVIDERS}
    stopped = set()

    def save():
        state['updated_at'] = datetime.now(JST).isoformat(timespec='seconds')
        write_json(path, state)

    def check(job):
        key, question = job
        identifier, provider = key.split(':')
        agent = provider.removesuffix('-cli')
        # 同じAIの利用枠確認を重ねない。停止後はこの回の残りも保留する。
        with gates[provider]:
            start = monotonic()
            # 利用枠の確認時間を残す。日付が変わったら翌日の質問は次回に回す。
            if provider not in stopped:
                if start >= deadline - 60 or datetime.now(JST).date() != today:
                    return False
                if ai_launch.gate(agent).get('ok') is not True:
                    stopped.add(provider)
                elif datetime.now(JST).date() != today:
                    return False
            blocked = provider in stopped
            with writing:
                trial = attempts[key]
                previous_reason = trial.get('reason')
                # 利用枠で止めた分は送っていないため、上限に数えず次の予備回で確かめる。
                # 起動後に中断しても、送った分は上限に含める。
                trial['count'] += not blocked
                trial['reason'] = 'blocked' if blocked else 'interrupted'
                save()
                if not blocked and datetime.now(JST).date() != today:
                    # 保存中に日付が変わった分は送っていない。前日の試行にも数えない。
                    trial.update(count=trial['count'] - 1, reason=previous_reason)
                    save()
                    return False

        if blocked:
            result = {'reason': 'blocked'}
        else:
            try:
                timeout = min(start + QUESTION_SECONDS, deadline) - monotonic()
                result = ask(agent, question, timeout, execute) if timeout > 0 else {'reason': 'timeout'}
            except subprocess.TimeoutExpired:
                result = {'reason': 'timeout'}
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError, RecursionError):
                result = {'reason': 'error'}
        with writing:
            record = {'prompt_id': identifier, 'provider': provider, 'checked_on': day, **result}
            if 'reason' in result:
                trial['reason'] = result['reason']
                # 残量を確かめられないAIは、回答や検索を得られなかった時点でその回の残りを送らない。
                if agent == 'claude':
                    stopped.add(provider)
            else:
                trial.pop('reason')
                results[key] = record
            save()
            previous = monthly.read_text(encoding='utf-8') if monthly.exists() else ''
            event = {**record, 'attempt': trial['count'], 'at': state['updated_at']}
            atomic_write(monthly, previous + json.dumps(event, ensure_ascii=False) + '\n')
        # 同じ未取得理由で回数だけ増えたときは、管理画面に送り直さない。
        return 'reason' not in result or result['reason'] != previous_reason

    # 予備回でも、まだ一度も送っていない質問を先に進める。
    for queue in jobs.values():
        queue.sort(key=lambda job: attempts[job[0]]['count'])
    with ThreadPoolExecutor(max_workers=3) as pool:
        # Claudeは停止の判断を保存してから次の質問へ進む。
        claude = pool.submit(lambda: [check(job) for job in jobs['claude-cli']])
        changes = list(pool.map(check, jobs['codex-cli']))
        changes.extend(claude.result())
    remaining = len(unfinished(state, held))
    if remaining:
        print(f'AI引用（CLI参考値）は{remaining}件が未取得です。', flush=True)
    return any(changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run', action='store_true')
    mode.add_argument('--status', action='store_true')
    args = parser.parse_args()
    if args.run:
        collect(HISTORY)
    state, held = load_state(HISTORY / 'ai-citation/latest.json')
    if state is None:
        print('AI引用の記録を確認できません。')
        return
    total, remaining = len(state['attempts']), len(unfinished(state, held))
    print(f'予定{total}件、取得{total - remaining}件、未取得{remaining}件。')


if __name__ == '__main__':
    main()
