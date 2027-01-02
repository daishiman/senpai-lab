"""Googleの読み取り認証から、自社ドメインの計測プロパティを発見して設定する。"""

import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from 日次レポート import google_token

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, write_json

ADMIN = 'https://analyticsadmin.googleapis.com/v1beta/'


def get(url, token):
    with urlopen(Request(url, headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}), timeout=20) as response:
        return json.load(response)


def pages(url, token, key):
    page_token = None
    while True:
        body = get(url + '?' + urlencode({'pageSize': 200, **({'pageToken': page_token} if page_token else {})}), token)
        yield from body.get(key, [])
        page_token = body.get('nextPageToken')
        if not page_token:
            break


def ga_match(origin):
    token = google_token('analytics')
    matches = []
    for account in pages(ADMIN + 'accountSummaries', token, 'accountSummaries'):
        for prop in account.get('propertySummaries', []):
            property_id = prop['property']
            if not re.fullmatch(r'properties/[0-9]+', property_id):
                continue
            for stream in pages(ADMIN + property_id + '/dataStreams', token, 'dataStreams'):
                web = stream.get('webStreamData', {})
                if web.get('defaultUri', '').rstrip('/') == origin and re.fullmatch(r'G-[A-Z0-9]+', web.get('measurementId', '')):
                    matches.append({'ga_property': property_id.split('/')[1], 'measurement_id': web['measurementId']})
    if len(matches) > 1:
        raise ValueError('同一ドメインのGA4ストリームが複数あります')
    return matches[0] if matches else {}


def search_match(origin):
    token = google_token('search')
    domain = 'sc-domain:' + urlsplit(origin).hostname
    urls = {item['siteUrl'] for item in get('https://www.googleapis.com/webmasters/v3/sites', token).get('siteEntry', [])
            if item.get('permissionLevel') in ('siteOwner', 'siteFullUser', 'siteRestrictedUser')}
    if domain in urls:
        return domain
    return origin + '/' if origin + '/' in urls else None


def sync_measurement(origin, measurement_id):
    endpoint = 'repos/daishiman/senpai-lab/actions/variables'
    try:
        def variable(name):
            return subprocess.run(['gh', 'api', f'{endpoint}/{name}', '--jq', '.value'], capture_output=True, text=True, timeout=15)
        target = variable('SENPAI_SITE_ORIGIN')
        if target.returncode or target.stdout.strip() != origin:
            return '公開CIの対象ドメイン確認待ち'
        current = variable('GA4_MEASUREMENT_ID')
        if not current.returncode:
            return '公開CIの測定ID一致' if current.stdout.strip() == measurement_id else '公開CIに異なる測定IDが設定されています'
        # 権限不足や通信失敗と、変数が存在しない場合を区別する。
        if '404' not in current.stderr:
            return '公開CIの測定ID確認待ち'
        subprocess.run(['gh', 'api', '--method', 'POST', endpoint, '-f', 'name=GA4_MEASUREMENT_ID',
                        '-f', f'value={measurement_id}'], check=True, capture_output=True, timeout=15)
        result = variable('GA4_MEASUREMENT_ID')
        return '公開CIの測定ID一致' if not result.returncode and result.stdout.strip() == measurement_id else '公開CIの測定ID再確認待ち'
    except (OSError, subprocess.SubprocessError):
        return '公開CIの測定ID設定待ち'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--origin', required=True)
    cli.add_argument('--output-dir', type=Path, required=True)
    cli.add_argument('--credentials', type=Path, help='この計測専用のGoogle読み取り認証ファイル（リポジトリ外）')
    cli.add_argument('--configure-ci', action='store_true', help='自社ドメインが一致する公開CIに測定IDを接続する')
    args = cli.parse_args()
    origin = args.origin.rstrip('/')
    parsed = urlsplit(origin)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or origin != f'https://{parsed.netloc}':
        cli.error('本番のHTTPSオリジンを指定してください')
    folder = args.output_dir.expanduser().resolve()
    if folder.is_relative_to(ROOT) or not folder.is_dir():
        cli.error('既存の非公開集計フォルダを指定してください')
    config = PRIVATE / 'analytics.json'
    settings = json.loads(config.read_text()) if config.exists() else {}
    if settings.get('origin', origin) != origin:
        cli.error('既存の計測対象とドメインが異なります')
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    settings.update(origin=origin, output_dir=str(folder), timezone='Asia/Tokyo')
    credentials = args.credentials or settings.get('credentials_file')
    if credentials:
        path = Path(credentials).expanduser().resolve(strict=True)
        if not path.is_file() or path.is_relative_to(ROOT):
            cli.error('リポジトリ外の認証ファイルを指定してください')
        os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(path)
        settings['credentials_file'] = str(path)
    issues = []
    for name, discover in (('GA4', lambda: ga_match(origin)), ('Search Console', lambda: search_match(origin))):
        try:
            result = discover()
            if not result:
                issues.append(name + 'の対象プロパティが見つかりません')
            elif name == 'GA4':
                settings.update(result)
                print('GA4の自社ドメインのストリームを確認しました。')
            else:
                settings['search_property'] = result
                print('Search Consoleの自社ドメインのプロパティを確認しました。')
        except (HTTPError, URLError, OSError, HTTPException, ValueError, ConnectionError) as error:
            issues.append(f'{name}の認証または照合に失敗（{type(error).__name__}）')
    if args.configure_ci and settings.get('measurement_id'):
        settings['ci_measurement'] = sync_measurement(origin, settings['measurement_id'])
        print(settings['ci_measurement'])
    write_json(config, settings)
    for issue in issues:
        print(issue, file=sys.stderr)
    return int(bool(issues))


if __name__ == '__main__':
    raise SystemExit(main())
