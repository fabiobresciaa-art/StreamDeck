# Phone Deck for Raspberry Pi Pico 2 W - keyboard logic (no hardware here, so it can be tested anywhere)
# Works on CircuitPython and normal Python.

CTRL, SHIFT, ALT, GUI, ALTGR = 0x01, 0x02, 0x04, 0x08, 0x40

LETTERS = "abcdefghijklmnopqrstuvwxyz"

NAMED = {
    "enter": 0x28, "return": 0x28, "esc": 0x29, "escape": 0x29, "backspace": 0x2A, "tab": 0x2B,
    "space": 0x2C, "capslock": 0x39, "printscreen": 0x46, "scrolllock": 0x47, "pause": 0x48,
    "insert": 0x49, "home": 0x4A, "pageup": 0x4B, "page_up": 0x4B, "delete": 0x4C, "del": 0x4C,
    "end": 0x4D, "pagedown": 0x4E, "page_down": 0x4E,
    "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52, "menu": 0x65,
}
for _i in range(12):
    NAMED["f" + str(_i + 1)] = 0x3A + _i
for _i in range(12):
    NAMED["f" + str(_i + 13)] = 0x68 + _i

MODIFIERS = {"ctrl": CTRL, "control": CTRL, "shift": SHIFT, "alt": ALT, "option": ALT, "alt_r": ALTGR, "ralt": ALTGR,
             "cmd": GUI, "win": GUI, "windows": GUI, "super": GUI, "gui": GUI, "altgr": ALTGR}

MEDIA = {"mute": 0xE2, "volume_up": 0xE9, "volume_down": 0xEA, "play_pause": 0xCD,
         "next": 0xB5, "previous": 0xB6, "stop": 0xB7}


def _base():
    """Characters that are the same on US, UK and Italian keyboards."""
    m = {" ": (0x2C, 0), "\n": (0x28, 0), "\t": (0x2B, 0)}
    for i, c in enumerate(LETTERS):
        m[c] = (0x04 + i, 0)
        m[c.upper()] = (0x04 + i, SHIFT)
    for i, c in enumerate("1234567890"):
        m[c] = (0x1E + i, 0)
    return m


def _us():
    m = _base()
    for i, c in enumerate("!@#$%^&*()"):
        m[c] = (0x1E + i, SHIFT)
    pairs = [(0x2D, "-_"), (0x2E, "=+"), (0x2F, "[{"), (0x30, "]}"), (0x31, "\\|"), (0x33, ";:"),
             (0x34, "'\""), (0x35, "`~"), (0x36, ",<"), (0x37, ".>"), (0x38, "/?")]
    for code, (a, b) in pairs:
        m[a] = (code, 0)
        m[b] = (code, SHIFT)
    return m


def _uk():
    m = _us()
    m['"'] = (0x1F, SHIFT)     # shift 2
    m["£"] = (0x20, SHIFT)     # shift 3
    m["@"] = (0x34, SHIFT)     # shift '
    m["#"] = (0x32, 0)         # key next to Enter
    m["~"] = (0x32, SHIFT)
    m["\\"] = (0x64, 0)        # key next to left Shift
    m["|"] = (0x64, SHIFT)
    m["¬"] = (0x35, SHIFT)
    m["€"] = (0x21, ALTGR)     # AltGr 4
    return m


def _it():
    """Italian (Windows) layout."""
    m = _base()
    for i, c in enumerate('!"£$%&/()='):
        m[c] = (0x1E + i, SHIFT)
    keys = [  # (code, normal, shift, altgr, altgr+shift)
        (0x2D, "'", "?", None, None), (0x2E, "ì", "^", None, None),
        (0x2F, "è", "é", "[", "{"), (0x30, "+", "*", "]", "}"),
        (0x33, "ò", "ç", "@", None), (0x34, "à", "°", "#", None),
        (0x32, "ù", "§", None, None), (0x35, "\\", "|", None, None),
        (0x64, "<", ">", None, None), (0x36, ",", ";", None, None),
        (0x37, ".", ":", None, None), (0x38, "-", "_", None, None),
    ]
    for code, a, b, c, d in keys:
        m[a] = (code, 0)
        m[b] = (code, SHIFT)
        if c:
            m[c] = (code, ALTGR)
        if d:
            m[d] = (code, ALTGR | SHIFT)
    m["€"] = (0x08, ALTGR)  # AltGr E
    return m


