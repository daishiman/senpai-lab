#!/usr/bin/env python3
"""仮の測定IDで作成した静的HTMLの計測を、通信を遮断して検証する。"""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import unquote

from playwright.sync_api import expect, sync_playwright


LONG_PUBLIC_PATH = "/customer-harassment-policy/"  # 伏せ字の規則（英数字とハイフン24文字以上）に当たる公開ページ


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class InspectionServer(ThreadingHTTPServer):
    # 同時に読み込むファイルの接続待ちを確保し、スクリプトが届かないことによる不合格を防ぐ。
    request_queue_size = 128


def events(page):
    return page.evaluate("() => (window.dataLayer ?? []).filter(e => e[0] === 'event').map(e => e[1])")


def event_parameters(page, name):
    return page.evaluate("""(name) => {
      const event = (window.dataLayer ?? []).find(item => item[0] === 'event' && item[1] === name);
      return event?.[2] ?? {};
    }""", name)


def expect_once(page, name):
    page.wait_for_function("(name) => window.dataLayer?.some(e => e[0] === 'event' && e[1] === name)", arg=name)
    assert events(page).count(name) == 1, (name, events(page))


def bar_contact_key(page):
    """幅530px以下ではヘッダーの無料相談を隠し、画面下の帯の無料相談だけを常に見せる。"""
    return "dock_contact" if page.viewport_size["width"] <= 530 else "header_contact"


def expect_header_contact_unrecorded(page):
    assert not {"interest_view_header_contact", "interest_click_header_contact"} & set(events(page)), events(page)


def check_pageview_configuration(page):
    commands = page.evaluate("""() => (window.dataLayer ?? []).filter(e => e[0] === 'set' || e[0] === 'config').map(e => Array.from(e))""")
    assert [command[0] for command in commands] == ['set', 'config'], commands
    location = page.url.split('?', 1)[0].split('#', 1)[0]
    assert commands[0][1]['page_location'] == commands[1][2]['page_location'] == location
    assert commands[1][2]['send_page_view'] is True
    assert events(page).count('page_view') == 0  # Googleタグがページごとに1件を自動生成する。


def check_faq_selection(page, enabled):
    # 分野の選択と、質問そのものへの移動を混同しない。同意したローカル画面で検証する。
    category_link = page.locator('[data-page-outline] a[href^="#faq-category-"]').first
    category_link.evaluate('a => a.click()')
    assert 'faq_select' not in events(page)
    question = page.locator('.faq-category .question').first
    question.locator(':scope > summary').evaluate('s => s.click()')
    if not enabled:
        assert 'faq_select' not in events(page)
        return
    expect_once(page, 'faq_select')
    assert event_parameters(page, 'faq_select')['faq_id'] == question.get_attribute('data-faq-id')
    suggestion = question.locator('a[data-suggest]').first
    expect(suggestion).to_be_attached()
    question_id = suggestion.get_attribute('data-suggest')
    suggestion.evaluate('a => a.click()')
    assert events(page).count('faq_select') == 2
    last_id = page.evaluate("[...dataLayer].filter(item => item[1] === 'faq_select').at(-1)[2].faq_id")
    assert last_id == question_id


