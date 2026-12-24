#!/usr/bin/env python3
"""ChromeでGoogle検索・サブスクのWebアプリの公開検索を観測する。"""
import argparse
import base64
import binascii
from datetime import datetime
import json
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlencode, urlsplit, parse_qs
from zoneinfo import ZoneInfo

from search_rounds import web_result, tokyo_location_proof, local_location_proof, TOKYO_CITY, DEVICE_LOCATION
from aio調査 import BUYER_QUESTION_IDS, BUYER_INSTRUCTIONS
from aio_quality import unresolved_link
from monitor_common import write_json
from chrome_observation import run_request
import connection_state

JST = ZoneInfo('Asia/Tokyo')
APPS = {
    'claude-web': ('https://claude.ai/new', '[data-testid="assistant-message"], [data-is-streaming="false"] .standard-markdown, .font-claude-message'),
    'gemini-web': ('https://gemini.google.com/app', 'model-response, [data-test-id="model-response"]'),
    'chatgpt-web': ('https://chatgpt.com/', '[data-message-author-role="assistant"]'),
    'grok-web': ('https://grok.com/', '[data-message-author-role="assistant"], .response-content-markdown, [data-testid="assistant-message"]'),
    'copilot-web': ('https://copilot.com/', '[data-content="ai-message"], [data-message-author-role="assistant"], [data-testid="assistant-message"], [data-testid="copilot-response"], cib-message-group[source="bot"]'),
}
SEARCH_MARK = re.compile(r'Web検索|ウェブ検索|検索しました|検索したサイト|サイトを検索|検索結果|[0-9]+\s*(?:websites|sites|件のサイト|サイト)|Searched the web|Web search|Search results|[Ss]ources|[Cc]itations|出典|ソース')
CHALLENGE_MARK = re.compile(r'/sorry/|challenge', re.I)
LOGIN_MARK = re.compile(r'accounts\.google\.com|/login|/signin|/auth/login', re.I)
WEB_UI_PROVIDERS = ('google-local', 'google', 'bing')
COPILOT_HOSTS = ('copilot.com', 'copilot.microsoft.com')
COPILOT_CITATION = '[data-testid*="citation" i], [data-testid*="source" i], [aria-label*="citation" i], [aria-label*="source" i], [aria-label*="出典"], [aria-label*="引用"]'
PROMPT = 'Web検索を実際に実行し、質問に合う候補と、根拠になる参照先の直接URLを示してください。確認できない項目は未確認としてください。\n'
TOKYO_GEOLOCATION = {'latitude': 35.689487, 'longitude': 139.691706}
# 仕事用Chromeのシークレットウィンドウで行うGoogle検索。場所の指定なしと東京指定の2通り。
GOOGLE_INCOGNITO = {'google-local': 'google-incognito', 'google': 'google-incognito-tokyo'}
GOOGLE_INCOGNITO_SECONDS = {'google-incognito': 30, 'google-incognito-tokyo': 40}
GOOGLE_FOOTER = 'footer, [role="contentinfo"], #fbar'
LOCAL_LOCATION_UNCONFIRMED = '位置指定なしのGoogle検索で現在地表示を確認できません'
LOCATION_UPDATE = re.compile(r'^(?:現在地を更新|現在の位置を更新|正確な(?:現在地|位置情報)を使用(?:する)?|Update location|Use precise location)$', re.I)


def timestamp():
    return datetime.now(JST).isoformat()


def direct_url(url):
    try:
        parts = urlsplit(url)
    except (ValueError, TypeError, AttributeError):
        return ''
    if (parts.hostname or '').endswith('google.com') and parts.path == '/url':
        return parse_qs(parts.query).get('q', parse_qs(parts.query).get('url', ['']))[0]
    if parts.hostname in ('bing.com', 'www.bing.com') and parts.path == '/ck/a':
        encoded = parse_qs(parts.query).get('u', [''])[0]
        if encoded.startswith('a1'):
            try:
                value = encoded[2:]
                direct = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)).decode('utf-8')
                target = urlsplit(direct)
                return direct if target.scheme in ('https', 'http') and target.hostname else ''
            except (ValueError, UnicodeError, binascii.Error):
                return ''
        return ''
    return url


