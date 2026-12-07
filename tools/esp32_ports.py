#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列出串口并标注 ESP32-S3 板子的状态，供 flash.ps1 / list_esp32_ports.ps1 调用。

只读：只枚举串口，不打开串口、不复位板子。

输出格式（每行一个串口，制表符分隔）:
    序号<TAB>COMx<TAB>VID(4位十六进制或----)<TAB>PID<TAB>状态<TAB>描述

状态:
    download  VID 303A PID 1001  原生 USB 处于 ROM 下载模式（BOOT+RESET 之后）
    running   VID 303A PID A55A  固件正在运行（TinyUSB CDC + HID Digitizer）
    esp-other VID 303A 其它 PID
    uart      VID 1A86           右边 Type-C 的 CH343 UART
    other     其它串口

退出码: 0 = 找到至少一个 ESP32（303A/1A86）串口；1 = 没找到；3 = 缺少 pyserial
"""
import sys

ESP_VID = 0x303A
PID_DOWNLOAD = 0x1001
PID_RUNNING = 0xA55A
WCH_VID = 0x1A86


def classify(vid, pid):
    if vid == ESP_VID:
        if pid == PID_DOWNLOAD:
            return "download"
        if pid == PID_RUNNING:
            return "running"
        return "esp-other"
    if vid == WCH_VID:
        return "uart"
    return "other"


def com_number(device):
    digits = "".join(ch for ch in device if ch.isdigit())
    return int(digits) if digits else 1 << 30


def main():
    try:
        from serial.tools import list_ports
    except ImportError:
        print("ERROR\tpyserial 未安装: py -3 -m pip install pyserial")
        return 3

    ports = sorted(list_ports.comports(), key=lambda p: com_number(p.device))
    found_esp = False
    for i, p in enumerate(ports, 1):
        vid = f"{p.vid:04X}" if p.vid is not None else "----"
        pid = f"{p.pid:04X}" if p.pid is not None else "----"
        state = classify(p.vid, p.pid)
        if state != "other":
            found_esp = True
        desc = (p.description or "").replace("\t", " ")
        print(f"{i}\t{p.device}\t{vid}\t{pid}\t{state}\t{desc}")
    return 0 if found_esp else 1


if __name__ == "__main__":
    sys.exit(main())
