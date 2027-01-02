"""合成集計と署名付きテスト鍵を使い、管理画面のページ切替・狭い幅・認証を実ブラウザーで確認する。"""
import argparse
import json
from contextlib import suppress
import os
import signal
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright


def check_initially_closed(page, view):
    # 非表示のモバイルメニューや閉じた親の内側も、操作前に検査する。
    assert page.locator('details').count(), view
    assert not page.locator('details[open]').count(), view


def check_metric_alignment(page, width, view):
    # 同じ横並びの行では、ラベルの文字数にかかわらず数値の上端が揃う。
    misaligned = page.evaluate("""() => {
      const problems = [];
      for (const group of document.querySelectorAll('.tiles, .metrics, .case-tiles, .history-kpis')) {
        const rows = new Map();
        for (const card of group.children) {
          const value = card.querySelector('.tile-value, .case-tile-value, :scope > strong');
          if (!value || !value.getClientRects().length || !card.getBoundingClientRect().width) continue;
          const top = Math.round(card.getBoundingClientRect().top);
          const values = rows.get(top) ?? [];
          values.push(value.getBoundingClientRect().top); rows.set(top, values);
        }
        for (const values of rows.values()) {
          if (values.length > 1 && Math.max(...values) - Math.min(...values) > 2) problems.push({group:group.className,values});
        }
      }
      return problems;
    }""")
    assert not misaligned, (width, view, misaligned)


def check_sortable_tables(page, view):
    # 閉じた詳細の表を含めてすべての列のコントロールと行の保全を検査する。
    failures = page.evaluate("""() => {
      const errors = [];
      for (const table of document.querySelectorAll('.table-wrap > table')) {
        const rows = Array.from(table.tBodies[0]?.rows ?? []);
        if (rows.length < 2) continue;
        const headers = Array.from(table.tHead.rows[0].cells);
        const buttons = headers.map(th => th.querySelector('button.table-sort-button'));
        if (buttons.some(button => !button)) { errors.push(table.caption.textContent); continue; }
        for (let i = 0; i < buttons.length; i++) {
          buttons[i].click(); const first = headers[i].getAttribute('aria-sort');
          buttons[i].click(); const second = headers[i].getAttribute('aria-sort');
          if (!first || !second || first === second || table.tBodies[0].rows.length !== rows.length || !rows.every(row => row.parentNode === table.tBodies[0])) errors.push(table.caption.textContent);
        }
        const select = table.previousElementSibling.querySelector('select');
        if (select) { select.value = ''; select.dispatchEvent(new Event('change')); }
      }
      return errors;
    }""")
    assert not failures, (view, failures)


def check_result_first(page, url, width, view, record, inner_heading, inner_id):
    # 最新の結果を先に見せ、詳しい記録は閉じておく。案内から目的の記録へ着き、すべて開いても崩れない。
    groups = page.locator('details.page-group')
    assert groups.count() >= 2, (view, groups.count())
    assert not page.locator('details.page-group[open]').count(), view
    summary = page.locator('.page-summary').first
    assert summary.get_by_role('heading', name='最新の結果', exact=True).is_visible(), view
    assert summary.locator('.conclusion').first.inner_text().startswith('検索実績に基づく改善候補 1件'), (view, summary.locator('.conclusion').first.inner_text())
    # 旧記録は対応する一覧から開く。独立した見出しや現在の結果への混入を防ぐ。
    assert not page.locator('#search-ranking, #aio-presence').count(), view
    group = 'search-terms' if view == 'search' else 'aio-local'
    reference = page.locator(f'#{group} details > #{record}')
    assert reference.count() == 1 and not reference.is_visible(), view
    assert summary.bounding_box()['y'] < groups.first.bounding_box()['y'], view
    target = page.get_by_role('heading', name=inner_heading, exact=True, include_hidden=True)
    assert target.count() == 1 and not target.is_visible(), (view, inner_heading)
    # 画面内の案内は、閉じた見出しを開いて目的の記録を見せる。
    summary.locator('details:not([open]) > summary').evaluate_all('nodes => nodes.forEach(node => node.click())')
    links = summary.locator('a[href^="#"]')
    assert links.count(), (view, '画面内の案内がありません')
    for link in links.all():
        anchor = link.get_attribute('href')[1:]
        link.click()
        page.wait_for_function('id => document.getElementById(id)?.checkVisibility()', arg=anchor, timeout=5000)
        assert page.locator(f'[id="{anchor}"]').is_visible(), (view, anchor)
    # ほかの画面からの案内でも、目的の記録が開いた状態で始まる。
    page.goto('about:blank')
    page.goto(f'{url}/admin/analytics/?view={view}#{inner_id}')
    assert target.is_visible(), (view, inner_id)
    assert page.locator('details.page-group[open]').count() == 1, view
    for group in groups.all():
        if group.get_attribute('open') is None:
            group.locator(':scope > summary').click()
        assert group.get_attribute('open') is not None, view
    reference.locator('xpath=../summary').click()
    assert reference.is_visible(), view
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px {view}の詳しい記録を開くと横にあふれます'
    check_metric_alignment(page, width, view)


