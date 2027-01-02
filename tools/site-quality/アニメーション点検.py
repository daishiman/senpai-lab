#!/usr/bin/env python3
"""静的サイトでスクロール、写真、展開操作の実アニメーションと軽減設定を確認する。"""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


SITE = json.loads((Path(__file__).resolve().parents[2] / "site/src/data/site.json").read_text(encoding="utf-8"))
SHIFT_Y = "element => Number.parseFloat(getComputedStyle(element).translate.split(' ')[1] ?? 0)"


PROBE = """() => {
  const probe = window.motionProbe = { css: [], scripted: [], counts: {}, together: [] };
  for (const type of ['animationstart', 'transitionrun']) {
    document.addEventListener(type, event => {
      probe.css.push({
        name: event.animationName ?? event.propertyName,
        target: event.target.tagName,
        pseudo: event.pseudoElement,
        textMotion: event.target.closest('[data-text-motion]')?.dataset.textMotion ?? null,
        phrase: event.target.matches('.motion-phrase')
      });
    }, true);
  }
  const animate = Element.prototype.animate;
  Element.prototype.animate = function (frames, options) {
    // 見出しの動きはCSSだけに任せる。JavaScriptからも動かすと、二重に動いて読み込む量も増える。
    if (['H1', 'H2'].includes(this.tagName)) probe.scripted.push(this.id || this.textContent.trim());
    return animate.call(this, frames, options);
  };
  function sample() {
    const moving = [];
    for (const number of document.querySelectorAll('[data-count-to]')) {
      const key = number.dataset.countTo;
      // HTMLの解析途中では、親の属性が先に作られ、数値を表示する子要素はまだ存在しないことがある。
      const animation = number.querySelector('[data-count-display]');
      const valueElement = number.querySelector('[data-count-value]');
      if (!animation || !valueElement) continue;
      const values = probe.counts[key] ??= [];
      const value = number.hasAttribute('data-counting') ? animation.dataset.shown : valueElement.textContent;
      if (values.at(-1) !== value) {
        // 画面の外で開始の額へ替わる瞬間は、動きに数えない。
        if (values.length && values.at(-1) !== valueElement.textContent) moving.push(key);
        values.push(value);
      }
    }
    // 数字どうしだけでなく、一文と数字も同時に動かさない。終わり際の1割は、描画の遅れの分として見逃す。
    if (moving.length) for (const phrase of document.querySelectorAll('[data-key-phrase]')) {
      for (const { currentTime, effect } of phrase.getAnimations()) {
        if (currentTime !== null && currentTime < effect.getComputedTiming().endTime * .9) moving.push('一文');
      }
    }
    if (moving.length > 1) probe.together.push(moving);
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
}"""


# ページの題名（h1）が、読み込みの直後に入ってくる形。章の見出しはscroll-motion.cssが全ページ共通で動かす。
TEXT_MOTION = {
    "/": "stagger",
    "/services/": "arrive",
    "/services/ai-adoption/": "stagger",
    "/services/training/": "stagger",
    "/services/workflows/": "stagger",
    "/about/": "arrive",
    "/about/approach/": "arrive",
    "/works/": "arrive",
    "/works/akashi-ai-lab/": "stagger",
    "/works/hyogo-ai/": "stagger",
    "/works/practice/": "arrive",
}
TEXT_ENTRY_ANIMATIONS = {"title-arrive", "phrase-arrive", "text-arrive", "item-arrive"}


def probe(page):
    return page.evaluate("window.motionProbe")


def wait_css(page, name):
    page.wait_for_function("(name) => window.motionProbe.css.some(e => e.name === name)", arg=name)


def render_frames(page):
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))))")


def settle(target):
    """位置が8回の描画で続けて変わらなくなるまで待つ。決まった秒数で待つと、速いPCでは長すぎ、混んだPCでは足りない。"""
    target.evaluate("""element => new Promise((resolve, reject) => {
      let last = null, same = 0, frames = 0;
      const look = () => {
        const top = Math.round(element.getBoundingClientRect().top);
        same = top === last ? same + 1 : 0;
        last = top;
        if (same >= 8) resolve();
        else if (++frames > 300) reject(new Error('位置が落ち着かない: ' + element.textContent.trim().slice(0, 30)));
        else requestAnimationFrame(look);
      };
      requestAnimationFrame(look);
    })""")


def press_in_place(page, button):
    """人がマウスで押すのと同じに、画面を送らず見えている場所を押す。clickは固定の部品でも画面を送ることがある。"""
    box = button.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    render_frames(page)


def text_entry_events(page):
    return [event for event in probe(page)["css"] if event["name"] in TEXT_ENTRY_ANIMATIONS]


def published_routes(page, origin):
    response = page.request.get(origin + "/content-journey.json")
    assert response.ok
    paths = sorted(node["path"] for node in response.json()["nodes"] if node["path"].startswith("/"))
    assert set(TEXT_MOTION).issubset(paths), paths
    return paths


def check_text_markers(page, route):
    entry = TEXT_MOTION.get(route)
    main = page.locator('main')
    heading = main.locator('h1')
    expect(heading).to_have_count(1)
    expect(heading).to_be_visible()
    assert heading.get_attribute('data-text-motion') == entry, route
    markers = main.locator('[data-text-motion]').evaluate_all('''elements => elements.map(element => ({
      tag: element.tagName, motion: element.dataset.textMotion, id: element.id
    }))''')
    if entry:
        assert markers.pop(0) == {"tag": "H1", "motion": entry, "id": heading.get_attribute('id') or ""}, (route, markers)
    assert not markers, (route, "題名のほかに読み込み直後の動きが付いている", markers)
    phrases = heading.locator(':scope > .motion-phrase')
    assert phrases.count() == (2 if entry == "stagger" else 0), route
    assert heading.evaluate('''element => [element, ...element.querySelectorAll('.motion-phrase')].every(part => {
      const style = getComputedStyle(part);
      return part.textContent.trim() && style.visibility === 'visible' && Number(style.opacity) === 1;
    })'''), route
    assert main.evaluate('''element => element.innerText.trim().length > element.querySelector('h1').innerText.trim().length'''), route


def check_link_contract(page, route):
    # JSが無効でも自社リンクは現在のタブ、外部Webリンクは新しいタブで開く。
    errors = page.locator('a[href]').evaluate_all(r"""links => links.flatMap(link => {
      const href = link.getAttribute('href');
      const url = new URL(href, document.baseURI);
      const expectedNewTab = href.trim() && ['http:', 'https:'].includes(url.protocol)
        && url.origin !== location.origin && !link.hasAttribute('download');
      const description = link.getAttribute('aria-describedby')?.split(/\s+/) ?? [];
      const correct = expectedNewTab
        ? link.target === '_blank' && link.relList.contains('noopener') && description.includes('new-tab-description')
          && !!document.getElementById('new-tab-description')
        : (!link.target || link.target === '_self') && !description.includes('new-tab-description');
      return correct ? [] : [{href, target: link.target, rel: link.rel}];
    })""")
    assert not errors, (route, errors)


def check_text_contract(page, origin, report, original_text, routes=None):
    # 実際の公開ページ一覧から毎回対象を取り直し、新しく追加された記事・規約にも静的表示の契約を適用する。
    for route in routes if routes is not None else published_routes(page, origin):
        entry = TEXT_MOTION.get(route)
        page.goto(origin + route, wait_until="domcontentloaded")
        check_text_markers(page, route)
        check_link_contract(page, route)
        for name, selector in (("数字", "[data-count-to]"), ("一文", "[data-key-phrase]")):
            assert page.locator(selector).count() <= 2, f"動かす{name}は1ページに2か所まで（site/src/data/emphasis-motion.ts）: {route}"
        assert page.locator('.faq-section').evaluate_all('''sections => sections.every(section =>
          [...section.querySelectorAll('.question')].filter(item => !item.closest('.more-fold')).length <= 5)'''), \
            f"最初に見せる質問は5件まで（site/src/data/first-view.ts）: {route}"
        original_text[route] = page.locator('main h1, main h2').all_text_contents()
        if entry == "stagger":
            page.wait_for_function("window.motionProbe.css.filter(event => event.name === 'phrase-arrive').length >= 2")
            assert page.locator('main h1 > .motion-phrase').evaluate_all('''parts => parts.map(part => {
              const style = getComputedStyle(part);
              return [style.animationDuration, style.animationDelay];
            })''') == [["0.24s", "0s"], ["0.24s", "0.06s"]], route
            assert len(text_entry_events(page)) == 2 and all(
                event["name"] == "phrase-arrive" and event["textMotion"] == "stagger" and event["phrase"]
                for event in text_entry_events(page)), (route, text_entry_events(page))
        elif entry == "arrive":
            wait_css(page, "title-arrive")
            assert [(event["name"], event["target"], event["textMotion"]) for event in text_entry_events(page)] == [
                ("title-arrive", "H1", "arrive")], (route, text_entry_events(page))
        else:
            render_frames(page)
            assert not text_entry_events(page), (route, text_entry_events(page))

        # 章の見出しまで読み進め、ページの端まで行って戻っても、題名の動きは増えない。
        heading = page.locator('main h2').evaluate_all('''headings => headings.findIndex(heading => heading.getClientRects().length
          && !heading.closest('dialog') && heading.getBoundingClientRect().top >= innerHeight)''')
        if heading >= 0:
            page.locator('main h2').nth(heading).evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
            render_frames(page)
        for place in ("document.body.scrollHeight", "0"):
            page.evaluate(f"scrollTo({{top:{place},behavior:'instant'}})")
            render_frames(page)
        assert not probe(page)["scripted"], (route, "見出しをJavaScriptで動かしている", probe(page)["scripted"])
        assert len(text_entry_events(page)) == (2 if entry == "stagger" else 1 if entry else 0), (route, text_entry_events(page))
        report.append({"route": route, "entry": entry, "viewport": page.viewport_size})


def check_text_without_javascript(page, origin, original_text):
    # JSなしの通常表示・軽減設定でも、本文と見出しがHTMLに残り、見えなくなったり二重化したりしない。
    for route, headings in original_text.items():
        page.emulate_media(reduced_motion="no-preference")
        page.goto(origin + route, wait_until="load")
        check_text_markers(page, route)
        check_link_contract(page, route)
        assert page.locator('main h1, main h2').all_text_contents() == headings, route
        page.emulate_media(reduced_motion="reduce")
        assert page.locator('main').evaluate('''element => {
          const heading = element.querySelector('h1');
          return element.innerText.trim().length > heading.innerText.trim().length
            && Array.from(element.querySelectorAll('h1, h2, .motion-phrase')).every(part =>
              getComputedStyle(part).animationName === 'none');
        }'''), route