# 検索結果で、サイト名のあとに「 · 投稿者名」が続くサービス。ここにない名前は推測せず、判定できない結果として残す。
SERVICE_SITES = {'youtube': 'www.youtube.com', 'facebook': 'www.facebook.com', 'instagram': 'www.instagram.com', 'tiktok': 'www.tiktok.com',
                 'linkedin': 'www.linkedin.com', 'x': 'x.com', 'twitter': 'x.com', 'threads': 'www.threads.com', 'reddit': 'www.reddit.com', 'note': 'note.com'}
SITE_NAME = re.compile(r'(?:https?://)?((?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_][\w-]*)(?::\d{1,5})?/?', re.I)


def google_link(item):
    """中継URLは開かず、同じ結果に表示されたサイト名で置き換える。下層ページは表示名だけでは特定しない。"""
    url = direct_url(item['url']) or item['url']
    if not unresolved_link(url):
        return {'url': url, 'title': item.get('title', '')}
    site, name = (' '.join(item[key].split()) if isinstance(item.get(key), str) else '' for key in ('site', 'name'))
    host, _, page = (part.strip() for part in site.partition('›'))
    named = SITE_NAME.fullmatch(host)
    if named:
        host = named[1].lower()
    else:
        # 投稿の結果は「Instagram · 投稿者名」と表示され、サイト名の欄には評価数や日付だけが入ることがある。
        host = next((known for text in (site, name) if (known := SERVICE_SITES.get(text.partition('·')[0].strip().lower()))), None)
        page = True
    if not host:
        # 判定できなかった表示名は、次の改善で確かめられるように記録へ残す。
        return {'url': url, 'title': item.get('title', ''), 'site_label': f'{name}｜{site}' if name else site}
    return {'url': f'https://{host}/', 'title': item.get('title', ''), 'link': url, **({'page_confirmed': False} if page else {})}


def external_copilot_links(links):
    result = []
    for url in links:
        try:
            direct = direct_url(url)
            parts = urlsplit(direct)
            if (parts.scheme in ('https', 'http') and parts.hostname
                    and parts.hostname not in (*COPILOT_HOSTS, 'bing.com', 'www.bing.com', 'login.live.com')):
                result.append(direct)
        except (ValueError, TypeError, AttributeError):
            continue
    return result


def browser_blocked(page):
    if CHALLENGE_MARK.search(page.url):
        return '検索サービスが本人確認またはアクセス制限を要求しています'
    if LOGIN_MARK.search(page.url):
        return 'ログイン画面に移動しました。再ログインが必要です'
    title = page.title()
    if re.search(r'Google.*(確認|異常なトラフィック)|Just a moment|Access denied|Verify you are human', title, re.I):
        return '検索サービスが本人確認またはアクセス制限を要求しています'
    return None


def google_search_condition(page, row, clean_session):
    """現在地更新・再読み込み後も、指定された通常の検索条件を照合する。"""
    if reason := browser_blocked(page):
        return reason
    location = urlsplit(page.url)
    params = parse_qs(location.query)
    if (location.hostname != 'www.google.com' or location.path != '/search' or
            'udm' in params or 'tbm' in params or params.get('q') != [row['検索語']]):
        return '通常検索URL・検索語が指定と一致しません'
    if clean_session and (params.get('pws') != ['0'] or not page.get_by_role('link', name=re.compile(r'^(ログイン|Sign in)$', re.I)).count()):
        return 'Google検索の未ログイン・個人化無効の条件を確認できません'
    return None


def tokyo_footer_text(page):
    """検索本文を使わず、見えるフッターに東京とデバイス由来が同じ位置情報として表示されるか確かめる。"""
    footers = page.locator(GOOGLE_FOOTER)
    for index in range(footers.count()):
        footer = footers.nth(index)
        if not footer.is_visible():
            continue
        lines = [line.strip() for line in footer.inner_text(timeout=3000).splitlines() if line.strip(' -–—・:：')]
        for offset, line in enumerate(lines):
            if not TOKYO_CITY.search(line):
                continue
            # Googleの表示が行をまたぐ場合も、隣接した場所・情報源の行だけを合わせる。
            proof = line
            if not DEVICE_LOCATION.search(proof) and offset + 1 < len(lines):
                proof += '\n' + lines[offset + 1]
            if tokyo_location_proof(proof):
                return proof
    return None


def location_line(text, proof):
    """フッターから、場所とその情報源が同じ行または隣の行にある表示だけを取り出す。"""
    lines = [line.strip() for line in text.splitlines() if line.strip(' -–—・:：')]
    for offset, line in enumerate(lines):
        if proof(line):
            return line
        if offset + 1 < len(lines) and proof(line + '\n' + lines[offset + 1]):
            return line + '\n' + lines[offset + 1]
    return None


