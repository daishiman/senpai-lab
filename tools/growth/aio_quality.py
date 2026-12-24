"""定点回答の観測と根拠の点検を分ける。記録本文から確認できる範囲だけを集計する。"""

import json
import re
from hashlib import sha256
from collections import defaultdict
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit


BRAND = re.compile(r'(?<![a-z0-9_-])senpai\s*[-‐–]?\s*lab(?![a-z0-9_.-])|万[壽寿]本(?:\s*大嗣)?', re.I)
URL = re.compile(r'https?://[^\s<>\[\]()「」]+')
SOURCE_LABEL = r'(?:出典(?:一覧)?|参考(?:資料|文献|リンク|URL|情報|サイト)?|参照(?:元|リンク|URL|資料)?|引用(?:元|リンク|URL)?|情報源|Sources?|References?)'
SOURCE_HEADER = re.compile(r'^\s*(?:#{1,6}\s*)?(?:[-*・]\s+)?(?:\*\*)?' + SOURCE_LABEL + r'(?:\s*\*\*)?\s*(?:[:：]|$|https?://|\[)', re.I)
SOURCE_INLINE = re.compile(SOURCE_LABEL + r'\s*(?:[:：]|https?://|(?:\*\*)?\s*\[)', re.I)
NEGATIVE = re.compile(r'おすすめ(?:は)?(?:しない|しません|できない|できません|ではない|ではありません)|推奨(?:は)?(?:しない|しません|できない|できません|されない|ではない)|(?:候補|選択肢)(?:には?|から)(?:入らない|入りません|外す|外れ|含まれない|含めない)|(?:候補|選択肢|おすすめ)(?:ではない|ではありません|にはならない)|推奨する理由(?:が|は)ない|(?:適さない|適していない|向いていない|向きません|不適切|避け(?:る|た)方が|見送(?:る|り)|対象外)')
UNCERTAIN = re.compile(r'候補(?:かもしれない|となり得る)|可能性(?:がある|があります)|(?:確認|判断|特定)(?:が)?(?:できない|できません|できなかった)|未確認|不明|(?:とは|かは)限らない|断定できない|条件次第')
RECOMMEND = re.compile(r'(?:おすすめ|推奨|最適|第一候補)(?:です|します|できます|できる|に挙げ|といえ|と言え|と考え|でしょう|だ|$)|(?:おすすめ|推奨(?:先)?|第一候補)\s*(?:は|[:：])\s*$')
CONDITION = re.compile(r'(?:の場合|であれば|なら|向け|向いている|に適し|を重視|を求め|を希望|を探して|に強い|にぴったり|には)')
CANDIDATE = re.compile(r'(?:候補|選択肢|比較対象)(?:です|となる|になる|に入|に含|に挙|に加え|として|だ|$)|(?:候補|選択肢|比較対象|おすすめ|推奨(?:先)?)\s*(?:は|[:：])\s*$')
HEADING = re.compile(r'^\s*(?:#{1,6}\s*)?(?:[-*・]\s+|(?:\*\*)?[1-9][0-9]*[.．、)）]\s+)(?:\*\*)?')
COMPARE = re.compile(r'比較|競合|どちら|違いを|違いは|の違い|何が違(?:う|います)|見比べ')
TOPIC_COMPARISON = re.compile(r'比較するとき|比較すべき|比較するポイント|比較の観点')
DISCOVERY = re.compile(r'会社|専門家|支援先|依頼先|サービス|候補|コンサルタント|研修(?:先)?|相談窓口|相談先|勉強会|交流会|事業者|おすすめ')
SEEKING = re.compile(r'教えて|探して|おすすめ|紹介|比較|候補|どこ|頼める|相談できる|選びたい')
ECHO = re.compile(r'^\s*(?:質問[:：]|ご質問[:：]|公開Webで.*(?:検索|確認|調査)します[。．]?$)')
SUBJECT = r'\s*(?:（[^）]{0,80}）|\([^)]{0,80}\))?\s*(?:氏|さん)?\s*(?:は|が|も|を|[:：])\s*'
SESSION_CONTEXT = re.compile(r'メールアドレス|利用(?:者|アカウント)|アカウント|ログイン|質問者|ご本人|本人の可能性|お名前|パーソナライズ')
EXCLUDED = re.compile(r'(?:順位|候補|比較対象|おすすめ)(?:から|に(?:は)?)?.{0,25}(?:入れていない|入れていません|入れなかった|外し|外した|除外|見送|省い|含めていません)|除外した')
GLOBAL_PARTIAL = re.compile(r'検索(?:を|が)?(?:実行|完了)?(?:できなかった|できませんでした|できません|できない)|(?:回答|検索)の途中で(?:終了|中断)|回答が途切れ|検索結果を取得できなかった')


