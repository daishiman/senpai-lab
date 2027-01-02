"""サイト内検索の入口・パネル・並べ直し・連打の抑えを、偽のAI応答を使って実ブラウザーで確認する。"""
import argparse
import json
import re
import sys
from functools import partial
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import expect, sync_playwright

WIDTHS = (320, 360, 390, 530, 531, 768, 900, 901, 1024, 1100, 1359, 1360, 1440)
# 公開してよい検索語と、役に立つページ。AIが使えないときも、上位3件に入ることを確かめる。
RANKED = (
    ("研修 いくら", "/services/training/ /faq/ /services/"),
    ("手書きの紙をデータにしたい", "/works/practice/ /articles/fax-order-ai-workflow/ /services/workflows/"),
    ("補助金", "/contact/ /faq/"),
    ("会議のメモ 自動", "/articles/ai-harness-design/ /works/practice/ /services/workflows/"),
    ("チャットGPT 情報漏れ 大丈夫", "/security-policy/ /ai-policy/ /privacy/"),
    ("何から始めたらいい", "/articles/find-the-first-task/ /contact/ /articles/set-a-finish-line/ /faq/"),
    ("こっちまで来てもらえる？", "/contact/ /about/ /services/"),
    ("職員にAIの使い方を教えてほしい", "/services/training/ /articles/training-by-individual-questions/"),
    ("入れたけど誰も使ってない", "/services/ai-adoption/ /faq/"),
    ("ファックス 受注", "/articles/fax-order-ai-workflow/ /services/workflows/"),
    ("見積", "/services/ /articles/ai-business-efficiency-examples/"),
    ("ねだん", "/services/ /services/workflows/ /services/ai-adoption/ /services/training/"),
    ("Google Meet 文字起こし", "/articles/ai-harness-design/ /works/practice/ /services/workflows/"),
    ("既存システム API連携", "/services/workflows/ /services/ai-adoption/"),
    ("Claude Code", "/works/akashi-ai-lab/ /articles/compare-ai-research-results/ /works/practice/"),
    ("ハルシネーション対策", "/articles/review-an-ai-workflow/ /articles/compare-ai-research-results/ /services/workflows/"),
    ("契約期間 しばり", "/services/workflows/ /services/ai-adoption/ /faq/"),
    ("相談だけ 無料", "/contact/ /faq/ /services/"),
    ("個人情報 第三者提供", "/privacy/"),
    ("秘密保持契約 NDA", "/security-policy/ /contact/ /terms/"),
    ("AIが間違えたら誰の責任", "/ai-policy/ /terms/ /articles/review-an-ai-workflow/"),
    ("データの保存場所 誰が見られる", "/security-policy/ /privacy/"),
    ("cookie アクセス解析", "/privacy/"),
    ("次の勉強会いつ", "/works/akashi-ai-lab/ /news/ /works/hyogo-ai/"),
    ("子供と一緒 イベント", "/works/akashi-ai-lab/ /articles/parent-child-ai-game-workshop/ /news/"),
    ("兵庫 AI 集まり", "/works/hyogo-ai/ /articles/hyogo-ai-community/ /works/"),
    ("交流会と勉強会どっちがいい", "/works/ /faq/ /articles/akashi-ai-consultation/"),
    ("ぎじろく めんどくさい", "/articles/ai-harness-design/ /works/practice/ /services/workflows/"),
    ("カスハラ", "/customer-harassment-policy/"),
    ("プレゼン資料", "/works/practice/"),
    ("手書きの配車表 スマホで", "/works/practice/ /articles/ai-business-efficiency-examples/"),
    ("ChatGPTとGemini 使い分け", "/articles/weekly-ai-adoption-2026-12-27/"),
    ("プロンプト修正 効果測定", "/articles/review-an-ai-workflow/ /faq/"),
    ("建設業 事例", "/articles/ai-business-efficiency-examples/ /works/practice/"),
    ("字が汚いファックスでも読める？", "/articles/fax-order-ai-workflow/"),
    ("ドライバーの日報まとめるのを楽にしたい", "/services/workflows/ /services/ /faq/"),
    ("研修 オンラインと対面 どっちがいい", "/articles/weekly-training-2026-12-30/ /services/training/"),
    ("しつこく営業されない？どんな人がやってるの", "/about/profile/ /about/ /contact/"),
    ("相談フォームに書いた連絡先は何に使うの", "/privacy/ /faq/"),
    ("電話当番の社員は研修中に席を外せますか", "/services/training/ /faq/"),
)
REPORT = "document.addEventListener('site-search', event => (window.searchEvents ??= []).push(event.detail))"