def local_footer_text(page):
    footers = page.locator(GOOGLE_FOOTER)
    for index in range(footers.count()):
        footer = footers.nth(index)
        if footer.is_visible() and (found := location_line(footer.inner_text(timeout=3000), local_location_proof)):
            return found
    return None


def wait_location_footer(page, read_footer):
    for _ in range(12):
        if text := read_footer(page):
            return text
        page.wait_for_timeout(500)
    return None


def wait_tokyo_footer(page):
    return wait_location_footer(page, tokyo_footer_text)


def update_tokyo_location(page, row):
    # コンテキストのデバイス位置を使う許可を与えたうえで、Google自身の位置情報更新を操作する。
    if not tokyo_footer_text(page):
        controls = page.locator(GOOGLE_FOOTER).get_by_text(LOCATION_UPDATE)
        for index in range(controls.count()):
            control = controls.nth(index)
            if control.is_visible():
                control.click(timeout=5000)
                break
        else:
            return None, 'Google検索の現在地更新操作を確認できず、東京の位置情報は未確認です'
        if reason := browser_blocked(page):
            return None, reason
        if not wait_tokyo_footer(page):
            return None, 'Google検索フッターの東京・デバイス位置情報を確認できません'
    # 現在地表示だけの更新で以前の検索結果を採用しない。認識済みの位置で検索を再読み込みする。
    page.reload(wait_until='domcontentloaded', timeout=25000)
    if reason := google_search_condition(page, row, True):
        return None, reason
    location_text = wait_tokyo_footer(page)
    if not location_text:
        return None, '再検索後のGoogleフッターで東京のデバイス位置情報を確認できません'
    return location_text, None


def google_search(page, row, origin, *, clean_session=False, tokyo=False, local=False):
    if (tokyo or local) and not clean_session:
        return None, '位置条件を観測する場合は未ログインの独立検索が必要です'
    if tokyo and local:
        return None, '位置指定あり・なしを同じ検索で指定できません'
    params = {'q': row['検索語'], 'hl': 'ja', 'gl': 'jp'}
    if clean_session:
        params['pws'] = '0'
    page.goto('https://www.google.com/search?' + urlencode(params),
              wait_until='domcontentloaded', timeout=25000)
    if reason := google_search_condition(page, row, clean_session):
        return None, reason
    location_text = None
    if tokyo:
        try:
            location_text, reason = update_tokyo_location(page, row)
        except Exception as error:
            return None, f'東京のデバイス位置情報更新を確認できません（{type(error).__name__}）'
        if reason:
            return None, reason
    if local:
        location_text = wait_location_footer(page, local_footer_text)
        if not location_text:
            return None, LOCAL_LOCATION_UNCONFIRMED
    # 実画面に表示された見出し付きリンクのみ。広告や別検索リンクは加えない。
    links = page.locator('#search h3').evaluate_all("""nodes => nodes.map(node => {
        const a = node.closest('a');
        return a && node.getClientRects().length && !node.closest('#tads, #tadsb, #bottomads, [data-text-ad], [data-ad-client], [data-ad-slot]') && {title: node.innerText, url: a.href};
    }).filter(Boolean)""")
    links = [{**item, 'url': direct_url(item['url'])} for item in links[:20]]
    record = web_result(row['検索ID'], row['検索語'], 'google-local' if local else 'Google通常検索（ブラウザ実画面）', links, origin, timestamp())
    if record['status'] != 'observed':
        return None, 'Google通常検索の結果リンクが確認できません'
    record['search_context'] = {
        'session': 'persistent-browser', 'account': 'unconfirmed',
        'language_requested': 'ja', 'region_requested': 'jp', 'query_confirmed': True,
        'device': 'desktop', 'personalization': 'unconfirmed',
        'scope': 'observed-results-only',
    }
    if clean_session:
        record['search_context'].update(session='fresh-browser-context', account='signed-out',
                                        personalization='disabled-requested', initial_cookie_count=0,
                                        cache_disabled=True)
    if local:
        record['search_context'].update(city_requested=None, location_method='no-override',
                                        location_text=location_text, location_check='google-footer')
    if tokyo:
        # 物理的な接続元IPの所在地は変更していない。Googleが認識したデバイス座標を観測条件とする。
        record['search_context'].update(city_requested='東京', location_method='simulated-device',
                                        location_text=location_text, location_coordinates=dict(TOKYO_GEOLOCATION),
                                        location_check='google-footer-after-reload')
    overview = page.get_by_text(re.compile(r'^AI\s*による概要$|^AI Overview$'))
    record['overview_seen'] = True if overview.count() and overview.first.is_visible() else None
    # AI概要の出典一覧は自動的に全件取得できるとは限らないため独立の未確認値にする。
    record['overview_official_link_observed'] = None
    if record['overview_seen']:
        region = overview.first.locator('xpath=ancestor::*[self::section or @role="region"][1]')
        if region.count():
            sources = region.locator('a[href^="http"]').evaluate_all('nodes => nodes.filter(a => a.getClientRects().length).map(a => ({url:a.href,title:a.innerText}))')
            observed = web_result(row['検索ID'],row['検索語'],'Google AI概要（見える出典）',sources,origin,timestamp())
            record['overview_official_link_observed'] = observed['official_link_observed']
    return record, None


