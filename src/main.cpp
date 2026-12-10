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
 * Keyboard (same HID interface, second report):
 *   Do NOT use Arduino USBHIDKeyboard: its ctor sets HID_ITF_PROTOCOL_KEYBOARD,
 *   and USBHID only accepts the first ctor's protocol. That would mark the
 *   whole HID interface as boot-keyboard and can disturb the digitizer.
 *   Instead register a second USBHIDDevice with a standard keyboard report
 *   (Report ID = HID_REPORT_ID_KEYBOARD) while keeping interface protocol NONE.
 *   AbsoluteHidPointer must be constructed first so the first USBHID() call
 *   locks protocol to NONE.
 *
 * Critical Arduino-ESP32 ordering:
 * - With ARDUINO_USB_CDC_ON_BOOT, USB.begin() runs in app_main BEFORE setup().
 * - USBHIDDevice::addDevice must happen in a global constructor, before USB.begin().
 * - Arduino TinyUSB HID stack expects a Report ID.
 *
 * USB identity kept: VID 0x303A, PID 0xA55A, product "ESP32-S3 Abs Mouse".
 */
#include <Arduino.h>
#include <Preferences.h>
#include "USB.h"
#include "USBHID.h"

static const uint16_t HID_MAX = 32767;

// External Digitizer (Usage 0x01) — maps to the virtual desktop on Windows.
static const uint8_t DIGITIZER_REPORT_DESC[] = {
  0x05, 0x0D,                    // Usage Page (Digitizers)
  0x09, 0x01,                    // Usage (Digitizer / External Pen)
  0xA1, 0x01,                    // Collection (Application)
  0x85, HID_REPORT_ID_MOUSE,     //   Report ID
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

static const uint8_t KEYBOARD_REPORT_DESC[] = {
  TUD_HID_REPORT_DESC_KEYBOARD(HID_REPORT_ID(HID_REPORT_ID_KEYBOARD))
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
static_assert(sizeof(hid_keyboard_report_t) == 8, "keyboard report must be 8 bytes");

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

class HidKeyboardDevice;

class AbsoluteHidPointer : public USBHIDDevice {
 public:
  AbsoluteHidPointer() {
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

class HidKeyboardDevice : public USBHIDDevice {
 public:
  HidKeyboardDevice() {
    static bool registered = false;
    if (!registered) {
      registered = true;
      hid_.addDevice(this, sizeof(KEYBOARD_REPORT_DESC));
    }
  }

  void begin() { hid_.begin(); }

  uint16_t _onGetDescriptor(uint8_t *dst) override {
    memcpy(dst, KEYBOARD_REPORT_DESC, sizeof(KEYBOARD_REPORT_DESC));
    return sizeof(KEYBOARD_REPORT_DESC);
  }

  bool heldKeyContains(uint8_t keycode) const {
    for (int i = 0; i < heldKeyCount_; ++i) {
      if (heldKeys_[i] == keycode) return true;
    }
    return false;
  }

  int heldKeyCount() const { return heldKeyCount_; }

  bool sendHeld() {
    hid_keyboard_report_t report = {};
    report.modifier = heldModifier_;
    for (int i = 0; i < heldKeyCount_; ++i) {
      report.keycode[i] = heldKeys_[i];
    }
    return hid_.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report));
  }

  bool releaseAll() {
    heldModifier_ = 0;
    heldKeyCount_ = 0;
    memset(heldKeys_, 0, sizeof(heldKeys_));
    hid_keyboard_report_t report = {};
    return hid_.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report));
  }

  bool tap(uint8_t modifier, uint8_t keycode) {
    if (keycode != 0 && !heldKeyContains(keycode) && heldKeyCount_ >= 6) {
      return false;
    }
    hid_keyboard_report_t report = {};
    report.modifier = static_cast<uint8_t>(heldModifier_ | modifier);
    int idx = 0;
    for (int i = 0; i < heldKeyCount_; ++i) {
      report.keycode[idx++] = heldKeys_[i];
    }
    if (keycode != 0 && !heldKeyContains(keycode)) {
      report.keycode[idx++] = keycode;
    }
    if (!hid_.SendReport(HID_REPORT_ID_KEYBOARD, &report, sizeof(report))) return false;
    delay(20);
    if (!sendHeld()) return false;
    delay(15);
    return true;
  }

  bool keysDown(uint8_t addModifier, const uint8_t *keycodes, int keyCount, String *err) {
    uint8_t newModifier = static_cast<uint8_t>(heldModifier_ | addModifier);
    uint8_t merged[6];
    int mergedCount = heldKeyCount_;
    memcpy(merged, heldKeys_, sizeof(merged));
    for (int i = 0; i < keyCount; ++i) {
      uint8_t k = keycodes[i];
      if (k == 0) continue;
      if (heldKeyContains(k)) continue;
      if (mergedCount >= 6) {
        if (err) *err = "too many keys";
        return false;
      }
      merged[mergedCount++] = k;
    }
    heldModifier_ = newModifier;
    heldKeyCount_ = mergedCount;
    memcpy(heldKeys_, merged, sizeof(heldKeys_));
    if (!sendHeld()) {
      if (err) *err = "send failed";
      return false;
    }
    return true;
  }

  bool keysUp(uint8_t rmModifier, const uint8_t *keycodes, int keyCount, bool all) {
    if (all) {
      heldModifier_ = 0;
      heldKeyCount_ = 0;
      memset(heldKeys_, 0, sizeof(heldKeys_));
      return sendHeld();
    }
    heldModifier_ = static_cast<uint8_t>(heldModifier_ & ~rmModifier);
    for (int i = 0; i < keyCount; ++i) {
      uint8_t k = keycodes[i];
      if (k == 0) continue;
      for (int j = 0; j < heldKeyCount_; ++j) {
        if (heldKeys_[j] == k) {
          heldKeys_[j] = heldKeys_[heldKeyCount_ - 1];
          heldKeys_[heldKeyCount_ - 1] = 0;
          --heldKeyCount_;
          --j;
        }
      }
    }
    return sendHeld();
  }

  void applyModifierDown(uint8_t mod) { heldModifier_ = static_cast<uint8_t>(heldModifier_ | mod); }

  void applyModifierUp(uint8_t mod) { heldModifier_ = static_cast<uint8_t>(heldModifier_ & ~mod); }

 private:
  USBHID hid_;
  uint8_t heldModifier_ = 0;
  uint8_t heldKeys_[6] = {};
  int heldKeyCount_ = 0;
};