def wait_active_element(page, locator):
    # Playwrightのto_be_focusedは文書全体がOS上でアクティブかも判定する。
    # バックグラウンド検査ではDOMのフォーカス先を確認し、実際のキー操作で移動を検証する。
    element = locator.element_handle(timeout=10000)
    try:
        page.wait_for_function("element => element.ownerDocument.activeElement === element", arg=element, timeout=10000)
    except Exception:
        print(page.evaluate("""() => ({
          documentFocused: document.hasFocus(), visibility: document.visibilityState,
          activeElement: document.activeElement?.outerHTML.slice(0, 250)
        })"""), flush=True)
        raise
    finally:
        element.dispose()
    if not page.evaluate("document.hasFocus()"):
        print("バックグラウンドの文書内でフォーカス先を確認しました。", flush=True)


def visible_count(page, value, reduce):
    number = page.locator(f'[data-count-to="{value}"]').first
    number.evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    if reduce:
        render_frames(page)
    else:
        page.wait_for_function("value => window.motionProbe.counts[value]?.length > 2", arg=str(value))
    page.wait_for_function("""value => {
      const number = document.querySelector(`[data-count-to="${value}"]`);
      return !number.hasAttribute('data-counting') && !number.querySelector('[data-count-display]').dataset.shown;
    }""", arg=str(value))
    assert number.inner_text() == str(value)
    assert not number.evaluate("element => element.hasAttribute('data-counting')")


def check_home(page, origin, reduce):
    page.goto(origin + "/", wait_until="load")
    render_frames(page)
    if reduce:
        assert page.locator('.hero h1 span').first.evaluate("element => getComputedStyle(element).animationName === 'none'")
    else:
        wait_css(page, "phrase-arrive")
    assert page.locator('[data-display-photo]').nth(1).get_attribute("src") is None
    services = page.locator('#services')
    services.evaluate("(element) => element.scrollIntoView({block:'start',behavior:'instant'})")
    render_frames(page)
    if not reduce:
        wait_css(page, "draw-line")
    assert not probe(page)["scripted"], "見出しをJavaScriptで動かしている"

    page.locator('[data-open-guide]').click()
    dialog = page.locator('#service-guide-dialog')
    assert dialog.evaluate("(element) => element.open")
    if not reduce:
        wait_css(page, "transform")
    else:
        assert dialog.evaluate("(element) => getComputedStyle(element).transitionDuration.split(',').every(v => parseFloat(v) === 0)")
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('#service-guide-dialog').open")
    dialog.wait_for(state="hidden")
    page.wait_for_function("document.activeElement.matches('[data-open-guide]')")

    photo = page.locator('[data-display-photo]').nth(1)
    page.get_by_role("button", name="勉強会", exact=True).click()
    page.wait_for_function("document.querySelectorAll('[data-display-photo]')[1].hasAttribute('data-active')")
    assert photo.evaluate("(element) => element.complete && element.naturalWidth > 0")
    if not reduce:
        page.wait_for_function("window.motionProbe.css.some(e => e.target === 'IMG' && e.name === 'opacity')")
    page.wait_for_function("getComputedStyle(document.querySelectorAll('[data-display-photo]')[1]).opacity === '1'")

    page.locator('.photo-enlarge').click()
    assert page.locator('#activity-photo-dialog').evaluate("(element) => element.open")
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('#activity-photo-dialog').open")
    page.locator('#activity-photo-dialog').wait_for(state="hidden")
    page.wait_for_function("document.activeElement.matches('.photo-enlarge')")
    study_button = page.get_by_role("button", name="勉強会", exact=True)
    event_button = page.get_by_role("button", name="主催イベント", exact=True)
    page.bring_to_front()
    study_button.focus()
    wait_active_element(page, study_button)
    page.keyboard.press("ArrowLeft")
    expect(event_button).to_have_attribute("aria-pressed", "true", timeout=10000)
    wait_active_element(page, event_button)
    expect(page.locator('[data-display-photo]').first).to_have_attribute("data-active", "", timeout=10000)
    page.keyboard.press("ArrowRight")
    expect(study_button).to_have_attribute("aria-pressed", "true", timeout=10000)
    wait_active_element(page, study_button)
    expect(photo).to_have_attribute("data-active", "", timeout=10000)


def check_scroll_motion(page, origin, reduce):
    """スクロールに合わせた動き（scroll-motion.css）が、軽い指定だけで動き、軽減設定で止まり、移動先を隠さないこと。"""
    for route in ("/", "/services/", "/articles/"):
        page.goto(origin + route, wait_until="load")
        render_frames(page)
        motions = page.evaluate("""() => document.getAnimations()
          .filter(a => /^(card-rise|item-rise|title-rise|photo-near|pin-read)$/.test(a.animationName ?? ''))
          .map(a => ({
            name: a.animationName, clock: a.timeline instanceof DocumentTimeline,
            properties: [...new Set(a.effect.getKeyframes().flatMap(Object.keys))]
              .filter(key => !['offset', 'computedOffset', 'easing', 'composite'].includes(key))
          }))""")
        if reduce:
            assert not motions, (route, motions)
            moved = page.locator('main :is(section, .section-band, .group-card, .service-links > li, .title-text, .group-head > *, section > p)').evaluate_all(
                "items => items.filter(item => getComputedStyle(item).translate !== 'none').map(item => item.outerHTML.slice(0, 80))")
            assert not moved, (route, moved)
            continue
        names = {motion["name"] for motion in motions}
        expected = {"/": {"card-rise", "item-rise", "photo-near"}, "/services/": {"card-rise", "item-rise"}, "/articles/": {"card-rise"}}[route]
        # 見出しの文字の動きは、見出しのあるどのページにも付く。
        expected = expected | {"title-rise"}
        # 読み進みの線は題名を固定する画面だけに出る。トップとサービス一覧の狭い画面では、目次の帯がその役目をする。
        if page.locator(".pin-track").evaluate_all("items => items.some(item => getComputedStyle(item).display !== 'none')"):
            expected = expected | {"pin-read"}
        else:
            assert page.viewport_size["width"] < 1024 and route != "/articles/", (route, page.viewport_size)
        assert expected <= names, (route, names)
        for motion in motions:
            # 位置と大きさだけなら、文字の並べ直しや塗り直しが起きない。
            assert set(motion["properties"]) <= {"translate", "scale"}, (route, motion)
            # すべてスクロールに合わせて動く。時間で動き続けるものを作らない。
            assert not motion["clock"], (route, motion)

    page.goto(origin + "/", wait_until="load")
    card = page.locator('.section-band:has(#reading)')
    if not reduce:
        card.evaluate("element => scrollTo({top: scrollY + element.getBoundingClientRect().top - innerHeight, behavior: 'instant'})")
        render_frames(page)
        assert card.evaluate(SHIFT_Y) > 8, "画面の下端から入る面が動いていない"
    card.evaluate("element => element.scrollIntoView({block: 'start', behavior: 'instant'})")
    render_frames(page)
    assert card.evaluate(SHIFT_Y) == 0, "読む位置に来た面が止まっていない"
    check_text_motion(page, origin, reduce)

    # サービス一覧・活動・明石AIラボは、面と一緒に上がる題名そのものが移動先になる。
    for route in ("/", "/faq/", "/services/", "/works/", "/works/akashi-ai-lab/"):
        check_outline_targets(page, origin + route)


def check_text_motion(page, origin, reduce):
    """見出しの文字が、画面の下端では下がり、読む位置では止まること。淡い緑の行と、読む文章は動かないこと。"""
    page.goto(origin + "/about/profile/", wait_until="load")
    render_frames(page)
    title = page.locator('h2#principles-title')
    words = title.locator(':scope > .title-text')
    expect(words).to_have_count(1)
    paragraph = page.locator('section:has(> h2#principles-title) > p').first
    for target, mark in ((words, "見出しの文字"), (paragraph, "段落")):
        target.evaluate("element => scrollTo({top: scrollY + element.getBoundingClientRect().top - innerHeight + 48, behavior: 'instant'})")
        render_frames(page)
        moved = target.evaluate(SHIFT_Y)
        assert (moved > 4) if target is words and not reduce else (moved == 0), (mark, moved)
        assert title.evaluate(SHIFT_Y) == 0, "見出しの淡い緑の行が動いている"
        # 低い画面では、中央に来たとき動き終わる直前になる。1px未満は目に見えないので、残りがないことは画面の上で確かめる。
        for block, rest in (("center", 1), ("start", .001)):
            target.evaluate("(element, block) => element.scrollIntoView({block, behavior: 'instant'})", block)
            render_frames(page)
            left = target.evaluate(SHIFT_Y)
            assert abs(left) < rest, (mark, block, left, "読む位置で止まっていない")


def play_count(page, number, goal):
    """数字を見える位置へ送り、数え終わるまで待つ。混んだPCで描画が飛び、途中の額が残らなかった回だけ、開き直して測り直す。"""
    for _ in range(3):
        number.evaluate("element => element.scrollIntoView({block: 'center', behavior: 'instant'})")
        page.wait_for_function("element => element.hasAttribute('data-landed')", arg=number.element_handle())
        render_frames(page)
        seen = probe(page)
        if len(seen["counts"][goal]) > 3:
            return
        assert not seen["together"], (goal, "複数の数字が同時に動いている")
        page.reload(wait_until="load")
    raise AssertionError((goal, seen["counts"][goal], "途中の額が見えない"))


def check_key_numbers(page, origin, reduce):
    """料金は上から下がって正しい額で一度だけ止まり、上がらないこと。HTMLの文字は常に正しい額であること。"""
    yen = lambda text: int(re.sub(r"\D", "", text))
    for route in ("/", "/services/", "/services/workflows/", "/services/ai-adoption/", "/services/training/"):
        page.goto(origin + route, wait_until="load")
        # 冒頭の一文が動き終わってから数字を見る。順番待ちは別に確かめる。
        numbers = page.locator('main [data-count-to][data-count-unit^="円"]')
        assert numbers.count() == (2 if route in ("/services/workflows/", "/services/ai-adoption/") else 1), route
        for number in numbers.all():
            goal = number.get_attribute("data-count-to")
            amount = number.evaluate("element => element.textContent")
            assert yen(amount) == int(goal), (route, amount, "HTMLの金額が違う")
            if not reduce:
                play_count(page, number, goal)
            for _ in range(2):
                number.evaluate("element => element.scrollIntoView({block: 'center', behavior: 'instant'})")
                render_frames(page)
                assert number.evaluate("element => element.textContent") == amount, (route, "動きの途中の額が文字として残っている")
                page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
                render_frames(page)
            shown = probe(page)["counts"][goal]
            # 読み込みの直後に画面の外で開始の額へ替わる。その前の1回だけは、見えない場所の正しい額が記録される。
            values = [yen(text) for text in shown]
            moved = values[1:] if values[0] == int(goal) else values
            if reduce:
                assert shown == [amount], (route, shown)
            else:
                assert moved[0] == int(number.get_attribute("data-count-from")) and moved[-1] == int(goal), (route, values)
                assert moved == sorted(set(moved), reverse=True), (route, values, "料金が上がって見える")
        assert not probe(page)["together"], (route, "複数の数字が同時に動いている")

    if reduce:
        return
    # 一文が動き始めた直後に料金まで送っても、一文が止まってから数え始める。
    page.goto(origin + "/services/workflows/", wait_until="load")
    page.locator("main [data-key-phrase]").first.evaluate("element => element.scrollIntoView({block: 'center', behavior: 'instant'})")
    wait_css(page, "key-phrase")
    number = page.locator('main [data-count-to][data-count-unit^="円"]').first
    number.evaluate("element => element.scrollIntoView({block: 'center', behavior: 'instant'})")
    page.wait_for_function("element => element.hasAttribute('data-landed')", arg=number.element_handle())
    assert not probe(page)["together"], ("一文と料金が同時に動いている", probe(page)["together"])
    # 下端に少しだけ見えたまま止まっても、開始の額（100万円など）を残さない。
    page.goto(origin + "/services/ai-adoption/", wait_until="load")
    number = page.locator('main [data-count-to][data-count-unit^="円"]').last
    place = """element => {
      const dock = [...document.querySelectorAll('body *')].filter(item => getComputedStyle(item).position === 'fixed' && item.getClientRects().length)
        .map(item => item.getBoundingClientRect()).filter(box => box.width > innerWidth * .9 && box.top > innerHeight / 2);
      const edge = Math.min(innerHeight, ...dock.map(box => box.top)), box = element.getBoundingClientRect();
      scrollTo({top: scrollY + box.top + box.height * .3 - edge, behavior: 'instant'});
    }"""
    number.evaluate(place)
    page.wait_for_function("element => !element.hasAttribute('data-counting') && element.hasAttribute('data-landed')", arg=number.element_handle())
    assert number.locator("[data-count-display]").get_attribute("data-shown") is None


