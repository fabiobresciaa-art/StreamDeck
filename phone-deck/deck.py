#!/usr/bin/env python3
"""
Phone Deck - turn any phone (e.g. an old iPhone) into a Stream Deck.

Run this on your computer, then open the printed address in Safari on the
phone and choose Share -> "Add to Home Screen".

Requires:  pip install pynput pygame-ce psutil
Usage:     python deck.py                 (start the deck in this window)
           python deck.py --wifi          (start in Wi-Fi mode without asking)
           python deck.py --usb           (start in USB mode: iPhone on the cable with Personal Hotspot on)
           python deck.py --qr            (open a window with the QR code for your phone)
           python deck.py --stop          (stop the deck, also when it runs in the background)
           python deck.py --install-startup  (start the deck silently every time you log in)
           python deck.py --remove-startup   (undo that)
           python deck.py --firewall      (Windows: allow the deck through the firewall, once)
           python deck.py --new-token     (make a new security token, e.g. if someone saw your link)
           python deck.py --list-devices  (show audio outputs for the soundboard)
"""
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
TOKEN_PATH = HERE / "token.txt"  # keeps the phone link the same between runs
LOG_PATH = HERE / "deck.log"     # where the background deck writes its messages
TOKEN_IS_NEW = False
OS_NAME = {"Windows": "windows", "Darwin": "mac"}.get(platform.system(), "linux")


# ---------------------------------------------------------------- config ---
def remove_file(path):
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def load_config():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if "profiles" not in cfg:  # older single-profile config
        cfg["profiles"] = [{"name": "Main", "icon": "⭐", "sections": cfg.pop("sections", {}),
                            "buttons": cfg.pop("buttons", [])}]
    for prof in cfg["profiles"]:
        prof.setdefault("sections", {})
        prof.setdefault("buttons", [])
    cfg["token"] = load_token(cfg.get("token"))
    return cfg


SERVER_KEYS = ("token", "port", "https_port")  # set on the PC only; the phone editor never changes these


def editable_config(cfg):
    return {k: v for k, v in cfg.items() if not k.startswith("_") and k not in SERVER_KEYS}


def save_config_from_editor(cfg, new):
    """Saves a layout from the phone editor into config.json, keeping the PC-only settings, and uses it at once."""
    if not isinstance(new, dict) or not isinstance(new.get("profiles"), list) or not new["profiles"]:
        raise ValueError("That layout has no profiles")
    try:
        on_disk = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        on_disk = {}
    merged = dict(on_disk)
    for k, v in new.items():
        if k not in SERVER_KEYS and not k.startswith("_"):
            merged[k] = v
    merged.pop("sections", None)
    merged.pop("buttons", None)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        old = CONFIG_PATH.read_text(encoding="utf-8")
        CONFIG_PATH.with_suffix(".json.bak").write_text(old, encoding="utf-8")  # one step of undo
    except OSError:
        pass
    os.replace(tmp, CONFIG_PATH)
    for k in list(cfg.keys()):  # use it straight away (keep the running token and settings)
        if not k.startswith("_") and k not in SERVER_KEYS:
            del cfg[k]
    for k, v in merged.items():
        if k not in SERVER_KEYS:
            cfg[k] = v
    for prof in cfg["profiles"]:
        prof.setdefault("sections", {})
        prof.setdefault("buttons", [])


def load_token(from_config):
    """One token for good: a token typed into config.json wins; otherwise the one saved in
    token.txt; otherwise a new one is made once and saved. Pasting a new config.json or
    updating the deck never changes it. Run  python deck.py --new-token  to change it."""
    if from_config and from_config != "auto":
        token = from_config.strip()
    elif TOKEN_PATH.exists() and TOKEN_PATH.read_text(encoding="utf-8").strip():
        return TOKEN_PATH.read_text(encoding="utf-8").strip()
    else:
        global TOKEN_IS_NEW
        TOKEN_IS_NEW = True
        token = secrets.token_urlsafe(8)
    try:
        TOKEN_PATH.write_text(token + "\n", encoding="utf-8")
    except OSError:
        pass
    return token


def per_os(value):
    """A config value may be {"windows": ..., "mac": ..., "linux": ...}."""
    if isinstance(value, dict):
        return value.get(OS_NAME)
    return value


# --------------------------------------------------------------- keyboard ---
_keyboard = None


def keyboard():
    global _keyboard
    if _keyboard is None:
        from pynput.keyboard import Controller
        _keyboard = Controller()
    return _keyboard


def to_key(name):
    from pynput.keyboard import Key
    aliases = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt",
               "option": "alt", "cmd": "cmd", "win": "cmd", "super": "cmd",
               "enter": "enter", "esc": "esc", "space": "space", "tab": "tab",
               "mute": "media_volume_mute", "ralt": "alt_r", "volume_up": "media_volume_up",
               "volume_down": "media_volume_down", "play_pause": "media_play_pause",
               "next": "media_next", "previous": "media_previous"}
    n = name.lower()
    if n in aliases:
        return getattr(Key, aliases[n])
    if hasattr(Key, n):          # f1..f24, etc.
        return getattr(Key, n)
    if len(name) == 1:
        return name.lower()
    raise ValueError(f"Unknown key: {name}")


def press_hotkey(keys, hold=0):
    import time
    kb = keyboard()
    resolved = [to_key(k) for k in keys]
    for k in resolved:
        kb.press(k)
    if hold:
        time.sleep(min(float(hold), 10))
    for k in reversed(resolved):
        kb.release(k)


# -------------------------------------------------------------- soundboard ---
_mixer_ready = False
_mixer_lock = threading.Lock()


def init_mixer(cfg):
    global _mixer_ready
    with _mixer_lock:
        if _mixer_ready:
            return
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        device = cfg.get("sound_output_device")
        if device:
            pygame.mixer.init(devicename=device)
        else:
            pygame.mixer.init()
        pygame.mixer.set_num_channels(16)
        _mixer_ready = True


def play_sound(cfg, file):
    init_mixer(cfg)
    import pygame
    path = Path(file)
    if not path.is_absolute():
        path = HERE / path
    if not path.exists():
        raise FileNotFoundError(f"Sound not found: {path}")
    snd = pygame.mixer.Sound(str(path))
    snd.set_volume(float(cfg.get("volume", 0.8)))
    snd.play()


def stop_sounds(cfg):
    if _mixer_ready:
        import pygame
        pygame.mixer.stop()


def list_devices():
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
    import pygame._sdl2.audio as sdl2_audio
    pygame.init()
    names = sdl2_audio.get_audio_device_names(False)
    print("Audio output devices (copy one into config.json -> sound_output_device):")
    for n in names:
        print("  -", n)


# ------------------------------------------------------------ live stats ---
_psutil = None
_gpu_ok = True


def ps():
    global _psutil
    if _psutil is None:
        import psutil
        psutil.cpu_percent(interval=None)  # first call primes the counter
        _psutil = psutil
    return _psutil


def gpu_percent():
    """NVIDIA only (uses nvidia-smi, which comes with the driver)."""
    global _gpu_ok
    if not _gpu_ok:
        return None
    try:
        kw = {"creationflags": 0x08000000} if OS_NAME == "windows" else {}  # no console flash
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3, **kw).stdout
        vals = [float(v) for v in out.split() if v.strip()]
        return max(vals) if vals else None
    except (OSError, ValueError, subprocess.SubprocessError):
        _gpu_ok = False
        return None


def default_disk():
    return os.environ.get("SystemDrive", "C:") + "\\" if OS_NAME == "windows" else "/"


def read_stats(profiles):
    buttons = [b for pr in profiles for b in pr["buttons"]]
    p = ps()
    out = {"cpu": p.cpu_percent(interval=None), "ram": p.virtual_memory().percent}
    if any(b.get("stat") == "gpu" for b in buttons):
        out["gpu"] = gpu_percent()
    disks = {}
    for pi, pr in enumerate(profiles):
        for i, b in enumerate(pr["buttons"]):
            if b.get("type") == "stat" and b.get("stat") == "disk":
                path = b.get("path") or default_disk()
                try:
                    disks[f"{pi}-{i}"] = p.disk_usage(path).percent
                except OSError:
                    disks[f"{pi}-{i}"] = None
    out["disk"] = disks
    return out


# ---------------------------------------------------------------- actions ---
def open_app(target):
    if OS_NAME == "windows":
        # Works with full paths, .exe names on PATH, and URIs like "spotify:"
        subprocess.Popen(f'start "" "{target}"', shell=True)
    elif OS_NAME == "mac":
        if target.endswith(".app") or "/" in target:
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["open", "-a", target])
    else:
        subprocess.Popen([target], start_new_session=True)


def open_url(url):
    if OS_NAME == "windows":
        os.startfile(url)  # handles custom schemes like discord://
    elif OS_NAME == "mac":
        subprocess.Popen(["open", url])
    else:
        subprocess.Popen(["xdg-open", url])


def run_command(button):
    """Runs a command written in config.json. The phone can only pick a button;
    it can never send its own command text."""
    cmd = per_os(button.get("command"))
    if not cmd:
        raise ValueError("No command set for this computer")
    cwd = per_os(button.get("cwd")) or None
    if cwd:
        cwd = os.path.expandvars(os.path.expanduser(cwd))
        if not os.path.isdir(cwd):
            raise FileNotFoundError(f"Folder not found: {cwd}")
    hidden = {"creationflags": 0x08000000} if OS_NAME == "windows" else {}  # no console window
    if button.get("show_output"):
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                           timeout=int(button.get("timeout", 30)), errors="replace", **hidden)
        out = (r.stdout.strip() or r.stderr.strip() or "Done").splitlines()
        text = "\n".join(out[-6:])[-400:]
        if r.returncode != 0:
            raise RuntimeError(text or f"Command failed (exit code {r.returncode})")
        return text
    if OS_NAME == "windows" and button.get("window"):
        hidden = {"creationflags": 0x00000010}  # open in its own console window
    subprocess.Popen(cmd, shell=True, cwd=cwd, start_new_session=OS_NAME != "windows", **hidden)
    return None


PIP_NAMES = {"pynput": "pynput", "pygame": "pygame-ce", "psutil": "psutil"}


def install_hint():
    return f'"{sys.executable}" -m pip install pynput pygame-ce psutil'


def missing_modules():
    import importlib.util
    return [PIP_NAMES[m] for m in PIP_NAMES if importlib.util.find_spec(m) is None]


def run_action(cfg, button):
    try:
        return _run_action(cfg, button)
    except ModuleNotFoundError as e:
        name = PIP_NAMES.get(e.name, e.name)
        raise RuntimeError(f"{name} isn't installed for the Python running the deck "
                           f"(Python {sys.version.split()[0]}). On the computer run: {install_hint()}")


def _run_action(cfg, button):
    kind = button["type"]
    target = per_os(button.get("target"))
    if kind == "open_app":
        open_app(target)
    elif kind == "open_url":
        open_url(target)
    elif kind == "hotkey":
        press_hotkey(per_os(button["keys"]), button.get("hold") or 0)
    elif kind == "sound":
        play_sound(cfg, button["file"])
    elif kind == "stop_sounds":
        stop_sounds(cfg)
    elif kind == "stat":
        pass  # display-only tile
    elif kind == "type_text":
        kb = keyboard()
        kb.type(button.get("text") or "")
        if button.get("enter"):
            press_hotkey(["enter"])
    elif kind == "led":
        raise ValueError("LED buttons only work on the Pico")
    elif kind == "command":
        return run_command(button)
    else:
        raise ValueError(f"Unknown button type: {kind}")


