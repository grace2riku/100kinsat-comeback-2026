# 100kinSAT 開発ガイド

作業・報告・コミットは日本語で行う。種子島ロケットコンテスト2026 の CanSat 部門「自律制御カムバック」で、競技規則を守り、最終的に優勝記録 24.4点（0.37 m、157秒）を上回ることを目指す。

## 着手前

- [開発ワークフロー](doc/development/development_workflow.md) と [Spresense の注意点](doc/development/spresense_gotchas.md) を読み、Issue の完了条件と作業ツリーを確認する。仕様が不明なら実装前に確認する。
- Phase1 環境構築 → Phase2 単体機能 → Phase3 自律制御の結合 → Phase4 シミュレーター → Phase5 性能改善の順を守る。GitHub の未完了 Issue で現在地を確認し、次の Phase を先取りしない。申し送りは実際に作業する Open Issue の完了条件に残す。
- 1 Issue につき main から `feat/issue-<番号>-<概要>` を作る。修正は `fix/`、文書は `docs/`、環境は `chore/`。再開時は既存ブランチを使う。1コミット1論点で Issue 番号を添え、main には PR 経由で取り込む。
- Phase2 の #52 は `feat/issue-52-camera-cone-detect` で再開し、同ブランチの `doc/development/camera_bringup.md` と Issue を照合する。

## 仕様と構成

- `doc/種子島ロケットコンテスト_2026年大会/` の `official/` は編集禁止の原典。編集は `pdf2md/` の大会要領・計測評価細則で行う。
- [ハードウェア仕様](doc/cansat_specification/hardware.md) と [ソフトウェア仕様](doc/cansat_specification/software.md) を参照。外部の [サンプル](https://github.com/100kinsat/100kinsat-spresense) と本リポジトリの実装を区別する。SDK 等の仕様は Context7 や公式資料で確認する。
- 走行型ローバの設計は着地後に電熱線（D06）で分離し、BNO055 と GNSS で走行、終端はカメラで赤コーンを検出して誘導・停止する（#52 で検証中）。モータは TB6612FNG 経由で駆動する。
- HW 非依存の計算・判定は `src/lib/core/`、デバイス処理は `src/lib/hal/`、`src/<sketch>/<sketch>.ino` は配線と呼び出しに絞る。Spresense の 32bit 幅、外部入力の範囲・読み取り失敗、誤駆動を確認する。シリアルは 115200 bps。

## テスト戦略

- Red → Green → Refactor を守る。失敗を先に確認し、最小実装を通してから整理する。core は `test/core/` で doctest、HW 依存は NT-Shell 等で実機の入力と期待結果を記録する。
- テスト名に挙動を明記し、具体的な入力と根拠のある期待値で正常・境界・異常・エラーを検証する。重要な利用経路を優先し、モックは最小限にする。
- 自明なアサーション、テスト専用の分岐・定数、合格のためのハードコードは禁止。環境は設定や環境変数で分ける。
- 整形は .clang-format（22.1.5）に従う。対象は src/lib と test の .h/.cpp（test/vendor を除く）。cppcheck は core を C++17 で検査する。

## リポジトリルートでの操作

| 目的 | コマンド |
|---|---|
| ホストテスト | `tools/test.sh`（詳細は `-V`） |
| コンパイルのみ | `tools/build.sh src/shell` |
| clangd 用補完 DB | `tools/gen_compile_commands.sh src/shell` |
| PR 前の全検査 | `tools/precheck.sh` |
| 実機書き込み・モニタ | `tools/upload.sh src/shell`、`tools/monitor.sh` |

ビルドと実機操作の権限は分ける。書き込みや駆動は対象とユーザーの許可を確認してから行う。個人の許可設定や認証情報をコミットしない。

push 前に全検査とワークフロー §5-2 のセルフレビューを行い、§5-3 に従い新しいサブエージェントに独立レビューを依頼する。PR の妥当な指摘を修正し、原因・対応を返信して `@codex review` で再レビューを依頼する。新しい失敗パターンは spresense_gotchas.md に記録する。