def bing_search(page, row, origin, *, clean_session=False):
    """Bing実画面の通常検索だけ。広告、検索内リンク、復元不能な転送URLは掲載扱いしない。"""
    page.goto('https://www.bing.com/search?' + urlencode({'q': row['検索語'], 'setlang': 'ja-JP', 'cc': 'JP'}),
              wait_until='domcontentloaded', timeout=25000)
    if reason := browser_blocked(page):
        return None, reason
    result_url = urlsplit(page.url)
    if result_url.hostname not in ('bing.com', 'www.bing.com') or result_url.path != '/search' or parse_qs(result_url.query).get('q', [None])[0] != row['検索語']:
        return None, 'Bing通常検索の画面と検索語を確認できません'
    links = page.locator('#b_results li.b_algo h2 a').evaluate_all("""nodes => nodes.filter(a => a.getClientRects().length && !a.closest('.b_ad, [data-ad]')).map(a => ({title:a.innerText,url:a.href}))""")
    links = [{**item, 'url': direct_url(item['url'])} for item in links[:20]]
    links = [item for item in links if item['url'] and urlsplit(item['url']).hostname not in ('bing.com', 'www.bing.com')]
    record = web_result(row['検索ID'], row['検索語'], 'Bing通常検索（ブラウザ実画面）', links, origin, timestamp())
    if record['status'] != 'observed':
        return None, 'Bing通常検索の実結果リンクを確認できません'
    if clean_session:
        record['search_context'] = {'session': 'fresh-browser-context', 'account': 'signed-out',
                                    'language_requested': 'ja', 'region_requested': 'jp', 'query_confirmed': True,
                                    'device': 'desktop', 'personalization': 'fresh-session',
                                    'initial_cookie_count': 0, 'cache_disabled': True, 'scope': 'observed-results-only'}
    return record, None


def google_ai_mode_search(page, row):
    page.goto('https://www.google.com/search?' + urlencode({'q': row['質問'], 'hl': 'ja', 'gl': 'jp'}),
              wait_until='domcontentloaded', timeout=25000)
    if reason := browser_blocked(page):
        return None, reason
    tab = page.get_by_role('link', name=re.compile(r'^AI\s*モード$|^AI Mode$'))
    if not tab.count():
        tab = page.get_by_role('button', name=re.compile(r'^AI\s*モード$|^AI Mode$'))
    if not tab.count():
        return None, 'Google AIモードへの移動を確認できません'
    tab.first.click()
    page.wait_for_timeout(2000)
    if reason := browser_blocked(page):
        return None, reason
    answer = page.locator('main, [role="main"]').first
    try:
        answer.wait_for(state='visible', timeout=30000)
    except Exception:
        return None, 'Google AIモードの回答本文を確認できません'
    # GoogleのAIモードへの遷移と、回答領域の参照リンクの両方を確認する。
    if 'udm=50' not in page.url:
        return None, 'Google AIモードの画面を確認できません'
    deadline = monotonic()+75
    last, stable = '', 0
    while monotonic() < deadline:
        text = answer.inner_text().strip()
        stable = stable+1 if text and text == last else 0
        last = text
        if stable >= 5 and len(last) >= 80:
            break
        page.wait_for_timeout(1000)
    links = answer.locator('a[href^="http"]').evaluate_all('nodes => nodes.filter(a=>a.getClientRects().length).map(a=>a.href)')
    links = [direct_url(link) for link in links]
    links = [u for u in links if urlsplit(u).hostname and not (urlsplit(u).hostname or '').endswith('google.com')]
    if stable < 5 or not links:
        return None, 'Google AIモードの出典・回答完了を確認できません'
    return {'AI':'google-ai-mode', **row, '取得状態':'取得成功','検索状態':'確認済み',
            '検索操作記録':['Google AIモード実画面・回答領域の参照リンク'],
            '取得終了':timestamp(),'回答':last+'\n参照リンク: '+'\n'.join(dict.fromkeys(links))}, None


