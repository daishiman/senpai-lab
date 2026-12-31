"""自動の改善で変えてよい公開文と、その変え方を決める。

site.json の本文は、場所を services.<サービス>.<項目> で示す。一覧にない項目（題名・大見出し・料金・契約条件・地域・連絡先・実績）と、
新しい項目の追加は扱わない。扱うのは各サービスのページだけに載る文で、複数のページに載る文（guideDescription・concern）は手動の改修に回す。
"""
from collections import Counter
from hyogo_areas import CITIES
import json
import re
import unicodedata

FILE = 'site/src/data/site.json'
_PAIR = r'(?:title|description)'
_EXAMPLE = rf'(?:{_PAIR}|steps\.\d+\.(?:title|description|text))'
PLACE = re.compile(r'services\.(?P<slug>workflows|ai-adoption|training)\.(?:description|scenarios\.\d+'
                   rf'|(?:supportItems|approach)\.\d+\.{_PAIR}|example\.{_EXAMPLE}|(?:examples|additionalExamples)\.\d+\.{_EXAMPLE})')
# 料金は料金の欄だけで案内し、条件の抜けた金額が説明文だけで広まらないようにする。
PRICE = re.compile('円|料金|金額|価格|費用')
RESTRICTED = re.compile(PRICE.pattern + '|契約|実績')
# 範囲・制限・否定を表す語。入れ替えるだけで条件の意味が逆になるか広がる。
# 「ない」「場合」「必要」は、困りごとや手順のふつうの言い換えで増減するため含めない。意味の違いは、別のAIの評価で確かめる。
CONDITION = ('最短|最長|最大|最小|最低|最高|上限|下限|以上|以下|未満|以内|以外|超え|超過|必ず|必須|不要|すべて|全て|全部|一切|いつでも|誰でも'
             r'|(?<![\u4e00-\u9fff])常に|(?<!どれ)(?<!できる)だけ(?!で(?:は)?なく)|のみ|(?<!できる)限り|限定|原則|ただし|(?<!取り)除[きく]'
             '|(?:でき|出来)(?:ない|なく)|ません|対象外|不可|禁止')
# 文を作る担当への指示。例は CONDITION で止まる語だけにする。
CONDITION_EXAMPLES = ('以上', '以内', '必ず', 'すべて', 'だけ', '限定', '不要', 'できない', '対象外')
CONDITION_RULE = (f'範囲・制限・否定など条件を表す語（{"・".join(CONDITION_EXAMPLES)}など）は、今の文から増やしも減らしもしない。書き足す文にも使わない。'
                  '増減した文は自動で公開せず、本人の確認に回る。')
# 数は直後の単位までを1語として比べる。漢数字では、一時・一度・一点のような数でない語になる単位を使わない。
UNIT = '時間|分|秒|日間|日|週間|週|か月|月|年間|年|回|名|人|社|件|か所|割|倍|円|%|パーセント'
DIGIT_UNIT = UNIT + '|時|歳|代|点|度|番|個|つ|本|枚|台|校|文字|ページ|ポイント'
# 確認なしで公開する変更では、増やしも減らしもしない語。料金・契約条件・実績・地域・連絡先・URL・数値と単位、条件・否定。
PROTECTED = re.compile('|'.join((
    CONDITION,
    RESTRICTED.pattern, '無料|有料|割引|税込|税抜|月額|年額|解約|返金|保証|事例|受賞|認定|満足度|成功率',
    '北海道|青森|岩手|宮城|秋田|山形|福島|茨城|栃木|群馬|埼玉|千葉|東京|神奈川|新潟|富山|石川|福井|山梨|長野|岐阜|静岡|愛知|三重|滋賀|京都|大阪|兵庫'
    '|奈良|和歌山|鳥取|島根|岡山|広島|山口|徳島|香川|愛媛|高知|福岡|佐賀|長崎|熊本|大分|宮崎|鹿児島|沖縄',
    *CITIES,
    r'[\u4e00-\u9fff]{1,4}(?:県|市|区|町|村)|全国|関西|近畿|オンライン|県内|市内|対応地域',
    r'電話|メールアドレス|(?<![a-z])line(?![a-z])|連絡先|所在地|住所|[\w.+-]+@[\w.-]+|https?://[\w./?=&%#-]+|(?:[a-z0-9-]+\.)+(?:com|jp|net|org|ee|me|gle)',
    rf'[0-9][0-9,.]*(?:\s*[十百千万億]+)?(?:\s*(?:{DIGIT_UNIT})半?)?|(?!十分)[一二三四五六七八九十百千万億]+(?:{UNIT})半?')))
# 1回に書き足せる長さと文の数、途中の見出しの長さ。
ADDITION = 120
ADDED_SENTENCES = 2
HEADING = 40


class OwnerReviewRequired(ValueError):
    """確認なしで公開してよい範囲を外れた変更。本人が決めるまで公開しない。"""


def _strings(value, prefix):
    if isinstance(value, str):
        yield prefix, value
    elif isinstance(value, (dict, list)):
        for key, inner in value.items() if isinstance(value, dict) else enumerate(value):
            yield from _strings(inner, f'{prefix}.{key}')