def check_all_pages(browser, url, dist):
    """新設したURLも含め、外部に測定データを送らずページごとの設定・同意を確認する。"""
    routes = sorted('/' + file.relative_to(dist).as_posix().removesuffix('index.html')
                    for file in dist.rglob('index.html'))
    if not routes or '/' not in routes:
        raise ValueError('検査対象の公開ページがありません。')
    for choice in ('allow', 'deny'):
        context = browser.new_context(service_workers='block')
        try:
            context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url + '/') else route.abort())
            # 新しいURLへ直接来た初回の閲覧。選択を保存しているときの優先動作は check_default で確かめる。
            context.route('**/api/analytics-default', lambda route: route.fulfill(json={'enabled': choice == 'allow'}))
            context.add_init_script("sessionStorage.removeItem('analytics-default-region')")
            page = context.new_page()
            for path in routes:
                page.goto(url + path + '?test=private#check', wait_until='load')
                expect(page.locator(f'[data-analytics-choice="{choice}"]')).to_have_attribute('aria-pressed', 'true')
                expect(page.locator('footer > details#analytics-settings[open]')).to_be_visible()
                assert page.evaluate("localStorage.getItem('analytics-consent')") is None, path
                assert page.locator('[data-analytics]').get_attribute('data-analytics') == 'G-LOCALTEST', path
                if choice == 'allow':
                    check_pageview_configuration(page)
                    assert page.evaluate("() => window.dataLayer.find(item => item[0] === 'config')[1]") == 'G-LOCALTEST', path
                else:
                    assert not page.evaluate("() => (window.dataLayer ?? []).some(item => item[0] === 'config')"), path
                    assert not events(page), path
                if path == '/faq/':
                    check_faq_selection(page, choice == 'allow')
        finally:
            context.close()
    print(f"全{len(routes)}ページで閲覧計測を点検しました。同意時のみ正規パスを1回設定、外部送信は遮断。", flush=True)


def check_default(browser, url, enabled):
    context = browser.new_context()
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
    lookups = []
    def lookup(route):
        lookups.append(route.request.url)
        route.fulfill(json={"enabled": enabled})
    context.route("**/api/analytics-default", lookup)
    try:
        page = context.new_page()
        page.goto(url + "/?utm_source=youtube&qa=sample#main", wait_until="load")
        expected = "allow" if enabled else "deny"
        expect(page.locator(f'[data-analytics-choice="{expected}"]')).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("localStorage.getItem('analytics-consent')") is None
        if enabled:
            check_pageview_configuration(page)
        else:
            assert not events(page)
        page.reload(wait_until="load")
        expect(page.locator(f'[data-analytics-choice="{expected}"]')).to_have_attribute("aria-pressed", "true")
        assert len(lookups) == 1
        page.locator('[data-analytics-choice="deny"]').click()
        expect(page.locator('[data-analytics-choice="deny"]')).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("window['ga-disable-G-LOCALTEST']") is True
        page.goto(url + "/about/profile/", wait_until="load")
        expect(page.locator('[data-analytics-choice="deny"]')).to_have_attribute("aria-pressed", "true")
        assert not events(page)
        assert len(lookups) == 1
        page.locator('[data-analytics]').evaluate("(settings) => { settings.open = true }")
        page.locator('[data-analytics-choice="allow"]').click()
        check_pageview_configuration(page)
        page.reload(wait_until="load")
        expect(page.locator('[data-analytics-choice="allow"]')).to_have_attribute("aria-pressed", "true")
        check_pageview_configuration(page)
        assert len(lookups) == 1
    finally:
        context.close()


def fix_link_in_view(link, top):
    # 動く面の中では固定位置の基準が変わるため、囲む面の動きを止めてから画面内に置く。
    link.evaluate("""(link, top) => {
      for (let box = link.parentElement; box; box = box.parentElement) box.style.animation = 'none'
      link.style.cssText = 'position:fixed;top:' + top + ';left:40px;z-index:1'
    }""", top)


