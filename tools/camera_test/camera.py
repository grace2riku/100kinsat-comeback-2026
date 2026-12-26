"""#52 の NT-Shell で条件ごとにカメラを測定する。"""
import argparse
from contextlib import contextmanager, suppress
import csv
from datetime import datetime
import glob
import os
from pathlib import Path
import re
import select
from statistics import mean
import termios
import time
import tty

COUNT = 20
PROMPT = b"100kinsat> "
PLAN = {
    **{f"front{m}": (f"順光 中央 {m}m", True) for m in (1, 3, 5, 10)},
    "back3": ("逆光 中央 3m", True),
    "shade3": ("日陰 中央 3m", True),
    "none-front": ("順光 コーンなし", False),
    "none-back": ("逆光 コーンなし", False),
    "none-shade": ("日陰 コーンなし", False),
    "left": ("順光 正面3mから左1m", True),
    "right": ("順光 正面3mから右1m", True),
}
INDOOR = {"indoor": ("室内 コーンなし（疎通確認）", False)}
CONDITIONS = {**PLAN, **INDOOR}
LIMITS = ("yMin", "yMax", "uMax", "vMin")


@contextmanager
def connect(port, timeout=30):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    original = None
    try:
        original = termios.tcgetattr(fd)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[2] |= termios.CLOCAL | termios.CREAD
        attrs[2] &= ~(termios.CSTOPB | getattr(termios, "CRTSCTS", 0))
        attrs[4] = attrs[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSAFLUSH, attrs)

        def send(command):
            if os.write(fd, command) != len(command):
                raise ConnectionError("送信不足")
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([fd], [], [], left)[0]:
                    raise TimeoutError
                data = os.read(fd, 4096)
                if not data:
                    raise ConnectionError("切断")
                yield data

        yield send
    finally:
        try:
            if original is not None:
                # 抜線時の復元失敗で元の通信エラーを隠さない。
                with suppress(termios.error, OSError):
                    termios.tcsetattr(fd, termios.TCSAFLUSH, original)
        finally:
            os.close(fd)


class Failure(Exception):
    pass


def receive(send, command):
    # ディスクの書き込み失敗をシリアル切断と混同しない。
    try:
        yield from send(command)
    except TimeoutError as exc:
        raise Failure("timeout") from exc
    except OSError as exc:
        raise Failure("disconnected") from exc
    raise Failure("disconnected")


def lines(send, raw, command, *, allow_late_cancel=False):
    # UTF-8 の途中やプロンプトの途中で read が切れることがある。
    pending = b""
    for chunk in receive(send, command):
        raw.write(chunk)
        raw.flush()
        pending += chunk
        # 再同期時に両方の Ctrl+C が届くと、初期化のエコーより先に取消応答がもう一度来る。
        if allow_late_cancel:
            cancel = b"^C\r\n" + PROMPT
            if pending.startswith(cancel):
                pending = pending[len(cancel):]
            elif cancel.startswith(pending):
                continue
            allow_late_cancel = False
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            yield line.rstrip(b"\r").decode("utf-8", errors="replace")
        if pending == PROMPT:
            return
        if len(pending) > 8192:
            raise Failure("protocol_error")


def thresholds(response):
    for line in response:
        match = re.fullmatch(r"cam thr: yMin=(\d{1,3}) yMax=(\d{1,3}) uMax=(\d{1,3}) vMin=(\d{1,3}) \| .+", line)
        if match:
            values = list(map(int, match.groups()))
            if max(values) <= 255 and values[0] <= values[1]:
                return dict(zip(LIMITS, values))
    raise Failure("threshold_error")


def frame(line, number):
    prefix = f"[{number}/{COUNT}] "
    if not line.startswith(prefix):
        raise Failure("protocol_error")
    body = line[len(prefix):]
    if body.startswith("cam: フレーム取得失敗"):
        raise Failure("capture_error")
    m = re.fullmatch(r"capture=(\d{1,7})ms detect=(\d{1,7})ms \| (.+)", body)
    if not m:
        raise Failure("protocol_error")
    row = dict(timestamp=datetime.now().astimezone().isoformat(), frame=number,
               capture_ms=int(m[1]), detect_ms=int(m[2]), detected=0)
    if m[3] == "detected=0 (コーン未検出)":
        return row
    hit = re.fullmatch(
        r"detected=1 bearing=(-?\d{1,3}\.\d)deg center=(\d{1,3}) width=(\d{1,3})col "
        r"ratio=(\d\.\d{3}) conf=(\d\.\d{2}) pixels=(\d{1,5})", m[3])
    if not hit or not (abs(float(hit[1])) <= 180 and int(hit[2]) < 320
                       and 1 <= int(hit[3]) <= 320 and float(hit[4]) <= 1
                       and float(hit[5]) <= 1 and 1 <= int(hit[6]) <= 240 * int(hit[3])):
        raise Failure("protocol_error")
    row.update(detected=1, bearing_deg=hit[1], width=int(hit[3]), confidence=hit[5])
    return row


