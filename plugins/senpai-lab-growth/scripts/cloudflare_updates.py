"""Cloudflareの公開RSS・公式仕様書を読み取り、差分と導入判断を既存の日次記録に残す。"""

from concurrent.futures import ThreadPoolExecutor
from difflib import unified_diff
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import fcntl
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree


SOURCES = Path(__file__).resolve().parents[1] / 'references/cloudflare-sources.json'
OFFICIAL_HOSTS = {'developers.cloudflare.com', 'www.cloudflare.com'}
MAX_BYTES = 12 * 1024 * 1024
# この日以降の採否は、CodexとClaude Codeの両方の判断を完了条件にする。
BOTH_REVIEWERS_SINCE = date(2026, 12, 24)


def read_json(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def official(url):
    parsed = urlsplit(url)
    return parsed.scheme == 'https' and parsed.hostname in OFFICIAL_HOSTS and not parsed.username and not parsed.password


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not official(newurl):
            raise ValueError('公式ドメイン以外へ転送された')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class DescriptionText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data.strip())


def rss_entries(raw):
    channel = ElementTree.fromstring(raw).find('channel')
    if channel is None:
        raise ValueError('RSS channelが見つからない')
    entries = {}
    for item in channel.findall('item'):
        url = item.findtext('link', '').strip()
        key = item.findtext('guid', '').strip() or url
        title = item.findtext('title', '').strip()
        if not key or not official(url) or not title:
            continue
        description = DescriptionText()
        description.feed(item.findtext('description', ''))
        entries[key] = {'title': title, 'url': url, 'published_at': item.findtext('pubDate', ''),
                        'description': ' '.join(' '.join(description.parts).split()),
                        'categories': sorted(node.text or '' for node in item.findall('category'))}
    if channel.findall('item') and not entries:
        raise ValueError('公式RSS項目を解析できない')
    return entries


def document_text(raw, content_type):
    if 'text/markdown' not in content_type:
        raise ValueError('公式Markdown応答を取得できない')
    content = raw.decode('utf-8').replace('\r\n', '\n')
    # 配信メタデータは変化しやすいため、仕様・料金の本文を比較する。
    if content.startswith('---\n'):
        _, marker, content = content[4:].partition('\n---\n')
        if not marker:
            raise ValueError('Markdownの先頭メタデータが不正')
    content = '\n'.join(line.rstrip() for line in content.splitlines()).strip()
    if not content:
        raise ValueError('公式仕様の本文が空')
    return content


def fetch(source, previous):
    if not official(source['url']):
        raise ValueError('公式URL以外は取得できない')
    headers = {'Accept': 'text/markdown, text/html, application/rss+xml',
               'User-Agent': 'senpai-lab-growth/1.6 (+public Cloudflare documentation monitor)'}
    if previous.get('url') == source['url']:
        for key, header in [('etag', 'If-None-Match'), ('last_modified', 'If-Modified-Since')]:
            if previous.get(key):
                headers[header] = previous[key]
    try:
        with build_opener(OfficialRedirect()).open(Request(source['url'], headers=headers), timeout=15) as response:
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError('取得上限を超えた')
            data = rss_entries(raw) if source['kind'] == 'rss' else document_text(raw, response.headers.get('Content-Type', ''))
            return data, {'etag': response.headers.get('ETag'), 'last_modified': response.headers.get('Last-Modified')}
    except HTTPError as error:
        if error.code == 304 and previous.get('digest'):
            return None, {}
        raise


def put_json(path, data, writer):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    writer(path, data)


def record_change(folder, source, area, event, now, writer):
    identifier = digest([source['id'], now.date().isoformat(), event])[:24]
    path = folder / 'changes' / f'{identifier}.json'
    if not path.exists():
        put_json(path, {'id': identifier, 'source_id': source['id'], 'source_url': source['url'],
                        'detected_at': now.isoformat(), 'area': source['area'], 'decision': '未判定',
                        'cost_access_check': area['cost_access'], 'verification': area['verification'],
                        **event}, writer)
    return identifier


# 公式サンプルの compatibility_date は取得日のUTC日付へ自動更新される場合がある。
# 日付の明示的な仕様変更や任意の日付は除外せず、原文・取得記録もそのまま保存する。
EXAMPLE_COMPATIBILITY_DATE = re.compile(
    r"(?P<prefix>(?:[\"']compatibility_date[\"']|\bcompatibility_date\b|\bcompatibilityDate\b)\s*[:=]\s*)(?P<quote>[\"'])(?P<date>\d{4}-\d{2}-\d{2})(?P=quote)"
)