def check_links(page, url):
    page.goto(url + "/", wait_until="load")
    assert page.locator('[data-analytics]').get_attribute("data-analytics") == "G-LOCALTEST"
    assert not events(page)
    page.locator('[data-analytics-choice="deny"]').click()
    assert not events(page)
    # 本文中の未観測リンクを固定バーの下に移動し、見えない範囲を除外できるか確認する。
    hidden_link = page.locator('[data-interest-link="home_reading"]')
    fix_link_in_view(hidden_link, "0")
    page.evaluate("scrollTo({ top: 0, behavior: 'instant' })")
    # 同意ボタンはフッターにあるため、クリック処理だけを実行して初期表示の位置を保つ。
    page.locator('[data-analytics-choice="allow"]').evaluate("button => button.click()")
    contact_key = bar_contact_key(page)
    header_hidden = contact_key != "header_contact"
    expect_once(page, "interest_view_" + contact_key)
    assert "interest_click_" + contact_key not in events(page)
    if header_hidden:
        expect(page.locator('[data-interest-link="header_contact"]')).to_be_hidden()
        expect_header_contact_unrecorded(page)
    # 通常のフッターは、画面外では表示として記録しない。
    assert "interest_view_footer_contact" not in events(page)
    # 常に見えるSNS欄：下端の帯の相談は見えた時に1回だけ記録し、右端の列では相談を出さないので記録しない。
    # SNSのアイコンは常に見えるため、表示だけでは記録しない（押した時だけ記録する）。
    dock_is_bar = page.locator('.social-dock').evaluate(
        "(dock) => { const box = dock.getBoundingClientRect(); return box.width > box.height }")
    follow_prompt = page.locator('[data-sns-follow-prompt]')
    footer_guide = page.locator('.footer-social-guide')
    if dock_is_bar:
        expect_once(page, "interest_view_dock_contact")
        expect(follow_prompt).to_be_hidden()
        expect(footer_guide).to_be_visible()
        assert "sns_follow_prompt_view" not in events(page)
    else:
        assert "interest_view_dock_contact" not in events(page)
        expect(follow_prompt).to_be_visible()
        expect(footer_guide).to_be_hidden()
        expect_once(page, "sns_follow_prompt_view")
    assert "sns_follow_prompt_click" not in events(page)
    assert not {"linkedin_link_impression", "facebook_link_impression"} & set(events(page)), events(page)
    assert "interest_view_home_harness_detail" not in events(page)
    page.locator(".hero-lede > summary").click()
    for key in ("home_harness_detail", "home_harness_price"):
        page.locator(f'[data-interest-link="{key}"]').evaluate("(link) => link.scrollIntoView({block:'center', behavior:'instant'})")
        expect_once(page, "interest_view_" + key)
        assert "interest_click_" + key not in events(page)
    assert "interest_view_home_reading" not in events(page)
    hidden_link.evaluate("(link) => { link.style.top = '50vh' }")
    expect_once(page, "interest_view_home_reading")
    hidden_link.evaluate("""(link) => {
      link.removeAttribute('style')
      for (let box = link.parentElement; box; box = box.parentElement) box.style.removeProperty('animation')
    }""")
    # 実際のキーボード・ポインター操作を記録し、ページ遷移だけを抑止する。
    page.evaluate("""() => document.addEventListener('click', event => {
      if (event.target.closest('a[href]')) event.preventDefault()
    })""")
    bar_contact = page.locator(f'[data-interest-link="{contact_key}"]')
    bar_contact.focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    assert bar_contact.evaluate("(link) => document.activeElement === link")
    footer = page.locator('[data-interest-link="footer_contact"]')
    assert "interest_view_footer_contact" not in events(page)
    footer.evaluate("(link) => link.scrollIntoView({block:'center', behavior:'instant'})")
    expect_once(page, "interest_view_footer_contact")
    assert "interest_click_footer_contact" not in events(page)
    footer.click()
    footer.click()
    for key in (contact_key, "footer_contact"):
        expect_once(page, "interest_view_" + key)
        expect_once(page, "interest_click_" + key)
        assert event_parameters(page, "interest_click_" + key).get("link_destination") == "/contact/"
    # クエリ・fragment・userinfoや個人情報に見えるpath要素はGA4へ送らない。
    tracked = page.locator('[data-interest-link="home_harness_detail"]')
    tracked.evaluate("link => { link.href = 'https://example.test/users/test%40example.com/12345678?email=person%40example.com#account' }")
    tracked.click()
    params = event_parameters(page, "interest_click_home_harness_detail")
    assert params.get("link_destination") == "https://example.test/users/:redacted/:redacted", params
    assert "person" not in str(params) and "?" not in str(params) and "#" not in str(params)
    # 個別の集計対象リンク以外も、同意済みの遷移先イベントを取得する。
    generic = page.locator('.site-footer a[href="/faq/"]').first
    generic.click()
    assert event_parameters(page, "site_link_click").get("link_destination") == "/faq/"
    # 長い公開ページ名は残し、同じ長さでも公開ページにないパスは伏せる。
    generic_link = generic.element_handle()
    for href, expected in ((LONG_PUBLIC_PATH, LONG_PUBLIC_PATH), ("/articles/" + "a" * 30 + "/", "/articles/:redacted/"),
                           ("https://example.test" + LONG_PUBLIC_PATH, "https://example.test/:redacted/")):
        actual = generic_link.evaluate("""(link, href) => {
          link.href = href;
          link.click();
          return Array.from(window.dataLayer).filter(item => item[0] === 'event' && item[1] === 'site_link_click').at(-1)[2].link_destination;
        }""", href)
        assert actual == expected, (href, actual, expected)
    # フッターに到達してもSNSを二重に表示しない。狭い画面ではフッター側の全SNSを使える。
    footer_social = page.locator('.footer-brand > .social-links')
    dock_youtube = page.locator('.social-dock a[data-publication-channel="youtube"]')
    page.evaluate("scrollTo({top: document.documentElement.scrollHeight, behavior:'instant'})")
    if dock_is_bar:
        expect(footer_social).to_be_in_viewport()
        expect(dock_youtube).to_be_hidden()
        assert set(footer_social.locator('a:visible').evaluate_all("links => links.map(link => link.href)")) == set(
            page.locator('.social-dock [data-publication-channel]').evaluate_all("links => links.map(link => link.href)"))
    else:
        expect(footer_social).to_be_hidden()
        expect(dock_youtube).to_be_visible()
    page.evaluate("scrollTo({top: 0, behavior:'instant'})")
    # 常に見えるSNS欄のアイコンと相談は、押した時に記録する。狭い帯ではボタンで一覧を開いてから選ぶ。
    sns_toggle = page.locator('.social-dock .dock-toggle')
    sns_in_panel = page.viewport_size["width"] < 600
    if sns_in_panel:
        sns_toggle.click()
    dock_youtube.click()
    expect_once(page, "youtube_outbound_click")
    if sns_in_panel:
        expect(sns_toggle).to_have_attribute("aria-expanded", "false")
        expect(dock_youtube).to_be_hidden()
    if dock_is_bar:
        assert not {"sns_follow_prompt_view", "sns_follow_prompt_click"} & set(events(page))
        # 固有の記録は初回だけなので、ポインター操作が届いたことは回数を数える共通の記録で確かめる。
        guide_clicks = events(page).count("contact_guide_click")
        page.locator('[data-interest-link="dock_contact"]').click()
        assert events(page).count("contact_guide_click") == guide_clicks + 1
        expect_once(page, "interest_click_dock_contact")
        assert event_parameters(page, "interest_click_dock_contact").get("link_destination") == "/contact/"
    else:
        expect_once(page, "sns_follow_prompt_click")
        dock_youtube.click()
        expect_once(page, "sns_follow_prompt_view")
        expect_once(page, "sns_follow_prompt_click")
    if header_hidden:
        expect_header_contact_unrecorded(page)
    page.locator('[data-analytics-choice="deny"]').click()
    before = events(page)
    bar_contact.focus()
    page.keyboard.press("Enter")
    dock_youtube.evaluate("link => link.click()")
    page.wait_for_timeout(150)
    assert events(page) == before