def app_search(page, provider, row):
    url, response_selector = APPS[provider]
    page.goto(url, wait_until='domcontentloaded', timeout=25000)
    if reason := browser_blocked(page):
        return None, reason
    if provider == 'copilot-web':
        if urlsplit(page.url).hostname not in COPILOT_HOSTS:
            return None, 'Microsoft Copilotの入力画面を確認できません'
        if re.search(r'Sign in|サインイン', page.title(), re.I):
            return None, 'Microsoft Copilotへのサインインが必要です'
    box = page.locator('[contenteditable="true"], textarea').filter(visible=True).first
    try:
        box.wait_for(state='visible', timeout=12000)
    except Exception:
        return None, 'サブスクリプションのWebアプリへのログインまたは入力画面を確認できません'
    box.fill(row['質問'] + '\n\n' + BUYER_INSTRUCTIONS if row['質問ID'] in BUYER_QUESTION_IDS else PROMPT + row['質問'])
    box.press('Enter')
    response = page.locator(response_selector).last
    try:
        response.wait_for(state='visible', timeout=35000)
    except Exception:
        return None, '回答本文を確認できません'
    deadline = monotonic() + 110
    last, stable = '', 0
    while monotonic() < deadline:
        text = response.inner_text().strip()
        if text and text == last:
            stable += 1
        else:
            stable = 0
        last = text
        if stable >= 5 and not page.get_by_role('button', name=re.compile('生成を停止|Stop generating|Stop response', re.I)).count():
            break
        page.wait_for_timeout(1000)
    else:
        return None, '回答完了を確認できません'
    links = response.locator('a[href^="http"]').evaluate_all('nodes => nodes.map(a => a.href)')
    # モデルが述べただけのURLは検索実行の証明にしない。表示された参照リンクと検索表示を確認。
    # ユーザー自身の検索指示やAIの自己申告は検索実行の証拠にしない。Web検索の実UIコントロールを照合する。
    if provider == 'copilot-web':
        if urlsplit(page.url).hostname not in COPILOT_HOSTS:
            return None, 'Microsoft Copilotの回答画面を確認できません'
        # Copilotの検索入力トグルや自己申告だけではWeb参照を確認しない。回答領域の出典を要求。
        links = external_copilot_links(links)
        search_visible = response.locator(COPILOT_CITATION).count()
    else:
        search_visible = page.get_by_role('button', name=SEARCH_MARK).count() or page.locator('[data-testid*="search"], [data-test-id*="search"]').filter(has_text=SEARCH_MARK).count()
    if not links or not search_visible:
        return None, 'Web検索操作または出典リンクを確認できません'
    return {'AI': provider, **row, '取得状態': '取得成功', '検索状態': '確認済み',
            '検索操作記録': ['Webアプリの検索表示・参照リンクを確認'],
            '取得終了': timestamp(), '回答': last + '\n参照リンク: ' + '\n'.join(dict.fromkeys(links))}, None


def overview_fields(record, row, raw, origin, captured):
    record['overview_seen'] = True if raw.get('overviewSeen') else None
    record['overview_official_link_observed'] = None
    if raw.get('overviewLinks'):
        overview_links = [{'url': direct_url(link), 'title': ''} for link in raw['overviewLinks']]
        overview = web_result(row['検索ID'], row['検索語'], 'Google AI概要（見える出典）', overview_links, origin, captured)
        record['overview_official_link_observed'] = overview['official_link_observed']


