#!/usr/bin/env bash
# リポジトリのルートから bash test/precheck.sh で実行
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
for tool in bash dirname; do
  ln -s "$(command -v "$tool")" "$tmp/bin/$tool"
done

if PATH="$tmp/bin" tools/precheck.sh >"$tmp/log" 2>&1; then
  echo "必須ツールなしで成功した" >&2
  exit 1
fi
for tool in cppcheck clang-format python3 arduino-cli; do
  grep -F "必須ツールがありません: $tool" "$tmp/log" || { cat "$tmp/log"; exit 1; }
done

root=$PWD
cd "$tmp"
if bash "$root/tools/check_markers.sh"; then
  echo "Git 管理外で検査に成功した" >&2
  exit 1
fi
git init -q
mkdir .codex
echo '正常な指示' > AGENTS.md
echo '正常な設定' > .codex/config.toml
git add AGENTS.md .codex/config.toml
bash "$root/tools/check_markers.sh"
for file in AGENTS.md .codex/config.toml; do
  printf '%s%s\n' '</con' 'tent>' >> "$file"
  if bash "$root/tools/check_markers.sh" >log 2>&1; then
    echo "$file の混入を見逃した" >&2
    exit 1
  fi
  grep -F "$file:2:" log
  git restore "$file"
done