static AbsoluteHidPointer absPointer;
static HidKeyboardDevice hidKeyboard;
static Preferences macroPrefs;

static uint16_t desktopW = 4480;
static uint16_t desktopH = 1440;
static uint16_t lastHidX = 0;
static uint16_t lastHidY = 0;
static int lastPixelX = 0;
static int lastPixelY = 0;
static bool lastTip = false;
static bool lastInRange = false;
static String lineBuf;

static const uint8_t kAsciiToKey[128][2] = {HID_ASCII_TO_KEYCODE};

static const int kMaxMacroSlots = 100;
static const char kMacroRecordSep = '\x1e';

struct MacroSlot {
  bool used = false;
  String name;
  String body;
};
static MacroSlot macroCache[kMaxMacroSlots];

static uint16_t toHid(int v, int span) {
  if (span < 2) span = 2;
  if (v < 0) v = 0;
  if (v > span - 1) v = span - 1;
  return static_cast<uint16_t>((static_cast<uint32_t>(v) * HID_MAX) / (span - 1));
}

static void sendPointer(int x, int y, uint8_t buttons) {
  lastPixelX = x;
  lastPixelY = y;
  lastHidX = toHid(x, desktopW);
  lastHidY = toHid(y, desktopH);
  lastTip = (buttons & 0x01) != 0;
  lastInRange = true;
  uint8_t flags = FLAG_IN_RANGE;
  if (lastTip) flags |= FLAG_TIP;
  absPointer.send(lastHidX, lastHidY, flags);
}

static void sendPointerFlags(int x, int y, bool tip, bool inRange) {
  lastPixelX = x;
  lastPixelY = y;
  lastHidX = toHid(x, desktopW);
  lastHidY = toHid(y, desktopH);
  lastTip = tip;
  lastInRange = inRange;
  uint8_t flags = 0;
  if (inRange) flags |= FLAG_IN_RANGE;
  if (tip) flags |= FLAG_TIP;
  absPointer.send(lastHidX, lastHidY, flags);
}

static void clickAt(int x, int y) {
  sendPointer(x, y, 0);
  delay(15);
  sendPointer(x, y, 0x01);
  delay(45);
  sendPointer(x, y, 0);
}