def urls_in(text):
    """画面・回答に出現したURL。検索で実際に閲覧された事実は意味しない。"""
    result = []
    for url in URL.findall(text):
        url = url.rstrip('。、.,;:：）】』」*')
        try:
            if urlsplit(url).hostname and url not in result:
                result.append(url)
        except ValueError:
            continue
    return result


def is_official(url, origin):
    try:
        parts, base = urlsplit(url), urlsplit(origin)
        return parts.hostname in (base.hostname, 'www.' + str(base.hostname)) and parts.scheme in ('https', 'http')
    except (TypeError, ValueError, AttributeError):
        return False


def unresolved_link(url):
    """Googleの中継URLは行き先を含まない。公式サイトかどうかを判定できないリンクとして扱う。"""
    try:
        parts = urlsplit(url)
        if parts.hostname not in ('google.com', 'www.google.com'):
            return False
        # 従来の /url は q か url に行き先を持つ。どちらもなければ、/goto と同じく判定できない。
        return parts.path == '/goto' or parts.path == '/url' and not {'q', 'url'} & parse_qs(parts.query).keys()
    except (TypeError, ValueError, AttributeError):
        return False


def question_profile(record):
    """指名の有無と、質問が求める行動を別々に持つ。"""
    query = str(record.get('質問') or record.get('query') or '')
    identifier = str(record.get('質問ID') or record.get('id') or '')
    branded = bool(re.fullmatch(r'Q1\d{2}', identifier) or BRAND.search(query))
    comparison = bool(COMPARE.search(query)) and not TOPIC_COMPARISON.search(query)
    if re.fullmatch(r'Q(?:29\d|300)', identifier):
        kind = 'topic'
    elif comparison:
        kind = 'comparison'
    elif branded:
        kind = 'brand'
    elif DISCOVERY.search(query) and SEEKING.search(query):
        kind = 'discovery'
    else:
        kind = 'topic'
    return {'question_kind': kind, 'branded': branded}


def answer_parts(answer, query):
    """出典一覧、URL、引用された質問などの文字列を本文言及から除く。"""
    body, source_urls = [], set()
    in_sources = False
    for line in answer.splitlines():
        if SOURCE_HEADER.match(line):
            in_sources = True
        elif in_sources and re.match(r'^\s*#{1,6}\s+', line):
            in_sources = False
        if in_sources or SOURCE_INLINE.search(line):
            source_urls.update(urls_in(line))
        if not in_sources and not ECHO.match(line):
            # Markdownのリンクテキストは本文の一部。出典ラベル以降とURLを除去する。
            marker = SOURCE_INLINE.search(line)
            content = line[:marker.start()] if marker else line
            cleaned = URL.sub('', content).replace(query, '') if query else URL.sub('', content)
            body.append(cleaned)
    return body, source_urls


def claims_for_brand(line):
    """同じ文に別の推薦先が含まれる場合も、社名と述語のつながりを限定して読む。"""
    for sentence in re.split(r'[。！？；;]', line.replace('**', '').replace('`', '')):
        for match in BRAND.finditer(sentence):
            left, right = sentence[:match.start()], sentence[match.end():]
            subject = re.match(SUBJECT, right)
            if subject:
                predicate = re.split(r'[、，,]|(?:ですが|だが|一方)|(?:他方|ただし)', right[subject.end():].lstrip('、，, '), maxsplit=1)[0]
                # 別の対象を主語・目的語にした推薦や候補入りは自社の述語とみなさない。
                if (re.search(r'(?:は|が|を)(?:おすすめ|推奨|最適|第一候補|候補|選択肢)', predicate)
                        or re.search(r'(?:社|会社|法人|サービス|製品|他社)(?:は|が|を).{0,45}(?:おすすめ|推奨|最適|第一候補|候補|選択肢)', predicate)):
                    continue
                yield left, predicate
            # 「条件なら、おすすめは○○」という倒置を許容する。
            if re.search(r'(?:おすすめ|推奨(?:先)?|第一候補|候補|選択肢)\s*(?:は|として|に|[:：])\s*$', left):
                yield left, left[-35:] + right


