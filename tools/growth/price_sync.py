"""社内の単価表（Googleスプレッドシート）とHPの料金を照合し、シートで決めた金額をHPの原稿へ反映する。

単価表が大元で、HPの料金の正本は site/src/data/site.json。前回そろった値を残し、どちらが後から変わったかを見分ける。
読むのは公開する金額と契約期間だけ。シートのURL・時給・工数などの内訳は、画面にもGitにも出さない。
"""
import base64
from datetime import datetime
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
from xml.etree import ElementTree
import zipfile

SITE = 'site/src/data/site.json'
# 単価表の列の見出し（先頭一致）と、HPの料金の対応。
PLANS = {'workflows': '開発', 'ai-adoption': '導入支援', 'operation': '運用・保守', 'training': '研修'}
LABELS = {'workflows': 'AI業務自動化支援', 'ai-adoption': 'AI導入・業務改善支援', 'operation': '運用支援', 'training': '研修'}
FIELDS = {'amount': '金額', 'months': '期間'}
RANGES = {'amount': range(1_000, 10_000_000), 'months': range(1, 37)}
# 以前の金額が残っていないかを探す場所。経緯として残した行は対象から外す。
TEXT_ROOTS = ('site/src', 'knowledge/aio', 'docs')
PAST = ('旧設定', '案から変更')
TEXT_SUFFIXES = {'.astro', '.json', '.md', '.ts'}
MAX_BYTES = 30_000_000
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
SHEET_ID = re.compile(r'[A-Za-z0-9_-]{30,80}')


class PriceError(ValueError):
    """照合を続けられない理由。利用者にそのまま見せる文を入れる。"""


# --- 単価表を読む ---------------------------------------------------------