def check_estimate_plan(page, origin):
    """サービスの料金から試算へ進むと、そのサービスの支援料が選ばれ、入力を戻しても変わらないこと。"""
    plan = page.locator("select[name=plan]")
    monthly = {service["slug"]: str(price["amount"]) for service in SITE["services"]
               for price in service.get("prices", []) if price["unit"] == "month"}
    for query, slug, name in (("?plan=workflows", "workflows", "業務自動化"), ("?plan=ai-adoption", "ai-adoption", "導入"),
                              ("?plan=unknown", "ai-adoption", "導入"), ("", "ai-adoption", "導入")):
        amount = monthly[slug]
        page.goto(origin + "/ai-cost/" + query, wait_until="load")
        expect(plan).to_have_value(amount)
        expect(plan.locator("option:checked")).to_have_attribute("data-service", slug)
        assert name in plan.locator("option:checked").text_content(), query
        plan.select_option("0")
        # 入力を変えたあとは「消して戻しますか？」と確かめられる。ここでは「はい」を選ぶ。
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("form:has(select[name=plan])").evaluate("form => form.reset()")
        expect(plan).to_have_value(amount)
        expect(plan.locator("option:checked")).to_have_attribute("data-service", slug)
    page.goto(origin + "/services/workflows/", wait_until="load")
    assert page.locator('main a[href="/ai-cost/?plan=workflows"]').count(), "料金の欄から試算へのリンクがない"


def check_key_phrases(page, origin, reduce):
    """要点の一文は横から一度だけ入り、最後は元の位置で止まること。軽減設定では最初から止まっていること。"""
    place = "element => {const style = getComputedStyle(element); return [style.translate, style.scale, style.opacity]}"
    still = (["none", "none", "1"], ["0px", "1", "1"])
    for route in ("/", "/services/workflows/", "/works/practice/", "/articles/find-the-first-task/"):
        page.goto(origin + route, wait_until="load")
        phrase = page.locator("main [data-key-phrase]").first
        played = "() => window.motionProbe.css.filter(event => event.name === 'key-phrase').length"
        for _ in range(2):
            phrase.evaluate("element => element.scrollIntoView({block: 'center', behavior: 'instant'})")
            render_frames(page)
            if not reduce:
                page.wait_for_function(f"({played})() === 1")
                page.wait_for_function("() => !document.querySelector('main [data-key-phrase]').getAnimations().length")
            assert phrase.evaluate(place) in still, (route, phrase.evaluate(place))
            page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
            render_frames(page)
        assert page.evaluate(played) == (0 if reduce else 1), (route, "一文の動きが一度だけでない")


def check_folds(page, origin):
    """続きは前の項目からそのまま並び、「閉じる」は続きの下にあること。閉じると前の項目とボタンが見えること。"""
    for route in ("/services/workflows/", "/services/ai-adoption/", "/works/practice/", "/works/publishing/", "/about/profile/"):
        page.goto(origin + route, wait_until="load")
        folds = page.locator("main details.more-fold")
        assert folds.count(), route
        close_names = set()
        for fold in folds.all():
            button = fold.locator(":scope > summary")
            button.click()
            # 続きがいくつもあるページで、読み上げでもどれを閉じるボタンか分かること。
            close_names.add(name := button.inner_text().strip())
            assert re.fullmatch(r".+を\s*閉じる", name), (route, name)
            # 件数を書いたボタンは、開いた先に同じ数の項目があること。
            shown = re.search(r"（(\d+)件）", button.locator(".more-label").text_content())
            items = fold.locator(":scope > .more-body").evaluate("body => (body.querySelector(':scope > :is(ul, ol, div)') ?? body).children.length")
            assert not shown or int(shown[1]) == items, (route, name, items)
            # 下からせり上がる途中の位置を測らないよう、動き終わる高さまで送る。
            fold.evaluate("element => scrollTo({top: element.getBoundingClientRect().top + scrollY - innerHeight * .3, behavior: 'instant'})")
            render_frames(page)
            # 開いた中身が上から下りてくる間も、位置を測らない。
            fold.evaluate("""element => Promise.all(element.querySelector(':scope > .more-body').getAnimations()
              .filter(motion => motion.timeline === document.timeline).map(motion => motion.finished))""")
            place = fold.evaluate("""element => {
              const box = item => item.getBoundingClientRect();
              const body = box(element.querySelector(':scope > .more-body')), button = box(element.querySelector(':scope > summary'));
              return {before: body.top - box(element.previousElementSibling).bottom, after: button.top - body.bottom, end: box(element).bottom - button.bottom};
            }""")
            assert -1 <= place["before"] <= 33 and 8 <= place["after"] <= 40 and abs(place["end"]) <= 1, (route, place)
            button.focus()
            page.keyboard.press("Enter")
            render_frames(page)
            closed = fold.evaluate("""element => {
              const button = element.querySelector(':scope > summary').getBoundingClientRect();
              return {open: element.open, top: button.top, bottom: button.bottom, before: element.previousElementSibling.getBoundingClientRect().bottom, height: innerHeight};
            }""")
            assert not closed["open"] and 0 < closed["before"] < closed["top"] and closed["bottom"] <= closed["height"], (route, closed)
            # キーボードで開いたときは、下へ動くボタンではなく続きの先頭へ移る。
            page.keyboard.press("Enter")
            render_frames(page)
            opened = fold.evaluate("""element => {
              const body = element.querySelector(':scope > .more-body');
              return {open: element.open, focus: document.activeElement === body, top: body.getBoundingClientRect().top, height: innerHeight};
            }""")
            assert opened["open"] and opened["focus"] and 0 < opened["top"] < opened["height"], (route, opened)
            button.focus()
            page.keyboard.press("Enter")
            render_frames(page)
        assert len(close_names) == folds.count(), (route, "閉じるボタンの読み上げ名が重なっている", close_names)

    # 途中で切れた共有URLでも、ボタンは使える。
    page.goto(origin + "/services/workflows/#%E3%81", wait_until="load")
    fold = page.locator("main details.more-fold").first
    fold.locator(":scope > summary").focus()
    page.keyboard.press("Enter")
    expect(fold.locator(":scope > .more-body")).to_be_focused()

    # 支援を選び分ける案内から、行き先の想定例が開いた状態で見える。
    page.goto(origin + "/services/ai-adoption/", wait_until="load")
    page.locator("main .example-next a").click()
    expect(page).to_have_url(origin + "/services/workflows/#example-fax-order")
    example = page.locator("#example-fax-order")
    expect(example).to_have_attribute("open", "")
    expect(example.locator(":scope > summary")).to_be_in_viewport()

    # FAQ一覧でも6件目以降は「続き」に入る。共有URLで来たときは分野と続きの両方が開く。
    page.goto(origin + "/faq/", wait_until="load")
    later = page.locator(".faq-category .more-fold [data-faq-id]").first
    target = later.get_attribute("id")
    page.goto("about:blank")
    page.goto(f"{origin}/faq/#{target}", wait_until="load")
    expect(page.locator(f"#{target}")).to_have_attribute("open", "")
    expect(page.locator(f"#{target} > summary")).to_be_in_viewport()


# 目次移動と共有リンクは上部3分の1に残る欄を測る。本文の読める範囲では検索欄の位置を限定しない。
STICKY_BOTTOM = """
  const stickyBottom = (bars, topLimit = innerHeight / 3) => Math.max(...bars
    .filter(bar => bar && getComputedStyle(bar).position === 'sticky')
    .map(bar => bar.getBoundingClientRect())
    .filter(box => box.top < topLimit)
    .map(box => box.bottom));
"""


def check_outline_targets(page, url):
    """動きの途中で位置が変わっても、目次から移動した見出しが、ヘッダー・目次・検索バーに隠れないこと。"""
    page.goto(url, wait_until="load")
    targets = page.locator('[data-page-outline] nav a[href^="#"]').evaluate_all("links => [...new Set(links.map(link => link.hash))]")
    assert targets, url
    for target in targets:
        page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
        render_frames(page)
        page.evaluate("hash => [...document.querySelectorAll('[data-page-outline] nav a')].find(link => link.hash === hash).click()", target)
        render_frames(page)
        position = page.evaluate("""hash => {
          """ + STICKY_BOTTOM + """
          const place = document.getElementById(decodeURIComponent(hash.slice(1)));
          const heading = place.matches('h2, h3, summary') ? place : place.querySelector('h2, h3, summary') ?? place;
          const bars = ['.site-header', '[data-find-bar]', ...(innerWidth < 1024 ? ['[data-page-outline]'] : [])]
            .map(name => document.querySelector(name));
          const end = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
          return {top: heading.getBoundingClientRect().top, fixed: stickyBottom(bars), height: innerHeight, end};
        }""", target)
        assert position["top"] >= position["fixed"] - 1, (url, target, position)
        assert position["end"] or position["top"] <= position["fixed"] + position["height"] * .3, (url, target, position)