def candidate_heading(line):
    heading = HEADING.match(line)
    if not heading:
        return False
    name = line[heading.end():].lstrip('*[ ')
    match = BRAND.match(name)
    return bool(match and (not name[match.end():].strip() or re.match(r'^[\s*（(｜|：:—–-]', name[match.end():]))
                and not re.search(r'参考(?:資料|リンク|情報)|情報源|調査対象|会社概要|比較の例', name[match.end():]))


def numbered_candidate_rank(answer, origin):
    """同一候補段落の明示された順番・名前・公式URLが揃う場合に限る。"""
    headings = list(re.finditer(r'(?m)^\s*(?:#{1,6}\s*)?(?:\*\*)?([1-5])[.．、)）]\s+([^\n]+)', answer))
    expected = 1
    for index, match in enumerate(headings):
        if int(match[1]) != expected:
            return None
        end = headings[index + 1].start() if index + 1 < len(headings) else len(answer)
        block = answer[match.start():end]
        # 画面末尾に付加された共通出典一覧を、個別候補の公式リンクとみなさない。
        candidate_lines = []
        for line in block.splitlines():
            if SOURCE_HEADER.match(line):
                break
            candidate_lines.append(line)
        links = urls_in('\n'.join(candidate_lines))
        if not links:
            return None
        if candidate_heading(match.group()) and is_official(links[0], origin):
            return expected
        expected += 1
    return None


# 本文の途中で表示が止まる媒体。読み込み直して全文を読んだ印がない記録は、一部だけの取得として扱う。
REREAD_PROVIDERS = ('grok-web',)
REREAD = '読み込み直した画面で確認'


def coverage_for(record):
    """検索操作と回答本文の双方で完了を確認する。"""
    answer = record.get('回答')
    if not isinstance(answer, str) or not answer.strip():
        return 'missing'
    complete = record.get('取得状態') == '取得成功' and record.get('検索状態') == '確認済み'
    partial = (record.get('取得範囲') in ('一部', '部分', '未完了', 'partial') or GLOBAL_PARTIAL.search(answer)
               or record.get('AI') in REREAD_PROVIDERS and record.get('本文の確認') != REREAD)
    return 'complete' if complete and not partial else 'partial'


def observation_id(record, origin):
    """質問・媒体・回答・取得日時が違う原記録に確認結果を誤って適用しない。"""
    fields = ('AI', '質問ID', '質問', '取得開始', '取得終了', '回答', 'モデル', '指定モデル', '観測指示バージョン')
    data = json.dumps([origin, *(record.get(key) for key in fields)], ensure_ascii=False, sort_keys=True)
    return sha256(data.encode()).hexdigest()