LAYOUTS = {"us": _us, "uk": _uk, "it": _it}


def get_layout(name):
    return LAYOUTS.get((name or "uk").lower(), _uk)()


class Keyboard:
    """Turns deck actions into HID reports. `send_kbd(bytes8)` and `send_media(bytes2)` do the USB part;
    `sleep(seconds)` waits. Everything is plain Python so it can be tested without a Pico."""

    def __init__(self, send_kbd, send_media, sleep, layout="uk", os_name="windows", char_delay=0.008):
        self.send_kbd, self.send_media, self.sleep = send_kbd, send_media, sleep
        self.layout = get_layout(layout)
        self.os = (os_name or "windows").lower()
        self.char_delay = char_delay
        self.skipped = []

    # --- low level ---
    def _tap(self, code, mods=0, hold=0):
        r = bytearray(8)
        r[0] = mods
        r[2] = code
        self.send_kbd(bytes(r))
        self.sleep(max(self.char_delay, hold))
        self.send_kbd(bytes(8))
        self.sleep(self.char_delay)

    def media(self, name):
        code = MEDIA[name]
        self.send_media(bytes((code & 0xFF, code >> 8)))
        self.sleep(0.02)
        self.send_media(bytes(2))

    # --- keys and combos ---
    def combo(self, names, hold=0):
        """e.g. ["ctrl", "shift", "m"], ["win", "l"], ["mute"], ["f13"]. "mod" = Ctrl on Windows, Cmd on Mac."""
        names = [n.lower() for n in names]
        if len(names) == 1 and names[0] in MEDIA:
            return self.media(names[0])
        mods, code = 0, 0
        for n in names:
            if n == "mod":
                n = "cmd" if self.os == "mac" else "ctrl"
            if n in MODIFIERS:
                mods |= MODIFIERS[n]
            elif n in NAMED:
                code = NAMED[n]
            elif len(n) == 1 and n in self.layout:
                c, m = self.layout[n]
                code, mods = c, mods | m
            else:
                raise ValueError("Unknown key: " + n)
        if code == 0 and mods == GUI:  # Windows key on its own opens Start
            code = 0xE3
            mods = 0
        self._tap(code, mods, min(float(hold or 0), 10))

    def type(self, text):
        for ch in text:
            if ch == "\r":
                continue
            k = self.layout.get(ch)
            if k is None:
                self.skipped.append(ch)
                continue
            self._tap(k[0], k[1])

    def backspaces(self, n):
        for _ in range(max(0, min(int(n), 500))):
            self._tap(NAMED["backspace"])

    # --- launching things ---
    def run_box(self, text, enter=True):
        """Windows: Win+R, type, Enter. Mac: Spotlight."""
        if self.os == "mac":
            self.combo(["cmd", "space"])
        else:
            self.combo(["win", "r"])
        self.sleep(0.6)
        self.type(text)
        if enter:
            self.sleep(0.1)
            self.combo(["enter"])

    def start_search(self, text):
        """Open Start (or Spotlight), type an app name, press Enter - works for any installed app."""
        if self.os == "mac":
            self.combo(["cmd", "space"])
        else:
            self.combo(["win"])
        self.sleep(0.8)
        self.type(text)
        self.sleep(0.6)
        self.combo(["enter"])


def per_os(value, os_name):
    if isinstance(value, dict):
        return value.get(os_name) or (value.get("linux") if os_name == "windows" else None) or value.get("windows")
    return value


