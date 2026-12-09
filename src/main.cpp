/**
 * ESP32-S3 absolute USB HID pointer + USB CDC serial command channel.
 *
 * Windows limitation (confirmed experimentally and in docs):
 *   A generic absolute HID *mouse* is handled by mouhid.sys, which sets
 *   MOUSE_MOVE_ABSOLUTE but NOT MOUSE_VIRTUAL_DESKTOP. Window Manager then
 *   maps 0..32767 onto the *primary monitor only*. Setting DESKTOP W H in
 *   firmware only changes our scaling; it cannot reach a secondary monitor.
 *   Sources: Microsoft "Configuration of Keyboard and Mouse Class Drivers";
 *   OSR NTDEV absolute-mouse / multi-monitor threads; RAWMOUSE docs.
 *
 * Fix chosen here:
 *   Expose an *external Digitizer* (Usage Page 0x0D, Usage 0x01) instead of
 *   an absolute mouse. Microsoft maps external pen/digitizer devices to the
 *   full virtual desktop. Keep the same ASCII MOVE/CLICK protocol and the
 *   same 0..32767 scaling from DESKTOP width/height.
 *   Sources: Microsoft "Supporting Usages in Digitizer Report Descriptors"
 *   (external pen → virtual desktop); StackOverflow / sysnet.pe.kr VHF notes
 *   (Usage 0x01, not Pen 0x02 / Touch Screen 0x04).
 *
 * Critical Arduino-ESP32 ordering:
 * - With ARDUINO_USB_CDC_ON_BOOT, USB.begin() runs in app_main BEFORE setup().
 * - USBHIDDevice::addDevice must happen in a global constructor, before USB.begin().
 * - Arduino TinyUSB HID stack expects a Report ID.
 *
 * USB identity kept: VID 0x303A, PID 0xA55A, product "ESP32-S3 Abs Mouse".
 */
#include <Arduino.h>
#include "USB.h"
#include "USBHID.h"

static const uint16_t HID_MAX = 32767;

// External Digitizer (Usage 0x01) — maps to the virtual desktop on Windows.
// Report: flags(1) + x(2) + y(2) = 5 bytes after Report ID.
// flags bit0 = Tip Switch (contact / left-press), bit1 = In Range (hover).
static const uint8_t DIGITIZER_REPORT_DESC[] = {
  0x05, 0x0D,                    // Usage Page (Digitizers)
  0x09, 0x01,                    // Usage (Digitizer / External Pen)
  0xA1, 0x01,                    // Collection (Application)
  0x85, HID_REPORT_ID_MOUSE,     //   Report ID (Arduino USBHID requires one)
  0x09, 0x20,                    //   Usage (Stylus)
  0xA1, 0x00,                    //   Collection (Physical)
  0x09, 0x42,                    //     Usage (Tip Switch)
  0x09, 0x32,                    //     Usage (In Range)
  0x15, 0x00,                    //     Logical Minimum (0)
  0x25, 0x01,                    //     Logical Maximum (1)
  0x75, 0x01,                    //     Report Size (1)
  0x95, 0x02,                    //     Report Count (2)
  0x81, 0x02,                    //     Input (Data,Var,Abs)
  0x95, 0x01,                    //     Report Count (1)
  0x75, 0x06,                    //     Report Size (6) padding
  0x81, 0x03,                    //     Input (Const,Var,Abs)
  0x05, 0x01,                    //     Usage Page (Generic Desktop)
  0x09, 0x30,                    //     Usage (X)
  0x09, 0x31,                    //     Usage (Y)
  0x15, 0x00,                    //     Logical Minimum (0)
  0x26, 0xFF, 0x7F,              //     Logical Maximum (32767)
  0x75, 0x10,                    //     Report Size (16)
  0x95, 0x02,                    //     Report Count (2)
  0x81, 0x02,                    //     Input (Data,Var,Abs)
  0xC0,                          //   End Collection
  0xC0,                          // End Collection
};

