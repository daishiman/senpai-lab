"""検証済みの自動更新だけを既存CI/CDに渡す。"""

from contextlib import contextmanager, nullcontext
from datetime import datetime
import json
import re
import subprocess

from knowledge import ROOT, HISTORY, save
import owner_interview
import site_text
from operating_schedule import cycle_key

# 既に検収して送信した旧運用のPRは、その時点の承認条件で復旧する。
OWNER_INTERVIEW_SINCE = '2026-12-21'


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=45).rstrip('\n')


SEO_FILE = 'site/src/data/seo-overrides.json'
SITE_FILE = site_text.FILE
# 日次の改善が1回に変えるのは、このどちらか1つだけ。
DAILY_FILES = (SEO_FILE, SITE_FILE)
READINGS_FILE = 'site/src/data/weekly-readings.json'
PUBLIC_FILES = (READINGS_FILE, *DAILY_FILES)
PUBLIC_UPDATE = re.compile(r'^site/src/(?:data/(?:weekly-readings|seo-overrides)\.json|assets/youtube/[A-Za-z0-9_-]{11}\.jpg)$')
TITLES = {'daily': '日次の検索改善', 'weekly': '週次の読みものとサイト改善'}
PR_BODY = '検証済みの公開データを変更しました。CIの合格後にmainへ統合します。'


def _record(path):
    try:
        value = owner_interview.read(path, {})
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def daily_file(record):
    """この公開で変えたファイル。記録がない公開は、検索用の説明文の変更。"""
    file = record.get('file', SEO_FILE)
    if file not in DAILY_FILES:
        raise ValueError('日次公開の対象ファイルではありません')
    return file


def release_files(record):
    """この公開で変えたファイルと、検収したときの版。読みものは、記事と一緒に保存した画像を含む。"""
    if 'files' not in record:
        return {daily_file(record): record.get('blob')}
    files = record['files']
    if not isinstance(files, dict) or not files or not all(PUBLIC_UPDATE.fullmatch(path) for path in files):
        raise ValueError('公開の対象ファイルではありません')
    return files


def approval_of(item):
    """検収した変更と、それを許した承認の版。"""
    return {key: item[key] for key in ('interview_id', 'interview_version', 'output_version') if item.get(key)}


def reviewed_reading(history, text):
    """公開する内容が、検収した読みものと一致する記録。"""
    version = owner_interview.fingerprint(json.loads(text))
    rows = (_record(path) for path in sorted((history / 'readings').glob('*/status.json'), reverse=True))
    if row := next((row for row in rows if row.get('status') == 'updated' and row.get('output_version') == version), None):
        return row
    raise ValueError('検収した読みものと、公開する内容が一致しません')


def require_reviewed_text(root, history, identifier, file, base, text, authorizations=None):
    """その回に検収した版・対象・承認と、公開する内容がすべて一致し、確認なしで公開してよい変更のときに限って通す。"""
    item = _record(history / 'improvements' / identifier / 'status.json')
    original = subprocess.check_output(['git', 'show', f'{base}:{file}'], cwd=root, text=True, timeout=45)
    if (item.get('status') != 'updated' or (file == SITE_FILE) != ('place' in item)
            or item.get('output_version') != owner_interview.fingerprint(json.loads(text)) or not site_text.reviewed(original, text, item)):
        raise ValueError('検収した変更と、公開する内容が一致しません')
    if authorizations and authorizations != {file: approval_of(item)}:
        raise ValueError('検収した変更と、公開の承認が一致しません')
    site_text.require_automatic(item)


PUBLICATION = dict(waiting='公開待ち', verified='本番確認済み', withdrawn='公開せずに終了')
# 統合した後に、別の編集が同じ文を置き換えた公開。
SUPERSEDED = 'superseded'
# 人がコミットを足して統合し、検収した文が本番に載らなかった公開。
MANUAL_MERGE = 'merged_manually'
# 統合された後に、検収した文を公開せずに終えたときの表示。
ENDED = {SUPERSEDED: '後の編集で置き換え', MANUAL_MERGE: '手動で統合'}
# 止まったPRを人が直すときの案内。
HAND_MERGE = 'コミットを足したPRは自動では統合しません。自分で統合すると、検収した文が本番に載れば公開済み、載らなければ「手動で統合」として終わります。'