def run_button(kb, button, led=None):
    """Do what a deck button says. Returns a short message for the phone (or None)."""
    kind = button.get("type")
    os_name = kb.os
    if kind == "hotkey":
        keys = per_os(button.get("keys"), os_name) or []
        kb.combo(keys, button.get("hold") or 0)
    elif kind == "open_url":
        kb.run_box(per_os(button.get("target"), os_name) or "")
    elif kind == "open_app":
        target = per_os(button.get("target"), os_name) or ""
        if button.get("search") or os_name == "mac":
            kb.start_search(target)
        else:
            kb.run_box(target)
    elif kind == "command":
        cmd = per_os(button.get("command"), os_name) or ""
        if os_name == "mac":
            raise ValueError("Command buttons need a Windows computer on the Pico")
        cwd = per_os(button.get("cwd"), os_name)
        if cwd:
            cmd = 'cd /d "%s" && %s' % (cwd, cmd)
        keep_open = button.get("window") or button.get("show_output")
        kb.run_box(("cmd /k " if keep_open else "cmd /c ") + cmd)
    elif kind == "type_text":
        kb.type(button.get("text") or "")
        if button.get("enter"):
            kb.combo(["enter"])
    elif kind == "led":
        if led is None:
            raise ValueError("No LED available")
        led(button.get("action", "toggle"))
    elif kind == "stat":
        return None
    elif kind in ("sound", "stop_sounds"):
        raise ValueError("Sounds aren't available on the Pico")
    else:
        raise ValueError("Unknown button type: " + str(kind))
    if kb.skipped:
        missing = "".join(sorted(set(kb.skipped)))
        kb.skipped = []
        return "Couldn't type: " + missing
    return None


class Mouse:
    """Phone mouse pad / Air mouse. send_rel(bytes4) = buttons, dx, dy, wheel (each -127..127);
    send_abs(bytes5) = buttons, x (0..32767), y - only on boards with an absolute pointer (the Zero)."""
    BUTTONS = {"left": 1, "right": 2, "middle": 4}

    def __init__(self, send_rel, sleep, send_abs=None):
        self.send_rel, self.sleep, self.send_abs = send_rel, sleep, send_abs
        self.buttons = 0

    def _rel(self, dx=0, dy=0, wheel=0):
        self.send_rel(bytes((self.buttons, dx & 0xFF, dy & 0xFF, wheel & 0xFF)))

    def move(self, dx, dy):
        dx, dy = max(-4000, min(4000, int(dx))), max(-4000, min(4000, int(dy)))
        while dx or dy:
            sx, sy = max(-127, min(127, dx)), max(-127, min(127, dy))
            self._rel(sx, sy)
            dx -= sx
            dy -= sy

    def scroll(self, n):
        n = max(-50, min(50, int(n)))
        while n:
            s = max(-127, min(127, n))
            self._rel(wheel=s)
            n -= s

    def point(self, x, y):
        if not self.send_abs:
            raise ValueError("This deck can't point at an exact spot (no absolute mouse)")
        x = int(max(0.0, min(1.0, float(x))) * 32767)
        y = int(max(0.0, min(1.0, float(y))) * 32767)
        self.send_abs(bytes((self.buttons, x & 0xFF, x >> 8, y & 0xFF, y >> 8)))

    def ops(self, ops):
        """["m",dx,dy] ["w",n] ["a",x,y] ["c",btn] ["dc",btn] ["d",btn] ["u",btn] - done in order."""
        for op in list(ops)[:300]:
            kind = op[0]
            if kind == "m":
                self.move(op[1], op[2])
            elif kind == "w":
                self.scroll(op[1])
            elif kind == "a":
                self.point(op[1], op[2])
            elif kind in ("c", "dc", "d", "u"):
                bit = self.BUTTONS.get(op[1] if len(op) > 1 else "left", 1)
                if kind == "d":
                    self.buttons |= bit
                    self._rel()
                elif kind == "u":
                    self.buttons &= ~bit
                    self._rel()
                else:
                    for _ in range(2 if kind == "dc" else 1):
                        self.buttons |= bit
                        self._rel()
                        self.sleep(0.02)
                        self.buttons &= ~bit
                        self._rel()
                        self.sleep(0.04)