static void liftPointer() {
  lastTip = false;
  lastInRange = false;
  absPointer.send(lastHidX, lastHidY, 0);
}

static void reply(const String &msg) { Serial.println(msg); }

static bool lookupNamedKey(const String &nameIn, uint8_t *modifier, uint8_t *keycode, bool *modifierOnly) {
  String name = nameIn;
  name.trim();
  name.toUpperCase();
  *modifier = 0;
  *keycode = 0;
  *modifierOnly = false;

  if (name.length() == 1) {
    char c = name.charAt(0);
    if (c >= 'A' && c <= 'Z') {
      *keycode = static_cast<uint8_t>(HID_KEY_A + (c - 'A'));
      return true;
    }
    if (c >= '0' && c <= '9') {
      if (c == '0') *keycode = HID_KEY_0;
      else *keycode = static_cast<uint8_t>(HID_KEY_1 + (c - '1'));
      return true;
    }
    return false;
  }

  if (name == "ENTER" || name == "RETURN") { *keycode = HID_KEY_ENTER; return true; }
  if (name == "ESC" || name == "ESCAPE") { *keycode = HID_KEY_ESCAPE; return true; }
  if (name == "TAB") { *keycode = HID_KEY_TAB; return true; }
  if (name == "SPACE" || name == "SPC") { *keycode = HID_KEY_SPACE; return true; }
  if (name == "BACKSPACE" || name == "BS") { *keycode = HID_KEY_BACKSPACE; return true; }
  if (name == "UP" || name == "ARROWUP") { *keycode = HID_KEY_ARROW_UP; return true; }
  if (name == "DOWN" || name == "ARROWDOWN") { *keycode = HID_KEY_ARROW_DOWN; return true; }
  if (name == "LEFT" || name == "ARROWLEFT") { *keycode = HID_KEY_ARROW_LEFT; return true; }
  if (name == "RIGHT" || name == "ARROWRIGHT") { *keycode = HID_KEY_ARROW_RIGHT; return true; }

  if (name.length() == 2 && name.charAt(0) == 'F') {
    int fn = name.charAt(1) - '0';
    if (fn >= 1 && fn <= 9) {
      *keycode = static_cast<uint8_t>(HID_KEY_F1 + (fn - 1));
      return true;
    }
  }
  if (name == "F10") { *keycode = HID_KEY_F10; return true; }
  if (name == "F11") { *keycode = HID_KEY_F11; return true; }
  if (name == "F12") { *keycode = HID_KEY_F12; return true; }

  if (name == "CTRL" || name == "CONTROL" || name == "LCTRL") {
    *modifier = KEYBOARD_MODIFIER_LEFTCTRL;
    *modifierOnly = true;
    return true;
  }
  if (name == "RCTRL") {
    *modifier = KEYBOARD_MODIFIER_RIGHTCTRL;
    *modifierOnly = true;
    return true;
  }
  if (name == "SHIFT" || name == "LSHIFT") {
    *modifier = KEYBOARD_MODIFIER_LEFTSHIFT;
    *modifierOnly = true;
    return true;
  }
  if (name == "RSHIFT") {
    *modifier = KEYBOARD_MODIFIER_RIGHTSHIFT;
    *modifierOnly = true;
    return true;
  }
  if (name == "ALT" || name == "LALT") {
    *modifier = KEYBOARD_MODIFIER_LEFTALT;
    *modifierOnly = true;
    return true;
  }
  if (name == "RALT") {
    *modifier = KEYBOARD_MODIFIER_RIGHTALT;
    *modifierOnly = true;
    return true;
  }
  if (name == "WIN" || name == "GUI" || name == "LWIN") {
    *modifier = KEYBOARD_MODIFIER_LEFTGUI;
    *modifierOnly = true;
    return true;
  }
  if (name == "RWIN") {
    *modifier = KEYBOARD_MODIFIER_RIGHTGUI;
    *modifierOnly = true;
    return true;
  }
  return false;
}

static bool typeAsciiChar(char c) {
  if (static_cast<unsigned char>(c) > 127) return false;
  uint8_t shift = kAsciiToKey[static_cast<uint8_t>(c)][0];
  uint8_t key = kAsciiToKey[static_cast<uint8_t>(c)][1];
  if (key == 0 && c != 0) return false;
  uint8_t modifier = shift ? KEYBOARD_MODIFIER_LEFTSHIFT : 0;
  return hidKeyboard.tap(modifier, key);
}