def check_article(page, url, route):
    page.clock.install()
    page.goto(url + route, wait_until="load")
    page.locator('[data-analytics-choice="allow"]').click()
    sections = page.locator('[data-interest-section^="article_part_"]')
    assert sections.count() >= 4
    for i in range(sections.count()):
        section = sections.nth(i)
        key = section.get_attribute("data-interest-section")
        section.evaluate("(section) => section.scrollIntoView({block:'center', behavior:'instant'})")
        expect_once(page, "interest_section_view_" + key)
        # 記事の第4節を含め、20秒の経過までフォーカスが連続している場合だけ記録する。
        if i == 0:
            page.evaluate("""() => {
              Object.defineProperty(document, 'hasFocus', { configurable:true, value:() => false });
              window.dispatchEvent(new Event('blur'));
            }""")
            page.clock.fast_forward(21_000)
            assert "interest_20s_" + key not in events(page)
            page.evaluate("""() => {
              delete document.hasFocus;
              window.dispatchEvent(new Event('focus'));
            }""")
            # フォーカス回復後、画面中央で再観測を開始する。
            page.wait_for_timeout(250)
        page.clock.fast_forward(20_100)
        expect_once(page, "interest_20s_" + key)
        page.clock.fast_forward(20_100)
        assert events(page).count("interest_20s_" + key) == 1