def example_template(entry, checked_at):
    """取得日と一致する日付だけを正規化した公式RSS本文の識別値。"""
    if not isinstance(entry, dict) or not isinstance(entry.get('description'), str):
        return None
    try:
        observed = datetime.fromisoformat(checked_at)
        if observed.tzinfo is None:
            return None
        day = observed.astimezone(timezone.utc).date().isoformat()
    except (TypeError, ValueError):
        return None
    text = entry['description']
    if not any(match['date'] == day for match in EXAMPLE_COMPATIBILITY_DATE.finditer(text)):
        return None
    normalized = EXAMPLE_COMPATIBILITY_DATE.sub(
        lambda match: (match['prefix'] + match['quote'] + '<取得日>' + match['quote']
                       if match['date'] == day else match[0]), text)
    return digest({**entry, 'description': normalized})


def example_date_refresh(before, after, before_times, after_at, reviewed_templates):
    """以前に原文を照合した同一のサンプルだけを除外する。新しい本文は要確認。"""
    if before == after:
        return False
    new = example_template(after, after_at)
    if not new or reviewed_templates.get(new) != after.get('url'):
        return False
    return any(example_template(before, checked_at) == new for checked_at in before_times)


def capture_source(folder, source, area, previous, now, writer, result):
    data, headers = result
    checked = {'id': source['id'], 'url': source['url'], 'kind': source['kind'], 'checked_at': now.isoformat()}
    if data is None:
        return {**previous, **checked}, {**checked, 'status': 'unchanged', 'digest': previous['digest'], 'snapshot': previous['snapshot'], 'changes': []}
    current_digest = digest(data)
    snapshot = f"sources/{source['id']}/{current_digest}.json"
    target = folder / snapshot
    if not target.exists():
        put_json(target, {**checked, 'digest': current_digest, 'data': data}, writer)
    current = {**checked, **headers, 'digest': current_digest, 'snapshot': snapshot, 'body_checked_at': now.isoformat()}
    same_source = previous.get('url') == source['url']
    had_baseline = same_source and bool(previous.get('digest'))
    changed = had_baseline and previous['digest'] != current_digest
    events = []
    example_date_only = 0
    if source['kind'] == 'rss':
        seen = dict(previous.get('seen', {})) if had_baseline else {}
        # 以前の原文自体から判定する。消えた項目の再登場や欠損は例外扱いせず確認対象にする。
        old_snapshot = read_json(folder / previous['snapshot'], {}) if changed and previous.get('snapshot') else {}
        old_snapshot = old_snapshot if isinstance(old_snapshot, dict) else {}
        old_entries = old_snapshot.get('data', {})
        for key, entry in data.items():
            entry_digest = digest(entry)
            if had_baseline and seen.get(key) != entry_digest:
                old_entry = old_entries.get(key) if isinstance(old_entries, dict) else None
                if (old_entry is not None and seen.get(key) == digest(old_entry)
                        and example_date_refresh(old_entry, entry,
                                                 (previous.get('body_checked_at'), old_snapshot.get('checked_at')),
                                                 now.isoformat(), source.get('reviewed_example_templates', {}))):
                    example_date_only += 1
                else:
                    events.append({'type': 'rss-edited' if key in seen else 'rss-new', 'entry': entry,
                                   'previous_entry_digest': seen.get(key), 'entry_digest': entry_digest,
                                   'previous_snapshot': previous.get('snapshot'), 'snapshot': snapshot})
            seen[key] = entry_digest
        current['seen'] = seen
    elif changed or not had_baseline:
        old_text = read_json(folder / previous['snapshot'], {})['data'] if changed else ''
        diff = list(unified_diff(old_text.splitlines(), data.splitlines(), lineterm='')) if changed else []
        events.append({'type': 'document-changed' if changed else 'document-baseline',
                       'previous_snapshot': previous.get('snapshot') if had_baseline else None, 'snapshot': snapshot,
                       'diff': diff[:200], 'diff_truncated': len(diff) > 200})
    changes = [record_change(folder, source, area, event, now, writer) for event in events]
    status = 'changed' if changed else 'unchanged' if had_baseline else 'baseline'
    return current, {**checked, 'status': status, 'digest': current_digest, 'snapshot': snapshot, 'changes': changes,
                     **({'example_date_only': example_date_only} if example_date_only else {})}


def has_evidence(value):
    return isinstance(value, str) and bool(value.strip())