static bool asInt(const String &s, long *out) {
  char *end = nullptr;
  long v = strtol(s.c_str(), &end, 0);
  bool ok = end && *end == '\0' && s.length() > 0;
  if (ok) *out = v;
  return ok;
}

static int splitSpaces(const String &line, String *parts, int maxParts, int startAt = 0) {
  int n = 0;
  int start = startAt;
  while (n < maxParts && start < static_cast<int>(line.length())) {
    while (start < static_cast<int>(line.length()) && line.charAt(start) == ' ') start++;
    if (start >= static_cast<int>(line.length())) break;
    int sp = line.indexOf(' ', start);
    if (sp < 0) {
      parts[n++] = line.substring(start);
      break;
    }
    parts[n++] = line.substring(start, sp);
    start = sp + 1;
  }
  return n;
}

static bool validMacroName(const String &name) {
  if (name.length() < 1 || name.length() > 32) return false;
  for (unsigned i = 0; i < name.length(); ++i) {
    char c = name.charAt(i);
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_')) {
      return false;
    }
  }
  return true;
}

static String macroSlotKey(int idx) {
  char buf[8];
  snprintf(buf, sizeof(buf), "m%02d", idx);
  return String(buf);
}

static int macroFindByName(const String &name) {
  for (int i = 0; i < kMaxMacroSlots; ++i) {
    if (macroCache[i].used && macroCache[i].name == name) return i;
  }
  return -1;
}

static int macroFindFreeSlot() {
  for (int i = 0; i < kMaxMacroSlots; ++i) {
    if (!macroCache[i].used) return i;
  }
  return -1;
}

static void macroLoadAll() {
  for (int i = 0; i < kMaxMacroSlots; ++i) {
    macroCache[i].used = false;
    macroCache[i].name = "";
    macroCache[i].body = "";
  }
  for (int i = 0; i < kMaxMacroSlots; ++i) {
    String raw = macroPrefs.getString(macroSlotKey(i).c_str(), "");
    if (raw.isEmpty()) continue;
    int sep = raw.indexOf(kMacroRecordSep);
    if (sep < 0) continue;
    String name = raw.substring(0, sep);
    String body = raw.substring(sep + 1);
    if (!validMacroName(name) || body.isEmpty()) continue;
    macroCache[i].used = true;
    macroCache[i].name = name;
    macroCache[i].body = body;
  }
}

static bool isKnownActionName(const String &line);

static String performAction(const String &lineIn, bool validateOnly, bool allowWait);

static bool splitMacroActions(const String &body, String *out, int maxOut, int *countOut) {
  int count = 0;
  int start = 0;
  for (unsigned i = 0; i <= body.length(); ++i) {
    if (i == body.length() || body.charAt(i) == ',') {
      String a = body.substring(start, static_cast<int>(i));
      a.trim();
      if (!a.isEmpty()) {
        if (count >= maxOut) return false;
        out[count++] = a;
      }
      start = static_cast<int>(i) + 1;
    }
  }
  *countOut = count;
  return true;
}

static String runMacroBody(const String &body) {
  const int kMaxSteps = 32;
  String steps[kMaxSteps];
  int n = 0;
  if (!splitMacroActions(body, steps, kMaxSteps, &n) || n == 0) return "ERR bad args";

  for (int i = 0; i < n; ++i) {
    String err = performAction(steps[i], true, true);
    if (err.length() > 0) {
      return String("ERR MACRO step ") + (i + 1) + ": " + err;
    }
  }
  for (int i = 0; i < n; ++i) {
    String err = performAction(steps[i], false, true);
    if (err == "send failed") {
      return String("ERR MACRO step ") + (i + 1) + ": send failed";
    }
    if (err.length() > 0) {
      return String("ERR MACRO step ") + (i + 1) + ": " + err;
    }
  }
  return String("OK MACRO ") + n;
}

static bool isKnownActionName(const String &line) {
  return performAction(line, true, false).length() == 0;
}

