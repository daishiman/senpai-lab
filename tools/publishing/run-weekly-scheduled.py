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
sys.path.insert(0, str(ROOT / 'plugins/senpai-lab-growth/scripts'))
from monitor_common import PRIVATE, write_json
from reconcile import JST
from ai_review import included_allowance
import article_queue
import site_text
from connection_state import moment
from open_items import WORKSPACE_FILES, latest_sync, record_sync
from operating_schedule import SEARCH_HOURS, WORK_LIMIT, cycle_key, cycle_folder, lock_wait_seconds
from owner_interview import fingerprint
from publish_data import own_write, restore_interrupted, workspace_name
from release import (CHECK_LIMIT, DAILY_FILES, HAND_MERGE, MANUAL_MERGE, PR_BODY, PUBLIC_UPDATE, READINGS_FILE, REPO, SEO_FILE, SUPERSEDED, TITLES, approval_of, daily_file,
                     deployment_ready, reading_state, release_authorization_guard, release_files, require_release_authorizations, require_reviewed_text, reviewed_reading,
                     settle_pending, supplement_closed)
from run import acquire

ORIGIN = 'https://senpai-lab.com'
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)


class Waiting(ValueError):
    """検査・本番の反映・管理画面の同期を待っている状態。失敗には数えない。"""


def temporary(error):
    """通信の失敗か、ほかの処理との重なりか。人が操作しなくても、後の実行で進む。"""
    if isinstance(error, subprocess.CalledProcessError):
        # 手元のGitの失敗は、待っても変わらない。
        return error.cmd[0] != 'git' or error.cmd[1] in ('push', 'fetch')
    return isinstance(error, (OSError, subprocess.SubprocessError))


# CI・本番を待つ秒数の下限。評価の前と次の定点の直前は、済んでいるかだけを確かめる。
GLANCE = 60


def patience():
    return lock_wait_seconds(datetime.now(JST))


def exclusive():
    """検索・評価・集計と同じ共通ロック。作業場所の版と記録を変える短い操作だけを囲み、検索の途中で版を変えない。"""
    return acquire(PRIVATE, patience())


def command(*args, timeout=120):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=timeout).strip()


def reachable():
    """GitHubへ届き、認証も通るか。"""
    try:
        command('gh', 'api', f'repos/{REPO}', '--jq', '.full_name')
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def accepted(action, *args):
    """GitHubへの操作。GitHubへ届くのに断られたときは、通信の失敗と分けて知らせる。"""
    try:
        return command(*args)
    except subprocess.CalledProcessError:
        if not reachable():
            raise
        raise ValueError(f'GitHubが{action}を受け付けません') from None


def committed(revision, file):
    """コミット済みの内容。前後の空白や改行も変えずに返す。"""
    return subprocess.check_output(['git', 'show', f'{revision}:{file}'], cwd=ROOT, text=True, timeout=120)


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


def is_reading(record):
    """読みものの公開記録か。週次記事用ではない過去の配信記録は含めない。"""
    return bool(re.fullmatch(r'feat/weekly-\d{4}-\d{2}-\d{2}', record.get('branch') or ''))


def after_closing(record):
    return '公開するには、本人がもう一度許可します。' if is_reading(record) else 'ページは改善の候補に戻ります。'


def finish(record_path, record, status, detail, **evidence):
    """検収した文を公開せずに終えたことを記録する。先に未同期と残し、管理画面に公開待ちのまま残さない。"""
    with exclusive():
        now = datetime.now(JST)
        record_sync(ROOT / 'knowledge/local', now, False)
        record.pop('check_failures', None)
        record.update(detail=detail, resolution={'status': status, 'checked_at': now.isoformat(), **evidence})
        write_json(record_path, record)


