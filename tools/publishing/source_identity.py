"""公開動画と保存済み文字起こしの対応を、公開済み情報とStudio資料から確認する。"""

from collections import defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from reconcile import JST, NOTE_DIRS, title_key, note_index


def read_youtube_transcript(file):
    """保管済み公開動画からタイムコード付き文字起こし部分だけを取り出す。"""
    original = file.read_text(encoding='utf-8-sig')
    match = re.search(r'^#{1,6}\s*文字起こし\s*$([\s\S]*?)(?=^#{1,6}\s+|\Z)', original, re.MULTILINE)
    if not match:
        raise ValueError('文字起こしの範囲を確認できません')
    lines = [line for line in match.group(1).splitlines() if re.match(r'^\s*\d{1,2}:\d{2}', line)]
    text = '\n'.join(lines)
    if len(text) < 150:
        raise ValueError('公開動画の時刻付き文字起こしを確認できません')
    return text


def studio_records(vault, video_ids):
    """本人のStudio書き出しから、ID・公開日・原題・動画長だけを照合に利用する。"""
    results = {}
    for path in sorted((vault / NOTE_DIRS['youtube'] / '分析').rglob('videos-*.csv'), reverse=True):
        if not path.resolve().is_relative_to(vault) or path.stat().st_size > 20_000_000:
            continue
        with path.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                video_id = row.get('コンテンツ')
                if video_id not in video_ids or video_id in results:
                    continue
                try:
                    date = datetime.strptime(row['動画公開時刻'], '%b %d, %Y').date().isoformat()
                    results[video_id] = {'title': row['動画のタイトル'], 'publishedAt': date, 'duration': int(row['長さ'])}
                except (KeyError, TypeError, ValueError):
                    continue
        if video_ids <= results.keys():
            break
    return results


def transcript_candidates(vault):
    root = vault / NOTE_DIRS['youtube']
    dirs = [Path(NOTE_DIRS['youtube']), Path(NOTE_DIRS['youtube']) / 'キュー', Path(NOTE_DIRS['youtube']) / '旧']
    folders = [folder for folder in dirs if (vault / folder).is_dir()]
    _, urls = note_index(vault, folders)
    by_date = defaultdict(set)
    # 正本へのリンクを解決し、Vault外への参照や制作控えにある別資料は読まない。
    for folder in folders:
        for path in (vault / folder).glob('Y_*.md'):
            if match := re.match(r'Y_(\d{4}-\d{2}-\d{2})', path.name):
                canonical = path.resolve()
                if canonical.is_relative_to(root.resolve()) and canonical.is_file() and canonical.stat().st_size < 2_000_000:
                    by_date[match[1]].add(canonical)
    return urls, by_date


def video_metadata(url):
    endpoint = 'https://www.youtube.com/oembed?' + urlencode({'format': 'json', 'url': url})
    with urlopen(Request(endpoint, headers={'User-Agent': 'Mozilla/5.0'}), timeout=12) as response:
        record = json.load(response)
    if not record.get('title') or not record.get('author_url'):
        raise ValueError('公式YouTube公開情報を確認できない')
    return record


def checked_video(source, vault, urls, dates, studio, published):
    video_id = source['id'].split(':', 1)[1]
    metadata = video_metadata(source['url'])
    source['title'] = metadata['title']
    record = studio.get(video_id)
    public_post = published.get(source['url'])
    if public_post and title_key(public_post['title']) == title_key(source['title']):
        source['publishedAt'] = public_post['publishedAt']
        published_day = datetime.fromisoformat(public_post['publishedAt']).astimezone(JST).date().isoformat()
    elif record and title_key(record['title']) == title_key(source['title']):
        source['publishedAt'] = record['publishedAt']
        published_day = record['publishedAt']
    else:
        raise ValueError('本人の公式フィードまたはStudio資料で動画ID・題名を確認できない')
    matched = [(vault / (p + '.md')).resolve() for p in urls.get(source['id'], set())]
    candidates = []
    for path in sorted(set(matched)):
        if path.is_relative_to(vault) and path.is_file():
            try:
                candidates.append((path, read_youtube_transcript(path)))
            except ValueError:
                continue
    candidates = [candidate for candidate in candidates if candidate[0] in dates.get(published_day, set())]
    if len(candidates) == 1:
        path, transcript = candidates[0]
        source.update(text=transcript, status='confirmed', sourceKind='保存済み文字起こし（公開URL・公式題名・公開日一致）')
        return path
    if not record or title_key(record['title']) != title_key(source['title']):
        raise ValueError('公開URLに対応する文字起こしが一意に確認できない')
    candidates = []
    for path in dates.get(record['publishedAt'], set()):
        try:
            transcript = read_youtube_transcript(path)
        except ValueError:
            continue
        timestamp = re.match(r'\s*(\d{1,2}):(\d{2})', transcript.splitlines()[-1])
        if timestamp:
            last = int(timestamp[1]) * 60 + int(timestamp[2])
            if 0 <= record['duration'] - last <= 35:
                candidates.append((path, transcript))
    if len(candidates) != 1:
        raise ValueError('Studioの公開日・題名・動画長と一致する文字起こしが一意に確認できない')
    path, transcript = candidates[0]
    source.update(text=transcript, status='confirmed', sourceKind='保存済み文字起こし（Studioの公開日・公式題名・動画長一致）')
    return path


