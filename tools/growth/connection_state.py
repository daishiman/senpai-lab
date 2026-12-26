"""検索媒体ごとの接続状態を、実際の観測結果だけから記録する。

保存するのは状態・理由の種類・確認時刻・必要な操作だけ。Cookie・トークン・アカウント名・画面本文は保存しない。
ChatGPT・Gemini・Claude・Grok は仕事用Chromeのログイン状態で観測し、ログインが切れたときだけ本人へ再ログインを案内する。
Google検索・Google AIモード・Bing はログインなしで行う。ログインを求められても入らず、未取得として残し、ログインの依頼もしない。
"""
from datetime import datetime, timedelta
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from monitor_common import JST, write_json
from chrome_observation import UNREACHABLE, STALE_EXTENSION
from operating_schedule import OBSERVATION_LIMIT, google_conditions, search_hours

FILE = 'connections.json'
CLEAN_BROWSER = ('google', 'google-local', 'bing')
# 本人の操作か設定変更がなければ、同じ回に繰り返しても解消しない理由。
LIMITED = ('login', 'signed-out', 'bot-check', 'quota', 'config', 'held')
LABELS = {'chrome-unavailable': '仕事用Chromeに未接続',
          'login': 'ログイン切れ', 'signed-out': 'ログインなしでは確認できない', 'bot-check': '検索サービスの本人確認', 'quota': '利用枠の上限', 'config': '接続設定の不足',
          'answer': '回答・出典の表示を確認できない', 'temporary': '一時的な接続失敗', 'error': '処理の失敗', 'held': '確認を保留'}
# 仕事用Chromeのログイン状態で観測する媒体。search_rounds.py の SIGNED_IN_PROVIDERS と同じにする。
SITES = {'chatgpt-web': 'ChatGPT', 'gemini-web': 'Gemini', 'claude-web': 'Claude', 'grok-web': 'Grok'}
# 観測をやめた媒体。過去の記録は残し、接続状態と必要な操作の案内からは外す（2026-12-24、本人の指示）。
# アカウントで動くコマンドは、利用者が見るWeb画面と条件が違うため観測に使わない。
RETIRED = ('google-signed-in', 'copilot-web', 'claude', 'codex', 'grok', 'gemini', 'web')
# 拡張機能（worker.js）が返す文言と、従来の画面で取り直したときに理由へ添える文言。許可済みの利用者へ同じ操作を求めない。
INCOGNITO_WAIT = 'シークレット許可の設定待ち'
INCOGNITO_OFF = '（検索観測のシークレット許可がオフ）'
ALLOW_INCOGNITO = '仕事用Chromeの検索観測の拡張機能で「シークレット モードでの実行を許可する」をオンにする'
SIGNED_OUT_UNCONFIRMED = '未ログインの画面を確認できない'
HELD = '接続設定の不足のため、本日は再確認しません'


def chrome_unavailable(reason):
    # 版の違いを示す補足だけを許す。質問の途中で切れた場合は送信済みの可能性がある。
    return reason in (UNREACHABLE, f'{UNREACHABLE}（{STALE_EXTENSION}）')


def classify(reason, provider=None):
    """失敗理由の文章を、次に取る行動が決まる種類へまとめる。"""
    if not isinstance(reason, str) or not reason:
        return 'error'
    def has(*words):
        return any(word in reason for word in words)
    if has(HELD, '同日の追加検索を保留', '今回の未取得として記録'):
        return 'held'
    if chrome_unavailable(reason):
        return 'chrome-unavailable'
    if has('実行時間上限', '制限時間', '検索期限を超過', '中断', '接続を確認できません', 'ブラウザ接続', '検索環境を確認できません', '専用Chromeが開いています'):
        return 'temporary'
    if has('Cloud プロジェクト', 'Cloudプロジェクト', '設定待ち', '未接続'):
        return 'config'
    if has('利用枠', '上限'):
        return 'quota'
    # 「ログインまたは本人確認」は区別できない。Google検索・Bingはログインを求めないので本人確認とみなす。
    if has('ログインまたは') and has('本人確認') and provider in CLEAN_BROWSER:
        return 'bot-check'
    if has(SIGNED_OUT_UNCONFIRMED, '許可外の画面', 'アカウント照合未確認', 'ログイン', 'サインイン', '認証'):
        return 'login' if provider in SITES else 'signed-out'
    if has('本人確認', 'アクセス制限'):
        return 'bot-check'
    if has('回答完了', '回答本文', '出典URL', '引用元URL', '検索表示', '結果リンク', '検索結果を取得できません', '位置', 'サイト名を読めない'):
        return 'answer'
    return 'error'


def limited(reason, provider=None):
    return classify(reason, provider) in LIMITED