def check_targets_below_pinned_title(page, origin):
    """共有URLと関連質問で開いた文章が、上に残る題名・検索バー・ヘッダーの下に隠れないこと。"""
    hidden_by = """element => {
      """ + STICKY_BOTTOM + """
      const box = element.getBoundingClientRect();
      const bars = [...document.querySelectorAll('.site-header, .find-bar, .pinned-title[data-stuck]')]
        .filter(bar => bar.getClientRects().length);
      return Math.round(stickyBottom(bars) - box.top);
    }"""
    for route, selector in (("/faq/", "details[data-faq-id]"), ("/works/practice/", "main article[id], details[data-faq-id]"),
                            ("/services/workflows/", "details[data-faq-id]"), ("/works/hyogo-ai/", "details[data-faq-id]")):
        page.goto(origin + route, wait_until="load")
        targets = page.locator(selector).evaluate_all("items => items.filter(item => item.id).slice(0, 8).map(item => item.id)")
        assert targets, route
        for target in targets:
            page.goto("about:blank")
            page.goto(f"{origin}{route}#{target}", wait_until="load")
            heading = page.locator(f'[id="{target}"] :is(summary, h2, h3, h4)').first
            settle(heading)
            covered = heading.evaluate(hidden_by)
            assert covered <= 1, (route, target, covered)

    # 目次で選んだ章が、着いた後に「いまの章」として示されること。余白だけを変えると1つ前の章になる。
    page.goto(origin + "/articles/", wait_until="load")
    article = page.locator('main a[href^="/articles/"]').first.get_attribute("href").split("#")[0]
    for route in (article, "/services/workflows/"):
        page.goto(origin + route, wait_until="load")
        links = page.locator('[data-page-outline] nav a[href^="#"]')
        for index in range(links.count()):
            page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
            render_frames(page)
            links.nth(index).evaluate("link => link.click()")
            expect(links.nth(index)).to_have_attribute("aria-current", re.compile(".+"))

    # 分野をまたぐ関連質問では、移動を始めた時点で行き先の面がまだ上がりきっていない。
    page.goto(origin + "/faq/", wait_until="load")
    first = page.locator('details[data-faq-id="first-task"]')
    first.evaluate("""item => {
      for (let fold = item.parentElement; fold; fold = fold.parentElement) if (fold.tagName === 'DETAILS') fold.open = true;
      item.querySelector('summary').click();
    }""")
    link = first.locator('a[data-suggest][href^="#"]').first
    suggested = link.get_attribute("data-suggest")
    link.click()
    question = page.locator(f'details[data-faq-id="{suggested}"]')
    expect(question).to_have_js_property("open", True)
    opened = question.locator(':scope > summary')
    settle(opened)
    covered = opened.evaluate(hidden_by)
    assert covered <= 1, ("関連質問", suggested, covered)


def check_sections(page, origin, reduce):
    page.goto(origin + "/services/workflows/", wait_until="load")
    page.locator('#agreement').evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert not any(event["name"] == "reveal-rule" for event in probe(page)["css"])
    examples = page.locator('details.workflow-example')
    assert examples.count() >= 3
    # 最初に見せる例は3件まで。残りは「ほかの想定例も見る」を押すと、その場で続きが並ぶ。
    assert page.locator('details.workflow-example:visible').count() == 3
    fold = page.locator('details.more-fold:has(details.workflow-example)')
    fold.locator(':scope > summary').click()
    expect(examples.last).to_be_visible()
    for example in examples.all():
        expect(example.locator('summary')).to_contain_text('想定例')
        if not example.evaluate("element => element.open"):
            example.locator('summary').click()
        steps = example.locator('[data-workflow-step]')
        assert steps.count() in (4, 5)
        for step in steps.all():
            expect(step.locator('h3')).to_be_visible()
            expect(step.locator('[data-workflow-description]')).to_be_visible()
    check_flow_motion(page, reduce)
    for route in ("/services/ai-adoption/", "/services/training/", "/contact/"):
        page.goto(origin + route, wait_until="load")
        check_flow_motion(page, reduce)
    page.goto(origin + "/articles/", wait_until="load")
    page.locator('.article-list > li').last.evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert not any(event["name"] in {"reveal-rule", "flow-connector"} for event in probe(page)["css"])
    page.goto(origin + "/articles/find-the-first-task/", wait_until="load")
    # 関連する発信は各段落・節に移動した。動画IDと該当時刻を保ち、指定の外部ブラウザー用URLに統一する。
    for source_id, url in (
        ('youtube-hearing', 'https://youtu.be/xNku461riB8?openExternalBrowser=1&t=692s'),
        ('youtube-method', 'https://youtu.be/xNku461riB8?openExternalBrowser=1&t=857s'),
        ('youtube-prototype', 'https://youtu.be/nBNrpuMliV0?openExternalBrowser=1&t=501s'),
    ):
        links = page.locator(f'main a[data-source-id="{source_id}"]:visible')
        assert links.count() >= 1
        for link in links.all():
            expect(link).to_have_attribute('href', url)
            expect(link).to_have_attribute('target', '_blank')
            expect(link).to_be_visible()
    page.goto(origin + "/articles/ai-harness-design/", wait_until="load")
    cite = page.locator('main p a[data-source-id="note-harness-overevaluation"]')
    expect(cite).to_have_count(1)
    expect(cite).to_have_attribute('href', 'https://note.com/ishida_man/n/n7fa18bdf7158')
    expect(cite).to_have_attribute('target', '_blank')
    expect(cite).to_be_visible()
    assert len(cite.inner_text()) > 12
    destination = cite.get_attribute('href')
    page.context.route(destination, lambda route: route.fulfill(status=200, content_type="text/html", body="<title>外部記事</title>"))
    try:
        with page.expect_popup() as new_tab:
            cite.click()
        article = new_tab.value
        expect(article).to_have_url(destination)
        expect(page).to_have_url(origin + "/articles/ai-harness-design/")
        article.close()
    finally:
        page.context.unroute(destination)
    page.goto(origin + "/faq/", wait_until="load")
    page.locator('.faq-category .faq-fold > summary').first.click()
    question = page.locator('details.question').first
    references = question.locator('.reference-body a[data-source-id]')
    assert references.count() > 0
    expect(question.locator('summary .video-mark')).to_be_visible()
    expect(question.locator('.reference-body .video-link-card')).to_be_hidden()
    expect(references.first).to_be_hidden()
    question.locator(':scope > summary').click()
    assert question.evaluate("(element) => element.open")
    assert question.locator('details').count() == 0
    expect(question.locator('.reference-body .video-link-card')).to_be_visible()
    for reference in references.all():
        expect(reference).to_be_visible()
    if not reduce:
        wait_css(page, "disclose-content")
    for route in ("/works/", "/about/profile/"):
        page.goto(origin + route, wait_until="load")
        visible_count(page, 120, reduce)
        if reduce:
            assert probe(page)["counts"].get("120") == ["120"]
        else:
            assert len(probe(page)["counts"]["120"]) > 1, probe(page)
        if reduce:
            assert not probe(page)["scripted"]
            assert not probe(page)["css"]


def check_flow_motion(page, reduce):
    # 線だけを一度動かし、説明の全文、番号、既存の接続関係はそのまま保つ。
    flow = page.locator('.service-flow:has([data-motion-flow-step])')
    expect(flow).to_have_count(1)
    text = flow.inner_text()
    steps = flow.locator('.flow-steps > li')
    connectors = flow.locator('[data-motion-flow-step]')
    assert connectors.count() == steps.count() - 1
    for connector in connectors.all():
        connector.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
        if not reduce:
            expect(connector).to_have_attribute("data-revealed", "")
        render_frames(page)
        assert connector.locator('.flow-copy').is_visible()
        assert connector.evaluate("element => getComputedStyle(element, '::before').content !== 'none'")
    count = lambda: sum(event["name"] == "flow-connector" and event["pseudo"] == "::before" for event in probe(page)["css"])
    if not reduce:
        page.wait_for_function("count => window.motionProbe.css.filter(e => e.name === 'flow-connector').length === count", arg=connectors.count())
    assert count() == (0 if reduce else connectors.count()), probe(page)
    page.evaluate("scrollTo({top:0,behavior:'instant'})")
    render_frames(page)
    connectors.first.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert count() == (0 if reduce else connectors.count()), probe(page)
    assert flow.inner_text() == text


def check_motion_changes(page, origin):
    # 軽減中に通り過ぎた線は解除しても引き直さず、章の見出しはスクロールに合わせた動きへ戻る。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/", wait_until="load")
    page.locator('#services').evaluate("element => element.scrollIntoView({block:'start',behavior:'instant'})")
    render_frames(page)
    title_motions = "() => document.getAnimations().filter(animation => animation.animationName === 'title-rise').length"
    for _ in range(2):
        assert page.evaluate(title_motions) == 0, "軽減設定で見出しの動きが残っている"
        page.emulate_media(reduced_motion="no-preference")
        render_frames(page)
        assert page.evaluate(title_motions) > 0, "軽減設定を解除しても見出しの動きが戻らない"
        assert not any(event["name"] == "draw-line" for event in probe(page)["css"]), "軽減中に通過したセクションが再演出された"
        assert not text_entry_events(page), "軽減設定解除後に冒頭見出しが再演出された"
        page.emulate_media(reduced_motion="reduce")
        render_frames(page)
    page.emulate_media(reduced_motion="no-preference")

    # カウントアップの途中で軽減した場合は確定値へ直ちに戻り、解除しても再開しない。
    page.goto(origin + "/works/", wait_until="load")
    number = page.locator('[data-count-to="120"]').first
    number.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_function("window.motionProbe.counts['120'].length > 2")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function("!document.querySelector('[data-count-to=\"120\"]').hasAttribute('data-counting')")
    assert number.inner_text() == "120"
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert number.inner_text() == "120"
    assert not number.evaluate("element => element.hasAttribute('data-counting')")

    # 開いたままのFAQも設定解除だけで動かない。次に開く操作では通常の演出を行う。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/faq/", wait_until="load")
    page.locator('.faq-category .faq-fold > summary').first.click()
    question = page.locator('details.question > summary').first
    question.click()
    page.wait_for_function("document.querySelector('details.question').open")
    render_frames(page)
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert not any(event["name"] == "disclose-content" for event in probe(page)["css"])
    question.click()
    page.wait_for_function("!document.querySelector('details.question').open")
    question.click()
    wait_css(page, "disclose-content")

    # 相談の流れも独立した部品として使え、軽減解除だけで読んだ線が再生されない。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/contact/", wait_until="load")
    check_flow_motion(page, True)
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert not any(event["name"] == "flow-connector" for event in probe(page)["css"])

    page.goto(origin + "/contact/", wait_until="load")
    check_flow_motion(page, False)