def check_dialogs(page, url):
    page.add_init_script("localStorage.setItem('analytics-consent', 'deny')")
    page.clock.install()
    contact_key = bar_contact_key(page)
    for key, trigger_selector, dialog_id in (
        ("home_intro", ".photo-enlarge", "activity-photo-dialog"),
        ("home_services", "[data-open-guide]", "service-guide-dialog"),
    ):
        page.goto(url + "/", wait_until="load")
        page.locator('[data-analytics]').evaluate("(settings) => { settings.open = true }")
        # 同意時は未表示にしておき、ダイアログで覆われてから画面内に戻す。
        barred = page.locator(f'[data-interest-link="{contact_key}"], [data-interest-link="footer_contact"]')
        for link in barred.all():
            link.evaluate("(link) => { link.style.display = 'none' }")
        body_link = page.locator('[data-interest-link="home_reading"]')
        body_link.evaluate("(link) => { link.style.display = 'none' }")
        page.locator('[data-analytics-choice="allow"]').click()
        trigger = page.locator(trigger_selector)
        trigger.evaluate("(trigger) => trigger.scrollIntoView({block:'center', behavior:'instant'})")
        expect_once(page, "interest_section_view_" + key)
        page.clock.fast_forward(10_000)
        assert "interest_20s_" + key not in events(page)

        trigger.click()
        dialog = page.locator("#" + dialog_id)
        assert dialog.evaluate("(dialog) => dialog.open")
        for link in barred.all():
            link.evaluate("(link) => link.removeAttribute('style')")
        fix_link_in_view(body_link, "50vh")
        page.clock.fast_forward(21_000)
        page.wait_for_timeout(250)
        assert "interest_20s_" + key not in events(page)
        for link_key in (contact_key, "footer_contact", "home_reading"):
            assert "interest_view_" + link_key not in events(page)

        page.keyboard.press("Escape")
        assert not dialog.evaluate("(dialog) => dialog.open")
        trigger.evaluate("(trigger) => trigger.scrollIntoView({block:'center', behavior:'instant'})")
        for link_key in (contact_key, "home_reading"):
            expect_once(page, "interest_view_" + link_key)
        if contact_key != "header_contact":
            expect_header_contact_unrecorded(page)
        assert "interest_view_footer_contact" not in events(page)
        page.wait_for_timeout(250)
        page.clock.fast_forward(10_000)
        assert "interest_20s_" + key not in events(page)
        page.clock.fast_forward(10_100)
        expect_once(page, "interest_20s_" + key)
        assert events(page).count("interest_section_view_" + key) == 1
        page.locator('[data-interest-link="footer_contact"]').evaluate("(link) => link.scrollIntoView({block:'center', behavior:'instant'})")
        expect_once(page, "interest_view_footer_contact")