def retry_available(status):
    """現行の時間帯に未取得分を取り直す条件。台帳と定期処理で共有する。"""
    if not status:
        return True
    if status.get('attempt_count', 1) >= OBSERVATION_LIMIT:
        return False
    if status.get('status') == 'running':
        return True
    failures = status.get('failures', {})
    return status.get('status') == 'partial' and (not failures or any(
        not limited(reason, re.sub(r'-[QS]\d+$', '', key)) for key, reason in failures.items()))


def provider_reason(failures, provider):
    """「媒体」または「媒体-質問ID」のキーから、その媒体の理由だけを取り出す。"""
    pattern = re.compile(rf'{re.escape(provider)}(?:-[QS]\d+)?')
    return next((str(reason) for key, reason in failures.items() if pattern.fullmatch(key)), None)


def required_action(provider, code, reason=''):
    """本人にしかできない操作だけを返す。待てば解消するものと、ログインなしで行う検索には操作を求めない。"""
    if code == 'chrome-unavailable':
        if STALE_EXTENSION in reason:
            return STALE_EXTENSION
        return '仕事用Chromeを開き、検索観測の拡張機能が有効か確認する'
    if code == 'login' and provider in SITES:
        return f'仕事用Chrome（senpai-lab.com）で{SITES[provider]}にログインする'
    if code == 'bot-check' and provider in SITES:
        return f'仕事用Chrome（senpai-lab.com）で{SITES[provider]}を開き、表示された本人確認を済ませる'
    # 未ログインの検索で出た本人確認は、本人が解除しても次の新しい画面へ引き継がれない。操作は求めず、次の回で確かめる。
    if code == 'bot-check' and provider == 'google-local' and INCOGNITO_OFF in (reason or ''):
        return ALLOW_INCOGNITO
    if code == 'config' and INCOGNITO_WAIT in (reason or ''):
        return ALLOW_INCOGNITO
    if code == 'config':
        return '検索観測の接続設定を確認する'
    return None


def next_probe(now, code, provider=None):
    """次に実際の検索で確かめる時刻。設定不足は翌日、Googleはその条件を行う回、ほかは次の定点。"""
    def hours(day):
        if provider in ('google', 'google-local'):
            return tuple(hour for hour in search_hours(day) if provider in google_conditions(day, hour)) or search_hours(day)
        return search_hours(day)

    if not search_hours(now.date() + timedelta(days=1)):
        return None
    slots = [now.replace(hour=hour, minute=0, second=0, microsecond=0) for hour in hours(now.date())]
    tomorrow = now + timedelta(days=1)
    first = tomorrow.replace(hour=hours(tomorrow.date())[0], minute=0, second=0, microsecond=0)
    if code == 'config':
        return first
    return next((at for at in slots if at > now), first)


def moment(value):
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=JST)


def derive(runs, previous=None):
    """定点記録の新しい順に見て、媒体ごとの現在の状態と最後に成功した時刻を決める。"""
    result = {name: dict(row) for name, row in (previous or {}).items() if name not in RETIRED}
    for run in sorted(runs, key=lambda row: (row['date'], row['slot'])):
        at = run.get('finished_at')
        if not at:
            continue
        for row in run['providers']:
            provider, planned, observed = row['provider'], row.get('planned') or 0, row.get('observed') or 0
            before = result.get(provider, {})
            if provider in RETIRED or not planned or (before.get('checked_at') or '') > at:
                continue
            reason = provider_reason(run.get('failures') or {}, provider)
            code = classify(reason, provider) if reason else None
            if code == 'held' and before.get('reason_code'):
                continue  # 保留した回は実際に確かめていない。前回の確認結果を保つ。
            if observed >= planned:
                code = None
            elif code is None:
                code = 'answer'
            checked = moment(at)
            probe = next_probe(checked, code, provider) if checked else None
            result[provider] = {
                'state': 'ok' if code is None else 'partial' if observed else 'blocked',
                'reason_code': code, 'reason': LABELS.get(code), 'checked_at': at,
                'last_success_at': at if observed else before.get('last_success_at'),
                'observed': observed, 'planned': planned, 'required_action': required_action(provider, code, reason),
                'next_probe_at': probe.isoformat() if probe else None}
    return result


def load(history):
    from search_rounds import read
    saved = read(Path(history) / 'search-cycle' / FILE, {}) or {}
    return saved.get('providers', {}) if isinstance(saved, dict) and isinstance(saved.get('providers'), dict) else {}


def update(history, runs, now):
    providers = derive(runs, load(history))
    path = Path(history) / 'search-cycle' / FILE
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(path, {'updated_at': now.isoformat(), 'providers': providers})
    return providers
