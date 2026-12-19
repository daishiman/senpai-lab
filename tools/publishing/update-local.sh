#!/usr/bin/env bash
set -euo pipefail

log_result() {
  status=$?
  if [[ "$status" == 0 ]]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S %Z') 発信日次更新 完了"
  else
    echo "$(date '+%Y-%m-%d %H:%M:%S %Z') 発信日次更新 失敗（終了コード ${status}）" >&2
  fi
}
trap log_result EXIT
echo "$(date '+%Y-%m-%d %H:%M:%S %Z') 発信日次更新 開始"

vault=$1
report=$2
cd "$(dirname "$0")/../.."

python3 tools/publishing/reconcile.py --vault "$vault" --output "$report" --note-dir '05_Project/X/旧' --refresh-preview
cd site
env -u SENPAI_SITE_ORIGIN -u GA4_MEASUREMENT_ID npm run build
