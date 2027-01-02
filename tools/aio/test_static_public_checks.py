import copy
import json
import unittest

from 公開前チェック import (SITE_CONFIG, Page, article_citation_issues, article_identity_issues, article_lastmod, dock_content_issues, footer_content_issues, llms_issues, manual_sitemap_dates, public_language_issues, public_sitemap_routes, recognition_privacy_issues, required_routes,
                       robots_issues, monthly_agreement_issues, service_content_issues, service_offer_issues, sitemap_entries, sitemap_urls, structured_identity_issues, workflow_description_issues,
                       workflow_example_issues)


class StaticPublicChecksTest(unittest.TestCase):
    def test_recognition_privacy_explains_collection_and_aggregate_use(self):
        body = ("当サイトを知った経路を取り扱います。認知経路を個人を識別しない形で集計し、"
                "サイト・情報発信の改善に活用します。回答原本や個人を識別できる情報を公開しません。")
        self.assertFalse(recognition_privacy_issues(Page(f"<main>{body}</main>")))
        self.assertTrue(recognition_privacy_issues(Page(f"<footer>{body}</footer>")))
        self.assertTrue(recognition_privacy_issues(Page(f"<main>{body.replace('知った経路', '知った経路（任意）')}</main>")))

    def test_public_sitemap_routes_accept_new_pages_and_exclude_private_or_noncanonical_urls(self):
        origin = "https://example.invalid"
        routes = {"/", "/new-page/", "/articles/new-reading/"}
        self.assertEqual(public_sitemap_routes([origin + route for route in routes], origin), routes)
        for url in ("https://other.invalid/new-page/", origin + "/new-page", origin + "/new-page/?q=1",
                    origin + "/new-page/#fragment", origin + "/admin/", origin + "/api/",
                    origin + "/%61dmin/", origin + "/404/", origin + "//new-page/",
                    origin + "/a/../b/", origin + "/a%5Cb/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                public_sitemap_routes([url], origin)

    def test_article_citations_match_visible_source_links(self):
        source = "https://note.com/example/n/article"
        link = f'<main><a href="{source}">出典</a></main>'
        data = f'<script type="application/ld+json">{{"@type":"Article","citation":["{source}"]}}</script>'
        self.assertFalse(article_citation_issues(Page(link + data), "/articles/test/"))
        self.assertTrue(article_citation_issues(Page(data), "/articles/test/"))
        self.assertTrue(article_citation_issues(Page(link + data.replace(f'"{source}"]', f'"{source}","{source}"]')), "/articles/test/"))
        self.assertTrue(article_citation_issues(Page(link + data.replace(f'"{source}"', 'null')), "/articles/test/"))

    def test_article_identity_matches_canonical_url_and_representative_profile(self):
        origin, route = "https://example.invalid", "/articles/test/"
        person = {"@type": "Person", "@id": origin + "/about/profile/#person", "url": origin + "/about/profile/",
                  "name": json.loads(SITE_CONFIG.read_text(encoding="utf-8"))["profile"]["name"]}
        article = {"@type": "Article", "mainEntityOfPage": origin + route, "author": person, "publisher": person}

        def issues(*entities):
            return article_identity_issues(Page("".join(
                f'<script type="application/ld+json">{json.dumps(entity)}</script>' for entity in entities)), route, origin)

        self.assertEqual(issues(article, {"@type": "BreadcrumbList"}), [])
        self.assertEqual(len(issues(article, article)), 1)
        for url in (None, route, origin + "/articles/other/", "https://other.invalid" + route):
            with self.subTest(url=url):
                self.assertEqual(issues({**article, "mainEntityOfPage": url}),
                                 [f"{route} 記事の構造化データのURLが正規URLと一致していません。"])
        for key, label in (("author", "著者"), ("publisher", "発行者")):
            for value in (None, person["name"], [], {**person, "@type": "Organization"}, {**person, "name": "別の人"},
                          {**person, "@id": origin + "/#person"}, {**person, "url": "https://other.invalid/"}):
                with self.subTest(key=key, value=value):
                    self.assertEqual(issues({**article, key: value}),
                                     [f"{route} 記事の{label}が代表紹介の人物情報と一致していません。"])

    def test_llms_references_match_public_pages_and_preview(self):
        origin = "https://example.invalid"
        routes = {"/", "/articles/example/", "/services/workflows/", "/about/profile/", "/contact/", "/faq/", "/works/", "/works/practice/", "/new-page/"}
        content = "\n".join(f"- [案内]({origin}{route})" for route in sorted(routes))
        self.assertFalse(llms_issues(content, origin, routes))
        self.assertFalse(llms_issues("確認用プレビュー\n", None, routes))
        self.assertTrue(llms_issues(content, None, routes))
        self.assertTrue(llms_issues(content.replace("/articles/example/", "/articles/missing/"), origin, routes))
        self.assertTrue(llms_issues(content.replace(f"- [案内]({origin}/new-page/)", ""), origin, routes))
        self.assertTrue(llms_issues(content + f"\n- [重複]({origin}/contact/)", origin, routes))

    def test_service_intent_and_evidence_are_visible_in_service_heading(self):
        service = {"slug": "workflows", "headline": "AIによる業務の\n業務自動化支援"}
        route = "/services/workflows/"
        sections = ''.join(f'<section id="{id}"></section>' for id in ("scenarios", "support", "approach", "deliverables", "cases", "agreement", "related"))
        view = '<h1><span>AIによる業務の</span><span>業務自動化支援</span></h1><a href="/contact/">相談</a><a href="#cases">公開資料</a>' + sections + '<script type="application/ld+json">{"@type":"Service"}</script>'
        self.assertFalse(service_content_issues({route: Page(view)}, [service]))
        self.assertTrue(service_content_issues({route: Page(view.replace("AIによる業務の", "一般的な見出し"))}, [service]))
        self.assertTrue(service_content_issues({route: Page(view.replace('href="#cases"', 'href="#related"'))}, [service]))

    def test_public_language_checks_visible_text_meta_attributes_and_structured_data(self):
        for html in ('<main><span>ハー</span><span>ネス</span></main>',
                     '<meta name="description" content="ハーネス構築">',
                     '<meta property="og:description" content="GitHubの経験">',
                     '<img alt="化学工学の経験">', '<button aria-label="ＧｉｔＨｕｂ">相談</button>',
                     '<script type="application/ld+json">{"description":"化学工学の経験"}</script>',
                     '<a href="https://github.com/example/old">過去の資料</a>',
                     '<script type="application/ld+json">{"sameAs":["https://github.com/example"]}</script>'):
            with self.subTest(html=html):
                self.assertTrue(public_language_issues(Page(html), '/'))
        clean = ('<a href="/articles/ai-harness-design/" id="skills-harness-plugins">業務自動化</a>'
                 '<script>const internalId = "ハーネス";</script><p>GitHub Copilot</p>'
                 '<a href="https://github.com/features/copilot">GitHub Copilot</a>'
                 '<script type="application/ld+json">{"@id":"https://example.invalid/ハーネス", "name":"業務自動化"}</script>')
        self.assertFalse(public_language_issues(Page(clean), '/'))

    def test_official_source_title_is_preserved_but_ordinary_copy_is_checked(self):
        cite = '<a href="https://note.com/example/n/article" data-source-id="note-a" data-source-title><span>ハーネスの評価記録</span></a>'
        self.assertFalse(public_language_issues(Page(cite), '/articles/example/'))
        self.assertTrue(public_language_issues(Page(cite + '<p>ハーネスの構築</p>'), '/articles/example/'))
        self.assertTrue(public_language_issues(Page(cite.replace(' data-source-id="note-a"', '')), '/articles/example/'))
        self.assertTrue(public_language_issues(Page(cite.replace('https://note.com/example/n/article', '/contact/')), '/articles/example/'))
        revenue = '<a href="https://note.com/example/n/article" data-source-id="note-a" data-source-title><span>年商</span><span>１億円を目指す</span></a>'
        self.assertTrue(public_language_issues(Page(revenue), '/articles/example/'))
        self.assertTrue(public_language_issues(Page('<p>月商８３０万円への挑戦</p>'), '/'))
        self.assertFalse(public_language_issues(Page('<p>サービス料金は月額49.8万円からです。</p>'), '/'))

    def test_company_size_is_never_shown_as_a_condition(self):
        for text in ('社員２０人以上の会社に限ります。', '10名以上の企業向けです。', '10人を超える規模の会社におすすめです。', '従業員10人未満はお受けできません。', '半年で元が取れます。'):
            with self.subTest(text=text):
                self.assertTrue(public_language_issues(Page(f'<p>{text}</p>'), '/'))
        for text in ('企業規模や役職を問わずご相談いただけます。', '交流会には50人以上が参加しました。', '多くの社員が毎日書く日報を見直します。', '手元の資料をもとに取り組みます。'):
            with self.subTest(text=text):
                self.assertFalse(public_language_issues(Page(f'<p>{text}</p>'), '/'))

    def test_workflow_description_and_normal_footer_are_required(self):
        full = '<main>議事録を作成し、関係者へメールで共有し、次の作業につなげます。</main>'
        self.assertFalse(workflow_description_issues(Page(full), '/services/workflows/'))
        self.assertTrue(workflow_description_issues(Page(full.replace('メール', '書類')), '/services/workflows/'))
        self.assertTrue(workflow_description_issues(Page(full.replace('次の作業', '資料整理')), '/services/workflows/'))
        self.assertTrue(workflow_description_issues(Page(full.replace('main', 'footer')), '/services/workflows/'))
        home = '<main>人材不足・時間不足のための業務改善。確認・判断・共有から次の仕事までつなぐ仕組み。</main>'
        self.assertFalse(workflow_description_issues(Page(home), '/'))
        self.assertTrue(workflow_description_issues(Page(home.replace('時間不足', '事務')), '/'))
        footer = '<footer><a href="/faq/">質問</a><a href="/privacy/">情報管理</a><a href="/contact/" data-interest-link="footer_contact">相談</a></footer>'
        self.assertFalse(footer_content_issues(Page(footer), '/'))
        self.assertTrue(footer_content_issues(Page(footer.replace('footer_contact', 'header_contact')), '/'))
        principle = 'AIで作った成果を次の仕事につなげます。'
        self.assertFalse(footer_content_issues(Page(footer.replace('</footer>', f'<p>{principle}</p></footer>')), '/', principle))
        self.assertTrue(footer_content_issues(Page(footer), '/', principle))
        self.assertTrue(footer_content_issues(Page(footer), '/', policies={'/terms/'}))
        self.assertFalse(footer_content_issues(Page(footer.replace('</footer>', '<a href="/terms/">利用規約</a></footer>')), '/', policies={'/terms/'}))
        self.assertTrue(public_language_issues(Page(footer.replace('<footer>', '<footer class="fixed-footer">')), '/'))

    def test_always_visible_social_dock_matches_site_profiles_and_stays_outside_footer(self):
        profiles = [{"id": "youtube", "url": "https://www.youtube.com/channel/example"},
                    {"id": "x", "url": "https://x.com/example"}]
        social = ('<li><a href="https://www.youtube.com/channel/example?openExternalBrowser=1" data-publication-channel="youtube">YouTube</a></li>'
                  '<li><a href="https://x.com/example" data-publication-channel="x">X</a></li>'
                  '<li><a href="https://example-group.peatix.com/" data-publication-channel="peatix">Peatix</a></li>')
        dock = ('<nav class="social-dock" aria-label="SNSと相談"><div class="frame"><ul>' + social + '</ul>'
                '<a href="/contact/" data-interest-link="dock_contact">相談する</a></div></nav>')
        footer = '<footer class="site-footer"><a href="/contact/" data-interest-link="footer_contact">相談</a></footer>'
        self.assertFalse(dock_content_issues(Page(footer + dock), '/', profiles))
        broken = {
            "フッターの中": '<footer class="site-footer">' + dock + '</footer>',
            "SNS欄がない": footer,
            "SNS欄が2つ": dock + dock,
            "相談の計測名が違う": dock.replace('dock_contact', 'footer_contact'),
            "相談がない": dock.replace('<a href="/contact/" data-interest-link="dock_contact">相談する</a>', ''),
            "URLが設定と違う": dock.replace('https://x.com/example"', 'https://x.com/other"'),
            "YouTubeに指定パラメータがない": dock.replace('?openExternalBrowser=1', ''),
            "YouTubeに指定パラメータが重複する": dock.replace('?openExternalBrowser=1', '?openExternalBrowser=1&amp;openExternalBrowser=1'),
            "YouTubeの別チャンネル": dock.replace('/channel/example?', '/channel/other?'),
            "設定にないSNS": dock.replace('</ul>', '<li><a href="https://note.com/example" data-publication-channel="note">note</a></li></ul>'),
            "SNSが欠けている": dock.replace('<li><a href="https://x.com/example" data-publication-channel="x">X</a></li>', ''),
            "Peatixの宛先が違う": dock.replace('https://example-group.peatix.com/', 'https://peatix.example.com/'),
            "Peatixにポート": dock.replace('https://example-group.peatix.com/', 'https://example-group.peatix.com:8443/'),
            "閉じていない": dock.replace('</nav>', ''),
        }
        for name, html in broken.items():
            with self.subTest(name=name):
                self.assertTrue(dock_content_issues(Page(html), '/', profiles))

    def test_workflow_examples_match_every_rendered_step_and_customization(self):
        route = '/services/workflows/'
        phase_labels = [('trigger', '受信'), ('process', '内容を整理'), ('handoff', '連絡と登録'), ('followup', '未完了を確認')]
        examples = []
        for i in range(3):
            labels = phase_labels[:2] + [('confirm', '人が確認')] + phase_labels[2:] if i == 0 else phase_labels
            examples.append({'title': f'仕事{i}の例', 'description': f'仕事{i}の想定例です。',
                             'steps': [{'kind': kind, 'text': f'仕事{i}：{text}'} for kind, text in labels]})
        note = '環境・権限と仕事の進め方に応じ、顧客ごとに連携条件を調整します。'
        service = {'examples': examples, 'agreement': {'scopeNote': note}}

        def view(records):
            panels = []
            for example in records:
                steps = ''.join(f'<li data-workflow-step="{step["kind"]}"><h3>{step["kind"]}</h3><p data-workflow-description>{step["text"]}</p></li>'
                                for step in example['steps'])
                panels.append(f'<h3>{example["title"]}</h3><p>{example["description"]}</p><ol data-workflow-example>{steps}</ol>')
            return '<main>' + ''.join(panels) + f'<p>{note}</p></main>'

        valid = view(examples)
        self.assertFalse(workflow_example_issues(Page(valid), route, service))
        for html in (valid.replace('仕事0：内容を整理', '別の工程'),
                     valid.replace('data-workflow-step="handoff"', 'data-workflow-step="followup"', 1),
                     valid.replace('data-workflow-step="trigger"', 'hidden data-workflow-step="trigger"', 1),
                     valid.replace('data-workflow-description', '', 1),
                     valid.replace('data-workflow-description', 'data-workflow-description hidden', 1),
                     valid.replace('<ol data-workflow-example>', '<ul data-workflow-example>', 1),
                     valid.replace('仕事1の想定例です。', '仕事1の例です。'),
                     valid.replace(note, ''), view(examples[1:]), view([examples[1], examples[0], examples[2]])):
            with self.subTest(html=html):
                self.assertTrue(workflow_example_issues(Page(html), route, service))
        changed = copy.deepcopy(service)
        changed['examples'][0]['steps'].reverse()
        self.assertTrue(workflow_example_issues(Page(view(changed['examples'])), route, changed))
        changed = copy.deepcopy(service)
        changed['examples'][0]['steps'].pop()
        self.assertTrue(workflow_example_issues(Page(view(changed['examples'])), route, changed))
        changed = copy.deepcopy(service)
        changed['examples'][0]['description'] = '実際の成果です。'
        self.assertTrue(workflow_example_issues(Page(view(changed['examples'])), route, changed))

    def test_monthly_agreement_conditions_cannot_drift(self):
        agreement = {"conditions": ["月2回の打ち合わせ", "打ち合わせ以外の日もメッセージで対応", "操作手順書の共有"],
                     "scopeNote": "契約前は共有できる範囲で相談。契約後に詳細を確認。AI・外部サービス・権限や追加費用は別途相談。"}
        services = [{"slug": slug, "agreement": copy.deepcopy(agreement)} for slug in ("ai-adoption", "workflows")]
        text = "".join(agreement["conditions"]) + agreement["scopeNote"]
        route = "/contact/"
        adoption_panel = f'<details data-contract-service="ai-adoption">{text}</details>'
        workflow_panel = f'<details data-contract-service="workflows">{text}</details>'
        good = {route: Page(f"<main>{adoption_panel}{workflow_panel}</main>")}
        self.assertFalse(monthly_agreement_issues(good, services, require_offers=False))
        self.assertTrue(monthly_agreement_issues({route: Page(f"<main>{adoption_panel}{adoption_panel}</main>")}, services, require_offers=False))
        self.assertTrue(monthly_agreement_issues({route: Page(f"<main>{adoption_panel}</main>")}, services, require_offers=False))
        changed = copy.deepcopy(services)
        changed[1]["agreement"]["conditions"].pop()
        self.assertTrue(monthly_agreement_issues(good, changed, require_offers=False))
        for service in changed:
            service["agreement"]["conditions"] = ["月2回の打ち合わせ"]
        self.assertTrue(monthly_agreement_issues(good, changed, require_offers=False))
        changed = copy.deepcopy(services)
        for service in changed:
            service["agreement"]["scopeNote"] = "契約前に詳細を決定します。"
        self.assertTrue(monthly_agreement_issues(good, changed, require_offers=False))

        # 表示がそろっていても機械可読データが古ければ不合格とする。
        detail_route = "/services/ai-adoption/"
        service_entity = '<script type="application/ld+json">{"@type":"Service","offers":[{"description":"' + text + '"}]}</script>'
        faq_entity = '<script type="application/ld+json">{"@type":"FAQPage","mainEntity":[{"acceptedAnswer":{"text":"' + text + '"}}]}</script>'
        html = f'<main>{adoption_panel}<details data-faq-id="adoption-price-and-duration">{text}</details></main>'
        self.assertFalse(monthly_agreement_issues({detail_route: Page(html + service_entity + faq_entity)}, services))
        self.assertTrue(monthly_agreement_issues({detail_route: Page(html + faq_entity)}, services))
        self.assertTrue(monthly_agreement_issues({detail_route: Page(html + service_entity)}, services))

    def test_service_scope_uses_same_public_source(self):
        service = {"slug": "workflows", "prices": [], "comparison": {"outcome": "開発"},
                   "guideDescription": "業務システム・アプリを開発する支援です。",
                   "description": "業務に合わせて独自システムを開発します。", "headline": "業務自動化"}
        for route in ("/", "/about/", "/services/", "/faq/"):
            page = Page(f'<main>{service["guideDescription"]}</main>')
            self.assertFalse(service_content_issues({route: page}, [service]))
            self.assertTrue(service_content_issues({route: Page('<main>旧来の説明</main>')}, [service]))
        route = "/services/workflows/"
        page = Page(f'<main>{service["guideDescription"]}{service["description"]}</main>')
        issues = service_content_issues({route: page}, [service], require_offers=False)
        self.assertFalse(any("提供範囲" in issue or "支援範囲" in issue for issue in issues))
        page = Page(f'<main>{service["guideDescription"]}</main>')
        self.assertTrue(any("提供範囲" in issue for issue in service_content_issues({route: page}, [service])))
        page = Page(f'<main>{service["guideDescription"]}{service["description"]}</main><script type="application/ld+json">{{"@type":"Service","description":"{service["description"]}"}}</script>')
        self.assertFalse(any("構造化データのサービス提供範囲" in issue for issue in service_content_issues({route: page}, [service])))

    def test_required_routes_include_article_pages(self):
        self.assertIn("/articles/ai-harness-design/", required_routes())
        self.assertTrue({"/works/akashi-ai-lab/", "/works/hyogo-ai/", "/works/practice/"} <= required_routes())

    def test_required_routes_include_all_activity_pages(self):
        self.assertTrue({"/works/hyogo-ai/", "/works/akashi-ai-lab/", "/works/practice/", "/works/publishing/"} <= required_routes())

    def test_required_routes_include_all_policy_pages(self):
        self.assertTrue({"/privacy/", "/ai-policy/", "/security-policy/", "/customer-harassment-policy/",
                         "/terms/", "/anti-social-forces-policy/"} <= required_routes())

    def test_generated_prices_are_checked_against_the_service_data(self):
        price = {"name": "手順づくり", "amount": 300000, "unit": "month", "tax": "exclusive", "minimumMonths": 3}
        service = {"slug": "workflows", "prices": [price]}
        card = '<ul class="service-pricing"><li>手順づくり<strong>300,000円〜</strong>／月（税抜）<p>最低契約期間 3か月</p><ul><li>指示と資料</li><li>確認手順</li></ul></li></ul>'
        self.assertFalse(service_content_issues({"/services/": Page(card)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("300,000円", "800,000円"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("（税抜）", "（税込）"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("（税抜）", "（税抜）税込330,000円〜"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page("")}, [service]))

    def test_operation_support_requires_the_fee_and_the_estimate_condition(self):
        support = {"amount": 88000, "extra": "大幅な機能追加はその都度別途お見積もりします。"}
        def issues(note):
            return service_content_issues({"/faq/": Page(f"<main>{note}</main>")}, [], operation_support=support)
        self.assertFalse(issues("月額の目安は88,000円です。" + support["extra"]))
        self.assertTrue(issues("月額の目安は88,000円です。"))
        self.assertTrue(issues("月額の目安は98,000円です。" + support["extra"]))

    def test_removed_price_in_faq_prose_or_structured_answer_is_rejected(self):
        price = {"name":"連携支援", "amount":598000, "unit":"month", "tax":"exclusive"}
        services = [{"slug":"workflows", "prices":[price]}]
        self.assertFalse(service_content_issues({"/faq/":Page("<main>月額598,000円からです。</main>")}, services))
        for old in ("298,000円", "29.8万円", "29万8000円", "２９万８０００円", "29万8千円", "¥298,000"):
            self.assertTrue(service_content_issues({"/faq/":Page(f"<main>支援料金は月額{old}です。</main>")}, services))
            structured = '<script type="application/ld+json">{"@type":"FAQPage","mainEntity":[{"acceptedAnswer":{"text":"'+old+'"}}]}</script>'
            self.assertTrue(service_content_issues({"/faq/":Page(structured)}, services))

    def test_structured_service_offers_match_current_prices(self):
        import json
        price = {"name":"連携支援", "amount":598000, "unit":"month", "tax":"exclusive", "minimumMonths":3}
        primary = {"@type":"Offer", "name":price["name"], "description":"最低契約期間3か月。",
                   "priceSpecification":{"@type":"UnitPriceSpecification","minPrice":598000,
                                         "priceCurrency":"JPY","valueAddedTaxIncluded":False,"unitText":"月"}}
        def page(offers):
            return Page('<script type="application/ld+json">' + json.dumps({"@type":"Service","offers":offers}) + '</script>')
        self.assertFalse(service_offer_issues(page([primary]), "/services/workflows/", [price]))
        removed = copy.deepcopy(primary)
        removed["name"] = "単品支援"
        removed["priceSpecification"]["minPrice"] = 298000
        self.assertTrue(service_offer_issues(page([primary, removed]), "/services/workflows/", [price]))
        self.assertTrue(service_offer_issues(page([removed]), "/services/workflows/", [price]))
        for key, value in (("minPrice",298000),("unitText","案件"),("valueAddedTaxIncluded",True)):
            incorrect = copy.deepcopy(primary)
            incorrect["priceSpecification"][key] = value
            self.assertTrue(service_offer_issues(page([incorrect]), "/services/workflows/", [price]))
        self.assertTrue(service_offer_issues(page([{**primary,"description":"最低契約期間1か月"}]), "/services/workflows/", [price]))
        self.assertTrue(service_offer_issues(page([]), "/services/workflows/", [price]))

    def test_separate_ai_usage_fee_is_required_and_old_fee_text_is_rejected(self):
        note = "お客様が契約するAIサービスの利用料は、支援料金とは別にお客様にご負担いただきます。"
        price = {"name": "支援", "amount": 300000, "unit": "project", "tax": "exclusive"}
        services = [{"slug": "workflows", "prices": [price]}]
        card = '<ul class="service-pricing"><li>支援300,000円〜／案件（税抜）</li></ul>'
        valid = Page(f'<main>{card}<p>{note}</p></main>')
        self.assertFalse(service_content_issues({"/services/": valid, "/faq/": Page(f"<main>{note}</main>")}, services, note))
        self.assertTrue(service_content_issues({"/services/": Page(f"<main>{card}</main>")}, services, note))
        self.assertTrue(service_content_issues({"/faq/": Page("<main></main>")}, services, note))
        self.assertTrue(service_content_issues({"/services/": Page(f"<main>{card}{note}<li>AI導入にかかるAI利用料</li></main>")}, services, note))

    def test_project_price_uses_the_confirmed_project_unit(self):
        price = {"name": "AI導入・業務改善支援", "amount": 200000, "unit": "project", "tax": "exclusive"}
        service = {"slug": "ai-adoption", "prices": [price]}
        card = '<ul class="service-pricing"><li>AI導入・業務改善支援<strong>200,000円〜</strong>／案件（税抜）</li></ul>'
        self.assertFalse(service_content_issues({"/services/": Page(card)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("／案件", ""))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("200,000円", "50,000円"))}, [service]))
        price["minimumMonths"] = 3
        self.assertTrue(service_content_issues({"/services/": Page(card)}, [service]))
        card = card.replace("（税抜）", "（税抜）<p>最低契約期間 3か月</p>")
        self.assertFalse(service_content_issues({"/services/": Page(card)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("3か月", "1か月"))}, [service]))

    def test_structured_identities_are_defined_and_consistent_across_pages(self):
        brand = {"@type": "Brand", "@id": "https://example.invalid/#brand", "name": "屋号", "url": "https://example.invalid/"}
        service = {"@type": "Service", "brand": {"@type": "Brand", "@id": brand["@id"], "name": "屋号"}}

        def issues(*entities):
            return structured_identity_issues({f"/{index}/": Page(f'<script type="application/ld+json">{json.dumps(entity)}</script>')
                                               for index, entity in enumerate(entities)}, "屋号")

        self.assertEqual(issues({"@type": "Person", "brand": brand}, service), [])
        self.assertTrue(any("nameがページによって違います" in issue for issue in issues(brand, {**brand, "name": "別の屋号"})))
        self.assertTrue(any("urlがページによって違います" in issue for issue in issues(brand, {**brand, "url": "https://example.invalid/other/"})))
        self.assertTrue(any("説明する項目がどのページにもありません" in issue for issue in issues({"@type": "Article", "author": {"@type": "Person", "@id": "#person"}})))
        self.assertTrue(any("サイトの設定と一致" in issue for issue in issues({**brand, "name": "別の屋号"})))

    def test_training_travel_fee_and_free_initial_meeting_are_both_required(self):
        delivery = "研修は原則として対面で実施します。対面研修では出張費を別途申し受けます。"
        initial = "初回相談は無料です。"
        services = [{"slug": "training", "agreement": {"deliveryNote": delivery}}]
        pages = {route: Page(f"<main>{delivery}{initial}</main>") for route in ("/services/", "/contact/", "/faq/")}
        self.assertFalse(service_content_issues(pages, services, initial_consultation=initial))
        for route in pages:
            self.assertTrue(service_content_issues({**pages, route: Page(f"<main>{initial}</main>")}, services, initial_consultation=initial))
        for route in ("/contact/", "/faq/"):
            self.assertTrue(service_content_issues({**pages, route: Page(f"<main>{delivery}</main>")}, services, initial_consultation=initial))
        redundant = "初回のお打ち合わせにかかる交通費もいただきません。"
        self.assertTrue(service_content_issues({**pages, "/articles/example/": Page(f"<main>{initial}{redundant}</main>")}, services, initial_consultation=initial))
        self.assertTrue(service_content_issues({**pages, "/articles/example/": Page('<main>初回相談は無料です。</main><script type="application/ld+json">{"description":"初回相談の交通費は無料です。"}</script>')}, services, initial_consultation=initial))

    def test_common_contract_period_is_scoped_to_its_price_group(self):
        first = {"name": "手順づくり", "amount": 300000, "unit": "month", "tax": "exclusive", "minimumMonths": 3}
        second = {**first, "name": "機能連携", "amount": 600000}
        cards = '<p class="common-plan-term">共通の最低契約期間 3か月</p><ul class="service-pricing"><li>手順づくり300,000円〜／月（税抜）</li><li>機能連携600,000円〜／月（税抜）</li></ul>'
        service = {"slug": "workflows", "prices": [first, second]}
        self.assertFalse(service_content_issues({"/services/": Page(cards)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(cards.replace("3か月", "4か月"))}, [service]))
        other = '<ul class="service-pricing"><li>手順づくり300,000円〜／月（税抜）</li></ul>'
        self.assertTrue(service_content_issues({"/services/": Page(cards + other)}, [service, {"slug": "other", "prices": [first]}]))

    def test_robots_directives_normalized_and_root_block_detected(self):
        origin = "https://example.invalid"
        allowed = f"USER-AGENT: *\nAllow: /  # all\nDisallow: /admin\nDisallow: /api\nContent-signal: search=yes, ai-input=yes\nSitemap: {origin}/sitemap.xml\n"
        self.assertFalse(robots_issues(allowed, origin))
        self.assertTrue(robots_issues(allowed + "dISAllow : /  # blocked\n", origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api\n", ""), origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api", "Disallow: /api/"), origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api", "User-agent: Cloudflare-AI-Search\nDisallow: /api"), origin))

    def test_robots_content_signal_allows_only_search_and_ai_input_in_production(self):
        origin = "https://example.invalid"
        access = "User-agent: *\nDisallow: /admin\nDisallow: /api\nAllow: /\n"
        sitemap = f"Sitemap: {origin}/sitemap.xml\n"
        signal = "Content-signal: search=yes, ai-input=yes\n"
        for valid in (signal, "CONTENT-SIGNAL: AI-Input=yes,search=YES  # 検索と回答\n", "# Content-signal: ai-train=yes\n" + signal):
            with self.subTest(valid=valid):
                self.assertEqual(robots_issues(access + valid + sitemap, origin), [])
        for invalid in ("", "Content-signal:\n", "# " + signal, "Content-signal: search=yes\n", "Content-signal: ai-input=yes\n",
                        signal * 2, "Content-signal: search=yes\nContent-signal: ai-input=yes\n",
                        "Content-signal: search=yes, search=yes, ai-input=yes\n",
                        "Content-signal: search=yes, ai-input=yes, ai-train=yes\n", signal + "Content-signal: ai-train=yes\n",
                        "Content-signal: search=yes, ai-input=no\n", "Content-signal: search=yes, ai-input=yes, ai-input=no\n",
                        signal + "Content-signal: search=no\n"):
            with self.subTest(invalid=invalid):
                issues = robots_issues(access + invalid + sitemap, origin)
                self.assertEqual(len(issues), 1)
                self.assertIn("Content-signal", issues[0])
        self.assertEqual(robots_issues(access, None), [])
        for invalid in (signal, "Content-signal: search=no\n", "Content-signal:\n"):
            with self.subTest(preview=invalid):
                self.assertEqual(len(robots_issues(access + invalid, None)), 1)

    def test_duplicate_or_incomplete_sitemap_rejected(self):
        for xml in ("<sitemapindex/>", "<urlset><url/></urlset>", "<urlset><url><loc>/</loc></url><url><loc>/</loc></url></urlset>"):
            with self.assertRaises(ValueError):
                sitemap_urls(xml)

    def test_manual_sitemap_dates_require_actual_change_record(self):
        updates = [
            {"path": "/", "date": "2026-12-20", "reason": "本文更新"},
            {"path": "/", "date": "2026-12-22", "reason": "本文更新"},
            {"path": "/", "date": "2026-12-19", "reason": "本文更新"},
        ]
        self.assertEqual(manual_sitemap_dates(updates), {"/": "2026-12-22"})
        for field, invalid in (("path", None), ("path", "about/"), ("path", "/about"),
                               ("date", "2026-02-30"), ("reason", None), ("reason", " ")):
            with self.assertRaises(ValueError):
                manual_sitemap_dates([{**updates[0], field: invalid}])

    def test_article_dates_and_sitemap_use_only_real_publication_dates(self):
        article = '<script type="application/ld+json">{"@type":"Article","datePublished":"2026-12-01","dateModified":"2026-12-20"}</script>'
        visible = '<main><time data-article-date="published" datetime="2026-12-01">公開日</time><time data-article-date="modified" datetime="2026-12-20">更新日</time></main>'
        self.assertEqual(article_lastmod(Page(visible + article)), "2026-12-20")
        self.assertIsNone(article_lastmod(Page('<script type="application/ld+json">{"@type":"Article"}</script>')))
        for html in (article, visible + article.replace("2026-12-20", "2026-11-20"),
                     visible + article.replace("2026-12-20", "2026-02-30"),
                     visible.replace("2026-12-20", "2026-12-21") + article):
            with self.assertRaises(ValueError):
                article_lastmod(Page(html))
        xml = '<urlset><url><loc>https://example.invalid/a/</loc><lastmod>2026-12-20</lastmod></url></urlset>'
        self.assertEqual(sitemap_entries(xml), {"https://example.invalid/a/": "2026-12-20"})
        with self.assertRaises(ValueError):
            sitemap_entries(xml.replace("2026-12-20", "2026-02-30"))


if __name__ == "__main__":
    unittest.main()