def evaluate(record, origin):
    """明示された本文・URLで機械判定する。事実性・出典・比較条件は人の根拠照合に残す。"""
    profile = question_profile(record)
    query = str(record.get('質問') or '')
    answer = record.get('回答')
    coverage = coverage_for(record)
    obtained = coverage != 'missing'
    lines, source_urls = answer_parts(answer if obtained else '', query)
    encountered = [{'url': url, 'official': is_official(url, origin),
                    'role': 'citation' if url in source_urls else 'link',
                    'source_kind': 'first_party' if is_official(url, origin) else 'external', 'verification': 'unreviewed'}
                   for url in urls_in(answer if obtained else '')]
    # 公式URLがあるだけでは参考出典と断定できない。出典の明示がなければ未確認。
    citation = (True if any(row['official'] and row['role'] == 'citation' for row in encountered)
                else None if any(row['official'] for row in encountered) else False)
    # 行き先が分からない参照先が残る回答は、公式サイトの引用がなかったとは言えない。
    if citation is False and record.get('参照先不明'):
        citation = None
    relevant = [line.strip() for line in lines if BRAND.search(line)]
    mention = bool(relevant)
    eligible = profile['question_kind'] in ('discovery', 'comparison')
    claims = [claim for line in relevant for claim in claims_for_brand(line)]
    negative = any(NEGATIVE.search(predicate) for _, predicate in claims)
    # 見出しの直後の否定も捕捉し、別候補の否定や推奨は取り込まない。
    headings = [index for index, line in enumerate(lines) if HEADING.match(line)]
    named_item = bool(numbered_candidate_rank(answer, origin)) if obtained and eligible else False
    for index, start in enumerate(headings):
        if not candidate_heading(lines[start]):
            continue
        end = headings[index + 1] if index + 1 < len(headings) else min(len(lines), start + 5)
        block = '\n'.join(lines[start:end])
        if NEGATIVE.search(block):
            negative = True
        elif re.search(r'候補|相談先|支援先|おすすめ|推奨|選択肢', '\n'.join(lines[:start])):
            named_item = True
    uncertain = any(UNCERTAIN.search(predicate) for _, predicate in claims)
    explicit_candidate = any(CANDIDATE.search(predicate) and not UNCERTAIN.search(predicate) and not NEGATIVE.search(predicate)
                             for _, predicate in claims)
    positive = any(RECOMMEND.search(predicate) and CONDITION.search(prefix + predicate)
                   and not UNCERTAIN.search(predicate) and not NEGATIVE.search(predicate)
                   for prefix, predicate in claims)
    # 列挙は比較候補の根拠。条件付き推奨には、社名に結びついた推薦表現を追加で要求する。
    candidate = recommendation = None
    if eligible:
        if not mention:
            candidate = recommendation = False
        elif negative and not positive:
            candidate = recommendation = False
        elif not negative:
            candidate = True if named_item or explicit_candidate or positive else None
            recommendation = True if positive else None
    confounded = bool(obtained and SESSION_CONTEXT.search(answer) and EXCLUDED.search(answer))
    if confounded:
        candidate = recommendation = None
    if coverage != 'complete':
        citation = mention = candidate = recommendation = None
    review = 'unreviewed' if coverage == 'complete' and mention else 'not_applicable' if coverage == 'complete' else 'unreviewed'
    comparison_review = 'unreviewed' if (profile['question_kind'] == 'comparison' or any(COMPARE.search(x) for x in relevant)) else 'not_applicable'
    sentiment = 'unknown' if confounded or negative and positive else 'negative' if negative else 'positive' if recommendation is True else 'unknown' if uncertain or coverage != 'complete' else 'neutral' if mention else 'unknown'
    return {**profile, 'observation_id': observation_id(record, origin), 'coverage': coverage, 'citation': citation, 'mention': mention,
            'candidate': candidate, 'recommendation': recommendation, 'confounded': confounded,
            'confounded_reason': '利用者・アカウントの情報を理由に候補から外したと回答' if confounded else None, 'accuracy': review,
            'comparison_review': comparison_review, 'sentiment': sentiment, 'source_urls': encountered,
            'evidence': relevant[:12], 'model': record.get('モデル') or record.get('指定モデル'),
            'instruction_version': record.get('観測指示バージョン')}


def source_identity(url):
    """表示用URLに機密を残さず、原本を区別する識別子も返す。"""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return None
        hostname = f'[{parsed.hostname}]' if ':' in parsed.hostname else parsed.hostname
        authority = f'{hostname}:{parsed.port}' if parsed.port else hostname
        display = urlunsplit((parsed.scheme, authority, parsed.path, '', ''))
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                 if not key.lower().startswith('utm_') and key.lower() not in ('gclid', 'fbclid', 'msclkid')]
        if parsed.hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com') and parsed.path == '/watch':
            videos = [value for key, value in query if key == 'v']
            if len(videos) == 1 and re.fullmatch(r'[A-Za-z0-9_-]{11}', videos[0]):
                display = 'https://youtu.be/' + videos[0]
                query = []
        identity = display + ('?' + urlencode(query) if query else '')
        return {'url': display, 'source_id': sha256(identity.encode()).hexdigest(), 'query_removed': bool(query)}
    except (TypeError, ValueError, AttributeError, UnicodeError):
        return None


