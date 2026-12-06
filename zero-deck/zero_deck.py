#!/usr/bin/env python3
# Phone Deck for Raspberry Pi Zero W / WH / 2 W
#
# The Zero plugs into the laptop with its USB data port and shows up as an ordinary keyboard
# (set up by hid_gadget.py). Your iPhone joins the Zero's own Wi-Fi and opens http://192.168.4.1
#
# This uses the same deck as the Pico (deck_server.py + deck_core.py), with Linux USB gadget
# files (/dev/hidg0, /dev/hidg1) instead of CircuitPython. Only the Python standard library is needed.
import errno
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def read_settings(path):
    """Reads the simple KEY = "value" lines of settings.toml."""
    values = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key, val = key.strip(), val.strip()
                if val.startswith('"'):
                    end = val.find('"', 1)
                    val = val[1:end] if end > 0 else val[1:]
                else:
                    val = val.split("#")[0].strip()
                values[key] = val
    except OSError:
        pass
    return values


SETTINGS = read_settings(os.path.join(HERE, "settings.toml"))
for _k, _v in SETTINGS.items():
    os.environ.setdefault(_k, _v)  # a real environment variable wins (handy for testing)

import deck_core          # noqa: E402
import deck_server as srv  # noqa: E402  (the Pico's code.py - it doesn't start anything on Linux)

srv.ROOT = HERE + "/"
srv.DEVICE = "Zero"
srv.drive_visible = lambda: False  # the Zero has no USB drive, so it can always save new layouts

# The Pico's settings page has a "USB drive" section - not needed on the Zero.
_start = srv.SETTINGS_PAGE.find("<h2>USB drive</h2>")
_end = srv.SETTINGS_PAGE.find("<h2>Info</h2>")
if 0 <= _start < _end:
    srv.SETTINGS_PAGE = srv.SETTINGS_PAGE[:_start] + srv.SETTINGS_PAGE[_end:]
srv.SETTINGS_PAGE = srv.SETTINGS_PAGE.replace("Layout: %LAYOUT%", "Raspberry Pi Zero &middot; Layout: %LAYOUT%")

KEYBOARD_DEV = os.environ.get("DECK_HID_KEYBOARD", "/dev/hidg0")
MEDIA_DEV = os.environ.get("DECK_HID_MEDIA", "/dev/hidg1")
MOUSE_DEV = os.environ.get("DECK_HID_MOUSE", "/dev/hidg2")
POINTER_DEV = os.environ.get("DECK_HID_POINTER", "/dev/hidg3")
PORT = int(os.environ.get("DECK_PORT", "80"))
HTTPS_PORT = int(os.environ.get("DECK_HTTPS_PORT", "443"))  # Air mouse (iPhone motion sensors need HTTPS)


# --------------------------------------------------------------------- USB ---
class HidWriter:
    """Sends one HID report to a gadget file. Never blocks for long if the laptop is off or unplugged."""

    def __init__(self, path):
        self.path = path
        self.fd = None
        self.lock = threading.Lock()

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def __call__(self, report):
        data = bytes(report)
        deadline = time.monotonic() + 1.0
        with self.lock:
            while True:
                try:
                    if self.fd is None:
                        self.fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
                    os.write(self.fd, data)
                    return
                except OSError as e:
                    if e.errno == errno.EAGAIN and time.monotonic() < deadline:
                        time.sleep(0.005)
                        continue
                    self.close()
                    if e.errno in (errno.EAGAIN, errno.ESHUTDOWN, errno.ENODEV, errno.ENOENT,
                                   errno.EPIPE, errno.ENXIO):
                        raise OSError(19, "USB not ready")  # deck_server shows "is the deck plugged in?"
                    raise


# --------------------------------------------------------------------- LED ---
def _find_led():
    for name in ("ACT", "led0"):
        path = "/sys/class/leds/" + name
        if os.path.isdir(path):
            return path
    return None


def _led_inverted():
    v = os.environ.get("DECK_LED_INVERT", "auto").lower()
    if v in ("1", "true", "yes"):
        return True
    if v in ("0", "false", "no"):
        return False
    try:  # the green light on the Zero boards is wired "backwards"
        with open("/proc/device-tree/model") as f:
            return "Zero" in f.read()
    except OSError:
        return False