def work_chrome_record(provider, row, raw, origin):
    """仕事用Chromeの画面で確認できた観測のみ、既存の記録形式へ変換する。"""
    captured = datetime.fromtimestamp(raw['captured_at'], JST).isoformat() if 'captured_at' in raw else timestamp()
    if provider == 'bing':
        if raw.get('searchConfirmed') is not True:
            return None
        links = [{**item, 'url': direct_url(item['url'])} for item in raw.get('results', [])]
        links = [item for item in links if item['url'] and urlsplit(item['url']).hostname not in ('bing.com', 'www.bing.com')]
        record = web_result(row['検索ID'], row['検索語'], 'Bing通常検索（ブラウザ実画面）', links, origin, captured)
        if record['status'] != 'observed':
            return None
    elif provider in GOOGLE_INCOGNITO.values():
        tokyo = provider == 'google-incognito-tokyo'
        if raw.get('signedOut') is not True or raw.get('query') != row['検索語']:
            return None
        links = [google_link(item) for item in raw.get('results', [])]
        record = web_result(row['検索ID'], row['検索語'], 'Google通常検索（ブラウザ実画面）' if tokyo else 'google-local', links, origin, captured)
        location = location_line(raw.get('footer') or '', tokyo_location_proof if tokyo else local_location_proof)
        if record['status'] != 'observed' or not location:
            return None
        record['search_context'] = {
            'session': 'work-chrome-incognito', 'account': 'signed-out', 'session_isolated': True,
            'language_requested': 'ja' if raw.get('language') == 'ja' else None,
            'region_requested': 'jp' if raw.get('region') == 'jp' else None,
            'query_confirmed': True, 'device': 'desktop', 'personalization': 'disabled-requested',
            'scope': 'observed-results-only', 'city_requested': None, 'location_method': 'no-override',
            'location_text': location, 'location_check': 'google-footer',
        }
        if tokyo:
            # 接続元の回線は変えていない。Googleが認識した端末の座標を観測条件とする。
            record['search_context'].update(city_requested='東京', location_method='simulated-device',
                                            location_coordinates=dict(TOKYO_GEOLOCATION), location_check='google-footer-after-reload')
        overview_fields(record, row, raw, origin, captured)
    else:
        if raw.get('searchVisible') is not True or not raw.get('text'):
            return None
        links = [direct_url(link) for link in raw.get('links', [])]
        links = [link for link in links if urlsplit(link).scheme in ('https', 'http') and urlsplit(link).hostname]
        if provider == 'google-ai-mode':
            links = [link for link in links if not (urlsplit(link).hostname or '').endswith('google.com')]
        elif provider == 'copilot-web':
            if raw.get('citationProof') is not True:
                return None
            links = external_copilot_links(links)
        if not links:
            return None
        record = {'AI': provider, **row, '取得状態': '取得成功', '検索状態': '確認済み',
                  '検索操作記録': ['仕事用Chromeの検索表示・実際の参照リンクを確認'],
                  '取得終了': captured, '回答': raw['text'] + '\n参照リンク: ' + '\n'.join(dict.fromkeys(links))}
    record['browser_profile'] = 'work-chrome'
    return record


def execute_work_chrome(input_rows, provider, bridge, origin, output=None):
    def prompt(row):
        if provider in (*WEB_UI_PROVIDERS, *GOOGLE_INCOGNITO.values()):
            return row['検索語']
        if provider == 'google-ai-mode':
            return row['質問']
        if row['質問ID'] in BUYER_QUESTION_IDS:
            return row['質問'] + '\n\n' + BUYER_INSTRUCTIONS
        return PROMPT + row['質問']

    def records(raw_records):
        observed = []
        for row, raw in zip(input_rows, raw_records):
            if not isinstance(raw, dict) or raw.get('error'):
                continue
            try:
                record = work_chrome_record(provider, row, raw, origin)
            except (OSError, TypeError, ValueError, KeyError, OverflowError, AttributeError):
                continue
            if record:
                observed.append(record)
        return observed

    def checkpoint(raw_records):
        if output is not None:
            write_json(output, {'status': 'partial', 'records': records(raw_records), 'detail': '仕事用Chromeで検索中'})

    seconds = GOOGLE_INCOGNITO_SECONDS.get(provider, 30 if provider in WEB_UI_PROVIDERS else 160)
    deadline = min(1450, 75 + len(input_rows) * seconds)
    response = run_request(bridge, provider, [prompt(row) for row in input_rows], deadline, checkpoint)
    observed = records(response['records'])
    # 公式サイトの有無を判定できない語が残る回は、取得できていても成功にせず、語数を理由に残す。
    unknown = sum(provider in GOOGLE_INCOGNITO.values() and record.get('official_link_observed') is None for record in observed)
    complete = response['status'] == 'ok' and len(observed) == len(input_rows)
    detail = response['detail'] if response['status'] != 'ok' or complete else '検索表示・出典・アカウントの確認できた記録のみ保存しました'
    if unknown:
        detail = f'{"" if complete else detail + "／"}サイト名を読めない検索結果が残り、公式サイトの有無を判定できません（{unknown}語）'
    return {'status': 'ok' if complete and not unknown else 'partial', 'records': observed, 'detail': detail}