def collect(send, raw, summary, rows, writer, output):
    # Ctrl+C は未確定の入力を消去する。空 Enter で残存コマンドを実行しない。
    sync = list(lines(send, raw, b"\x03"))
    # ポートを開いた際にボードが再起動すると、最初の Ctrl+C は起動中に失われる。
    retry = " 100kinSAT comeback 2026 / on-target shell" in sync and not sync[-1].endswith("^C")
    if retry:
        sync = list(lines(send, raw, b"\x03"))
    if not sync or not sync[-1].endswith("^C"):
        raise Failure("sync_error")
    ready = False
    for line in lines(send, raw, b"cam init\r", allow_late_cancel=retry):
        if line.startswith("cam: 警告"):
            summary["warning"] = line
        if line == "cam: 初期化済み":
            summary["warning"] = "初期化済みのため WB は不明。初回ログを確認"
        if line.startswith(("cam: 初期化完了", "cam: 初期化済み")):
            ready = True
    if not ready:
        raise Failure("init_error")
    summary.update(thresholds(list(lines(send, raw, b"cam thr\r"))))
    for line in lines(send, raw, f"cam mon {COUNT}\r".encode()):
        if line.startswith("cam mon: 中断"):
            raise Failure("interrupted")
        if not line.startswith("["):
            continue
        if len(rows) >= COUNT:
            raise Failure("protocol_error")
        row = frame(line, len(rows) + 1)
        writer.writerow({**summary, **row})
        output.flush()
        rows.append(row)
    if len(rows) != COUNT:
        raise Failure("incomplete")
    summary["dump_status"] = "unknown"
    for line in lines(send, raw, b"cam dump\r"):
        saved = re.fullmatch(r"cam: 保存 (cam/img[0-9]{3}\.yuv) \(153600 bytes\)", line)
        if saved:
            summary.update(dump_path=saved[1], dump_status="saved")
        elif line.startswith("cam: フレーム取得失敗"):
            summary["dump_status"] = "capture_error"
    if not summary["dump_path"]:
        if summary["dump_status"] == "unknown":
            summary["dump_status"] = "save_failed"
        raise Failure("dump_error")


def measure(root, condition, send):
    label, present = CONDITIONS[condition]
    summary = dict(condition=condition, label=label, started=datetime.now().astimezone().isoformat(),
                   warning="", dump_status="not_sent", dump_path="")
    summary.update(dict.fromkeys(LIMITS, ""))
    rows = []
    fields = ["timestamp", "frame", "condition", *LIMITS, "detected", "bearing_deg",
              "width", "confidence", "capture_ms", "detect_ms"]
    with (root / "raw.log").open("wb") as raw, (root / "frames.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fields, extrasaction="ignore")
        writer.writeheader()
        try:
            collect(send, raw, summary, rows, writer, out)
            status = "ok"
        except Failure as exc:
            status = str(exc)
        except KeyboardInterrupt:
            status = "interrupted"

    hits = [r for r in rows if r["detected"]]
    rate = 100 * len(hits) / len(rows) if rows else None
    summary.update(status=status, valid=len(rows), missing=COUNT - len(rows),
                   detection_pct=rate if present else None, false_positive_pct=None if present else rate,
                   mean_deg=mean(float(r["bearing_deg"]) for r in hits) if hits else None,
                   mean_width=mean(r["width"] for r in hits) if hits else None,
                   mean_ms=mean(r["capture_ms"] + r["detect_ms"] for r in rows) if rows else None)
    with (root / "summary.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, summary.keys())
        writer.writeheader()
        writer.writerow(summary)
    return summary


RESULTS = Path(__file__).resolve().parent / "results"


def display(s):
    def fmt(key):
        return "—" if s[key] is None else f"{s[key]:.2f}"

    print(f"{s['condition']} {s['status']} 有効 {s['valid']} 欠測 {s['missing']}")
    print(f"検出率(%) {fmt('detection_pct')} 誤検出率(%) {fmt('false_positive_pct')} "
          f"平均方位(°) {fmt('mean_deg')} 平均幅(col) {fmt('mean_width')} "
          f"平均撮像＋検出(ms) {fmt('mean_ms')}")
    print("SD（別撮像）", s["dump_status"], s["dump_path"])
    if s["warning"]:
        print(s["warning"])


def run(port, conditions):
    for key in conditions:
        label, present = CONDITIONS[key]
        print(f"{port} / {key} {label} {'コーンあり' if present else ''} × {COUNT}回 ＋ SD別撮像")
        if input("設置と対象ポートを確認したら yes、それ以外は終了 > ").strip() != "yes":
            return 1
        with connect(port) as send:
            root = RESULTS / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "_" + key)
            root.mkdir(parents=True)
            print("保存先", root)
            result = measure(root, key, send)
        display(result)
        if result["status"] != "ok":
            print(f"原因を確認し --condition {key} で再測定してください。")
            return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="対象のデバイスパス")
    parser.add_argument("--condition", choices=CONDITIONS, help="指定した条件だけ測定")
    parser.add_argument("--list", action="store_true", help="条件とポートを表示して終了")
    args = parser.parse_args()
    ports = sorted(glob.glob("/dev/cu.*"))
    if args.list:
        for key, (label, _) in CONDITIONS.items():
            print(key, label)
        print("ポート候補", *ports)
        return 0
    port = args.port
    if not port:
        if not ports:
            parser.error("ポートなし。接続を確認し --port で指定してください")
        for index, path in enumerate(ports, 1):
            print(index, path)
        choice = input("Spresense の番号 > ").strip()
        if choice not in map(str, range(1, len(ports) + 1)):
            parser.error("番号が不正です")
        port = ports[int(choice) - 1]
    return run(port, [args.condition] if args.condition else PLAN)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("中断しました")
    except (OSError, termios.error) as exc:
        raise SystemExit(f"ポートまたは保存先を確認してください {exc}")