class ZigAir:
    """Air mouse fed by the ZIG SIM app (UDP + JSON) - no HTTPS needed on the Pico.
    ZIG SIM sends the phone's gravity (which way is down) and gyro (how fast it turns) ~60 times a second.
    Up/down angle comes from gravity, left/right from adding up the turning speed around the vertical axis.
    Touches on ZIG SIM's screen: tap = left click, two-finger tap = right click, hold 1 s = re-centre,
    three-finger tap = calibrate (or the Calibrate button on the deck page)."""

    def __init__(self, mouse, led=None, store=None):
        self.mouse, self.led, self.store = mouse, led, store
        self.cal = store.load() if store else None
        self.mode = "live" if self.cal else "idle"
        self.yaw = 0.0
        self.up = None
        self.last_t = None
        self.tl = None
        self.t_down = None
        self.t_max = 0
        self.held = False
        self.freeze_until = 0
        self.sx = self.sy = 0.5
        self.sent = (-1, -1)
        self.paused = False
        self.packets = 0
        self.last_packet = -100.0
        self.seen = {}
        self.error = ""

    # --- maths ---
    @staticmethod
    def _vec(d):
        try:
            return (float(d["x"]), float(d["y"]), float(d["z"]))
        except Exception:
            return None

    def angles(self):
        """(yaw, pitch_top_edge, pitch_camera_end) in degrees."""
        import math
        u = self.up
        clamp = lambda v: max(-1.0, min(1.0, v))
        return self.yaw, math.degrees(math.asin(clamp(u[1]))), math.degrees(math.asin(clamp(-u[2])))

    @staticmethod
    def _clock(stamp):
        """ZIG SIM timestamp like '2026_12_04_11:25:03.512' -> seconds of the day (None if unknown)."""
        try:
            hms = str(stamp).replace("_", " ").split(" ")[-1].split(":")
            return int(hms[0]) * 3600 + int(hms[1]) * 60 + float(hms[2])
        except Exception:
            return None

    # --- input ---
    def packet(self, data, now):
        import json
        import math
        try:
            msg = json.loads(data)
        except ValueError:
            self.error = "ZIG SIM must send JSON (Settings - Message Format - JSON)"
            return
        sd = msg.get("sensordata") or {}
        self.packets += 1
        self.last_packet = now
        for k in ("gravity", "gyro", "touch", "quaternion"):
            if k in sd:
                self.seen[k] = now
        t = self._clock(msg.get("timestamp"))
        if t is None:
            t = now
        g = self._vec(sd.get("gravity") or {})
        if g:
            n = math.sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]) or 1.0
            self.up = (-g[0] / n, -g[1] / n, -g[2] / n)  # gravity points down, so up is the opposite
        r = self._vec(sd.get("gyro") or {})
        if r and self.up and self.last_t is not None:
            dt = t - self.last_t
            if dt < 0:
                dt += 86400
            if dt < 0.25:
                turn = r[0] * self.up[0] + r[1] * self.up[1] + r[2] * self.up[2]  # rad/s around the vertical
                self.yaw += math.degrees(turn) * dt
        self.last_t = t
        touches = sd.get("touch")
        self._touch(len(touches) if isinstance(touches, list) else (1 if touches else 0), now)
        if self.mode == "live" and self.up and not self.paused:
            self._point(now)

    def _point(self, now):
        c = self.cal
        yaw, pt, pb = self.angles()
        pitch = pt if c["axis"] == "top" else pb
        tx = max(0.0, min(1.0, (yaw - c["y0"]) / c["ys"]))
        ty = max(0.0, min(1.0, (pitch - c["p0"]) / c["ps"]))
        d = abs(tx - self.sx) + abs(ty - self.sy)
        k = min(1.0, 0.3 + d * 8)
        self.sx += (tx - self.sx) * k
        self.sy += (ty - self.sy) * k
        if now < self.freeze_until or self.t_down is not None:
            return  # hold still while a finger is on the screen (clicks land where you pointed)
        if abs(self.sx - self.sent[0]) + abs(self.sy - self.sent[1]) < 0.0008:
            return
        self.sent = (self.sx, self.sy)
        self.mouse.point(self.sx, self.sy)

    def _touch(self, n, now):
        if n and self.t_down is None:
            self.t_down, self.t_max, self.held = now, n, False
        elif n:
            self.t_max = max(self.t_max, n)
            if not self.held and self.t_max == 1 and now - self.t_down > 1.0:
                self.held = True
                self.recentre()
        elif self.t_down is not None:
            quick = now - self.t_down < 0.5
            fingers, self.t_down = self.t_max, None
            self.freeze_until = now + 0.15
            if self.held or not quick:
                return
            if fingers >= 3:
                return self.start_calibration()
            if self.mode in ("cal1", "cal2"):
                return self.set_corner()
            if self.mode == "live":
                self.mouse.ops([["c", "right" if fingers == 2 else "left"]])

    # --- commands ---
    def start_calibration(self):
        self.mode, self.tl = "cal1", None
        if self.led:
            self.led("on")

    def set_corner(self):
        if not self.up:
            self.error = "No gravity data: turn on Gravity and Gyro in ZIG SIM's Sensor tab"
            return
        yaw, pt, pb = self.angles()
        if self.mode == "cal1":
            self.tl = (yaw, pt, pb)
            self.mode = "cal2"
            if self.led:
                self.led("blink")
                self.led("on")
            return
        axis = "top" if abs(self.tl[1]) <= abs(self.tl[2]) else "back"
        p0 = self.tl[1] if axis == "top" else self.tl[2]
        p1 = pt if axis == "top" else pb
        ys, ps = yaw - self.tl[0], p1 - p0
        if abs(ys) < 2 or abs(ps) < 1.5:
            self.error = "The two corners were too close - calibrate again"
            self.mode = "cal1"
            return
        self.cal = {"axis": axis, "y0": self.tl[0], "ys": ys, "p0": p0, "ps": ps}
        self.mode, self.error = "live", ""
        if self.store:
            self.store.save(self.cal)
        if self.led:
            self.led("off")

    def recentre(self):
        """Point at the middle of the screen: shifts the calibration to match."""
        if not self.cal or not self.up:
            return
        yaw, pt, pb = self.angles()
        pitch = pt if self.cal["axis"] == "top" else pb
        self.cal["y0"] = yaw - self.cal["ys"] / 2
        self.cal["p0"] = pitch - self.cal["ps"] / 2
        if self.led:
            self.led("blink")
            self.led("off")

    def status(self, now):
        age = now - self.last_packet
        need = [k for k in ("gravity", "gyro", "touch") if now - self.seen.get(k, -100) > 3]
        return {"receiving": age < 2, "packets": self.packets, "mode": self.mode, "paused": self.paused,
                "calibrated": bool(self.cal), "missing": need if age < 2 else [], "error": self.error}