static const uint8_t FLAG_TIP = 0x01;
static const uint8_t FLAG_IN_RANGE = 0x02;

#pragma pack(push, 1)
struct DigitizerReport {
  uint8_t flags;
  int16_t x;
  int16_t y;
};
#pragma pack(pop)
static_assert(sizeof(DigitizerReport) == 5, "digitizer report must be 5 bytes");

// Set USB identity in a global ctor so it lands before app_main's USB.begin().
struct UsbIdentityEarly {
  UsbIdentityEarly() {
    USB.VID(0x303A);
    USB.PID(0xA55A);
    USB.productName("ESP32-S3 Abs Mouse");
    USB.manufacturerName("telesoho");
    USB.serialNumber("esp32s3-abs-mouse-001");
  }
};
static UsbIdentityEarly usbIdentityEarly;

class AbsoluteHidPointer : public USBHIDDevice {
 public:
  AbsoluteHidPointer() {
    // MUST register before USB.begin() (CDC_ON_BOOT calls USB.begin in app_main).
    static bool registered = false;
    if (!registered) {
      registered = true;
      hid_.addDevice(this, sizeof(DIGITIZER_REPORT_DESC));
    }
  }

  void begin() { hid_.begin(); }

  uint16_t _onGetDescriptor(uint8_t *dst) override {
    memcpy(dst, DIGITIZER_REPORT_DESC, sizeof(DIGITIZER_REPORT_DESC));
    return sizeof(DIGITIZER_REPORT_DESC);
  }

  bool send(uint16_t x, uint16_t y, uint8_t flags) {
    DigitizerReport report = {};
    report.flags = flags;
    report.x = static_cast<int16_t>(x);
    report.y = static_cast<int16_t>(y);
    return hid_.SendReport(HID_REPORT_ID_MOUSE, &report, sizeof(report));
  }

 private:
  USBHID hid_;
};

static AbsoluteHidPointer absPointer;
static uint16_t desktopW = 4480;
static uint16_t desktopH = 1440;
static uint16_t lastHidX = 0;
static uint16_t lastHidY = 0;
static String lineBuf;

static uint16_t toHid(int v, int span) {
  if (span < 2) span = 2;
  if (v < 0) v = 0;
  if (v > span - 1) v = span - 1;
  return static_cast<uint16_t>((static_cast<uint32_t>(v) * HID_MAX) / (span - 1));
}

// Hover / move: In Range, Tip clear. Click uses Tip as contact.
static void sendPointer(int x, int y, uint8_t buttons) {
  lastHidX = toHid(x, desktopW);
  lastHidY = toHid(y, desktopH);
  uint8_t flags = FLAG_IN_RANGE;
  if (buttons & 0x01) flags |= FLAG_TIP;
  absPointer.send(lastHidX, lastHidY, flags);
}

static void clickAt(int x, int y) {
  // Approach, tip down, tip up — stay In Range so the cursor remains owned.
  sendPointer(x, y, 0);
  delay(15);
  sendPointer(x, y, 0x01);
  delay(45);
  sendPointer(x, y, 0);
}

// Release digitizer hover at the last HID coordinates (Tip and In Range clear).
static void liftPointer() {
  absPointer.send(lastHidX, lastHidY, 0);
}

static void reply(const String &msg) { Serial.println(msg); }

