#!/usr/bin/env python3
"""仕事用Chrome拡張のローカル準備。拡張機能は該当Chromeプロファイルで読み込む。"""
import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory

from chrome_observation import HOST, read, write


def install(root, account, manifest_dir):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    (root / 'jobs').mkdir(exist_ok=True, mode=0o700)
    extension = root / 'extension'
    extension.mkdir(exist_ok=True, mode=0o700)
    source = Path(__file__).resolve().parent
    previous = read(extension / 'manifest.json', {})
    manifest = json.loads((source / 'chrome-observation-extension/manifest.json').read_text())
    key = previous.get('key')
    if not key:
        # Chrome拡張の同一オリジンを再インストール後も保持する。署名用秘密鍵は公開鍵を生成した後に廃棄する。
        with TemporaryDirectory() as temporary:
            private = Path(temporary) / 'key.pem'
            subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', str(private)], check=True, capture_output=True)
            public = subprocess.run(['openssl', 'pkey', '-in', str(private), '-pubout', '-outform', 'DER'], check=True, capture_output=True).stdout
            key = base64.b64encode(public).decode('ascii')
    manifest['key'] = key
    public = base64.b64decode(key, validate=True)
    identifier = ''.join(chr(ord('a') + int(char, 16)) for char in hashlib.sha256(public).hexdigest()[:32])
    origin = f'chrome-extension://{identifier}/'
    shutil.copyfile(source / 'chrome-observation-extension/worker.js', extension / 'worker.js')
    write(extension / 'manifest.json', manifest)
    write(root / 'config.json', {'account': account, 'extension_origin': origin})
    host = root / 'native-host'
    # ホストはログインシェルのPATHやPlaywrightに依存せず、ローカル実行スクリプトだけを起動する。
    command = ' '.join(shlex.quote(str(part)) for part in [sys.executable, source / 'chrome_observation.py', root])
    host.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding='utf-8')
    host.chmod(0o700)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    write(manifest_dir / (HOST + '.json'), {'name': HOST, 'description': 'SenpAI Lab検索観測', 'path': str(host), 'type': 'stdio', 'allowed_origins': [origin]})
    return extension, identifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', help='Chromeプロファイルの仕事用メールアドレス。未指定なら入力を求める')
    args = parser.parse_args()
    account = (args.account or getpass.getpass('仕事用Chromeのメールアドレス: ')).strip()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', account):
        parser.error('仕事用アドレスの形式が正しくありません')
    extension, identifier = install(Path.home() / '.senpai-lab/chrome-observation', account,
                                    Path.home() / 'Library/Application Support/Google/Chrome/NativeMessagingHosts')
    print('仕事用Chromeの chrome://extensions/ でデベロッパーモードを有効にし、「パッケージ化されていない拡張機能を読み込む」を選択してください。')
    print(f'フォルダ: {extension}')
    print(f'拡張機能ID: {identifier}')
    print('すでに読み込んだ拡張機能は再読み込みしてください。')


if __name__ == '__main__':
    main()