def execute_clean_web(input_rows, provider, origin, *, headed=False, output=None):
    """通常検索は検索語ごとにCookie・履歴・キャッシュを引き継がない。"""
    from playwright.sync_api import sync_playwright

    records = []
    detail = None
    missing_location = 0
    missing_results = 0
    search = google_search if provider in ('google', 'google-local') else bing_search
    try:
        with sync_playwright() as engine:
            browser = engine.chromium.launch(headless=not headed,
                                             **({'channel': 'chrome'} if Path('/Applications/Google Chrome.app').is_dir() else {}))
            try:
                for row in input_rows:
                    context = browser.new_context(locale='ja-JP', timezone_id='Asia/Tokyo',
                                                  viewport={'width': 1280, 'height': 900}, permissions=[],
                                                  **({'geolocation': TOKYO_GEOLOCATION} if provider == 'google' else {}))
                    try:
                        if context.cookies():
                            detail = '新しい検索セッションにCookieが存在します'
                            break
                        if provider == 'google':
                            context.grant_permissions(['geolocation'], origin='https://www.google.com')
                        page = context.new_page()
                        cdp = context.new_cdp_session(page)
                        cdp.send('Network.enable')
                        cdp.send('Network.setCacheDisabled', {'cacheDisabled': True})
                        record, reason = search(page, row, origin, clean_session=True,
                                                **({'tokyo': True} if provider == 'google' else {'local': True} if provider == 'google-local' else {}))
                        if reason == LOCAL_LOCATION_UNCONFIRMED:
                            missing_location += 1
                        elif reason in ('Google通常検索の結果リンクが確認できません', 'Bing通常検索の実結果リンクを確認できません'):
                            missing_results += 1
                        elif reason:
                            detail = reason
                            break
                        else:
                            records.append(record)
                            if output is not None:
                                write_json(output, {'status': 'partial', 'records': records, 'detail': '独立セッションの検索を実行中'})
                    except Exception as error:
                        detail = f'未ログインの検索環境を確認できません（{type(error).__name__}）'
                        break
                    finally:
                        try:
                            context.close()
                        except Exception as error:
                            detail = detail or f'検索セッションの終了を確認できません（{type(error).__name__}）'
                    if detail:
                        break
            finally:
                browser.close()
    except Exception as error:
        detail = detail or f'未ログインの検索環境を確認できません（{type(error).__name__}）'
    if detail is None:
        reasons = []
        if missing_location:
            reasons.append(f'{LOCAL_LOCATION_UNCONFIRMED}（{missing_location}語）')
        if missing_results:
            reasons.append(f'検索結果リンク未確認（{missing_results}語）')
        detail = '、'.join(reasons) or None
    return {'status': 'ok' if detail is None and len(records) == len(input_rows) else 'partial', 'records': records,
            'detail': detail or '未ログインの独立した検索結果を取得しました'}


