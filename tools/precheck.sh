#!/usr/bin/env bash
#
# precheck.sh - PR を出す前にローカルで CI 相当のチェックをまとめて実行する。
# 引数なしで全スケッチ、引数ありで指定スケッチのみを compile する。
# 独立レビューは別途 development_workflow.md §5-3 に従う。
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}" || exit 1

missing=0
for tool in cmake ctest cppcheck clang-format git python3 arduino-cli; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "必須ツールがありません: $tool" >&2
    missing=1
  fi
done
if [ "$missing" -ne 0 ]; then exit 1; fi

FAILED=()
run_step() {
  local name="$1"; shift
  echo ""
  echo "==================== ${name} ===================="
  if "$@"; then
    echo "---- OK: ${name}"
  else
    echo "---- NG: ${name}" >&2
    FAILED+=("${name}")
  fi
}

# 1. ホストユニットテスト ----------------------------------------------------
run_step "1. host unit tests" tools/test.sh

# 2. 静的解析 cppcheck（CI の lint と同条件）---------------------------------
cppcheck_step() {
  cppcheck --enable=warning,performance,portability \
    --error-exitcode=1 --std=c++17 --language=c++ \
    --suppress=missingInclude --suppress=missingIncludeSystem \
    --inline-suppr \
    src/lib/core
}
run_step "2. cppcheck" cppcheck_step

# 3. 整形チェック clang-format（CI と同条件・チェックのみ）-------------------
clang_format_step() {
  local files
  files=$(find src/lib test -type f \( -name '*.h' -o -name '*.cpp' \) \
    -not -path 'test/vendor/*')
  if [ -z "${files}" ]; then
    echo "対象ファイルなし"
    return 0
  fi
  echo "対象ファイル:"; echo "${files}"
  # shellcheck disable=SC2086
  clang-format --dry-run --Werror ${files}
}
run_step "3. clang-format" clang_format_step

run_step "3b. leaked-marker check" bash tools/check_markers.sh

# 4. Arduino ビルド（既定で CI と同じスケッチ群を compile）---------------------
# CI(.github/workflows/ci.yml)が compile する全スケッチを既定対象にし、ローカルゲートを
# CI と一致させる（一部を省くとローカル緑でも PR で落ちるため。gotchas C4）。
# 引数を渡した場合はそのスケッチ群で上書きする。
if [ "$#" -gt 0 ]; then
  SKETCHES=("$@")
else
  SKETCHES=(src/blink_led src/flight src/shell)
fi
# src/shell は BNO055 を結線するため Adafruit BNO055 のグローバル導入が必要（CI も lib install する）。
# 未導入だと shell ビルドだけ環境依存で落ちるので、原因を明示して先取り検出する（gotchas C4/E3）。
shell_lib_check() {
  case " ${SKETCHES[*]} " in
    *" src/shell "*) ;;
    *) return 0 ;;  # shell をビルドしないなら不要
  esac
  if arduino-cli lib list 2>/dev/null | grep -qi "Adafruit BNO055"; then
    return 0
  fi
  echo "Adafruit BNO055 ライブラリが未導入です（src/shell のビルドに必要）。" >&2
  echo "  導入: arduino-cli lib install \"Adafruit BNO055\"" >&2
  echo "  詳細: doc/development/build_arduino_cli.md §2.5" >&2
  return 1
}
run_step "4-pre. Adafruit BNO055 ライブラリ確認" shell_lib_check
for sketch in "${SKETCHES[@]}"; do
  run_step "4. arduino build: ${sketch}" tools/build.sh "${sketch}"
done

# 結果サマリ -----------------------------------------------------------------
echo ""
echo "============================================================"
if [ "${#FAILED[@]}" -eq 0 ]; then
  echo "precheck: 指定範囲のチェック OK。PR 前に全スケッチと §5-2・§5-3 を確認してください。"
  exit 0
else
  echo "precheck: 次のチェックが NG です。修正してから push してください:" >&2
  for f in "${FAILED[@]}"; do echo "  - ${f}" >&2; done
  exit 1
fi