LED_PATH = _find_led()
LED_INVERT = _led_inverted()
_led_state = [False]


def _led_set(on):
    _led_state[0] = on
    if not LED_PATH:
        return
    try:
        with open(LED_PATH + "/trigger", "w") as f:
            f.write("none")
        with open(LED_PATH + "/brightness", "w") as f:
            f.write("1" if on != LED_INVERT else "0")
    except OSError:
        pass


def led(action):
    if action == "on":
        _led_set(True)
    elif action == "off":
        _led_set(False)
    elif action == "blink":
        for _ in range(6):
            _led_set(not _led_state[0])
            time.sleep(0.15)
    else:
        _led_set(not _led_state[0])


# ------------------------------------------------------------------- https ---
def cert_names():
    ips = {"192.168.4.1", "127.0.0.1"}
    try:
        import subprocess
        ips.update(subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split())
    except Exception:
        pass
    ips = {i for i in ips if i.count(".") == 3}  # IPv4 only
    host = socket.gethostname()
    return sorted(ips), sorted({"localhost", host, host + ".local"})


class Tls:
    """Makes/refreshes the certificate (devcert.py) and wraps connections in TLS."""

    def __init__(self):
        self.ctx, self.at = None, 0

    def context(self):
        import ssl
        if self.ctx is None or time.time() - self.at > 30:
            import devcert
            ips, dns = cert_names()
            folder = os.path.join(HERE, "certs")
            chain, key, ca = devcert.ensure(folder, ips, dns)
            with open(os.path.join(folder, "ca.der"), "wb") as f:  # what /deck-ca.crt hands to the iPhone
                f.write(devcert.ca_der(ca))
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(chain, key)
            self.ctx, self.at = ctx, time.time()
        return self.ctx


# ------------------------------------------------------------------ server ---
def serve(deck, port, tls=None):
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv_sock.bind(("0.0.0.0", port))
    srv_sock.listen(16)

    def one(conn):
        try:
            conn.settimeout(10)
            if tls:
                conn = tls.context().wrap_socket(conn, server_side=True)
            ws = deck.handle(conn)
            if isinstance(ws, srv.WsConn):  # Mouse pad / Air mouse: keep streaming on this thread
                conn.settimeout(None)
                ws.run_blocking()
        except Exception as e:
            print("request failed:", e, flush=True)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    while True:
        conn, _ = srv_sock.accept()
        threading.Thread(target=one, args=(conn,), daemon=True).start()


def main():
    if "--get" in sys.argv:  # used by setup.sh: python3 zero_deck.py --get DECK_WIFI_NAME default
        i = sys.argv.index("--get")
        name = sys.argv[i + 1]
        default = sys.argv[i + 2] if len(sys.argv) > i + 2 else ""
        print(os.environ.get(name) or default)
        return
    kb = deck_core.Keyboard(HidWriter(KEYBOARD_DEV), HidWriter(MEDIA_DEV), time.sleep, srv.LAYOUT, srv.OS_NAME)
    mouse = deck_core.Mouse(HidWriter(MOUSE_DEV), time.sleep, HidWriter(POINTER_DEV))
    deck = srv.Deck(kb, led, mouse)
    if HTTPS_PORT:
        try:
            tls = Tls()
            tls.context()
            threading.Thread(target=serve, args=(deck, HTTPS_PORT, tls), daemon=True).start()
            srv.FEATURES["tracker"] = HTTPS_PORT
        except Exception as e:
            print("Air mouse (HTTPS) not started:", e, flush=True)
    if not srv.PIN:
        print("Warning: DECK_PIN is empty in settings.toml - editing from the phone is switched off.", flush=True)
    if not os.path.exists(KEYBOARD_DEV):
        print("Warning: %s is missing - run hid_gadget.py (setup.sh does this at boot)." % KEYBOARD_DEV, flush=True)
    print("Phone Deck (Zero) ready on port %d - layout %s, %s" % (PORT, srv.LAYOUT, srv.OS_NAME), flush=True)
    led("blink")
    led("off")
    serve(deck, PORT)


if __name__ == "__main__":
    main()