def texts(site):
    """書き換えてよい場所と、今の文。"""
    return {place: text for service in site.get('services', []) for place, text in _strings(service, f'services.{service.get("slug")}')
            if PLACE.fullmatch(place) and not RESTRICTED.search(text)}


def page_of(place):
    """その文が載る、ただ1つのページ。"""
    found = PLACE.fullmatch(place)
    return f'/services/{found["slug"]}/' if found else None


def heading(place):
    return place.endswith('.title')


def protected_changes(before, after):
    """増減した、料金・契約条件・実績・地域・連絡先・URL・数値と単位、条件・否定の語。"""
    def words(text):
        text = re.sub('[ヶヵカケ箇](?=月|所)', 'か', unicodedata.normalize('NFKC', text).casefold())
        return Counter(re.sub(r'\s+', '', word) for word in PROTECTED.findall(text))
    old, new = words(before), words(after)
    return sorted((old - new) + (new - old))


def changes(item):
    """改善の記録から、変えた項目と、その元の文・新しい文を1つずつ返す。"""
    before, after, shown = item.get('before') or {}, item.get('after') or {}, item.get('before_display') or {}
    for field in sorted({*before, *after}):
        if before.get(field) == after.get(field):
            continue
        if field == 'faq':
            old, new = before.get(field) or {}, after.get(field) or {}
            yield from ((field, old.get(key, ''), new.get(key, '')) for key in sorted({*old, *new}) if old.get(key) != new.get(key))
        else:
            yield field, before.get(field) or shown.get(field) or '', after.get(field) or ''


def changed_copy(item):
    """変えた項目だけの、新しい値。よくある質問は、変えた質問だけにする。"""
    before, after = item.get('before') or {}, item.get('after') or {}
    result = {field: value for field, value in after.items() if value != before.get(field)}
    if isinstance(result.get('faq'), dict):
        old = before.get('faq') or {}
        result['faq'] = {key: text for key, text in result['faq'].items() if text != old.get(key)}
    return result


def current_copy(raw, item):
    """changed_copy と同じ項目の、raw（site.json か、ページごとの設定の全文）での値。なくなった項目は None。"""
    data, changed = json.loads(raw), changed_copy(item)
    if 'place' in item:
        return {'body': dict(pair for service in data['services'] for pair in _strings(service, f'services.{service["slug"]}')).get(item['place'])}
    page = data.get(item['path']) or {}
    return {field: {key: (page.get('faq') or {}).get(key) for key in value} if field == 'faq' else page.get(field) for field, value in changed.items()}


def require_automatic(item):
    """確認なしで公開してよい変更か。文を作った直後と、公開の直前の両方で確かめる。"""
    found = list(changes(item))
    if not found:
        raise ValueError('公開する変更がありません')
    for field, before, after in found:
        if field not in ('description', 'intro', 'body', 'faq'):
            raise OwnerReviewRequired('題名・相談ボタンの変更は、本人の確認が必要です')
        if field == 'body' and heading(item['place']):
            if len(after) > HEADING:
                raise OwnerReviewRequired(f'途中の見出しは{HEADING}文字以内にします')
        elif field in ('body', 'faq'):
            added = after[len(before):].strip()
            if not after.startswith(before) or not added or len(added) > ADDITION or len(re.findall('[。！？!?]', added)) > ADDED_SENTENCES:
                raise OwnerReviewRequired(f'自動で公開できるのは、元の文を残した{ADDED_SENTENCES}文以内・{ADDITION}文字以内の追記だけです')
        if words := protected_changes(before, after):
            raise OwnerReviewRequired(f'料金・契約条件・実績・地域・連絡先・数値か、条件・否定の語が増減しています（{"、".join(words)}）')


def _set(site, place, value):
    _, slug, *keys = place.split('.')
    target = next(service for service in site['services'] if service['slug'] == slug)
    for key in keys[:-1]:
        target = target[int(key) if isinstance(target, list) else key]
    last = int(keys[-1]) if isinstance(target, list) else keys[-1]
    target[last] = value


def replaced(raw, place, before, after):
    """指定した1つの文だけを置き換えた site.json の全文。ほかの文字は、書式も含めて変えない。"""
    site = json.loads(raw)
    if texts(site).get(place) != before:
        raise ValueError('書き換える文が、検収した時点の本文と一致しません')
    _set(site, place, after)
    old, new = (json.dumps(text, ensure_ascii=False) for text in (before, after))
    for found in re.finditer(re.escape(old), raw):
        candidate = raw[:found.start()] + new + raw[found.end():]
        if json.loads(candidate) == site:
            return candidate
    raise ValueError('書き換える文を site.json の中で特定できません')


def reviewed(base, raw, item):
    """base との違いが、検収した変更だけか。場所のない記録は、ページごとの設定（説明文・冒頭文・FAQの補足）の変更。"""
    try:
        if 'place' in item:
            return raw == replaced(base, item['place'], item['before']['body'], item['after']['body'])
        old = json.loads(base)
        return old.get(item['path']) == item['before'] and json.loads(raw) == {**old, item['path']: item['after']}
    except (ValueError, KeyError, TypeError):
        return False
