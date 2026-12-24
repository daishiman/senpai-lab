#!/usr/bin/env python3
"""専用のクリーンな公開用コピーで週次更新を実行し、検査済みの記事PRを反映する。"""

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
sys.path.insert(0, str(ROOT / 'tools/growth'))
from monitor_common import PRIVATE, write_json
from reconcile import JST
from ai_review import included_allowance
import article_queue
from operating_schedule import cycle_key, cycle_folder, improve_each_round
from release import require_release_authorizations, release_authorization_guard

REPO = 'daishiman/senpai-lab'
PUBLIC_UPDATE = re.compile(r'^site/src/(?:data/(?:weekly-readings|seo-overrides)\.json|assets/youtube/[A-Za-z0-9_-]{11}\.jpg)$')


def command(*args, timeout=120):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=timeout).strip()


def synchronize():
    if command('git', 'branch', '--show-current') != 'main' or command('git', 'status', '--porcelain'):
        raise ValueError('週次公開用のmainに未処理の変更があります')
    if command('git', 'remote', 'get-url', 'origin').rstrip('/') not in (
            f'https://github.com/{REPO}', f'https://github.com/{REPO}.git', f'git@github.com:{REPO}.git'):
        raise ValueError('週次公開用のリポジトリが一致しません')
    lock_file = ROOT / 'site/package-lock.json'
    original_lock = lock_file.read_bytes()
    command('git', 'fetch', 'origin', 'main')
    command('git', 'merge', '--ff-only', 'origin/main')
    if not (ROOT / 'site/node_modules').is_dir() or lock_file.read_bytes() != original_lock:
        command(*pinned_npm(), '--prefix', 'site', 'ci', '--no-audit', '--no-fund', timeout=300)


def pinned_npm():
    pins = json.loads((ROOT / 'site/package.json').read_text())['volta']
    return ['volta', 'run', '--node', pins['node'], '--npm', pins['npm'], 'npm'] if shutil.which('volta') else ['npm']


def prepare_pages():
    """評価が読む公開ページの実物（site/dist）を、いまのソースと一致させる。"""
    npm = pinned_npm()
    fingerprint = command(*npm[:-1], 'node', 'site/scripts/build-fingerprint.mjs')

    def built():
        try:
            return json.loads((ROOT / 'site/dist/build-info.json').read_text())['sourceFingerprint']
        except (OSError, ValueError, KeyError, TypeError):
            return None

    if built() != fingerprint:
        command(*npm, '--prefix', 'site', 'run', 'build', timeout=300)
        if built() != fingerprint:
            raise ValueError('評価に使うページのビルドがソースと一致しません')


def merge_article_pr(record_path):
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if (record.get('status') != 'submitted' or record.get('mergedAt')
            or not all(record.get(name) for name in ('pr', 'branch', 'commit'))):
        return False
    pr = record['pr']
    branch = record['branch']
    commit = record['commit']
    if not re.fullmatch(r'feat/weekly-\d{4}-\d{2}-\d{2}', branch):
        return False  # 週次記事用ではない過去の配信記録
    fields = 'state,headRefOid,headRefName,baseRefName,files,mergedAt'
    info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    paths = [item['path'] for item in info['files']]
    if (info['headRefOid'] != commit or info['headRefName'] != branch or info['baseRefName'] != 'main'
            or not paths or not all(PUBLIC_UPDATE.fullmatch(path) for path in paths)):
        raise ValueError('検査対象の週次更新PRと一致しません')
    if 'site/src/data/weekly-readings.json' not in paths:
        return False  # 記事を含まない改善PRは、既存の運用と同じ扱い。
    if info['state'] == 'OPEN':
        require_release_authorizations(ROOT / 'knowledge/local', record, branch.removeprefix('feat/weekly-'), paths)
        command('gh', 'pr', 'checks', pr, '--repo', REPO, '--required', '--watch', '--interval', '15', timeout=1200)
        with release_authorization_guard(ROOT / 'knowledge/local', record, branch.removeprefix('feat/weekly-'), paths):
            command('gh', 'pr', 'merge', pr, '--repo', REPO, '--squash', '--match-head-commit', commit)
        info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if info['state'] != 'MERGED' or not info.get('mergedAt'):
        raise ValueError('CI合格後の統合を確認できません')
    record.update(mergedAt=info['mergedAt'], detail='検査に合格した週次記事PRをmainへ統合しました。公開CIで本番配信を検査します。')
    write_json(record_path, record)
    synchronize()
    return True