def merge_reviewed(record_path, record, wait=None):
    """検収した変更のPRを、必須CIの合格後に統合する。本番の照合へ進むときだけ True。日次の改善と読みもので共通。

    人がコミットを足したPRは、こちらからは統合しない。人が統合したものは、検収した文が本番に載ったかで終わり方を決める。
    """
    history, pr, branch, commit, reading = ROOT / 'knowledge/local', record['pr'], record['branch'], record['commit'], is_reading(record)
    fields = 'state,headRefOid,headRefName,baseRefName,files,mergedAt,mergeable,mergeCommit'
    info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if info.get('state') == 'CLOSED' and info.get('headRefName') == branch:
        # 統合せずに閉じたPRは公開されない。再開を続けずに終える。
        finish(record_path, record, 'pull_request_closed', f'PRが閉じられたため、公開せずに終了しました。{after_closing(record)}', pr=pr)
        return False
    paths = [item['path'] for item in info.get('files', [])]
    edited = info.get('state') == 'MERGED' and info.get('headRefOid') != commit
    # ファイルの一覧を残していない過去の読みものは、自動更新の対象だけかを確かめる。
    same = (bool(paths) and all(PUBLIC_UPDATE.fullmatch(path) for path in paths) if reading and 'files' not in record
            else sorted(paths) == sorted(release_files(record)))
    if info.get('headRefName') != branch or info.get('baseRefName') != 'main' or not edited and (info.get('headRefOid') != commit or not same):
        raise ValueError('検収した変更のPRの差分・コミットと一致しません')
    if reading and 'files' not in record and READINGS_FILE not in paths:
        return False  # 記事を含まない過去の改善PRは扱わない。
    day = branch.removeprefix('feat/weekly-') if reading else record['date']
    if info['state'] == 'OPEN':
        if not reading:
            require_reviewed_commit(history, record, commit)
        require_release_authorizations(history, record, day, paths)
        if info.get('mergeable') == 'CONFLICTING':
            raise ValueError('mainの別の変更と競合しているため、統合できません')
    if not edited:
        require_checks(pr, wait or max(GLANCE, min(1200, patience())))
    if info['state'] == 'OPEN':
        if not reading and end_closed_supplement(record_path, record):
            return False
        with release_authorization_guard(history, record, day, paths):
            accepted('統合', 'gh', 'pr', 'merge', pr, '--repo', REPO, '--squash', '--match-head-commit', commit)
        info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if info['state'] != 'MERGED' or not info.get('mergedAt'):
        raise ValueError('CI合格後の統合を確認できません')
    if not record.get('mergedAt'):
        record.pop('check_failures', None)  # 統合できたため、統合前の失敗は数え終える。
    record.update(mergedAt=info['mergedAt'], mergeCommit=(info.get('mergeCommit') or {}).get('oid'), verified_at=None,
                  detail='mainへ統合済み。本番反映の確認待ち。', **({'manual_merge': True} if edited else {}))
    write_json(record_path, record)
    return True


def end_closed_supplement(record_path, record):
    """反映する編集候補が、取り下げか原典の変更で終わっていれば、送ったPRを閉じ、公開せずに終える。"""
    if not supplement_closed(ROOT / 'knowledge/local', daily_identifier(record)):
        return False
    if record.get('pr'):
        accepted('PRを閉じる操作', 'gh', 'pr', 'close', record['pr'], '--repo', REPO)
    finish(record_path, record, 'supplement_closed', '補足の編集候補が、取り下げか根拠にした発信の変更で終わったため、公開せずに終了しました。')
    return True


def merge_article_pr(record_path, wait=None):
    """読みものを統合し、本番の記事ページで検収した内容を照合する。"""
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if reading_state(record) != 'waiting':
        return
    if record.get('status') == 'awaiting_push' and record.get('files'):
        record = push_waiting(record_path)
    if record.get('status') != 'submitted' or not is_reading(record) or not all(record.get(name) for name in ('pr', 'commit')):
        return
    merged = record.get('mergedAt')
    if merge_reviewed(record_path, record, wait):
        if not merged:
            with exclusive():
                synchronize()
        verify_reading(record_path, record, wait)


def readings_at(revision):
    return json.loads(committed(revision, READINGS_FILE))


def verify_reading(record_path, record, wait=None):
    from improve import published_reading, reading_path
    origin, before = record.get('origin', ORIGIN), readings_at(f'{record["commit"]}^')
    rows = [row for row in readings_at(record['commit']) if row not in before]
    if len(rows) != 1:
        raise ValueError('検収した読みものの記事を確認できません')
    row, = rows

    def replaced(head):
        current = next((other for other in readings_at(head) if other.get('weekEnd') == row['weekEnd']), None)
        return current is None or current != row and published_reading(current, origin)
    if shown_or_ended(record_path, record, reading_path(row), lambda: published_reading(row, origin), replaced, wait):
        with exclusive():
            now = datetime.now(JST)
            record_sync(ROOT / 'knowledge/local', now, False)
            record.pop('check_failures', None)
            record.update(status='published', detail='本番の記事ページに、検収した内容が載ったことを確認しました。', verified_at=now.isoformat())
            write_json(record_path, record)


