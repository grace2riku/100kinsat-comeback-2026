#!/usr/bin/env bash
# リポジトリルートで追跡済みファイル（新規は git add 後）を検査する。
set -uo pipefail
if git grep -n -E '</content>|antml:' -- doc/ '*.md' src/ tools/ .codex/ .agents/ ':!tools/check_markers.sh'; then
  echo "生成由来マーカーの混入を検出" >&2
  exit 1
else
  status=$?
  # git grep が 1 を返すのは一致なし。検索自体の失敗は伝播する。
  if [ "$status" -ne 1 ]; then exit "$status"; fi
fi
echo "生成由来マーカーなし"