def check_press_motion(page, origin, reduce):
    """ボタンは触れても位置が変わらず、押している間だけ沈むこと。矢印は触れたときに進む向きへ寄ること。"""
    page.goto(origin + '/', wait_until='load')
    button = page.locator('main a.action[data-contact-channel="google-form"]').first
    expect(button).to_be_visible()
    assert button.get_attribute('href').startswith('https://docs.google.com/forms/')
    if page.viewport_size['width'] < 1024:
        return
    shape = "element => getComputedStyle(element).transform"
    still = "element => element.getAnimations({subtree: true}).every(animation => animation.playState !== 'running')"
    button.scroll_into_view_if_needed()
    button.hover()
    page.wait_for_function(still, arg=button.element_handle())
    assert button.evaluate(shape) == 'none', '触れただけでボタンの位置が変わっている'
    page.mouse.down()
    if reduce:
        render_frames(page)
        assert button.evaluate(shape) == 'none', '軽減設定でボタンが沈んでいる'
    else:
        page.wait_for_function("element => getComputedStyle(element).transform === 'matrix(0.98, 0, 0, 0.98, 0, 0)'", arg=button.element_handle())
    page.mouse.move(0, 0)
    page.mouse.up()

    link = page.locator('main a:has(> .motion-arrow):visible').first
    arrow = link.locator(':scope > .motion-arrow')
    assert arrow.evaluate(shape) == 'none'
    link.hover()
    if reduce:
        render_frames(page)
        assert arrow.evaluate(shape) == 'none', '軽減設定で矢印が動いている'
    else:
        page.wait_for_function("element => getComputedStyle(element).transform === 'matrix(1, 0, 0, 1, 3, 0)'", arg=arrow.element_handle())


def in_reading_area(element):
    return element.evaluate("""element => {
      """ + STICKY_BOTTOM + """
      const rect = element.getBoundingClientRect();
      const header = document.querySelector('.site-header').getBoundingClientRect();
      const bar = document.querySelector('[data-find-bar]');
      const fixed = Math.max(header.bottom, stickyBottom([bar], Infinity));
      const center = Math.min(rect.bottom - 2, Math.max(rect.top + 2, (rect.top + rect.bottom) / 2));
      return center >= fixed && center <= innerHeight;
    }""")


def check_navigation(page, origin, touch=False):
    page.goto(origin + "/services/", wait_until="load")
    services, activities, about = page.locator('.primary-nav .nav-group').all()
    trigger = services.locator('summary')
    panel = services.locator('.nav-panel')
    header_height = page.locator('.site-header').bounding_box()['height']
    expect(panel).to_be_hidden()

    if touch:
        trigger.tap()
    else:
        trigger.hover()
        expect(panel).to_be_visible()
        page.locator('main h1').hover()
        expect(panel).to_be_hidden()
        trigger.focus()
        page.keyboard.press('Enter')
    expect(panel).to_be_visible()
    # Safari系はリンクを押すとフォーカスの移動先が空になる。その時点で閉じると、項目を押しても移動できない。
    trigger.focus()
    trigger.evaluate("element => element.blur()")
    expect(panel).to_be_visible()
    trigger.focus()
    assert sorted(panel.locator('a').evaluate_all("links => links.map(link => link.getAttribute('href'))")) == [
        '/ai-cost/', '/services/ai-adoption/', '/services/training/', '/services/workflows/',
    ]
    expect(panel.locator('a[href="/ai-cost/"]')).to_be_visible()
    assert page.locator('.site-header').bounding_box()['height'] == header_height
    bounds = panel.bounding_box()
    assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= page.viewport_size['width']
    assert bounds['y'] >= trigger.bounding_box()['y'] + trigger.bounding_box()['height'] - 1
    assert bounds['y'] + bounds['height'] <= page.viewport_size['height'] + 1
    if touch:
        page.touchscreen.tap(5, int(bounds['y'] + 20))
        expect(panel).to_be_hidden()
        trigger.tap()
        about.locator('summary').tap()
    else:
        page.keyboard.press('Tab')
        wait_active_element(page, panel.locator('a').first)
        page.keyboard.press('Escape')
        expect(panel).to_be_hidden()
        wait_active_element(page, trigger)
        about.locator('summary').hover()
    expect(panel).to_be_hidden()
    expect(about.locator('.nav-panel')).to_be_visible()
    expect(about.locator('.nav-panel a[href="/about/profile/"]')).to_be_visible()
    tabs = len(page.context.pages)
    if touch:
        about.locator('.nav-panel a[href="/about/profile/"]').tap()
    else:
        about.locator('.nav-panel a[href="/about/profile/"]').click()
    expect(page).to_have_url(origin + '/about/profile/')
    assert len(page.context.pages) == tabs
    # ブラウザーで戻った後も同じタブで次のページを開ける。
    page.go_back(wait_until="load")
    expect(page).to_have_url(origin + '/services/')
    activities = page.locator('.primary-nav .nav-group').nth(1)
    if touch:
        activities.locator('summary').tap()
    else:
        activities.locator('summary').hover()
    expect(activities.locator('.nav-panel')).to_be_visible()
    expect(activities.locator('a[href="/works/hyogo-ai/"]')).to_be_visible()
    expect(activities.locator('a[href="/works/akashi-ai-lab/"]')).to_be_visible()
    if touch:
        activities.locator('a[href="/works/hyogo-ai/"]').tap()
    else:
        activities.locator('a[href="/works/hyogo-ai/"]').click()
    expect(page).to_have_url(origin + '/works/hyogo-ai/')
    assert len(page.context.pages) == tabs


def check_short_viewport(page, origin):
    page.goto(origin + "/", wait_until="load")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.matches('.skip')")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id === 'main'")
    page.goto(origin + "/services/workflows/", wait_until="load")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator('.intro-actions a[href="#agreement"]').focus()
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash === '#agreement'")
    assert in_reading_area(page.locator('#agreement')), "固定ヘッダーが料金見出しを遮っている"

    page.goto(origin + "/services/workflows/#faq-skills-harness-plugins", wait_until="load")
    question = page.locator('#faq-skills-harness-plugins')
    assert question.evaluate("element => element.open")
    assert in_reading_area(question.locator(':scope > summary')), "固定ヘッダーがFAQを遮っている"
    page.locator('.site-footer a[href="/faq/"]').focus()
    tabs = len(page.context.pages)
    page.keyboard.press("Enter")
    expect(page).to_have_url(origin + "/faq/")
    assert len(page.context.pages) == tabs
    # スマホの上部から1操作で質問へ。入力中は該当分野を開き、回答は選んだときに開く。
    page.goto(origin + "/")
    faq_link = page.locator('.site-header a[href="/faq/"]')
    expect(faq_link).to_be_in_viewport()
    faq_link.click()
    expect(page).to_have_url(origin + "/faq/")
    expect(faq_link).to_have_attribute("aria-current", "page")
    expect(page.locator('.faq-fold[open]')).to_have_count(0)
    query = page.locator('#faq-query')
    expect(page.locator('#faq-hint')).to_have_count(0)
    expect(page.locator('.question[open]')).to_have_count(0)
    first = page.locator('[data-top] details.question').first
    query.fill('研修')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('いくら？')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('オンラインで受講できますか')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('初回相談 料金')
    expect(first.locator('.question-text')).to_contain_text('初回相談')
    query.fill('研修の費用を教えてください')
    expect(first.locator('.question-text')).to_contain_text('研修')
    first.locator('summary').focus()
    page.keyboard.press('Enter')
    suggestions = first.locator('[data-next] a')
    expect(suggestions.first).to_be_visible()
    assert 1 <= suggestions.count() <= 3
    source = first.get_attribute('id')
    target = suggestions.first.get_attribute('href')
    assert target.startswith('#faq-') and target != '#' + source
    value = query.input_value()
    order = page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)')
    previous_url = page.url
    suggestions.first.focus()
    page.keyboard.press('Enter')
    destination = page.locator(target)
    title = destination.locator(':scope > summary')
    expect(page).to_have_url(previous_url + target)
    expect(title).to_be_focused()
    expect(destination.locator('.faq-body')).to_be_visible()
    expect(page.locator('.question[open]')).to_have_count(1)
    expect(destination.locator('.faq-body')).to_have_count(1)
    assert not destination.locator('.answer details.question').count()
    page.wait_for_function('''selector => {
      const heading = document.querySelector(selector + ' > summary').getBoundingClientRect()
      const header = document.querySelector('.site-header').getBoundingClientRect()
      const bar = document.querySelector('[data-find-bar]').getBoundingClientRect()
      return heading.top >= Math.max(header.bottom, bar.bottom) && heading.bottom <= innerHeight
    }''', arg=target)
    expect(destination.locator(f'[data-next] a[href="#{source}"]')).to_have_count(0)
    expect(destination.locator(f'[data-next] a[href="{target}"]')).to_have_count(0)
    destination.locator('[data-back]').click()
    expect(page).to_have_url(previous_url)
    expect(first.locator('summary')).to_be_focused()
    expect(query).to_have_value(value)
    assert page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)') == order
    page.go_forward()
    expect(title).to_be_focused()
    page.go_back()
    expect(first.locator('summary')).to_be_focused()
    # 絞り込み中の分野の移動。狭い画面は選択欄、広い画面は右の目次を使う。選択欄も目次のリンクを通る。
    # 別タブで開く操作は元のページに影響せず、通常移動は戻ると元の順で開く。
    link = page.locator('[data-page-outline] a[href^="#faq-category-"]').first
    link.evaluate('''el => {
      const event = new MouseEvent('click', { ctrlKey: true, bubbles: true, cancelable: true })
      document.addEventListener('click', e => e.preventDefault(), { once: true })
      el.dispatchEvent(event)
    }''')
    expect(query).to_have_value(value)
    page.locator('[data-find-select]').select_option(link.get_attribute('href'))
    expect(query).to_have_value('')
    page.go_back()
    expect(query).to_have_value(value)
    expect(first.locator('summary')).to_be_visible()
    assert page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)') == order
    assert first.evaluate('q => q.open')
    # 起点を手で選び直したあともURL、戻る操作、リロードが同じ質問を指す。
    page.goto(origin + '/faq/#faq-readings-video')
    origin_question = page.locator('#faq-readings-video')
    expect(origin_question.locator('summary')).to_be_focused()
    for _ in range(2):
        origin_question.locator('[data-suggest]').first.click()
        expect(page.locator('.question[data-current]')).to_be_visible()
        if not origin_question.evaluate('el => el.open'):
            origin_question.locator('summary').click()
    page.locator('.question[data-current] [data-back]').click()
    expect(page).to_have_url(origin + '/faq/#faq-readings-video')
    expect(origin_question.locator('summary')).to_be_focused()
    page.reload()
    expect(origin_question.locator('summary')).to_be_focused()
    # 消すボタンは、言葉が入っているときだけ出る。
    clear = page.locator('[data-faq-clear]')
    expect(clear).to_be_hidden()
    query.fill('研修')
    clear.click()
    expect(query).to_have_value('')
    query.fill("研修の費用はいくらですか？")
    hits = page.locator('details.question:not([hidden])')
    expect(hits.first.locator('summary')).to_be_visible()
    expect(hits.first.locator('.question-text')).to_contain_text("料金")
    expect(hits.first.locator('.question-text')).to_contain_text("研修")
    assert not page.locator('.question[open]').count()
    current_ids = page.locator('details.question').evaluate_all('items => items.map(item => item.id)')
    assert len(current_ids) == len(set(current_ids)), '検索中に質問のDOMが重複しました'
    expected = hits.count()
    expect(page.locator('[data-faq-result]')).to_contain_text(f"{expected}件／")
    query.fill("講習　値段")
    expect(hits).to_have_count(expected)
    query.fill("該当しない語句12345")
    expect(page.locator('[data-faq-empty]')).to_be_visible()
    expect(hits).to_have_count(0)
    page.locator('[data-faq-clear]').click()
    expect(page.locator('.faq-fold[open]')).to_have_count(0)
    expect(hits).to_have_count(page.locator('details.question').count())
    expect(query).to_be_focused()