def article_merged_today(records, today):
    for path in records:
        record = load(path)
        merged = moment(record.get('mergedAt')) if is_reading(record) else None
        if merged and merged.astimezone(JST).date() == today:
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


def require_reviewed_commit(history, record, commit):
    """コミットの中身が、検収した変更だけか。"""
    if 'files' in record:
        require_reading(history, record, committed(commit, READINGS_FILE))
        return
    file = daily_file(record)
    require_reviewed_text(ROOT, history, daily_identifier(record), file, f'{commit}^', committed(commit, file), record.get('interview_authorizations'))


def require_reading(history, record, text):
    """公開する読みものが、検収した版・承認と一致するか。"""
    if [path for path in release_files(record) if path.endswith('.json')] != [READINGS_FILE]:
        raise ValueError('読みものの公開の対象ファイルではありません')
    if record.get('interview_authorizations') != {READINGS_FILE: approval_of(reviewed_reading(history, text))}:
        raise ValueError('検収した読みものと、公開の承認が一致しません')


def release_branch(path, record):
    """公開記録の名前・日付・対象ドメインが一致することを確かめ、その公開のブランチ名を返す。"""
    identifier, daily = daily_identifier(record), path.stem.endswith('-daily')
    branch = f'feat/{"daily" if daily else "weekly"}-{identifier}'
    if (path.stem != f'{identifier}{"-daily" if daily else ""}' or record.get('branch') != branch or record.get('origin') != ORIGIN
            or daily == ('files' in record)):
        raise ValueError('公開の準備記録が一致しません')
    return branch


def failed_checks(checks):
    """不合格の検査の名前。gh は不合格があると終了コード1で同じ一覧を返すので、失敗したときの出力も読む。一覧がなければ None。"""
    try:
        table = command(*checks)
    except subprocess.CalledProcessError as error:
        table = error.output
    if not table:
        return None
    rows = (line.split('\t') for line in table.splitlines())
    return sorted(row[0] for row in rows if len(row) > 1 and row[1] == 'fail')


def require_checks(pr, timeout):
    """必須CIの合格を、timeout 秒まで待つ。不合格なら、同じ理由が続いているか分かるよう、検査の名前を示す。"""
    checks = ('gh', 'pr', 'checks', pr, '--repo', REPO, '--required')
    try:
        command(*checks, '--watch', '--interval', '15', timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Waiting('必須CIの実行中です') from None
    except subprocess.CalledProcessError:
        failed = failed_checks(checks)
        if failed:
            raise ValueError(f'必須CIが不合格（{"、".join(failed)}）') from None
        if failed is None and reachable():
            raise ValueError('必須CIの結果がありません') from None
        raise


def push_commit(record_path, record):
    """検収済みのコミットを送り、PRを1つだけ作る。"""
    branch, commit = record['branch'], record['commit']
    if command('git', 'rev-parse', f'refs/heads/{branch}') != commit:
        raise ValueError('再送するコミットが一致しません')
    require_reviewed_commit(ROOT / 'knowledge/local', record, commit)
    if not deployment_ready(record['origin']):
        raise ValueError('公開CI/CD・独自ドメインの接続待ちです')
    with release_authorization_guard(ROOT / 'knowledge/local', record, record['date'], list(release_files(record))):
        accepted('変更の送信', 'git', 'push', 'origin', branch)
        existing = json.loads(command('gh', 'pr', 'list', '--repo', REPO, '--state', 'all', '--head', branch, '--base', 'main', '--json', 'url,headRefOid,state'))
        if existing:
            if len(existing) != 1 or existing[0]['headRefOid'] != commit:
                raise ValueError('再送するPRが一致しません')
            pr = existing[0]['url']
        else:
            pr = accepted('PRの作成', 'gh', 'pr', 'create', '--repo', REPO, '--base', 'main', '--head', branch,
                          '--title', release_title(record), '--body', PR_BODY)
    record.update(status='submitted', pr=pr)
    write_json(record_path, record)


def release_title(record):
    return TITLES['weekly' if 'files' in record else 'daily']


def push_waiting(record_path):
    """コミット後に止まった公開の送信を続け、その後の記録を返す。"""
    with exclusive():
        # 別の処理が送信の途中だったときは、終わった後の記録から続ける。
        record = json.loads(record_path.read_text(encoding='utf-8'))
        if record['status'] == 'awaiting_push':
            push_commit(record_path, record)
    return record


def merge_daily_pr(record_path, wait=None):
    """日次の検収済みの変更だけをCI合格後に統合し、実公開まで照合する。wait はCI・本番を待つ秒数の上限。"""
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if record.get('resolution'):
        return
    if record.get('status') == 'published' and record.get('verified_at'):
        if not record.get('admin_synced'):
            verify_daily_publication(record_path, record, wait)
        return
    if record.get('status') not in ('submitted', 'awaiting_push'):
        return
    day, branch, commit = (record.get(key) for key in ('date', 'branch', 'commit'))
    if not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) or branch != f'feat/daily-{daily_identifier(record)}' or not commit or record.get('origin') != ORIGIN:
        raise ValueError('日次公開の記録・対象ドメインを確認してください')
    daily_file(record)
    if record['status'] == 'awaiting_push':
        if end_closed_supplement(record_path, record):
            return
        record = push_waiting(record_path)
    pr = record.get('pr')
    if not isinstance(pr, str) or not re.fullmatch(r'https://github\.com/daishiman/senpai-lab/pull/\d+', pr):
        raise ValueError('日次改善のPRを確認してください')
    if merge_reviewed(record_path, record, wait):
        verify_daily_publication(record_path, record, wait)


