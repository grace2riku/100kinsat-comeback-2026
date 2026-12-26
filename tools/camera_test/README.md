# カメラ試験の測定と記録（#56）

Mac の Python 3.9 以上で動作する。依存は標準ライブラリのみ。リポジトリのルートで実行する。

```sh
python3 --version
python3 -B -m unittest discover -s tools/camera_test -v
python3 tools/camera_test/camera.py --list
```

テストは #52 の d3df1d4 に合わせた合成応答と疑似端末を使う。実機は不要。
通常の tools/test.sh と CI の Host unit tests でも実行する。

## 室内での疎通確認

1. #52 の shell が書き込み済みの Spresense にカメラと FAT32 の SD を用意する。
   main の shell にはまだ cam がない。書き込みは別作業。モータと電熱線は電源を切っておく。
2. 他のモニタを閉じ、ボード起動と前の処理の終了を待つ。対象と撮像・保存許可を確認する。
   USB の抜き差し前後の --list で増えたポートを特定する。Bluetooth 等は選ばない。
3. コーンを画面から外し、次を実行する。番号でポートを選び、表示と設置を確認して yes と入力する。
   既知のポートは --port /dev/cu.実際の名前 でも指定できる。

```sh
python3 tools/camera_test/camera.py --condition indoor
```

4. 有効20、欠測0、誤検出率と平均時間、saved と cam/imgNNN.yuv を確認する。
   電源を切って SD を Mac で開き、同じパスに 153600 バイトのファイルがあるか照合する。
   実施日時、shell の版、WB、閾値、集計、SD パスとサイズを #56 に記録する。

### 室内確認記録（2026-12-26 10時46分 JST）

#52 の shell（d3df1d4）を Spresense 1台に書き込み、Mac から /dev/cu.SLAB_USBtoUART で測定した。
初回は起動プロンプトで同期に失敗し、撮像前に停止した。起動バナーを識別して再同期する修正後、
indoor で有効20件、欠測0件、誤検出0件。撮像＋検出は平均386.75 ms。生ログと CSV の20行を照合した。
WB は DAYLIGHT（警告なし）、閾値は yMin=32、yMax=235、uMax=120、vMin=160。
別撮像の cam/img002.yuv（153600 バイト）はシェルで保存成功を確認した。Mac で SD の同一パスに 153600 バイトの実ファイルを確認し、記録と照合した。

## #52 での使用と再測定

#56 マージ後、feat/issue-52-camera-cone-detect に main を反映し、同ブランチの
doc/development/camera_bringup.md 手順 B〜E と Issue #52 を照合する。

```sh
python3 tools/camera_test/camera.py
python3 tools/camera_test/camera.py --condition front3
```

引数なしで --list の indoor を除く11条件を順に案内する。左右はカメラから見て正面3mの地点から各1m。
条件ごとに yes で開始し、それ以外で終了する。再測定は --condition に該当 ID を渡す。
以前の結果は残る。閾値調整、画角校正、実写の評価は #52 側で行う。

115200 bps、8N1。最初に Ctrl+C で未確定入力を消し、^C とプロンプトを照合する。
起動バナーだけが返った場合は一度だけ Ctrl+C を再送する。
cam init → cam thr（参照のみ）→ cam mon 20 → cam dump の各応答でプロンプトを待つ。
書き込みや駆動コマンドは送らない。初期化済みなら WB の成否は初回のログを参照する。

## 記録の読み方

tools/camera_test/results/日時_条件/ に測定単位で保存する（Git 管理外）。

- raw.log は受信バイト列。警告、エコー、途中の断片も含む。
- frames.csv は解析できたフレームのみ。日時は Mac の受信時刻（時差付き）。
  detected=0 は正常な未検出で、方位角・幅・信頼度は空欄。
- summary.csv は条件と閾値、警告、終了状態、有効数と欠測数、検出率または誤検出率（%）、
  検出時の平均方位角（度）と平均幅（列）、全有効行の平均撮像＋検出時間（ms）を記録する。
  分母ゼロは空欄（画面は —）。途中結果は有効行だけの集計なので欠測数も確認する。
- dump_path は **mon とは別に撮像した** UYVY の保存先。saved はシェルの報告。
  SD 交換・消去前に測定フォルダへコピーし、#52 の test/data/camera/README.md の規約で台帳に転記する。

timeout（1コマンド30秒）、disconnected（通信断）、interrupted（中断）なら送信を停止する。
Mac 側の Ctrl+C ではボード側の実行は止まらない。終了を待ち SD の保存状況を確認してから再試行する。
sync_error、init_error、threshold_error、protocol_error、incomplete は shell の版や生ログを確認する。
capture_error はカメラ接続を確認する。dump_error は dump_status と生ログから撮像失敗と SD 失敗を切り分ける。
unknown は保存成否不明、not_sent は未送信。SD の空きと接続を確認し、同条件を再測定する。