class Api:
    """`/api/site-search`の代わり。送られた言葉を数え、決めた答えを返す。"""

    def __init__(self, page, status=200, pages=(("/articles/", .9),), fits=.9):
        self.queries, self.status, self.pages, self.fits = [], status, pages, fits
        self.held = None
        page.route("**/api/site-search", self.reply)

    def reply(self, route):
        body = route.request.post_data_json
        assert list(body) == ["query"], body
        self.queries.append(body["query"])
        if self.held is None:
            self.answer(route)
        else:
            self.held.append(route)

    def release(self):
        for route in self.held:
            self.answer(route)
        self.held = None

    def answer(self, route):
        answer = {"fits": self.fits, "pages": [{"path": path, "probability": chance} for path, chance in self.pages]}
        route.fulfill(status=self.status, content_type="application/json", body=json.dumps(answer if self.status == 200 else {}))


def new_page(browser, url, width=1280, height=900, path="/", **options):
    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce", **options)
    page = context.new_page()
    page.errors = []
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.requests = []
    page.on("request", lambda request: page.requests.append((request.url, unquote(f"{request.headers} {request.post_data or ''}"))))
    page.add_init_script(REPORT)
    page.goto(url + path, wait_until="load")
    return page


def open_panel(page):
    page.get_by_role("button", name="サイト内を検索", exact=True).click()
    expect(page.locator("#site-search")).to_be_visible()
    return page.locator("[data-search-input]")


def search_afresh(page, query):
    """前の言葉の表示を消してから探し、結果か「見つからない」の案内が出るまで待つ。"""
    box, status = page.locator("[data-search-input]"), page.locator("[data-search-status]")
    box.fill("")
    expect(status).to_be_hidden()
    box.fill(query)
    expect(status).to_be_visible()


def first_path(page):
    return page.locator("[data-search-result='1']").get_attribute("href")


def result_events(page):
    return [event for event in page.evaluate("window.searchEvents") if event["name"] == "results"]


def hold_index(page):
    """索引の読み込みを止め、あとから届ける関数を返す。"""
    held = []
    page.route("**/search-index.json", lambda route: held.append(route))
    return lambda: [route.continue_() for route in held]


def no_overflow(page, label):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"横にはみ出す: {label}"


def rows_fit(page, label):
    """最初に出す件数（PC 6件・携帯 4件）が、スクロールなしで画面に収まる。"""
    if page.get_by_role("button", name="ほかの結果を見る").is_visible():
        expect(page.locator("[data-search-result]")).to_have_count(4 if page.viewport_size["width"] <= 530 else 6)
    over = page.locator("[data-search-result]").evaluate_all("""rows => rows.length &&
      rows.at(-1).getBoundingClientRect().bottom - document.querySelector('#site-search').getBoundingClientRect().bottom""")
    assert over <= 0, f"最初の件数が画面に収まらない: {label} {over:.0f}px"


def check_entry(browser, url, shots):
    for width in WIDTHS:
        page = new_page(browser, url, width)
        button = page.get_by_role("button", name="サイト内を検索", exact=True)
        box = button.bounding_box()
        assert box["height"] >= 44 and box["x"] >= 0 and box["x"] + box["width"] <= width, (width, box)
        assert button.evaluate("e => e.scrollWidth <= e.clientWidth"), f"入口の文字が切れる: {width}"
        # 入口を足しても、メニューが折り返してヘッダーが高くならない。
        before, after = page.evaluate("""() => {
          const header = document.querySelector('.site-header'), entry = document.querySelector('.search-entry')
          const height = header.offsetHeight
          entry.style.display = 'none'
          const without = header.offsetHeight
          entry.style.display = ''
          return [without, height]
        }""")
        assert after == before, f"ヘッダーが高くなった: {width} {before}→{after}"
        no_overflow(page, f"入口 {width}")
        if width in (360, 901, 1440):
            page.screenshot(path=shots / f"entry-{width}.png", clip={"x": 0, "y": 0, "width": width, "height": 130})
        if width in (320, 390, 531, 1440):
            Api(page)
            box = open_panel(page)
            box.fill("料金")
            price = page.locator(".result-summary[data-whole]")
            expect(price).to_contain_text("円〜")
            assert price.evaluate("e => e.scrollHeight <= e.clientHeight + 1"), f"料金が切れる: {width}"
            no_overflow(page, f"結果 {width}")
            small = page.locator("#site-search").evaluate("""e => [...e.querySelectorAll('button, a, input')]
              .filter(x => x.getClientRects().length && x.getBoundingClientRect().height < 43.5).map(x => x.textContent)""")
            assert not small, f"押す所が小さい: {width} {small}"
            box.fill("日報をまとめたい")
            page.wait_for_timeout(300)
            page.screenshot(path=shots / f"panel-{width}.png")
        assert not page.errors, page.errors
        page.context.close()