def replaced_later(record, replaced):
    """統合した後に別の編集が同じ文を置き換え、本番もその編集のとおりになったか。確かめたmainの版を返し、確かめられなければ None。"""
    try:
        command('git', 'fetch', 'origin', 'main')
        head = command('git', 'rev-parse', 'origin/main')
        # 自分の統合を含むmainだけを、後の編集とみなす。
        command('git', 'merge-base', '--is-ancestor', record['mergeCommit'], head)
        return head if replaced(head) else None
    except ERRORS:
        return None


def shown_or_ended(record_path, record, path, shown, replaced, wait=None):
    """検収した文が本番に載るまで待つ。載れば True。後の編集か手動の統合で別の文になっていれば、公開を終えて False。日次の改善と読みもので共通。"""
    from improve import live_page
    deadline = monotonic() + (wait or max(GLANCE, min(900, patience())))
    while not shown():
        if monotonic() < deadline:
            sleep(15)
            continue
        merged, head = moment(record.get('mergedAt')), replaced_later(record, replaced)
        late = merged is not None and datetime.now(JST) - merged > WORK_LIMIT
        # 本番のページを読めない間は、載っていないと決めない。
        if record.get('manual_merge') and (head or late and live_page({'path': path}, record.get('origin', ORIGIN)) is not None):
            finish(record_path, record, MANUAL_MERGE, '人がコミットを足して統合し、検収した文は本番に載っていないため、この変更の公開を終えました。')
            return False
        if head:
            finish(record_path, record, SUPERSEDED, '統合した後の編集で文が置き換わったため、この変更の公開を終えました。', commit=head)
            return False
        if late:
            raise ValueError('mainへ統合した文が本番にありません')
        raise Waiting('main統合済み。本番反映の再確認待ちです')
    return True


def verify_daily_publication(record_path, record, wait=None):
    sys.path.insert(0, str(ROOT / 'tools/growth'))
    from improve import published_change, replaced_by
    origin = record['origin']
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
        if not shown_or_ended(record_path, record, item['path'], lambda: published_change(item, origin),
                              lambda head: replaced_by(item, origin, site_text.current_copy(committed(head, daily_file(record)), item)), wait):
            return
        verified = datetime.now(JST).isoformat()
        write_json(publication, {**evidence, 'verified_at': verified})
    with exclusive():
        record_publication(record_path, record, item, evidence, verified)


