# Phone Deck for Raspberry Pi Pico 2 W
# The Pico makes its own Wi-Fi network for your iPhone and acts as a USB keyboard for the computer.
# Settings (Wi-Fi name/password, PIN, keyboard layout) are in settings.toml.
import json
import os
import time

import deck_core

VERSION = "1.0"
ROOT = "/"  # where config.json and index.html live (the CIRCUITPY drive)


def setting(name, default):
    v = os.getenv(name)
    return default if v in (None, "") else str(v)


WIFI_NAME = setting("DECK_WIFI_NAME", "PhoneDeck")
WIFI_PASSWORD = setting("DECK_WIFI_PASSWORD", "change-me-please")
PIN = setting("DECK_PIN", "")
LAYOUT = setting("DECK_LAYOUT", "uk")
OS_NAME = setting("DECK_OS", "windows")

# ------------------------------------------------------------------ hardware ---
try:
    import usb_hid
    import wifi
    import socketpool
    import microcontroller
    import board
    import digitalio
    HARDWARE = True
except ImportError:  # running on a normal computer for testing
    HARDWARE = False


def find_device(page, usage):
    for d in usb_hid.devices:
        if d.usage_page == page and d.usage == usage:
            return d
    return None


if HARDWARE:
    _kbd = find_device(0x01, 0x06)
    _media = find_device(0x0C, 0x01)
    _mice = [d for d in usb_hid.devices if d.usage_page == 0x01 and d.usage == 0x02]
    _mouse = _mice[0] if _mice else None                     # needs the new boot.py (unplug and replug once)
    _pointer = _mice[1] if len(_mice) > 1 else None          # absolute pointer for the Air mouse

    def send_pointer(report):
        if not _pointer:
            raise ValueError("No Air mouse pointer yet: copy the new boot.py onto the Pico, then unplug and replug it")
        _pointer.send_report(report)

    def send_mouse(report):
        if not _mouse:
            raise ValueError("No mouse yet: copy the new boot.py onto the Pico, then unplug and replug it")
        _mouse.send_report(report)

    def send_kbd(report):
        _kbd.send_report(report)

    def send_media(report):
        if _media:
            _media.send_report(report)

    _led = digitalio.DigitalInOut(board.LED)
    _led.direction = digitalio.Direction.OUTPUT

    def led(action):
        if action == "on":
            _led.value = True
        elif action == "off":
            _led.value = False
        elif action == "blink":
            for _ in range(6):
                _led.value = not _led.value
                time.sleep(0.15)
        else:
            _led.value = not _led.value
else:
    send_kbd = send_media = send_mouse = send_pointer = led = None  # replaced by the test harness

# -------------------------------------------------------------------- config ---
def load_config():
    try:
        with open(ROOT + "config.json") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"layout": "folders", "profiles": []}


def save_config(text):
    cfg = json.loads(text)
    if not isinstance(cfg, dict) or not isinstance(cfg.get("profiles"), list):
        raise ValueError("That isn't a deck config (no profiles)")
    with open(ROOT + "config.tmp", "w") as f:
        f.write(text)
    try:
        os.remove(ROOT + "config.json")
    except OSError:
        pass
    os.rename(ROOT + "config.tmp", ROOT + "config.json")
    return cfg


def drive_visible():
    return "usb_drive_on" in os.listdir(ROOT)


# -------------------------------------------------------------------- http ---
STATUS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 413: "Too Large"}