def check_flow(browser, url):
    page = new_page(browser, url)
    api = Api(page)
    assert not [address for address, _ in page.requests if "search-index" in address], "開く前に索引を読み込んだ"
    box = open_panel(page)
    expect(box).to_be_focused()
    expect(page.get_by_text("例えば、こんな言葉で探せます")).to_be_visible()
    box.press_sequentially("日報をまとめたい", delay=30)
    expect(page.locator("[data-search-status]")).to_have_text("合いそうな順に並べました")
    assert api.queries == ["日報をまとめたい"], api.queries
    assert first_path(page) == "/articles/"
    expect(page.get_by_role("status").filter(has_text="合いそうな順")).to_have_count(1)
    # 同じ言葉へ戻っても、2回目は送らない。
    box.fill("議事録")
    page.wait_for_timeout(900)
    box.fill("日報をまとめたい")
    page.wait_for_timeout(900)
    assert api.queries == ["日報をまとめたい", "議事録"], api.queries
    # 矢印キーとEscで操作し、入口へ戻る。
    box.press("ArrowDown")
    expect(page.locator("[data-search-result='1']")).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(page.locator("[data-search-result='2']")).to_be_focused()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    expect(box).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#site-search")).to_be_hidden()
    expect(page.get_by_role("button", name="サイト内を検索", exact=True)).to_be_focused()
    events = page.evaluate("window.searchEvents")
    assert "日報" not in json.dumps(events, ensure_ascii=False) and events[0] == {"name": "open"}, events
    # 検索語が出る通信は、受付の本文だけ。URLにも保存領域にも残さない。
    leaks = [address for address, body in page.requests if "日報" in unquote(address) or ("日報" in body and address != f"{url}/api/site-search")]
    kept = unquote(page.evaluate("location.href + JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie, history.state])"))
    assert not leaks and "日報" not in kept, (leaks, kept)
    assert not page.errors, page.errors
    page.context.close()


def check_enter_and_navigation(browser, url):
    page = new_page(browser, url, path="/services/")
    Api(page)
    box = open_panel(page)
    # Enterではページを開かず、並べ直しを待って1件目へ移る。
    box.fill("日報をまとめたい")
    box.press("Enter")
    expect(page.locator("[data-search-result='1']")).to_be_focused()
    assert first_path(page) == "/articles/" and page.url.endswith("/services/")
    page.keyboard.press("Enter")
    page.wait_for_url("**/articles/")
    # 同じページの中の結果は、パネルを閉じて見出しへ移る。
    page.goto(url + "/services/")
    box = open_panel(page)
    box.fill("料金")
    page.locator("[data-search-result='1']").click()
    expect(page.locator("#site-search")).to_be_hidden()
    assert page.url.endswith("/services/#service-workflows"), page.url
    assert page.evaluate("document.activeElement.id") == "service-workflows"
    assert not page.errors, page.errors
    page.context.close()


def check_not_sent(browser, url):
    page = new_page(browser, url)
    api = Api(page)
    box = open_panel(page)
    for text in ("料金", "注", "name@example.com", "090-0000-0000", "あ" * 101):
        box.fill(text)
        page.wait_for_timeout(850)
    assert api.queries == [], api.queries
    page.context.close()