# -------------------------------------------------------------------- web ---
PAGE = """<!DOCTYPE html>
<html lang="en" style="background:#04060b"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Deck">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="icon" type="image/png" href="/icon-192.png">
<meta name="theme-color" content="#04060b">
<title>Deck</title>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700&family=Rajdhani:wght@500;600;700&display=swap" rel="stylesheet" media="print" onload="this.media='all'">
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html { background: #04060b; }
  body { margin: 0; min-height: 100vh; color: #d8f6ff;
         font: 600 15px Rajdhani, -apple-system, system-ui, sans-serif;
         padding: max(14px, env(safe-area-inset-top)) max(14px, env(safe-area-inset-right))
                  max(14px, env(safe-area-inset-bottom)) max(14px, env(safe-area-inset-left));
         -webkit-user-select: none; user-select: none;
         background: radial-gradient(120% 50% at 50% -10%, #0d2a44 0, transparent 60%),
           repeating-linear-gradient(0deg, #00e5ff0a 0 1px, transparent 1px 28px),
           repeating-linear-gradient(90deg, #00e5ff0a 0 1px, transparent 1px 28px), #04060b;
         background-attachment: fixed; }
  body::after { content: ""; position: fixed; inset: 0; pointer-events: none;
                background: repeating-linear-gradient(0deg, #ffffff05 0 1px, transparent 1px 3px); }
  h2 { font: 700 11px Orbitron, system-ui; letter-spacing: .28em; text-transform: uppercase; color: #00e5ff;
       margin: 18px 2px 10px; display: flex; align-items: center; gap: 10px; text-shadow: 0 0 8px #00e5ff88; }
  h2::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, #00e5ff88, transparent); }
  :root { --k: 104px; }  /* every button is exactly this size */
  .grid { display: grid; grid-template-columns: repeat(auto-fill, var(--k)); gap: 10px; justify-content: start; }
  button { --c: #00e5ff; width: var(--k); height: var(--k); overflow: hidden; position: relative; border-radius: 14px; color: #e8fbff; padding: 6px;
           border: 1px solid color-mix(in srgb, var(--c) 55%, transparent);
           background: linear-gradient(160deg, color-mix(in srgb, var(--c) 16%, #0b1220), #070b14 70%);
           box-shadow: inset 0 0 18px color-mix(in srgb, var(--c) 22%, transparent), 0 0 12px -4px color-mix(in srgb, var(--c) 60%, transparent);
           display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px;
           font: 600 13px Rajdhani, system-ui; letter-spacing: .05em; text-transform: uppercase;
           transition: transform .08s, box-shadow .15s; }
  button::before, button::after { content: ""; position: absolute; width: 12px; height: 12px;
           border: 2px solid var(--c); filter: drop-shadow(0 0 3px var(--c)); }
  button::before { top: 0; left: 0; border-right: 0; border-bottom: 0; border-top-left-radius: 14px; }
  button::after { bottom: 0; right: 0; border-left: 0; border-top: 0; border-bottom-right-radius: 14px; }
  button .i { font-size: 30px; line-height: 1; filter: drop-shadow(0 0 6px color-mix(in srgb, var(--c) 80%, transparent)); }
  button .l { text-align: center; line-height: 1.1; max-width: 100%; overflow-wrap: anywhere;
             display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  button .n { font: 500 10px Orbitron, system-ui; letter-spacing: .1em; opacity: .8;
              color: color-mix(in srgb, var(--c) 70%, #fff); }
  button:active { transform: scale(.94); box-shadow: inset 0 0 26px color-mix(in srgb, var(--c) 45%, transparent), 0 0 26px var(--c); }
  button.ok { --c: #3dffa0; box-shadow: inset 0 0 30px #3dffa066, 0 0 28px #3dffa0; }
  button.err { --c: #ff3d6e; box-shadow: inset 0 0 30px #ff3d6e66, 0 0 28px #ff3d6e; }
  button.back { --c: #6f7f99; color: #9fb0c8; }
  button.back .i { font: 700 28px Orbitron, system-ui; filter: none; }
  button.stat { gap: 4px; }
  .ringwrap { position: relative; width: 100%; display: grid; place-items: center; }
  .ring { width: 62%; aspect-ratio: 1; border-radius: 50%;
          background: conic-gradient(var(--lv, #00e5ff) calc(var(--v, 0) * 1%), #ffffff14 0);
          filter: drop-shadow(0 0 6px var(--lv, #00e5ff));
          -webkit-mask: radial-gradient(closest-side, transparent 74%, #000 77%);
          mask: radial-gradient(closest-side, transparent 74%, #000 77%); }
  .ringwrap .pct { position: absolute; font: 700 16px Orbitron, system-ui; font-variant-numeric: tabular-nums;
                   color: #fff; text-shadow: 0 0 8px var(--lv, #00e5ff); }
  /* Sideways phone: wider grid, tighter spacing so everything fits without scrolling */
  @media (orientation: landscape) and (max-height: 520px) {
    body { padding-top: max(8px, env(safe-area-inset-top)); padding-bottom: max(8px, env(safe-area-inset-bottom)); }
    h2 { margin: 6px 2px 8px; }
  }
  .krow { display: flex; flex-wrap: wrap; gap: 8px; max-width: 620px; margin: 0 0 8px; }
  button.kk { width: auto; height: 44px; min-width: 52px; aspect-ratio: auto; flex-direction: row; padding: 0 14px;
              font-size: 14px; border-radius: 10px; }
  button.kk::before, button.kk::after { width: 7px; height: 7px; }
  button.kk.on { --c: #00e5ff; background: color-mix(in srgb, #00e5ff 28%, #0b1220); color: #fff; }
  button.kk.mod.on { --c: #ffb020; background: color-mix(in srgb, #ffb020 30%, #0b1220); }
  button.kk.ghost { --c: #6f7f99; color: #9fb0c8; margin: 4px 0 6px; }
  .kta { width: 100%; max-width: 620px; height: 110px; margin: 6px 0 8px; padding: 12px; border-radius: 12px; resize: vertical;
         background: #070b14; color: #e8fbff; border: 1px solid #00e5ff66; font: 17px system-ui; outline: none;
         box-shadow: inset 0 0 18px #00e5ff18; }
  .kta:focus { border-color: #00e5ff; box-shadow: inset 0 0 18px #00e5ff30, 0 0 14px -4px #00e5ff; }
  .kimg { width: 46px; height: 46px; border-radius: 10px; object-fit: cover; display: block; }
  button .i:has(.kimg) { filter: none; }
  button.wide { width: 100%; max-width: 520px; height: auto; aspect-ratio: auto; min-height: 56px; flex-direction: row;
                font-size: 15px; padding: 14px 18px; }
  button.wide.ghost { --c: #6f7f99; min-height: 46px; margin-bottom: 10px; }
  .flist { display: grid; gap: 8px; max-width: 520px; margin-top: 10px; }
  .frow { position: relative; display: block; padding: 10px 12px 14px; border-radius: 12px; color: #e8fbff; text-decoration: none;
          border: 1px solid #00e5ff44; background: linear-gradient(160deg, #0b1a2c, #070b14); overflow: hidden; }
  .frow.link:active { border-color: #00e5ff; box-shadow: 0 0 16px -4px #00e5ff; }
  .fname { font: 600 14px Rajdhani, system-ui; overflow-wrap: anywhere; }
  .finfo { font: 500 12px system-ui; color: #8fa6b8; margin-top: 2px; }
  .track { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: #ffffff10; }
  .bar { height: 100%; width: 0; background: #00e5ff; box-shadow: 0 0 8px #00e5ff; transition: width .2s; }
  .frow.done .bar { background: #3dffa0; } .frow.bad .bar { background: #ff3d6e; } .frow.bad .finfo { color: #ff8fa8; }
  .fhint { color: #8fa6b8; font: 500 12px system-ui; margin: 14px 2px 2px; }
  .pad { position: relative; width: 100%; max-width: 620px; height: max(170px, calc(100dvh - 360px)); margin: 4px 0 10px;
         border-radius: 18px; border: 1px solid #00e5ff66; touch-action: none; -webkit-user-select: none; user-select: none;
         background: repeating-linear-gradient(0deg, #00e5ff0c 0 1px, transparent 1px 28px),
                     repeating-linear-gradient(90deg, #00e5ff0c 0 1px, transparent 1px 28px),
                     radial-gradient(circle at 50% 40%, #0b2236, #060a12 75%);
         box-shadow: inset 0 0 40px #00e5ff18, 0 0 22px -10px #00e5ff; }
  .pad.touch { border-color: #00e5ff; box-shadow: inset 0 0 50px #00e5ff30, 0 0 26px -6px #00e5ff; }
  .pad.full { position: fixed; inset: 0; width: auto; height: auto; max-width: none; margin: 0; border: 0; border-radius: 0; z-index: 20; }
  .pad.full .padhint { bottom: calc(env(safe-area-inset-bottom) + 84px); }
  .padbar { position: fixed; left: 0; right: 0; bottom: 0; z-index: 21; display: flex; gap: 8px;
            padding: 10px calc(env(safe-area-inset-right) + 10px) calc(env(safe-area-inset-bottom) + 10px) calc(env(safe-area-inset-left) + 10px);
            background: linear-gradient(transparent, #04060bdd 40%); }
  .padbar button.kk { flex: 1; height: 58px; margin: 0; }
  .padbar button.kk.x { flex: 0 0 64px; --c: #6f7f99; }
  .padhint { position: absolute; left: 0; right: 0; bottom: 10px; text-align: center; color: #5f7f99;
             font: 500 12px system-ui; pointer-events: none; padding: 0 12px; }
  .krange { display: flex; align-items: center; gap: 10px; color: #8fa6b8; font: 600 13px Rajdhani, system-ui; max-width: 620px; margin: 2px 0 8px; }
  .krange input { flex: 1; accent-color: #00e5ff; }
  .steps { color: #c4dbe4; font: 500 14px system-ui; max-width: 620px; padding-left: 20px; margin: 6px 0; }
  .steps li { margin: 5px 0; }
  .fpath { color: #7fefff; font: 12px ui-monospace, Consolas, monospace; margin: 0 2px; overflow-wrap: anywhere; }
  .fempty { color: #8fa6b8; font: 500 13px system-ui; margin: 4px 2px; }
  /* screen saver: pure black so the OLED pixels are off */
  #saver { position: fixed; inset: 0; z-index: 100; background: #000; cursor: none; touch-action: none; }
  #saver[hidden] { display: none; }
  #backSlot { position: fixed; z-index: 3; right: max(14px, env(safe-area-inset-right));
              bottom: max(14px, env(safe-area-inset-bottom)); }
  body.hasback { padding-bottom: calc(var(--k) + 28px + env(safe-area-inset-bottom)); }
  @media (orientation: landscape) and (max-height: 520px) {
    body.hasback { padding-bottom: max(8px, env(safe-area-inset-bottom));
                   padding-right: calc(var(--k) + 28px + env(safe-area-inset-right)); }
  }
  button.armed { --c: #ffb020; animation: pulse .6s ease-in-out infinite alternate; }
  @keyframes pulse { to { box-shadow: inset 0 0 30px #ffb02066, 0 0 26px #ffb020; } }
  #status.info { background: #06121dcc; border-color: #00e5ff; color: #c9f6ff; box-shadow: 0 0 18px -4px #00e5ff;
                 white-space: pre-line; text-align: left; font: 600 14px Rajdhani, system-ui; max-width: 92vw; }
  #status { position: fixed; left: 50%; bottom: calc(var(--k) + 26px + env(safe-area-inset-bottom)); transform: translateX(-50%);
            background: #1d0610cc; border: 1px solid #ff3d6e; color: #ffd0dc; padding: 8px 14px; border-radius: 10px;
            box-shadow: 0 0 18px -4px #ff3d6e; display: none; z-index: 2;
            backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px); }
</style></head><body>
<div id="app"></div><div id="backSlot"></div><div id="status"></div>
<div id="saver" hidden></div>
<script>
let TOKEN = new URLSearchParams(location.search).get("token") || "";
try { if (TOKEN) localStorage.setItem("deck-token", TOKEN); else TOKEN = localStorage.getItem("deck-token") || ""; } catch (e) {}
const app = document.getElementById("app"), statusEl = document.getElementById("status");
function flash(btn, cls) { btn.classList.add(cls); setTimeout(() => btn.classList.remove(cls), 350); }
function showInfo(msg) { showError(msg); statusEl.classList.add("info"); }
function showError(msg) { statusEl.classList.remove("info"); statusEl.textContent = msg; statusEl.style.display = "block";
  clearTimeout(showError.t); showError.t = setTimeout(() => statusEl.style.display = "none", Math.max(2500, msg.length * 60)); }
async function press(id, btn) {
  try {
    const r = await fetch(`/press/${prof}/${id}?token=${encodeURIComponent(TOKEN)}`, { method: "POST" });
    const j = await r.json();
    if (j.ok) { flash(btn, "ok"); if (j.output) showInfo(j.output); } else { flash(btn, "err"); showError(j.error || "Failed"); }
  } catch (e) { flash(btn, "err"); showError("Can't reach computer"); }
}
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function key(icon, label, color, extra, image) {
  const b = el("button"); const ic = el("span", "i");
  if (typeof image === "string" && /^data:image\\/(png|jpeg|webp|gif);base64,/.test(image)) {
    const im = el("img", "kimg"); im.src = image; im.alt = ""; ic.append(im);
  } else ic.textContent = icon || "⬛";
  b.append(ic, el("span", "l", label));
  if (extra) b.append(el("span", "n", extra));
  if (color) b.style.setProperty("--c", color); return b;
}
let DATA = null, open = null, statTimer = null, prof = null, filesOpen = false, kbOpen = false, tool = null;
try { const saved = localStorage.getItem("deck-profile"); if (saved) prof = +saved; } catch (e) {}
const level = v => v < 60 ? "#00e5ff" : v < 85 ? "#ffb020" : "#ff3d6e";
function paint(k, v) {
  k.querySelector(".pct").textContent = v == null ? "—" : Math.round(v) + "%";
  const c = v == null ? "#6f7f99" : level(v);
  k.style.setProperty("--v", v == null ? 0 : v); k.style.setProperty("--lv", c); k.style.setProperty("--c", c);
}
async function pollStats() {
  const tiles = document.querySelectorAll("button[data-stat]");
  if (!tiles.length) return;
  try {
    const s = await (await fetch(`/stats?token=${encodeURIComponent(TOKEN)}`)).json();
    if (!s.ok) return;
    tiles.forEach(k => paint(k, k.dataset.stat === "disk" ? s.stats.disk[`${prof}-${k.dataset.i}`] : s.stats[k.dataset.stat]));
  } catch (e) {}
}
function isHidden(b) { return b.hidden || (b.stat && (DATA.features || {}).stats === false); }
function fmtSize(n) { return n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(0) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(2) + " GB"; }
const picker = document.createElement("input");
picker.type = "file"; picker.multiple = true; picker.style.display = "none"; document.body.append(picker);
function uploadOne(file, row) {
  return new Promise(resolve => {
    const x = new XMLHttpRequest();
    x.open("POST", `/upload?token=${encodeURIComponent(TOKEN)}&name=${encodeURIComponent(file.name)}`);
    x.upload.onprogress = e => { if (e.lengthComputable) { row.bar.style.width = (e.loaded / e.total * 100) + "%"; row.info.textContent = `${fmtSize(e.loaded)} / ${fmtSize(e.total)}`; } };
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {}
      row.el.classList.add(j.ok ? "done" : "bad"); row.bar.style.width = "100%";
      row.info.textContent = j.ok ? (j.name && j.name !== file.name ? `Saved as ${j.name} ✓` : "Saved on the computer ✓") : (j.error || "Failed"); resolve(); };
    x.onerror = () => { row.el.classList.add("bad"); row.info.textContent = "Lost connection"; resolve(); };
    x.send(file);
  });
}
picker.onchange = async () => {
  const list = [...picker.files]; picker.value = "";
  const box = document.getElementById("uploads"); if (!box) return;
  for (const f of list) {
    const r = el("div", "frow"); const name = el("div", "fname", f.name); const info = el("div", "finfo", fmtSize(f.size));
    const track = el("div", "track"); const bar = el("div", "bar"); track.append(bar);
    r.append(name, info, track); box.prepend(r);
    await uploadOne(f, { el: r, bar, info });
  }
};
async function loadFiles() {
  const list = document.getElementById("outbox"); if (!list) return;
  try {
    const j = await (await fetch(`/files?token=${encodeURIComponent(TOKEN)}`)).json();
    if (!j.ok) throw new Error(j.error);
    document.getElementById("inboxPath").textContent = j.inbox;
    document.getElementById("outboxPath").textContent = j.outbox;
    list.innerHTML = "";
    if (!j.files.length) list.append(el("p", "fempty", "Nothing here yet. Put files in the folder below on the computer, then tap Refresh."));
    for (const f of j.files) {
      const a = el("a", "frow link"); a.href = `/download?token=${encodeURIComponent(TOKEN)}&name=${encodeURIComponent(f.name)}`;
      a.setAttribute("download", f.name);
      a.append(el("div", "fname", f.name), el("div", "finfo", fmtSize(f.size) + "  ·  tap to download"));
      list.append(a);
    }
  } catch (e) { list.innerHTML = ""; list.append(el("p", "fempty", "Couldn't load the list: " + e.message)); }
}
function renderFiles() {
  setBack("Profiles", () => { filesOpen = false; render(); });
  app.append(el("h2", null, "Send to computer"));
  const send = el("button", "wide", "📤  Choose photos or files"); send.onclick = () => picker.click();
  app.append(send, el("p", "fhint", "Saved on the computer in:"), el("p", "fpath"));
  app.lastChild.id = "inboxPath";
  const ups = el("div", "flist"); ups.id = "uploads"; app.append(ups);
  app.append(el("h2", null, "From computer"));
  const refresh = el("button", "wide ghost", "↻  Refresh"); refresh.onclick = loadFiles;
  const out = el("div", "flist"); out.id = "outbox";
  app.append(refresh, out, el("p", "fhint", "To send something to the phone, put it in:"), el("p", "fpath"));
  app.lastChild.id = "outboxPath";
  loadFiles();
}
// ---- keyboard app ----
let kbQueue = Promise.resolve(), kbMods = new Set(), kbLive = true;
try { kbLive = localStorage.getItem("deck-kb-mode") !== "send"; } catch (e) {}
function sendType(msg) {
  kbQueue = kbQueue.then(async () => {
    try {
      const r = await fetch(`/type?token=${encodeURIComponent(TOKEN)}`, { method: "POST", body: JSON.stringify(msg) });
      const j = await r.json(); if (!j.ok) showError(j.error || "Couldn't type"); else if (j.output) showInfo(j.output);
    } catch (e) { showError("Can't reach computer"); }
  });
}
function takeMods() { const m = [...kbMods]; kbMods.clear(); document.querySelectorAll("button.mod.on").forEach(b => b.classList.remove("on")); return m; }
function sendKey(k) { const m = takeMods(); m.length ? sendType({ combo: [...m, k] }) : sendType({ key: k }); }
function renderKeyboard() {
  setBack("Profiles", () => { kbOpen = false; takeMods(); render(); });
  app.append(el("h2", null, "Keyboard"));
  const modeRow = el("div", "krow");
  const live = el("button", "kk" + (kbLive ? " on" : ""), "Live");
  const sendM = el("button", "kk" + (kbLive ? "" : " on"), "Write, then send");
  const setMode = v => { kbLive = v; try { localStorage.setItem("deck-kb-mode", v ? "live" : "send"); } catch (e) {} render(); };
  live.onclick = () => setMode(true); sendM.onclick = () => setMode(false);
  modeRow.append(live, sendM); app.append(modeRow);
  const ta = el("textarea", "kta");
  ta.setAttribute("autocomplete", "off"); ta.setAttribute("autocorrect", "off"); ta.setAttribute("autocapitalize", "off");
  ta.spellcheck = false;
  ta.placeholder = kbLive ? "Tap here and type - every key goes straight to the computer" : "Write your text here, then tap Type it";
  app.append(ta);
  let prev = "";
  if (kbLive) {
    ta.addEventListener("input", () => {
      const now = ta.value;
      let i = 0; while (i < prev.length && i < now.length && prev[i] === now[i]) i++;
      const del = prev.length - i, add = now.slice(i);
      if (kbMods.size && add.length === 1 && del === 0) { ta.value = prev; sendType({ combo: [...takeMods(), add.toLowerCase()] }); return; }
      if (del || add) sendType({ backspaces: del, text: add });
      prev = now;
      if (now.length > 2000) { ta.value = ""; prev = ""; }
    });
  } else {
    const row = el("div", "krow");
    const go = el("button", "kk on", "Type it"), goEnter = el("button", "kk", "Type it + Enter");
    go.onclick = () => { if (ta.value) sendType({ text: ta.value }); ta.value = ""; };
    goEnter.onclick = () => { sendType({ text: ta.value, key: "enter" }); ta.value = ""; };
    row.append(go, goEnter); app.append(row);
  }
  const clear = el("button", "kk ghost", "Clear box (doesn't delete on PC)");
  clear.onclick = () => { ta.value = ""; prev = ""; ta.focus(); };
  app.append(clear);
  const rows = [
    [["Esc", "esc"], ["Tab", "tab"], ["⌫", "backspace"], ["Del", "delete"], ["Enter", "enter"]],
    [["Home", "home"], ["←", "left"], ["↑", "up"], ["↓", "down"], ["→", "right"], ["End", "end"]],
  ];
  app.append(el("h2", null, "Keys"));
  for (const r of rows) {
    const row = el("div", "krow");
    for (const [label, k] of r) { const b = el("button", "kk", label); b.onclick = () => sendKey(k); row.append(b); }
    app.append(row);
  }
  const mrow = el("div", "krow");
  for (const [label, k] of [["Ctrl", "ctrl"], ["Alt", "alt"], ["Shift", "shift"], ["Win / ⌘", "cmd"]]) {
    const b = el("button", "kk mod", label);
    b.onclick = () => { kbMods.has(k) ? kbMods.delete(k) : kbMods.add(k); b.classList.toggle("on", kbMods.has(k)); };
    mrow.append(b);
  }
  app.append(mrow, el("p", "fhint", "Tap Ctrl, Alt, Shift or Win, then a letter or key: e.g. Ctrl then C."));
  app.append(el("h2", null, "Shortcuts"));
  const srow = el("div", "krow");
  for (const [label, k] of [["Copy", "c"], ["Paste", "v"], ["Cut", "x"], ["Undo", "z"], ["Redo", "y"], ["Select all", "a"], ["Save", "s"], ["Find", "f"]]) {
    const b = el("button", "kk", label); b.onclick = () => sendType({ combo: ["mod", k] }); srow.append(b);
  }
  app.append(srow);
  setTimeout(() => ta.focus(), 50);
}
// ---- mouse: one request at a time, moves added together ----
let mOps = [], mBusy = false, mRx = 0, mRy = 0, mRw = 0, padDrag = false, padSpeed = 1.6, padFull = false;
try { padSpeed = +(localStorage.getItem("deck-pad-speed") || 1.6); } catch (e) {}
function mouseOp(o) {
  const last = mOps[mOps.length - 1];
  if (last && last[0] === "m" && o[0] === "m") { last[1] += o[1]; last[2] += o[2]; }
  else if (last && last[0] === "w" && o[0] === "w") last[1] += o[1];
  else mOps.push(o.slice());
  mFlush();
}
function takeOps() {
  const ops = [];
  for (const o of mOps) {
    if (o[0] === "m") { const x = o[1] + mRx, y = o[2] + mRy, rx = Math.round(x), ry = Math.round(y);
      mRx = x - rx; mRy = y - ry; if (rx || ry) ops.push(["m", rx, ry]); }
    else if (o[0] === "w") { const w = o[1] + mRw, rw = Math.trunc(w); mRw = w - rw; if (rw) ops.push(["w", rw]); }
    else ops.push(o);
  }
  mOps = [];
  return ops;
}
// One open WebSocket: moves stream out every screen frame without waiting for replies (no lag).
let ws = null, wsOk = false, wsTries = 0, mFrame = 0;
function wsStart() {
  if (ws || wsTries > 2 || !("WebSocket" in window)) return;
  const u = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws?token=" + encodeURIComponent(TOKEN);
  try { ws = new WebSocket(u); } catch (e) { wsTries++; ws = null; return; }
  const me = ws;
  ws.onopen = () => { wsOk = true; wsTries = 0; mFlush(); };
  ws.onclose = () => { if (ws !== me) return; if (!wsOk) wsTries++; ws = null; wsOk = false; };
  ws.onmessage = e => { try { const j = JSON.parse(e.data); if (j.error) showError(j.error); } catch (x) {} };
}
function wsStop() { const w = ws; ws = null; wsOk = false; if (w) try { w.close(); } catch (e) {} }
document.addEventListener("visibilitychange", () => { if (document.hidden) wsStop(); else if (tool === "pad") wsStart(); });
async function mFlush() {
  if (!mOps.length) return;
  if (wsOk) {
    if (!mFrame) mFrame = requestAnimationFrame(() => {
      mFrame = 0;
      if (!wsOk) return mFlush();
      if (ws.bufferedAmount > 256) return mFlush();  // network busy: wait a frame, moves keep adding up
      const ops = takeOps(); if (ops.length) ws.send(JSON.stringify({ ops }));
    });
    return;
  }
  if (mBusy) return;
  const ops = takeOps();
  if (!ops.length) return;
  mBusy = true;
  try {
    const r = await fetch(`/mouse?token=${encodeURIComponent(TOKEN)}`, { method: "POST", body: JSON.stringify({ ops }) });
    const j = await r.json(); if (!j.ok) showError(j.error || "Mouse failed");
  } catch (e) { showError("Can't reach computer"); }
  mBusy = false; if (mOps.length) mFlush();
}
function holdButton(b, which) {
  const down = e => { e.preventDefault(); if (b.classList.contains("on")) return; b.classList.add("on"); mouseOp(["d", which]); };
  const up = e => { e.preventDefault(); if (!b.classList.contains("on")) return; b.classList.remove("on"); mouseOp(["u", which]); };
  b.addEventListener("touchstart", down, { passive: false }); b.addEventListener("touchend", up, { passive: false });
  b.addEventListener("touchcancel", up, { passive: false });
  b.addEventListener("mousedown", down); b.addEventListener("mouseup", up); b.addEventListener("mouseleave", up);
}
function leaveTool() { clearInterval(zigTimer); if (padDrag) { mouseOp(["u", "left"]); padDrag = false; } tool = null; padFull = false; setTimeout(wsStop, 300); render(); }
function renderPad() {
  setBack("Profiles", leaveTool);
  wsTries = 0; wsStart();
  app.append(el("h2", null, "Mouse pad"));
  const pad = el("div", "pad");
  pad.append(el("span", "padhint", "Slide to move · tap to click · two fingers: scroll, or tap for right-click"));
  app.append(pad);
  if (padFull) {  // the whole screen is the touchpad, with a slim button bar at the bottom
    pad.classList.add("full");
    const bar = el("div", "padbar");
    const L = el("button", "kk", "Left"), R = el("button", "kk", "Right"),
          D = el("button", "kk mod" + (padDrag ? " on" : ""), "Drag lock"), X = el("button", "kk x", "✕");
    holdButton(L, "left"); holdButton(R, "right");
    D.onclick = () => { padDrag = !padDrag; mouseOp([padDrag ? "d" : "u", "left"]); D.classList.toggle("on", padDrag); };
    X.onclick = () => { padFull = false; render(); };
    bar.append(L, R, D, X); app.append(bar);
  }
  const row = el("div", "krow");
  const L = el("button", "kk", "Left"), R = el("button", "kk", "Right"), DC = el("button", "kk", "Double"),
        M = el("button", "kk", "Middle"), D = el("button", "kk mod" + (padDrag ? " on" : ""), "Drag lock");
  holdButton(L, "left"); holdButton(R, "right");
  DC.onclick = () => mouseOp(["dc", "left"]); M.onclick = () => mouseOp(["c", "middle"]);
  D.onclick = () => { padDrag = !padDrag; mouseOp([padDrag ? "d" : "u", "left"]); D.classList.toggle("on", padDrag); };
  const F = el("button", "kk", "⛶ Full screen"); F.onclick = () => { padFull = true; render(); };
  row.append(L, R, DC, M, D, F); if (!padFull) app.append(row);
  const sl = el("label", "krange"); sl.append("Speed");
  const rg = el("input"); rg.type = "range"; rg.min = 0.5; rg.max = 4; rg.step = 0.1; rg.value = padSpeed;
  rg.oninput = () => { padSpeed = +rg.value; try { localStorage.setItem("deck-pad-speed", padSpeed); } catch (e) {} };
  sl.append(rg); if (!padFull) app.append(sl);
  let last = null, t0 = 0, moved = 0, most = 0, scroll = 0, lastT = 0;
  const mid = ts => { let x = 0, y = 0; for (const t of ts) { x += t.clientX; y += t.clientY; } return { x: x / ts.length, y: y / ts.length }; };
  pad.addEventListener("touchstart", e => {
    e.preventDefault(); pad.classList.add("touch");
    if (!last) { t0 = performance.now(); moved = 0; most = 0; scroll = 0; }
    most = Math.max(most, e.touches.length); last = mid(e.touches); lastT = e.timeStamp;
  }, { passive: false });
  pad.addEventListener("touchmove", e => {
    e.preventDefault(); if (!last) return;
    const c = mid(e.touches), dx = c.x - last.x, dy = c.y - last.y; last = c;
    const dt = Math.max(4, e.timeStamp - lastT); lastT = e.timeStamp;
    moved += Math.abs(dx) + Math.abs(dy);
    if (e.touches.length >= 2) {
      scroll += dy; const n = Math.trunc(scroll / 14); if (n) { mouseOp(["w", n]); scroll -= n * 14; }
    } else {
      const v = Math.hypot(dx, dy) / dt;                       // finger speed, px per ms
      const f = padSpeed * (0.8 + Math.min(v, 3) * 1.1);       // slow = precise, fast = far
      mouseOp(["m", dx * f, dy * f]);
    }
  }, { passive: false });
  const end = (e, cancelled) => {
    e.preventDefault();
    if (e.touches.length) { last = mid(e.touches); return; }
    pad.classList.remove("touch");
    if (!cancelled && performance.now() - t0 < 260 && moved < 12) mouseOp(["c", most >= 2 ? "right" : "left"]);
    last = null;
  };
  pad.addEventListener("touchend", e => end(e, false), { passive: false });
  pad.addEventListener("touchcancel", e => end(e, true), { passive: false });
}
function renderLed() {
  setBack("Profiles", leaveTool);
  app.append(el("h2", null, "Board LED"));
  const g = el("div", "grid"); app.append(g);
  for (const [icon, label, action, color] of [["💡", "On", "on", "#ffe14d"], ["⚫", "Off", "off", "#6f7f99"],
                                               ["✨", "Blink", "blink", "#00e5ff"], ["🔁", "Toggle", "toggle", "#c84dff"]]) {
    const k = key(icon, label, color);
    k.onclick = async () => {
      try {
        const j = await (await fetch(`/led?token=${encodeURIComponent(TOKEN)}`, { method: "POST", body: JSON.stringify({ action }) })).json();
        if (j.ok) flash(k, "ok"); else { flash(k, "err"); showError(j.error || "Failed"); }
      } catch (e) { flash(k, "err"); showError("Can't reach the deck"); }
    };
    g.append(k);
  }
  app.append(el("p", "fhint", "The small green light on the board - handy to check the deck is listening."));
}
let zigTimer = null;
function renderZig() {
  setBack("Profiles", () => { clearInterval(zigTimer); leaveTool(); });
  app.append(el("h2", null, "Air mouse · ZIG SIM"));
  const st = el("p", "fpath", "Checking…"); app.append(st);
  const row = el("div", "krow");
  const cal = el("button", "kk on", "Calibrate"), pause = el("button", "kk", "Pause");
  const post = async (action) => { try { const j = await (await fetch("/zig", { method: "POST", body: JSON.stringify({ action }) })).json();
    if (!j.ok) showError(j.error || "Failed"); poll(); } catch (e) { showError("Can't reach the deck"); } };
  cal.onclick = () => post("calibrate");
  pause.onclick = () => post(pause.classList.contains("on") ? "resume" : "pause");
  row.append(cal, pause); app.append(row);
  const say = {
    idle: "Not calibrated yet: tap Calibrate, then switch to ZIG SIM.",
    cal1: "Calibrating 1 of 2: in ZIG SIM, point at the TOP-LEFT corner of your screen and tap ZIG SIM's screen. (The Pico's light is on.)",
    cal2: "Calibrating 2 of 2: point at the BOTTOM-RIGHT corner and tap ZIG SIM's screen.",
    live: "Ready: point the phone at the screen." };
  async function poll() {
    try {
      const s = await (await fetch("/zig?t=" + Date.now())).json();
      let txt = (s.receiving ? "● Receiving from ZIG SIM" : "○ Waiting for ZIG SIM - open it and tap Start") + "  ·  " + (say[s.mode] || s.mode);
      if (s.missing && s.missing.length) txt += "  ·  Turn on in ZIG SIM's Sensor tab: " + s.missing.join(", ");
      if (s.error) txt += "  ·  ⚠️ " + s.error;
      st.textContent = txt; pause.classList.toggle("on", !!s.paused); pause.textContent = s.paused ? "Paused" : "Pause";
    } catch (e) { st.textContent = "Can't reach the deck"; }
  }
  poll(); clearInterval(zigTimer); zigTimer = setInterval(() => { if (tool === "zig") poll(); else clearInterval(zigTimer); }, 1500);
  app.append(el("h2", null, "Set up ZIG SIM (once)"));
  const ol = el("ol", "steps");
  for (const s of ["Install ZIG SIM (or ZIG SIM PRO) from the App Store. Keep the iPhone on the deck's Wi-Fi.",
                   "ZIG SIM → Settings: Data Destination OTHER APP · Protocol UDP · IP Address 192.168.4.1 · Port Number 50000 · Message Format JSON · Message Rate 60.",
                   "ZIG SIM → Sensor: turn on Gravity, Gyro and Touch (nothing else needed).",
                   "Allow Local Network when iOS asks (or Settings → Privacy & Security → Local Network → ZIG SIM).",
                   "Tap Calibrate here, then open ZIG SIM and tap Start."]) ol.append(el("li", null, s));
  app.append(ol);
  app.append(el("h2", null, "In ZIG SIM"));
  const ul = el("ol", "steps");
  for (const s of ["Point the top edge (or the camera) at the screen.", "Tap = left click · two-finger tap = right click.",
                   "Hold one finger 1 s = re-centre (point at the middle of the screen first).",
                   "Three-finger tap = calibrate again."]) ul.append(el("li", null, s));
  app.append(ul);
}
function airUrl(page) {
  const port = feat().tracker, here = location.origin + "/?token=" + encodeURIComponent(TOKEN);
  const base = location.protocol === "https:" ? "" : `https://${location.hostname}${port === 443 ? "" : ":" + port}`;
  const path = page === "wheel" ? "/game?mode=wheel&" : "/air?";
  return `${base}${path}token=${encodeURIComponent(TOKEN)}&back=${encodeURIComponent(here)}`;
}
function renderAir(page) {
  const wheel = page === "wheel";
  setBack("Profiles", leaveTool);
  app.append(el("h2", null, wheel ? "F1 steering wheel" : "Air mouse"));
  app.append(el("p", "fhint", wheel
    ? "Hold the phone sideways like a wheel and turn it to steer; thumbs on Brake and Throttle. It's a virtual Xbox controller, so in the game pick 'controller' and steering = left stick, throttle = RT, brake = LT. It opens on a secure (https) page so it can use the motion sensors - same certificate as the Air mouse."
    : "Point the phone at the screen to move the mouse. It opens on a secure (https) page, because the iPhone only shares its motion sensors with secure pages."));
  if (!feat().tracker) { app.append(el("p", "fhint", "⚠️ The secure (https) port isn't running on this deck, so steering will be by dragging instead of turning.")); }
  const go = el("button", "wide", wheel ? "🏎️  Open the wheel" : "🎯  Open the Air mouse");
  const box = el("div", "fhint"); box.style.whiteSpace = "pre-line";
  const alt = el("a", "fhint", "Doesn't open? Open it in Safari instead ›"); alt.href = airUrl(page); alt.target = "_blank";
  alt.style.display = "block"; alt.style.color = "#7fefff";
  go.onclick = async () => {  // check the secure page answers first, so the button never just "does nothing"
    if (!feat().tracker) { location.href = "/game?mode=wheel&token=" + encodeURIComponent(TOKEN); return; }
    const url = airUrl(page), base = url.slice(0, url.lastIndexOf("/"));
    go.disabled = true; go.textContent = "⏳  Connecting securely…"; box.textContent = "";
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 10000);
    try {
      await fetch(base + "/pico-info?t=" + Date.now(), { mode: "no-cors", cache: "no-store", signal: ctl.signal });
      clearTimeout(timer); go.textContent = "🎯  Opening…"; location.href = url;
      setTimeout(() => { go.disabled = false; go.textContent = wheel ? "🏎️  Open the wheel" : "🎯  Open the Air mouse"; }, 4000);
    } catch (e) {
      clearTimeout(timer); go.disabled = false; go.textContent = wheel ? "🏎️  Open the wheel" : "🎯  Open the Air mouse";
      let why = "";
      try { const i = await (await fetch(`/pico-info?t=${Date.now()}`)).json();
            if (i.https_error) why = "The deck says: " + i.https_error + "\\n"; } catch (x) {}
      box.textContent = "⚠️ The secure page didn't answer" + (e.name === "AbortError" ? " (timed out)" : "") + ".\\n" + why +
        "• Usually the certificate isn't trusted yet: do steps 2 and 3 below, then try again.\\n" +
        "• Check Settings → General → About → Certificate Trust Settings shows Phone Deck CA switched ON.\\n" +
        "• On the Pico: make sure the certs folder and air.html are on the drive, then unplug and replug it.\\n" +
        "• On the PC deck: run  py deck.py --firewall  again (the Air mouse uses port 8443), then restart the deck.";
    }
  };
  app.append(go, box, alt);
  app.append(el("h2", null, "First time"));
  const ol = el("ol", "steps");
  for (const s of ["Tap Install certificate below, then Allow.",
                   "iPhone Settings → General → VPN & Device Management → Phone Deck CA → Install.",
                   "Settings → General → About → Certificate Trust Settings → turn on Phone Deck CA.",
                   wheel ? "Come back and tap Open the wheel, then Tap to start and Allow motion access."
                         : "Come back and tap Open the Air mouse, then Start and Allow motion access."]) ol.append(el("li", null, s));
  app.append(ol);
  const cert = el("button", "wide ghost", "📜  Install certificate"); cert.onclick = () => { location.href = "/deck-ca.crt"; };
  app.append(cert, el("p", "fhint", "Skipped it and Safari says “not private”? Tap Show Details → visit this website. If the motion sensors still don't start, install the certificate."));
}
/* ===== Phone Deck screen saver (shared by the deck page and the designer preview) ===== */
const SV_DEFAULTS = { enabled: true, after: 60, style: "neon", color: "#00e5ff", glow: 0.62, date: true, seconds: true,
  h12: false, weather: true, hours: 8, message: "", worldLabel: "", worldTz: "", stats: false, stars: false };
const SV_STYLES = [["neon", "Neon"], ["orbit", "Orbit"], ["binary", "Binary"], ["radar", "Radar"], ["minimal", "Minimal"]];
const SV_COLORS = [["#00e5ff", "Cyan"], ["#ff3df0", "Magenta"], ["#ffb020", "Amber"], ["#3dffa0", "Green"],
  ["#ff3d6e", "Red"], ["#9d7cff", "Violet"], ["#cfe9ff", "Ice"]];
const SV_WX = { 0: ["☀️", "🌙"], 1: ["🌤️", "🌙"], 2: ["⛅", "☁️"], 3: ["☁️"], 45: ["🌫️"], 48: ["🌫️"], 51: ["🌦️"], 53: ["🌦️"],
  55: ["🌧️"], 56: ["🌧️"], 57: ["🌧️"], 61: ["🌧️"], 63: ["🌧️"], 65: ["🌧️"], 66: ["🌧️"], 67: ["🌧️"], 71: ["🌨️"], 73: ["🌨️"],
  75: ["❄️"], 77: ["🌨️"], 80: ["🌦️"], 81: ["🌧️"], 82: ["⛈️"], 85: ["🌨️"], 86: ["❄️"], 95: ["⛈️"], 96: ["⛈️"], 99: ["⛈️"] };
const SV_CSS = `
.svr{--sv:#00e5ff;position:relative;width:100%;height:100%;background:#000;color:var(--sv);overflow:hidden;
 display:grid;place-items:center;font-family:Rajdhani,system-ui,sans-serif;user-select:none;-webkit-user-select:none}
.svr canvas.svs{position:absolute;inset:0;width:100%;height:100%;opacity:.55}
.svr .svb{position:relative;text-align:center;opacity:var(--glow,.62);transition:transform 2s ease;width:100%;padding:0 3%;box-sizing:border-box}
.svr .svbig{font:500 clamp(48px,22cqw,190px)/1 Orbitron,system-ui;letter-spacing:.04em;text-shadow:0 0 18px color-mix(in srgb,var(--sv) 40%,transparent);
 font-variant-numeric:tabular-nums;white-space:nowrap}
.svr .svbig.thin{font-family:system-ui,sans-serif;font-weight:200;letter-spacing:.02em;text-shadow:none}
.svr .svsec{font-size:.28em;margin-left:.25em;opacity:.55;vertical-align:top}
.svr .svampm{font-size:.22em;margin-left:.3em;opacity:.6;vertical-align:top}
.svr .svbar{height:2px;width:min(70%,520px);margin:12px auto 8px;background:color-mix(in srgb,var(--sv) 10%,transparent)}
.svr .svbar i{display:block;height:100%;width:0;background:var(--sv);box-shadow:0 0 6px var(--sv);transition:width 1s linear}
.svr .svdial{width:min(64cqw,46cqh,340px);aspect-ratio:1;margin:0 auto;position:relative}
.svr .svdial svg{width:100%;height:100%;overflow:visible}
.svr .svmid{position:absolute;inset:0;display:grid;place-content:center;font:500 clamp(16px,min(9cqw,8cqh),56px)/1 Orbitron,system-ui;
 font-variant-numeric:tabular-nums;text-shadow:0 0 12px color-mix(in srgb,var(--sv) 40%,transparent)}
.svr .svmid small{display:block;font-size:.4em;opacity:.6;margin-top:6px;letter-spacing:.2em}
.svr .svradar{position:absolute;inset:0;border-radius:50%;
 background:conic-gradient(from calc(var(--a,0deg) - 60deg),transparent 0deg,color-mix(in srgb,var(--sv) 35%,transparent) 60deg,transparent 61deg);
 transition:--a 1s linear}
.svr .svbin{display:flex;justify-content:center;gap:clamp(10px,4cqw,28px)}
.svr .svbin .g{display:flex;gap:clamp(4px,1.6cqw,10px)}
.svr .svbin .c{display:grid;gap:clamp(4px,1.6cqw,10px)}
.svr .svbin .d{width:clamp(12px,5cqw,30px);aspect-ratio:1;border-radius:50%;border:1px solid color-mix(in srgb,var(--sv) 30%,transparent)}
.svr .svbin .d.on{background:var(--sv);box-shadow:0 0 10px var(--sv);border-color:var(--sv)}
.svr .svbin .d.x{visibility:hidden}
.svr .svdig{margin-top:12px;font:500 clamp(16px,6cqw,30px) Orbitron,system-ui;font-variant-numeric:tabular-nums;opacity:.8}
.svr .svdate{margin-top:6px;font-weight:600;font-size:clamp(12px,3.6cqw,18px);letter-spacing:.32em;text-transform:uppercase;
 color:color-mix(in srgb,var(--sv) 55%,#fff)}
.svr .svmsg{margin-top:14px;display:inline-block;padding:6px 16px;border:1px solid var(--sv);border-radius:8px;
 font:700 clamp(14px,4.4cqw,22px) Orbitron,system-ui;letter-spacing:.18em;text-transform:uppercase;box-shadow:0 0 14px color-mix(in srgb,var(--sv) 40%,transparent)}
.svr .svrow{margin-top:14px;display:flex;justify-content:center;gap:22px;flex-wrap:wrap;font-weight:600;font-size:clamp(12px,3.4cqw,16px);
 letter-spacing:.12em;text-transform:uppercase;color:color-mix(in srgb,var(--sv) 55%,#fff)}
.svr .svrow b{font:500 1.2em Orbitron,system-ui;color:var(--sv);margin-left:6px;letter-spacing:0}
.svr .svmeter{display:inline-block;width:46px;height:4px;margin-left:6px;vertical-align:middle;background:color-mix(in srgb,var(--sv) 15%,transparent)}
.svr .svmeter i{display:block;height:100%;background:var(--sv)}
.svr .svnow{margin-top:16px;display:flex;align-items:baseline;justify-content:center;gap:10px;font:500 clamp(22px,7cqw,40px) Orbitron,system-ui}
.svr .svico{filter:grayscale(.4) brightness(.8)}
.svr .svplace{font:600 12px Rajdhani,system-ui;letter-spacing:.25em;text-transform:uppercase;color:color-mix(in srgb,var(--sv) 55%,#fff)}
.svr .svhours{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:4px;margin:12px auto 0;width:min(96%,640px)}
.svr .svh{padding:7px 2px;border-top:1px solid color-mix(in srgb,var(--sv) 20%,transparent);font:600 clamp(10px,3.2cqw,13px) Rajdhani,system-ui;
 color:color-mix(in srgb,var(--sv) 55%,#fff)}
.svr .svh b{display:block;font:500 clamp(12px,3.6cqw,15px) Orbitron,system-ui;color:var(--sv);margin:3px 0 1px}
.svr .svh .i{font-size:clamp(14px,4.4cqw,18px);filter:grayscale(.4) brightness(.8)}
.svr .svh .r{opacity:.65;font-size:.85em}
.svr .svhint{margin-top:18px;font:600 11px Rajdhani,system-ui;letter-spacing:.3em;text-transform:uppercase;color:color-mix(in srgb,var(--sv) 25%,#222)}
.svr.land .svhint{display:none}
.svr.land .svb{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);align-items:center;gap:3%}
.svr.land .svdial{width:min(44cqw,78cqh,340px)}
.svr.land .svmid{font-size:clamp(16px,min(5cqw,10cqh),56px)}
.svr.land .svbig{font-size:clamp(40px,min(12cqw,30cqh),170px)}
.svr.land .svdate{font-size:clamp(11px,2cqw,16px);letter-spacing:.24em}
.svr.land .svnow{margin-top:10px;font-size:clamp(18px,3.6cqw,32px)}
.svr.land .svhours{width:100%}.svr.land .svh:nth-child(n+7){display:none}
.svr.land .svbin .d{width:clamp(10px,min(5cqw,9cqh),26px)}
`;
let svCssDone = false;
function svCss() { if (svCssDone) return; const st = document.createElement("style"); st.textContent = SV_CSS; document.head.append(st); svCssDone = true; }
function svEl(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function svSettings(s) { const o = Object.assign({}, SV_DEFAULTS, s || {}); if (!/^#[0-9a-fA-F]{6}$/.test(o.color)) o.color = SV_DEFAULTS.color; return o; }
const SVG_NS = "http://www.w3.org/2000/svg";
function svSvg(tag, attrs) { const e = document.createElementNS(SVG_NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; }

/* Build the saver inside `root` (an empty element sized by the caller). Returns an object with tick/weather/stats/stop. */
function svBuild(root, settings) {
  svCss();
  const s = svSettings(settings);
  const outer = root; outer.innerHTML = ""; root = svEl("div", "svr"); outer.append(root);
  root.style.setProperty("--sv", s.color); root.style.setProperty("--glow", String(Math.min(1, Math.max(.25, +s.glow || .62))));
  root.style.containerType = "size";
  const parts = {};
  let starsStop = null;
  if (s.stars) starsStop = svStars(root);
  const box = svEl("div", "svb"); root.append(box);
  const clock = svEl("div", "svclock"); box.append(clock);
  const info = svEl("div", "svinfo"); box.append(info);
  if (s.style === "orbit" || s.style === "radar") {
    const dial = svEl("div", "svdial"); clock.append(dial);
    const svg = svSvg("svg", { viewBox: "0 0 200 200" }); dial.append(svg);
    const dim = "color-mix(in srgb, var(--sv) 14%, transparent)";
    if (s.style === "orbit") {
      parts.arcs = [];
      [[92, 3, 0.9], [78, 4, 1], [64, 6, 1]].forEach(([r, w, op], i) => {
        svg.append(svSvg("circle", { cx: 100, cy: 100, r, fill: "none", stroke: dim, "stroke-width": w }));
        const a = svSvg("circle", { cx: 100, cy: 100, r, fill: "none", stroke: "var(--sv)", "stroke-width": w, "stroke-linecap": "round",
          pathLength: 100, "stroke-dasharray": "0 100", transform: "rotate(-90 100 100)", opacity: op,
          style: "filter:drop-shadow(0 0 3px var(--sv));transition:stroke-dasharray 1s linear" });
        svg.append(a); parts.arcs.push(a);
      });
      for (let i = 0; i < 12; i++) {
        const ang = i * 30 * Math.PI / 180, r1 = 50, r2 = i % 3 ? 53 : 56;
        svg.append(svSvg("line", { x1: 100 + r1 * Math.sin(ang), y1: 100 - r1 * Math.cos(ang), x2: 100 + r2 * Math.sin(ang), y2: 100 - r2 * Math.cos(ang),
          stroke: "var(--sv)", "stroke-width": 1.2, opacity: .5 }));
      }
    } else {
      [92, 62, 32].forEach(r => svg.append(svSvg("circle", { cx: 100, cy: 100, r, fill: "none", stroke: dim, "stroke-width": 1.2 })));
      svg.append(svSvg("line", { x1: 8, y1: 100, x2: 192, y2: 100, stroke: dim, "stroke-width": 1 }));
      svg.append(svSvg("line", { x1: 100, y1: 8, x2: 100, y2: 192, stroke: dim, "stroke-width": 1 }));
      const sweep = svEl("div", "svradar"); dial.prepend(sweep); parts.sweep = sweep;
      parts.blips = svSvg("g", {}); svg.append(parts.blips);
    }
    const mid = svEl("div", "svmid"); dial.append(mid);
    parts.mid = svEl("span"); mid.append(parts.mid);
    if (s.seconds) { parts.midSec = svEl("small"); mid.append(parts.midSec); }
  } else if (s.style === "binary") {
    const bin = svEl("div", "svbin"); clock.append(bin); parts.dots = [];
    for (let g = 0; g < (s.seconds ? 3 : 2); g++) {
      const grp = svEl("div", "g"); bin.append(grp);
      for (let c = 0; c < 2; c++) {
        const col = svEl("div", "c"); grp.append(col);
        const bits = c === 0 ? (g === 0 ? 2 : 3) : 4;
        for (let b = 3; b >= 0; b--) { const d = svEl("div", "d" + (b >= bits ? " x" : "")); col.append(d); parts.dots.push([g, c, b, d]); }
      }
    }
    parts.dig = svEl("div", "svdig"); clock.append(parts.dig);
  } else {
    const big = svEl("div", "svbig" + (s.style === "minimal" ? " thin" : "")); clock.append(big);
    parts.hm = svEl("span"); big.append(parts.hm);
    if (s.h12) { parts.ampm = svEl("span", "svampm"); big.append(parts.ampm); }
    if (s.seconds) { parts.sec = svEl("span", "svsec"); big.append(parts.sec); }
    if (s.style === "neon") { const bar = svEl("div", "svbar"); parts.bar = svEl("i"); bar.append(parts.bar); clock.append(bar); }
  }
  if (s.date) { parts.date = svEl("div", "svdate"); info.append(parts.date); }
  if (s.message) { const m = svEl("div"); m.append(svEl("span", "svmsg", s.message)); info.append(m); }
  const row = svEl("div", "svrow"); info.append(row);
  if (s.worldLabel && s.worldTz) { parts.world = svEl("span", null, s.worldLabel); parts.worldT = svEl("b"); parts.world.append(parts.worldT); row.append(parts.world); }
  if (s.stats) {
    parts.cpu = svEl("span", null, "CPU"); parts.cpuB = svEl("b", null, "–"); parts.cpuM = svEl("i");
    const m1 = svEl("span", "svmeter"); m1.append(parts.cpuM); parts.cpu.append(parts.cpuB, m1);
    parts.ram = svEl("span", null, "RAM"); parts.ramB = svEl("b", null, "–"); parts.ramM = svEl("i");
    const m2 = svEl("span", "svmeter"); m2.append(parts.ramM); parts.ram.append(parts.ramB, m2);
    const row2 = svEl("div", "svrow"); info.insertBefore(row2, row.nextSibling); row2.append(parts.cpu, parts.ram);
  }
  if (s.weather) {
    parts.wx = svEl("div"); parts.wx.hidden = true; info.append(parts.wx);
    const now = svEl("div", "svnow"); parts.wx.append(now);
    parts.wico = svEl("span", "svico"); parts.wtemp = svEl("span"); parts.wplace = svEl("span", "svplace"); now.append(parts.wico, parts.wtemp, parts.wplace);
    parts.whours = svEl("div", "svhours"); parts.wx.append(parts.whours);
  }
  info.append(svEl("div", "svhint", "Tap to wake"));
  const pad = n => String(n).padStart(2, "0");
  function hm(h, m) { return (s.h12 ? String((h % 12) || 12) : pad(h)) + ":" + pad(m); }
  function hhmm(now) { return hm(now.getHours(), now.getMinutes()); }
  function zoneHM(now, tz) {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "numeric", minute: "numeric", hourCycle: "h23" }).formatToParts(now);
    const get = t => +((parts.find(p => p.type === t) || {}).value || 0);
    return hm(get("hour"), get("minute"));
  }
  function tick(now) {
    now = now || new Date();
    const sec = now.getSeconds(), min = now.getMinutes(), hr = now.getHours();
    root.classList.toggle("land", root.clientWidth > root.clientHeight * 1.3);
    if (parts.hm) parts.hm.textContent = hhmm(now);
    if (parts.ampm) parts.ampm.textContent = hr < 12 ? "AM" : "PM";
    if (parts.sec) parts.sec.textContent = String(sec).padStart(2, "0");
    if (parts.bar) parts.bar.style.width = (sec / 59 * 100) + "%";
    if (parts.mid) parts.mid.textContent = hhmm(now);
    if (parts.midSec) parts.midSec.textContent = String(sec).padStart(2, "0") + (s.h12 ? (hr < 12 ? " AM" : " PM") : "");
    if (parts.arcs) {
      const v = [((hr % 12) + min / 60) / 12 * 100, (min + sec / 60) / 60 * 100, sec / 60 * 100];
      parts.arcs.forEach((a, i) => a.setAttribute("stroke-dasharray", v[i].toFixed(2) + " 100"));
    }
    if (parts.sweep) parts.sweep.style.setProperty("--a", (sec * 6) + "deg");
    if (parts.dots) {
      const h = s.h12 ? ((hr % 12) || 12) : hr, val = [h, min, sec];
      for (const [g, c, b, d] of parts.dots) { const digit = c === 0 ? Math.floor(val[g] / 10) : val[g] % 10; d.classList.toggle("on", !!(digit & (1 << b))); }
      parts.dig.textContent = hhmm(now) + (s.seconds ? ":" + String(sec).padStart(2, "0") : "");
    }
    if (parts.date) parts.date.textContent = now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
    if (parts.worldT) { try { parts.worldT.textContent = zoneHM(now, s.worldTz); } catch (e) { parts.worldT.textContent = "?"; } }
    if (sec === 0) box.style.transform = `translate(${Math.round(Math.random() * 24 - 12)}px, ${Math.round(Math.random() * 24 - 12)}px)`;
  }
  function weather(w) {
    if (!parts.wx || !w) return;
    const icon = (code, day) => { const e = SV_WX[code] || ["·"]; return day === 0 && e[1] ? e[1] : e[0]; };
    parts.wico.textContent = icon(w.code, w.day);
    parts.wtemp.textContent = w.temp == null ? "" : Math.round(w.temp) + "°";
    parts.wplace.textContent = w.place || "";
    parts.whours.innerHTML = "";
    for (const h of (w.hours || []).slice(0, Math.max(0, +s.hours || 0))) {
      const c = svEl("div", "svh");
      c.append(svEl("div", null, h.time), svEl("div", "i", icon(h.code, h.day)), svEl("b", null, h.temp == null ? "–" : Math.round(h.temp) + "°"),
        svEl("div", "r", h.rain == null ? "" : h.rain + "%"));
      parts.whours.append(c);
    }
    parts.wx.hidden = false;
  }
  function stats(st) {
    if (!parts.cpu || !st) return;
    const put = (b, m, v) => { b.textContent = v == null ? "–" : Math.round(v) + "%"; m.style.width = (v || 0) + "%"; };
    put(parts.cpuB, parts.cpuM, st.cpu); put(parts.ramB, parts.ramM, st.ram);
  }
  function stop() { if (starsStop) starsStop(); }
  tick();
  return { tick, weather, stats, stop, settings: s };
}

function svStars(root) {
  const cv = svEl("canvas", "svs"); root.append(cv);
  const ctx = cv.getContext("2d"); let stars = [], run = true, last = 0;
  function size() { const r = root.getBoundingClientRect(); cv.width = Math.max(1, r.width); cv.height = Math.max(1, r.height);
    stars = Array.from({ length: Math.round(cv.width * cv.height / 9000) }, () => ({ x: Math.random() * cv.width, y: Math.random() * cv.height, z: Math.random() })); }
  size();
  function frame(t) {
    if (!run) return;
    if (t - last > 80) {  // ~12 fps keeps it gentle on the battery
      last = t; ctx.clearRect(0, 0, cv.width, cv.height);
      const col = getComputedStyle(root).getPropertyValue("--sv") || "#00e5ff";
      for (const st of stars) { st.x -= .15 + st.z * .5; if (st.x < 0) { st.x = cv.width; st.y = Math.random() * cv.height; }
        ctx.globalAlpha = .25 + st.z * .6; ctx.fillStyle = st.z > .85 ? col : "#9fb6c8"; ctx.fillRect(st.x, st.y, st.z > .7 ? 2 : 1, st.z > .7 ? 2 : 1); }
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  return () => { run = false; };
}

// ---- screen saver on the deck ----
const saver = document.getElementById("saver");
let svLive = null, idleTimer = null, clockTimer = null, wxTimer = null, svStatTimer = null, saverOn = false;
function svConf() {
  const s = Object.assign({}, SV_DEFAULTS, (DATA && DATA.screensaver) || {}), f = (DATA && DATA.features) || {};
  if (f.stats === false) s.stats = false;      // e.g. on the Pico: no PC usage...
  if (f.weather === false) s.weather = false;  // ...and no internet for weather
  return s;
}
function saverDelay() { const s = svConf(); return s.enabled === false ? 0 : Math.max(10, +s.after || 60) * 1000; }
const feat = () => (DATA && DATA.features) || {};
async function svWeather() {
  if (!svLive || !svLive.settings.weather || feat().weather === false) return;
  try { const j = await (await fetch(`/weather?token=${encodeURIComponent(TOKEN)}`)).json(); if (j.ok && svLive) svLive.weather(j.weather); } catch (e) {}
}
async function svStats() {
  if (!svLive || !svLive.settings.stats || feat().stats === false) return;
  try { const j = await (await fetch(`/stats?token=${encodeURIComponent(TOKEN)}`)).json(); if (j.ok && svLive) svLive.stats(j.stats); } catch (e) {}
}
function showSaver() {
  if (saverOn) return;
  if (document.activeElement && /INPUT|TEXTAREA/.test(document.activeElement.tagName)) return resetIdle();
  saverOn = true; saver.hidden = false;
  svLive = svBuild(saver, svConf());
  clockTimer = setInterval(() => svLive && svLive.tick(), 1000);
  svWeather(); wxTimer = setInterval(svWeather, 15 * 60 * 1000);
  svStats(); svStatTimer = setInterval(svStats, 5000);
}
let swallowUntil = 0;  // the tap that wakes the deck must not press the button underneath
for (const ev of ["click", "touchstart", "touchend", "mousedown", "mouseup", "pointerup"])
  document.addEventListener(ev, e => { if (performance.now() < swallowUntil) { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation(); } },
                            { capture: true, passive: false });
function hideSaver(e) {
  if (!saverOn) return;
  swallowUntil = performance.now() + 500;
  if (e) { e.preventDefault(); e.stopPropagation(); }
  saverOn = false; saver.hidden = true;
  clearInterval(clockTimer); clearInterval(wxTimer); clearInterval(svStatTimer);
  if (svLive) svLive.stop(); svLive = null; saver.innerHTML = ""; resetIdle();
}
function resetIdle() { clearTimeout(idleTimer); const ms = saverDelay(); if (ms) idleTimer = setTimeout(showSaver, ms); }
function startSaver() {
  for (const ev of ["pointerdown", "keydown", "input", "wheel", "touchstart"]) document.addEventListener(ev, () => { if (!saverOn) resetIdle(); }, { passive: true, capture: true });
  saver.addEventListener("pointerdown", hideSaver); saver.addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); });
  resetIdle();
}
const backSlot = document.getElementById("backSlot");
function setBack(label, fn) {  // one Back button, always pinned bottom-right
  const b = key("‹", label); b.className = "back"; b.onclick = fn;
  backSlot.append(b); document.body.classList.add("hasback");
}
function choose(i) { prof = i; open = null; try { localStorage.setItem("deck-profile", i === null ? "" : i); } catch (e) {} render(); }
function render() {
  app.innerHTML = ""; backSlot.innerHTML = ""; document.body.classList.remove("hasback");
  const P = DATA.profiles, multi = true;
  if (prof !== null && !P[prof]) prof = null;
  if (filesOpen) return renderFiles();
  if (kbOpen) return renderKeyboard();
  if (tool === "pad") return renderPad();
  if (tool === "led") return renderLed();
  if (tool === "air") return renderAir();
  if (tool === "wheel") return renderAir("wheel");
  if (tool === "zig") return renderZig();
  if (prof === null) {
    app.append(el("h2", null, "Profiles"));
    const g = el("div", "grid"); app.append(g);
    P.forEach((p, i) => {
      const n = new Set(p.buttons.filter(b => !isHidden(b)).map(b => b.group || "Controls")).size;
      const k = key(p.icon || "⭐", p.name, p.color, `${n} section${n === 1 ? "" : "s"}`);
      k.onclick = () => choose(i); g.append(k);
    });
    app.append(el("h2", null, "Tools"));
    const t = el("div", "grid"); app.append(t);
    const feat = DATA.features || {};
    if (feat.files !== false) {
      const fk = key("📁", "Files", "#2f8bff", "phone ⇄ PC");
      fk.onclick = () => { filesOpen = true; render(); }; t.append(fk);
    }
    if (feat.keyboard !== false) {
      const kk = key("⌨️", "Keyboard", "#c84dff", "type on PC");
      kk.onclick = () => { kbOpen = true; render(); }; t.append(kk);
    }
    if (feat.mouse) {
      const mk = key("🖱️", "Mouse pad", "#00e5ff", "touchpad");
      mk.onclick = () => { tool = "pad"; render(); }; t.append(mk);
      const ak = key("🎯", "Air mouse", "#ff3df0", feat.zig ? "with ZIG SIM" : feat.tracker ? "tilt to point" : "not set up");
      ak.onclick = () => { if (feat.zig) { tool = "zig"; return render(); }
        if (!feat.tracker) return showInfo("The Air mouse isn't set up on this deck. It needs a certificate (HTTPS) for the iPhone's motion sensors: on the PC run  py pc-tools/make_cert.py  and copy the certs folder and air.html onto the Pico.");
        tool = "air"; render(); };
      t.append(ak);
    }
    if (feat.gamepad) {
      const gp = key("🎮", "Joypad", "#3dffa0", "xbox controller");
      gp.onclick = () => { location.href = `/game?mode=pad&token=${encodeURIComponent(TOKEN)}&back=${encodeURIComponent(location.href)}`; };
      const wh = key("🏎️", "Wheel", "#ff3d5a", "turn to steer");
      wh.onclick = () => { tool = "wheel"; render(); };
      t.append(gp, wh);
    }
    if (feat.led) {
      const lk = key("💡", "LED", "#ffe14d", "on · blink");
      lk.onclick = () => { tool = "led"; render(); }; t.append(lk);
    }
    if (feat.editor) {
      const ek = key("✏️", "Edit buttons", "#ffb020", "on this phone");
      ek.onclick = () => { location.href = "/editor?token=" + encodeURIComponent(TOKEN); }; t.append(ek);
      const sv = key("🌙", "Screen saver", "#7a6cff", "clock style, colours");
      sv.onclick = () => { location.href = "/editor?token=" + encodeURIComponent(TOKEN) + "#saver"; }; t.append(sv);
    }
    if (feat.settings) {
      const sk = key("⚙️", "Settings", "#6f7f99", "PIN, USB drive");
      sk.onclick = () => { location.href = "/settings"; }; t.append(sk);
    }
    return;
  }
  const pr = P[prof];
  const groups = {};
  pr.buttons.forEach((b, i) => { if (!isHidden(b)) (groups[b.group || "Controls"] ||= []).push([b, i]); });
  const folders = (DATA.layout || "flat") === "folders";
  if (folders && !open) {
    app.append(el("h2", null, multi ? pr.name : "Sections"));
    const g = el("div", "grid"); app.append(g);
    if (multi) setBack("Profiles", () => choose(null));
    for (const [name, items] of Object.entries(groups)) {
      const s = (pr.sections || {})[name] || {};
      const k = key(s.icon || "📁", name, s.color, `${items.length} button${items.length > 1 ? "s" : ""}`);
      k.onclick = () => { open = name; render(); };
      g.append(k);
    }
    return;
  }
  const shown = folders ? [[open, groups[open] || []]] : Object.entries(groups);
  shown.forEach(([name, items], n) => {
    app.append(el("h2", null, name));
    const g = el("div", "grid"); app.append(g);
    if (folders) { if (n === 0) setBack("Back", () => { open = null; render(); }); }
    else if (multi && n === 0) setBack("Profiles", () => choose(null));
    for (const [b, i] of items) {
      if (b.stat && (DATA.features || {}).stats === false) continue;
      if (b.stat) {
        const k = el("button", "stat"); const w = el("span", "ringwrap"); w.append(el("span", "ring"), el("span", "pct", "…"));
        k.append(w, el("span", "l", b.label));
        k.dataset.stat = b.stat; k.dataset.i = i; g.append(k); continue;
      }
      const k = key(b.icon, b.label, b.color, null, b.image);
      k.onclick = () => {
        if (!b.confirm) return press(i, k);
        if (k.dataset.armed) { delete k.dataset.armed; k.classList.remove("armed"); k.querySelector(".l").textContent = b.label; return press(i, k); }
        k.dataset.armed = "1"; k.classList.add("armed"); k.querySelector(".l").textContent = "Tap again";
        setTimeout(() => { if (k.dataset.armed) { delete k.dataset.armed; k.classList.remove("armed"); k.querySelector(".l").textContent = b.label; } }, 3000);
      };
      g.append(k);
    }
  });
  pollStats();
}
fetch(`/buttons?token=${encodeURIComponent(TOKEN)}`).then(r => r.json()).then(data => {
  if (!data.ok) { app.textContent = data.error; return; }
  DATA = data; render(); startSaver();
  statTimer = setInterval(() => { if (!document.hidden) pollStats(); }, 2000);
}).catch(() => showError("Can't reach computer"));
</script></body></html>
"""