def check_referrers(browser, url):
    context = browser.new_context(service_workers='block')
    context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url + '/') else route.abort())
    context.add_init_script("localStorage.setItem('analytics-consent', 'allow')")
    try:
        page = context.new_page()
        for previous, expected in [
            ('', ''),
            (url + '/services/?test=secret#form', url + '/services/'),
            (url + LONG_PUBLIC_PATH, url + LONG_PUBLIC_PATH),
            (url + '/admin/analytics/?email=private', ''),
            (url + '/api/private/', ''),
            (url + '/preview/not-listed/', ''),
            ('https://example.org/blog/ai-intro?test=secret#address', 'https://example.org/blog/ai-intro'),
            ('https://example.org/user/private?test=secret', 'https://example.org'),
            ('https://example.org/blog/private', 'https://example.org'),
            ('https://example.org/blog/reset-secret?user=1', 'https://example.org'),
            ('https://example.org/posts/writer-12345', 'https://example.org'),
            ('https://example.org/blog/abcdefghijklmnopqrstuvwxyz', 'https://example.org'),
            ('https://example.org/news/123456789/', 'https://example.org'),
            ('https://note.com/writer/n/n123456789abc', 'https://note.com/writer/n/n123456789abc'),
            ('https://google.com/', 'https://google.com'),
        ]:
            page.goto(url + '/contact/', referer=previous or None, wait_until='load')
            check_pageview_configuration(page)
            refs = page.evaluate("() => dataLayer.filter(e => ['set','config'].includes(e[0])).map(e => e[e.length - 1].page_referrer)")
            assert refs == [expected, expected], (previous, refs)
    finally:
        context.close()


def check_site_search(browser, url):
    """サイト内検索は3つの操作だけを数え、探した言葉と選んだ質問をどこにも残さない。"""
    query = "お問い合わせで送った情報は何に使われますか？"
    names = ["site_search_open", "site_search_results", "site_search_select"]
    for choice in ("allow", "deny"):
        context = browser.new_context(viewport={"width": 1280, "height": 900}, service_workers="block")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
        context.route("**/api/site-search", lambda route: route.fulfill(json={"fits": .9, "pages": []}))
        context.add_init_script(f"localStorage.setItem('analytics-consent', '{choice}')")
        context.add_init_script("document.addEventListener('site-search', event => (window.searchSteps ??= []).push(event.detail.name))")
        try:
            page = context.new_page()
            page.goto(url + "/faq/", wait_until="load")
            page.locator("[data-search-open]").click()
            page.locator("[data-search-input]").fill(query)
            page.wait_for_function("window.searchSteps.includes('results')")
            page.locator("[data-search-results] a[href='/faq/#faq-privacy-contact-purpose']").click()
            expect(page.locator("#faq-privacy-contact-purpose")).to_be_in_viewport()
            assert page.evaluate("window.searchSteps") == ["open", "results", "select"]
            recorded = events(page)
            assert [name for name in recorded if name.startswith("site_search")] == (names if choice == "allow" else []), recorded
            assert not {"site_link_click", "faq_select"} & set(recorded), recorded
            assert event_parameters(page, "site_search_open") == {}
            if choice == "allow":
                assert event_parameters(page, "site_search_results") == {"result_type": "ai"}
                position = event_parameters(page, "site_search_select")
                assert list(position) == ["position"] and isinstance(position["position"], int), position
            layer = unquote(page.evaluate("JSON.stringify((window.dataLayer ?? []).map(item => Array.from(item)))"))
            assert query not in layer and "faq-privacy-contact-purpose" not in layer, layer
        finally:
            context.close()


