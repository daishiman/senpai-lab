import argparse
import base64
import contextlib
import io
import json
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import zipfile

import price_sync as sync

SHEET = 'a' * 44
MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
SITE = '''{
  "operationSupport": { "amount": 30000, "standardMonths": 3 },
  "services": [
    { "slug": "ai-adoption", "prices": [{ "amount": 20000, "minimumMonths": 3 }], "tags": ["a", "b"] },
    { "slug": "workflows", "prices": [{ "amount": 10000, "minimumMonths": 3 }] },
    { "slug": "training", "prices": [{ "amount": 40000 }] }
  ]
}
'''
VALUES = {'workflows': {'amount': 10000, 'months': 3}, 'ai-adoption': {'amount': 20000, 'months': 3},
          'operation': {'amount': 30000, 'months': 3}, 'training': {'amount': 40000, 'months': 1}}


def workbook(amounts=(10000, 20000, 30000, 40000), months=(3, 3, 3, 1), note='メモ', extra='', term='最低月数（運用は更新単位）'):
    """共有文字列・直接の文字・計算済みの式を混ぜた、小さな単価表。"""
    heads = ('開発（本命）', '導入支援・業務改善', '運用・保守（1か月ごとの更新）', '研修・使い方相談')

    def text(ref, value):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    def numbers(row, values):
        return ''.join(f'<c r="{column}{row}"><f>1+1</f><v>{value}</v></c>' if isinstance(value, (int, float)) else text(f'{column}{row}', value)
                       for column, value in zip('BCDE', values))

    def titles(row):
        return ''.join(text(f'{column}{row}', value) for column, value in zip('BCDE', heads))

    first = (f'<row r="4"><c r="A4" t="s"><v>0</v></c>{titles(4)}</row><row r="5">{text("A5", "公開料金（月）")}{numbers(5, amounts)}</row>'
             f'<row r="6">{text("A6", note)}<c r="B6"/></row>{extra}')
    second = f'<row r="5">{text("A5", "項目")}{titles(5)}</row><row r="10">{text("A10", term)}{numbers(10, months)}</row>'
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('xl/sharedStrings.xml', f'<sst {MAIN}><si><r><t>プ</t></r><r><t>ラン</t></r></si></sst>')
        archive.writestr('xl/workbook.xml', f'<workbook {MAIN} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                         '<sheet name="料金一覧" r:id="r1"/><sheet name="単価と標準工数" r:id="r2"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/>'
                         '<Relationship Id="r2" Target="/xl/worksheets/sheet2.xml"/></Relationships>')
        for name, rows in (('sheet1', first), ('sheet2', second)):
            archive.writestr(f'xl/worksheets/{name}.xml', f'<worksheet {MAIN}><sheetData>{rows}</sheetData></worksheet>')
    return output.getvalue()


class ReadTests(TestCase):
    def test_reads_cached_values_by_heading(self):
        for term in ('最低月数（運用は更新単位）', '最低契約（か月）'):
            self.assertEqual(sync.sheet_prices(sync.read_book(workbook(term=term))), VALUES)

    def test_unreadable_or_ambiguous_sheet_stops(self):
        row = '<row r="9"><c r="A9" t="inlineStr"><is><t>公開料金（別）</t></is></c></row>'
        for data in (workbook(amounts=('#REF!', 20000, 30000, 40000)), workbook(amounts=(0, 20000, 30000, 40000)),
                     workbook(amounts=(10000.5, 20000, 30000, 40000)), workbook(months=(99, 3, 3, 1)), workbook(extra=row)):
            with self.assertRaises(sync.PriceError):
                sync.sheet_prices(sync.read_book(data))
        with self.assertRaises(sync.PriceError):
            sync.read_book(b'<html>login</html>')
        with patch.object(sync, 'MAX_BYTES', 10), self.assertRaises(sync.PriceError):
            sync.read_book(workbook())

    def test_missing_sheet_heading_or_column_stops(self):
        for change in (lambda book: book.pop('料金一覧'), lambda book: book['料金一覧'].pop((4, 'A')), lambda book: book['料金一覧'].pop((4, 'C'))):
            book = sync.read_book(workbook())
            change(book)
            with self.assertRaises(sync.PriceError):
                sync.sheet_prices(book)


class CompareTests(TestCase):
    def test_which_side_changed(self):
        def state(sheet, site, before):
            rows = sync.compare({**VALUES, 'operation': {'amount': sheet, 'months': 3}}, {'operation': {'amount': site}},
                                before and {'operation': {'amount': before}})
            return rows[0]['state']
        self.assertEqual([state(1, 1, None), state(2, 1, None), state(2, 1, 1), state(1, 2, 1), state(3, 2, 1)],
                         ['same', 'sheet', 'sheet', 'site', 'both'])

    def test_write_changes_only_the_target(self):
        text = sync.write_prices(SITE, {('operation', 'amount'): 88000, ('ai-adoption', 'months'): 6})
        self.assertEqual(text, SITE.replace('30000', '88000').replace('"amount": 20000, "minimumMonths": 3', '"amount": 20000, "minimumMonths": 6'))
        with patch.object(sync.re, 'finditer', return_value=[]), self.assertRaises(sync.PriceError):
            sync.write_prices(SITE, {('operation', 'amount'): 88000})

    def test_several_prices_need_a_person(self):
        site = json.loads(SITE)
        site['services'][1]['prices'] *= 2
        with self.assertRaises(sync.PriceError):
            sync.site_prices(site)


class ExecuteTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.private = Path(folder.name) / 'repo', Path(folder.name) / 'private'
        self.path = self.root / sync.SITE
        self.path.parent.mkdir(parents=True)
        self.path.write_text(SITE)

    def run_action(self, action, data=None, **options):
        args = argparse.Namespace(**{'action': action, 'url': None, 'xlsx': None, 'prefer_sheet': False, **options})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = sync.execute(args, self.root, self.private, fetch=lambda sheet_id: data, clock=lambda: '2026-12-25T12:00:00+09:00')
        return code, output.getvalue()

    def connect(self):
        return self.run_action('connect', url=f'https://docs.google.com/spreadsheets/d/{SHEET}/edit')

    def test_sheet_change_reaches_the_site_and_old_text_is_listed(self):
        self.assertIn('未照合', sync.status_line(self.root, self.private))
        code, output = self.connect()
        self.assertEqual(code, 0)
        self.assertNotIn(SHEET, output)
        self.assertEqual(stat.S_IMODE((self.private / 'pricing.json').stat().st_mode), 0o600)
        self.assertEqual(self.run_action('check', workbook())[0], 0)

        changed = workbook(amounts=(10000, 20000, 88000, 40000), note='月30,000円の案')
        code, output = self.run_action('check', changed)
        self.assertEqual(code, 1)
        self.assertIn('運用支援の金額 シート 88,000円／HP 30,000円', output)
        self.assertEqual(self.path.read_text(), SITE)
        self.assertIn('違いあり（運用支援の金額）', sync.status_line(self.root, self.private))

        (self.root / 'knowledge/aio').mkdir(parents=True)
        (self.root / 'knowledge/aio/a.md').write_text('月30,000円の案から変更\n月30,000円\n月130,000円\n')
        code, output = self.run_action('apply', changed)
        self.assertEqual(code, 1)
        self.assertEqual(self.path.read_text(), SITE.replace('30000', '88000'))
        self.assertIn('反映　運用支援の金額 30,000円 → 88,000円', output)
        self.assertIn('単価表「料金一覧」A6', output)
        self.assertIn('knowledge/aio/a.md:2', output)
        self.assertEqual(output.count('要確認'), 2)

        (self.root / 'knowledge/aio/a.md').unlink()
        self.assertEqual(self.run_action('check', workbook(amounts=(10000, 20000, 88000, 40000)))[0], 0)
        self.assertIn('一致', sync.status_line(self.root, self.private))

    def test_first_apply_also_remembers_the_replaced_amount(self):
        self.connect()
        code, output = self.run_action('apply', workbook(amounts=(10000, 20000, 88000, 40000), note='月30,000円'))
        self.assertEqual(code, 1)
        self.assertIn('以前の金額が残っています', output)

    def test_site_change_is_not_overwritten_without_a_decision(self):
        self.connect()
        self.run_action('check', workbook())
        edited = SITE.replace('30000', '50000')
        self.path.write_text(edited)
        code, output = self.run_action('apply', workbook())
        self.assertEqual(code, 1)
        self.assertIn('HPは変えていません', output)
        self.assertEqual(self.path.read_text(), edited)
        self.assertEqual(self.run_action('apply', workbook(), prefer_sheet=True)[0], 0)
        self.assertEqual(self.path.read_text(), SITE)

    def test_saved_file_and_failures(self):
        self.assertEqual(self.run_action('check')[0], 2)
        self.assertEqual(self.run_action('connect', url='https://example.com/')[0], 2)
        saved = self.root / 'prices.xlsx'
        saved.write_bytes(workbook())
        self.assertEqual(self.run_action('check', xlsx=saved)[0], 0)
        for broken in ('[]', '{'):
            (self.private / 'pricing.json').write_text(broken)
            self.assertEqual(self.run_action('check')[0], 2)
            self.assertIn('確認できません', sync.status_line(self.root, self.private))


class PullTests(TestCase):
    TAB = {'browserPageId': 'p1', 'url': f'https://docs.google.com/spreadsheets/d/{SHEET}/edit#gid=0'}

    def runner(self, answers):
        answers = iter(answers)

        def run(command, **options):
            self.calls.append(command)
            result = next(answers)
            return subprocess.CompletedProcess(command, 0, json.dumps({'ok': result is not None, 'result': result}), '')
        self.calls = []
        return run

    def test_reads_an_open_or_newly_opened_tab(self):
        body = {'result': '200|' + base64.b64encode(b'data').decode()}
        self.assertEqual(sync.pull(SHEET, self.runner([{'tabs': [self.TAB]}, body])), b'data')
        self.assertIn('p1', self.calls[-1])
        self.assertEqual(sync.pull(SHEET, self.runner([{'tabs': []}, {}, {'tabs': [self.TAB]}, body]), sleep=lambda seconds: None), b'data')

    def test_login_or_app_problem_is_explained(self):
        for answers in ([{'tabs': []}, {}, {'tabs': []}], [{'tabs': [self.TAB]}, {'result': '401|'}], [None]):
            with self.assertRaises(sync.PriceError):
                sync.pull(SHEET, self.runner(answers), sleep=lambda seconds: None)

        def missing(*args, **options):
            raise OSError('orca')
        with self.assertRaises(sync.PriceError):
            sync.pull(SHEET, missing)