# Joypad + F1 steering wheel page (a virtual Xbox controller on the PC). The wheel opens over HTTPS for the motion sensors.
GAME_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#04060b">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Game controller</title>
<style>
 *{box-sizing:border-box;-webkit-tap-highlight-color:transparent;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
 html,body{margin:0;height:100%;overflow:hidden;background:#03050a;color:#dff8ff;font-family:system-ui,sans-serif;touch-action:none;overscroll-behavior:none}
 #stage{position:fixed;transform-origin:50% 50%;
  background:radial-gradient(90% 70% at 50% 40%,#0c2236 0%,#050911 60%,#03050a 100%)}
 #stage:before{content:"";position:absolute;inset:0;pointer-events:none;opacity:.5;
  background:repeating-linear-gradient(0deg,#00e5ff08 0 1px,transparent 1px 26px),repeating-linear-gradient(90deg,#00e5ff08 0 1px,transparent 1px 26px)}
 .ctl{position:absolute;touch-action:none}
 .btn{display:grid;place-items:center;border-radius:50%;border:1.5px solid var(--c,#00e5ff);color:#fff;
  background:radial-gradient(circle at 40% 35%,color-mix(in srgb,var(--c,#00e5ff) 30%,#0b1220),#070b14 75%);
  box-shadow:0 0 16px -4px var(--c,#00e5ff),inset 0 0 12px color-mix(in srgb,var(--c,#00e5ff) 25%,transparent);
  font:800 calc(var(--h)*.06)/1 system-ui;letter-spacing:.04em;text-shadow:0 0 8px var(--c,#00e5ff)}
 .btn small{display:block;font:600 calc(var(--h)*.032)/1 system-ui;color:#bfe9f5;margin-top:2px;letter-spacing:.08em;text-shadow:none}
 .btn.sq{border-radius:14px}
 .btn.on{background:radial-gradient(circle,var(--c,#00e5ff) 0%,color-mix(in srgb,var(--c,#00e5ff) 40%,#070b14) 70%);box-shadow:0 0 28px var(--c,#00e5ff);transform:scale(.96)}
 .stick{border-radius:50%;border:1.5px solid #00e5ff88;background:radial-gradient(circle,#00e5ff14,#060a12 70%);
  box-shadow:inset 0 0 30px #00e5ff22,0 0 22px -8px #00e5ff}
 .stick:after{content:"";position:absolute;inset:18%;border-radius:50%;border:1px dashed #00e5ff33}
 .knob{position:absolute;left:50%;top:50%;width:42%;height:42%;margin:-21% 0 0 -21%;border-radius:50%;pointer-events:none;
  background:radial-gradient(circle at 40% 35%,#6ff6ff,#008aa0 60%,#003844);box-shadow:0 0 22px #00e5ff}
 .dpad{border-radius:50%;background:radial-gradient(circle,#0d1828,#060a12 70%);border:1px solid #00e5ff44}
 .dpad i{position:absolute;width:34%;height:34%;border:1.5px solid #00e5ff;background:#0b1626;border-radius:8px;box-shadow:0 0 10px -3px #00e5ff}
 .dpad i.on{background:#00e5ff;box-shadow:0 0 18px #00e5ff}
 .dpad .u{left:33%;top:2%}.dpad .d{left:33%;bottom:2%}.dpad .l{left:2%;top:33%}.dpad .r{right:2%;top:33%}
 .label{position:absolute;font:700 calc(var(--h)*.028)/1 system-ui;letter-spacing:.25em;color:#5f8fa6;text-transform:uppercase;pointer-events:none}
 #area{position:absolute}
 #x{--c:#6f7f99;font-size:calc(var(--u)*5)}
 #st{position:absolute;left:50%;transform:translateX(-50%);font:600 calc(var(--h)*.03)/1.25 system-ui;color:#3dffa0;max-width:56%;text-align:center;pointer-events:none}
 #st.bad{color:#ff6b8b}
 #start{position:absolute;inset:0;z-index:9;display:grid;place-items:center;text-align:center;background:#03050aee}
 #start b{display:block;font:800 calc(var(--h)*.09)/1.1 system-ui;letter-spacing:.2em;color:#fff;text-shadow:0 0 18px #00e5ff}
 #start p{color:#9fb6c6;max-width:80%;margin:12px auto;font-size:calc(var(--h)*.04)}
 /* wheel */
 .revs{position:absolute;display:flex;gap:1.2%;justify-content:space-between;align-items:center}
 .revs i{flex:1;border-radius:50%;background:#111a26;border:1px solid #1d2b3c;aspect-ratio:1;max-height:100%}
 .revs i.on{background:var(--rc);box-shadow:0 0 14px var(--rc)}
 .pedal{border-radius:22px;border:1.5px solid var(--c);overflow:hidden;background:#060b14;box-shadow:0 0 20px -8px var(--c)}
 .pedal .fill{position:absolute;left:0;right:0;bottom:0;height:0;background:linear-gradient(0deg,var(--c),color-mix(in srgb,var(--c) 30%,transparent))}
 .pedal span{position:absolute;left:0;right:0;top:44%;text-align:center;font:800 calc(var(--h)*.05)/1 system-ui;letter-spacing:.2em;color:#fff;text-shadow:0 0 10px var(--c);writing-mode:vertical-rl;transform:rotate(180deg);top:20%;bottom:20%;width:100%;display:grid;place-items:center}
 .screen{border-radius:18px;border:1.5px solid #00e5ff88;background:linear-gradient(180deg,#071424,#03070d);box-shadow:inset 0 0 30px #00e5ff22,0 0 24px -10px #00e5ff;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6%}
 .screen .ang{font:800 calc(var(--h)*.12)/1 ui-monospace,monospace;color:#fff;text-shadow:0 0 14px #00e5ff}
 .bar{position:relative;width:86%;height:9%;border-radius:99px;background:#0d1828;border:1px solid #00e5ff55}
 .bar i{position:absolute;top:-30%;bottom:-30%;width:6px;margin-left:-3px;left:50%;border-radius:3px;background:#ff3df0;box-shadow:0 0 12px #ff3df0}
 
 .row{display:flex;gap:3%;width:92%}.row .btn{position:relative;flex:1;border-radius:12px;height:calc(var(--h)*.11);font-size:calc(var(--h)*.03);letter-spacing:0;white-space:nowrap}
 .paddle{border-radius:40% 40% 18px 18px}
</style></head><body>
<div id="stage"><div id="area"><div id="st"></div></div><div id="start"><div><b id="sttl">TAP TO START</b><p id="shint"></p></div></div></div>
<script>
const Q = new URLSearchParams(location.search);
const MODE = Q.get("mode") === "wheel" ? "wheel" : "pad";
let TOKEN = Q.get("token") || "";
try { if (TOKEN) localStorage.setItem("game-token", TOKEN); else TOKEN = localStorage.getItem("game-token") || ""; } catch (e) {}
let BACK = Q.get("back") || "/?token=" + encodeURIComponent(TOKEN);
const stage = document.getElementById("stage"), stEl = document.getElementById("st");
const status = (t, bad) => { stEl.textContent = t || ""; stEl.className = bad ? "bad" : ""; };
function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
const area = document.getElementById("area");
// Everything is laid out on a 200 x 100 "unit" canvas that is scaled to fit the phone's safe area.
// spec: l / r = from the left / right edge, cx = offset of the centre from the middle, t / b = from top / bottom, w, h (units)
const U = n => `calc(var(--u) * ${n})`;
function put(e, s) {
  e.style.width = U(s.w); e.style.height = U(s.h);
  if (s.l != null) e.style.left = U(s.l);
  if (s.r != null) e.style.right = U(s.r);
  if (s.cx != null) e.style.left = `calc(50% + var(--u) * ${s.cx - s.w / 2})`;
  if (s.t != null) e.style.top = U(s.t);
  if (s.b != null) e.style.bottom = U(s.b);
  area.append(e); return e;
}

// ---------- landscape stage ----------
// The controller is drawn landscape and glued to the phone itself: if iOS rotates the page (or not, with
// Portrait Orientation Lock), the stage is counter-rotated so every button stays exactly where your thumbs are.
let rot = 0, A = null, flip = false, hitCache = null;
try { flip = localStorage.getItem("game-flip") === "1"; } catch (e) {}
const vpProbe = document.createElement("div");
vpProbe.style.cssText = "position:fixed;left:0;top:0;right:0;bottom:0;visibility:hidden;pointer-events:none;" +
  "padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)";
document.body.append(vpProbe);
let SW = 0, SH = 0;  // stage size
function winAngle() {  // how iOS has turned the page: 0 portrait, 90 / -90 landscape
  let w = typeof window.orientation === "number" ? window.orientation
        : (screen.orientation && typeof screen.orientation.angle === "number" ? screen.orientation.angle : 0);
  w = ((w % 360) + 360) % 360; return w === 270 ? -90 : w;
}
function norm(a) { a = ((a % 360) + 540) % 360 - 180; return a === -180 ? 180 : a; }
function layout() {
  const r = vpProbe.getBoundingClientRect(), W = r.width || innerWidth, H = r.height || innerHeight;
  const wa = winAngle(), landscapeNow = W > H;
  if (A === null || (MODE !== "wheel" && landscapeNow)) {
    // joypad: follow the phone; wheel: decide once (steering tilts the phone, which can make iOS rotate the page)
    A = landscapeNow ? (Math.abs(wa) === 90 ? wa : 90) : (flip ? -90 : 90);
    if (landscapeNow && Math.abs(wa) !== 90) A = wa + 90;  // unknown angle: keep the page as it is
  }
  rot = landscapeNow && Math.abs(wa) !== 90 ? 0 : norm(A - wa);
  if (!landscapeNow && rot === 0) rot = flip ? -90 : 90;  // portrait page: always turn the controller sideways
  if (landscapeNow && Math.abs(rot) === 90) rot = 0;       // never draw a landscape controller in portrait on a landscape page
  const side = Math.abs(rot) === 90, w = side ? H : W, h = side ? W : H;
  SW = w; SH = h;
  stage.style.width = w + "px"; stage.style.height = h + "px";
  stage.style.left = W / 2 + "px"; stage.style.top = H / 2 + "px";
  stage.style.marginLeft = -w / 2 + "px"; stage.style.marginTop = -h / 2 + "px";
  stage.style.transform = `rotate(${rot}deg)`;
  // safe areas (Dynamic Island, rounded corners, home bar) of the page, turned the same way as the controller
  const cs = getComputedStyle(vpProbe), px = k => parseFloat(cs[k]) || 0;
  const vp = [px("paddingTop"), px("paddingRight"), px("paddingBottom"), px("paddingLeft")];
  const k = ((Math.round(rot / 90) % 4) + 4) % 4, sd = i => vp[(i + k) % 4];
  const m = 6, T = sd(0) + m, R = sd(1) + m, B = Math.max(sd(2) - 8, 0) + m, L = sd(3) + m;
  const aw = w - L - R, ah = h - T - B, u = Math.max(1, Math.min(ah / 100, aw / 200));
  Object.assign(area.style, { left: L + "px", width: aw + "px", top: T + (ah - u * 100) / 2 + "px", height: u * 100 + "px" });
  stage.style.setProperty("--u", u + "px"); stage.style.setProperty("--h", u * 100 + "px");
  hitCache = null;
}
let relayT = [];
function relayout() { layout(); relayT.forEach(clearTimeout); relayT = [60, 250, 600, 1200].map(ms => setTimeout(layout, ms)); }
addEventListener("resize", relayout); addEventListener("orientationchange", relayout);
if (window.visualViewport) visualViewport.addEventListener("resize", relayout);
layout();

// ---------- hit testing (done by us, in the controller's own coordinates) ----------
function toStage(t) {  // finger position in stage coordinates (0..SW, 0..SH), whatever the rotation
  const r = stage.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const dx = t.clientX - cx, dy = t.clientY - cy, a = -rot * Math.PI / 180;
  return { x: dx * Math.cos(a) - dy * Math.sin(a) + SW / 2, y: dx * Math.sin(a) + dy * Math.cos(a) + SH / 2 };
}
function boxOf(e) {  // element box in stage coordinates (layout values, not affected by the rotation)
  let x = 0, y = 0, n = e;
  while (n && n !== stage) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; }
  return { x, y, w: e.offsetWidth, h: e.offsetHeight };
}
function controls() {
  if (!hitCache) hitCache = [...stage.querySelectorAll("[data-ctl]")].filter(e => e.ctl && e.offsetWidth)
    .map(e => ({ e, b: boxOf(e), round: e.classList.contains("btn") && !e.classList.contains("sq") && !e.classList.contains("paddle") && getComputedStyle(e).borderRadius === "50%" }));
  return hitCache;
}
function hit(p) {
  const st = document.getElementById("start"); if (st) return st;
  let best = null, bestScore = Infinity;
  const slack = parseFloat(getComputedStyle(stage).getPropertyValue("--u")) * 3 || 10;  // forgiving edges
  for (const c of controls()) {
    const b = c.b, cx = b.x + b.w / 2, cy = b.y + b.h / 2;
    let d;
    if (c.round) d = Math.max(0, Math.hypot(p.x - cx, p.y - cy) - b.w / 2);
    else d = Math.hypot(Math.max(b.x - p.x, 0, p.x - b.x - b.w), Math.max(b.y - p.y, 0, p.y - b.y - b.h));
    if (d > slack) continue;
    const score = d * 1000 + b.w * b.h / 1e4;  // inside beats near; smaller (e.g. a button on the screen) beats bigger
    if (score < bestScore) { bestScore = score; best = c.e; }
  }
  return best;
}
function local(e, t) {  // finger position relative to the centre of control e, in its own coordinates
  const p = toStage(t), b = boxOf(e);
  return { x: p.x - b.x - b.w / 2, y: p.y - b.y - b.h / 2, w: b.w, h: b.h };
}

// ---------- controller state + sending ----------
const S = { lx: 0, ly: 0, rx: 0, ry: 0, lt: 0, rt: 0 }, held = new Map();
let ws = null, wsOk = false, wsTries = 0, frame = 0, dirty = true, busy = false;
const r3 = v => Math.round(v * 1000) / 1000;
function state() { const b = []; for (const [k, n] of held) if (n > 0) b.push(k);
  return { kind: MODE, b, lx: r3(S.lx), ly: r3(S.ly), rx: r3(S.rx), ry: r3(S.ry), lt: r3(S.lt), rt: r3(S.rt) }; }
function hold(name, on) { held.set(name, Math.max(0, (held.get(name) || 0) + (on ? 1 : -1))); changed(); }
function changed() { dirty = true; if (!frame) frame = requestAnimationFrame(() => { frame = 0; push(); }); }
async function push() {
  if (!dirty) return;
  if (wsOk) { if (ws.bufferedAmount > 512) return changed(); ws.send(JSON.stringify({ pad: state() })); dirty = false; return; }
  if ("WebSocket" in window && wsTries <= 2) return;  // still connecting: wait (one phone = one controller)
  if (busy) return;
  busy = true; dirty = false;
  try { const j = await (await fetch(`/pad?token=${encodeURIComponent(TOKEN)}`, { method: "POST", body: JSON.stringify({ pad: state() }) })).json();
        if (!j.ok) status(j.error || "Controller error", true); } catch (e) { status("Can't reach the deck", true); }
  busy = false; if (dirty) push();
}
function wsStart() {
  if (ws || wsTries > 2 || !("WebSocket" in window)) return;
  try { ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws?token=" + encodeURIComponent(TOKEN)); }
  catch (e) { wsTries++; ws = null; return; }
  const me = ws;
  ws.onopen = () => { wsOk = true; wsTries = 0; status(MODE === "wheel" ? "Wheel connected" : "Controller connected"); changed(); };
  ws.onclose = () => { if (ws !== me) return; if (!wsOk) wsTries++; ws = null; wsOk = false; setTimeout(wsStart, 800); };
  ws.onmessage = e => { try { const j = JSON.parse(e.data); if (j.error) status(j.error, true); else if (j.info) status(j.info); } catch (x) {} };
}
setInterval(() => { dirty = true; push(); }, 300);  // keep-alive: the PC releases everything if the phone goes quiet
document.addEventListener("visibilitychange", () => { if (document.hidden) { held.clear(); for (const k in S) S[k] = 0; dirty = true; push(); } });

// ---------- touch routing: every finger belongs to the control it started on ----------
const owners = new Map();
function route(e, fn) {
  e.preventDefault();
  for (const t of e.changedTouches) {
    let c = owners.get(t.identifier);
    if (fn === "start") { const n = hit(toStage(t)); c = n && n.ctl; if (!c) continue; owners.set(t.identifier, c); }
    if (!c) continue;
    c[fn] && c[fn](t);
    if (fn === "end") owners.delete(t.identifier);
  }
}
for (const [ev, fn] of [["touchstart", "start"], ["touchmove", "move"], ["touchend", "end"], ["touchcancel", "end"]])
  stage.addEventListener(ev, e => route(e, fn), { passive: false });

function button(name, label, sub, color, cls) {
  const b = el("div", "ctl btn " + (cls || ""), label + (sub ? `<small>${sub}</small>` : ""));
  if (color) b.style.setProperty("--c", color);
  b.dataset.ctl = name; let n = 0;
  b.ctl = { start() { n++; b.classList.add("on"); hold(name, true); },
            end() { n = Math.max(0, n - 1); if (!n) b.classList.remove("on"); hold(name, false); } };
  return b;
}
function stick(sx, sy) {
  const s = el("div", "ctl stick"), k = el("div", "knob"); s.append(k); s.dataset.ctl = sx;
  const set = (x, y) => { S[sx] = x; S[sy] = -y; k.style.transform = `translate(${x * 60}%, ${y * 60}%)`; changed(); };
  const mv = t => { const v = local(s, t), rr = v.w * 0.38; let x = v.x / rr, y = v.y / rr; const m = Math.hypot(x, y); if (m > 1) { x /= m; y /= m; } set(x, y); };
  s.ctl = { start: mv, move: mv, end() { set(0, 0); } };
  return s;
}
function dpad() {
  const d = el("div", "ctl dpad"); d.dataset.ctl = "dpad";
  const parts = { UP: el("i", "u"), DOWN: el("i", "d"), LEFT: el("i", "l"), RIGHT: el("i", "r") };
  for (const k in parts) d.append(parts[k]);
  let cur = new Set();
  const apply = next => { for (const k of cur) if (!next.has(k)) { hold(k, false); parts[k].classList.remove("on"); }
                          for (const k of next) if (!cur.has(k)) { hold(k, true); parts[k].classList.add("on"); } cur = next; };
  const mv = t => { const v = local(d, t), next = new Set(); if (Math.hypot(v.x, v.y) > v.w * 0.12) {
      const a = Math.atan2(v.y, v.x) * 180 / Math.PI;  // 8 directions
      if (a > -157.5 && a < -22.5) next.add("UP"); if (a > 22.5 && a < 157.5) next.add("DOWN");
      if (a > 112.5 || a < -112.5) next.add("LEFT"); if (a > -67.5 && a < 67.5) next.add("RIGHT"); }
    apply(next); };
  d.ctl = { start: mv, move: mv, end() { apply(new Set()); } };
  return d;
}
function trigger(axis, label, color) {
  const b = el("div", "ctl btn sq", label); b.style.setProperty("--c", color); b.dataset.ctl = axis;
  b.ctl = { start() { S[axis] = 1; b.classList.add("on"); changed(); }, end() { S[axis] = 0; b.classList.remove("on"); changed(); } };
  return b;
}
function exitBtn() {
  const x = el("div", "ctl btn", "✕"); x.id = "x"; x.dataset.ctl = "exit";
  x.ctl = { end() { held.clear(); for (const k in S) S[k] = 0; dirty = true; push(); setTimeout(() => { location.href = BACK; }, 150); } };
  put(x, MODE === "wheel" ? { cx: 0, b: 1, w: 11, h: 11 } : { cx: 0, t: 1, w: 11, h: 11 });
}

// ---------- joypad ----------
function buildPad() {
  put(trigger("lt", "LT", "#ff3df0"), { l: 2, t: 2, w: 32, h: 15 });
  put(button("LB", "LB", "", "#c84dff", "sq"), { l: 2, t: 20, w: 32, h: 12 });
  put(trigger("rt", "RT", "#ff3df0"), { r: 2, t: 2, w: 32, h: 15 });
  put(button("RB", "RB", "", "#c84dff", "sq"), { r: 2, t: 20, w: 32, h: 12 });
  [["LS", "L3"], ["BACK", "⧉"], ["GUIDE", "⊗"], ["START", "☰"], ["RS", "R3"]].forEach(([n, l], i) =>
    put(button(n, l, "", n === "GUIDE" ? "#3dffa0" : "#6f7f99"), { cx: (i - 2) * 16, t: 15, w: 13, h: 13 }));
  put(stick("lx", "ly"), { l: 3, b: 3, w: 54, h: 54 });
  put(dpad(), { l: 59, b: 5, w: 36, h: 36 });
  const ab = el("div", "ctl"); ab.style.pointerEvents = "none";
  put(ab, { r: 58, b: 16, w: 44, h: 44 });
  for (const [n, c, l, tp] of [["Y", "#ffe14d", 33, 0], ["X", "#4da3ff", 0, 33], ["B", "#ff4d6d", 66, 33], ["A", "#3dffa0", 33, 66]]) {
    const b = button(n, n, "", c); b.style.left = l + "%"; b.style.top = tp + "%"; b.style.width = b.style.height = "34%"; b.style.pointerEvents = "auto"; ab.append(b);
  }
  put(stick("rx", "ry"), { r: 3, b: 3, w: 50, h: 50 });
  const st = document.getElementById("st"); st.style.bottom = U(1);
}

// ---------- F1 wheel ----------
let neutral = null, invert = false, range = 90, gx = 0, gy = 0, haveMotion = false, steerTouch = false, angEl = null, barEl = null;
try { invert = localStorage.getItem("wheel-invert") === "1"; range = +(localStorage.getItem("wheel-range") || 90); } catch (e) {}
function pedal(axis, label, color) {
  const p = el("div", "ctl pedal"), f = el("div", "fill"); p.append(f, el("span", null, label)); p.style.setProperty("--c", color); p.dataset.ctl = axis;
  const set = v => { S[axis] = v; f.style.height = v * 100 + "%"; changed(); };
  const mv = t => { const v = local(p, t); set(Math.max(0.15, Math.min(1, 0.15 + 0.85 * (v.h / 2 - v.y) / v.h))); };
  p.ctl = { start: mv, move: mv, end() { set(0); } };
  return p;
}
function steer(deg) {
  const v = Math.max(-1, Math.min(1, (Math.abs(deg) < 1 ? 0 : deg) / range));
  S.lx = v; changed();
  if (angEl) angEl.textContent = (deg > 0 ? "+" : "") + Math.round(deg) + "°";
  if (barEl) barEl.style.left = (50 + v * 50) + "%";
}
function onMotion(e) {
  const g = e.accelerationIncludingGravity; if (!g || g.x == null) return;
  haveMotion = true; gx = gx * 0.6 + g.x * 0.4; gy = gy * 0.6 + g.y * 0.4;
  const a = Math.atan2(gx, gy) * 180 / Math.PI;
  if (neutral === null) neutral = a;
  if (steerTouch) return;
  let d = ((a - neutral + 540) % 360) - 180; if (invert) d = -d;
  steer(d);
}
function buildWheel() {
  const revs = el("div", "revs"); put(revs, { cx: 0, t: 1, w: 116, h: 9 });
  const leds = []; for (let i = 0; i < 15; i++) { const d = el("i"); d.style.setProperty("--rc", i < 5 ? "#3dffa0" : i < 10 ? "#ff3d5a" : "#4da3ff"); revs.append(d); leds.push(d); }
  setInterval(() => { const n = Math.round(S.rt * 15); leds.forEach((d, i) => d.classList.toggle("on", i < n)); }, 50);
  put(button("LB", "−", "SHIFT", "#c84dff", "paddle"), { l: 1, t: 1, w: 36, h: 14 });
  put(button("RB", "+", "SHIFT", "#c84dff", "paddle"), { r: 1, t: 1, w: 36, h: 14 });
  put(pedal("lt", "BRAKE", "#ff3d5a"), { l: 1, t: 18, w: 36, h: 81 });
  put(pedal("rt", "THROTTLE", "#3dffa0"), { r: 1, t: 18, w: 36, h: 81 });
  const left = [["Y", "DRS", "Y", "#ffe14d"], ["X", "PIT", "X", "#4da3ff"], ["BACK", "BOX", "⧉", "#6f7f99"]];
  const right = [["A", "OK", "A", "#3dffa0"], ["B", "RADIO", "B", "#ff4d6d"], ["START", "MENU", "☰", "#6f7f99"]];
  left.forEach(([n, l, s, c], i) => put(button(n, l, s, c), { l: 41, t: 14 + i * 28, w: 25, h: 25 }));
  right.forEach(([n, l, s, c], i) => put(button(n, l, s, c), { r: 41, t: 14 + i * 28, w: 25, h: 25 }));
  const scr = el("div", "ctl screen"); scr.dataset.ctl = "screen";
  angEl = el("div", "ang", "0°"); const bar = el("div", "bar"); barEl = el("i"); bar.append(barEl);
  const row = el("div", "row");
  const mk = (txt, fn) => { const b = el("div", "ctl btn", txt); b.dataset.ctl = txt; b.ctl = { end: fn }; row.append(b); return b; };
  mk("CENTRE", () => { neutral = null; status("Centred"); });
  const inv = mk(invert ? "INVERT ✓" : "INVERT", () => { invert = !invert; inv.firstChild.textContent = invert ? "INVERT ✓" : "INVERT";
    try { localStorage.setItem("wheel-invert", invert ? "1" : "0"); } catch (e) {} });
  const rg = mk("LOCK " + range + "°", () => { range = range >= 180 ? 45 : range + 45; rg.firstChild.textContent = "LOCK " + range + "°";
    try { localStorage.setItem("wheel-range", range); } catch (e) {} });
  scr.append(angEl, bar, row);
  scr.ctl = { start(t) { if (!haveMotion) { steerTouch = true; this.move(t); } },
              move(t) { if (!steerTouch) return; const v = local(scr, t); steer(Math.max(-1, Math.min(1, v.x / (v.w * 0.4))) * range); },
              end() { if (steerTouch) { steerTouch = false; steer(0); } } };
  put(scr, { cx: 0, t: 13, w: 54, h: 66 });
  document.getElementById("st").style.top = U(81);
}

// ---------- start ----------
const startEl = document.getElementById("start");
document.getElementById("shint").textContent = MODE === "wheel"
  ? "Hold the phone sideways like a steering wheel and turn it to steer. Tip: turn on Portrait Orientation Lock in Control Centre so the screen doesn't flip while you steer."
  : "A virtual Xbox controller for your PC games. Two phones = two players.";
document.getElementById("sttl").textContent = MODE === "wheel" ? "🏎️  TAP TO START" : "🎮  TAP TO START";
startEl.dataset.ctl = "start";
startEl.ctl = { async end() {
  if (MODE === "wheel") {
    try { if (typeof DeviceMotionEvent !== "undefined" && typeof DeviceMotionEvent.requestPermission === "function") await DeviceMotionEvent.requestPermission(); } catch (e) {}
    addEventListener("devicemotion", onMotion);
    setTimeout(() => { if (!haveMotion) status(window.isSecureContext ? "No motion sensors - drag on the middle screen to steer" : "Not a secure page - drag on the middle screen to steer", true); }, 1500);
  }
  try { if (navigator.wakeLock) await navigator.wakeLock.request("screen"); } catch (e) {}
  startEl.remove(); hitCache = null; wsStart(); changed();
} };
const fl = el("div", "label", "⟲ flip"); fl.style.pointerEvents = "auto"; fl.classList.add("ctl"); fl.dataset.ctl = "flip";
fl.style.display = "grid"; fl.style.placeItems = "center";
fl.ctl = { end() { flip = !flip; A = -(A || 90); try { localStorage.setItem("game-flip", flip ? "1" : "0"); } catch (e) {} relayout(); } };
if (MODE === "wheel") buildWheel(); else buildPad();
put(fl, MODE === "wheel" ? { cx: -16, b: 1, w: 16, h: 9 } : { cx: 0, t: 30, w: 16, h: 7 }); exitBtn(); layout();
</script></body></html>
"""


# Home Screen icons, built in, so "Add to Home Screen" shows the deck icon even if the PNG files weren't copied.
ICON_180 = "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"
ICON_192 = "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"


# Air mouse page (served over HTTPS so the iPhone allows the motion sensors)
AIR_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#04060b">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Air mouse</title>
<style>
 :root{--c:#00e5ff}
 *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
 html,body{margin:0;height:100%;background:#04060b;color:#d8f6ff;font:16px/1.45 system-ui,sans-serif;overflow:hidden;
  -webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
 body{background:radial-gradient(120% 80% at 50% 0%,#0b2236 0%,#04060b 60%);display:flex;flex-direction:column;
  padding:calc(env(safe-area-inset-top) + 10px) calc(env(safe-area-inset-right) + 14px) calc(env(safe-area-inset-bottom) + 12px) calc(env(safe-area-inset-left) + 14px)}
 #top{display:flex;align-items:center;gap:12px;margin-bottom:10px}
 #top a{color:#7fefff;text-decoration:none;font:600 15px system-ui;border:1px solid #00e5ff55;border-radius:10px;padding:6px 12px}
 #top b{font:700 15px/1 system-ui;letter-spacing:.3em;color:#fff;text-shadow:0 0 12px #00e5ff}
 #st{margin-left:auto;font:600 12px system-ui;color:#3dffa0}#st.bad{color:#ff6b8b}
 #stage{flex:1;display:flex;flex-direction:column;gap:12px;min-height:0}
 h1{font:700 22px system-ui;margin:4px 0;color:#fff}
 p{margin:0;color:#9fb6c6}
 .big{display:block;width:100%;padding:18px;border-radius:16px;border:1px solid var(--c);color:#fff;font:700 18px system-ui;letter-spacing:.06em;
  background:linear-gradient(180deg,color-mix(in srgb,var(--c) 26%,#0b1220),#070b14);box-shadow:0 0 22px -6px var(--c),inset 0 0 18px color-mix(in srgb,var(--c) 20%,transparent)}
 .big:active{transform:scale(.98)}
 .row{display:flex;gap:10px}.row>*{flex:1}
 .btn{padding:14px 8px;border-radius:14px;border:1px solid color-mix(in srgb,var(--c) 60%,transparent);background:#0b1220;color:#e8fbff;font:700 14px system-ui}
 .btn.on{background:color-mix(in srgb,var(--c) 34%,#0b1220);box-shadow:0 0 18px -4px var(--c)}
 .scr{position:relative;align-self:center;width:min(100%,340px);aspect-ratio:16/9;border:1px solid #00e5ff88;border-radius:10px;
  background:repeating-linear-gradient(0deg,#00e5ff0d 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,#00e5ff0d 0 1px,transparent 1px 24px),#050b14;
  box-shadow:0 0 26px -10px #00e5ff}
 .scr i{position:absolute;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;background:#ff3df0;box-shadow:0 0 14px #ff3df0,0 0 4px #fff;left:50%;top:50%}
 .scr em{position:absolute;width:22px;height:22px;border:2px solid #ffb020;font-style:normal}
 .scr em.tl{left:-2px;top:-2px;border-right:0;border-bottom:0}.scr em.br{right:-2px;bottom:-2px;border-left:0;border-top:0}
 .scr em.hot{box-shadow:0 0 14px #ffb020}
 #click{flex:1;min-height:120px;border-radius:22px;border:1px solid #00e5ff;display:grid;place-items:center;text-align:center;
  background:radial-gradient(circle at 50% 50%,#00e5ff22,#070b14 70%);box-shadow:inset 0 0 40px #00e5ff22,0 0 24px -8px #00e5ff;
  font:800 26px system-ui;letter-spacing:.25em;color:#fff;touch-action:none}
 #click small{display:block;font:500 12px system-ui;letter-spacing:0;color:#8fb3c6;margin-top:6px}
 #click.down{background:radial-gradient(circle,#00e5ff55,#070b14 70%)}
 label.sl{display:flex;align-items:center;gap:10px;font:600 13px system-ui;color:#8fa6b8}label.sl input{flex:1;accent-color:#00e5ff}
 .read{font:600 12px ui-monospace,monospace;color:#7fefff;text-align:center}
 .warn{border:1px solid #ff3d6e;border-radius:14px;padding:12px;background:#1d061088;color:#ffd0dc}
 .warn b{color:#fff}
 ol{margin:0;padding-left:20px;color:#c4dbe4}li{margin:4px 0}
 a.lk{color:#7fefff}
</style></head><body>
<div id="top"><a id="back" href="/">&lsaquo; Deck</a><b>AIR MOUSE</b><span id="st"></span></div>
<div id="stage"></div>
<script>
const Q = new URLSearchParams(location.search);
let TOKEN = Q.get("token") || "";
try { if (TOKEN) localStorage.setItem("air-token", TOKEN); else TOKEN = localStorage.getItem("air-token") || ""; } catch (e) {}
try { const b = Q.get("back"); if (b) localStorage.setItem("air-back", b); document.getElementById("back").href = b || localStorage.getItem("air-back") || "/"; } catch (e) {}
const stage = document.getElementById("stage"), st = document.getElementById("st");
const D2R = Math.PI / 180;
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function status(t, bad) { st.textContent = t || ""; st.className = bad ? "bad" : ""; }
const wrap = a => { a = (a + 540) % 360 - 180; return a === -180 ? 180 : a; };

// ---- sending: an open WebSocket (fast), or one request at a time; newest position wins ----
let ops = [], busy = false, ws = null, wsOk = false, wsTries = 0, frame = 0;
function op(o) {
  const last = ops[ops.length - 1];
  if (o[0] === "a" && last && last[0] === "a") { last[1] = o[1]; last[2] = o[2]; } else ops.push(o);
  flush();
}
function wsStart() {
  if (ws || wsTries > 2 || !("WebSocket" in window)) return;
  try { ws = new WebSocket("wss://" + location.host + "/ws?token=" + encodeURIComponent(TOKEN)); } catch (e) { wsTries++; ws = null; return; }
  const me = ws;
  ws.onopen = () => { wsOk = true; wsTries = 0; flush(); };
  ws.onclose = () => { if (ws !== me) return; if (!wsOk) wsTries++; ws = null; wsOk = false; setTimeout(wsStart, 1000); };
  ws.onmessage = e => { try { const j = JSON.parse(e.data); if (j.error) status(j.error, true); } catch (x) {} };
}
document.addEventListener("visibilitychange", () => { if (document.hidden && ws) { const w = ws; ws = null; wsOk = false; w.close(); } else wsStart(); });
async function flush() {
  if (!ops.length) return;
  if (wsOk) {
    if (!frame) frame = requestAnimationFrame(() => {
      frame = 0;
      if (!wsOk) return flush();
      if (ws.bufferedAmount > 256) return flush();
      const send = ops; ops = []; ws.send(JSON.stringify({ ops: send }));
    });
    return;
  }
  if (busy) return;
  const send = ops; ops = []; busy = true;
  try {
    const r = await fetch(`/mouse?token=${encodeURIComponent(TOKEN)}`, { method: "POST", body: JSON.stringify({ ops: send }) });
    const j = await r.json(); if (!j.ok) status(j.error || "Mouse error", true); else if (st.className) status("");
  } catch (e) { status("Can't reach the deck", true); }
  busy = false; if (ops.length) flush();
}

// ---- reading the phone's angle ----
let ori = null, gotEvent = false;
function onOri(e) { if (e.alpha == null) return; gotEvent = true; ori = [e.alpha, e.beta, e.gamma]; tick(); }
function pointing(axis) {  // direction the phone points, as [yaw, pitch] in degrees
  const a = ori[0] * D2R, b = ori[1] * D2R, g = ori[2] * D2R;
  const ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cg = Math.cos(g), sg = Math.sin(g);
  const v = axis === "back" ? [-(ca * sg + sa * sb * cg), -(sa * sg - ca * sb * cg), -cb * cg]   // camera end
                            : [-sa * cb, ca * cb, sb];                                          // top edge
  return [Math.atan2(v[0], v[1]) / D2R, Math.asin(Math.max(-1, Math.min(1, v[2]))) / D2R];
}
function bestAxis() {
  const t = pointing("top"), k = pointing("back");
  return Math.abs(t[1]) <= Math.abs(k[1]) ? "top" : "back";  // whichever points more level at the screen
}

let CAL = null, mode = "start", calStep = 0, tl = null, axis = "top";
try { CAL = JSON.parse(localStorage.getItem("air-cal") || "null"); } catch (e) {}
let smooth = 0.25; try { smooth = +(localStorage.getItem("air-smooth") || 0.25); } catch (e) {}
let sx = 0.5, sy = 0.5, sentX = -1, sentY = -1, paused = false, freezeUntil = 0, dot = null, readout = null;

function target() {
  const [yaw, pitch] = pointing(CAL.axis);
  return [Math.max(0, Math.min(1, wrap(yaw - CAL.y0) / CAL.ys)), Math.max(0, Math.min(1, (pitch - CAL.p0) / CAL.ps))];
}
function tick() {
  if (mode === "cal" && readout) {
    const p = pointing(calStep === 0 ? bestAxis() : axis);
    readout.textContent = `turn ${p[0].toFixed(1)}°   tilt ${p[1].toFixed(1)}°`;
  }
  if (mode !== "live" || !CAL) return;
  const [tx, ty] = target();
  const d = Math.hypot(tx - sx, ty - sy), k = Math.min(1, (1 - smooth) * 0.5 + d * 10);
  sx += (tx - sx) * k; sy += (ty - sy) * k;
  if (dot) { dot.style.left = (sx * 100) + "%"; dot.style.top = (sy * 100) + "%"; }
  if (paused || performance.now() < freezeUntil) return;
  if (Math.abs(sx - sentX) + Math.abs(sy - sentY) < 0.0008) return;
  sentX = sx; sentY = sy;
  op(["a", +sx.toFixed(4), +sy.toFixed(4)]);
}

// ---- screens ----
async function start() {
  if (!window.isSecureContext) return showStart("This page has to be opened over https. Go back to the deck and tap Air mouse again.");
  try {
    if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function") {
      const r = await DeviceOrientationEvent.requestPermission();
      if (r !== "granted") return showStart("Motion access was refused. Close this page completely, open it again and tap Allow.");
    }
  } catch (e) { return showStart("Couldn't ask for motion access: " + e.message); }
  window.addEventListener("deviceorientation", onOri);
  wsTries = 0; wsStart();
  try { if (navigator.wakeLock) await navigator.wakeLock.request("screen"); } catch (e) {}
  setTimeout(() => { if (!gotEvent) showStart("No motion data from the phone. Check the certificate is trusted (see below) and try again."); }, 1500);
  CAL ? showLive() : showCal();
}
function showStart(problem) {
  mode = "start"; stage.innerHTML = "";
  stage.append(el("h1", null, "Point the phone, move the mouse"));
  stage.append(el("p", null, "Hold the phone like a TV remote with the top edge (or the camera) pointing at your screen. A quick calibration tells the deck where your screen's corners are."));
  if (problem) { const w = el("div", "warn"); w.append(el("b", null, "Problem: "), document.createTextNode(problem)); stage.append(w); }
  const go = el("button", "big", "START"); go.onclick = start; stage.append(go);
  const help = el("div"); help.append(el("p", null, "If it can't read the motion sensors:"));
  const ol = el("ol");
  for (const s of ["Open the deck in Safari and tap Air mouse, then Install certificate.",
                   "iPhone Settings: General, VPN & Device Management, Phone Deck CA, Install.",
                   "Settings: General, About, Certificate Trust Settings: turn on Phone Deck CA.",
                   "Come back here and tap START."]) ol.append(el("li", null, s));
  help.append(ol); stage.append(help);
}
function showCal() {
  mode = "cal"; calStep = 0; tl = null; stage.innerHTML = ""; status("");
  stage.append(el("h1", null, "Calibrate"));
  const msg = el("p"); stage.append(msg);
  const scr = el("div", "scr"); const c1 = el("em", "tl"), c2 = el("em", "br"); scr.append(c1, c2); stage.append(scr);
  readout = el("div", "read", "…"); stage.append(readout);
  const set = el("button", "big", "SET"); stage.append(set);
  const draw = () => {
    c1.classList.toggle("hot", calStep === 0); c2.classList.toggle("hot", calStep === 1);
    msg.textContent = calStep === 0 ? "1 of 2: point at the TOP-LEFT corner of your computer screen, then tap SET."
                                    : "2 of 2: now point at the BOTTOM-RIGHT corner, then tap SET.";
  };
  set.onclick = () => {
    if (!ori) return status("No motion data yet", true);
    if (calStep === 0) { axis = bestAxis(); tl = pointing(axis); calStep = 1; draw(); return; }
    const br = pointing(axis), ys = wrap(br[0] - tl[0]), ps = br[1] - tl[1];
    if (Math.abs(ys) < 2 || Math.abs(ps) < 1.5) { status("Corners too close - try again", true); calStep = 0; return draw(); }
    CAL = { axis, y0: tl[0], ys, p0: tl[1], ps };
    try { localStorage.setItem("air-cal", JSON.stringify(CAL)); } catch (e) {}
    showLive();
  };
  draw();
}
function showLive() {
  mode = "live"; readout = null; stage.innerHTML = ""; status("Ready");
  const scr = el("div", "scr"); dot = el("i"); scr.append(dot); stage.append(scr);
  const click = el("div"); click.id = "click"; click.innerHTML = "CLICK<small>tap = left click &middot; hold = right click</small>";
  let timer = null, fired = false;
  click.addEventListener("touchstart", e => {
    e.preventDefault(); click.classList.add("down"); fired = false; freezeUntil = performance.now() + 60000;  // hold still while tapping
    timer = setTimeout(() => { fired = true; op(["c", "right"]); click.classList.remove("down"); }, 550);
  }, { passive: false });
  const end = e => { e.preventDefault(); clearTimeout(timer); click.classList.remove("down");
    if (!fired) op(["c", "left"]); freezeUntil = performance.now() + 150; };
  click.addEventListener("touchend", end, { passive: false });
  click.addEventListener("touchcancel", () => { clearTimeout(timer); click.classList.remove("down"); freezeUntil = 0; });
  stage.append(click);
  const r1 = el("div", "row");
  const drag = el("button", "btn", "Hold to drag");
  drag.addEventListener("touchstart", e => { e.preventDefault(); drag.classList.add("on"); op(["d", "left"]); }, { passive: false });
  const dragEnd = e => { e.preventDefault(); if (drag.classList.contains("on")) { drag.classList.remove("on"); op(["u", "left"]); } };
  drag.addEventListener("touchend", dragEnd, { passive: false }); drag.addEventListener("touchcancel", dragEnd, { passive: false });
  const pause = el("button", "btn", "Pause");
  pause.onclick = () => { paused = !paused; pause.classList.toggle("on", paused); pause.textContent = paused ? "Paused" : "Pause"; status(paused ? "Paused" : "Ready"); };
  r1.append(drag, pause); stage.append(r1);
  const r2 = el("div", "row");
  const centre = el("button", "btn", "Re-centre");
  centre.onclick = () => { if (!ori) return; const [yaw, pitch] = pointing(CAL.axis);
    CAL.y0 = wrap(yaw - CAL.ys / 2); CAL.p0 = pitch - CAL.ps / 2;
    try { localStorage.setItem("air-cal", JSON.stringify(CAL)); } catch (e) {} status("Centred"); };
  const recal = el("button", "btn", "Calibrate");
  recal.onclick = showCal;
  r2.append(centre, recal); stage.append(r2);
  const sl = el("label", "sl"); sl.append("Fast");
  const rg = el("input"); rg.type = "range"; rg.min = 0; rg.max = 0.9; rg.step = 0.05; rg.value = smooth;
  rg.oninput = () => { smooth = +rg.value; try { localStorage.setItem("air-smooth", smooth); } catch (e) {} };
  sl.append(rg, "Steady"); stage.append(sl);
  stage.append(el("p", "read", "Tip: point at the middle of the screen and tap Re-centre if it drifts."));
}
showStart();
</script></body></html>
"""


# ------------------------------------------------------------------ weather ---
_weather_cache = {"at": 0, "data": None}


_geo_cache = {}


def geocode(place):
    """Town name -> (lat, lon, nice name) using Open-Meteo's free geocoding. Falls back to London."""
    import urllib.request
    from urllib.parse import quote as q
    if place in _geo_cache:
        return _geo_cache[place]
    try:
        url = "https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&format=json&name=" + q(place)
        req = urllib.request.Request(url, headers={"User-Agent": "PhoneDeck/1.0"})
        res = (json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8")).get("results") or [])[0]
        out = (float(res["latitude"]), float(res["longitude"]), res.get("name") or place)
    except Exception:
        out = (51.5074, -0.1278, place)
    _geo_cache[place] = out
    return out


def get_weather(cfg):
    """Next hours from Open-Meteo (free, no key). Cached for 15 minutes."""
    import time
    import urllib.request
    if _weather_cache["data"] and time.time() - _weather_cache["at"] < 900:
        return _weather_cache["data"]
    w = cfg.get("weather") or {}
    place = (w.get("place") or "London").strip()
    if w.get("latitude") is not None and w.get("longitude") is not None:
        lat, lon = float(w["latitude"]), float(w["longitude"])
    else:
        lat, lon, place = geocode(place)
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
           "&current=temperature_2m,weather_code,is_day"
           "&hourly=temperature_2m,precipitation_probability,weather_code,is_day"
           "&forecast_hours=9&timezone=auto" % (lat, lon))
    req = urllib.request.Request(url, headers={"User-Agent": "PhoneDeck/1.0"})
    raw = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
    cur, hr = raw.get("current") or {}, raw.get("hourly") or {}
    hours = []
    for i, t in enumerate(hr.get("time") or []):
        def pick(k):
            v = hr.get(k) or []
            return v[i] if i < len(v) else None
        hours.append({"time": str(t)[11:16], "temp": pick("temperature_2m"), "rain": pick("precipitation_probability"),
                      "code": pick("weather_code"), "day": pick("is_day")})
    data = {"place": place, "temp": cur.get("temperature_2m"), "code": cur.get("weather_code"),
            "day": cur.get("is_day", 1), "hours": hours[1:9]}
    _weather_cache.update(at=time.time(), data=data)
    return data


# ---------------------------------------------------------- remote keyboard ---
_type_lock = threading.Lock()


def remote_type(msg):
    """msg: {"backspaces": n, "text": "...", "key": "enter", "combo": ["mod", "c"]} - done in that order."""
    from pynput.keyboard import Key
    kb = keyboard()
    with _type_lock:
        for _ in range(max(0, min(int(msg.get("backspaces") or 0), 500))):
            kb.press(Key.backspace)
            kb.release(Key.backspace)
        text = msg.get("text") or ""
        if text:
            kb.type(text[:5000])
        if msg.get("key"):
            press_hotkey([msg["key"]])
        if msg.get("combo"):
            mod = "cmd" if OS_NAME == "mac" else "ctrl"
            press_hotkey([mod if k == "mod" else k for k in msg["combo"]][:5])


# ------------------------------------------------------------- file sharing ---
def share_dirs(cfg):
    base = Path(os.path.expandvars(os.path.expanduser(
        cfg.get("share_folder") or str(Path.home() / "Downloads" / "Phone Deck"))))
    inbox, outbox = base / "From phone", base / "To phone"
    for f in (inbox, outbox):
        f.mkdir(parents=True, exist_ok=True)
    return inbox, outbox


def safe_name(name):
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name).strip(" .")
    return (name or "file")[:150]


def unique_path(folder, name):
    stem, ext = os.path.splitext(name)
    path, n = folder / name, 1
    while path.exists():
        path = folder / f"{stem} ({n}){ext}"
        n += 1
    return path


# -------------------------------------------------------------------- mouse ---
_mouse = None
_http_pad = None
_mouse_lock = threading.Lock()
_screen = None


def mouse_ctl():
    global _mouse
    if _mouse is None:
        screen_size()  # sets DPI awareness on Windows first, so positions are in real pixels
        from pynput.mouse import Controller
        _mouse = Controller()
    return _mouse


def screen_size():
    """Main screen size in pixels (for the Air mouse, which points at an exact spot)."""
    global _screen
    if _screen:
        return _screen
    try:
        if OS_NAME == "windows":
            import ctypes
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
            _screen = (ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1))
        elif OS_NAME == "mac":
            import ctypes
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cg.CGMainDisplayID.restype = ctypes.c_uint32
            cg.CGDisplayPixelsWide.restype = cg.CGDisplayPixelsHigh.restype = ctypes.c_size_t
            d = cg.CGMainDisplayID()
            _screen = (int(cg.CGDisplayPixelsWide(d)), int(cg.CGDisplayPixelsHigh(d)))
        else:
            out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=3).stdout
            cur = out.split("current ", 1)[1].split(",", 1)[0].split(" x ")
            _screen = (int(cur[0]), int(cur[1]))
    except Exception:
        _screen = (1920, 1080)
    return _screen


def mouse_ops(ops):
    """ops from the phone, done in order:
    ["m", dx, dy] move  ["w", n] scroll (+ = up)  ["a", x, y] point at x,y (0..1 of the screen)
    ["c", btn] click  ["dc", btn] double-click  ["d", btn] press  ["u", btn] release   (btn: left/right/middle)"""
    from pynput.mouse import Button
    buttons = {"left": Button.left, "right": Button.right, "middle": Button.middle}
    m = mouse_ctl()
    with _mouse_lock:
        for op in list(ops)[:300]:
            kind = op[0]
            if kind == "m":
                m.move(max(-4000, min(4000, int(op[1]))), max(-4000, min(4000, int(op[2]))))
            elif kind == "w":
                m.scroll(0, max(-50, min(50, int(op[1]))))
            elif kind == "a":
                w, h = screen_size()
                x, y = (max(0.0, min(1.0, float(v))) for v in op[1:3])
                m.position = (round(x * (w - 1)), round(y * (h - 1)))
            elif kind in ("c", "dc", "d", "u"):
                b = buttons.get(op[1] if len(op) > 1 else "left", Button.left)
                if kind == "c":
                    m.click(b, 1)
                elif kind == "dc":
                    m.click(b, 2)
                elif kind == "d":
                    m.press(b)
                else:
                    m.release(b)


# --------------------------------------------------------------- websocket ---
def ws_serve(handler, on_message):
    """Takes over an HTTP request that asked for a WebSocket, and streams messages to on_message(bytes, send)."""
    import base64
    import hashlib
    key = handler.headers.get("Sec-WebSocket-Key", "")
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    handler.close_connection = True
    handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
    handler.wfile.flush()
    try:
        handler.connection.settimeout(None)
    except OSError:
        pass
    rfile, lock = handler.rfile, threading.Lock()

    def send(data, op=1):
        if isinstance(data, str):
            data = data.encode()
        n = len(data)
        head = bytes((0x80 | op, n)) if n < 126 else bytes((0x80 | op, 126)) + n.to_bytes(2, "big")
        with lock:
            handler.wfile.write(head + data)
            handler.wfile.flush()

    try:
        while True:
            h = rfile.read(2)
            if len(h) < 2:
                return
            op, n = h[0] & 0x0F, h[1] & 0x7F
            if n == 126:
                n = int.from_bytes(rfile.read(2), "big")
            elif n == 127:
                n = int.from_bytes(rfile.read(8), "big")
            if n > 65536 or not h[1] & 0x80:
                return
            mask = rfile.read(4)
            data = bytearray(rfile.read(n))
            for i in range(n):
                data[i] ^= mask[i & 3]
            if op == 8:
                send(b"", 8)
                return
            if op == 9:
                send(bytes(data), 10)
            elif op in (1, 2):
                on_message(bytes(data), send)
    except (OSError, ValueError):
        return


PAD_BUTTONS = {"A": "A", "B": "B", "X": "X", "Y": "Y", "LB": "LEFT_SHOULDER", "RB": "RIGHT_SHOULDER",
               "BACK": "BACK", "START": "START", "GUIDE": "GUIDE", "LS": "LEFT_THUMB", "RS": "RIGHT_THUMB",
               "UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT"}
GAMEPAD_HINT = ("The joypad needs the vgamepad library (it also installs the ViGEmBus controller driver). "
                "On the PC run:  py -m pip install vgamepad   then restart the deck.")


WHEEL_BUTTONS = ["LB", "RB", "Y", "X", "BACK", "A", "B", "START"]  # vJoy buttons 1..8: shift-, shift+, DRS, PIT, BOX, OK, RADIO, MENU
VJOY_HINT = ("The wheel shows as an Xbox controller. To make it a separate wheel device (steering, throttle and brake on "
             "their own axes), install vJoy and run  py -m pip install pyvjoy  - see the README.")


class VJoyWheel:
    """The F1 wheel as a vJoy joystick: X = steering, Y = throttle, Z = brake, buttons 1-8."""

    def __init__(self, device_id=1):
        import pyvjoy
        self.j = pyvjoy.VJoyDevice(int(device_id))

    def apply(self, s):
        c = lambda v, lo=-1.0: max(lo, min(1.0, float(v or 0)))
        d = self.j.data
        d.wAxisX = int(0x1 + (c(s.get("lx")) + 1) / 2 * 0x7FFF)
        d.wAxisY = int(0x1 + c(s.get("rt"), 0.0) * 0x7FFF)
        d.wAxisZ = int(0x1 + c(s.get("lt"), 0.0) * 0x7FFF)
        mask = 0
        for b in s.get("b") or []:
            if b in WHEEL_BUTTONS:
                mask |= 1 << WHEEL_BUTTONS.index(b)
        d.lButtons = mask
        self.j.update()

    def release(self):
        self.apply({})


class PadSession:
    """One virtual controller per phone connection (two phones = two players).
    Joypad = Xbox 360 controller (ViGEm). Wheel = vJoy wheel when vJoy is installed, else the Xbox controller.
    The phone sends its whole state ~4 times a second (and on every change); if it goes quiet,
    everything is released so a car never keeps accelerating on its own."""

    def __init__(self, cfg=None, idle_unplug=0):
        self.cfg = cfg or {}
        self.pad, self.vg, self.wheel, self.held, self.last, self.alive = None, None, None, set(), 0.0, True
        self.idle_unplug, self.info_sent, self.notice = idle_unplug, False, ""
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _wheel(self):
        if self.wheel is None:
            out = str(self.cfg.get("wheel_output", "auto")).lower()
            if out == "xbox" or OS_NAME != "windows":
                self.wheel = False
            else:
                try:
                    self.wheel = VJoyWheel(self.cfg.get("vjoy_device", 1))
                except Exception as e:
                    self.wheel = False
                    if out == "vjoy":
                        raise RuntimeError("vJoy isn't ready: " + str(e) + ". " + VJOY_HINT)
                    self.notice = VJOY_HINT
        return self.wheel

    def _open(self):
        if self.pad is None:
            if OS_NAME == "mac":
                raise RuntimeError("Game controllers only work on Windows (and Linux) - macOS has no virtual controller driver")
            try:
                import vgamepad as vg
            except ImportError:
                raise RuntimeError(GAMEPAD_HINT)
            self.vg, self.pad = vg, vg.VX360Gamepad()
        return self.pad

    def apply(self, s):
        import time
        self.last = time.time()
        if s.get("kind") == "wheel" and self._wheel():
            self.wheel.apply(s)
            return
        pad = self._open()
        want = {b for b in (s.get("b") or []) if b in PAD_BUTTONS}
        for b in self.held - want:
            pad.release_button(button=getattr(self.vg.XUSB_BUTTON, "XUSB_GAMEPAD_" + PAD_BUTTONS[b]))
        for b in want - self.held:
            pad.press_button(button=getattr(self.vg.XUSB_BUTTON, "XUSB_GAMEPAD_" + PAD_BUTTONS[b]))
        self.held = want
        f = lambda k, lo=-1.0: max(lo, min(1.0, float(s.get(k) or 0)))
        pad.left_joystick_float(x_value_float=f("lx"), y_value_float=f("ly"))
        pad.right_joystick_float(x_value_float=f("rx"), y_value_float=f("ry"))
        pad.left_trigger_float(value_float=f("lt", 0.0))
        pad.right_trigger_float(value_float=f("rt", 0.0))
        pad.update()

    def release(self):
        if self.wheel:
            try:
                self.wheel.release()
            except Exception:
                pass
        if self.pad is not None:
            try:
                self.pad.reset()
                self.pad.update()
            except Exception:
                pass
        self.held = set()

    def _watchdog(self):
        import time
        while self.alive:
            time.sleep(0.3)
            if self.last and time.time() - self.last > 1.2:
                self.release()
                self.last = 0
                self.quiet_since = time.time()
            if self.idle_unplug and self.pad is not None and not self.last and \
                    time.time() - getattr(self, "quiet_since", time.time()) > self.idle_unplug:
                self.pad = None  # nobody is using it: unplug the virtual controller

    def close(self):
        self.alive = False
        self.release()
        self.pad = None  # the virtual controller unplugs


def mouse_message(data, send, session=None):
    try:
        msg = json.loads(data)
        if "pad" in msg:
            if session is None:
                raise RuntimeError("No controller session")
            session.apply(msg["pad"] or {})
            if session.notice and not session.info_sent:
                session.info_sent = True
                send(json.dumps({"info": session.notice}))
        else:
            mouse_ops(msg.get("ops") or [])
    except ModuleNotFoundError:
        send(json.dumps({"error": "pynput isn't installed. On the computer run: " + install_hint()}))
    except Exception as e:
        send(json.dumps({"error": str(e)}))


# ------------------------------------------------------------------- https ---
def cert_names(cfg):
    ips = set(all_ipv4()) | {"127.0.0.1"}
    host = socket.gethostname()
    return sorted(ips), sorted({"localhost", host, host.split(".")[0] + ".local"})


class HttpsDeck(ThreadingHTTPServer):
    """The same deck on a second port, over HTTPS - needed only for the Air mouse (iPhone motion sensors)."""
    daemon_threads = True

    def __init__(self, addr, handler, cfg):
        super().__init__(addr, handler)
        self.cfg, self._ctx, self._at = cfg, None, 0

    def context(self):
        import ssl
        import time
        if self._ctx is None or time.time() - self._at > 20:  # addresses change (Wi-Fi, USB cable)
            import devcert
            ips, dns = cert_names(self.cfg)
            chain, key, _ = devcert.ensure(str(HERE / "certs"), ips, dns)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(chain, key)
            self._ctx, self._at = ctx, time.time()
        return self._ctx

    def finish_request(self, request, client_address):
        request.settimeout(15)
        try:
            request = self.context().wrap_socket(request, server_side=True)
        except Exception:
            return  # e.g. the phone said "not trusted" - it shows its own warning
        super().finish_request(request, client_address)


def make_handler(cfg):
    profiles = cfg["profiles"]
    token = cfg["token"]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _authorised(self, url):
            if parse_qs(url.query).get("token", [""])[0] == token:
                return True
            from http.cookies import SimpleCookie
            try:
                c = SimpleCookie(self.headers.get("Cookie") or "")
                return "deck_token" in c and c["deck_token"].value == token
            except Exception:
                return False

        def _blocked(self):
            if cfg.get("_mode") == "usb" and not is_usb_client(self.client_address[0]):
                self._send(403, "<h3 style='font-family:system-ui'>This deck is in USB mode. "
                                "Connect the iPhone with the cable and turn on Personal Hotspot.</h3>", "text/html")
                return True
            return False

        def do_GET(self):
            url = urlparse(self.path)
            if self._blocked():
                return
            if url.path == "/mode":
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self._send(403, json.dumps({"ok": False}))
                return self._send(200, json.dumps({"mode": cfg.get("_mode", "wifi")}))
            if url.path == "/":
                return self._send(200, PAGE, "text/html")
            if url.path == "/air":
                return self._send(200, AIR_PAGE, "text/html")
            if url.path == "/editor":  # the designer, editing this PC's config.json from the phone
                if not self._authorised(url):
                    return self._send(403, "<h3 style='font-family:system-ui'>Open the editor from the deck (Tools → Edit buttons).</h3>", "text/html")
                try:
                    body = (HERE / "editor.html").read_bytes()
                except OSError:
                    return self._send(404, "<h3 style='font-family:system-ui'>editor.html is missing - copy it next to deck.py.</h3>", "text/html")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Set-Cookie", f"deck_token={token}; Path=/; Max-Age=31536000; SameSite=Strict")
                self.end_headers()
                self.wfile.write(body)
                return
            if url.path == "/pico-info":  # tells the editor it's talking to a device it can save to
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                return self._send(200, json.dumps({"pico": True, "device": "PC", "pin": False, "version": "python"}))
            if url.path == "/config":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                return self._send(200, json.dumps(editable_config(cfg)))
            if url.path == "/game":
                return self._send(200, GAME_PAGE, "text/html")
            if url.path == "/ws":  # Mouse pad + Air mouse stream their moves through one open connection
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                if "websocket" not in (self.headers.get("Upgrade") or "").lower():
                    return self._send(400, json.dumps({"ok": False, "error": "WebSocket only"}))
                session = PadSession(cfg)
                try:
                    return ws_serve(self, lambda data, send: mouse_message(data, send, session))
                finally:
                    session.close()
            if url.path == "/deck-ca.crt":  # the certificate to install on the iPhone (public, not secret)
                try:
                    import devcert
                    ips, dns = cert_names(cfg)
                    data = devcert.ca_der(devcert.ensure(str(HERE / "certs"), ips, dns)[2])
                except Exception as e:
                    return self._send(500, json.dumps({"ok": False, "error": str(e)}))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-x509-ca-cert")
                self.send_header("Content-Disposition", 'attachment; filename="Phone-Deck.crt"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if url.path == "/connect":
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self._send(403, json.dumps({"ok": False, "error": "Open this on the computer"}))
                return self._send(200, connect_page(addresses_for(cfg.get("_mode", "wifi")), int(cfg.get("port", 8765)),
                                                    token, cfg.get("_mode", "wifi")), "text/html")
            if url.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/icon-192.png",
                            "/icon-512.png", "/favicon.ico", "/apple-touch-icon-180x180.png",
                            "/apple-touch-icon-180x180-precomposed.png", "/apple-touch-icon-120x120.png",
                            "/apple-touch-icon-120x120-precomposed.png"):
                name = "icon-192.png" if url.path == "/favicon.ico" else (
                    "apple-touch-icon.png" if url.path.startswith("/apple-touch-icon") else url.path.lstrip("/"))
                try:
                    data = (HERE / name).read_bytes()
                except OSError:
                    import base64
                    data = base64.b64decode(ICON_180 if name == "apple-touch-icon.png" else ICON_192)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(data)
                return
            if url.path == "/manifest.webmanifest":
                return self._send(200, json.dumps({"name": "Phone Deck", "short_name": "Deck",
                                                   "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                                                             {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}],
                                                   "display": "standalone", "orientation": "any",
                                                   "background_color": "#04060b", "theme_color": "#04060b"}),
                                  "application/manifest+json")
            if url.path == "/weather":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    return self._send(200, json.dumps({"ok": True, "weather": get_weather(cfg)}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": "Weather unavailable: " + str(e)}))
            if url.path == "/files":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    inbox, outbox = share_dirs(cfg)
                    items = sorted((f for f in outbox.iterdir() if f.is_file() and not f.name.startswith(".")),
                                   key=lambda f: f.stat().st_mtime, reverse=True)
                    files = [{"name": f.name, "size": f.stat().st_size} for f in items[:200]]
                    return self._send(200, json.dumps({"ok": True, "files": files,
                                                       "inbox": str(inbox), "outbox": str(outbox)}))
                except OSError as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            if url.path == "/download":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                name = parse_qs(url.query).get("name", [""])[0]
                _, outbox = share_dirs(cfg)
                path = outbox / safe_name(name)
                if safe_name(name) != name or not path.is_file():
                    return self._send(404, json.dumps({"ok": False, "error": "File not found"}))
                size = path.stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
                self.end_headers()
                with open(path, "rb") as fh:
                    shutil.copyfileobj(fh, self.wfile, 256 * 1024)
                print(f"  ⇣ Sent to phone: {name}")
                return
            if url.path == "/buttons":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token in address"}))
                def public(b):
                    out = {k: b.get(k) for k in ("label", "icon", "group", "color")}
                    if str(b.get("image", "")).startswith("data:image/"):
                        out["image"] = b["image"]
                    if b.get("type") == "stat":
                        out["stat"] = b.get("stat", "cpu")
                    if b.get("confirm"):
                        out["confirm"] = True
                    return out
                profs = [{"name": pr.get("name", "Profile"), "icon": pr.get("icon"), "color": pr.get("color"),
                          "sections": pr["sections"], "buttons": [public(b) for b in pr["buttons"]]}
                         for pr in profiles]
                return self._send(200, json.dumps({"ok": True, "profiles": profs,
                                                   "layout": cfg.get("layout", "flat"),
                                                   "screensaver": cfg.get("screensaver", {}),
                                                   "features": {"weather": (cfg.get("weather") or {}).get("enabled", True),
                                                                "mouse": True, "led": False, "gamepad": OS_NAME != "mac", "editor": True,
                                                                "tracker": cfg.get("_https_port") or False}}))
            if url.path == "/stats":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    return self._send(200, json.dumps({"ok": True, "stats": read_stats(profiles)}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            self._send(404, json.dumps({"ok": False, "error": "Not found"}))

        def do_POST(self):
            url = urlparse(self.path)
            if self._blocked():
                return
            if url.path == "/stop":  # only from this computer, with the token
                if self.client_address[0] not in ("127.0.0.1", "::1") or not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Not allowed"}))
                self._send(200, json.dumps({"ok": True}))
                print("  Stopped from this computer.")
                threading.Thread(target=lambda: (self.server.shutdown(), os._exit(0)), daemon=True).start()
                return
            if url.path == "/type":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 64 * 1024)
                    remote_type(json.loads(self.rfile.read(length) or b"{}"))
                    return self._send(200, json.dumps({"ok": True}))
                except ModuleNotFoundError:
                    return self._send(200, json.dumps({"ok": False, "error": "pynput isn't installed. On the computer run: " + install_hint()}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            if url.path == "/settings":  # the editor's "Save to PC"
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token - open the editor from the deck"}))
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 4 * 1024 * 1024)
                    msg = json.loads(self.rfile.read(length) or b"{}")
                    new = msg.get("config")
                    new = json.loads(new) if isinstance(new, str) else new
                    save_config_from_editor(cfg, new)
                    return self._send(200, json.dumps({"ok": True}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            if url.path == "/pad":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                global _http_pad
                if _http_pad is None:
                    _http_pad = PadSession(cfg, idle_unplug=5)
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 64 * 1024)
                    _http_pad.apply((json.loads(self.rfile.read(length) or b"{}")).get("pad") or {})
                    return self._send(200, json.dumps({"ok": True}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            if url.path == "/mouse":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 64 * 1024)
                    mouse_ops((json.loads(self.rfile.read(length) or b"{}")).get("ops") or [])
                    return self._send(200, json.dumps({"ok": True}))
                except ModuleNotFoundError:
                    return self._send(200, json.dumps({"ok": False, "error": "pynput isn't installed. On the computer run: " + install_hint()}))
                except Exception as e:
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
            if url.path == "/upload":
                if not self._authorised(url):
                    return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                limit = int(cfg.get("max_upload_mb", 4096)) * 1024 * 1024
                if length <= 0 or length > limit:
                    return self._send(413, json.dumps({"ok": False, "error":
                                      f"File too big (limit {limit // 1048576} MB)" if length else "Empty file"}))
                inbox, _ = share_dirs(cfg)
                name = safe_name(parse_qs(url.query).get("name", [""])[0])
                temp = inbox / (".part-" + secrets.token_hex(6))
                try:
                    left = length
                    with open(temp, "wb") as fh:
                        while left > 0:
                            chunk = self.rfile.read(min(left, 256 * 1024))
                            if not chunk:
                                raise ConnectionError("Upload interrupted")
                            fh.write(chunk)
                            left -= len(chunk)
                    final = unique_path(inbox, name)
                    os.replace(temp, final)
                except Exception as e:
                    remove_file(temp)
                    return self._send(200, json.dumps({"ok": False, "error": str(e)}))
                print(f"  ⇡ Received from phone: {final.name}  ->  {inbox}")
                return self._send(200, json.dumps({"ok": True, "name": final.name}))
            if not url.path.startswith("/press/"):
                return self._send(404, json.dumps({"ok": False, "error": "Not found"}))
            if not self._authorised(url):
                return self._send(403, json.dumps({"ok": False, "error": "Wrong token"}))
            try:
                _, _, pi, bi = url.path.split("/")
                button = profiles[int(pi)]["buttons"][int(bi)]
                output = run_action(cfg, button)
                print(f"  ▶ {button['label']}")
                self._send(200, json.dumps({"ok": True, "output": output}))
            except Exception as e:
                print(f"  ✖ {e}")
                self._send(200, json.dumps({"ok": False, "error": str(e)}))

    return Handler


VIRTUAL = ("vethernet", "wsl", "virtualbox", "vbox", "vmware", "hyper-v", "docker", "tailscale",
           "zerotier", "vpn", "utun", "tun", "tap", "loopback", "bridge", "br-", "virbr", "hamachi", "npcap")


def default_route_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


USB_PREFIX = "172.20.10."  # the network iPhone Personal Hotspot makes over the cable
USB_NAMES = ("apple mobile device", "iphone")


def all_ipv4():
    found = {}
    try:
        p = ps()
        stats = p.net_if_stats()
        for name, addrs in p.net_if_addrs().items():
            if name in stats and not stats[name].isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET:
                    found[a.address] = name
    except Exception:
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                found.setdefault(ip, "network")
        except OSError:
            pass
    return found


def usb_addresses():
    """This computer's address on the iPhone USB cable network (empty if not connected)."""
    return [(ip, name) for ip, name in all_ipv4().items()
            if ip.startswith(USB_PREFIX) or any(n in name.lower() for n in USB_NAMES)]


def addresses_for(mode):
    return usb_addresses() if mode == "usb" else candidate_addresses()


def is_usb_client(ip):
    return ip in ("127.0.0.1", "::1") or ip.startswith(USB_PREFIX) or any(
        ip.rsplit(".", 1)[0] == a.rsplit(".", 1)[0] for a, _ in usb_addresses())


def choose_mode(background):
    if "--usb" in sys.argv:
        return "usb"
    if "--wifi" in sys.argv or background or not sys.stdin or not sys.stdin.isatty():
        return "wifi"
    print("\n  How is the phone connected?")
    print("    1) Wi-Fi  (same network as this computer)")
    print("    2) USB cable  (works with a VPN - needs Personal Hotspot on the iPhone)")
    try:
        answer = input("  Choose 1 or 2 [1]: ").strip()
    except EOFError:
        answer = ""
    return "usb" if answer == "2" else "wifi"


def running_mode(port):
    import urllib.request
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/mode", timeout=1).read())["mode"]
    except Exception:
        return None


def candidate_addresses():
    """Every IPv4 address this computer has, best guess for the Wi-Fi/Ethernet one first."""
    found = {}
    try:
        p = ps()
        stats = p.net_if_stats()
        for name, addrs in p.net_if_addrs().items():
            if name in stats and not stats[name].isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET:
                    found[a.address] = name
    except Exception:
        pass
    main_ip = default_route_ip()
    if main_ip and main_ip not in found:
        found[main_ip] = "default"

    def score(item):
        ip, name = item
        n = name.lower()
        s = 0
        if ip.startswith(("127.", "169.254.")):
            s -= 100
        if any(v in n for v in VIRTUAL):
            s -= 50
        if ip.startswith("192.168."):
            s += 30
        elif ip.startswith("10."):
            s += 20
        elif ip.startswith("172."):
            s += 10
        if any(w in n for w in ("wi-fi", "wifi", "wlan", "wireless", "en0", "ethernet", "eth", "en1")):
            s += 15
        if ip == main_ip:
            s += 25
        return -s

    ranked = sorted(found.items(), key=score)
    return [(ip, name) for ip, name in ranked if not ip.startswith(("127.", "169.254."))] or [("127.0.0.1", "loopback")]


def enable_ansi():
    if OS_NAME == "windows":
        os.system("")  # turns on colour codes in the Windows console
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def add_firewall_rule(port, https_port=None):
    """Windows only: ask for admin rights and allow the deck through Windows Firewall."""
    if OS_NAME != "windows":
        print("  The firewall fix is for Windows. On a Mac, allow Python when macOS asks,")
        print("  or in System Settings -> Network -> Firewall -> Options.")
        return
    import ctypes
    args = (f'advfirewall firewall add rule name="Phone Deck" dir=in action=allow '
            f'protocol=TCP localport={port}{"," + str(https_port) if https_port else ""} profile=any')
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "netsh", args, None, 0)
    print("  Firewall rule requested - click Yes on the Windows prompt." if r > 32
          else "  Couldn't ask for admin rights. Run this in an admin terminal:\n    netsh " + args)


CONNECT_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Connect your phone</title>
<style>
 body{margin:0;background:#04060b;color:#d8f6ff;font:16px/1.5 system-ui,sans-serif;padding:32px 5vw}
 h1{font-size:30px;margin:0 0 6px;color:#fff} p{max-width:62ch;color:#a9c3cf}
 .qr{display:flex;flex-wrap:wrap;gap:24px;margin:24px 0}
 .card{background:#0b1220;border:1px solid #00e5ff55;border-radius:16px;padding:18px;box-shadow:0 0 24px -10px #00e5ff}
 .card.main{border-color:#00e5ff;box-shadow:0 0 30px -6px #00e5ff}
 .card svg{display:block;width:260px;height:260px;border-radius:8px}
 .card b{display:block;margin-top:10px;color:#fff} code{color:#7fefff;word-break:break-all;font-size:13px}
 .tag{display:inline-block;font-size:12px;background:#00e5ff22;color:#7fefff;border-radius:6px;padding:2px 8px;margin-top:6px}
 h2{font-size:20px;margin:28px 0 8px;color:#fff} li{margin:6px 0;color:#c4dbe4}
</style></head><body>
<h1>Scan with your iPhone camera</h1>
<p>Phone and computer must be on the same Wi-Fi. Start with the big code. If the page keeps loading, try the next one.</p>
<div class="qr">%CARDS%</div>
<h2>Still stuck loading?</h2>
<ul>
 <li><b>Windows Firewall</b> is the usual cause. Close the deck and run <code>python deck.py --firewall</code>, click Yes, then start the deck again.</li>
 <li>Make sure the phone isn't on a <b>guest network</b> or mobile data. Guest networks often block devices from talking to each other.</li>
 <li>Turn off any <b>VPN</b> on the computer or the phone.</li>
 <li>On a Mac, click <b>Allow</b> when it asks whether Python can accept incoming connections.</li>
 <li>Test it on the computer itself: <a href="%LOCAL%" style="color:#7fefff">open the deck here</a>. If that works, the problem is the network or the firewall, not the deck.</li>
</ul></body></html>"""


def connect_page(addresses, port, token, mode="wifi"):
    from qr import QR
    if mode == "usb" and not addresses:
        return ("<body style='background:#04060b;color:#d8f6ff;font:17px system-ui;padding:40px'>"
                "<h1>Waiting for the iPhone on USB…</h1><ol><li>Plug the iPhone into this computer with the cable.</li>"
                "<li>On the iPhone: Settings → Personal Hotspot → turn on <b>Allow Others to Join</b>.</li>"
                "<li>Tap <b>Trust</b> if the iPhone asks.</li><li>Reload this page.</li></ol></body>")
    cards = []
    for i, (ip, name) in enumerate(addresses):
        url = f"http://{ip}:{port}/?token={token}"
        cards.append(f'<div class="card{" main" if i == 0 else ""}">{QR(url).svg()}'
                     f'<b>{"Try this first" if i == 0 else "Alternative " + str(i)}</b>'
                     f'<code>{url}</code><br><span class="tag">{name}</span></div>')
    return (CONNECT_PAGE.replace("%CARDS%", "".join(cards))
            .replace("%LOCAL%", f"http://127.0.0.1:{port}/?token={token}"))


def python_for_background():
    """pythonw.exe on Windows so no console window appears."""
    exe = Path(sys.executable)
    if OS_NAME == "windows":
        w = exe.with_name("pythonw.exe")
        if w.exists():
            return str(w)
    return str(exe)


def start_in_background(mode="wifi"):
    kw = {}
    if OS_NAME == "windows":
        kw["creationflags"] = 0x00000008 | 0x08000000  # detached, no window
    else:
        kw["start_new_session"] = True
    subprocess.Popen([python_for_background(), str(HERE / "deck.py"), "--background", "--" + mode], cwd=str(HERE),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


def install_startup(remove=False, mode="wifi"):
    py, script = python_for_background(), str(HERE / "deck.py")
    flag = "--" + mode
    if OS_NAME == "windows":
        folder = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
        link = folder / "Phone Deck.lnk"
        if remove:
            remove_file(link)
            return print("  Removed: the deck won't start with Windows any more.")
        ps_cmd = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{link}');"
                  f"$s.TargetPath='{py}';$s.Arguments='\"{script}\" --background {flag}';"
                  f"$s.WorkingDirectory='{HERE}';$s.WindowStyle=7;$s.Description='Phone Deck';$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                           capture_output=True, text=True, creationflags=0x08000000)
        if r.returncode != 0 or not link.exists():
            return print("  Couldn't create the startup shortcut:\n  " + (r.stderr.strip() or "unknown error"))
        print(f"  Done. The deck will start silently in {mode.upper()} mode every time you log in to Windows.\n  Shortcut: {link}")
    elif OS_NAME == "mac":
        plist = Path.home() / "Library/LaunchAgents/com.phonedeck.plist"
        if remove:
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            remove_file(plist)
            return print("  Removed: the deck won't start at login any more.")
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.phonedeck</string>
  <key>ProgramArguments</key><array><string>{py}</string><string>{script}</string><string>--background</string><string>{flag}</string></array>
  <key>WorkingDirectory</key><string>{HERE}</string>
  <key>RunAtLoad</key><true/>
</dict></plist>
""", encoding="utf-8")
        subprocess.run(["launchctl", "load", str(plist)], capture_output=True)
        print("  Done. The deck will start at every login.\n"
              "  If key buttons don't work, allow Python in System Settings -> Privacy & Security -> Accessibility.")
    else:
        desk = Path.home() / ".config/autostart/phone-deck.desktop"
        if remove:
            remove_file(desk)
            return print("  Removed from autostart.")
        desk.parent.mkdir(parents=True, exist_ok=True)
        desk.write_text(f"[Desktop Entry]\nType=Application\nName=Phone Deck\n"
                        f"Exec=\"{py}\" \"{script}\" --background {flag}\nPath={HERE}\nX-GNOME-Autostart-enabled=true\n")
        print(f"  Done. Added to autostart: {desk}")


def stop_running_deck(port, token):
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/stop?token={token}", method="POST", data=b"")
        return json.loads(urllib.request.urlopen(req, timeout=3).read()).get("ok", False)
    except Exception:
        return False


def show_qr_window(cfg, port):
    import qr_window
    mode = "usb" if "--usb" in sys.argv else "wifi" if "--wifi" in sys.argv else running_mode(port) or "wifi"
    try:
        qr_window.show(lambda: addresses_for(mode), port, cfg["token"], lambda: start_in_background(mode),
                       lambda: stop_running_deck(port, cfg["token"]), mode)
    except ImportError:
        enable_ansi()
        addrs = addresses_for(mode)
        if not addrs:
            return print("  No USB connection to the iPhone yet. Plug it in and turn on Personal Hotspot.")
        print("  This Python has no window support (tkinter). Showing the QR code here instead:\n")
        from qr import QR
        url = f"http://{addrs[0][0]}:{port}/?token={cfg['token']}"
        print(QR(url).terminal() + f"\n\n    {url}\n")


def main():
    if "--list-devices" in sys.argv:
        return list_devices()
    background = "--background" in sys.argv
    if background:  # started at login or from the QR window: no console, messages go to deck.log
        try:
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > 1_000_000:
                LOG_PATH.unlink()
            log = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = log
        except OSError:
            pass
    cfg = load_config()
    port = int(cfg.get("port", 8765))
    if "--new-token" in sys.argv:
        remove_file(TOKEN_PATH)
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("token")
        if raw and raw != "auto":
            print('  config.json has a fixed "token" - change it there instead.')
            return
        load_token(None)
        print("  New token made - your old phone link no longer works. Showing the new QR code...")
        return show_qr_window(load_config(), port)
    if "--firewall" in sys.argv:
        return add_firewall_rule(port, cfg.get("https_port", 8443) or None)
    if "--install-startup" in sys.argv:
        return install_startup(mode="usb" if "--usb" in sys.argv else "wifi")
    if "--remove-startup" in sys.argv:
        return install_startup(remove=True)
    if "--stop" in sys.argv:
        if stop_running_deck(port, cfg["token"]):
            return print("  Phone Deck stopped.")
        return print("  The deck doesn't seem to be running (or it's an old version - end pythonw.exe in Task Manager).")
    if "--qr" in sys.argv:
        return show_qr_window(cfg, port)

    if not background:
        enable_ansi()
    missing = missing_modules()
    if missing:
        print(f"\n  ! This is Python {sys.version.split()[0]} at {sys.executable}")
        print(f"  ! It is missing: {', '.join(missing)}. Some buttons won't work until you run:")
        print(f"      {install_hint()}")
        print("    (or start the deck with the Python where you installed them, e.g.  py deck.py)")
    mode = cfg["_mode"] = choose_mode(background)
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(cfg))
    except OSError:
        print(f"\n  Port {port} is already in use - the deck is probably already running (maybe in the background).")
        print("  To see the QR code, run:  python deck.py --qr\n")
        return
    https_port = cfg.get("https_port", 8443)
    if https_port:
        try:
            https = HttpsDeck(("0.0.0.0", int(https_port)), make_handler(cfg), cfg)
            https.context()  # make the certificate now, so the first phone request is quick
            cfg["_https_port"] = int(https_port)
            threading.Thread(target=https.serve_forever, daemon=True).start()
        except Exception as e:
            print(f"  (Air mouse HTTPS port {https_port} not started: {e})")
    import time
    print(f"\n  [{time.strftime('%Y-%m-%d %H:%M')}] Phone Deck is running in {mode.upper()} mode.")
    if mode == "usb":
        print("  Only the iPhone on the USB cable can use it (not Wi-Fi, not the VPN).")
        threading.Thread(target=watch_usb, args=(port, cfg["token"]), daemon=True).start()
    else:
        print(f"    http://{candidate_addresses()[0][0]}:{port}/?token={cfg['token']}")
    flag = "--usb" if mode == "usb" else ""
    if not background:
        print(f"\n  QR code to scan:   py deck.py --qr")
        print(f"  Start with the PC: py deck.py --install-startup {flag}".rstrip())
        if OS_NAME == "windows" and mode == "wifi":
            print("  Stuck loading on the phone? Run  python deck.py --firewall  once (needs admin).")
        print("  Ctrl+C to stop.\n")
    if TOKEN_IS_NEW and not background:  # first run ever: show the QR straight away
        threading.Thread(target=start_qr_window_process, args=(mode,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")


def watch_usb(port, token):
    """Tell the user when the iPhone appears or disappears on the cable."""
    import time
    last = "start"
    while True:
        addrs = usb_addresses()
        ip = addrs[0][0] if addrs else None
        if ip != last:
            if ip:
                print(f"  iPhone connected by USB:  http://{ip}:{port}/?token={token}")
            else:
                print("  Waiting for the iPhone on USB: plug it in and turn on Personal Hotspot "
                      "(Settings -> Personal Hotspot -> Allow Others to Join).")
            last = ip
        time.sleep(3)


def start_qr_window_process(mode="wifi"):
    kw = {"creationflags": 0x08000000} if OS_NAME == "windows" else {}
    subprocess.Popen([python_for_background(), str(HERE / "deck.py"), "--qr", "--" + mode], cwd=str(HERE), **kw)


if __name__ == "__main__":
    main()