def check_form_journey(browser, url, width):
    context = browser.new_context(viewport={"width": width, "height": 812 if width == 375 else 900}, reduced_motion="reduce")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
    context.add_init_script("localStorage.setItem('analytics-consent', 'allow')")
    try:
        page = context.new_page()
        bar_contact = page.locator(f'[data-interest-link="{bar_contact_key(page)}"]')
        page.goto(url + "/", wait_until="load")
        home_form = page.locator('[data-interest-link="home_form"]')
        expect(home_form).to_be_in_viewport()
        home_form.click()
        expect_once(page, "consultation_form_click")
        page.goto(url + "/services/workflows/?test=private", wait_until="load")
        bar_contact.click()
        page.wait_for_url(url + "/contact/")
        assert page.evaluate("dataLayer.find(c => c[0] === 'config')[2].page_referrer") == url + "/services/workflows/"
        form = page.locator('[data-interest-link="contact_form_intro"]')
        expect(form).to_be_in_viewport()
        form.click()
        expect_once(page, "consultation_form_click")
        assert event_parameters(page, "consultation_form_click").get("page_referrer") == url + "/services/workflows/"
        page.goto(url + LONG_PUBLIC_PATH, wait_until="load")
        bar_contact.click()
        page.wait_for_url(url + "/contact/")
        form.click()
        assert event_parameters(page, "consultation_form_click").get("page_referrer") == url + LONG_PUBLIC_PATH
        page.locator('[data-analytics]').evaluate("(settings) => { settings.open = true }")
        page.locator('[data-analytics-choice="deny"]').click()
        form.click()
        assert events(page).count("consultation_form_click") == 1
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True, help="G-LOCALTESTでビルドした静的HTMLのフォルダ")
    parser.add_argument("--chrome", help="Chromeの実行ファイル")
    args = parser.parse_args()
    route = next(("/" + file.relative_to(args.dist).as_posix().removesuffix("index.html")
                  for file in sorted((args.dist / "articles").glob("*/index.html"))
                  if 'data-interest-section="article_part_4"' in file.read_text(encoding="utf-8")), None)
    if not route:
        parser.error("第4節を含む記事の静的出力がありません。")
    server = InspectionServer(("127.0.0.1", 0), partial(QuietHandler, directory=args.dist))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as engine:
            browser = engine.chromium.launch(executable_path=args.chrome) if args.chrome else engine.chromium.launch()
            try:
                check_all_pages(browser, url, args.dist)
                check_referrers(browser, url)
                print('参照元15条件で公開ページ、外部記事、ドメイン、未取得、非公開ページの除外を確認しました。', flush=True)
                check_site_search(browser, url)
                print("サイト内検索の3つの操作だけを記録し、検索語を残さないこと、計測しない選択では0件になることを確認しました。", flush=True)
                for width in (1280, 375):
                    check_form_journey(browser, url, width)
                print("Googleフォームへの直接・相談ページ経由のクリックと計測停止を確認しました。", flush=True)
                for enabled in (True, False):
                    check_default(browser, url, enabled)
                print("国内・その他の地域の初期設定と、停止・再設定・ページ移動後の選択維持を確認しました。", flush=True)
                for motion in ("reduce", "no-preference"):
                    for width in (1280, 375):
                        context = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion=motion)
                        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
                        page = context.new_page()
                        page.set_default_timeout(10000)
                        check_links(page, url)
                        print(f"{width}px・{motion} リンク計測確認済み。", flush=True)
                        context.close()
                        context = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion=motion)
                        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
                        page = context.new_page()
                        page.set_default_timeout(10000)
                        check_article(page, url, route)
                        context.close()
                        context = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion=motion)
                        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
                        page = context.new_page()
                        page.set_default_timeout(10000)
                        check_dialogs(page, url)
                        context.close()
                        print(f"{width}px・{motion} 固定ヘッダー、SNS欄、通常フッター、本文リンク、クリック、記事の全節、同意・フォーカス・ダイアログを確認しました。", flush=True)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    main()