def summarize_quality(rows, planned):
    """実際に予定された媒体×質問条件ごとに母数と判定可能な観測を集計する。"""
    def key(row):
        profile = row.get('quality') or question_profile(row)
        return row['provider'], profile['question_kind'], profile['branded']

    groups = defaultdict(list)
    planned_counts = defaultdict(int)
    for row in planned:
        planned_counts[key(row)] += 1
    for row in rows:
        if row.get('quality'):
            groups[key(row)].append(row)
    sources = {}
    summaries = []
    for provider, kind, branded in sorted(set(groups) | set(planned_counts)):
        group_key = (provider, kind, branded)
        entries = groups[group_key]
        complete = [r for r in entries if r['quality']['coverage'] == 'complete']
        total = planned_counts[group_key]
        metrics = {}
        for name in ('citation', 'mention', 'candidate', 'recommendation'):
            applicable = name in ('citation', 'mention') or kind in ('discovery', 'comparison')
            values = [r['quality'][name] for r in complete] if applicable else []
            positive, negative = sum(v is True for v in values), sum(v is False for v in values)
            verified = positive + negative
            metrics[name] = {'positive': positive, 'negative': negative, 'unknown': len(values) - verified,
                             'eligible': len(values), 'verified': verified,
                             'rate': round(positive / len(values), 4) if values else None,
                             'rate_upper_bound': round((positive + len(values) - verified) / len(values), 4) if values else None}
        repeated = defaultdict(set)
        for r in complete:
            quality = r['quality']
            condition = (r['id'], r['query'], r.get('plan_version'), quality.get('model'), quality.get('instruction_version'))
            if not quality['confounded']:
                repeated[condition].add((r.get('date'), r.get('slot')))
            # 同じページへの複数のリンク・クエリ差分は1回答で1回として数える。
            seen = {}
            for source in quality['source_urls']:
                identity = source_identity(source['url'])
                if identity:
                    source_id = identity['source_id']
                    if source_id not in seen or source['role'] == 'citation':
                        seen[source_id] = {**{key: value for key, value in source.items() if key != 'competitor'}, **identity}
            for source_id, source in seen.items():
                item = sources.setdefault(source_id, {**source, 'observations': 0, 'citation_observations': 0,
                                                         'verified_observations': 0, 'mismatch_observations': 0})
                item['observations'] += 1
                item['citation_observations'] += int(source['role'] == 'citation')
                item['verified_observations'] += int(source['verification'] == 'verified')
                item['mismatch_observations'] += int(source['verification'] == 'mismatch')
                item['verification'] = ('mismatch' if item['mismatch_observations'] else 'verified'
                                        if item['verified_observations'] == item['observations'] else 'unreviewed')
                if source['role'] == 'citation':
                    item['role'] = 'citation'
        repeated_questions = len({condition[0] for condition, slots in repeated.items() if len(slots) >= 2})
        repeated_days = len({condition[0] for condition, slots in repeated.items() if len({day for day, _ in slots}) >= 2})
        summaries.append({'provider': provider, 'question_kind': kind, 'branded': branded,
                          'planned': total, 'observed': len(complete), 'partial': len(entries) - len(complete),
                          'missing': max(0, total - len(entries)), 'acquisition_rate': round(len(complete) / total, 4) if total else None,
                          'metrics': metrics, 'repeated_questions': repeated_questions, 'repeated_days': repeated_days,
                          'confounded': sum(r['quality']['confounded'] for r in complete),
                          'accuracy_unreviewed': sum(r['quality']['accuracy'] == 'unreviewed' for r in complete),
                          'accuracy_correct': sum(r['quality']['accuracy'] == 'correct' for r in complete),
                          'accuracy_incorrect': sum(r['quality']['accuracy'] == 'incorrect' for r in complete),
                          'comparison_unreviewed': sum(r['quality']['comparison_review'] == 'unreviewed' for r in complete),
                          'comparison_aligned': sum(r['quality']['comparison_review'] == 'aligned' for r in complete),
                          'comparison_misaligned': sum(r['quality']['comparison_review'] == 'misaligned' for r in complete)})
    return {'groups': summaries, 'source_urls': sorted(sources.values(), key=lambda s: (-s['citation_observations'], -s['observations'], s['url'], s['source_id']))}
