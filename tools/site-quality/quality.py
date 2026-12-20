#!/usr/bin/env python3
"""同じ静的ビルドを一時的なローカルサーバーで配信し、実ブラウザーで検査する。"""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread


DIRECTORY = Path(__file__).resolve().parent


class QuietHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/api/analytics-default':
            # 静的検査サーバーにはCloudflareの接続地域情報がないため、判定不能を返す。
            body = b'{"enabled":false}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, format, *args):
        pass


class InspectionServer(ThreadingHTTPServer):
    # 複数のページと画像・スクリプトを同時に読み込むため、接続待ちの列を確保する。
    request_queue_size = 128


def inspect(script, arguments):
    try:
        result = subprocess.run([sys.executable, str(DIRECTORY / script), *arguments], timeout=120)
        return result.returncode
    except subprocess.TimeoutExpired:
        print(f"{script} が時間超過しました。", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"{script} を実行できません。{error}", file=sys.stderr)
        return 1


def read_report(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--chrome", help="使用するChromium系ブラウザーの実行ファイル（省略時はPlaywright同梱Chromium）")
    parser.add_argument("--port", type=int, default=0, help="ローカルサーバーのポート（省略時は自動割当）")
    options = parser.parse_args()
    if not 0 <= options.port <= 65535:
        parser.error("ポートは0〜65535を指定してください。")
    dist = options.dist.resolve()
    if not (dist / "index.html").is_file():
        parser.error("静的HTMLがありません。先にサイトをビルドしてください。")
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for name in ("result.json", "animation-result.json", "summary.json"):
        (output / name).unlink(missing_ok=True)

    handler = partial(QuietHandler, directory=str(dist))
    with InspectionServer(("127.0.0.1", options.port), handler) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            arguments = ["--url", origin, "--output", str(output)]
            if options.chrome:
                arguments += ["--chrome", options.chrome]
            layout = inspect("ブラウザー点検.py", [*arguments, "--dist", str(dist)])
            animation = inspect("アニメーション点検.py", arguments)
        finally:
            server.shutdown()
            thread.join()

    pages = read_report(output / "result.json").get("pages", [])
    motion = read_report(output / "animation-result.json")
    summary = {
        "status": "ok" if layout == animation == 0 else "fail",
        "layout": {"exit_code": layout, "pages": len({row["page"] for row in pages}), "conditions": len(pages)},
        "animation": {"exit_code": animation, "conditions": len(motion.get("conditions", [])),
                      "routes": motion.get("routes", []), "auxiliary_checks": motion.get("auxiliary_checks", [])},
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"全体のブラウザー検査: {'合格' if summary['status'] == 'ok' else '不合格'}", flush=True)
    return int(summary["status"] != "ok")


if __name__ == "__main__":
    raise SystemExit(main())
