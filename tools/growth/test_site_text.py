import json
from pathlib import Path
import re
import unittest

import site_text

RAW = (Path(__file__).resolve().parents[2] / site_text.FILE).read_text(encoding='utf-8')
SAME = '仕事の流れを聞き取ります。'
SITE = {'brand': SAME, 'services': [
    {'slug': 'workflows', 'title': '業務の仕組み化', 'heading': '大見出し', 'price': '月額5万円', 'description': SAME, 'concern': '複数のページに載る困りごと', 'guideDescription': '複数のページに載る案内',
     'scenarios': [SAME, '料金は月額5万円です。', '同じ作業を繰り返している'], 'supportItems': [{'title': '聞き取り', 'description': SAME}],
     'examples': [{'title': '日報', 'description': '集計を自動にする', 'steps': [{'kind': 'ai', 'text': '要点を書き出す'}]}]},
    {'slug': 'other', 'description': '対象外のサービス'}]}


class SiteTextTest(unittest.TestCase):
    def test_only_listed_texts_without_prices_or_results_are_editable(self):
        self.assertEqual(site_text.texts(SITE), {
            'services.workflows.description': SAME, 'services.workflows.scenarios.2': '同じ作業を繰り返している', 'services.workflows.scenarios.0': SAME,
            'services.workflows.supportItems.0.title': '聞き取り', 'services.workflows.supportItems.0.description': SAME,
            'services.workflows.examples.0.title': '日報', 'services.workflows.examples.0.description': '集計を自動にする',
            'services.workflows.examples.0.steps.0.text': '要点を書き出す'})
        self.assertEqual(site_text.texts({}), {})

    def test_page_and_heading_follow_the_place(self):
        self.assertEqual(site_text.page_of('services.workflows.description'), '/services/workflows/')
        self.assertEqual(site_text.page_of('services.training.scenarios.1'), '/services/training/')
        for place in ('services.workflows.concern', 'services.workflows.guideDescription', 'services.workflows.title','services.workflows.price', 'services.other.description', 'contact.email', 'services.workflows.scenarios'):
            with self.subTest(place=place):
                self.assertIsNone(site_text.page_of(place))
        self.assertTrue(site_text.heading('services.workflows.supportItems.0.title'))
        self.assertFalse(site_text.heading('services.workflows.scenarios.2'))

    def test_every_editable_text_is_used_only_on_the_page_of_its_service(self):
        """公開後は page_of の1ページだけを照合するため、ほかのページにも載る文を自動の対象に含めない。"""
        source = Path(__file__).resolve().parents[2] / 'site/src'
        files = {path.relative_to(source).as_posix(): path.read_text(encoding='utf-8') for path in source.rglob('*') if path.suffix in ('.astro', '.ts')}
        def used(item):
            return {name for name, text in files.items() if re.search(rf'\b(?:service|item|workflow|adoption|training)[!?]?\.{item}\b', text)}
        items = {place.split('.')[2] for place in site_text.texts(json.loads(RAW))}
        self.assertTrue(items)
        for item in items:
            with self.subTest(item=item):
                self.assertEqual(used(item), {'pages/services/[slug].astro'})
        for item in ('concern', 'guideDescription'):
            with self.subTest(item=item):
                self.assertGreater(len(used(item)), 1)
                self.assertNotIn(item, items)

    def test_every_real_place_can_be_replaced_alone_with_the_format_kept(self):
        places = site_text.texts(json.loads(RAW))
        self.assertGreater(len(places), 50)
        for place, before in places.items():
            with self.subTest(place=place):
                text = site_text.replaced(RAW, place, before, '差し替えた"文"')
                self.assertEqual(site_text.texts(json.loads(text)), {**places, place: '差し替えた"文"'})
                self.assertEqual(text.count('\n'), RAW.count('\n'))
                self.assertEqual(len([1 for old, new in zip(RAW.splitlines(), text.splitlines()) if old != new]), 1)

    def test_the_same_sentence_elsewhere_is_left_alone(self):
        raw = json.dumps(SITE, ensure_ascii=False)
        changed = json.loads(site_text.replaced(raw, 'services.workflows.supportItems.0.description', SAME, '新しい文'))
        self.assertEqual((changed['brand'], changed['services'][0]['description'], changed['services'][0]['scenarios'][0]), (SAME, SAME, SAME))
        self.assertEqual(changed['services'][0]['supportItems'][0]['description'], '新しい文')
        for place, before in (('services.workflows.description', '別の文'), ('services.workflows.title', '業務の仕組み化'), ('services.workflows.scenarios.1', '料金は月額5万円です。')):
            with self.subTest(place=place), self.assertRaises(ValueError):
                site_text.replaced(raw, place, before, '新しい文')
        # 文字を別の書き方で保存したファイルは、書き換える箇所を決められないため変えない。
        with self.assertRaisesRegex(ValueError, '特定できません'):
            site_text.replaced(json.dumps(SITE), 'services.workflows.description', SAME, '新しい文')

    def test_only_the_reviewed_sentence_passes(self):
        raw = json.dumps(SITE, ensure_ascii=False, indent=2)
        item = {'place': 'services.workflows.scenarios.2', 'before': {'body': '同じ作業を繰り返している'}, 'after': {'body': '同じ作業を何度も繰り返している'}}
        text = site_text.replaced(raw, item['place'], item['before']['body'], item['after']['body'])
        self.assertTrue(site_text.reviewed(raw, text, item))
        self.assertFalse(site_text.reviewed(raw, text.replace('月額5万円', '月額3万円'), item))
        self.assertFalse(site_text.reviewed(raw, raw, item))
        self.assertFalse(site_text.reviewed(raw, text + '\n', item))
        self.assertFalse(site_text.reviewed(raw, text, {}))


    def test_page_settings_pass_only_when_the_reviewed_page_alone_changed(self):
        base = {'/': {'title': '題名'}, '/faq/': {'intro': SAME}}
        item = {'path': '/faq/', 'before': base['/faq/'], 'after': {'intro': SAME, 'faq': {'scope': '補足します。'}}}
        text = {**base, '/faq/': item['after']}
        def reviewed(before, after, record=item):
            return site_text.reviewed(json.dumps(before), json.dumps(after), record)
        self.assertTrue(reviewed(base, text))
        self.assertTrue(reviewed({}, {'/faq/': {'intro': SAME}}, {'path': '/faq/', 'before': None, 'after': {'intro': SAME}}))
        for name, (before, after) in {'別のページ': (base, {**text, '/': {'title': '別の題名'}}), '別の項目': (base, {**text, '/faq/': {**item['after'], 'title': '題名'}}),
                                      '元の版': ({**base, '/faq/': {}}, text), '消えたページ': (base, {'/faq/': item['after']}), '変更なし': (base, base)}.items():
            with self.subTest(name=name):
                self.assertFalse(reviewed(before, after))
        self.assertFalse(site_text.reviewed('{', '{}', item))

    def test_changed_items_are_compared_with_the_same_items_of_a_later_version(self):
        item = {'path': '/faq/', 'before': {'intro': SAME, 'faq': {'scope': '前', 'fee': '同じ'}}, 'after': {'intro': SAME, 'description': '説明', 'faq': {'scope': '後', 'fee': '同じ'}}}
        self.assertEqual(site_text.changed_copy(item), {'description': '説明', 'faq': {'scope': '後'}})
        later = {'/faq/': {'intro': '別の補足', 'description': '後の説明', 'faq': {'fee': '変えた'}}}
        self.assertEqual(site_text.current_copy(json.dumps(later), item), {'description': '後の説明', 'faq': {'scope': None}})
        self.assertEqual(site_text.current_copy('{}', item), {'description': None, 'faq': {'scope': None}})
        body = {'place': 'services.workflows.scenarios.2', 'before': {'body': '前'}, 'after': {'body': '後'}}
        self.assertEqual(site_text.current_copy(json.dumps(SITE), body), {'body': '同じ作業を繰り返している'})
        self.assertEqual(site_text.current_copy(json.dumps(SITE), {**body, 'place': 'services.workflows.scenarios.9'}), {'body': None})

    def test_one_check_covers_every_field_published_without_the_owner(self):
        added = '完成の条件を先に決めます。'
        def item(field, before, after, **extra):
            if field == 'faq':
                before, after = {'scope': before} if before else {}, {'scope': after}
            return {'before': {field: before} if before else None, 'after': {field: after}, **extra}
        place = {'place': 'services.workflows.scenarios.2'}
        heading = {'place': 'services.workflows.supportItems.0.title'}
        shown = {'before_display': {'title': '題名', 'description': SAME}}
        allowed = {'説明文': item('description', '', '流れを伺って進めます。', **shown), '冒頭文': item('intro', SAME, added), '本文': item('body', SAME, SAME + added + added, **place),
                   '見出し': item('body', '聞き取り', '仕事の流れの聞き取り', **heading), 'FAQの補足': item('faq', '', added), 'FAQの2回目の補足': item('faq', added, added + SAME)}
        for name, record in allowed.items():
            with self.subTest(allowed=name):
                site_text.require_automatic(record)
        held = {'題名': item('title', '', '別の題名', **shown), '相談ボタン': item('cta', '', '相談する'), '書き換え': item('body', SAME, '流れを聞き取ります。', **place),
                '3つの文': item('body', SAME, SAME + added * 3, **place), '長い追記': item('body', SAME, SAME + 'あ' * 121, **place), '長い見出し': item('body', '聞き取り', 'あ' * 41, **heading),
                'FAQの元の補足を消す': item('faq', added, SAME), 'FAQの長い補足': item('faq', '', 'あ' * 121)}
        for word in ('費用', '無料', '契約', '解約', '実績', '100社', '３回', '三か月', '明石', '神戸', '全国', '電話', 'LINE', 'a@example.com', 'https://example.com/'):
            text = f'{SAME}{word}'
            held.update({f'{field}:{word}': item(field, before, before + text, **extra) for field, before, extra in (
                ('description', '', shown), ('intro', SAME, {}), ('body', SAME, place), ('faq', '', {}))})
            held[f'見出し:{word}'] = item('body', '聞き取り', f'{word}の聞き取り', **heading)
            # 元の文にある条件を消すことも、増やすことと同じように確かめる。
            held[f'減らす:{word}'] = item('description', f'{SAME}{word}', SAME)
        # 数値や保護する語の数が同じでも、条件の意味が逆になるか広がる変更は止める。
        for before, after in (('進め方の確認は最短で行います。', '進め方の確認は最長で行います。'), ('3名以上で始めます。', '3名以下で始めます。'), ('3名以上で始めます。', '3名未満で始めます。'),
                              ('希望する作業を確認します。', '希望する作業を必ず確認します。'), ('一部の作業を整えます。', 'すべての作業を整えます。'), ('担当者も確認します。', '担当者だけが確認します。'),
                              ('平日のみ対応します。', '平日も対応します。'), ('事前の準備が必要です。', '事前の準備は不要です。'), ('後から変更できます。', '後から変更できません。'),
                              ('後から変更できないことがあります。', '後から変更できることがあります。'), ('個人の相談は対象外です。', '個人の相談も対象です。')):
            held[f'{before}→{after}'] = item('description', before, after)
        # 数が同じでも、単位が違えば別の条件になる。
        for before, after in (('研修は2時間です。', '研修は2日間です。'), ('期間は3か月です。', '期間は3年です。'), ('期間は３ヶ月です。', '期間は3月です。'), ('確認は2 時間です。', '確認は2 日です。'),
                              ('1日3回確かめます。', '3日1回確かめます。'), ('三か月続けます。', '三年続けます。'), ('10人で使います。', '10社で使います。'), ('作業は2時間です。', '作業は2時間半です。'),
                              ('5件を調べます。', '5万件を調べます。'), ('三十分で終えます。', '三十日で終えます。')):
            held[f'{before}→{after}'] = item('description', before, after)
        held['同じ語の回数'] = item('description', '料金を示します。', '料金と料金の条件を示します。')
        for name, record in held.items():
            with self.subTest(held=name), self.assertRaises(site_text.OwnerReviewRequired):
                site_text.require_automatic(record)
        # 文を作る担当への指示に挙げた例は、どれも検査で止まる語と一致する。
        import improve
        for word in site_text.CONDITION_EXAMPLES:
            with self.subTest(word=word):
                self.assertTrue(re.fullmatch(site_text.CONDITION, word))
                for rule in (improve.BODY_RULE, improve.FAQ_RULE):
                    self.assertIn(word, rule)
                for before, after in ((SAME, f'{SAME}{word}'), (f'{SAME}{word}', SAME)):
                    with self.assertRaises(site_text.OwnerReviewRequired):
                        site_text.require_automatic(item('description', before, after))
        # 元の文にある条件をそのまま残す変更は止めない。文字の幅の違いは増減に数えない。
        site_text.require_automatic(item('description', '明石で３回の研修をします。', '3回の研修を明石で行います。'))
        for before, after in (('期間は3か月です。', '３ヶ月の期間で進めます。'), ('期間は3カ月です。', '3箇月の期間で進めます。'), ('三ヵ月続けます。', '続けるのは三か月です。'), ('２ 時間の研修です。', '研修は2時間です。'),
                              ('内容を確かめます。', '内容を十分に確かめます。'), ('内容を伝えます。', '一時的な変更も一度に伝えます。')):
            with self.subTest(allowed=after):
                site_text.require_automatic(item('description', before, after))
        site_text.require_automatic(item('intro', SAME, 'Onlineの場を使って進めます。'))
        for before, after in (('会議や期限前に通知し、完了したか分かる状態にします。', '期限の前に通知し、終わっていない作業が分かる状態にします。'), ('担当者が決まっていない場合は確認します。', '担当者が不明なら確認します。'),
                              ('日常の仕事で使えます。', '非常に細かい作業にも使えます。'), ('手間を減らします。', 'できるだけ手間を取り除き、AIだけでなく業務の手順も見直します。')):
            with self.subTest(allowed=after):
                site_text.require_automatic(item('description', before, after))
        with self.assertRaisesRegex(ValueError, '公開する変更がありません'):
            site_text.require_automatic({'before': {'intro': SAME}, 'after': {'intro': SAME}})


if __name__ == '__main__':
    unittest.main()