def article_merged_today(records, today):
    for path in records:
        record = json.loads(path.read_text(encoding='utf-8'))
        if not re.fullmatch(r'feat/weekly-\d{4}-\d{2}-\d{2}', record.get('branch') or '') or not record.get('mergedAt'):
            continue
        if datetime.fromisoformat(record['mergedAt'].replace('Z', '+00:00')).astimezone(JST).date() == today:
            return True
    return False


def daily_identifier(record):
    day = record.get('date')
    if not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise ValueError('日次公開の日付が不正です')
    date.fromisoformat(day)
    identifier = cycle_key(day, record.get('slot'))
    if record.get('cycle_id', day) != identifier:
        raise ValueError('日次公開の時間帯が一致しません')
    return identifier


def merge_daily_pr(record_path):
    """日次の検収済みSEO変更だけをCI合格後に統合し、実公開まで照合する。"""
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if record.get('status') == 'published' and record.get('verified_at'):
        if not record.get('admin_synced'):
            verify_daily_publication(record_path, record)
        return
    if record.get('status') not in ('submitted', 'awaiting_push'):
        return
    day, branch, commit = (record.get(key) for key in ('date', 'branch', 'commit'))
    if not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) or branch != f'feat/daily-{daily_identifier(record)}' or not commit or record.get('origin') != 'https://senpai-lab.com':
        raise ValueError('日次公開の記録・対象ドメインを確認してください')
    if record['status'] == 'awaiting_push':
        if command('git', 'rev-parse', f'refs/heads/{branch}') != commit:
            raise ValueError('再送するコミットが一致しません')
        with release_authorization_guard(ROOT / 'knowledge/local', record, day, ['site/src/data/seo-overrides.json']):
            command('git', 'push', 'origin', branch)
            existing = json.loads(command('gh', 'pr', 'list', '--repo', REPO, '--state', 'all', '--head', branch, '--base', 'main', '--json', 'url,headRefOid,state'))
            if existing:
                if len(existing) != 1 or existing[0]['headRefOid'] != commit or existing[0]['state'] == 'CLOSED':
                    raise ValueError('再送するPRが一致しません')
                pr = existing[0]['url']
            else:
                pr = command('gh', 'pr', 'create', '--repo', REPO, '--base', 'main', '--head', branch,
                             '--title', '日次の検索改善', '--body', '検証済みのSEO変更をCIの合格後に統合します。')
        record.update(status='submitted', pr=pr)
        write_json(record_path, record)
    pr = record.get('pr')
    if not isinstance(pr, str) or not re.fullmatch(r'https://github\.com/daishiman/senpai-lab/pull/\d+', pr):
        raise ValueError('日次改善のPRを確認してください')
    fields = 'state,headRefOid,headRefName,baseRefName,files,mergedAt'
    info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if (info.get('headRefOid') != commit or info.get('headRefName') != branch or info.get('baseRefName') != 'main'
            or [item['path'] for item in info.get('files', [])] != ['site/src/data/seo-overrides.json']):
        raise ValueError('検収した日次改善PRの差分・コミットと一致しません')
    if info['state'] in ('OPEN', 'MERGED'):
        if info['state'] == 'OPEN':
            require_release_authorizations(ROOT / 'knowledge/local', record, day, ['site/src/data/seo-overrides.json'])
        command('gh', 'pr', 'checks', pr, '--repo', REPO, '--required', '--watch', '--interval', '15', timeout=1200)
    if info['state'] == 'OPEN':
        with release_authorization_guard(ROOT / 'knowledge/local', record, day, ['site/src/data/seo-overrides.json']):
            command('gh', 'pr', 'merge', pr, '--repo', REPO, '--squash', '--match-head-commit', commit)
        info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if info['state'] != 'MERGED' or not info.get('mergedAt'):
        raise ValueError('日次改善のCI合格後の統合を確認できません')
    record.update(mergedAt=info['mergedAt'], detail='日次改善をmainへ統合済み。本番反映の確認待ち。')
    write_json(record_path, record)
    synchronize()
    verify_daily_publication(record_path, record)


