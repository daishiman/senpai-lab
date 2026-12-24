#!/usr/bin/env python3
"""保存済みのAI回答の根拠照合を、原記録から独立した非公開の記録へ保存する。"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from aio_quality import evaluate
from aio_competitor import valid_competitor_review, web_quality


REVIEW_FIELDS = {'accuracy': {'correct', 'incorrect'}, 'comparison_review': {'aligned', 'misaligned'}}
# unconfirmed は、原文を確かめたが裏づけも矛盾も示せなかった記録。一致とも相違とも数えない。
SOURCE_STATES = {'verified', 'mismatch', 'unconfirmed'}


def valid_finding(entry, states):
    """人が照合した範囲・根拠・判定を記録する。URLの表示だけでは根拠にならない。"""
    return (isinstance(entry, dict) and entry.get('status') in states
            and all(isinstance(entry.get(key), str) and bool(entry[key].strip()) for key in ('scope', 'evidence')))


def validate_review(quality, payload):
    if quality['coverage'] != 'complete' or not isinstance(payload, dict):
        raise ValueError('完了した観測の根拠付き判定を指定してください')
    if set(payload) - {'accuracy', 'comparison_review', 'sources'}:
        raise ValueError('認められていない項目が含まれています')
    for field, states in REVIEW_FIELDS.items():
        if field in payload and (quality[field] == 'not_applicable' or not valid_finding(payload[field], states)):
            raise ValueError(f'{field}の判定・照合範囲・根拠を確認してください')
    sources = payload.get('sources', [])
    observed = {source['url'] for source in quality['source_urls']}
    if not isinstance(sources, list) or any(not valid_finding(entry, SOURCE_STATES) or entry.get('url') not in observed for entry in sources):
        raise ValueError('実際に観測された出典URLと照合範囲・根拠を記載してください')
    external = {source['url'] for source in quality['source_urls'] if not source['official']}
    if any('competitor' in entry and (entry['url'] not in external or not valid_competitor_review(entry['competitor'])) for entry in sources):
        raise ValueError('他社・外部情報の原文確認6区分と自社照合・質問を確認してください')
    if len({entry['url'] for entry in sources}) != len(sources):
        raise ValueError('同じ出典URLの判定を重複して保存できません')
    if not sources and not any(field in payload for field in REVIEW_FIELDS):
        raise ValueError('少なくとも一つの根拠付き判定を記録してください')


def review_directory(history, quality):
    return history / 'aio' / 'reviews' / quality['observation_id']


def read_reviews(history, quality):
    """原回答が変わったもの、破損・無効なレビューを読み込まない。"""
    for path in sorted(review_directory(history, quality).glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
            if (record.get('schema_version') != 1 or record.get('observation_id') != quality['observation_id']
                    or not isinstance(record.get('reviewed_at'), str)):
                continue
            validate_review(quality, record['review'])
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            continue
        yield record


def apply_recorded_review(history, quality):
    """人による確認内容を反映。管理用の集計に根拠本文は含めない。"""
    result = {**quality, 'source_urls': [dict(source) for source in quality['source_urls']]}
    by_url = {source['url']: source for source in result['source_urls']}
    for record in read_reviews(history, quality):
        payload = record['review']
        for field in REVIEW_FIELDS:
            if field in payload:
                result[field] = payload[field]['status']
        for entry in payload.get('sources', []):
            by_url[entry['url']]['verification'] = entry['status']
            if 'competitor' in entry:
                by_url[entry['url']]['competitor'] = entry['competitor']
                by_url[entry['url']]['competitor_reviewed_at'] = record['reviewed_at']
        result['reviewed_at'] = record['reviewed_at']
    return result


def save_review(history, quality, payload):
    validate_review(quality, payload)
    folder = review_directory(history, quality)
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.parent.chmod(0o700)
    folder.mkdir(exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    now = datetime.now(timezone.utc)
    record = {'schema_version': 1, 'observation_id': quality['observation_id'],
              'reviewed_at': now.isoformat(), 'review': payload}
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, prefix='.pending-', delete=False) as file:
        temporary = Path(file.name)
        json.dump(record, file, ensure_ascii=False, indent=2)
        file.write('\n')
    target = folder / (now.strftime('%Y%m%dT%H%M%S%f') + '-' + temporary.name.removeprefix('.pending-') + '.json')
    try:
        target.hardlink_to(temporary)
    finally:
        temporary.unlink()
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, default=Path(__file__).resolve().parents[2] / 'knowledge/local')
    parser.add_argument('--observation', type=Path, required=True)
    parser.add_argument('--review', type=Path, required=True, help='accuracy/comparison_review/sources の根拠付き判定JSON')
    args = parser.parse_args(argv)
    history, path = args.history.resolve(), args.observation.resolve()
    if not path.is_relative_to(history / 'aio') or not re.fullmatch(r'[a-z-]+-[QS]\d+\.json', path.name):
        parser.error('非公開AIO観測の原記録を指定してください')
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        status = json.loads((path.parent / 'status.json').read_text(encoding='utf-8'))
        origin = status['origin']
        if not isinstance(origin, str) or not origin.startswith(('https://', 'http://')):
            raise ValueError('観測対象の公式URLを確認してください')
        quality = web_quality(record, origin) if 'query_id' in record else evaluate(record, origin)
        payload = json.loads(args.review.read_text(encoding='utf-8'))
        print(save_review(history, quality, payload))
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        parser.error(str(error))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
