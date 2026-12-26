import csv
import os
from pathlib import Path
import select
import tempfile
import threading
import unittest

import camera

INIT = "cam: 警告: WB(DAYLIGHT) 設定失敗 (ERROR) AWB のまま続行\r\ncam: 初期化完了（QVGA/YUV422, WB=DAYLIGHT）"
THR = "cam thr: yMin=32 yMax=235 uMax=120 vMin=160 | minCol=3 maxGap=2 minWidth=3 minPixels=20 hfov=66.0"
HIT = "capture=100ms detect=2ms | detected=1 bearing=-5.5deg center=133 width=10col ratio=0.031 conf=0.50 pixels=1200"
MISS = "capture=120ms detect=4ms | detected=0 (コーン未検出)"
SAVE = "cam: 保存 cam/img009.yuv (153600 bytes)"
MON = "\r\n".join(f"[{i}/20] {HIT if i <= 5 else MISS}" for i in range(1, 21))


def reply(body):
    return (body + "\r\n100kinsat> ").encode()


class Measurement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def rows(self, name):
        with (self.root / name).open(encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def replay(self, mon=MON, dump=SAVE, condition="front3", thr=THR, init=INIT):
        self.sent = []
        responses = iter([reply("^C"), reply(init), reply(thr), mon if isinstance(mon, list)
                          else reply(mon), reply(dump)])

        def send(data):
            self.sent.append(data)
            response = next(responses)
            for part in ([bytes([b]) for b in response] if isinstance(response, bytes) else response):
                if isinstance(part, BaseException):
                    raise part
                yield part

        camera.measure(self.root, condition, send)
        return self.rows("summary.csv")[0]

    def test_分割受信から閾値と検出率と平均と別撮像を保存(self):
        s = self.replay()
        self.assertEqual(self.sent, [b"\x03", b"cam init\r", b"cam thr\r", b"cam mon 20\r", b"cam dump\r"])
        self.assertEqual((s["status"], s["valid"], s["missing"]), ("ok", "20", "0"))
        self.assertEqual((float(s["detection_pct"]), s["false_positive_pct"]), (25, ""))
        self.assertEqual(float(s["mean_ms"]), 118.5)
        self.assertEqual((float(s["mean_deg"]), float(s["mean_width"])), (-5.5, 10))
        self.assertEqual(s["dump_path"], "cam/img009.yuv")
        self.assertIn("AWB", s["warning"])
        self.assertIn(reply(INIT), (self.root / "raw.log").read_bytes())
        rows = self.rows("frames.csv")
        self.assertEqual(len(rows), 20)
        self.assertEqual([rows[0][k] for k in ("condition", "yMin", "yMax", "uMax", "vMin", "confidence",
                                              "capture_ms", "detect_ms")],
                         ["front3", "32", "235", "120", "160", "0.50", "100", "2"])
        self.assertEqual((rows[-1]["detected"], rows[-1]["bearing_deg"]), ("0", ""))

    def test_SD失敗でもコーンなしの誤検出率を保持(self):
        for message in ("cam: SD 保存失敗（満杯）", "cam: SD を開けません", SAVE.replace("153600", "0")):
            s = self.replay(dump=message, condition="none-front")
            self.assertEqual((s["status"], s["dump_path"]), ("dump_error", ""))
            self.assertEqual((s["detection_pct"], float(s["false_positive_pct"])), ("", 25))

    def test_撮像失敗と不正行を未検出に数えない(self):
        for body, status in [("[1/20] cam: フレーム取得失敗（応答なし）", "capture_error"),
                             ("[1/20] " + HIT.replace("0.50", "1.01"), "protocol_error"),
                             ("[0/20] " + HIT, "protocol_error")]:
            s = self.replay(body)
            self.assertEqual((s["status"], s["missing"], s["detection_pct"], s["mean_ms"]),
                             (status, "20", "", ""))
            self.assertNotIn(b"cam dump\r", self.sent)

    def test_中断と切断とタイムアウトでは確定行だけ残す(self):
        start = f"[1/20] {MISS}\r\n".encode()
        for err, status in [(KeyboardInterrupt(), "interrupted"), (OSError(), "disconnected"),
                            (TimeoutError(), "timeout"), (reply("cam mon: 中断しました"), "interrupted"),
                            (reply("[1/20] " + HIT), "protocol_error"), (reply(""), "incomplete")]:
            s = self.replay([start, err])
            self.assertEqual((s["status"], s["valid"], s["missing"]), (status, "1", "19"))
            self.assertEqual(float(s["detection_pct"]), 0)
            self.assertEqual(self.sent[-1], b"cam mon 20\r")

    def test_初期化失敗や閾値異常なら測定しない(self):
        self.assertEqual(self.replay(init="cam: 初期化失敗 (NO_DEVICE)")["status"], "init_error")
        self.assertEqual(self.sent[-1], b"cam init\r")
        for bad in ("256", "236", "-1"):
            self.assertEqual(self.replay(thr=THR.replace("32", bad))["status"], "threshold_error")
            self.assertEqual(self.sent[-1], b"cam thr\r")

    def test_疑似端末で最終フレームの後もプロンプトまで送信しない(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        received = []

        def shell():
            for body in ("^C", "cam: 初期化済み", THR, MON, SAVE):
                if not select.select([master], [], [], 2)[0]:
                    return
                received.append(os.read(master, 100))
                os.write(master, reply(body)[:-1])
                if select.select([master], [], [], 0.05)[0]:
                    return
                os.write(master, b" ")

        with camera.connect(os.ttyname(slave), timeout=2) as send:
            thread = threading.Thread(target=shell)
            thread.start()
            camera.measure(self.root, "front3", send)
            thread.join()
        self.assertEqual(received, [b"\x03", b"cam init\r", b"cam thr\r", b"cam mon 20\r", b"cam dump\r"])
        self.assertEqual(self.rows("summary.csv")[0]["status"], "ok")

    def test_設置未確認なら接続せず同条件の再測定は別保存(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        with patch("builtins.print"), patch("camera.connect") as connect, patch("camera.RESULTS", self.root):
            with patch("builtins.input", return_value=""):
                camera.run("port", ["front3"])
            connect.assert_not_called()
            connect.return_value = nullcontext(lambda data: iter([reply("^C")]))
            with patch("builtins.input", return_value="yes"):
                for _ in range(2):
                    self.assertEqual(camera.run("port", ["front3"]), 1)
            self.assertEqual(len(list(self.root.glob("*front3/summary.csv"))), 2)

    def test_正常終了と例外終了で端末設定を元に戻す(self):
        import termios
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        original = termios.tcgetattr(slave)
        with camera.connect(os.ttyname(slave)):
            self.assertEqual(termios.tcgetattr(slave)[4:6], [termios.B115200] * 2)
        self.assertEqual(termios.tcgetattr(slave), original)
        with self.assertRaises(KeyboardInterrupt):
            with camera.connect(os.ttyname(slave)):
                raise KeyboardInterrupt
        self.assertEqual(termios.tcgetattr(slave), original)

    def test_起動直後のプロンプトでは再同期してから初期化する(self):
        sent = []
        responses = iter([reply(" 100kinSAT comeback 2026 / on-target shell\r\n"
                                " type 'help' for command list. baud=115200\r\n" + "=" * 45),
                          reply("^C"), reply("cam: 初期化済み"), reply(THR), reply(MON), reply(SAVE)])

        def send(command):
            sent.append(command)
            return iter([next(responses)])

        result = camera.measure(self.root, "indoor", send)
        self.assertEqual(sent, [b"\x03", b"\x03", b"cam init\r", b"cam thr\r", b"cam mon 20\r", b"cam dump\r"])
        self.assertEqual(result["status"], "ok")

    def test_応答がプロンプトのみならカメラコマンドを送らない(self):
        sent = []

        def send(command):
            sent.append(command)
            return iter([reply("")])

        result = camera.measure(self.root, "indoor", send)
        self.assertEqual(result["status"], "sync_error")
        self.assertEqual(sent, [b"\x03"])

    def test_起動中の取消応答が遅れても初期化コマンドを繰り返さない(self):
        sent = []
        responses = iter([[reply(" 100kinSAT comeback 2026 / on-target shell")],
                          [reply("^C")],
                          [b"^", b"C\r\n100kin", b"sat> ", reply("cam init\r\ncam: 初期化済み")],
                          [reply(THR)], [reply(MON)], [reply(SAVE)]])

        def send(command):
            sent.append(command)
            return iter(next(responses))

        result = camera.measure(self.root, "indoor", send)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(sent.count(b"cam init\r"), 1)