def _moment(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp.isoformat() if stamp.tzinfo is not None else None


# 公開の再開が同じ理由で続けて失敗し、手動の対応へ切り替える回数。
CHECK_LIMIT = 3


def publication(history, identifier, item):
    """検収して公開用に変えた内容が、本番まで届いたか。画面・方針・通知・反映点・台帳は、この判定だけを使う。

    本番の内容と照合した日時があるときだけ「本番確認済み」とする。確かめた記録がない変更は「公開待ち」のまま残す。
    """
    if item.get('status') != 'updated':
        return None
    record = _record(history / 'releases' / f'{identifier}-daily.json')
    proof = _record(history / 'search-cycle' / 'publication' / f'{identifier}.json')
    verified = _moment(record.get('verified_at')) if record.get('status') == 'published' else None
    body = {}
    if item.get('path') and all(proof.get(key) == item.get(key) for key in ('origin', 'path')):
        proof_at = _moment(proof.get('verified_at'))
        verified = verified or proof_at
        if proof.get('body_fingerprint') and verified == proof_at:
            body = {'body_fingerprint': proof['body_fingerprint']}
    state = 'verified' if verified else 'withdrawn' if record.get('resolution') else 'waiting'
    ended = record['resolution'].get('status') if state == 'withdrawn' else None
    return dict(state=state, label=ENDED.get(ended, PUBLICATION[state]), **(dict(verified_at=verified, **body) if verified else dict()))


def reading_state(record):
    """読みものの公開の状態。verified_at の項目がない統合済みの記録は、本番との照合を始める前に公開を終えたもの。"""
    if record.get('verified_at') or record.get('mergedAt') and 'verified_at' not in record:
        return 'verified'
    return 'withdrawn' if record.get('resolution') else 'waiting'


def reading_publication(history, target, status):
    """検収した読みものが、本番の記事ページまで届いたか。履歴と管理画面は、この判定だけを使う。

    検収した版と許可が一致する公開記録で決める。版か許可の項目がない過去の記録は、公開済みとして読む。
    """
    if status.get('status') != 'updated':
        return None
    rows = [_record(path) for path in sorted((history / 'releases').glob('????-??-??.json'), reverse=True) if path.stem >= target]
    approved = approval_of(status)
    row = next((row for row in rows if (row.get('interview_authorizations') or {}).get(READINGS_FILE) == approved), {})
    past = not row and (not status.get('output_version') or any(
        str(old.get('branch')).startswith('feat/weekly-') and not old.get('interview_authorizations') and reading_state(old) == 'verified' for old in rows))
    state = 'verified' if past else reading_state(row)
    if state == 'withdrawn':
        label = ENDED.get(row['resolution'].get('status'), PUBLICATION[state])
    elif state == 'verified':
        label = '公開済み'
    else:
        label = ('統合済み・本番の確認待ち' if row.get('mergedAt') else '検収済み・統合待ち' if row.get('status') == 'submitted' else '検収済み・送信待ち')
    return {'state': state, 'label': label}


def supplement_closed(history, identifier):
    """この回が反映する、よくある質問の補足の編集候補が、取り下げや原典の変更で終わったか。候補を選ぶときと同じ一覧で確かめる。"""
    from open_items import faq_supplements
    source = _record(history / 'improvements' / identifier / 'status.json').get('baseline') or {}
    keys = ('editorial_observed_on', 'input_version')
    return bool(source.get(keys[0])) and not any(all(row[key] == source.get(key) for key in keys) for row in faq_supplements(history))


def unpublished_paths(history):
    """日次の変更の公開をまだ確かめていないページ。公開されずに終わったと確かめた記録は含めない。"""
    names = [path.name.removesuffix('-daily.json') for path in (history / 'releases').glob('*-daily.json')]
    items = [(name, _record(history / 'improvements' / name / 'status.json')) for name in names]
    return set(item['path'] for name, item in items if item.get('path') and (publication(history, name, item) or dict()).get('state') == 'waiting')


def settle_pending(history, now):
    """コミット前の保留について、未公開の更新が残っていない証拠を追記する。元の保留記録は変えない。"""
    return any([_settle(path, now) for path in sorted((history / 'releases').glob('*.json'))])


def _settle(path, now):
    record = _record(path)
    if record.get('status') not in ('pending', 'preparing') or record.get('resolution'):
        return False
    if record['status'] == 'preparing' and not record.get('checkout'):
        return False  # 準備中の変更がどの作業場所にあるか分からない記録は、残っていないと判断しない。
    # 保留した作業場所そのものを確かめる。記録のない旧形式は、現在の作業場所で確かめる。
    checkout = record.get('checkout') or str(ROOT)
    try:
        base = subprocess.check_output(['git', 'rev-parse', '--verify', 'origin/main'], cwd=checkout, text=True, timeout=15, stderr=subprocess.DEVNULL).strip()
        same = subprocess.run(['git', 'diff', '--quiet', base, '--', *PUBLIC_FILES], cwd=checkout, timeout=15, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    if not same:
        return False
    save(path, {**record, 'resolution': {'status': 'no_unpublished_changes', 'checked_at': now.isoformat(), 'base': base}})
    return True


def clean_start():
    try:
        return command('git', 'branch', '--show-current') == 'main' and not command('git', 'status', '--porcelain')
    except (OSError, subprocess.SubprocessError):
        return False


REPO = 'daishiman/senpai-lab'


def deployment_ready(origin):
    """公開CI/CDが有効で、公開先が対象ドメインと一致するか。"""
    variables = {key: json.loads(command('gh', 'api', f'repos/{REPO}/actions/variables/{key}'))['value']
                 for key in ('SENPAI_DEPLOY_ENABLED', 'SENPAI_SITE_ORIGIN')}
    return variables['SENPAI_DEPLOY_ENABLED'] == 'true' and variables['SENPAI_SITE_ORIGIN'] == origin


def daily_release_path(history, day, slot=None):
    return history / 'releases' / f'{cycle_key(day, slot)}-daily.json'


def release_authorizations(paths, day, identifier=None):
    """実際に公開するJSON全体と、生成・検収時の公開承認を照合する。日次は、その回（identifier）の記録だけを使う。"""
    authorizations = {}
    for path in paths:
        if not path.endswith('.json'):
            continue
        directory = 'readings' if path.endswith('/weekly-readings.json') else 'improvements'
        records = [owner_interview.read(file) for file in sorted((HISTORY / directory).glob(f'{identifier or "*"}/status.json'), reverse=True)]
        if str(day) < OWNER_INTERVIEW_SINCE and not any(row.get('interview_id') for row in records if row.get('status') == 'updated'):
            continue
        output = owner_interview.fingerprint(owner_interview.read(ROOT / path))
        checked = next((row for row in records if row.get('status') == 'updated' and row.get('output_version') == output), None)
        if checked is None or not owner_interview.publication_allowed(HISTORY, checked):
            raise ValueError('変更内容に対応する現在有効な本人確認・公開範囲が必要です')
        authorizations[path] = approval_of(checked)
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
        save(path, {'status': status, 'detail': detail, 'origin': origin, 'date': str(day), **({'checkout': str(ROOT)} if status in ('pending', 'preparing') else {}), **metadata, **extra})
        print(detail)

    if not start_clean:
        record('pending', '公開用mainのクリーンな作業状態を確認待ち。更新はローカルに保存。')
        return
    branch = commit = None
    prepared, committing = {}, False
    try:
        changes = command('git', 'status', '--porcelain', '--untracked-files=all').splitlines()
        if not changes:
            return
        paths = [line[3:] for line in changes if line.startswith((' M ', '?? '))]
        if (len(paths) != len(changes) or (paths not in ([file] for file in DAILY_FILES) if daily else
                not all(PUBLIC_UPDATE.fullmatch(path) for path in paths) or not any(path.endswith('.json') for path in paths))):
            record('pending', '自動更新以外の変更を確認したため配信を保留。')
            return
        head = command('git', 'rev-parse', 'HEAD')
        kind = 'daily' if daily else 'weekly'
        if daily:
            file, = paths
            if file == SITE_FILE:
                metadata['file'] = file
            require_reviewed_text(ROOT, HISTORY, identifier, file, head, (ROOT / file).read_text(encoding='utf-8'))
            prepared = {'blob': command('git', 'hash-object', file)}
        else:
            metadata['files'] = {path: command('git', 'hash-object', path) for path in paths}
        # ここから先で保留しても、次の実行が同じ変更だと確かめて再開できるようにする。
        prepared.update(branch=f'feat/{kind}-{identifier}', base=head)
        remote = command('git', 'remote', 'get-url', 'origin')
        if remote.rstrip('/') not in (f'git@github.com:{REPO}.git', f'https://github.com/{REPO}.git', f'https://github.com/{REPO}'):
            raise ValueError('公開リポジトリが一致しません')
        if not deployment_ready(origin):
            record('pending', '公開CI/CD・独自ドメインの接続待ち。', **prepared)
            return
        if command('git', 'ls-remote', 'origin', 'refs/heads/main').split()[0] != head:
            record('pending', '公開mainとの同期が必要です。', **prepared)
            return
        digest = command('node', str(ROOT / 'site/scripts/build-fingerprint.mjs'))
        if json.loads((ROOT / 'site/dist/build-info.json').read_text())['sourceFingerprint'] != digest:
            raise ValueError('検査済みビルドのソースが一致しません')
        try:
            authorizations = release_authorizations(paths, day, identifier if daily else None)
        except ValueError:
            record('pending', '本人ヒアリング・現在有効な公開範囲の確認待ち。', **prepared)
            return
        if authorizations:
            metadata['interview_authorizations'] = authorizations
        branch, title = prepared['branch'], TITLES[kind]
        committing = True
        record('preparing', '検収済みの変更を記録しました。コミットを準備します。', **prepared)
        subprocess.run(['git', 'switch', '-c', branch], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'add', '--', *paths], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'commit', '-m', f'{title}を反映'], cwd=ROOT, check=True, timeout=60)
        commit = command('git', 'rev-parse', 'HEAD')
        record('awaiting_push', '検証済みの更新を機能ブランチにコミットしました。', commit=commit, branch=branch)
        if daily and supplement_closed(HISTORY, identifier):
            raise ValueError('編集候補が終わったため送信しません')  # 公開の再開が、公開せずに終えたことを記録する。
        with release_authorization_guard(HISTORY, metadata, day, paths):
            subprocess.run(['git', 'push', '-u', 'origin', branch], cwd=ROOT, check=True, timeout=60)
            pr = command('gh', 'pr', 'create', '--repo', REPO, '--base', 'main', '--head', branch,
                         '--title', title, '--body', PR_BODY)
        subprocess.run(['git', 'switch', 'main'], cwd=ROOT, check=True, timeout=15)
        record('submitted', '検証済みの更新をPRに送信しました。CIが合格したmainの配信結果を監視します。', commit=commit, branch=branch, pr=pr)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        if commit and branch:
            record('awaiting_push', f'変更の送信を再試行待ち（{type(error).__name__}）', commit=commit, branch=branch)
            if command('git', 'branch', '--show-current') == branch and not command('git', 'status', '--porcelain'):
                subprocess.run(['git', 'switch', 'main'], cwd=ROOT, check=True, timeout=15)
        elif committing:
            record('preparing', f'コミットを再試行待ち（{type(error).__name__}）', **prepared)
        else:
            record('pending', f'配信処理の確認待ち（{type(error).__name__}）。Gitの作業状態を保持。', **prepared)