static String performAction(const String &lineIn, bool validateOnly, bool allowWait) {
  String line = lineIn;
  line.trim();
  if (line.isEmpty()) return "bad args";

  if (line.startsWith("WAIT ") || line == "WAIT") {
    if (!allowWait) return "unknown action";
    long ms = 0;
    bool ok = false;
    int sp = line.indexOf(' ');
    if (sp < 0) return "bad args";
    ok = asInt(line.substring(sp + 1), &ms);
    if (!ok || ms < 0 || ms > 60000) return "bad args";
    if (!validateOnly) delay(static_cast<unsigned long>(ms));
    return "";
  }

  const int maxParts = 8;
  String parts[maxParts];
  int n = splitSpaces(line, parts, maxParts);
  if (n == 0) return "unknown action";

  String cmd = parts[0];
  cmd.toUpperCase();

  bool ok1 = false, ok2 = false, ok3 = false;
  long x = 0, y = 0, b = 0;

  auto penXY = [&](int need) -> bool {
    if (n != need) return false;
    ok1 = asInt(parts[1], &x);
    ok2 = asInt(parts[2], &y);
    return ok1 && ok2;
  };

  if ((cmd == "MOVE" || cmd == "MV") && penXY(3)) {
    if (!validateOnly) sendPointer(static_cast<int>(x), static_cast<int>(y), 0);
    return "";
  }
  if ((cmd == "CLICK" || cmd == "TAP") && penXY(3)) {
    if (!validateOnly) clickAt(static_cast<int>(x), static_cast<int>(y));
    return "";
  }
  if (cmd == "DOWN" && penXY(3)) {
    if (!validateOnly) sendPointer(static_cast<int>(x), static_cast<int>(y), 0x01);
    return "";
  }
  if (cmd == "UP" && penXY(3)) {
    if (!validateOnly) sendPointer(static_cast<int>(x), static_cast<int>(y), 0);
    return "";
  }
  if (cmd == "DRAG" && penXY(3)) {
    if (!validateOnly) sendPointer(static_cast<int>(x), static_cast<int>(y), 0x01);
    return "";
  }
  if (cmd == "BUTTONS" && n == 4) {
    ok1 = asInt(parts[1], &x);
    ok2 = asInt(parts[2], &y);
    ok3 = asInt(parts[3], &b);
    if (ok1 && ok2 && ok3) {
      if (!validateOnly) {
        sendPointer(static_cast<int>(x), static_cast<int>(y), static_cast<uint8_t>(b));
      }
      return "";
    }
    return "bad args";
  }
  if (cmd == "RMOVE" && n == 3) {
    ok1 = asInt(parts[1], &x);
    ok2 = asInt(parts[2], &y);
    if (ok1 && ok2) {
      int nx = lastPixelX + static_cast<int>(x);
      int ny = lastPixelY + static_cast<int>(y);
      if (nx < 0) nx = 0;
      if (ny < 0) ny = 0;
      if (nx > desktopW - 1) nx = desktopW - 1;
      if (ny > desktopH - 1) ny = desktopH - 1;
      if (!validateOnly) sendPointerFlags(nx, ny, lastTip, lastInRange);
      return "";
    }
    return "bad args";
  }
  if (cmd == "LIFT" && n == 1) {
    if (!validateOnly) liftPointer();
    return "";
  }
  if (cmd == "KEY" && n == 2) {
    uint8_t modifier = 0, keycode = 0;
    bool modOnly = false;
    if (!lookupNamedKey(parts[1], &modifier, &keycode, &modOnly) || modOnly) {
      return "unknown action";
    }
    if (keycode != 0 && !hidKeyboard.heldKeyContains(keycode) && hidKeyboard.heldKeyCount() >= 6) {
      return "too many keys";
    }
    if (!validateOnly) {
      if (!hidKeyboard.tap(modifier, keycode)) return "send failed";
    }
    return "";
  }
  if (cmd == "KDOWN" || cmd == "KUP") {
    String keyParts[8];
    int kn = splitSpaces(line, keyParts, 8);
    if (kn <= 1) {
      if (cmd == "KUP") {
        if (!validateOnly) {
          if (!hidKeyboard.keysUp(0, nullptr, 0, true)) return "send failed";
        }
        return "";
      }
      return "bad args";
    }
    uint8_t addModifier = 0;
    uint8_t rmModifier = 0;
    uint8_t keys[6];
    int keyCount = 0;
    for (int i = 1; i < kn; ++i) {
      uint8_t modifier = 0, keycode = 0;
      bool modOnly = false;
      if (!lookupNamedKey(keyParts[i], &modifier, &keycode, &modOnly)) {
        return "unknown action";
      }
      if (modOnly) {
        if (cmd == "KDOWN") addModifier = static_cast<uint8_t>(addModifier | modifier);
        else rmModifier = static_cast<uint8_t>(rmModifier | modifier);
      } else {
        keyCount++;
        if (keyCount > 6) return "too many keys";
        keys[keyCount - 1] = keycode;
      }
    }
    if (cmd == "KDOWN") {
      int prospective = hidKeyboard.heldKeyCount();
      for (int i = 0; i < keyCount; ++i) {
        if (!hidKeyboard.heldKeyContains(keys[i])) ++prospective;
      }
      if (prospective > 6) return "too many keys";
      if (!validateOnly) {
        String err;
        if (!hidKeyboard.keysDown(addModifier, keys, keyCount, &err)) {
          return err == "too many keys" ? "bad args" : "send failed";
        }
      }
      return "";
    }
    if (!validateOnly) {
      bool all = (kn == 1);
      if (!hidKeyboard.keysUp(rmModifier, keys, keyCount, all)) return "send failed";
    }
    return "";
  }

  return "unknown action";
}