def check_limits(browser, url):
    # 連打しても1分10回まで。言葉の検索は止まらない。
    page = new_page(browser, url)
    api = Api(page)
    box = open_panel(page)
    for number in range(14):
        box.fill(f"日報 {number + 10}")
        box.press("Enter")
        page.wait_for_timeout(60)
    assert len(api.queries) == 10, len(api.queries)
    # 閉じて開き直しても、回数は数え直さない。
    box.press("Escape")
    box = open_panel(page)
    box.fill("議事録")
    page.wait_for_timeout(900)
    assert len(api.queries) == 10, len(api.queries)
    expect(page.locator("[data-search-status]")).to_contain_text("ページ")
    page.context.close()
    # 断られた後（429）・AIが使えない間（503）は送らず、失敗の表示も出さない。
    for status in (429, 503):
        page = new_page(browser, url)
        api = Api(page, status=status)
        box = open_panel(page)
        for text in ("日報をまとめたい", "議事録を作りたい"):
            box.fill(text)
            page.wait_for_timeout(900)
            expect(page.locator("[data-search-result='1']")).to_be_visible()
        assert len(api.queries) == 1, (status, api.queries)
        expect(page.locator("[data-search-status]")).to_have_text(re.compile("見つかりました|近いページ"))
        page.context.close()


def check_messages(browser, url):
    page = new_page(browser, url)
    Api(page, pages=(), fits=0)
    box = open_panel(page)
    box.fill("日報")
    expect(page.locator("[data-search-status]")).to_contain_text("ぴったり合うページは見つかりませんでした")
    expect(page.locator("[data-search-links]").get_by_role("link")).to_have_text(["よくある質問", "無料相談"])
    box.fill("zzqqxx")
    expect(page.locator("[data-search-status]")).to_contain_text("「zzqqxx」に合うページは見つかりませんでした")
    expect(page.locator("[data-search-links]").get_by_role("link")).to_have_count(3)
    expect(box).to_have_value("zzqqxx")
    # 入力した文字は、HTMLとして解釈しない。
    box.fill("<img src=x onerror=alert(1)>")
    page.wait_for_timeout(900)
    assert page.locator("#site-search img").count() == 0
    page.context.close()
    page = new_page(browser, url)
    page.route("**/search-index.json", lambda route: route.abort())
    open_panel(page)
    expect(page.locator("[data-search-status]")).to_have_text("検索を準備できませんでした。")
    page.unroute("**/search-index.json")
    page.get_by_role("button", name="もう一度試す").click()
    expect(page.get_by_text("例えば、こんな言葉で探せます")).to_be_visible()
    page.context.close()


def check_keeps_reading_place(browser, url):
    # 結果へ移る・結果の上で指す所を動かす・送って読む間は、AIへ送らず並びも変えない。
    for read in (
        lambda page: page.keyboard.press("ArrowDown"),
        lambda page: page.locator("[data-search-result='2']").hover(),
        lambda page: page.locator("#site-search").evaluate("e => e.scrollTo(0, 40)"),
    ):
        page = new_page(browser, url, height=500)
        api = Api(page)
        box = open_panel(page)
        box.fill("日報をまとめたい")
        expect(page.locator("[data-search-result='1']")).to_be_visible()
        before = first_path(page)
        read(page)
        page.wait_for_timeout(1000)
        assert api.queries == [] and first_path(page) == before != "/articles/", (api.queries, first_path(page))
        page.context.close()


def check_still_pointer(browser, url):
    # 言葉のボタンを押した指の下に結果が来ただけなら、並べ直す。例の言葉は行き先が決まっているので、送る言葉に替えて試す。
    page = new_page(browser, url)
    api = Api(page)
    open_panel(page)
    word = page.locator("[data-search-word]").first
    word.evaluate("e => { e.dataset.searchWord = '日報をまとめたい' }")
    api.held = []
    word.click()
    expect(page.locator("[data-search-results] a:hover")).to_have_count(1)
    page.wait_for_timeout(300)
    api.release()
    expect(page.locator("[data-search-status]")).to_have_text("合いそうな順に並べました")
    assert first_path(page) == "/articles/"
    page.context.close()


def check_forgets_on_close(browser, url):
    page = new_page(browser, url)
    api = Api(page)
    release = hold_index(page)
    # 索引を待つ間と、入力の直後に閉じる。どちらも後から動かない。
    open_panel(page).fill("日報をまとめたい")
    page.keyboard.press("Enter")
    page.keyboard.press("Escape")
    release()
    page.wait_for_timeout(1000)
    box = open_panel(page)
    expect(box).to_have_value("")
    box.fill("日報をまとめたい")
    box.press("Escape")
    page.wait_for_timeout(1000)
    assert api.queries == [] and result_events(page) == [], (api.queries, result_events(page))
    box = open_panel(page)
    expect(box).to_have_value("")
    expect(page.locator("[data-search-result]")).to_have_count(0)
    expect(page.get_by_text("例えば、こんな言葉で探せます")).to_be_visible()
    # 答えを待つ間に閉じたら、その答えは残さない。
    api.held = []
    box.fill("日報をまとめたい")
    with page.expect_request("**/api/site-search"):
        box.press("Enter")
    page.keyboard.press("Escape")
    api.release()
    page.wait_for_timeout(300)
    assert result_events(page) == [], result_events(page)
    box = open_panel(page)
    box.fill("日報をまとめたい")
    expect(page.locator("[data-search-status]")).to_have_text("合いそうな順に並べました")
    assert len(api.queries) == 2, api.queries
    assert not page.errors, page.errors
    page.context.close()