def read_book(data):
    """xlsxを {シート名: {(行, 列の文字): 値}} にする。式のセルは計算済みの値を読む。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_BYTES:
                raise PriceError('単価表のファイルが大きすぎます。')
            names = set(archive.namelist())

            def xml(name):
                return ElementTree.fromstring(archive.read(name))

            shared = []
            if 'xl/sharedStrings.xml' in names:
                shared = [''.join(node.text or '' for node in item.iterfind('.//m:t', NS)) for item in xml('xl/sharedStrings.xml')]
            targets = {item.get('Id'): item.get('Target') for item in xml('xl/_rels/workbook.xml.rels')}
            book = {}
            for sheet in xml('xl/workbook.xml').iterfind('m:sheets/m:sheet', NS):
                target = targets[sheet.get(REL)].lstrip('/')
                path = target if target.startswith('xl/') else 'xl/' + target
                book[sheet.get('name')] = dict(_cells(xml(path), shared))
            return book
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, IndexError) as error:
        raise PriceError('単価表をExcel形式として読めません。') from error


def _cells(sheet, shared):
    for cell in sheet.iterfind('m:sheetData/m:row/m:c', NS):
        column, row = re.fullmatch(r'([A-Z]+)(\d+)', cell.get('r')).groups()
        kind = cell.get('t', 'n')
        if kind == 'inlineStr':
            value = ''.join(node.text or '' for node in cell.iterfind('.//m:t', NS))
        else:
            value = cell.findtext('m:v', None, NS)
            if value is not None and kind == 's':
                value = shared[int(value)]
            elif value is not None and kind == 'n':
                value = float(value)
        if value not in (None, ''):
            yield (int(row), column), value


def _row(cells, label):
    """A列が label で始まる行を、一つだけ見つける。"""
    rows = [row for (row, column), value in cells.items() if column == 'A' and isinstance(value, str) and value.startswith(label)]
    if len(rows) != 1:
        raise PriceError(f'単価表の「{label}」の行を一つに決められません（{len(rows)}行）。見出しを確かめてください。')
    return rows[0]


def _table(book, sheet, header, label):
    if sheet not in book:
        raise PriceError(f'単価表に「{sheet}」のシートがありません。')
    cells = book[sheet]
    heads = min((row for (row, column), value in cells.items() if column == 'A' and value == header), default=None)
    if heads is None:
        raise PriceError(f'「{sheet}」に「{header}」の見出しがありません。')
    row, result = _row(cells, label), {}
    for plan, prefix in PLANS.items():
        columns = [column for (line, column), value in cells.items() if line == heads and column != 'A' and str(value).startswith(prefix)]
        if len(columns) != 1:
            raise PriceError(f'「{sheet}」の「{prefix}」の列を一つに決められません。')
        result[plan] = cells.get((row, columns[0]))
    return result


def _whole(value, field, where):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value != int(value) or int(value) not in RANGES[field]:
        raise PriceError(f'{where}の{FIELDS[field]}を確かめてください。使える数字になっていません。')
    return int(value)


def sheet_prices(book):
    """シートの公開料金と契約期間。"""
    amounts = _table(book, '料金一覧', 'プラン', '公開料金（')
    months = _table(book, '単価と標準工数', '項目', '最低')  # 「最低契約」「最低月数」のどちらの見出しでも読む
    return {plan: {'amount': _whole(amounts[plan], 'amount', f'単価表の{LABELS[plan]}'),
                   'months': _whole(months[plan], 'months', f'単価表の{LABELS[plan]}')} for plan in PLANS}


# --- HPの料金を読み書きする ------------------------------------------------

def _holders(site):
    """HPの料金を持つ場所と、期間の項目名。料金が一つに決まらないサービスは人が確かめる。"""
    services = {item['slug']: item for item in site['services']}
    result = {'operation': (site['operationSupport'], 'standardMonths')} if 'operationSupport' in site else {}
    for slug in PLANS:
        if slug == 'operation':
            continue
        prices = services.get(slug, {}).get('prices') or []
        if len(prices) != 1:
            raise PriceError(f'HPの{LABELS[slug]}の料金が{len(prices)}件あります。どれを単価表とそろえるか決めてください。')
        result[slug] = (prices[0], 'minimumMonths')
    return result


def site_prices(site):
    """HPの料金と期間。期間を載せていないサービスは、金額だけを照合する。"""
    result = {}
    for plan, (holder, months) in _holders(site).items():
        result[plan] = {'amount': holder['amount'], **({'months': holder[months]} if months in holder else {})}
    return result


def write_prices(text, changes):
    """site.json の数字だけを差し替える。改行や並びは変えず、狙った値以外が変わっていないことを読み直して確かめる。"""
    for (plan, field), value in changes.items():
        expected = json.loads(text)
        holder, months = _holders(expected)[plan]
        key = 'amount' if field == 'amount' else months
        holder[key] = value
        for match in re.finditer(rf'"{key}":\s*(\d+)', text):
            candidate = text[:match.start(1)] + str(value) + text[match.end(1):]
            if json.loads(candidate) == expected:
                text = candidate
                break
        else:
            raise PriceError(f'HPの{LABELS[plan]}の{FIELDS[field]}を書き換えられませんでした。')
    return text


# --- 照合 -----------------------------------------------------------------

def compare(sheet, site, synced):
    """値ごとに、一致か、どちらが後から変わったかを返す。"""
    rows = []
    for plan in (plan for plan in PLANS if plan in site):
        for field, current in site[plan].items():
            wanted, before = sheet[plan][field], ((synced or {}).get(plan) or {}).get(field)
            if wanted == current:
                state = 'same'
            elif before is None or current == before:
                state = 'sheet'
            elif wanted == before:
                state = 'site'
            else:
                state = 'both'
            rows.append({'plan': plan, 'field': field, 'sheet': wanted, 'site': current, 'state': state})
    return rows


def retired_amounts(history, current):
    """以前は使い、今はどのプランでも使っていない金額。"""
    past = {value['amount'] for entry in history for value in entry['values'].values()}
    return sorted(past - {value['amount'] for value in current.values()})


def leftovers(root, book, amounts):
    """以前の金額が残っている文の場所。経緯として日付や注記つきで残した行は数えない。"""
    if not amounts:
        return []
    pattern = re.compile('|'.join(rf'(?<![\d,])(?:{amount:,}|{amount})(?![\d,])' for amount in amounts))
    found = []
    for name, cells in book.items():
        dated = {row for (row, column), value in cells.items() if column == 'A' and re.match(r'\d{4}-\d{2}-\d{2}|\d{5}(?:\.0)?$', str(value))}
        found += [f'単価表「{name}」{column}{row}' for (row, column), value in cells.items()
                  if isinstance(value, str) and row not in dated and pattern.search(value)]
    for folder in TEXT_ROOTS:
        for path in sorted((root / folder).rglob('*')):
            if path.suffix in TEXT_SUFFIXES and path.is_file():
                found += [f'{path.relative_to(root)}:{number}' for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1)
                          if pattern.search(line) and not any(word in line for word in PAST)]
    return found


def show(field, value):
    return f'{value:,}円' if field == 'amount' else f'{value}か月'


NEXT = {
    'sheet': 'シートに合わせてHPを直します（prices apply）',
    'site': 'HPだけが変わっています。本人に確かめ、シートを同じ値へ直します',
    'both': 'シートとHPの両方が変わっています。どちらを正しいとするか本人が決めます',
}


def render(rows, remains):
    lines = []
    for row in rows:
        name = f'{LABELS[row["plan"]]}の{FIELDS[row["field"]]}'
        lines.append(f'一致　{name} {show(row["field"], row["sheet"])}' if row['state'] == 'same' else
                     f'違い　{name} シート {show(row["field"], row["sheet"])}／HP {show(row["field"], row["site"])} → {NEXT[row["state"]]}')
    lines += [f'要確認　以前の金額が残っています：{place}' for place in remains]
    return '\n'.join(lines)


# --- 記録（~/.senpai-lab/pricing.json。リポジトリの外に置く） ----------------

def load_state(private):
    path = private / 'pricing.json'
    if not path.exists():
        return {}
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise PriceError('単価表の照合の記録を読めません。') from error
    if not isinstance(state, dict):
        raise PriceError('単価表の照合の記録を読めません。')
    return state


def save_state(private, state):
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = private / 'pricing.json'
    temporary = path.with_suffix('.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w') as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
    temporary.replace(path)


def remember(state, rows, sheet, now):
    """見た値を残す。すべてそろったときだけ「前回そろった値」を進める。"""
    state = {**state, 'seen': {'at': now, 'values': sheet}}
    if all(row['state'] == 'same' for row in rows):
        history = state.get('history') or []
        if not history or history[-1]['values'] != sheet:
            history = [*history, {'at': now, 'values': sheet}][-30:]
        state.update(synced={'at': now, 'values': sheet}, history=history)
    return state


def status_line(root, private):
    """最後に見た単価表と、今のHPの原稿を比べた1行。シートは読みに行かない。"""
    try:
        seen = load_state(private).get('seen')
        if not seen:
            return '単価表とHPの料金 未照合'
        rows = compare(seen['values'], site_prices(json.loads((root / SITE).read_text())), None)
        wrong = [f'{LABELS[row["plan"]]}の{FIELDS[row["field"]]}' for row in rows if row['state'] != 'same']
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f'単価表とHPの料金 確認できません: {error}'
    return f'単価表とHPの料金 {"違いあり（" + "、".join(wrong) + "）" if wrong else "一致"}・シートの確認 {seen["at"][:16].replace("T", " ")}'


# --- ログイン済みのOrcaの画面から単価表を受け取る ----------------------------

def _orca(run, *arguments):
    command = [os.environ.get('ORCA_CLI_COMMAND') or 'orca', *arguments, '--json']
    try:
        done = run(command, capture_output=True, text=True, timeout=90, check=False)
        answer = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise PriceError('Orcaを操作できません。Orcaを開くか、Excel形式で保存した単価表を --xlsx で指定してください。') from error
    if not answer.get('ok'):
        raise PriceError('Orcaの画面を操作できません。単価表のタブを開いてから、もう一度実行してください。')
    return answer['result']


def pull(sheet_id, run=subprocess.run, sleep=time.sleep):
    """単価表をExcel形式で受け取る。見るだけで、シートには書き込まない。"""
    base = f'https://docs.google.com/spreadsheets/d/{sheet_id}/'

    def page():
        return next((tab['browserPageId'] for tab in _orca(run, 'tab', 'list', '--worktree', 'all')['tabs'] if tab['url'].startswith(base)), None)

    target = page()
    if not target:
        _orca(run, 'tab', 'create', '--url', base + 'edit')
        sleep(8)
        target = page()
    if not target:
        raise PriceError('単価表のタブを開けません。Orcaで開き、ログインしているか確かめてください。')
    script = ("(async()=>{const r=await fetch('/spreadsheets/d/" + sheet_id + "/export?format=xlsx');"
              "const b=new Uint8Array(await r.arrayBuffer());let s='';"
              "for(let i=0;i<b.length;i+=8192)s+=String.fromCharCode(...b.subarray(i,i+8192));return r.status+'|'+btoa(s)})()")
    status, _, body = str(_orca(run, 'eval', '--page', target, '--expression', script).get('result', '')).partition('|')
    if status != '200':
        raise PriceError('単価表を受け取れません。Orcaの画面で、単価表を開けるアカウントにログインしているか確かめてください。')
    return base64.b64decode(body)


# --- run.py prices から呼ぶ入口 ---------------------------------------------

def execute(args, root, private, fetch=pull, clock=lambda: datetime.now().astimezone().isoformat(timespec='seconds')):
    try:
        state = load_state(private)
        if args.action == 'connect':
            found = re.search(r'/spreadsheets/d/([^/?#]+)', args.url or '')
            if not found or not SHEET_ID.fullmatch(found[1]):
                raise PriceError('単価表のURLを --url で指定してください。')
            save_state(private, {**state, 'sheet_id': found[1]})
            print('単価表を登録しました。URLはリポジトリの外にだけ保存しています。')
            return 0
        if args.xlsx:
            data = args.xlsx.read_bytes()
        elif SHEET_ID.fullmatch(str(state.get('sheet_id', ''))):
            data = fetch(state['sheet_id'])
        else:
            raise PriceError('単価表が未登録です。先に prices connect --url <単価表のURL> を実行してください。')
        book = read_book(data)
        sheet, path = sheet_prices(book), root / SITE
        text = path.read_text()
        synced = (state.get('synced') or {}).get('values')
        rows = compare(sheet, site_prices(json.loads(text)), synced)
        if args.action == 'apply':
            wrong = [row for row in rows if row['state'] != 'same']
            blocked = [row for row in wrong if row['state'] != 'sheet'] if not args.prefer_sheet else []
            if blocked:
                print(render(blocked, []))
                print('HPは変えていません。本人が決めてから、もう一度実行してください。')
                return 1
            if wrong:
                path.write_text(write_prices(text, {(row['plan'], row['field']): row['sheet'] for row in wrong}))
                for row in wrong:
                    print(f'反映　{LABELS[row["plan"]]}の{FIELDS[row["field"]]} {show(row["field"], row["site"])} → {show(row["field"], row["sheet"])}')
                # 直す前の値も履歴に残し、文の中に残った以前の金額を探せるようにする。
                before = {plan: {**sheet[plan], **values} for plan, values in site_prices(json.loads(text)).items()}
                state['history'] = [*(state.get('history') or []), {'at': clock(), 'values': before}]
            rows = compare(sheet, site_prices(json.loads(path.read_text())), synced)
        state = remember(state, rows, sheet, clock())
        save_state(private, state)
        remains = leftovers(root, book, retired_amounts(state.get('history') or [], sheet))
        print(render(rows, remains))
        return int(bool(remains) or any(row['state'] != 'same' for row in rows))
    except (PriceError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f'照合できません：{error}')
        return 2