def check_youtube(page, url, width):
    # チャートの棒グラフ用CSSが台本の操作列に適用されると、左上に重なる。
    draft = {'id':'TEST1', 'title':'変更の引継ぎ', 'industry':['製造'], 'done':False,
             'script':'現場の確認', 'workflow':{
                 'problem':'倉庫に変更が届かない', 'connections':['受付メール','出荷台帳'],
                 'agent':['同じ注文番号で出荷票と回答を追う','訂正票を受付','AIが改訂番号を照合','班長に通知','担当が承認','出荷指示を更新','不一致は保留'],
                 'steps':['AIが変更を抽出','責任者が承認','倉庫が受領']}}
    draft['pain'] = draft['workflow']['problem']
    draft['hop'] = ' → '.join(draft['workflow']['steps'])
    draft['scene'] = '訂正前後の注文票を重ねる'
    draft['final'] = '別便の受領書を確認'
    draft['notes'] = [['テーマ', [draft['title']]], ['対象', ['出荷担当']], ['実例', [draft['scene']]]]
    draft.update(volume=4, old=15, new=5, check=5, days=20, day=35)
    pattern = '**/admin/analytics/?view=youtube&format=json'
    rows = [draft, dict(draft,id='TEST2',done=True), dict(draft,id='TEST3'), dict(draft,id='TEST4',title='検索外',workflow=None)]
    records = {'rows':rows, 'history':[]}
    damaged = ''

    def record_request(route):
        if route.request.method == 'POST':
            change = route.request.post_data_json
            assert change['id'] in ('TEST1','TEST3') and change['done']
            records['history'].insert(0, dict(change, previous=f'00000000-0000-4000-8000-{len(records["history"])+1:012d}',
                                           at='2026-12-28T00:00:00.000Z'))
        if route.request.method == 'POST' and damaged == 'history':
            route.fulfill(json={**records,'history':records['history']+[None]})
            return
        if route.request.method == 'POST' and damaged == 'jobs':
            route.fulfill(json={**records,'rows':[dict(rows[0],jobs={}),*rows[1:]]})
            return
        route.fulfill(json=records)

    page.route(pattern, record_request)
    try:
        assert page.goto(url + '/admin/analytics/?view=youtube').status == 200
        page.locator('[data-pick="TEST1"]').wait_for(state='visible')
        assert page.locator('#yt-sums').inner_text().startswith('全 4本')
        assert page.evaluate("""() => {
          const box = document.querySelector('.panbox').getBoundingClientRect();
          const buttons = document.querySelectorAll('.panbox button');
          return buttons.length === 6 && Array.from(buttons).every(button => {
            const r = button.getBoundingClientRect();
            return r.top >= box.top && r.bottom <= box.bottom && r.left >= box.left && r.right <= box.right;
          }) && document.documentElement.scrollWidth <= innerWidth;
        }"""), width
        page.locator('[data-filter="kw"]').fill('倉庫 出荷台帳 改訂番号')
        assert page.locator('#yt-size').inner_text() == '未収録 2本'
        # 1件の保存で、別の台本を同じチェック欄に自動で割り当てない。
        page.locator('[data-pick="TEST1"]').click()
        page.locator('#yt-shot').click()
        page.locator('#yt-status').filter(has_text='TEST1 の1本を収録済み').wait_for()
        assert page.locator('[data-tab="todo"]').get_attribute('aria-pressed') == 'true'
        assert page.locator('[data-filter="kw"]').input_value() == '倉庫 出荷台帳 改訂番号'
        assert page.locator('#yt-size').inner_text() == '未収録 1本'
        assert page.locator('#yt-sums').inner_text().startswith('全 4本　／　未収録 2本　／　収録済み 2本')
        assert page.locator('.entry').get_attribute('data-pick') == 'TEST3'
        assert page.locator('#yt-shot').count() == 0
        assert 'TEST1' in page.locator('#yt-detail').text_content()
        page.locator('[data-tab="all"]').click()
        assert page.locator('#yt-shot').count() == 0
        page.locator('[data-filter="kw"]').fill('TEST3')
        assert page.locator('#yt-shot').count() == 0
        page.locator('[data-filter="kw"]').fill('倉庫 出荷台帳 改訂番号')
        page.locator('[data-pick="TEST3"]').click()
        assert not page.locator('#yt-shot').is_checked()
        assert [item['id'] for item in records['history']] == ['TEST1']
        assert page.locator('.entry.recorded').count() == 2
        assert page.locator('.entry:not(.recorded) .flag').all_inner_texts() == ['○ 未収録']
        assert page.locator('.entry.recorded .flag').all_inner_texts() == ['✓ 収録済み'] * 2
        assert page.evaluate(r"""() => {
          const color = q => getComputedStyle(document.querySelector(q)).backgroundColor;
          const gray = color('.entry.recorded').match(/[0-9]+/g).map(Number);
          return Math.max(...gray)-Math.min(...gray)<12 && color('.entry.recorded')!==color('.entry:not(.recorded)');
        }""")
        page.locator('[data-tab="done"]').click()
        assert set(page.locator('.entry').evaluate_all('xs=>xs.map(b=>b.dataset.pick)')) == {'TEST1', 'TEST2'}
        page.locator('[data-pick="TEST2"]').click()
        assert page.locator('.workflow p').inner_text() == draft['workflow']['problem']
        assert page.locator('.yt-guide li span').all_text_contents() == draft['workflow']['agent']
        assert page.locator('.workflow .systems li').all_text_contents() == draft['workflow']['connections']
        assert page.locator('.workflow .process li').all_text_contents() == draft['workflow']['steps']
        assert page.locator('#yt-shot').is_checked()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        memo = page.locator('.staffNotes').text_content()
        for repeated in (draft['pain'], draft['hop'], draft['scene']):
            assert repeated not in memo
        assert draft['scene'] in page.locator('#yt-outline').inner_text()
        assert draft['final'] in memo
        # 壊れた応答を受けても直前の台本や収録済みの表示を保つ。
        def broken_read(route):
            if route.request.method == 'GET':
                return route.fulfill(json={'rows':[draft], 'history':[{}]})
            route.fallback()

        page.route(pattern, broken_read)
        page.locator('#yt-refresh').click()
        page.locator('#yt-status').get_by_text('保存先を読み込めません', exact=False).wait_for()
        assert page.locator('#yt-shot').is_checked()
        assert page.locator('#yt-sums').inner_text().startswith('全 4本')
        # 撮影日の編集中に1桁だけの変更を保存しない。
        if page.locator('#yt-back').is_visible():
            page.locator('#yt-back').click()
        page.locator('[data-pick="TEST1"]').click()
        filmed = page.locator('#yt-filmed')
        filmed.fill('0002-02-02')
        assert not filmed.evaluate('el=>el.validity.valid')
        filmed.fill('2024-02-02')
        filmed.fill('2024-02-28')
        assert len(records['history']) == 1
        page.locator('#yt-date button').click()
        page.locator('[data-pick="TEST1"] small').filter(has_text='撮影日 2024-02-28').wait_for(state='attached')
        assert [v['id'] for v in records['history']] == ['TEST1','TEST1']
        # 応答だけが壊れた場合。サーバーで保存されていても、画面の別の台本を変更させない。
        page.unroute(pattern, broken_read)
        page.locator('[data-tab="todo"]').click()
        page.locator('[data-pick="TEST3"]').click()
        for damaged in ['history','jobs']:
            page.locator('#yt-shot').click()
            page.locator('#yt-status').filter(has_text='保存を確認できません').wait_for()
            assert not page.locator('#yt-shot').is_checked()
            assert page.locator('.entry.chosen').get_attribute('data-pick') == 'TEST3'
            assert page.locator('#yt-size').inner_text() == '未収録 1本'
            if damaged == 'history':
                records['history'].pop(0)  # 2通りの破損を同じ直前状態から試す
        page.locator('#yt-refresh').click()
        page.locator('#yt-size').filter(has_text='未収録 0本').wait_for()
        assert page.locator('#yt-shot').count() == 0
        assert [item['id'] for item in records['history']] == ['TEST3', 'TEST1', 'TEST1']
    finally:
        page.unroute(pattern)