def execute(input_rows, provider, profile, origin, *, signin=False, headed=False, output=None):
    if provider in GOOGLE_INCOGNITO and not signin and (profile.parent / 'chrome-observation/config.json').is_file():
        # 普段の端末・回線で、Cookieを引き継がない画面を優先する。
        result = execute_work_chrome(input_rows, GOOGLE_INCOGNITO[provider], profile.parent / 'chrome-observation', origin, output)
        # 東京指定は自動操作専用の画面では本人確認になるため、実際の理由だけを残す。
        if provider == 'google':
            return result
        # 本人確認・読み取り失敗は別の経路で取り直さず、実際の理由を残す。許可前・未接続のときだけ従来の新規画面を使う。
        if result['records'] or connection_state.classify(result['detail'], provider) in ('bot-check', 'answer'):
            return result
        incognito_off = connection_state.INCOGNITO_WAIT in result['detail']
        result = execute_clean_web(input_rows, provider, origin, headed=headed, output=output)
        if incognito_off and not result['records']:
            result['detail'] += connection_state.INCOGNITO_OFF
        return result
    if provider in WEB_UI_PROVIDERS and not signin:
        return execute_clean_web(input_rows, provider, origin, headed=headed, output=output)
    bridge = profile.parent / 'chrome-observation'
    if (bridge / 'config.json').is_file() and not signin:
        # 設定済みの仕事用Chromeで観測する。接続・本人確認失敗時は既存CLI補完に渡す。
        return execute_work_chrome(input_rows, provider, bridge, origin, output)
    from playwright.sync_api import sync_playwright
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile.chmod(0o700)
    # 起動済みの専用Chromeを強制終了せず、次回またはログイン後の再試行へ回す。
    lock = profile / 'SingletonLock'
    if lock.is_symlink():
        try:
            local_pid = int(os.readlink(lock).rsplit('-', 1)[-1])
            os.kill(local_pid, 0)
        except (OSError, ValueError):
            pass
        else:
            return {'status': 'partial', 'records': [], 'detail': '専用Chromeが開いています。ログイン後に閉じると自動検索を再開できます。'}
    records = []
    result = None
    try:
        with sync_playwright() as engine:
            browser = engine.chromium.launch_persistent_context(str(profile), headless=not (signin or headed),
                                                                  **({'channel':'chrome'} if Path('/Applications/Google Chrome.app').is_dir() else {}),
                                                                  locale='ja-JP', viewport={'width': 1280, 'height': 900})
            try:
                page = browser.pages[0] if browser.pages else browser.new_page()
                if signin:
                    page.goto('https://www.google.com/')
                    for url, _ in APPS.values():
                        browser.new_page().goto(url)
                    print('専用ブラウザにサブスクのアカウントでログインし、確認後にブラウザを閉じてください。', flush=True)
                    while browser.pages:
                        page = browser.pages[0]
                        page.wait_for_timeout(1000)
                    result = {'status': 'ok', 'records': [], 'detail': 'ログイン用ブラウザ終了'}
                else:
                    for row in input_rows:
                        if provider in WEB_UI_PROVIDERS:
                            search = google_search if provider in ('google', 'google-local') else bing_search
                            record, reason = search(page, row, origin)
                        elif provider == 'google-ai-mode':
                            record, reason = google_ai_mode_search(page, row)
                        else:
                            record, reason = app_search(page, provider, row)
                        if reason:
                            result = {'status': 'partial', 'records': records, 'detail': reason}
                            break
                        records.append(record)
                        if output is not None:
                            write_json(output, {'status': 'partial', 'records': records, 'detail': '検索の途中経過'})
                        page.wait_for_timeout(1200)
                    else:
                        result = {'status': 'ok', 'records': records, 'detail': '検索結果取得済み'}
            except Exception as error:
                # 途中までの成功行だけ残す。未処理行はrecordsに入れず、結果を読んだ側の再試行対象にする。
                if not records:
                    raise
                result = {'status': 'partial', 'records': records, 'detail': f'ブラウザ接続・検索確認待ち（{type(error).__name__}）'}
            finally:
                browser.close()
    except Exception as error:
        # 起動終了の例外で、確定済みの部分成功をmainのrecords=[]へ戻さない。
        if result is not None and result['status'] == 'partial':
            return result
        if not records:
            raise
        result = {'status': 'partial', 'records': records, 'detail': f'ブラウザ接続・検索確認待ち（{type(error).__name__}）'}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=[*WEB_UI_PROVIDERS, 'google-ai-mode', *APPS], default='google')
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--origin', default='https://senpai-lab.com')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--signin', action='store_true')
    parser.add_argument('--headed', action='store_true')
    args = parser.parse_args()
    if not args.signin and (args.input is None or args.output is None):
        parser.error('入力と結果ファイルを指定してください')
    try:
        rows = [] if args.signin else json.loads(args.input.read_text())
        result = execute(rows, args.provider, args.profile, args.origin, signin=args.signin, headed=args.headed, output=args.output)
    except Exception as error:
        # ここに到達するのは確定した行がないときだけ。途中成功はexecuteがpartial recordsで返す。
        result = {'status': 'partial', 'records': [], 'detail': f'ブラウザ接続・検索確認待ち（{type(error).__name__}）'}
    if args.output:
        write_json(args.output, result)
    return int(result['status'] != 'ok')


if __name__ == '__main__':
    raise SystemExit(main())