FIND_BARS = {
    "/articles/": {"query": "#reading-query", "result": "[data-reading-result]", "clear": "[data-reading-clear]", "word": "議事録"},
    "/faq/": {"query": "#faq-query", "result": "[data-faq-result]", "clear": "[data-faq-clear]", "word": "研修"},
}


def find_bar_position(page):
    return page.evaluate("""() => {
      const bar = document.querySelector('[data-find-bar]');
      const box = bar.getBoundingClientRect();
      return { top: box.top, bottom: box.bottom, height: box.height, screen: innerHeight, sticky: getComputedStyle(bar).position === 'sticky',
        header: document.querySelector('.site-header').getBoundingClientRect().bottom, overflow: document.documentElement.scrollWidth - innerWidth };
    }""")


def expect_results_below_bar(page, selector):
    """検索・分類を変えたあと、件数の行がバーのすぐ下に見えること。"""
    page.wait_for_function("""selector => {
      const top = document.querySelector(selector).getBoundingClientRect().top;
      return top >= document.querySelector('[data-find-bar]').getBoundingClientRect().bottom - 2 && top < innerHeight * .6;
    }""", arg=selector)


def scroll_into_list(page, route):
    """一覧の途中まで送る。FAQは分野を全部開いて、長い一覧を作る。"""
    if route == "/faq/":
        page.evaluate("document.querySelectorAll('.faq-fold').forEach(fold => fold.open = true)")
    for part in (.25, .5):
        page.evaluate("""part => {
          const list = document.querySelector('[data-find-bar]').parentElement.getBoundingClientRect();
          scrollTo({ top: scrollY + list.top + list.height * part, behavior: 'instant' });
        }""", part)
        render_frames(page)
        # 選択欄は読んでいる分野の名前に変わる。長い名前でも画面を横に広げない。
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (route, part, "横にはみ出している")


def check_find_bar(page, origin):
    """読みもの・FAQの検索と分類は、一覧の途中でも1行だけヘッダーの下に残る。"""
    for route, part in FIND_BARS.items():
        page.goto(origin + route, wait_until="load")
        query = page.locator(part["query"])
        scroll_into_list(page, route)
        bar = find_bar_position(page)
        assert bar["sticky"] and abs(bar["top"] - bar["header"]) <= 1, (route, bar)
        assert bar["height"] <= 64 and bar["height"] / bar["screen"] <= .12, (route, bar)
        assert bar["overflow"] <= 0, (route, bar)
        expect(page.locator('[data-find-bar][data-stuck]')).to_have_count(1)
        query.fill(part["word"])
        expect(page.locator(part["result"])).to_contain_text("件／全")
        expect_results_below_bar(page, part["result"])
        page.locator(part["clear"]).click()
        expect(query).to_have_value("")
        expect(query).to_be_focused()
        expect_results_below_bar(page, part["result"])

        # 分類は、幅があればタブ（FAQは横の目次）、狭ければ選択欄で選ぶ。どちらも戻ると元に戻る。
        select = page.locator('[data-find-select]')
        tab = page.locator('[data-find-tab]').nth(1)
        if select.is_visible():
            before = select.input_value()
            scroll_into_list(page, route)
            value = select.locator('option').nth(2).get_attribute('value')
            select.select_option(value)
            expect(page).to_have_url(origin + route + value)
            expect(select).to_have_value(value)
            page.wait_for_function("""selector => {
              const top = document.querySelector(selector).getBoundingClientRect().top;
              return top >= document.querySelector('[data-find-bar]').getBoundingClientRect().bottom - 2 && top < innerHeight;
            }""", arg=value)
            page.go_back()
            expect(page).to_have_url(origin + route)
            if route == "/articles/":
                expect(select).to_have_value(before)
        elif tab.count():
            scroll_into_list(page, route)
            target = tab.get_attribute("href")
            tab.click()
            expect(page).to_have_url(origin + route + target)
            expect(tab).to_have_attribute("aria-current", "true")
            expect(page.locator('[data-reading-group]:not([hidden])')).to_have_count(1)
            expect_results_below_bar(page, part["result"])
            page.reload()
            expect(tab).to_have_attribute("aria-current", "true")
            page.go_back()
            expect(page.locator('[data-find-tab]').first).to_have_attribute("aria-current", "true")
            # 検索する前の一覧へ戻ったら検索結果を残さず、進むと検索結果に戻る。
            total = page.locator('[data-article-text]').count()
            shown = page.locator('[data-article-text]:not([hidden])')
            tab.click()
            query.fill(part["word"])
            found = shown.count()
            assert 0 < found < total, (route, found, total)
            page.go_back()
            expect(query).to_have_value("")
            expect(shown).to_have_count(total)
            page.go_forward()
            expect(query).to_have_value(part["word"])
            expect(shown).to_have_count(found)
            # ほかの章へ移っても、検索結果は消さない。
            page.evaluate("""() => {
              const chapter = [...document.querySelectorAll('[data-page-outline] a[href^="#"]')].find(link => !document.querySelector(`[data-find-tab][href="${link.hash}"]`));
              if (chapter) chapter.click(); else location.hash = '#main';
            }""")
            render_frames(page)
            expect(query).to_have_value(part["word"])
            page.go_back()
            expect(query).to_have_value(part["word"])


def check_find_bar_large_text(page, origin):
    """文字を1.25倍にしても検索と選択欄は1行のまま、移動先の余白と同じ高さに収まること。"""
    for route in FIND_BARS:
        page.goto(origin + route, wait_until="load")
        page.add_style_tag(content="html { font-size: 20px !important; }")
        scroll_into_list(page, route)
        bar = find_bar_position(page)
        kept = page.evaluate("""() => {
          const ruler = document.createElement('div');
          ruler.style.cssText = 'position:absolute;height:var(--find-bar-height)';
          document.body.append(ruler);
          const height = ruler.getBoundingClientRect().height;
          ruler.remove();
          return height;
        }""")
        assert bar["sticky"] and bar["height"] <= kept + 1 and bar["overflow"] <= 0, (route, bar, kept)


def check_find_bar_released(page, origin):
    """背の低い画面や文字を大きくした画面では、本文を隠さないよう固定しない。"""
    for route in FIND_BARS:
        page.goto(origin + route, wait_until="load")
        scroll_into_list(page, route)
        bar = find_bar_position(page)
        assert not bar["sticky"] and bar["bottom"] < bar["header"], (route, bar)
        assert bar["overflow"] <= 0, (route, bar)


def check_find_bar_without_javascript(page, origin):
    """JavaScriptが動かないときは検索欄を出さず、分類のリンクと全件を読める。"""
    for route, part in FIND_BARS.items():
        page.goto(origin + route, wait_until="load")
        expect(page.locator(part["query"])).to_be_hidden()
        expect(page.locator('[data-find-select]')).to_be_hidden()
        if route == "/articles/":
            expect(page.locator('[data-find-tab]').first).to_be_visible()
            expect(page.locator('[data-reading-group]').first).to_be_visible()
        else:
            expect(page.locator('.faq-category')).to_have_count(6)
            expect(page.locator('.faq-category').first).to_be_visible()


def check_social_switch(page, origin):
    page.goto(origin + "/about/", wait_until="load")
    footer = page.locator('.footer-brand > .social-links')
    dock = page.locator('.social-dock')
    dock_links = dock.locator('[data-publication-channel]')
    footer_links = footer.locator('[data-publication-channel]')
    contact = dock.locator('[data-interest-link="dock_contact"]')
    guide = dock.locator('[data-sns-follow-prompt]')
    toggle = dock.locator('.dock-toggle')
    width, height = page.viewport_size['width'], page.viewport_size['height']
    narrow = width < 600
    if narrow:
        # 初めは2つの操作だけを見せ、隠れているSNSの件数をボタンの名前で伝える。
        expect(toggle).to_be_visible()
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        expect(toggle).to_have_accessible_name(f'SNS一覧（{dock_links.count()}件）')
        assert toggle.get_attribute('aria-controls') == dock.locator('.dock-links').get_attribute('id')
        expect(contact).to_be_visible()
        expect(dock.locator('[data-publication-channel]:visible')).to_have_count(0)
        toggle.click()
        expect(toggle).to_have_attribute('aria-expanded', 'true')
        check_social_panel(page, dock, toggle)
    else:
        expect(toggle).to_be_hidden()
    assert ''.join(guide.text_content().split()) == 'AI情報を発信中フォローお願いします'
    assert dock.get_attribute('aria-describedby') == guide.get_attribute('id')
    expect(dock_links.first).to_have_accessible_name('YouTubeのチャンネルを見る')
    destinations = lambda links: links.evaluate_all("items => items.map(link => link.href)")
    assert destinations(dock_links) == destinations(footer_links)
    audio = dock_links.nth(1)
    expect(audio).to_be_visible()
    expect(audio).to_have_attribute('href', 'https://stand.fm/channels/6749722769bc2015d047a194')
    expect(audio).to_have_accessible_name('stand.fmのチャンネルを聴く')
    expect(audio.locator('svg path')).to_have_count(1)
    expect(dock_links.first).to_be_visible()
    if width >= 1200 and height >= 600:
        expect(guide).to_be_visible()
        expect(footer).to_be_hidden()
        expect(contact).to_be_hidden()
        assert dock_links.count() == dock.locator('[data-publication-channel]:visible').count()
        assert dock.evaluate("""element => {
          const box = element.getBoundingClientRect();
          const header = document.querySelector('.site-header').getBoundingClientRect();
          const guide = element.querySelector('[data-sns-follow-prompt]');
          const first = element.querySelector('[data-publication-channel]').getBoundingClientRect();
          const frame = document.querySelector('main.frame').getBoundingClientRect();
          return box.top >= header.bottom && box.bottom <= innerHeight && box.left >= frame.right
            && guide.scrollWidth <= guide.clientWidth + 1 && guide.getBoundingClientRect().bottom <= first.top
            && first.width >= 44 && first.height >= 44;
        }"""), 'SNS案内が本文またはアイコンと重なっています'
    else:
        expect(guide).to_be_hidden()
        expect(page.locator('.footer-social-guide')).to_contain_text('フォローやチャンネル登録をお願いします')
        # フッターの先頭が固定帯の背後にあっても、固定SNSを使い続けられる。
        footer.evaluate("""element => {
          const dockTop = document.querySelector('.social-dock').getBoundingClientRect().top;
          scrollTo({top: scrollY + element.getBoundingClientRect().top - dockTop - 10, behavior:'instant'});
        }""")
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        expect(dock_links.first).to_be_visible()
        dock_links.first.focus()
        footer.evaluate("element => element.scrollIntoView({block:'center', behavior:'instant'})")
        expect(dock_links.first).to_be_hidden()
        expect(toggle).to_be_hidden()
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        expect(footer_links.first).to_be_focused()
        expect(footer_links.first).to_have_accessible_name('YouTubeのチャンネルを見る')
        expect(footer_links.first).to_be_in_viewport()
        expect(contact).to_be_visible()
        assert footer_links.count() == footer.locator('[data-publication-channel]:visible').count()
        if width == 375:
            page.set_viewport_size({"width": 1200, "height": 600})
            expect(footer).to_be_hidden()
            expect(contact).to_be_hidden()
            expect(dock_links.last).to_be_visible()
            expect(dock_links.first).to_be_focused()
            page.set_viewport_size({"width": width, "height": height})
            expect(contact).to_be_visible()
            # 戻した位置でフッターが見えるかによらず、同じSNSを選んだままにする。
            page.wait_for_function("""() => {
              const active = document.activeElement;
              return active.dataset.publicationChannel === 'youtube' && active.getClientRects().length > 0;
            }""")
        page.evaluate("scrollTo({top: 0, behavior:'instant'})")
        if not narrow:
            expect(dock_links.first).to_be_visible()
            return
        expect(toggle).to_be_visible()
        if width == 375:
            # ボタンを選んだまま広げると先頭のSNSへ移り、狭めると一覧を開いて同じSNSを残す。
            toggle.focus()
            page.set_viewport_size({"width": 1200, "height": 600})
            expect(toggle).to_be_hidden()
            expect(dock_links.first).to_be_focused()
            page.set_viewport_size({"width": width, "height": height})
            expect(toggle).to_have_attribute('aria-expanded', 'true')
            expect(dock_links.first).to_be_focused()
            page.keyboard.press('Escape')
        # ボタンを選んだままフッターへ進むと、フッターの先頭のSNSへ移る。
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        toggle.focus()
        footer.evaluate("element => element.scrollIntoView({block:'center', behavior:'instant'})")
        expect(toggle).to_be_hidden()
        expect(footer_links.first).to_be_focused()
        page.evaluate("scrollTo({top: 0, behavior:'instant'})")
        expect(toggle).to_be_visible()