def reviewed_by_both(decision):
    """両AIでの判断を必須にした日以降は、それぞれの結論と根拠がそろった判断だけを完了にする。"""
    try:
        if date.fromisoformat(str(decision['reviewed_at'])[:10]) < BOTH_REVIEWERS_SINCE:
            return True
    except ValueError:
        pass  # 日付を確認できない判断を、開始日より前の記録とみなさない。
    reviewers = decision.get('reviewers')
    accepted = {'not-applicable'} if decision['state'] == 'not-applicable' else {'adopt', 'verified'}
    return isinstance(reviewers, dict) and all(
        isinstance(entry := reviewers.get(name), dict) and entry.get('verdict') in accepted and has_evidence(entry.get('evidence'))
        for name in ('codex', 'claude'))


def decision_complete(decision):
    if not isinstance(decision, dict) or decision.get('state') not in {'verified', 'not-applicable'}:
        return False
    required = ('reviewed_at', 'reason', 'cost_evidence', 'access_evidence')
    if not all(has_evidence(decision.get(key)) for key in required) or not reviewed_by_both(decision):
        return False
    if decision['state'] == 'verified':
        if not has_evidence(decision.get('applied_version')):
            return False
        verification = decision.get('verification')
        return isinstance(verification, list) and bool(verification) and all(
            isinstance(item, dict) and item.get('result') == 'pass' and has_evidence(item.get('evidence')) for item in verification)
    return True


def pending_changes(folder):
    pending = []
    for path in sorted((folder / 'changes').glob('*.json')):
        entry = read_json(path, {})
        decision = read_json(folder / 'decisions' / path.name, {})
        if not decision_complete(decision):
            pending.append({'id': entry['id'], 'source_id': entry['source_id'], 'source_url': entry['source_url'],
                            'type': entry['type'], 'detected_at': entry['detected_at'],
                            'title': entry.get('entry', {}).get('title', entry['source_id']),
                            'decision': decision.get('state', 'pending')})
    return sorted(pending, key=lambda item: (item['detected_at'], item['id']), reverse=True)


