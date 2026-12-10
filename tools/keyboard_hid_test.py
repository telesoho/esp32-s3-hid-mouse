#!/usr/bin/env python3
"""Host-side smoke test: digitizer, keyboard hold, macro, and NVS macro persistence.

Does NOT flash firmware. Expects firmware with macro/keyboard extensions.
Writes tools/keyboard_hid_test.log next to this script.
"""
from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    raise SystemExit("pip install pyserial  (or: py -3 -m pip install pyserial)")

ESP_VID = 0x303A
PID_RUNNING = 0xA55A
PID_DOWNLOAD = 0x1001
TYPE_SAMPLE = "esp32-keyboard-ok"
TEST_MACRO_NAME = "t_drag"
NVS_MACRO_NAME = "t_nvs"
LOG_PATH = Path(__file__).with_name("keyboard_hid_test.log")

HELP_TOKENS = (
    "KDOWN",
    "KUP",
    "DRAG",
    "RMOVE",
    "RESET",
    "MACRO",
    "SAVE_MACRO",
    "LOAD_MACRO",
    "LIST_MACROS",
    "DELETE_MACRO",
)


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Logger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fp = path.open("w", encoding="utf-8", newline="\n")
        self.log(f"=== keyboard_hid_test start {now()} Asia/Shanghai ===")

    def log(self, msg: str) -> None:
        line = f"[{now()}] {msg}"
        print(line)
        self.fp.write(line + "\n")
        self.fp.flush()

    def close(self) -> None:
        self.log(f"=== keyboard_hid_test end {now()} Asia/Shanghai ===")
        self.fp.close()


def find_port(preferred: str | None = None) -> str | None:
    if preferred:
        return preferred
    preferred_pids = {PID_RUNNING, PID_DOWNLOAD}
    for p in list_ports.comports():
        if p.vid == ESP_VID and p.pid in preferred_pids:
            return p.device
    for p in list_ports.comports():
        if p.vid == ESP_VID:
            return p.device
    return None


def open_cdc(port: str):
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 2
    s.write_timeout = 2
    s.dsrdtr = False
    s.rtscts = False
    s.dtr = False
    s.rts = False
    s.open()
    time.sleep(0.05)
    s.dtr = True
    s.rts = False
    time.sleep(0.2)
    return s


def send_cmd(ser, line: str, log: Logger, expect_prefix: str | None = None) -> str:
    ser.reset_input_buffer()
    payload = (line + "\n").encode()
    ser.write(payload)
    ser.flush()
    raw = ser.readline().decode("utf-8", "replace").strip()
    log.log(f"TX {line!r} -> RX {raw!r}")
    if expect_prefix is not None and not raw.startswith(expect_prefix):
        raise RuntimeError(f"expected reply starting with {expect_prefix!r}, got {raw!r}")
    return raw