def check_social_panel(page, dock, toggle):
    """開いた一覧に全SNSが収まり、どの閉じ方でもフォーカスと読む位置を失わないことを確認する。"""
    panel = dock.locator('.dock-links')
    links = panel.locator('[data-publication-channel]')
    expect(panel.locator('[data-publication-channel]:visible')).to_have_count(links.count())
    layout = panel.evaluate("""panel => {
      const box = panel.getBoundingClientRect();
      const header = document.querySelector('.site-header').getBoundingClientRect();
      const dock = panel.closest('.social-dock').getBoundingClientRect();
      const links = [...panel.querySelectorAll('[data-publication-channel]')];
      return {
        panelFits: box.left >= 0 && box.right <= innerWidth && box.top >= header.bottom - 1 && box.bottom <= dock.top + 1
          && panel.scrollWidth <= panel.clientWidth,
        pageFits: document.documentElement.scrollWidth <= innerWidth,
        columns: new Set(links.map(link => Math.round(link.getBoundingClientRect().left))).size,
        badLinks: links.filter(link => {
          const rect = link.getBoundingClientRect();
          const name = link.querySelector('.social-name');
          const text = name.innerText.trim();
          return rect.width < 44 || rect.height < 56 || rect.left < box.left || rect.right > box.right
            || rect.top < box.top || rect.bottom > box.bottom || link.scrollWidth > link.clientWidth
            || !text || !link.getAttribute('aria-label').includes(text) || parseFloat(getComputedStyle(name).fontSize) < 13;
        }).map(link => link.dataset.publicationChannel),
      };
    }""")
    assert layout == {'panelFits': True, 'pageFits': True, 'columns': 3, 'badLinks': []}, layout

    def expect_closed():
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        expect(panel).to_be_hidden()

    links.first.focus()
    page.keyboard.press('Escape')
    expect_closed()
    expect(toggle).to_be_focused()
    toggle.click()
    expect(panel).to_be_visible()
    toggle.click()
    expect_closed()
    # SNSを選んだまま外側を押しても、フッターへ画面が飛ばない。
    toggle.click()
    links.first.focus()
    scroll = page.evaluate("scrollY")
    page.mouse.click(5, page.locator('.site-header').bounding_box()['height'] + 10)
    expect_closed()
    render_frames(page)
    assert page.evaluate("scrollY") == scroll, '一覧の外側を押すと画面の位置が変わります'
    assert not page.evaluate("document.activeElement.matches('[data-publication-channel]')")
    toggle.click()
    expect(panel).to_be_visible()
    page.locator('.site-header .brand').focus()
    expect_closed()
    toggle.click()
    expect(panel).to_be_visible()


def check_social_directory(page, origin):
    page.goto(origin + "/", wait_until="load")
    expect(page.locator('main .social-links .social-icon')).to_have_count(0)
    page.goto(origin + "/about/profile/", wait_until="load")
    directory = page.locator('section[aria-labelledby="public-profiles"] details')
    expect(directory).to_have_count(1)
    expect(directory.locator('.social-links')).to_be_hidden()
    directory.locator('summary').click()
    expect(directory.locator('.social-links')).to_be_visible()
    expect(page.locator('main .social-links .social-icon')).to_have_count(0)
    urls = directory.locator('[data-publication-channel]').evaluate_all("links => links.map(link => link.href)")
    primary_urls = page.locator('.social-dock [data-publication-channel]').evaluate_all("links => links.map(link => link.href)")
    assert len(set(urls)) == len(urls) and set(primary_urls) < set(urls), (urls, primary_urls)


def check_service_reading(page, origin):
    page.goto(origin + "/services/training/", wait_until="load")
    outline = page.locator('.page-outline > details')
    if not outline.evaluate("element => element.open"):
        outline.locator('summary').click()
    link = outline.locator('a[href="#cases"]')
    link.focus()
    page.keyboard.press('Enter')
    page.wait_for_function("location.hash === '#cases'")
    expect(link).to_have_attribute('aria-current', 'location')
    # 目次の現在位置を開閉時で共有。見出しの下、相談ボタンの上に表示する。
    if page.viewport_size['width'] >= 1024:
        current = page.locator('[data-outline-current]')
        expect(current).to_be_hidden()
        press_in_place(page, outline.locator(':scope > summary'))
        for target in ('#deliverables', '#cases'):
            page.locator(target).evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
            expect(current).to_have_text(page.locator(target).text_content().strip())
            expect(current).to_be_in_viewport()
            assert current.evaluate('''el => {
              const hint = el.getBoundingClientRect()
              const box = el.closest('[data-page-outline]')
              const count = box.querySelector('.outline-count').getBoundingClientRect()
              const button = box.querySelector('.outline-consultation').getBoundingClientRect()
              return hint.top > count.bottom && hint.bottom < button.top && el.scrollWidth <= el.clientWidth
            }''')
        press_in_place(page, outline.locator(':scope > summary'))
        expect(current).to_be_hidden()
        expect(link).to_have_attribute('aria-current', 'location')
        press_in_place(page, outline.locator(':scope > summary'))
        expect(current).to_be_visible()
    # 本文と同じ列に固定した見出しが、スクロール中に文章を切り取らないこと。
    heading = page.locator('#cases')
    assert in_reading_area(heading)
    assert heading.evaluate("h => getComputedStyle(h).position === 'static' || getComputedStyle(h).position === 'relative'")
    page.evaluate("window.scrollBy({top: 180, behavior:'instant'})")
    assert heading.evaluate("h => h.getBoundingClientRect().bottom <= document.querySelector('.site-header').getBoundingClientRect().bottom")

    # 見えている実践例の文節が、途中で改行されないこと。1行に入りきらない長い文節だけは除く。
    phrases = page.locator('.fact-card:visible').evaluate_all("""cards => cards.flatMap(card => [...card.querySelectorAll('.sentence')].flatMap(sentence => {
      const walker = document.createTreeWalker(sentence, NodeFilter.SHOW_TEXT), rows = [];
      let node;
      while ((node = walker.nextNode())) {
        if (!node.data.trim()) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const rects = [...range.getClientRects()].filter(rect => rect.width);
        if (!rects.length) continue;
        const width = rects.reduce((sum, rect) => sum + rect.width, 0);
        const lines = new Set(rects.map(rect => Math.round(rect.top))).size;
        rows.push({text: node.data, split: lines > 1 && width <= sentence.closest('dd,h3,p').clientWidth});
      }
      return rows;
    }))""")
    assert phrases and not any(row['split'] for row in phrases), ('実践例の文節が途中で改行されています', [row['text'] for row in phrases if row['split']])


def check_bounded_heading(page, selector):
    heading = page.locator(selector).first
    heading.evaluate("element => element.closest('section').scrollIntoView({block:'start',behavior:'instant'})")
    scroll = heading.evaluate("""element => {
      const section = element.closest('section');
      const sectionRect = section.getBoundingClientRect();
      const rect = element.getBoundingClientRect();
      const top = parseFloat(getComputedStyle(element).top);
      const end = sectionRect.bottom + scrollY - parseFloat(getComputedStyle(section).paddingBottom) - rect.height - top;
      return {start: Math.max(scrollY + 1, rect.top + scrollY - top), end, top,
        sectionEnd: sectionRect.bottom + scrollY, sticky: getComputedStyle(element).position === 'sticky'};
    }""")
    assert scroll['sticky'] and scroll['end'] > scroll['start'], scroll
    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})", (scroll['start'] + scroll['end']) / 2)
    page.wait_for_function("""({selector, top}) => Math.abs(document.querySelector(selector).getBoundingClientRect().top - top) < 3""", arg={'selector': selector, 'top': scroll['top']})
    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})", scroll['sectionEnd'] + 20)
    page.wait_for_function("""selector => document.querySelector(selector).getBoundingClientRect().bottom <= document.querySelector('.site-header').getBoundingClientRect().bottom""", arg=selector)


def check_service_list_reading(page, origin):
    page.goto(origin + '/services/', wait_until='load')
    if page.viewport_size['width'] >= 1024:
        check_bounded_heading(page, '.service-entry .service-description')
        # 追従する説明文は、固定した題名の下で止まる。題名の裏に入ると1行目が読めない。
        stops = page.locator('.service-entry .service-description').evaluate_all("""items => items.map(item => {
          const title = getComputedStyle(item.closest('.service-entry').querySelector('.pinned-title'));
          return [parseFloat(getComputedStyle(item).top), parseFloat(title.top) + parseFloat(title.height)];
        })""")
        assert stops and all(top >= title for top, title in stops), ('説明文が固定した題名に隠れます', stops)
    else:
        # 狭い画面では、追従する目次が今の見出しを示す。見出しまで固定すると本文が隠れる。
        heading = page.locator('.service-entry .group-head h2').first
        assert heading.evaluate("element => getComputedStyle(element).position !== 'sticky'"), '追従する目次と見出しが二重に固定されています'
        assert page.locator('[data-page-outline]').evaluate("element => getComputedStyle(element).position === 'sticky'"), '狭い画面の目次が追従していません'
    assert page.locator('#service-difference').evaluate("element => getComputedStyle(element).position !== 'sticky'"), '比較見出しが本文を覆っています'
    assert page.locator('.service-comparison tbody tr').count() == 3