def capture(history, now, writer, *, force=False, fetcher=fetch):
    """毎日１回の取得。失敗したソースは既存の成功記録を保持し翌回に再試行する。"""
    folder = history / 'cloudflare-updates'
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    configuration = read_json(SOURCES, {})
    with (folder / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous_report = read_json(folder / 'latest.json', {})
        if (not force and previous_report.get('date') == now.date().isoformat()
                and previous_report.get('status') == 'ok'
                and {item['id']: item['url'] for item in previous_report['sources']} ==
                {item['id']: item['url'] for item in configuration['sources']}):
            return {**previous_report, 'pending': pending_changes(folder)}
        state = read_json(folder / 'state.json', {})
        sources = configuration['sources']
        reports = []
        with ThreadPoolExecutor(max_workers=4) as executor:
            tasks = {source['id']: executor.submit(fetcher, source, state.get(source['id'], {})) for source in sources}
            for source in sources:
                previous = state.get(source['id'], {})
                identifier = source['id']
                try:
                    current, report = capture_source(folder, source, configuration['areas'][source['area']], previous, now, writer, tasks[identifier].result())
                    state[identifier] = current
                    reports.append(report)
                except (OSError, URLError, ValueError, ElementTree.ParseError) as error:
                    reports.append({'id': identifier, 'url': source['url'], 'checked_at': now.isoformat(), 'status': 'error',
                                    'error': str(error)[:500], 'last_success_at': previous.get('checked_at'),
                                    'snapshot': previous.get('snapshot')})
        errors = sum(report['status'] == 'error' for report in reports)
        summary = {'date': now.date().isoformat(), 'checked_at': now.isoformat(),
                   'status': 'error' if errors == len(reports) else 'partial' if errors else 'ok',
                   'source_count': len(reports), 'errors': errors, 'changed': sum(report['status'] == 'changed' for report in reports),
                   'sources': reports, 'pending': pending_changes(folder)}
        # 先に差分・成功時の状態を確定する。途中終了しても差分は再取得時に重複しない。
        put_json(folder / 'runs' / f'{now:%Y%m%d-%H%M%S-%f}.json', summary, writer)
        put_json(folder / 'state.json', state, writer)
        put_json(folder / 'latest.json', summary, writer)
        return summary


def latest(history):
    folder = history / 'cloudflare-updates'
    report = read_json(folder / 'latest.json', None)
    if not report:
        return None
    return {**report, 'pending': pending_changes(folder), 'remote_import': read_json(folder / 'remote-import.json', None)}


def prior_ai_reviews(history):
    """公式差分IDに対応づけられた過去のAI判断を識別する。判断本文や非公開データは渡さない。"""
    reviews = {}
    for path in sorted((history / 'insights').glob('????-??-??/ai.json'), reverse=True):
        try:
            recorded = read_json(path, {})
            if recorded.get('status') != 'generated':
                continue
            for item in recorded.get('cloudflare_review', []):
                if item.get('decision') not in {'review-code', 'verify-conditions', 'no-change'}:
                    continue
                reviews.setdefault(item['id'], {'week': path.parent.name, 'decision': item['decision']})
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return reviews


def published_order(item):
    try:
        return parsedate_to_datetime(item.get('published_at', '')).timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0


def attempts_path(history):
    return history / 'cloudflare-updates' / 'review-attempts.json'


def record_attempts(history, identifiers, now, writer):
    """両AIへ判断を求めた時刻を残す。判断待ちでなくなった項目の記録は持ち続けない。"""
    path = attempts_path(history)
    waiting = {item['id'] for item in (latest(history) or {}).get('pending', []) if item['decision'] == 'pending'}
    kept = {key: value for key, value in read_json(path, {}).items() if key in waiting}
    put_json(path, {**kept, **dict.fromkeys(identifiers, now.isoformat())}, writer)


def review_context(history, *, prefer_code_reviews=False, undecided=False):
    """隔離レビューには公式情報の差分だけを渡し、ローカルの判断や設定値を渡さない。"""
    folder = history / 'cloudflare-updates'
    report = latest(history)
    if not report:
        return {'status': 'not-collected', 'changes': []}
    reviews = prior_ai_reviews(history)
    changes = []
    # 判断待ちだけを求められたときは、判断済みで適用待ちの項目に件数の枠を使わせない。
    attempts = read_json(attempts_path(history), {}) if undecided else {}
    pending = sorted((item for item in report['pending'] if not undecided or item['decision'] == 'pending'), key=lambda item: (
        # 前に求めた判断がそろわなかった項目は後ろへ回し、まだ判断していない項目から進める。
        attempts.get(item['id'], ''),
        not (prefer_code_reviews and reviews.get(item['id'], {}).get('decision') == 'review-code'),
        reviews.get(item['id'], {}).get('week', ''),
        item['type'] == 'document-baseline',
    ))
    for item in pending[:30]:
        event = read_json(folder / 'changes' / f"{item['id']}.json", {})
        excerpt = event.get('entry', {}).get('description') or '\n'.join(event.get('diff', []))
        if event.get('type') in ('document-baseline', 'historical-observation'):
            snapshot = read_json(folder / event['snapshot'], {})
            data = snapshot.get('data', '')
            if isinstance(data, str):
                excerpt = data[:1200]
            else:
                entries = sorted(data.values(), key=published_order, reverse=True)[:3]
                excerpt = '\n'.join(f'{item["title"]}｜{item.get("description", "")}' for item in entries)[:1200]
        changes.append({key: item[key] for key in ('id', 'source_id', 'source_url', 'type', 'detected_at', 'title', 'decision')}
                       | {'official_excerpt': excerpt[:1200], 'verification': event.get('verification', []),
                          'previous_ai_review': reviews.get(item['id'])})
    remote = report.get('remote_import') or {}
    return {'status': report['status'], 'checked_at': report['checked_at'], 'errors': report['errors'],
            'remote_import': {key: remote[key] for key in ('status', 'checked_at', 'errors', 'source_errors') if key in remote},
            'pending_count': len(report['pending']), 'deferred_count': sum(item.get('decision') == 'defer' for item in report['pending']), 'changes': changes}


def render(report, now):
    if not report:
        return 'Cloudflare公式情報: 未取得（日次収集または cloudflare で開始）'
    age = (now.date() - now.fromisoformat(report['checked_at']).date()).days
    pending = report['pending']
    status = {'ok': '正常', 'partial': '一部取得失敗', 'error': '取得失敗'}[report['status']]
    lines = [f"Cloudflare公式情報: {status}・{report['checked_at']}・{report['source_count']}件確認・失敗{report['errors']}件・変更{report['changed']}件・要再評価{len(pending)}件"
             + ('（取得から2日以上経過）' if age >= 2 else ''),
             '  根拠: knowledge/local/cloudflare-updates/latest.json']
    for item in pending[:5]:
        lines.append(f"  要再評価 {item['id']} {item['title']} [{item['decision']}] {item['source_url']}")
    if len(pending) > 5:
        lines.append('  残りの要再評価項目は changes/ と decisions/ に記録')
    if remote := report.get('remote_import'):
        lines.append(f'  非公開D1取込: {remote["status"]}・確認 {remote["checked_at"]}・取込 {remote["imported"]}件・保留 {len(remote.get("failed", {}))}件・公式取得失敗観測 {remote.get("source_errors", 0)}件')
    return '\n'.join(lines)