def record_publication(record_path, record, item, evidence, verified):
    """本番で確かめた結果を回の記録と管理画面へ反映する。"""
    from daily_editorial import complete_supplement
    from search_cycle import sync_dashboard, save_cycle_status
    history, day, origin, identifier = ROOT / 'knowledge/local', record['date'], record['origin'], daily_identifier(record)
    if not complete_supplement(history, item, origin, verified):
        raise ValueError('補足の根拠にした原典の記録がないため、公開の確認を終えられません')
    record.pop('check_failures', None)
    record.update(status='published', verified_at=verified, admin_synced=False,
                  detail='手動で統合された変更に、検収した文が載ったことを独自ドメインで確認しました。' if record.get('manual_merge')
                  else 'CI合格後に統合し、独自ドメインの変更内容を確認しました。')
    publication_record = history / 'search-cycle' / 'publication' / f'{identifier}.json'
    publication_record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # 施策と反映点のIDを添え、選んだときと同じIDで公開を確かめられるようにする。
    write_json(publication_record, {**evidence, 'verified_at': verified, 'recommendation_id': item.get('recommendation_id'),
                                    'top_page_points': (item.get('top_page_points') or {}).get('used', [])})
    cycle = cycle_folder(history, day, record.get('slot')) / 'status.json'
    if cycle.is_file():
        data = json.loads(cycle.read_text())
        data['release'] = {key: record[key] for key in ('status', 'detail', 'verified_at', 'pr')}
        save_cycle_status(history, day, data, record.get('slot'))
    write_json(record_path, record)
    _, synced = sync_dashboard(ROOT, history, PRIVATE, origin, datetime.now(JST))
    if not synced:
        raise Waiting('日次改善は公開済み。管理画面の同期を再試行します')
    # 送った一覧にはこの公開がまだ未完了として載っているため、完了を記録した後の一覧で送り直す。止まっても失敗しても、同期だけを再試行する。
    record_sync(history, datetime.now(JST), False)
    record['admin_synced'] = True
    write_json(record_path, record)
    sync_dashboard(ROOT, history, PRIVATE, origin, datetime.now(JST))