def check_short_outline(page, origin):
    for route in ('/about/profile/', '/services/workflows/', '/works/practice/', '/articles/', '/contact/'):
        page.goto(origin + route, wait_until='load')
        page.wait_for_function("document.fonts.status === 'loaded'")
        outline = page.locator('[data-page-outline]')
        expect(outline).to_have_count(1)
        # 本文の横に並ぶ幅では目次だけを最初から開き、分野の内訳は閉じておく。
        expect(outline.locator(':scope > details[open]')).to_have_count(1)
        expect(outline.locator('.outline-subgroups[open]')).to_have_count(0)
        if route != '/contact/':
            expect(outline.locator('[data-interest-link="outline_contact"]')).to_be_visible()
        expect(outline.locator('nav')).to_be_visible()
        assert outline.evaluate('''element => {
          const box = element.getBoundingClientRect();
          const contact = element.querySelector('[data-interest-link="outline_contact"]');
          return box.bottom <= innerHeight + 1 && (!contact || contact.getBoundingClientRect().bottom <= box.bottom);
        }'''), f'高さ400pxの目次または相談案内が表示範囲から外れています: {route}'
        nav_last = outline.locator('nav a').last
        nav_last.focus()
        expect(nav_last).to_be_in_viewport()
        if route != '/contact/':
            expect(outline.locator('[data-interest-link="outline_contact"]')).to_be_in_viewport()


def check_numbered_flows(page, origin):
    routes = [(f'/services/{slug}/', 'section[aria-labelledby="approach"]') for slug in ('workflows', 'ai-adoption', 'training')]
    routes.extend([
        ('/contact/', 'section[aria-labelledby="consultation-flow"]'),
        ('/articles/parent-child-ai-game-workshop/', '.reading-body'),
    ])
    for route, parent in routes:
        page.goto(origin + route, wait_until='load')
        flow = page.locator(f'{parent} .service-flow.numbered')
        expect(flow).to_have_count(1)
        page.wait_for_function("document.fonts.status === 'loaded'")
        result = flow.evaluate("""element => {
          const steps = Array.from(element.querySelectorAll('.flow-steps > li'));
          return steps.map((step, index) => {
            const marker = step.querySelector('.flow-order');
            const card = step.querySelector('.flow-card').getBoundingClientRect();
            const circle = marker.getBoundingClientRect();
            const row = step.getBoundingClientRect();
            const connector = getComputedStyle(step, '::before');
            const arrow = getComputedStyle(step, '::after');
            const next = steps[index + 1]?.querySelector('.flow-order').getBoundingClientRect();
            const center = circle.left + circle.width / 2;
            const lineEnd = row.bottom - parseFloat(connector.bottom);
            return {
              number: Number(marker.textContent),
              cardFits: card.left >= circle.right && card.right <= row.right + 1,
              connected: next
                ? Math.abs(row.left + parseFloat(connector.left) - center) < 1
                  && Math.abs(row.left + parseFloat(arrow.left) - center) < 1
                  && Math.abs(next.left + next.width / 2 - center) < 1
                  && row.top + parseFloat(connector.top) >= circle.bottom
                  && lineEnd > circle.bottom && next.top - lineEnd > 0
                : connector.content === 'none' && arrow.content === 'none',
            };
          });
        }""")
        assert len(result) >= 2 and all(step['number'] == index and step['cardFits'] and step['connected']
                                        for index, step in enumerate(result, 1)), (route, result)
        if route == '/contact/':
            channels = page.locator('[data-contact-channel]').evaluate_all("""links => links.map(link => ({
              channel: link.dataset.contactChannel, href: link.getAttribute('href'),
              interest: link.dataset.interestLink, secondary: link.classList.contains('action-secondary')
            }))""")
            contact = SITE['contact']
            expected = []
            if contact.get('formUrl'):
                expected = [{'channel': 'google-form', 'href': contact['formUrl'], 'interest': interest, 'secondary': False}
                            for interest in ('contact_form_intro', 'contact_form', 'contact_form_final')]
            assert channels == expected, channels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4378")
    parser.add_argument("--chrome", help="Chromeの実行ファイル")
    parser.add_argument("--output", type=Path, help="点検条件の記録先")
    args = parser.parse_args()
    origin = args.url.rstrip("/")
    if urlsplit(origin).scheme not in {"http", "https"}:
        parser.error("HTTPまたはHTTPSのURLを指定してください。")
    report = {"conditions": [], "auxiliary_checks": [], "routes": ["/", "/services/workflows/", "/articles/", "/faq/", "/works/", "/about/profile/"],
              "text_motion": []}
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=args.chrome)

        def with_page(width, height, motion, check, touch=False, javascript=True):
            context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion=motion, service_workers="block",
                                          has_touch=touch, java_script_enabled=javascript)
            try:
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
                if javascript:
                    context.add_init_script(f"({PROBE})()")
                page = context.new_page()
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                check(page, origin)
                assert not errors, errors
            finally:
                context.close()

        try:
            for motion in ("no-preference", "reduce"):
                # 冒頭を短くしても最初の帯・件数がスクロールで入る高さで検査する。
                for width, height in ((1280, 600), (375, 812)):
                    def check(page, origin):
                        check_home(page, origin, motion == "reduce")
                        check_sections(page, origin, motion == "reduce")
                        check_scroll_motion(page, origin, motion == "reduce")
                        check_key_numbers(page, origin, motion == "reduce")
                        check_key_phrases(page, origin, motion == "reduce")
                        check_folds(page, origin)
                        check_press_motion(page, origin, motion == "reduce")

                    with_page(width, height, motion, check)
                    report["conditions"].append({"width": width, "height": height, "motion": motion})
                    print(f"{width}px/{motion} スクロールに合わせた動き、線、見出し、数値、写真の切り替え、ダイアログ、FAQを確認しました。", flush=True)
                for width, height in ((390, 844), (1280, 800)):
                    with_page(width, height, motion, check_targets_below_pinned_title)
            report["auxiliary_checks"].append("共有URLと関連質問の移動先が、上に残る題名に隠れないこと（動きあり・軽減）")
            print("共有URLと関連質問の移動先が、上に残る題名に隠れないことを確認しました。", flush=True)
            with_page(1280, 600, "reduce", check_motion_changes)
            report["auxiliary_checks"].append("軽減設定の双方向変更・再演出の抑制")
            print("軽減設定の双方向変更・再演出の抑制を確認しました。", flush=True)
            original_text = {}
            with_page(1280, 760, "no-preference", lambda page, origin: check_text_contract(page, origin, report["text_motion"], original_text))
            # 大画面では最初から見えるトップや活動ページの見出しも、小さな画面で確かめる。
            with_page(375, 568, "no-preference", lambda page, origin: check_text_contract(
                page, origin, report["text_motion"], original_text, ["/", "/works/akashi-ai-lab/", "/works/hyogo-ai/"]))
            with_page(375, 812, "reduce", lambda page, origin: check_text_without_javascript(page, origin, original_text), javascript=False)
            report["routes"] = sorted(original_text)
            report["auxiliary_checks"].append("全公開ページのテキスト演出指定・遅延読込・静的表示・JavaScript無効時の見出し")
            print(f"{len(original_text)}ページのテキスト演出指定と静的表示を確認しました。", flush=True)
            with_page(320, 568, "reduce", check_short_viewport)
            report["auxiliary_checks"].append("320×568pxの固定ナビ・キーボード操作・FAQ遷移")
            print("320×568pxの固定ナビ・キーボード操作・FAQ遷移を確認しました。", flush=True)
            for width, height in ((320, 568), (390, 844), (768, 1024), (1024, 768), (1440, 900)):
                with_page(width, height, "reduce", check_find_bar)
            for width, height in ((320, 720), (390, 844)):
                with_page(width, height, "reduce", check_find_bar_large_text)
            with_page(390, 844, "reduce", check_estimate_plan)
            report["auxiliary_checks"].append("サービスから試算へ進んだときの支援料")
            for width, height in ((844, 390), (280, 568), (1280, 480)):
                with_page(width, height, "reduce", check_find_bar_released)
            with_page(390, 844, "reduce", check_find_bar_without_javascript, javascript=False)
            report["auxiliary_checks"].append("読みもの・FAQの検索と分類の固定、途中での変更、戻る操作、固定しない条件、JavaScript無効時")
            print("読みもの・FAQの検索と分類の固定、途中での変更、固定しない条件を確認しました。", flush=True)
            for width, height in ((280, 568), (320, 568), (375, 812), (599, 812), (600, 812), (1199, 600), (1200, 599), (1200, 600), (1600, 900)):
                with_page(width, height, "reduce", check_social_switch)
            with_page(1600, 900, "reduce", check_social_directory)
            report["auxiliary_checks"].append("SNSの表示境界・フッターへのフォーカス移管・全アカウントの到達性")
            print("SNSの表示切替・フォーカス・全アカウントの到達性を確認しました。", flush=True)
            with_page(1280, 760, "reduce", check_navigation)
            with_page(320, 568, "reduce", lambda page, origin: check_navigation(page, origin, touch=True), touch=True)
            report["auxiliary_checks"].append("ヘッダーメニューのホバー・キーボード・タッチ操作")
            print("ヘッダーメニューのホバー・キーボード・タッチ操作を確認しました。", flush=True)
            with_page(1600, 900, "reduce", check_service_reading)
            with_page(375, 812, "reduce", check_service_reading)
            with_page(1280, 760, "reduce", check_service_list_reading)
            with_page(375, 812, "reduce", check_service_list_reading)
            report["auxiliary_checks"].append("サービス詳細の本文との重なり、一覧の見出し固定と解除、目次と改行")
            print("サービス詳細での本文の見え方、一覧での見出し固定と解除、目次の現在位置、改行を確認しました。", flush=True)
            with_page(1280, 400, "reduce", check_short_outline)
            report["auxiliary_checks"].append("高さ400pxの目次・無料相談・キーボードによる項目移動")
            print("高さ400pxのデスクトップで目次と無料相談の見え方を確認しました。", flush=True)
            for width, height in ((320, 568), (375, 812), (1280, 760), (1600, 900)):
                with_page(width, height, "reduce", check_numbered_flows)
            report["auxiliary_checks"].append("サービス・相談・読みものの番号付き工程図・矢印の整列・相談窓口の設定と優先順")
            print("サービス・相談・読みものの工程図の整列、Googleフォームを優先する相談窓口を確認しました。", flush=True)
        finally:
            browser.close()
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                (args.output / "animation-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