def check_composition(browser, url):
    # 変換中の文字は、ブラウザーの入力の命令で本物と同じイベントを起こす。
    page = new_page(browser, url)
    api = Api(page)
    release = hold_index(page)
    open_panel(page)
    ime = page.context.new_cdp_session(page)
    compose = lambda text: ime.send("Input.imeSetComposition", {"text": text, "selectionStart": len(text), "selectionEnd": len(text)})
    commit = lambda text: ime.send("Input.insertText", {"text": text})

    def expect_idle():
        page.wait_for_timeout(1000)
        found = api.queries, page.locator("[data-search-result]").count(), result_events(page)
        assert found == ([], 0, []), found

    # 変換中に索引が届く。
    compose("にっぽう")
    release()
    expect_idle()
    # 確定した直後に、次の変換を始める。
    commit("日報")
    compose("をまと")
    expect_idle()
    commit("をまとめたい")
    expect(page.locator("[data-search-status]")).to_have_text("合いそうな順に並べました")
    assert api.queries == ["日報をまとめたい"] and len(result_events(page)) == 1, (api.queries, result_events(page))
    # 変換を始めた後に届いた答えでは、並べ替えない。確定したら使い、送り直さない。
    api.held = []
    with page.expect_request("**/api/site-search"):
        page.locator("[data-search-input]").fill("議事録")
    compose("　")
    api.release()
    page.wait_for_timeout(300)
    assert len(result_events(page)) == 1, result_events(page)
    commit("　")
    expect(page.locator("[data-search-status]")).to_have_text("合いそうな順に並べました")
    assert api.queries == ["日報をまとめたい", "議事録"], api.queries
    page.context.close()


def check_recovers(browser, url):
    page = new_page(browser, url)
    Api(page)
    page.route("**/search-index.json", lambda route: route.abort())
    box = open_panel(page)
    status, retry = page.locator("[data-search-status]"), page.get_by_role("button", name="もう一度試す")
    expect(retry).to_be_visible()
    box.fill("日報")
    box.fill("")
    page.wait_for_timeout(400)
    expect(status).to_have_text("検索を準備できませんでした。")
    expect(retry).to_be_visible()
    page.unroute("**/search-index.json")
    box.fill("日報")
    expect(page.locator("[data-search-result='1']")).to_be_visible()
    expect(retry).to_be_hidden()
    page.context.close()


def check_reveals_hidden(browser, url):
    def choose(page, text, path):
        open_panel(page).fill(text)
        page.locator(f"[data-search-results] a[href='{path}']").click()
        target = page.locator("[id='" + path.split("#")[1] + "']")
        expect(target).to_be_in_viewport()
        assert target.evaluate("e => e.contains(document.activeElement)"), path
        return target

    # 分類で絞った一覧から、隠れている別の分類の見出しへ移る。
    page = new_page(browser, url, path="/articles/")
    page.locator("[data-find-tab][href='#readings-start']").click()
    expect(page.locator("#readings-quality")).to_be_hidden()
    choose(page, "AIの精度・調査結果を確かめる", "/articles/#readings-title-quality")
    expect(page.locator("[data-find-tab][aria-current]")).to_have_attribute("href", "#reading-list")
    page.context.close()
    # 言葉で絞った質問の一覧から、隠れている分野と質問へ移る。分野は、同じ#のまま絞り直しても移れる。
    page = new_page(browser, url, path="/faq/")
    filter_box = page.locator("[data-faq-search] input")
    for _ in range(2):
        filter_box.fill("勉強会")
        expect(page.locator("#security-policy-questions")).to_be_hidden()
        choose(page, "よくある質問 セキュリティ", "/faq/#security-policy-questions")
        expect(filter_box).to_have_value("")
    filter_box.fill("勉強会")
    question = choose(page, "お問い合わせで送った情報は何に使われますか？", "/faq/#faq-privacy-contact-purpose")
    assert question.evaluate("e => e.open")
    assert not page.errors, page.errors
    page.context.close()