def load(path):
    """読めない記録は空として扱う。1件の破損で、ほかの公開と評価を止めない。"""
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def reviewed_change(history, file):
    """作業場所に残る変更と内容が一致する、検収済みの日次改善の公開記録。コミットの準備ができた形で返す。"""
    blob = command('git', 'hash-object', file)
    version = fingerprint(json.loads((ROOT / file).read_text(encoding='utf-8')))
    improvements = history.parent / 'improvements'
    names = {path.name.removesuffix('-daily.json') for path in history.glob('*-daily.json')}
    # 公開記録を作る前に止まった回も、改善の記録から再開する。
    names |= {path.parent.name for path in improvements.glob('*/status.json') if load(path).get('slot') is not None}
    for name in sorted((name for name in names if re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:-\d{2})?', name)), reverse=True):
        path, item = history / f'{name}-daily.json', load(improvements / name / 'status.json')
        record = load(path)
        if record.get('status', 'pending') not in ('pending', 'preparing') or record.get('blob', blob) != blob:
            continue
        if item.get('status') != 'updated' or item.get('output_version') != version:
            continue
        approval = approval_of(item)
        return path, {'date': name[:10], 'origin': item.get('origin'), **({'cycle_id': name, 'slot': int(name[-2:])} if len(name) > 10 else {}),
                      'base': command('git', 'rev-parse', 'HEAD'), 'branch': f'feat/daily-{name}',
                      **({'interview_authorizations': {file: approval}} if approval.get('interview_id') else {}),
                      **({'file': file} if file != SEO_FILE else {}),
                      **{key: value for key, value in record.items() if key != 'resolution'}, 'status': 'preparing', 'blob': blob}
    raise ValueError('公開用の作業場所に、検収済みの記録と一致しない変更があります')


def reviewed_article(history):
    """作業場所に残る変更と内容が一致する、検収済みの読みものの公開記録。コミットの準備ができた形で返す。"""
    rows = [line.split(maxsplit=1) for line in command('git', 'status', '--porcelain', '--untracked-files=all').splitlines()]
    changed, untracked = ([name for kind, name in rows if (kind == '??') is new] for new in (False, True))
    row = reviewed_reading(history.parent, (ROOT / READINGS_FILE).read_text(encoding='utf-8'))
    if not own_write(ROOT, PRIVATE, changed, untracked, lambda file: committed('HEAD', file)):
        raise ValueError('公開用の作業場所に、検収済みの記録と一致しない変更があります')
    files = {file: command('git', 'hash-object', file) for file in (*changed, *untracked)}
    # 公開記録を作る前に止まった回は、検収した日の記録として始める。
    path = next((path for path in sorted(history.glob('????-??-??.json'), reverse=True) if load(path).get('files') == files),
                history / f'{row["recorded_at"][:10]}.json')
    record = load(path)
    if record.get('status', 'pending') not in ('pending', 'preparing'):
        raise ValueError('検収した日の公開記録が、別の公開に使われています')
    return path, {'date': path.stem, 'origin': ORIGIN, 'base': command('git', 'rev-parse', 'HEAD'), 'branch': f'feat/weekly-{path.stem}',
                  'interview_authorizations': {READINGS_FILE: approval_of(row)},
                  **{key: value for key, value in record.items() if key != 'resolution'}, 'files': files, 'status': 'preparing'}


def undo_unreviewed(history, changes):
    """強制停止で残った、まだ検収していない書きかけの1ファイルと、一緒に保存した画像だけを元へ戻す。評価は次の実行でやり直す。"""
    rows = [re.fullmatch(r' ?(M|\?\?) (\S+)', line) for line in changes.splitlines()]
    if not all(rows):
        return False
    changed, untracked = ([row[2] for row in rows if row[1] == kind] for kind in ('M', '??'))
    for path in (ROOT / name for name in changed):
        if path.suffix != '.json':
            return False
        version = fingerprint(json.loads(path.read_text(encoding='utf-8')))
        reviewed = (load(status) for kind in ('improvements', 'readings') for status in (history.parent / kind).glob('*/status.json'))
        if any(row.get('status') == 'updated' and row.get('output_version') == version for row in reviewed):
            return False
    return restore_interrupted(ROOT, PRIVATE, changed, untracked, lambda file: committed('HEAD', file))


def recover_branch(history):
    """コミットの前後に中断・保留した場合、検収済みの差分だけを再開する。日次の改善と読みもので共通。"""
    branch = command('git', 'branch', '--show-current')
    changes = command('git', 'status', '--porcelain')
    if branch == 'main':
        if not changes or undo_unreviewed(history, changes):
            return
        if READINGS_FILE in changes:
            path, record = reviewed_article(history)
        else:
            # 2つ以上のファイルが変わっていれば、どの記録とも一致しない。
            file = next((file for file in DAILY_FILES if changes in (f'M {file}', f'M  {file}', f'MM {file}')), SEO_FILE)
            path, record = reviewed_change(history, file)
    else:
        match = re.fullmatch(r'feat/(?:daily-(\d{4}-\d{2}-\d{2}(?:-\d{2})?)|weekly-(\d{4}-\d{2}-\d{2}))', branch)
        if not match:
            raise ValueError('公開用の作業状態を確認してください')
        path = history / (f'{match[1]}-daily.json' if match[1] else f'{match[2]}.json')
        record = json.loads(path.read_text())
    expected = release_branch(path, record)
    if branch not in ('main', expected):
        raise ValueError('公開の準備記録が一致しません')
    head = command('git', 'rev-parse', 'HEAD')
    if record.get('status') == 'preparing':
        files = release_files(record)
        if head == record['base']:
            rows = [line.split(maxsplit=1) for line in changes.splitlines()]
            if (not all(len(row) == 2 and row[0] in ('M', 'MM', 'A', 'AM', '??') for row in rows) or {row[1] for row in rows} != set(files)
                    or any(command('git', 'hash-object', file) != blob for file, blob in files.items())):
                raise ValueError('検収済みの変更が一致しません')
            if 'files' in record:
                require_reading(history.parent, record, (ROOT / READINGS_FILE).read_text(encoding='utf-8'))
            else:
                file, = files
                require_reviewed_text(ROOT, history.parent, daily_identifier(record), file, head, (ROOT / file).read_text(encoding='utf-8'), record.get('interview_authorizations'))
            if branch == 'main':
                # コミットの途中で止まっても、次の実行が同じ記録から続けられるようにする。
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                write_json(path, record)
                command('git', 'switch', '-c', expected)
            command('git', 'add', '--', *files)
            command('git', 'commit', '-m', f'{release_title(record)}を反映')
            head = command('git', 'rev-parse', 'HEAD')
            changes = command('git', 'status', '--porcelain')
        if (changes or command('git', 'rev-parse', f'{head}^') != record['base']
                or set(command('git', 'diff-tree', '--no-commit-id', '--name-only', '-r', head).splitlines()) != set(files)
                or any(command('git', 'rev-parse', f'{head}:{file}') != blob for file, blob in files.items())):
            raise ValueError('検収済みのコミットが一致しません')
        require_reviewed_commit(history.parent, record, head)
        record.update(status='awaiting_push', commit=head, detail='検収済みのコミットを復旧しました。')
        write_json(path, record)
        branch = expected
    elif (changes or record.get('commit') != head or record.get('status') not in ('awaiting_push', 'submitted')):
        raise ValueError('中断したPRのコミットが一致しません')
    if branch != 'main':
        command('git', 'switch', 'main')


def resume_workspace(history):
    """作業場所に残った変更を片づける。確かめられない変更は触らず、反映が止まっていることを作業場所ごとに記録する。"""
    path = history.parent / 'search-cycle' / WORKSPACE_FILES.replace('*', workspace_name(ROOT))
    try:
        recover_branch(history)
    except ValueError as error:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(path, {'status': 'blocked', 'checkout': ROOT.name, 'recorded_at': datetime.now(JST).isoformat(), 'detail': str(error)[:160],
                          'changes': command('git', 'status', '--porcelain').splitlines()[:10]})
        raise
    if load(path).get('status') == 'blocked':
        write_json(path, {'status': 'clear', 'checkout': ROOT.name, 'recorded_at': datetime.now(JST).isoformat()})


def attempt(title, action, record_path=None):
    """1件の失敗を記録して先へ進む。成功は True、検査や本番の反映を待っているだけなら None、失敗は False を返す。

    同じ理由の失敗が続けば、手動の対応へ切り替える。切り替えた後も毎回試すため、状況が解ければ次の実行で進む。
    """
    try:
        action()
        return True
    except ERRORS as error:
        reason = f'{type(error).__name__}: {str(error)[:160]}'
        print(f'公開の再開（{title}）を次の実行に続けます。{reason}', file=sys.stderr)
        if record_path and (record := load(record_path)):
            save, detail, before = write_json, f'公開を再開できませんでした（{reason}）。次の実行で続けます。', record.get('check_failures') or {}
            if isinstance(error, Waiting):
                record.pop('check_failures', None)
            elif temporary(error):
                if before.get('count', 0) >= CHECK_LIMIT:
                    detail = record.get('detail')  # 通信の失敗で、手動の対応の案内を消さない。
            else:
                failure = str(error)[:160] or type(error).__name__
                count = before.get('count', 0) + 1 if before.get('reason') == failure else 1
                record['check_failures'] = {'reason': failure, 'count': count}
                if count >= CHECK_LIMIT:
                    detail = f'手動の対応が必要です。「{failure}」が{count}回続きました。'
                    if record.get('pr') and not record.get('mergedAt'):
                        detail += f'{record["pr"]} を直すか、PRを閉じてください。閉じると公開せずに終了し、{after_closing(record)}{HAND_MERGE}'
                if count == CHECK_LIMIT:
                    save = become_manual
            save(record_path, {**record, 'detail': detail, 'failed_at': datetime.now(JST).isoformat()})
        return None if isinstance(error, Waiting) else False


def become_manual(record_path, record):
    """手動の対応へ切り替わったことを、先に残す未同期の印と同じ鍵の中で記録し、管理画面へ送り直す。ほかの処理が同期中なら記録を変えず、次の失敗でもう一度切り替える。"""
    try:
        with exclusive():
            record_sync(ROOT / 'knowledge/local', datetime.now(JST), False)
            write_json(record_path, record)
    except BlockingIOError:
        pass


def prepare_workspace(history):
    """中断した変更を作業場所から退避し、最新のmainへそろえる。進められなかったものを返す。"""
    with exclusive():
        failed = [title for title, action in (('作業場所', lambda: resume_workspace(history)), ('mainとの同期', synchronize))
                  if not attempt(title, action)]
        if not failed:
            settle_pending(history.parent, datetime.now(JST))
    return failed


def merge_publications(history, wait=None):
    """送信した公開を1件ずつ統合・照合し、進められなかったものを返す。"""
    return [path.stem for path in sorted(history.glob('*-daily.json'))
            if not attempt(path.stem, lambda: merge_daily_pr(path, wait), path)]


def resync(history):
    """検索もAIの判断も繰り返さず、保存済みの記録から管理画面への同期だけをやり直す。"""
    from search_cycle import sync_dashboard
    with exclusive():
        # 待つ間にほかの処理が同期を終えていれば、送り直さない。
        if latest_sync(history).get('status') == '失敗' and sync_dashboard(ROOT, history, PRIVATE, ORIGIN, datetime.now(JST))[1] is False:
            raise ValueError('管理画面へ同期できません')


def publishing(wait):
    """公開の再開は同時に1つだけ動かす。検索・評価の排他とは別にし、CIと本番を待つ間も次の検索を始められるようにする。"""
    return acquire(PRIVATE / 'search-cycle', wait, 'publication.lock')


def resume_publications(history):
    """公開の続き。CI・本番の確認を待ち、終わらなければ次の実行に続ける。"""
    with publishing(patience()):
        return [*merge_publications(history), *sync_waiting(history)]


def sync_waiting(history):
    """未同期が残っていれば管理画面へ送り直し、送れなかったものを返す。"""
    if latest_sync(history.parent).get('status') != '失敗' or attempt('管理画面への同期', lambda: resync(history.parent)):
        return []
    return ['管理画面への同期']


def resume_readings(paths, today):
    """読みものの公開の続き。1件の失敗で後の読みものを止めず、失敗したものを返す。統合は1日1本までにし、本番との照合だけなら続ける。"""
    failed = [path.stem for path in paths if (load(path).get('mergedAt') or not article_merged_today(paths, today))
              and attempt(path.stem, lambda: merge_article_pr(path), path) is False]
    return [*failed, *sync_waiting(paths[0].parent)] if paths else failed


def evaluate_round(history, slot):
    """1回分の評価。過去の公開の失敗では止めず、未公開の変更が残るページだけを改善の候補から外す。"""
    try:
        # CIの済んだ公開は先に統合し、同じファイルの更新を重ねない。
        with publishing(0):
            merge_publications(history, GLANCE)
    except BlockingIOError:
        print('公開の続きは、別の処理が進めています。', flush=True)
    prepare_workspace(history)
    prepare_pages()
    subprocess.run([sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'),
                    '--repo-root', str(ROOT), 'search-improve', '--slot', str(slot)], cwd=ROOT, check=True)


def daily_publication(slot=None, *, prepare=False):
    history = ROOT / 'knowledge/local/releases'
    if slot is not None:
        return evaluate_round(history, slot)
    failed = prepare_workspace(history) if prepare else resume_publications(history)
    if failed:
        raise ValueError(f'再開できない公開があります（{"、".join(failed)}）')


def edit_reading(day, vault):
    """編集予定日か、待っている期間があれば、読みものの評価と送信を1回進める。進めたときだけ True。"""
    local, readings = ROOT / 'knowledge/local', article_queue.published_readings(ROOT)
    if not article_queue.work_due(day, local, readings, PRIVATE):
        print('本日は読みものの編集予定日ではありません。')
        return False
    waiting = article_queue.waiting_draft(local, readings, PRIVATE)
    if waiting:
        permitted, detail = included_allowance()
        if not permitted:
            # 利用枠の回復待ちは故障ではない。毎朝の起動を失敗として知らせない。
            article_queue.record_waiting(local, PRIVATE, waiting, detail)
            print(f'{waiting["target"]} の読みもの: {article_queue.WAITING_REVIEW}{detail}')
            return False
    prepare_pages()
    subprocess.run([sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'),
                    '--repo-root', str(ROOT), 'weekly', '--vault', str(vault), '--scheduled'], cwd=ROOT, check=True)
    return True


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vault', type=Path)
    cli.add_argument('--daily', action='store_true', help='日次検索改善の公開を実行する。次の3つから1つを選ぶ')
    step = cli.add_mutually_exclusive_group()
    step.add_argument('--prepare', action='store_true', help='作業場所を整え、最新のmainへそろえる')
    step.add_argument('--slot', type=int, choices=SEARCH_HOURS, help='その回の結果を評価し、採用案を送信する')
    step.add_argument('--recover-only', action='store_true', help='送信した公開のCI・本番の確認を続ける')
    args = cli.parse_args()
    if args.daily != (args.prepare or args.recover_only or args.slot is not None):
        cli.error('--daily は --prepare・--slot・--recover-only のどれか1つと組み合わせてください')
    if not args.daily and args.vault is None:
        cli.error('週次記事にはVaultを指定してください')
    try:
        if args.daily:
            daily_publication(args.slot, prepare=args.prepare)
            return 0
        history = ROOT / 'knowledge/local/releases'
        if failed := prepare_workspace(history):
            raise ValueError(f'読みものの作業場所を整えられません（{"、".join(failed)}）')
        # 前の実行で終わらなかった公開を先に続け、新しい記事と同じ日に重ねて統合しない。
        day = datetime.now(JST).date()
        records = sorted(history.glob('????-??-??.json'))
        failed = resume_readings(records, day)
        if article_merged_today(records, day):
            print('本日の読みものの統合は完了しています。')
        elif edit_reading(day, args.vault):
            today = history / f'{datetime.now(JST).date().isoformat()}.json'
            failed += resume_readings([today] if today.is_file() else [], day)
        if failed:
            raise ValueError(f'終わっていない公開があります（{"、".join(dict.fromkeys(failed))}）')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        if isinstance(error, BlockingIOError) or (isinstance(error, subprocess.CalledProcessError) and error.returncode == 75):
            print('別の処理が実行中のため、次の実行機会に再開します。', file=sys.stderr)
            return 75
        print(f'公開処理を保留しました（{type(error).__name__}）: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