def remote_type(kb, msg):
    """The phone's Keyboard app: {"backspaces": n, "text": "...", "key": "enter", "combo": ["mod", "c"]}."""
    if msg.get("backspaces"):
        kb.backspaces(msg["backspaces"])
    if msg.get("text"):
        kb.type(msg["text"][:5000])
    if msg.get("key"):
        kb.combo([msg["key"]])
    if msg.get("combo"):
        kb.combo(msg["combo"][:5])
    if kb.skipped:
        missing = "".join(sorted(set(kb.skipped)))
        kb.skipped = []
        return "Couldn't type: " + missing
    return None


def url_decode(s):
    s = s.replace("+", " ")
    out = bytearray()
    i = 0
    b = s.encode("utf-8")
    while i < len(b):
        if b[i] == 37 and i + 2 < len(b):  # '%'
            try:
                out.append(int(b[i + 1:i + 3].decode(), 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(b[i])
        i += 1
    return out.decode("utf-8")


def public_profiles(cfg):
    out = []
    for pr in cfg.get("profiles", []):
        btns = []
        for b in pr.get("buttons", []):
            pb = {"label": b.get("label"), "icon": b.get("icon"), "group": b.get("group"), "color": b.get("color")}
            if b.get("type") == "stat":
                pb["stat"] = b.get("stat", "cpu")
            img = b.get("image")
            if isinstance(img, str) and img.startswith("data:image/"):
                pb["image"] = img
            if b.get("confirm"):
                pb["confirm"] = True
            if b.get("type") in ("sound", "stop_sounds"):
                pb["hidden"] = True
            btns.append(pb)
        out.append({"name": pr.get("name", "Profile"), "icon": pr.get("icon"), "color": pr.get("color"),
                    "sections": pr.get("sections", {}), "buttons": btns})
    return out