def check_youtube_bundle(browser, node, bundle):
    # 元のモジュールの検査では、Wrangler が埋め込み関数に足す外部参照を検出できない。
    # 配信ファイルはそのままに、検査プロセス内だけで画面生成処理を起動する。
    render = """
init_youtube_page();
const pageResult = await youtubePage(new Request('https://site.test/admin/analytics/?view=youtube'), null, false);
const htmlResult = [await pageResult.text(), pageResult.headers.get('Content-Security-Policy')];
(await import('node:fs')).writeFileSync(1, JSON.stringify(htmlResult));
"""
    html, csp = json.loads(subprocess.check_output(
        [node, '--input-type=module'], input=bundle.read_text(encoding='utf-8') + '\n' + render, text=True))
    page = browser.new_page()
    errors, requests = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))

    def serve(route):
        if route.request.resource_type == 'document':
            return route.fulfill(body=html, content_type='text/html; charset=utf-8',
                                 headers={'Content-Security-Policy': csp})
        if route.request.url == 'https://site.test/admin/analytics/?view=youtube&format=json':
            requests.append(route.request.method)
            return route.fulfill(json={'rows': [{'id':'Q06', 'title':'テスト', 'industry':[],
                                                'done':False, 'script':'台本'}], 'history':[]})
        route.abort()

    try:
        page.route('**/*', serve)
        page.goto('https://site.test/admin/analytics/?view=youtube', wait_until='networkidle')
        assert not errors, errors
        assert requests == ['GET'], requests
        assert page.locator('[data-pick="Q06"]').is_visible()
    finally:
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', default='node')
    parser.add_argument('--chrome')
    parser.add_argument('--pages-bundle', type=Path)
    args = parser.parse_args()
    # nodeが版管理の起動役のときは本体が孫プロセスになる。組ごと止め、検査後にサーバーを残さない。
    server = subprocess.Popen([args.node, str(Path(__file__).with_name('browser-fixture.mjs'))], stdout=subprocess.PIPE, text=True,
                              start_new_session=True)
    try:
        url = server.stdout.readline().strip()
        if not url.startswith('http://127.0.0.1:'):
            raise RuntimeError('ブラウザー検査サーバーを起動できません')
        with sync_playwright() as engine:
            browser = engine.chromium.launch(executable_path=args.chrome) if args.chrome else engine.chromium.launch()
            try:
                if args.pages_bundle:
                    check_youtube_bundle(browser, args.node, args.pages_bundle)
                for width in (375, 768, 1280, 1600):
                    context = browser.new_context(viewport={'width': width, 'height': 900})
                    page = context.new_page()
                    rejected = page.goto(url + '/admin/analytics/')
                    assert rejected.status == 403
                    assert page.get_by_role('heading', name='管理者専用').is_visible()
                    assert not page.get_by_role('heading', name='今日の要点').count()
                    context.close()
                    context = browser.new_context(viewport={'width': width, 'height': 900}, extra_http_headers={'X-Test-Identity': 'admin'})
                    page = context.new_page()
                    allowed = page.goto(url + '/admin/analytics/')
                    assert allowed.status == 200
                    check_initially_closed(page, 'overview')
                    assert page.get_by_role('heading', name='今日の要点', exact=True).is_visible()
                    # 入口の画面では、成果、実績から選んだ候補の順に置き、止めた自動検索の結果は出さない。
                    assert page.locator('main h2').all_inner_texts()[:2] == ['直近7日の成果', '改善の候補と、次にすること']
                    assert page.locator('#latest-results').get_by_role('table', name='改善の候補').is_visible()
                    assert not page.locator('.result-card').count()
                    page.get_by_text('公開ページ一覧（4件）', exact=True).click()
                    public_pages = page.get_by_role('table', name='現在の公開ページと取得済みの閲覧記録')
                    assert public_pages.is_visible()
                    assert '閲覧記録なし' in public_pages.get_by_role('row').filter(has_text='業務の具体例').inner_text()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 公開ページ一覧で横にあふれます'
                    assert not page.get_by_role('heading', name='Google Analytics', exact=True).count()
                    assert 'no-store' in allowed.headers['cache-control']
                    check_metric_alignment(page, width, 'overview')
                    check_sortable_tables(page, 'overview')
                    def open_view(view, expected):
                        loaded = page.goto(url + '/admin/analytics/?view=' + view)
                        assert loaded.status == 200, view
                        check_initially_closed(page, view)
                        assert page.get_by_role('heading', name=expected, exact=True).first.is_visible(), view
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px {view}で横にあふれます'
                        assert page.locator('nav a[aria-current="page"]').count() >= 1
                        check_metric_alignment(page, width, view)
                        check_sortable_tables(page, view)
                    for view, heading in [('trend','過去の推移'), ('traffic','閲覧の増減'), ('reach','認知と相談'), ('destinations','クリック先'), ('search','検索'), ('aio','AI引用'), ('audience','訪問者の傾向'), ('contacts','問い合わせ'), ('people','顧客'), ('actions','次の施策'), ('essence','記事と本質'), ('journey','情報のつながり'), ('improvements','改善の記録'), ('system','稼働状況')]:
                        open_view(view, heading)
                    open_view('traffic','閲覧の増減')
                    assert page.get_by_role('heading',name='ページ閲覧速報（暫定）').is_visible()
                    hourly = page.get_by_role('table', name='公開ページ別の閲覧速報（取得済みの時間帯のみ・暫定）')
                    assert '3' in hourly.get_by_role('row').filter(has_text='/services/').inner_text()
                    assert '999999' not in hourly.inner_text()
                    paths = lambda: hourly.locator('tbody tr td:first-of-type').all_text_contents()
                    if width <= 650:
                        sort_menu = hourly.locator('..').locator('.table-sort-mobile select')
                        sort_menu.select_option('2:1')
                    else:
                        hourly.get_by_role('button', name='閲覧回数').click()
                    assert paths() == ['/', '/services/', '/contact/', '/articles/example/'], paths()
                    if width <= 650:
                        sort_menu.select_option('2:0')
                    else:
                        hourly.get_by_role('button', name='閲覧回数').click()
                    assert paths() == ['/contact/', '/services/', '/', '/articles/example/'], paths()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert '本人:検証' not in page.locator('main').inner_text()
                    open_view('improvements','改善の記録')
                    assert page.get_by_role('heading',name='実際に対応した変更').is_visible()
                    assert page.get_by_text('閲覧データの表示を改善（確認用）',exact=True).is_visible()
                    assert page.get_by_text('取得した速報を表示',exact=True).is_visible()
                    history = page.locator('#change-history')
                    assert history.locator('article').count() == 10
                    history.get_by_role('link', name='以前の変更へ').first.click()
                    assert history.get_by_role('heading', name='過去の変更（確認用）10', exact=True).is_visible()
                    assert history.locator('article').count() == 10
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    history.get_by_role('link', name='新しい変更へ').last.click()
                    assert page.get_by_text('閲覧データの表示を改善（確認用）', exact=True).is_visible()
                    changes = page.locator('#improvements details.table-view').first
                    changes.locator('summary').click()
                    assert changes.get_by_role('heading', name='変更後', exact=True).is_visible()
                    assert changes.get_by_role('heading', name='変更前', exact=True).is_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    # 各画面で判別できるバッジと、同じサーバー保存状態への反映を確認する。
                    open_view('contacts','問い合わせ')
                    menu = page.locator('.admin-nav-wide' if width >= 960 else '.admin-mobile-menu')
                    if width < 960:
                        menu.locator(':scope > summary').press('Enter')
                        group = menu.locator('details.admin-group:has(a[aria-current="page"])')
                        assert group.get_attribute('open') is None
                        group.locator(':scope > summary').press('Space')
                        assert group.locator('a[aria-current="page"]').is_visible()
                    badge = menu.locator('a[href="/admin/analytics/?view=contacts"] .review-badge')
                    initial = int(badge.inner_text()) if badge.count() else 0
                    if initial:
                        page.locator('.contact-list .review-control button').first.click()
                        assert page.goto(url + '/admin/analytics/?view=contacts').status == 200
                        remaining = page.locator(('.admin-nav-wide' if width >= 960 else '.admin-mobile-menu') + ' a[href="/admin/analytics/?view=contacts"] .review-badge')
                        assert (int(remaining.text_content()) if remaining.count() else 0) == initial - 1
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    open_view('audience','訪問者の傾向')
                    assert page.get_by_role('heading',name='訪問される時間と曜日').is_visible()
                    routes = page.get_by_role('table', name='直前のページと閲覧先')
                    assert routes.is_visible() and 'note.com' in routes.inner_text()
                    assert '/services/' in routes.inner_text() and '/contact/' in routes.inner_text()
                    assert page.get_by_role('table',name='地域別の入口ページ').is_visible()
                    assert '兵庫県' in page.get_by_role('table',name='地域別の入口ページ').inner_text()
                    page.get_by_role('link',name='直近28日',exact=True).click()
                    assert 'audience_range=28' in page.url
                    assert page.get_by_role('table',name='国・端末別の検索語').is_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 訪問者の傾向で横にあふれます'
                    open_view('actions','次の施策')
                    cards = page.locator('.actions .action')
                    if cards.count() >= 2:
                        first, second = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
                        assert second['y'] >= first['y'] + first['height'] - 1
                        assert cards.first.locator('.action-details').get_attribute('open') is None
                    # 直リンクで対象の親だけを開き、閉じ直せることを確認する。
                    extra = page.locator('details.more:has(#action-article-resume)')
                    assert extra.is_visible() and not extra.locator('#action-article-resume').is_visible()
                    page.goto(page.url + '#action-article-resume')
                    assert extra.locator('#action-article-resume').is_visible()
                    assert not page.locator('details.action-details[open]').count()
                    extra.locator(':scope > summary').press('Enter')
                    assert extra.get_attribute('open') is None
                    action_review = page.locator('#action-query-9f8e7d6c .review-control button')
                    if action_review.count():
                        assert action_review.is_visible()
                        assert not page.locator('.review-panel input[value="query-9f8e7d6c"]').count()
                        action_review.click()
                        assert 'view=actions' in page.url
                        assert not action_review.count()
                    open_view('journey','情報のつながり')
                    assert page.get_by_role('heading', name='検索意図と入口ページ').is_visible()
                    page.locator('.journey-page summary').first.click()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 情報のつながりで横にあふれます'
                    open_view('trend','過去の推移')
                    page.get_by_role('link', name='90日',exact=True).click()
                    assert 'range=90' in page.url
                    assert page.locator('figure.chart svg[role="img"]').count() == 1
                    page.get_by_role('link', name='検索クリック率',exact=True).click()
                    assert 'metric=ctr' in page.url
                    open_view('traffic','閲覧の増減')
                    page.get_by_text('ページ別の変化と関連情報を見る', exact=True).click()
                    check_metric_alignment(page, width, 'traffic')
                    traffic_card = page.locator('.traffic-page').first
                    assert traffic_card.get_by_role('heading', name='サービス一覧', exact=True).is_visible()
                    assert traffic_card.locator('.traffic-path').inner_text() == '/services/'
                    assert traffic_card.locator('.traffic-metric-value strong').all_text_contents() == ['120', '▲+24、増えている', '32']
                    records = traffic_card.locator('.traffic-records')
                    assert records.get_attribute('open') is None
                    assert not records.get_by_role('heading', name='流入元', exact=True).is_visible()
                    records.locator('summary').click()
                    assert records.get_by_role('heading', name='流入元', exact=True).is_visible()
                    assert records.get_by_text('取得・記録済みの行がない項目',exact=True).is_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 関連情報の展開時に横にあふれます'
                    records.locator('summary').click()
                    page.get_by_text('Google Analyticsの集計表を見る',exact=True).click()
                    assert page.get_by_text('<img src=x onerror=alert(1)>',exact=True).first.is_visible()
                    assert not page.locator('img[src=x]').count()
                    open_view('search','検索')
                    check_result_first(page, url, width, 'search', 'search-last', '検索語と訪問先', 'search-queries')
                    field = page.locator('#keyword-filter')
                    field.fill('確認用')
                    assert page.locator('#keyword-list tbody tr:visible').count() == 1
                    field.fill('該当しない語')
                    assert page.locator('#keyword-list tbody tr:visible').count() == 0
                    field.clear()
                    assert page.locator('#keyword-list tbody tr:visible').count() == 2
                    assert page.locator('#search-verification').is_visible()
                    assert '公開ページの登録と閲覧' in page.locator('#search-verification').inner_text()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert page.locator('script').count() == 1
                    assert 'table-sort-button' in page.locator('script').text_content()
                    assert not page.locator('[onclick], [onerror]').count()
                    check_youtube(page, url, width)
                    open_view('aio','AI引用')
                    check_result_first(page, url, width, 'aio', 'ai-last', 'BingなどのAI回答での引用（公式集計）', 'bing-ai')
                    open_view('contacts','問い合わせ')
                    page.get_by_label('経路',exact=True).select_option('google_form')
                    page.get_by_role('button',name='絞り込む',exact=True).click()
                    page.get_by_role('link',name='最新の受信記録を表示',exact=True).click()
                    assert 'source=google_form' in page.url
                    page.get_by_role('link', name='料金について',exact=True).click()
                    assert not page.get_by_role('link',name='最新の受信記録を表示',exact=True).count()
                    check_initially_closed(page, '問い合わせ詳細')
                    assert page.get_by_role('heading', name='Googleフォームの回答').is_visible()
                    assert page.get_by_text('具体的に相談したいこと（任意）',exact=True).is_visible()
                    assert page.get_by_text('その他のご質問・ご要望（任意）',exact=True).is_visible()
                    assert page.get_by_role('heading', name='メール返信').is_visible()
                    assert page.get_by_label('本文',exact=True).is_visible()
                    assert page.get_by_text('管理画面から送信するにはGmailの認証設定が必要です。',exact=True).is_visible()
                    assert page.get_by_role('link', name='Gmailでメールを作成する（先方と自分へ）').is_visible()
                    assert page.get_by_role('link', name='Gmailで自分宛ての確認メールを作成する').is_visible()
                    assert not page.get_by_role('button', name='Gmailから送信する').count()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 問い合わせ詳細で横にあふれます'
                    page.get_by_role('link',name='佐藤 花子',exact=True).click()
                    check_initially_closed(page, '顧客詳細')
                    page.get_by_text('フォーム回答の詳細',exact=True).first.click()
                    assert page.get_by_text('具体的に相談したいこと（任意）',exact=True).first.is_visible()
                    assert page.get_by_text('その他のご質問・ご要望（任意）',exact=True).is_visible()
                    assert page.get_by_role('heading',name='返信履歴',exact=True).is_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 顧客詳細で横にあふれます'
                    context.close()
                    configured = browser.new_context(viewport={'width': width, 'height': 900}, extra_http_headers={'X-Test-Identity': 'admin','X-Test-Contact-Integrations':'enabled'})
                    page = configured.new_page()
                    assert page.goto(url + '/admin/analytics/?view=contacts&id=c-002').status == 200
                    check_initially_closed(page, '返信機能の設定済み画面')
                    assert page.get_by_role('radio',name='先方へ送信・自分へ控え',exact=False).is_checked()
                    page.get_by_role('radio',name='自分だけに確認送信',exact=False).check()
                    assert page.get_by_role('button',name='Gmailから送信する').is_visible()
                    if width == 375:
                        preview = page.locator('details.reply-ai')
                        consent = page.locator('input[name="ai_confirm"]')
                        assert not consent.is_visible()
                        preview.locator('summary').press('Enter')
                        assert preview.locator('.facts').is_visible()
                        assert consent.is_visible() and not consent.is_checked()
                        consent_label = consent.locator('xpath=..').inner_text()
                        assert '個人情報に関する請求や本人確認資料を含まない' in consent_label
                        assert 'MacのCodexへ渡します' in consent_label
                        consent.check()
                        page.get_by_role('button',name='AIで返信文を作成（Codex）').click()
                        assert page.get_by_text('Codexの作成待ち',exact=True).is_visible()
                        page.get_by_role('link',name='AI下書きの状況を更新').click()
                        check_initially_closed(page, 'AI下書きの状況更新後')
                        preview.locator('summary').click()
                        assert page.get_by_role('button',name='AIで返信文を作成（Codex）').is_disabled()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{width}px 返信機能の設定済み画面で横にあふれます'
                    configured.close()
                    print(f'{width}px 認証・14ページ・期間/指標切替・表の展開・横幅・XSS対策を確認しました。', flush=True)
            finally:
                browser.close()
    finally:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(server.pid, signal.SIGTERM)
        server.wait(timeout=5)


if __name__ == '__main__':
    main()