def verify_daily_publication(record_path, record):
    sys.path.insert(0, str(ROOT / 'tools/growth'))
    from improve import published_change
    from search_cycle import sync_dashboard, save_cycle_status
    day, origin = record['date'], record['origin']
    history = ROOT / 'knowledge/local'
    identifier = daily_identifier(record)
    improvement = history / 'improvements' / identifier
    item = json.loads((improvement / 'status.json').read_text())
    if item.get('status') != 'updated' or not item.get('path') or not item.get('after'):
        raise ValueError('検収済みの日次改善の変更値を確認できません')
    publication = improvement / 'publication.json'
    prior = json.loads(publication.read_text()) if publication.is_file() else {}
    evidence = {'origin': origin, 'path': item['path'], 'commit': record['commit'], 'after': item['after']}
    verified = prior.get('verified_at') if all(prior.get(key) == value for key, value in evidence.items()) else None
    if not verified:
        deadline = monotonic() + 900
        while not published_change(item, origin):
            if monotonic() >= deadline:
                raise ValueError('main統合済み。本番反映の再確認待ちです')
            sleep(15)
        verified = datetime.now(JST).isoformat()
        write_json(publication, {**evidence, 'verified_at': verified})
    record.update(status='published', detail='CI合格後に統合し、独自ドメインの変更内容を確認しました。', verified_at=verified, admin_synced=False)
    publication_record = history / 'search-cycle' / 'publication' / f'{identifier}.json'
    publication_record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(publication_record, {**evidence, 'verified_at': verified})
    cycle = cycle_folder(history, day, record.get('slot')) / 'status.json'
    if cycle.is_file():
        data = json.loads(cycle.read_text())
        data['release'] = {key: record[key] for key in ('status', 'detail', 'verified_at', 'pr')}
        save_cycle_status(history, day, data, record.get('slot'))
    write_json(record_path, record)
    _, synced = sync_dashboard(ROOT, history, PRIVATE, origin, datetime.now(JST))
    if not synced:
        raise ValueError('日次改善は公開済み。管理画面の同期を再試行します')
    record['admin_synced'] = True
    write_json(record_path, record)


def recover_daily_branch(history):
    """日次コミットの前後に中断した場合、検収済みの差分だけを再開する。"""
    branch = command('git', 'branch', '--show-current')
    if branch == 'main':
        preparing = [path for path in sorted(history.glob('*-daily.json'))
                     if json.loads(path.read_text()).get('status') == 'preparing']
        if not preparing:
            return
        if len(preparing) != 1:
            raise ValueError('日次公開の準備記録が重複しています')
        path = preparing[0]
    else:
        match = re.fullmatch(r'feat/daily-(\d{4}-\d{2}-\d{2}(?:-(?:07|13|19))?)', branch)
        if not match:
            raise ValueError('日次公開用の作業状態を確認してください')
        path = history / f'{match[1]}-daily.json'
    record = json.loads(path.read_text())
    identifier = daily_identifier(record)
    expected = f"feat/daily-{identifier}"
    if (record.get('branch') != expected or branch not in ('main', expected)
            or path.name != f"{identifier}-daily.json" or record.get('origin') != 'https://senpai-lab.com'):
        raise ValueError('日次公開の準備記録が一致しません')
    changes = command('git', 'status', '--porcelain')
    head = command('git', 'rev-parse', 'HEAD')
    if record.get('status') == 'preparing':
        seo = 'site/src/data/seo-overrides.json'
        if head == record['base']:
            if (changes not in (f'M {seo}', f'M  {seo}', f'MM {seo}')
                    or command('git', 'hash-object', seo) != record['blob']):
                raise ValueError('検収済みの日次変更が一致しません')
            if branch == 'main':
                command('git', 'switch', '-c', expected)
            command('git', 'add', '--', seo)
            command('git', 'commit', '-m', '日次の検索改善を反映')
            head = command('git', 'rev-parse', 'HEAD')
            changes = command('git', 'status', '--porcelain')
        if (changes or command('git', 'rev-parse', f'{head}^') != record['base']
                or command('git', 'diff-tree', '--no-commit-id', '--name-only', '-r', head) != seo
                or command('git', 'rev-parse', f'{head}:{seo}') != record['blob']):
            raise ValueError('検収済みの日次コミットが一致しません')
        record.update(status='awaiting_push', commit=head, detail='検収済みの日次コミットを復旧しました。')
        write_json(path, record)
        branch = expected
    elif (changes or record.get('commit') != head or record.get('status') not in ('awaiting_push', 'submitted')):
        raise ValueError('中断した日次PRのコミットが一致しません')
    if branch != 'main':
        command('git', 'switch', 'main')


