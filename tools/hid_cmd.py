#!/usr/bin/env python3
"""Send one absolute-mouse command line to the ESP32-S3 CDC port."""
import argparse
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    raise SystemExit('pip install pyserial')


def find_port(preferred=None):
    if preferred:
        return preferred
    preferred_pids = {0xA55A, 0x1001}
    for p in list_ports.comports():
        if p.vid == 0x303A and p.pid in preferred_pids:
            return p.device
    for p in list_ports.comports():
        if p.vid == 0x303A:
            return p.device
    return None


def open_cdc(port):
    # Avoid toggling RTS (can force download mode on ESP32-S3).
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('command', nargs=argparse.REMAINDER)
    ap.add_argument('--port', default=None)
    ap.add_argument('--list', action='store_true')
    args = ap.parse_args()
    if args.list:
        for p in list_ports.comports():
            print(f'{p.device}: VID={p.vid:04X} PID={p.pid:04X} {p.description}')
        return
    port = find_port(args.port)
    if not port:
        raise SystemExit('No ESP32 CDC port found')
    line = ' '.join(args.command).strip()
    if not line:
        raise SystemExit('Provide a command, e.g. PING')
    with open_cdc(port) as ser:
        ser.reset_input_buffer()
        ser.write((line + '\n').encode())
        ser.flush()
        print(ser.readline().decode('utf-8', 'replace').strip())


if __name__ == '__main__':
    main()
