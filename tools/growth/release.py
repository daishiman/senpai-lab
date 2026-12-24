"""検証済みの自動更新だけを既存CI/CDに渡す。"""

import json
from contextlib import contextmanager, nullcontext
import re
import subprocess

from knowledge import ROOT, HISTORY, save
import owner_interview
from operating_schedule import cycle_key

# 既に検収して送信した旧運用のPRは、その時点の承認条件で復旧する。
OWNER_INTERVIEW_SINCE = '2026-12-21'


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=45).rstrip('\n')


PUBLIC_FILES = ('site/src/data/weekly-readings.json', 'site/src/data/seo-overrides.json')


def settle_pending(history, now):
    """最新の保留について、未公開の更新が残っていない証拠を追記する。元の保留記録は変えない。"""
    files = sorted((history / 'releases').glob('*.json'))
    record = owner_interview.read(files[-1]) if files else None
    if not isinstance(record, dict) or record.get('status') != 'pending' or record.get('resolution'):
        return False
    # 保留した作業場所そのものを確かめる。記録のない旧形式は、現在の作業場所で確かめる。
    checkout = record.get('checkout') or str(ROOT)
    try:
        base = subprocess.check_output(['git', 'rev-parse', '--verify', 'origin/main'], cwd=checkout, text=True, timeout=15, stderr=subprocess.DEVNULL).strip()
        same = subprocess.run(['git', 'diff', '--quiet', base, '--', *PUBLIC_FILES], cwd=checkout, timeout=15, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    if not same:
        return False
    save(files[-1], {**record, 'resolution': {'status': 'no_unpublished_changes', 'checked_at': now.isoformat(), 'base': base}})
    return True


def clean_start():
    try:
        return command('git', 'branch', '--show-current') == 'main' and not command('git', 'status', '--porcelain')
    except (OSError, subprocess.SubprocessError):
        return False


def daily_release_path(history, day, slot=None):
    return history / 'releases' / f'{cycle_key(day, slot)}-daily.json'


def release_authorizations(paths, day):
    """実際に公開するJSON全体と、生成・検収時の公開承認を照合する。"""
    authorizations = {}
    for path in paths:
        if not path.endswith('.json'):
            continue
        directory = 'readings' if path.endswith('/weekly-readings.json') else 'improvements'
        records = [owner_interview.read(file) for file in sorted((HISTORY / directory).glob('*/status.json'), reverse=True)]
        if str(day) < OWNER_INTERVIEW_SINCE and not any(row.get('interview_id') for row in records if row.get('status') == 'updated'):
            continue
        output = owner_interview.fingerprint(owner_interview.read(ROOT / path))
        checked = next((row for row in records if row.get('status') == 'updated' and row.get('output_version') == output), None)
        if checked is None or not owner_interview.publication_allowed(HISTORY, checked):
            raise ValueError('変更内容に対応する現在有効な本人確認・公開範囲が必要です')
        authorizations[path] = {key: checked[key] for key in ('interview_id', 'interview_version', 'output_version')}
    return authorizations


def require_release_authorizations(history, record, day, paths=None):
    authorizations = record.get('interview_authorizations')
    if not authorizations and str(day) < OWNER_INTERVIEW_SINCE:
        return  # 旧運用で送信済みのPR・検収済みコミットのみ復旧可能。
    if (not isinstance(authorizations, dict) or not authorizations
            or (paths is not None and set(authorizations) != {path for path in paths if path.endswith('.json')})
            or not all(owner_interview.publication_allowed(history, approval) for approval in authorizations.values())):
        raise ValueError('本人確認・公開範囲の承認を再確認するまで配信を保留します')


@contextmanager
def release_authorization_guard(history, record, day, paths=None):
    """承認の更新と、外部へ変更を送る操作の実行順を固定する。"""
    lock = owner_interview.locked(history) if record.get('interview_authorizations') else nullcontext()
    with lock:
        require_release_authorizations(history, record, day, paths)
        yield


def release(start_clean, origin, day, *, daily=False, slot=None):
    identifier = cycle_key(day, slot)
    metadata = {'cycle_id': identifier, 'slot': slot} if slot is not None else {}
    def record(status, detail, **extra):
        path = daily_release_path(HISTORY, day, slot) if daily else HISTORY / 'releases' / f'{day}.json'
        save(path, {'status': status, 'detail': detail, **({'origin': origin, 'date': str(day)} if daily else {}), **({'checkout': str(ROOT)} if status == 'pending' else {}), **metadata, **extra})
        print(detail)

    if not start_clean:
        record('pending', '公開用mainのクリーンな作業状態を確認待ち。更新はローカルに保存。')
        return
    branch = commit = None
    prepared = {}
    try:
        changes = command('git', 'status', '--porcelain', '--untracked-files=all').splitlines()
        if not changes:
            return
        allowed = re.compile(r'^site/src/(?:data/(?:weekly-readings|seo-overrides)\.json|assets/youtube/[A-Za-z0-9_-]{11}\.jpg)$')
        paths = [line[3:] for line in changes if line.startswith((' M ', '?? '))]
        if (len(paths) != len(changes) or not all(allowed.fullmatch(path) for path in paths) or not any(path.endswith('.json') for path in paths)
                or (daily and paths != ['site/src/data/seo-overrides.json'])):
            record('pending', '自動更新以外の変更を確認したため配信を保留。')
            return
        repo = 'daishiman/senpai-lab'
        remote = command('git', 'remote', 'get-url', 'origin')
        if remote.rstrip('/') not in (f'git@github.com:{repo}.git', f'https://github.com/{repo}.git', f'https://github.com/{repo}'):
            raise ValueError('公開リポジトリが一致しません')
        variables = {key: json.loads(command('gh', 'api', f'repos/{repo}/actions/variables/{key}'))['value']
                     for key in ('SENPAI_DEPLOY_ENABLED', 'SENPAI_SITE_ORIGIN')}
        if variables['SENPAI_DEPLOY_ENABLED'] != 'true' or variables['SENPAI_SITE_ORIGIN'] != origin:
            record('pending', '公開CI/CD・独自ドメインの接続待ち。')
            return
        head = command('git', 'rev-parse', 'HEAD')
        if command('git', 'ls-remote', 'origin', 'refs/heads/main').split()[0] != head:
            record('pending', '公開mainとの同期が必要です。')
            return
        digest = command('node', str(ROOT / 'site/scripts/build-fingerprint.mjs'))
        if json.loads((ROOT / 'site/dist/build-info.json').read_text())['sourceFingerprint'] != digest:
            raise ValueError('検査済みビルドのソースが一致しません')
        try:
            authorizations = release_authorizations(paths, day)
        except ValueError:
            record('pending', '本人ヒアリング・現在有効な公開範囲の確認待ち。')
            return
        if authorizations:
            metadata['interview_authorizations'] = authorizations
        branch = f'feat/{"daily" if daily else "weekly"}-{identifier}'
        title = '日次の検索改善' if daily else '週次の読みものとサイト改善'
        if daily:
            prepared = {'branch': branch, 'base': head, 'blob': command('git', 'hash-object', paths[0])}
            record('preparing', '検収済みの日次変更を記録しました。コミットを準備します。', **prepared)
        subprocess.run(['git', 'switch', '-c', branch], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'add', '--', *paths], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'commit', '-m', f'{title}を反映'], cwd=ROOT, check=True, timeout=60)
        commit = command('git', 'rev-parse', 'HEAD')
        record('awaiting_push', '検証済みの更新を機能ブランチにコミットしました。', commit=commit, branch=branch)
        with release_authorization_guard(HISTORY, metadata, day, paths):
            subprocess.run(['git', 'push', '-u', 'origin', branch], cwd=ROOT, check=True, timeout=60)
            pr = command('gh', 'pr', 'create', '--repo', repo, '--base', 'main', '--head', branch,
                         '--title', title, '--body', '検証済みの公開データを変更しました。CIの合格後にmainへ統合します。')
        subprocess.run(['git', 'switch', 'main'], cwd=ROOT, check=True, timeout=15)
        record('submitted', '検証済みの更新をPRに送信しました。CIが合格したmainの配信結果を監視します。', commit=commit, branch=branch, pr=pr)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        if daily and commit and branch:
            record('awaiting_push', f'日次の送信を再試行待ち（{type(error).__name__}）', commit=commit, branch=branch)
            if command('git', 'branch', '--show-current') == branch and not command('git', 'status', '--porcelain'):
                subprocess.run(['git', 'switch', 'main'], cwd=ROOT, check=True, timeout=15)
        elif prepared:
            record('preparing', f'日次コミットを再試行待ち（{type(error).__name__}）', **prepared)
        else:
            record('pending', f'配信処理の確認待ち（{type(error).__name__}）。Gitの作業状態を保持。')
