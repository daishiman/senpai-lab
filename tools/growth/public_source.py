"""検索結果に表示された外部の公開ページを、防御を回避せず安全に読み取る。"""

import codecs
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException, HTTPSConnection, IncompleteRead
from ipaddress import ip_address
import re
import shutil
import socket
import subprocess
from threading import Event, Thread, Timer
import time
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlsplit
import zlib


# 利用者・サイトを特定する情報は送らない。
AGENT = 'public-source-check/1.0'
MAX_BYTES = 8 * 1024 * 1024
MAX_REDIRECTS = 5
MAX_MEMBERS = 64
READ_TIMEOUT = 15
TOTAL_SECONDS = 40
MIN_TEXT = 200
MAX_ADDRESSES = 3
REDIRECTS = {301, 302, 303, 307, 308}
BLOCKS = {'br', 'p', 'div', 'li', 'tr', 'dd', 'dt', 'section', 'article', 'header', 'footer',
          'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'title', 'th', 'td'}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
# 署名・認証・連絡先を含むURLは、公開ページの住所ではなく特定の人向けの鍵の可能性がある。
SECRET_NAME = re.compile(r'(?:^|[-_.])(?:token|sig|signature|secret|password|passwd|pwd|auth|authorization|credentials?|session|sessionid|sid|'
                         r'api[-_]?key|e?mail|phone|tel)$|^(?:apikey|accesstoken|authkey|authtoken|jwt)$', re.I)
SECRET_VALUE = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+|(?=[^\s]*\d)[A-Za-z0-9_+/=.-]{32,}')

ADDRESS = re.compile(r'(https?://)(?:[^\s/?#<>"「」（）、。]*@)?([^\s?#<>"「」（）、。]+)(?:[?#][^\s<>"「」（）、。\])]*)?', re.I)
CONTACT = re.compile(r'[A-Za-z0-9_.+%-]{1,64}(?:@|＠|%40)[\w-]{1,63}(?:\.[\w-]{1,63})+', re.I)
GAP = r'[-‐‑–—―−－ー()（）.． \u3000]{0,3}'
# 記事番号・小数・住所の途中からは読み始めない。電話と分かる見出しの直後なら、区切りの記号があっても読む。
PHONE_LABEL = '|'.join(rf'(?<={word})|(?<={word}[.:/=．：／＝])' for word in ('tel', 'fax', 'phone', 'mobile', 'ｔｅｌ', 'ｆａｘ', '電話', '携帯', '番号'))
PHONE = re.compile(rf'(?:(?<![0-9a-f/.,=_-])|{PHONE_LABEL})(?:[+＋]\d{{1,3}}{GAP}(?:[0０]{GAP})?\d{{1,4}}|[0０]\d{{1,4}}){GAP}\d{{1,4}}{GAP}\d{{3,4}}(?![0-9A-Za-z])', re.I)
MOBILE = re.compile(r'0[5789]0-?\d{4}-?\d{4}')
PATH = re.compile(r'(?:/[^\s/?#<>"「」（）、。\])]+)+')
# 再設定・招待などの直後にある値は、その人だけに渡された鍵として扱う。
KEY_STEP = re.compile(r'(?:^|[-_.])(?:reset|token|verify|verification|confirm|confirmation|activate|activation|invite|invitation|unsubscribe|'
                      r'magic|auth|session|password|passwd|signin|login|secret)(?:$|[-_.])', re.I)
# 単語・年・日付をつないだ、人が読める公開ページの名前。
READABLE = re.compile(r'(?:[A-Za-z]+|(?:19|20)\d\d(?:(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))?|\d{1,2})'
                      r'(?:[-_.](?:[A-Za-z]+|(?:19|20)\d\d(?:(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))?|\d{1,2}))*')
SECRET_PAIR = re.compile(r'([?&#;][\w.-]*=)[^\s&#;<>"「」（）、。\])]+')


def private_segment(segment, before=''):
    """住所の1区切りが、特定の人に渡された鍵や連絡先かを返す。記事番号のような小文字と数字だけの値は、公開ページと区別できないため含めない。"""
    value = unquote(segment)
    if CONTACT.search(value) or MOBILE.fullmatch(value):
        return True
    if KEY_STEP.search(before) and len(value) >= 8 and re.search(r'\d', value) and value.isascii() and not READABLE.fullmatch(value):
        return True
    return any(all(re.search(kind, run) for kind in ('[a-z]', '[A-Z]', r'\d')) for run in re.findall(r'[A-Za-z0-9]{25,}', value))


def private_path(path, first=1):
    """鍵や連絡先にあたる区切りの位置を返す。first より前にあるサイト名は、直後の値の意味を決める言葉として使わない。"""
    parts = path.split('/')
    return [index for index, part in enumerate(parts) if private_segment(part, parts[index - 1] if index > first else '')]


def without_keys(match):
    parts = match[0].split('/')
    # 「https://」の直後から始まる場合、最初の区切りはサイト名。
    for index in private_path(match[0], 2 if match.string[:match.start()][-1:] == '/' else 1):
        parts[index] = '［省略］'
    return '/'.join(parts)


def phone(match):
    # 金額や番号と取り違えないよう、電話番号の桁数のときだけ伏せる。
    return '［電話番号］' if 10 <= len(re.findall(r'\d', match[0])) <= (13 if match[0][0] in '+＋' else 11) else match[0]


def redact(text):
    """AIへ渡す文から、URLの認証情報・鍵・クエリと連絡先を除く。公開ページの住所と文章はそのまま残す。"""
    text = PATH.sub(without_keys, ADDRESS.sub(r'\1\2', text))
    text = PHONE.sub(phone, CONTACT.sub('［連絡先］', text))
    # 「example.com/?token=…」のように、先頭の https:// を省いた住所の値も残さない。
    return SECRET_PAIR.sub(r'\1［省略］', text)


def redacted(value):
    """記録の形を保ったまま、中の文字列すべてを伏せ字にする。"""
    if isinstance(value, dict):
        return {key: redacted(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return [redacted(entry) for entry in value]
    return redact(value) if isinstance(value, str) else value


class SourceUnavailable(ValueError):
    """再試行しても変わらない理由で、原文を確認できない。"""


class SourceRefused(SourceUnavailable):
    """相手のサイトへ要求する前に、こちらの判断で取得しない。"""


class SourceRetry(ValueError):
    """混雑・通信の失敗など、次の回で取得できる可能性がある。reached は相手のサイトから応答があったこと。"""

    def __init__(self, message, *, reached=False):
        super().__init__(message)
        self.reached = reached


def lookup(host, port, seconds):
    """名前解決には期限を指定できないため、別スレッドで行い、期限を過ぎたら待つのをやめる。"""
    found = []

    def resolve():
        try:
            found.append(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError) as error:
            found.append(error)

    worker = Thread(target=resolve, daemon=True)
    worker.start()
    worker.join(max(0, seconds))
    if not found or isinstance(found[0], Exception):
        raise SourceRetry('接続先の名前を確認できません') from (found[0] if found else None)
    return list(dict.fromkeys(row[4][0] for row in found[0]))


def public_connection(address, timeout=READ_TIMEOUT, source_address=None, deadline=None):
    """名前解決した全ての接続先が外部公開のIPのときだけ、確認したIPへ接続する。"""
    host, port = address
    deadline = deadline or time.monotonic() + TOTAL_SECONDS
    resolved = lookup(host, port, min(timeout, deadline - time.monotonic()))
    if not resolved or any(not ip_address(value).is_global for value in resolved):
        raise SourceRefused('外部公開の接続先ではありません')
    failure = None
    for value in resolved[:MAX_ADDRESSES]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SourceRetry('接続が時間内に終わりません')
        try:
            link = socket.create_connection((value, port), min(timeout, remaining), source_address)
            link.settimeout(timeout)
            return link
        except OSError as error:
            failure = error
    raise failure


def checked_url(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
        host = (parsed.hostname or '').encode('idna').decode('ascii')
    except ValueError as error:
        raise SourceRefused('URLの形式を確認できません') from error
    if (parsed.scheme not in ('http', 'https') or not host or parsed.username or parsed.password
            or port not in (None, 80 if parsed.scheme == 'http' else 443)):
        raise SourceRefused('確認対象にできないURLです')
    try:
        ip_address(parsed.hostname)
    except ValueError:
        pass
    else:
        raise SourceRefused('IPアドレスを直接指定したURLは確認対象にしません')
    # 空白などを含む名前は、接続の準備の段階で通信とは別の失敗になる。
    if not re.fullmatch(r'[A-Za-z0-9._-]+', host):
        raise SourceRefused('URLの形式を確認できません')
    if (any(SECRET_NAME.search(name) or SECRET_VALUE.fullmatch(value) for name, value in parse_qsl(parsed.query, keep_blank_values=True))
            or private_path(parsed.path)):
        raise SourceRefused('認証情報や連絡先を含む可能性があるURLのため取得しません')
    return parsed


def request(url):
    """1回だけ要求する。転送先は呼び出し側で改めて検査する。"""
    parsed = checked_url(url)
    kind, port = (HTTPSConnection, 443) if parsed.scheme == 'https' else (HTTPConnection, 80)
    connection = kind(parsed.hostname, port, timeout=READ_TIMEOUT)
    expired, opened, deadline = Event(), [], time.monotonic() + TOTAL_SECONDS

    def connect(*args):
        # 検査した接続先と実際の接続先を一致させる（検査後の名前解決の差し替えを防ぐ）。
        link = public_connection(*args, deadline)
        opened.append(link.dup())
        if expired.is_set():
            cut()
        return link

    def cut():
        # 相手が少しずつ送り続けると読み取りから戻らない。暗号化の準備中も含め、期限で接続そのものを切る。
        expired.set()
        for link in opened:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    connection._create_connection = connect
    target = quote(parsed.path or '/', safe="/%:@!$&'()*+,;=~-._") + ('?' + quote(parsed.query, safe="/?%:@!$&'()*+,;=~-._") if parsed.query else '')
    timer = Timer(TOTAL_SECONDS, cut)
    timer.daemon = True
    timer.start()
    try:
        connection.request('GET', target, headers={'User-Agent': AGENT, 'Accept-Encoding': 'identity',
                                                   'Accept': 'text/html,application/pdf,text/plain'})
        response = connection.getresponse()
        body = bytearray()
        while chunk := response.read(65536):
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise SourceUnavailable('原文が確認できる容量を超えています')
        if expired.is_set():
            raise SourceRetry('取得が時間内に終わりません')
        if response.length:
            raise SourceRetry('原文が途中で切れています', reached=True)
        return response.status, response.headers, bytes(body)
    except (OSError, HTTPException, UnicodeError) as error:
        raise SourceRetry('取得が時間内に終わりません' if expired.is_set() else f'通信を確認できません（{type(error).__name__}）',
                          reached=isinstance(error, IncompleteRead)) from error
    finally:
        timer.cancel()
        connection.close()
        for link in opened:
            link.close()


def decoded(headers, body):
    """圧縮しない応答を求めても圧縮して返すサイトがある。読めない形式を、内容がないものとして扱わない。"""
    encoding = (headers.get('Content-Encoding') or 'identity').strip().lower()
    if encoding == 'identity':
        return body
    if encoding not in ('gzip', 'x-gzip'):
        raise SourceUnavailable('原文の形式を確認できません')
    text = b''
    # 圧縮データは複数を続けて並べられる。最初の1つで止めると、後ろにある禁止規則や本文を見落とす。
    for _ in range(MAX_MEMBERS):
        unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            text += unpacker.decompress(body, MAX_BYTES + 1 - len(text))
        except zlib.error as error:
            raise SourceUnavailable('原文の形式を確認できません') from error
        if len(text) > MAX_BYTES or not unpacker.eof:
            raise SourceUnavailable('圧縮された原文を最後まで読み取れません')
        body = unpacker.unused_data.lstrip(b'\0')
        if not body:
            return text
    raise SourceUnavailable('圧縮された原文を最後まで読み取れません')


def follow(url, permitted=lambda target: True, *, send=request):
    for _ in range(MAX_REDIRECTS + 1):
        checked_url(url)
        if not permitted(url):
            raise SourceUnavailable('robots.txtで取得が認められていません')
        status, headers, body = send(url)
        if status not in REDIRECTS:
            return url, status, headers, decoded(headers, body) if status == 200 else body
        if not headers.get('Location'):
            raise SourceUnavailable('転送先を確認できません')
        try:
            url = urljoin(url, headers['Location'])
        except ValueError as error:
            raise SourceUnavailable('転送先の形式を確認できません') from error
    raise SourceUnavailable('転送の回数が上限を超えています')


def rule_matches(rule, path):
    """robots.txtの規則を先頭から照合する。* は任意の文字列、末尾の $ はそこで終わることを表す（RFC 9309）。"""
    anchored = rule.endswith('$')
    first, *rest = (unquote(part) for part in (rule[:-1] if anchored else rule).split('*'))
    if not path.startswith(first):
        return False
    at = len(first)
    if not rest:
        return not anchored or at == len(path)
    for part in rest[:-1] if anchored else rest:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return not anchored or (path.endswith(rest[-1]) and len(path) - len(rest[-1]) >= at)


def robots_rules(text):
    """自分の名前の規則を優先し、なければ全体向けの規則を (許可, 規則) で返す。"""
    groups, agents, opened = {}, [], False
    for line in text.splitlines():
        name, _, value = (part.strip() for part in line.partition('#')[0].partition(':'))
        name = name.lower()
        if name == 'user-agent':
            agents = [*agents, value.partition('/')[0].lower()] if opened else [value.partition('/')[0].lower()]
            opened = True
            groups.setdefault(agents[-1], [])
        elif name in ('allow', 'disallow'):
            opened = False
            for agent in set(agents) if value else ():
                groups[agent].append((name == 'allow', value))
    return groups.get(AGENT.partition('/')[0], groups.get('*', []))


def robots_allow(rules, path):
    """最も長く一致した規則に従う。同じ長さなら許可を優先する。"""
    matched = [(len(rule), allowed) for allowed, rule in rules if rule_matches(rule, path)]
    return max(matched)[1] if matched else True


def robots_checker(send=request):
    """サイトごとにrobots.txtを1回だけ確認する。無いサイトは許可、確認できないサイトは次回に回す。"""
    known = {}

    def permitted(url):
        parsed = checked_url(url)
        root = f'{parsed.scheme}://{parsed.netloc}'
        if root not in known:
            _, status, _, body = follow(root + '/robots.txt', send=send)
            if status == 429 or status >= 500:
                raise SourceRetry('robots.txtを確認できません', reached=True)
            known[root] = robots_rules(body.decode('utf-8-sig', 'replace')) if status == 200 else []
        return robots_allow(known[root], unquote((parsed.path or '/') + ('?' + parsed.query if parsed.query else '')))
    return permitted


SIMPLE_SELECTOR = re.compile(r'([a-z][a-z0-9]*)?((?:[.#][\w-]+)+)', re.I)
ZERO = re.compile(r'[+-]?(?:0+(?:\.0*)?|\.0+)(?:[a-z]+|%)?')
# 表示しない値かを返す。
CONCEALS = {'display': lambda value: value == 'none', 'visibility': lambda value: value in ('hidden', 'collapse'),
            'opacity': lambda value: value.startswith('-') or bool(ZERO.fullmatch(value)), 'font-size': lambda value: bool(ZERO.fullmatch(value))}
# 画面に入ったときに現れる演出は、最初だけ透明で、訪問者には見える。色だけの演出は透明のまま変わらない。
REVEALS = {'transform': lambda value: value != 'none', 'animation': lambda value: value != 'none', 'animation-name': lambda value: value != 'none',
           'transition': lambda value: bool(re.search(r'\b(?:opacity|all)\b', value) or re.match(r'[\d.]+m?s\b', value)),
           'transition-property': lambda value: bool(re.search(r'\b(?:opacity|all)\b', value)),
           'will-change': lambda value: bool(re.search(r'\b(?:opacity|transform)\b', value))}
KEYWORDS = {'display': re.compile(r'-?[a-z]+(?:-[a-z]+)*(?: [a-z-]+)?'), 'visibility': re.compile(r'visible|hidden|collapse|inherit|initial|unset|revert')}


def declarations(css):
    """表示に関わる指定だけを {性質: (優先指定か, 効果があるか)} で返す。同じ指定の中では、優先指定、次に後ろの指定が勝つ。"""
    found = {}
    for entry in css.lower().split(';'):
        name, _, value = (part.strip() for part in entry.partition(':'))
        effect = CONCEALS.get(name) or REVEALS.get(name)
        plain, important = re.subn(r'\s*!\s*important$', '', value)
        if effect and plain and (name not in KEYWORDS or KEYWORDS[name].fullmatch(plain)) and (important or not found.get(name, (0,))[0]):
            found[name] = bool(important), effect(plain)
    return found


def page_rules(css):
    """ページ内のCSSのうち、常に効く単純なクラス・IDの規則を、名前から引ける形で返す。画面幅などの条件つきの規則は使わない。"""
    rules, order, depth, start, selector = {}, 0, 0, 0, ''
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    for mark in re.finditer(r'[{}]', css):
        if mark[0] == '{':
            if not depth:
                selector = css[start:mark.start()].rpartition(';')[2]
            depth, start = depth + 1, mark.end()
            continue
        # 文字の大きさ0は、子の要素の隙間をなくす書き方にも使われるため、要素への直接の指定だけを見る。
        if depth == 1 and (found := {name: value for name, value in declarations(css[start:mark.start()]).items() if name != 'font-size'}):
            for name in selector.split(','):
                if match := SIMPLE_SELECTOR.fullmatch(name.strip()):
                    needed, order = frozenset(re.findall(r'[.#][\w-]+', match[2])), order + 1
                    strength = sum(part[0] == '#' for part in needed), sum(part[0] == '.' for part in needed), bool(match[1]), order
                    rules.setdefault(min(needed), []).append(((match[1] or '').lower(), needed, strength, found))
        depth, start = max(0, depth - 1), mark.end()
    return rules


def unseen(tag, names, style, rules):
    """ブラウザーと同じ優先順位（優先指定、要素への直接の指定、規則の詳しさ、後ろの規則）で、表示しない要素かを決める。"""
    sources = [((1,), declarations(style))] + [((0, *strength), found) for name in names for wanted, needed, strength, found in rules.get(name, ())
                                              if wanted in ('', tag) and needed <= names]
    final = {}
    for strength, found in sources:
        for name, (important, effect) in found.items():
            final[name] = max(final.get(name, ((False,), False)), ((important, *strength), effect))
    active = {name for name, (_, effect) in final.items() if effect}
    return bool(active & {'display', 'visibility', 'font-size'} or 'opacity' in active and not active & set(REVEALS))


class PageStyles(HTMLParser):
    """画面の表示に常に効く <style> だけを集める。印刷用・画面幅などの条件つきと、JavaScriptが動かないときだけの指定は使わない。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.inactive, self.reading = [], 0, False

    def handle_starttag(self, tag, attrs):
        self.inactive += tag in ('noscript', 'template')
        media = (dict(attrs).get('media') or 'all').lower().split(',')
        self.reading = tag == 'style' and not self.inactive and any(name.strip() in ('', 'all', 'screen') for name in media)

    def handle_endtag(self, tag):
        self.inactive = max(0, self.inactive - (tag in ('noscript', 'template')))
        self.reading = False

    def handle_data(self, data):
        if self.reading:
            self.parts.append(data)


ROWS = {'tr', 'tbody', 'thead', 'tfoot'}
AROUND = (BLOCKS - {'br', 'title'}) | {'address', 'aside', 'blockquote', 'body', 'details', 'dl', 'fieldset', 'figcaption', 'figure', 'form',
                                       'hr', 'main', 'menu', 'nav', 'ol', 'pre', 'table', 'ul'}
# 終了タグを省ける要素。順に、直後に始まると閉じる要素、終わると一緒に閉じる外側の要素、中に入れ子で現れる囲み。
OPTIONAL = {'p': (AROUND, AROUND, set()), 'li': ({'li'}, set(), {'ul', 'ol', 'menu'}),
            **dict.fromkeys(('dt', 'dd'), ({'dt', 'dd'}, set(), {'dl'})),
            **dict.fromkeys(('td', 'th'), ({'td', 'th'} | ROWS, ROWS, {'table'})), 'tr': (ROWS, ROWS - {'tr'}, {'table'}),
            **dict.fromkeys(('tbody', 'thead', 'tfoot'), (ROWS - {'tr'}, set(), {'table'})),
            'option': ({'option', 'optgroup'}, {'optgroup'}, {'select', 'datalist'})}


class PageText(HTMLParser):
    """画面に表示される文だけを取り出す。隠された文は訪問者に見えず、根拠にも指示にも使わない。

    外部のCSSとJavaScriptによる非表示までは判定できない。そのため、渡す側では本文をデータとしてだけ扱うよう指示する。
    """
    HIDDEN = {'script', 'style', 'noscript', 'svg', 'template'}

    def __init__(self, rules=None):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden, self.depth, self.rules = [], None, 0, rules or {}

    def concealed(self, tag, values):
        names = {'.' + name for name in (values.get('class') or '').split()} | {'#' + (values.get('id') or '')}
        return tag in self.HIDDEN or 'hidden' in values or unseen(tag, names, values.get('style') or '', self.rules)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if self.hidden:
            starts, _, nests = OPTIONAL.get(self.hidden, (set(), set(), {self.hidden}))
            self.depth += tag in nests
            if self.depth > 1 or tag not in starts:
                return
            self.hidden = None
        if tag not in VOID and self.concealed(tag, values):
            self.hidden, self.depth = tag, 1
        if tag in BLOCKS:
            self.parts.append('\n')

    def handle_startendtag(self, tag, attrs):
        # HTMLでは <div hidden /> は閉じたことにならない。図形の中だけは閉じる。
        self.handle_starttag(tag, attrs)
        if tag == 'svg':
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            _, ends, nests = OPTIONAL.get(self.hidden, (set(), set(), {self.hidden}))
            self.depth -= tag in nests
            if not self.depth or self.depth == 1 and tag in ends | {self.hidden} - nests:
                self.hidden = None
        if tag in BLOCKS:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def tidy(text):
    return '\n'.join(line for line in (re.sub(r'\s+', ' ', row).strip() for row in text.splitlines()) if line)


def decoded_text(body, charset=None):
    if not charset:
        found = re.search(rb'charset=["\']?([\w-]+)', body[:4096])
        charset = found[1].decode('ascii') if found else 'utf-8'
    try:
        codecs.lookup(charset)
        return body.decode(charset, 'replace')
    except (LookupError, ValueError):
        return body.decode('utf-8', 'replace')


def html_text(body, charset=None):
    text = decoded_text(body, charset)
    try:
        styles = PageStyles()
        styles.feed(text)
        page = PageText(page_rules('\n'.join(styles.parts)))
        page.feed(text)
        page.close()
    except AssertionError as error:
        raise SourceUnavailable('ページの構造を読み取れません') from error
    return tidy(''.join(page.parts))


def pdf_text(body):
    program = shutil.which('pdftotext') or shutil.which('pdftotext', path='/opt/homebrew/bin:/usr/local/bin')
    if not program:
        raise SourceUnavailable('PDFの本文を取り出す道具がありません')
    try:
        result = subprocess.run([program, '-layout', '-', '-'], input=body, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SourceUnavailable('PDFの本文を取り出せません') from error
    if result.returncode:
        raise SourceUnavailable('PDFの本文を取り出せません')
    return tidy(result.stdout.decode('utf-8', 'replace'))


HTML_TYPES = ('text/html', 'application/xhtml+xml')


def fetch_body(url, permitted=None, *, send=request):
    """公開ページの (最終URL, 形式, 文字コード, 中身) を返す。防御で止められた場合は回避せず、理由を付けて終える。"""
    final, status, headers, body = follow(url, permitted or robots_checker(send), send=send)
    if status == 429 or status >= 500:
        raise SourceRetry(f'HTTP {status}', reached=True)
    if status != 200:
        raise SourceUnavailable(f'HTTP {status} のため原文を確認できません')
    return final, headers.get_content_type(), headers.get_content_charset(), body


def body_text(kind, charset, body):
    if kind == 'application/pdf':
        return pdf_text(body)
    if kind in HTML_TYPES:
        return html_text(body, charset)
    if kind == 'text/plain':
        return tidy(body.decode('utf-8', 'replace'))
    raise SourceUnavailable('本文を確認できる形式ではありません')


def fetch_text(url, permitted=None, *, send=request):
    final, kind, charset, body = fetch_body(url, permitted, send=send)
    text = body_text(kind, charset, body)
    if len(text) < MIN_TEXT:
        raise SourceUnavailable('ページから本文を取り出せません')
    return {'url': final, 'text': text}