def respond(conn, code, body, ctype="application/json"):
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = ("HTTP/1.1 %d %s\r\nContent-Type: %s; charset=utf-8\r\nContent-Length: %d\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % (code, STATUS.get(code, "OK"), ctype, len(body)))
    send_all(conn, head.encode() + body)


def send_all(conn, data):
    view = memoryview(data)
    while len(view):
        try:
            n = conn.send(view)
        except OSError as e:
            if no_data(e):  # EAGAIN / TLS busy
                time.sleep(0.002)
                continue
            raise
        if n is None:
            n = 0
        view = view[n:]


def no_data(e):
    """True for 'nothing to read/write yet' errors (non-blocking sockets, TLS)."""
    code = getattr(e, "errno", None)
    if code is None and getattr(e, "args", None):
        code = e.args[0]
    return (code in (11, 35, 110, 116, -26880, -26752) or "timed out" in str(e)
            or "Want" in type(e).__name__)  # (CPython's ssl.SSLWantReadError, for testing on a PC)


def send_file(conn, path, ctype):
    size = os.stat(path)[6]
    if ctype.startswith("text/") or ctype.endswith("json"):
        ctype += "; charset=utf-8"
    head = ("HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Cache-Control: no-cache\r\nConnection: close\r\n\r\n" % (ctype, size))
    send_all(conn, head.encode())
    buf = bytearray(2048)
    with open(path, "rb") as f:
        while True:
            n = f.readinto(buf)
            if not n:
                break
            send_all(conn, memoryview(buf)[:n])


def read_request(conn, limit=96 * 1024):
    buf = bytearray(1024)
    data = b""
    while b"\r\n\r\n" not in data:
        n = conn.recv_into(buf)
        if not n:
            break
        data += bytes(buf[:n])
        if len(data) > 8192 and b"\r\n\r\n" not in data:
            raise ValueError("Headers too long")
    cut = data.find(b"\r\n\r\n")
    if cut < 0:
        raise ValueError("Incomplete request")
    head, body = data[:cut], data[cut + 4:]
    lines = head.decode("utf-8").split("\r\n")
    method, target = lines[0].split(" ")[0:2]
    headers = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        headers[k.strip().lower()] = v.strip()
    length = int(headers.get("content-length", "0") or 0)
    if length > limit:
        raise ValueError("Too large")
    while len(body) < length:
        n = conn.recv_into(buf)
        if not n:
            break
        body += bytes(buf[:n])
    path, _, query = target.partition("?")
    params = {}
    for part in query.split("&"):
        if part:
            k, _, v = part.partition("=")
            params[deck_core.url_decode(k)] = deck_core.url_decode(v)
    return method, path, params, body, headers


# ------------------------------------------------------------- websocket ---
# The Mouse pad and Air mouse keep one connection open and stream moves through it (much less lag
# than one web request per move).
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _sha1(data):
    try:
        import hashlib
        return hashlib.new("sha1", data).digest()
    except Exception:
        pass
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    n = len(data) * 8
    data = bytes(data) + b"\x80" + bytes((55 - len(data)) % 64) + bytes((n >> (8 * i)) & 0xFF for i in range(7, -1, -1))
    rol = lambda x, k: ((x << k) | (x >> (32 - k))) & 0xFFFFFFFF
    for c in range(0, len(data), 64):
        w = [(data[c + 4 * i] << 24) | (data[c + 4 * i + 1] << 16) | (data[c + 4 * i + 2] << 8) | data[c + 4 * i + 3]
             for i in range(16)]
        for i in range(16, 80):
            w.append(rol(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1))
        a, b, c2, d, e = h
        for i in range(80):
            if i < 20:
                f, k = (b & c2) | (~b & d), 0x5A827999
            elif i < 40:
                f, k = b ^ c2 ^ d, 0x6ED9EBA1
            elif i < 60:
                f, k = (b & c2) | (b & d) | (c2 & d), 0x8F1BBCDC
            else:
                f, k = b ^ c2 ^ d, 0xCA62C1D6
            a, b, c2, d, e = (rol(a, 5) + f + e + k + w[i]) & 0xFFFFFFFF, a, rol(b, 30), c2, d
        h = [(x + y) & 0xFFFFFFFF for x, y in zip(h, (a, b, c2, d, e))]
    return b"".join(bytes(((x >> 24) & 255, (x >> 16) & 255, (x >> 8) & 255, x & 255)) for x in h)


def ws_accept(key):
    import binascii
    return binascii.b2a_base64(_sha1((key + WS_GUID).encode())).decode().strip()


class WsConn:
    """One open WebSocket. poll() = non-blocking (Pico), run_blocking() = own thread (Zero)."""

    def __init__(self, conn, deck):
        self.conn, self.deck = conn, deck
        self.buf = b""
        self.rbuf = bytearray(512)
        self.closed = False

    def _recv(self):
        try:
            n = self.conn.recv_into(self.rbuf)
        except OSError as e:
            if not no_data(e):
                self.closed = True
            return None
        if not n:
            self.closed = True
            return None
        return bytes(self.rbuf[:n])

    def poll(self):
        did = False
        for _ in range(16):
            d = self._recv()
            if not d:
                break
            self.buf += d
            did = True
        if did:
            self._frames()
        return did

    def run_blocking(self):
        while not self.closed:
            d = self._recv()
            if d:
                self.buf += d
                self._frames()

    def _frames(self):
        while len(self.buf) >= 2 and not self.closed:
            b0, b1 = self.buf[0], self.buf[1]
            op, ln, i = b0 & 0x0F, b1 & 0x7F, 2
            if ln == 126:
                if len(self.buf) < 4:
                    return
                ln, i = (self.buf[2] << 8) | self.buf[3], 4
            if ln > 16384 or not b1 & 0x80:  # too big, or not masked: not a browser
                self.closed = True
                return
            if len(self.buf) < i + 4 + ln:
                return
            mask = self.buf[i:i + 4]
            data = bytearray(self.buf[i + 4:i + 4 + ln])
            for k in range(ln):
                data[k] ^= mask[k & 3]
            self.buf = self.buf[i + 4 + ln:]
            if op == 8:
                self.send(b"", 8)
                self.closed = True
            elif op == 9:
                self.send(bytes(data), 10)
            elif op in (1, 2):
                self.deck.ws_message(self, bytes(data))

    def send(self, data, op=1):
        if isinstance(data, str):
            data = data.encode()
        n = len(data)
        head = bytes((0x80 | op, n)) if n < 126 else bytes((0x80 | op, 126, n >> 8, n & 255))
        try:
            send_all(self.conn, head + data)
        except Exception:
            self.closed = True

    def close(self):
        self.closed = True
        try:
            self.conn.close()
        except Exception:
            pass


SETTINGS_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Deck settings</title>
<style>body{margin:0;background:#04060b;color:#d8f6ff;font:16px/1.5 system-ui,sans-serif;padding:20px}
h1{font-size:22px;color:#fff;margin:0 0 4px}h2{font-size:15px;color:#00e5ff;letter-spacing:.1em;text-transform:uppercase;margin:26px 0 8px}
p{color:#8fa6b8;margin:6px 0}input,textarea{width:100%;box-sizing:border-box;font:16px system-ui;padding:10px;border-radius:10px;
border:1px solid #00e5ff66;background:#070b14;color:#e8fbff}textarea{height:200px;font:12px ui-monospace,monospace}
button{font:600 15px system-ui;padding:12px 16px;margin:10px 8px 0 0;border-radius:10px;border:1px solid #00e5ff;background:#0b1a2c;color:#e8fbff}
a{color:#7fefff}#msg{min-height:1.5em;color:#3dffa0;font-weight:600}#msg.bad{color:#ff6b8b}</style></head><body>
<h1>Deck settings</h1><p><a href="/">&lsaquo; Back to the deck</a></p>
<h2>PIN</h2><input id="pin" type="password" inputmode="numeric" autocomplete="off" placeholder="The DECK_PIN from settings.toml">
<h2>Edit buttons</h2><p><a href="/editor">Open the button editor</a> to change buttons right here on the phone.</p>
<p>Or paste a config.json copied from the online designer:</p>
<textarea id="cfg" placeholder="Paste config.json here"></textarea><button id="save">Save buttons</button>
<h2>USB drive</h2><p>%DRIVE%</p><button id="drive">Show the USB drive next time it's plugged in</button>
<h2>Info</h2><p>Layout: %LAYOUT% &middot; System: %OS% &middot; Version %VERSION%</p><p id="msg"></p>
<script>
const msg=(t,bad)=>{const m=document.getElementById('msg');m.textContent=t;m.className=bad?'bad':''};
async function post(url,body){try{const r=await fetch(url,{method:'POST',body:JSON.stringify(body)});const j=await r.json();
 msg(j.ok?(j.message||'Saved'):(j.error||'Failed'),!j.ok);return j.ok}catch(e){msg('Lost connection to the deck',true)}}
document.getElementById('save').onclick=()=>post('/settings',{pin:document.getElementById('pin').value,config:document.getElementById('cfg').value});
document.getElementById('drive').onclick=()=>post('/usbdrive',{pin:document.getElementById('pin').value});
</script></body></html>"""


def settings_page():
    drive = ("The USB drive is ON (setup mode): buttons can only be changed by copying config.json onto it. "
             "Delete the file usb_drive_on from the drive to switch to work mode." if drive_visible() else
             "The USB drive is hidden (work mode): the computer only sees a keyboard.")
    return (SETTINGS_PAGE.replace("%DRIVE%", drive).replace("%LAYOUT%", LAYOUT.upper())
            .replace("%OS%", OS_NAME).replace("%VERSION%", VERSION))


DEVICE = "Pico"  # shown in the phone editor ("Save to Pico"); the Zero sets "Zero"

# Air mouse HTTPS: shown on the phone when the secure page doesn't open.
TLS_STATE = {"status": "off", "error": ""}

# What the deck page shows. The Zero changes "tracker" (it can do HTTPS for the Air mouse).
FEATURES = {"files": False, "keyboard": True, "stats": False, "settings": True, "editor": True,
            "weather": False, "mouse": True, "led": True, "tracker": False, "zig": False}
ZIG_PORT = 50000  # UDP port ZIG SIM sends to


class CalFile:
    """Remembers the ZIG SIM calibration (only possible in work mode, when the Pico can write)."""

    def load(self):
        try:
            with open(ROOT + "zig_cal.json") as f:
                c = json.load(f)
            return c if c.get("ys") and c.get("ps") else None
        except (OSError, ValueError):
            return None

    def save(self, cal):
        try:
            with open(ROOT + "zig_cal.json", "w") as f:
                json.dump(cal, f)
        except OSError:
            pass


class Deck:
    def __init__(self, kb, led_fn=None, mouse=None, zig=None):
        self.kb = kb
        self.led = led_fn
        self.mouse = mouse
        self.zig = zig
        self.cfg = load_config()
        self.reset_requested = False

    def ws_message(self, ws, data):
        try:
            msg = json.loads(data)
            if not self.mouse:
                raise ValueError("No mouse on this deck")
            self.mouse.ops(msg.get("ops") or [])
        except OSError as e:
            ws.send(json.dumps({"error": "The computer isn't ready - is the deck plugged in?"
                                if getattr(e, "errno", None) == 19 else "Error: " + str(e)}))
        except Exception as e:
            ws.send(json.dumps({"error": str(e)}))

    def handle(self, conn):
        try:
            method, path, params, body, headers = read_request(conn)
        except Exception as e:
            return respond(conn, 400, json.dumps({"ok": False, "error": str(e)}))
        if path == "/ws":
            key = headers.get("sec-websocket-key")
            if not key or "websocket" not in headers.get("upgrade", "").lower():
                return respond(conn, 400, json.dumps({"ok": False, "error": "WebSocket only"}))
            send_all(conn, ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                            "Sec-WebSocket-Accept: %s\r\n\r\n" % ws_accept(key)).encode())
            return WsConn(conn, self)
        if path in ("/", "/index.html"):
            return send_file(conn, ROOT + "index.html", "text/html")
        if path == "/editor":
            return send_file(conn, ROOT + "editor.html", "text/html")
        if path == "/config" and method == "GET":
            return send_file(conn, ROOT + "config.json", "application/json")
        if path == "/pico-info":
            return respond(conn, 200, json.dumps({"pico": True, "device": DEVICE, "version": VERSION, "layout": LAYOUT, "os": OS_NAME,
                                                  "drive": drive_visible(), "https": TLS_STATE["status"],
                                                  "https_error": TLS_STATE["error"]}))
        if path in ("/air", "/deck-ca.crt"):  # Air mouse page + its certificate: only on the Zero
            name, ctype = ("air.html", "text/html") if path == "/air" else ("certs/ca.der", "application/x-x509-ca-cert")
            try:
                os.stat(ROOT + name)
            except OSError:
                return respond(conn, 404, json.dumps({"ok": False, "error": "The Air mouse isn't available on this deck"}))
            return send_file(conn, ROOT + name, ctype)
        if path == "/zig" and method == "GET":
            if not self.zig:
                return respond(conn, 404, json.dumps({"ok": False, "error": "No ZIG SIM Air mouse on this deck"}))
            s = self.zig.status(time.monotonic())
            s.update({"ok": True, "port": ZIG_PORT})
            return respond(conn, 200, json.dumps(s))
        if path == "/settings" and method == "GET":
            return respond(conn, 200, settings_page(), "text/html")
        if path == "/hotspot-detect.html":
            return respond(conn, 200, "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>", "text/html")
        if path == "/buttons":
            return respond(conn, 200, json.dumps({
                "ok": True, "profiles": deck_core.public_profiles(self.cfg),
                "layout": self.cfg.get("layout", "folders"),
                "screensaver": self.cfg.get("screensaver", {}),
                "features": FEATURES}))
        if path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/icon-192.png", "/favicon.ico"):
            name = "icon-192.png" if path in ("/icon-192.png", "/favicon.ico") else "apple-touch-icon.png"
            return send_file(conn, ROOT + name, "image/png")
        if path == "/manifest.webmanifest":
            return respond(conn, 200, json.dumps({"name": "Phone Deck", "short_name": "Deck", "display": "standalone",
                                                  "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"}],
                                                  "orientation": "any", "background_color": "#04060b"}),
                           "application/manifest+json")
        if method != "POST":
            return respond(conn, 404, json.dumps({"ok": False, "error": "Not found"}))
        try:
            msg = json.loads(body) if body else {}
        except ValueError:
            msg = {}
        try:
            if path.startswith("/press/"):
                parts = path.split("/")
                button = self.cfg["profiles"][int(parts[2])]["buttons"][int(parts[3])]
                note = deck_core.run_button(self.kb, button, self.led)
                return respond(conn, 200, json.dumps({"ok": True, "output": note} if note else {"ok": True}))
            if path == "/mouse":
                if not self.mouse:
                    raise ValueError("No mouse on this deck")
                self.mouse.ops(msg.get("ops") or [])
                return respond(conn, 200, json.dumps({"ok": True}))
            if path == "/zig":
                if not self.zig:
                    raise ValueError("No ZIG SIM Air mouse on this deck")
                act = msg.get("action")
                if act == "calibrate":
                    self.zig.start_calibration()
                elif act == "recentre":
                    self.zig.recentre()
                elif act in ("pause", "resume"):
                    self.zig.paused = act == "pause"
                return respond(conn, 200, json.dumps({"ok": True}))
            if path == "/led":
                if not self.led:
                    raise ValueError("No LED on this deck")
                self.led(msg.get("action") or "toggle")
                return respond(conn, 200, json.dumps({"ok": True}))
            if path == "/type":
                note = deck_core.remote_type(self.kb, msg)
                return respond(conn, 200, json.dumps({"ok": True, "output": note} if note else {"ok": True}))
            if path in ("/settings", "/usbdrive"):
                if not PIN or msg.get("pin") != PIN:
                    return respond(conn, 403, json.dumps({"ok": False, "error": "Wrong PIN"}))
                if path == "/settings":
                    if drive_visible():
                        raise ValueError("The USB drive is on, so the Pico can't save. Copy config.json onto the drive instead.")
                    self.cfg = save_config(msg.get("config") or "")
                    return respond(conn, 200, json.dumps({"ok": True, "message": "Saved - go back to the deck to see your buttons"}))
                with open(ROOT + "usb_drive_on", "w") as f:
                    f.write("Delete this file to hide the USB drive (work mode).\n")
                self.reset_requested = True
                return respond(conn, 200, json.dumps({"ok": True, "message": "Done. Unplug the Pico and plug it into your home PC: the drive will appear."}))
        except OSError as e:
            if getattr(e, "errno", None) == 19:  # ENODEV - USB not ready
                return respond(conn, 200, json.dumps({"ok": False, "error": "The computer isn't ready - is the deck plugged in?"}))
            return respond(conn, 200, json.dumps({"ok": False, "error": "Error: " + str(e)}))
        except Exception as e:
            return respond(conn, 200, json.dumps({"ok": False, "error": str(e)}))
        return respond(conn, 404, json.dumps({"ok": False, "error": "Not found"}))


def listen(pool, port):
    s = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
    try:
        s.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
    except Exception:
        pass
    s.bind(("0.0.0.0", port))
    s.listen(4)
    s.setblocking(False)
    return s


def serve(pool, deck, port=80, tls=None, tls_port=443):
    """One loop for everything: web requests (HTTP, and HTTPS for the Air mouse) plus open mouse WebSockets."""
    listeners = [(listen(pool, port), None)]
    if tls:
        listeners.append((listen(pool, tls_port), tls))
    sockets = []
    udp, ubuf = None, bytearray(2048)
    if getattr(deck, "zig", None):
        try:
            udp = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
            udp.bind(("0.0.0.0", ZIG_PORT))
            udp.setblocking(False)
        except Exception as e:
            print("ZIG SIM port not opened:", e)
            udp = None
    while True:
        busy = False
        for _ in range(8 if udp else 0):  # ZIG SIM motion packets
            try:
                n, _addr = udp.recvfrom_into(ubuf)
            except OSError:
                break
            busy = True
            try:
                deck.zig.packet(bytes(ubuf[:n]), time.monotonic())
            except Exception as e:
                deck.zig.error = str(e)
        for srv, ctx in listeners:
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            busy = True
            ws = None
            try:
                conn.settimeout(5)
                if ctx:
                    conn = ctx.wrap_socket(conn, server_side=True)
                ws = deck.handle(conn)
            except Exception as e:
                print("request failed:", e)
                if ctx:
                    TLS_STATE["error"] = "secure connection failed: %s" % (e,)
            if isinstance(ws, WsConn):
                try:
                    conn.setblocking(False)
                except Exception:
                    conn.settimeout(0)
                sockets.append(ws)
                while len(sockets) > 2:  # the Pico has few sockets: keep the newest
                    sockets.pop(0).close()
            else:
                try:
                    conn.close()
                except Exception:
                    pass
        for ws in sockets[:]:
            if ws.poll():
                busy = True
            if ws.closed:
                ws.close()
                sockets.remove(ws)
        if deck.reset_requested and HARDWARE:
            time.sleep(0.5)
            microcontroller.reset()
        if not busy:
            time.sleep(0.001)


def main():
    kb = deck_core.Keyboard(send_kbd, send_media, time.sleep, LAYOUT, OS_NAME)
    mouse = deck_core.Mouse(send_mouse, time.sleep, send_pointer)
    deck = Deck(kb, led, mouse, deck_core.ZigAir(mouse, led, CalFile()))
    FEATURES["zig"] = True
    wifi.radio.start_ap(ssid=WIFI_NAME, password=WIFI_PASSWORD)
    tls = None
    try:  # Air mouse: needs certs/ made on the PC with make_cert.py (experimental on the Pico)
        os.stat(ROOT + "certs/server.crt")
        import ssl
        tls = ssl.create_default_context()
        tls.load_cert_chain(ROOT + "certs/server.crt", ROOT + "certs/server.key")
        FEATURES["tracker"] = 443
        TLS_STATE["status"] = "on"
    except Exception as e:
        tls = None
        TLS_STATE["status"], TLS_STATE["error"] = "off", "HTTPS not started: %s" % (e,)
        print("Air mouse off (no HTTPS):", e)
    print("Phone Deck ready. Join Wi-Fi", WIFI_NAME, "then open http://%s" % wifi.radio.ipv4_address_ap)
    led("blink")
    led("off")
    serve(socketpool.SocketPool(wifi.radio), deck, 80, tls)


if HARDWARE:
    main()