static String handleReset() {
  if (!hidKeyboard.releaseAll()) return "ERR key send";
  liftPointer();
  return "OK RESET";
}

static String handleLine(String line) {
  line.trim();
  if (line.isEmpty()) return "ERR empty";

  int sp = line.indexOf(' ');
  String cmd0 = (sp < 0) ? line : line.substring(0, sp);
  String cmdUpper = cmd0;
  cmdUpper.toUpperCase();

  if (cmdUpper == "TYPE") {
    if (sp < 0) return "ERR bad args";
    int start = sp + 1;
    while (start < static_cast<int>(line.length()) && line.charAt(start) == ' ') start++;
    String text = line.substring(start);
    if (text.isEmpty()) return "ERR bad args";
    for (unsigned i = 0; i < text.length(); ++i) {
      if (!typeAsciiChar(text.charAt(i))) {
        return String("ERR unsupported char at ") + i;
      }
    }
    return String("OK TYPE ") + text.length();
  }

  if (cmdUpper == "SAVE_MACRO") {
    if (sp < 0) return "ERR bad args";
    int nameStart = sp + 1;
    while (nameStart < static_cast<int>(line.length()) && line.charAt(nameStart) == ' ') nameStart++;
    int nameEnd = line.indexOf(' ', nameStart);
    if (nameEnd < 0) return "ERR macro name";
    String name = line.substring(nameStart, nameEnd);
    name.trim();
    if (!validMacroName(name)) return "ERR macro name";
    int bodyStart = nameEnd + 1;
    while (bodyStart < static_cast<int>(line.length()) && line.charAt(bodyStart) == ' ') bodyStart++;
    String body = line.substring(bodyStart);
    body.trim();
    if (body.isEmpty()) return "ERR bad args";
    int slot = macroFindByName(name);
    if (slot < 0) slot = macroFindFreeSlot();
    if (slot < 0) return "ERR macro storage full";
    String packed = name + String(kMacroRecordSep) + body;
    if (macroPrefs.putString(macroSlotKey(slot).c_str(), packed.c_str()) == 0) {
      return "ERR nvs";
    }
    macroCache[slot].used = true;
    macroCache[slot].name = name;
    macroCache[slot].body = body;
    return String("OK SAVE_MACRO ") + name;
  }

  if (cmdUpper == "DELETE_MACRO") {
    if (sp < 0) return "ERR macro name";
    String name = line.substring(sp + 1);
    name.trim();
    if (!validMacroName(name)) return "ERR macro name";
    int slot = macroFindByName(name);
    if (slot < 0) return "ERR macro not found";
    if (!macroPrefs.remove(macroSlotKey(slot).c_str())) return "ERR nvs";
    macroCache[slot].used = false;
    macroCache[slot].name = "";
    macroCache[slot].body = "";
    return String("OK DELETE_MACRO ") + name;
  }

  if (cmdUpper == "LOAD_MACRO") {
    if (sp < 0) return "ERR macro name";
    String name = line.substring(sp + 1);
    name.trim();
    if (!validMacroName(name)) return "ERR macro name";
    int slot = macroFindByName(name);
    if (slot < 0) return "ERR macro not found";
    return runMacroBody(macroCache[slot].body);
  }

  if (cmdUpper == "LIST_MACROS") {
    int count = 0;
    String names;
    for (int i = 0; i < kMaxMacroSlots; ++i) {
      if (!macroCache[i].used) continue;
      if (count > 0) names += " ";
      names += macroCache[i].name;
      ++count;
    }
    return String("OK LIST_MACROS ") + count + (names.isEmpty() ? "" : String(" ") + names);
  }

  if (cmdUpper == "MACRO") {
    if (sp < 0) return "ERR bad args";
    int start = sp + 1;
    while (start < static_cast<int>(line.length()) && line.charAt(start) == ' ') start++;
    String rest = line.substring(start);
    if (rest.indexOf(',') < 0) {
      String token = rest;
      token.trim();
      int slot = macroFindByName(token);
      if (slot >= 0) return runMacroBody(macroCache[slot].body);
      if (isKnownActionName(token)) return runMacroBody(token);
      return "ERR macro not found";
    }
    return runMacroBody(rest);
  }

  if (cmdUpper == "WAIT") return "ERR unknown command";

  if (cmdUpper == "RESET") {
    String resetTail = (sp < 0) ? "" : line.substring(sp + 1);
    resetTail.trim();
    if (!resetTail.isEmpty()) return "ERR bad args";
    return handleReset();
  }

  String cmd = cmdUpper;
  const int maxParts = 8;
  String parts[maxParts];
  int n = splitSpaces(line, parts, maxParts);

  if (cmd == "DESKTOP" && n == 3) {
    bool ok1 = false, ok2 = false;
    long w = 0, h = 0;
    ok1 = asInt(parts[1], &w);
    ok2 = asInt(parts[2], &h);
    if (!ok1 || !ok2 || w < 2 || h < 2 || w > 65535 || h > 65535) return "ERR bad desktop";
    desktopW = static_cast<uint16_t>(w);
    desktopH = static_cast<uint16_t>(h);
    return String("OK DESKTOP ") + desktopW + "x" + desktopH;
  }
  if (cmd == "PING") return "OK PONG";
  if (cmd == "HELP") {
    return "OK MOVE x y | CLICK x y | DOWN x y | UP x y | DRAG x y | RMOVE dx dy | "
           "BUTTONS x y mask | LIFT | RESET | DESKTOP w h | KEY name | KDOWN key [key ...] | "
           "KUP [key ...] | TYPE text | MACRO actions | SAVE_MACRO name body | LOAD_MACRO name | "
           "LIST_MACROS | DELETE_MACRO name | PING";
  }
  if (cmd == "INFO") {
    return String("OK ESP32-S3 digitizer+keyboard-vdesk desktop=") + desktopW + "x" + desktopH;
  }

  String act = performAction(line, false, false);
  if (act == "unknown action") {
    if (cmd == "KEY") return "ERR unknown key";
    return "ERR unknown command";
  }
  if (act == "bad args") return "ERR bad args";
  if (act == "too many keys") return "ERR too many keys";
  if (act == "send failed") return "ERR key send";

  if (cmd == "MOVE" || cmd == "MV") return "OK MOVE";
  if (cmd == "CLICK" || cmd == "TAP") return "OK CLICK";
  if (cmd == "DOWN") return "OK DOWN";
  if (cmd == "UP") return "OK UP";
  if (cmd == "DRAG") return "OK DRAG";
  if (cmd == "RMOVE") return "OK RMOVE";
  if (cmd == "BUTTONS") return "OK BUTTONS";
  if (cmd == "LIFT") return "OK LIFT";
  if (cmd == "KEY") return String("OK KEY ") + parts[1];
  if (cmd == "KDOWN") return "OK KDOWN";
  if (cmd == "KUP") return "OK KUP";

  return "ERR unknown command";
}

void setup() {
  absPointer.begin();
  hidKeyboard.begin();
  macroPrefs.begin("macros", false);
  macroLoadAll();

  Serial.begin(115200);

  for (int i = 0; i < 50 && !USB; ++i) delay(100);
  delay(500);

  sendPointer(desktopW / 100, desktopH / 100, 0);

  reply("OK READY ESP32-S3 digitizer+keyboard-vdesk");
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