def check_examples(browser, url, shots):
    """例のボタンを押した1件目だけで、行き先の中身が分かる。"""
    for width, height in ((1280, 800), (390, 844)):
        page = new_page(browser, url, width, height)
        Api(page)
        open_panel(page)
        words = page.locator("[data-search-word]").evaluate_all("buttons => buttons.map(button => button.dataset.searchWord)")
        for number, word in enumerate(words, 1):
            page.locator("[data-search-input]").fill("")
            page.locator(f"[data-search-word='{word}']").click()
            first = page.locator("[data-search-result='1']")
            expect(first).to_be_visible()
            expect(first.locator(".result-summary")).not_to_be_empty()
            if "#" in first.get_attribute("href"):
                expect(first.locator(".result-heading")).not_to_be_empty()
            no_overflow(page, f"例の言葉 {word} {width}")
            rows_fit(page, f"{word} {width}")
            page.screenshot(path=shots / f"example-{width}-{number}.png")
        page.context.close()


def check_ranking(browser, url):
    page = new_page(browser, url, 1280, 800)
    Api(page, status=503)
    open_panel(page)
    missed = []
    for query, paths in RANKED:
        search_afresh(page, query)
        top = page.locator("[data-search-result]").evaluate_all("links => links.slice(0, 3).map(link => link.pathname)")
        if not set(top) & set(paths.split()):
            missed.append(f"{query} → {' '.join(top) or 'なし'}")
        rows_fit(page, query)
    print(f"AIなしの検索: {len(RANKED) - len(missed)}/{len(RANKED)}語が上位3件に入りました。" + "".join(f"\n  外れ {line}" for line in missed))
    assert len(missed) <= len(RANKED) * .15, f"{len(missed)}語が外れた"
    # サイトにない語が混ざったら「近いページ」と伝え、ない語だけなら何も出さない。
    for query in ("キントーン 連携", "ドローン 研修", "ほけん 相談"):
        search_afresh(page, query)
        expect(page.locator("[data-search-status]")).to_contain_text("近いページ")
    search_afresh(page, "ドローン")
    expect(page.locator("[data-search-result]")).to_have_count(0)
    page.context.close()


def check_zoom_and_no_script(browser, url):
    # 1280pxの画面を400%に拡大した広さ。
    page = new_page(browser, url, 320, 225)
    Api(page)
    box = open_panel(page)
    box.fill("議事録")
    last = page.locator("[data-search-result]").last
    last.scroll_into_view_if_needed()
    expect(last).to_be_in_viewport()
    no_overflow(page, "400%")
    page.context.close()
    for width in (320, 901, 1440):
        page = new_page(browser, url, width, java_script_enabled=False)
        link = page.locator(".search-entry").get_by_role("link", name="よくある質問")
        expect(link).to_be_visible()
        expect(page.locator("[data-search-open]")).to_be_hidden()
        box = link.bounding_box()
        assert box["x"] + box["width"] <= width, (width, box)
        page.context.close()


def check_script_failure(browser, url):
    # JavaScriptが届かなかったときは、押しても動かないボタンを残さない。
    context = browser.new_context(viewport={"width": 390, "height": 800})
    page = context.new_page()
    page.route("**/_astro/*.js", lambda route: route.abort())
    page.goto(url + "/", wait_until="load")
    expect(page.locator("[data-search-open]")).to_be_hidden()
    expect(page.locator(".search-entry").get_by_role("link", name="よくある質問")).to_be_visible()
    context.close()


CHECKS = (check_script_failure, check_flow, check_enter_and_navigation, check_not_sent, check_limits, check_messages, check_keeps_reading_place, check_still_pointer,
          check_forgets_on_close, check_composition, check_recovers, check_reveals_hidden, check_ranking, check_zoom_and_no_script)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--chrome")
    options = parser.parse_args()
    shots = options.output / "search"
    shots.mkdir(parents=True, exist_ok=True)
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=options.chrome)
        for check in (partial(check_entry, shots=shots), partial(check_examples, shots=shots), *CHECKS):
            name = getattr(check, "func", check).__name__
            try:
                check(browser, options.url.rstrip("/"))
                print(f"合格 {name}")
            except AssertionError as error:
                failures.append(name)
                print(f"不合格 {name}: {str(error)[:600]}")
        browser.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