def list_vid303a_devices(log: Logger) -> list[str]:
    ps = r"""
$ErrorActionPreference = 'Continue'
Get-PnpDevice -PresentOnly | Where-Object {
  $_.InstanceId -match 'VID_303A' -or $_.InstanceId -match 'VID_303a'
} | ForEach-Object {
  '{0}`t{1}`t{2}' -f $_.Class, $_.Status, $_.FriendlyName
}
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        log.log(f"Get-PnpDevice failed: {exc}")
        return []
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    log.log(f"Get-PnpDevice VID_303A count={len(lines)} exit={proc.returncode}")
    for ln in lines:
        log.log(f"PNP {ln}")
    return lines


def classify_pnp(lines: list[str], log: Logger) -> None:
    joined = "\n".join(lines).lower()
    has_kbd = ("keyboard" in joined) or ("hidkeyboard" in joined)
    has_pen = any(
        token in joined
        for token in ("digitizer", "pen", "stylus", "hid-compliant touch", "pointer", "mouse")
    )
    log.log(f"PNP classify keyboard_like={has_kbd} digitizer_or_pointer_like={has_pen}")


def countdown(seconds: int, log: Logger, message: str) -> None:
    log.log(message)
    for left in range(seconds, 0, -1):
        print(f"  ... {left}s ", end="\r", flush=True)
        time.sleep(1)
    print(" " * 20, end="\r", flush=True)
    log.log("countdown done")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=None, help="CDC COMx (default: auto VID 303A)")
    ap.add_argument("--wait", type=int, default=8, help="seconds to focus Notepad before TYPE")
    ap.add_argument("--skip-type", action="store_true", help="skip interactive TYPE step")
    ap.add_argument("--move-x", type=int, default=120, help="safe MOVE x for pen smoke")
    ap.add_argument("--move-y", type=int, default=120, help="safe MOVE y for pen smoke")
    ap.add_argument(
        "--verify-nvs",
        action="store_true",
        help="after power-cycle: LIST_MACROS must still list t_nvs, then delete it",
    )
    args = ap.parse_args()

    log = Logger(LOG_PATH)
    try:
        for p in list_ports.comports():
            vid = f"{p.vid:04X}" if p.vid is not None else "----"
            pid = f"{p.pid:04X}" if p.pid is not None else "----"
            log.log(f"PORT {p.device} VID={vid} PID={pid} {p.description}")

        port = find_port(args.port)
        if not port:
            log.log("ERROR: no ESP32 CDC port (VID 303A)")
            return 1
        log.log(f"using CDC port {port}")

        classify_pnp(list_vid303a_devices(log), log)

        with open_cdc(port) as ser:
            if args.verify_nvs:
                rx = send_cmd(ser, "LIST_MACROS", log, expect_prefix="OK LIST_MACROS")
                if NVS_MACRO_NAME not in rx:
                    raise RuntimeError(f"NVS macro {NVS_MACRO_NAME!r} missing after reboot: {rx!r}")
                log.log(f"NVS ok: {NVS_MACRO_NAME!r} survived power-cycle")
                send_cmd(ser, f"DELETE_MACRO {NVS_MACRO_NAME}", log, expect_prefix="OK DELETE_MACRO")
                log.log("PASS NVS verify")
                return 0

            help_rx = send_cmd(ser, "HELP", log, expect_prefix="OK ")
            for token in HELP_TOKENS:
                if token not in help_rx:
                    raise RuntimeError(f"HELP missing {token}")
            log.log("HELP lists extended commands")

            send_cmd(ser, "INFO", log, expect_prefix="OK ")

            if not args.skip_type:
                countdown(
                    args.wait,
                    log,
                    f"Open Notepad, keep focus. Typing {TYPE_SAMPLE!r} in {args.wait}s...",
                )
                send_cmd(ser, f"TYPE {TYPE_SAMPLE}", log, expect_prefix="OK TYPE")
                send_cmd(ser, "KEY ENTER", log, expect_prefix="OK KEY")
                send_cmd(ser, "KDOWN SHIFT", log, expect_prefix="OK KDOWN")
                send_cmd(ser, "KEY A", log, expect_prefix="OK KEY")
                send_cmd(ser, "KUP", log, expect_prefix="OK KUP")
                log.log(
                    "NOTE: Notepad should show esp32-keyboard-ok with trailing capital A "
                    "(SHIFT held during KEY A). Use multiline Notepad to visually confirm ENTER."
                )
            else:
                log.log("skip TYPE/KDOWN (--skip-type)")

            send_cmd(
                ser,
                "KDOWN A B C D E F G",
                log,
                expect_prefix="ERR too many keys",
            )

            send_cmd(ser, f"MOVE {args.move_x} {args.move_y}", log, expect_prefix="OK MOVE")
            send_cmd(ser, f"DOWN {args.move_x} {args.move_y}", log, expect_prefix="OK DOWN")
            send_cmd(ser, f"DRAG {args.move_x + 40} {args.move_y}", log, expect_prefix="OK DRAG")
            send_cmd(ser, "RMOVE 10 -5", log, expect_prefix="OK RMOVE")
            send_cmd(ser, "RESET", log, expect_prefix="OK RESET")

            send_cmd(
                ser,
                "MACRO KDOWN SHIFT, DOWN 800 400, DRAG 1200 400, UP 1200 400, KUP",
                log,
                expect_prefix="OK MACRO 5",
            )
            send_cmd(
                ser,
                "MACRO KDOWN SHIFT, NOPE 1, UP 1200 400",
                log,
                expect_prefix="ERR MACRO step 2: unknown action",
            )
            send_cmd(
                ser,
                "MACRO DOWN 200 200, WAIT 30, UP 200 200",
                log,
                expect_prefix="OK MACRO 3",
            )

            save_body = "DOWN 100 100, UP 100 100"
            send_cmd(
                ser,
                f"SAVE_MACRO {TEST_MACRO_NAME} {save_body}",
                log,
                expect_prefix="OK SAVE_MACRO",
            )
            send_cmd(ser, "LIST_MACROS", log, expect_prefix="OK LIST_MACROS")
            send_cmd(ser, f"LOAD_MACRO {TEST_MACRO_NAME}", log, expect_prefix="OK MACRO")
            send_cmd(ser, f"MACRO {TEST_MACRO_NAME}", log, expect_prefix="OK MACRO")
            send_cmd(ser, f"DELETE_MACRO {TEST_MACRO_NAME}", log, expect_prefix="OK DELETE_MACRO")

            nvs_body = "PING"
            send_cmd(
                ser,
                f"SAVE_MACRO {NVS_MACRO_NAME} {nvs_body}",
                log,
                expect_prefix="OK SAVE_MACRO",
            )
            nvs_list = send_cmd(ser, "LIST_MACROS", log, expect_prefix="OK LIST_MACROS")
            if NVS_MACRO_NAME not in nvs_list:
                raise RuntimeError(f"LIST_MACROS missing {NVS_MACRO_NAME!r}: {nvs_list!r}")
            log.log(
                "MANUAL NVS: unplug/replug left Type-C (or RESET), then run:\n"
                f"  py -3 tools\\keyboard_hid_test.py --verify-nvs"
            )

        log.log(f"log file: {LOG_PATH}")
        log.log("PASS automated serial checks finished")
        return 0
    except Exception as exc:  # noqa: BLE001
        log.log(f"FAIL: {exc}")
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())