static String handleLine(String line) {
  line.trim();
  if (line.isEmpty()) return "ERR empty";

  const int maxParts = 5;
  String parts[maxParts];
  int n = 0;
  int start = 0;
  while (n < maxParts) {
    int sp = line.indexOf(' ', start);
    if (sp < 0) {
      parts[n++] = line.substring(start);
      break;
    }
    parts[n++] = line.substring(start, sp);
    start = sp + 1;
    while (start < static_cast<int>(line.length()) && line.charAt(start) == ' ') start++;
  }
  if (n == 0) return "ERR empty";

  String cmd = parts[0];
  cmd.toUpperCase();

  auto asInt = [](const String &s, bool *ok) -> long {
    char *end = nullptr;
    long v = strtol(s.c_str(), &end, 0);
    *ok = end && *end == '\0' && s.length() > 0;
    return v;
  };

  bool ok1 = false, ok2 = false, ok3 = false;
  if ((cmd == "MOVE" || cmd == "MV") && n == 3) {
    long x = asInt(parts[1], &ok1);
    long y = asInt(parts[2], &ok2);
    if (!ok1 || !ok2) return "ERR bad args";
    sendPointer(static_cast<int>(x), static_cast<int>(y), 0);
    return "OK MOVE";
  }
  if ((cmd == "CLICK" || cmd == "TAP") && n == 3) {
    long x = asInt(parts[1], &ok1);
    long y = asInt(parts[2], &ok2);
    if (!ok1 || !ok2) return "ERR bad args";
    clickAt(static_cast<int>(x), static_cast<int>(y));
    return "OK CLICK";
  }
  if (cmd == "DOWN" && n == 3) {
    long x = asInt(parts[1], &ok1);
    long y = asInt(parts[2], &ok2);
    if (!ok1 || !ok2) return "ERR bad args";
    sendPointer(static_cast<int>(x), static_cast<int>(y), 0x01);
    return "OK DOWN";
  }
  if (cmd == "UP" && n == 3) {
    long x = asInt(parts[1], &ok1);
    long y = asInt(parts[2], &ok2);
    if (!ok1 || !ok2) return "ERR bad args";
    sendPointer(static_cast<int>(x), static_cast<int>(y), 0);
    return "OK UP";
  }
  if (cmd == "BUTTONS" && n == 4) {
    long x = asInt(parts[1], &ok1);
    long y = asInt(parts[2], &ok2);
    long b = asInt(parts[3], &ok3);
    if (!ok1 || !ok2 || !ok3) return "ERR bad args";
    sendPointer(static_cast<int>(x), static_cast<int>(y), static_cast<uint8_t>(b));
    return "OK BUTTONS";
  }
  if (cmd == "DESKTOP" && n == 3) {
    long w = asInt(parts[1], &ok1);
    long h = asInt(parts[2], &ok2);
    if (!ok1 || !ok2 || w < 2 || h < 2 || w > 65535 || h > 65535) return "ERR bad desktop";
    desktopW = static_cast<uint16_t>(w);
    desktopH = static_cast<uint16_t>(h);
    return String("OK DESKTOP ") + desktopW + "x" + desktopH;
  }
  if (cmd == "LIFT" && n == 1) {
    liftPointer();
    return "OK LIFT";
  }
  if (cmd == "PING") return "OK PONG";
  if (cmd == "HELP") {
    return "OK MOVE x y | CLICK x y | DOWN x y | UP x y | BUTTONS x y mask | LIFT | DESKTOP w h | PING";
  }
  if (cmd == "INFO") {
    return String("OK ESP32-S3 digitizer-vdesk desktop=") + desktopW + "x" + desktopH;
  }
  return "ERR unknown command";
}

void setup() {
  absPointer.begin();
  // USB/Serial already started by CDC_ON_BOOT; ensure Serial is usable.
  Serial.begin(115200);

  // Wait for host mount.
  for (int i = 0; i < 50 && !USB; ++i) delay(100);
  delay(500);

  // Safe self-test hover (~1% into desktop), tip clear.
  sendPointer(desktopW / 100, desktopH / 100, 0);

  reply("OK READY ESP32-S3 digitizer-vdesk");
  reply(String("OK DESKTOP ") + desktopW + "x" + desktopH);
}

void loop() {
  while (Serial.available()) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      String out = handleLine(lineBuf);
      lineBuf = "";
      reply(out);
    } else if (lineBuf.length() < 200) {
      lineBuf += c;
    } else {
      lineBuf = "";
      reply("ERR line too long");
    }
  }
}