def daily_publication(slot=None, *, recover_only=False):
    history = ROOT / 'knowledge/local/releases'
    recover_daily_branch(history)
    synchronize()
    # 以前のPRがCI待ちや公開確認待ちなら先に再開する。更新を重ねない。
    for path in sorted(history.glob('*-daily.json')):
        merge_daily_pr(path)
    day = datetime.now(JST).date()
    if recover_only or (slot is None and improve_each_round(day)):
        return
    prepare_pages()
    subprocess.run([sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'),
                    '--repo-root', str(ROOT), 'search-improve', *(['--slot', str(slot)] if slot is not None else [])], cwd=ROOT, check=True)
    today = history / f'{cycle_key(day, slot)}-daily.json'
    if today.is_file():
        merge_daily_pr(today)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vault', type=Path)
    cli.add_argument('--daily', action='store_true', help='日次検索改善の公開を実行する')
    cli.add_argument('--slot', type=int, choices=(7, 13, 19))
    cli.add_argument('--recover-only', action='store_true')
    args = cli.parse_args()
    if not args.daily and args.vault is None:
        cli.error('週次記事にはVaultを指定してください')
    try:
        if args.daily:
            daily_publication(**({'slot': args.slot} if args.slot is not None else {}), **({'recover_only': True} if args.recover_only else {}))
            return 0
        synchronize()
        history = ROOT / 'knowledge/local/releases'
        # 前回CIの待機中にMacが中断された場合も、記事PRを一度だけ扱う。
        day = datetime.now(JST).date()
        records = sorted(history.glob('????-??-??.json'))
        if article_merged_today(records, day):
            print('本日の読みものの統合は完了しています。')
            return 0
        for path in records:
            if merge_article_pr(path):
                return 0  # 復旧した記事と新規記事を同じ日に重ねない。
        readings = article_queue.published_readings(ROOT)
        local = ROOT / 'knowledge/local'
        if not article_queue.work_due(day, local, readings, PRIVATE):
            print('本日は読みものの編集予定日ではありません。')
            return 0
        waiting = article_queue.waiting_draft(local, readings, PRIVATE)
        if waiting:
            permitted, detail = included_allowance()
            if not permitted:
                # 利用枠の回復待ちは故障ではない。毎朝の起動を失敗として知らせない。
                article_queue.record_waiting(local, PRIVATE, waiting, detail)
                print(f'{waiting["target"]} の読みもの: {article_queue.WAITING_REVIEW}{detail}')
                return 0
        prepare_pages()
        subprocess.run([sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'),
                        '--repo-root', str(ROOT), 'weekly', '--vault', str(args.vault), '--scheduled'], cwd=ROOT, check=True)
        today = history / f'{datetime.now(JST).date().isoformat()}.json'
        if today.is_file():
            merge_article_pr(today)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.returncode == 75:
            print('別の処理が実行中のため、次の実行機会に再開します。', file=sys.stderr)
            return 75
        print(f'公開処理を保留しました（{type(error).__name__}）: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
