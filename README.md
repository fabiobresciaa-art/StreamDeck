# Phone Deck

Turn an old iPhone (even one with a broken screen edge) into a futuristic **Stream Deck**: big neon
buttons in Safari that open apps, press shortcuts, play sounds, run commands, type text and show
PC usage. There's also a Files tool, a Keyboard tool, a Mouse pad, an Air mouse (point the phone at the screen)
and an OLED-friendly screen saver.

There are three ways to run it, and all of them use the same button layout (`config.json`):

| | **phone-deck** (Python) | **pico-deck** (Pico 2 W) | **zero-deck** (Pi Zero W / 2 W) |
|---|---|---|---|
| Runs on | Your own PC (Windows, Mac, Linux) | A Pico plugged in by USB | A Zero plugged in by USB |
| Computer needs | Python 3 + 3 libraries | Nothing: it's seen as a keyboard | Nothing: it's seen as a keyboard |
| Phone connects by | Same Wi-Fi (QR code) or USB cable | The Pico's own Wi-Fi | The Zero's own Wi-Fi (or home Wi-Fi) |
| Ready after plug-in | Starts with Windows | ~2 seconds | ~40 seconds |
| Good for | Home PC | Work laptop with VPN / no installs | Same as the Pico, if you have a Zero |
| Sounds, PC usage, Files, weather | ✅ | ❌ (keyboard only) | ❌ (keyboard only) |
| Keyboard tool, 🖱️ Mouse pad | ✅ | ✅ | ✅ |
| 🎯 Air mouse (point the phone) | ✅ | ✅ with the ZIG SIM app | ✅ |
| 💡 Board LED | ❌ | ✅ | ✅ |
| 🎮 Joypad, 🏎️ F1 wheel (Xbox controller for games) | ✅ Windows | ❌ | ❌ |
| Edit buttons from the phone | Designer | ✅ built in (PIN) | ✅ built in (PIN) |

## Folders

```
phone-deck/        Python deck for your own PC
  deck.py          the deck server: run this
  qr.py, qr_window.py, Show QR.pyw   QR code window to connect the phone
  devcert.py       makes the HTTPS certificate for the Air mouse
  config.json      your buttons, profiles and settings
  sounds/          soundboard files (.wav / .mp3)
  README.md        full guide
pico-deck/         Copy everything in here onto the Pico's CIRCUITPY drive
  boot.py          USB setup (keyboard only, hides the drive in work mode)
  code.py          Wi-Fi + web server
  deck_core.py     key presses and layouts (UK / US / IT)
  index.html       the deck page
  editor.html      the designer, for editing on the phone
  config.json      your buttons
  settings.example.toml   rename to settings.toml and fill in
  PICO-SETUP.md    full guide
zero-deck/         Copy this folder onto the Raspberry Pi Zero, then run setup.sh
  zero_deck.py     the deck server (same deck as the Pico)
  hid_gadget.py    makes the Zero a USB keyboard and mouse
  air.html         the Air mouse page
  setup.sh         one-time install: USB keyboard, hotspot, start at boot
  settings.example.toml   copy to settings.toml and fill in
  ZERO-SETUP.md    full guide
deck-designer.html  the designer page for building layouts in a browser
```

## Quick start: Python deck (home PC)
1. Install Python 3 from python.org. On Windows, tick **Add Python to PATH**.
2. In the `phone-deck` folder, run:
   ```
   py -m pip install pynput pygame-ce psutil
   py deck.py
   ```
3. Scan the QR code with the iPhone camera, then tap **Share → Add to Home Screen** in Safari.
4. To start it automatically when you log in: `py deck.py --install-startup`

Useful commands:

| Command | What it does |
|---|---|
| `py deck.py --wifi` | Connect over Wi-Fi |
| `py deck.py --usb` | Connect over the USB cable (iPhone Personal Hotspot) |
| `py deck.py --qr` | Show the QR code again |
| `py deck.py --stop` | Stop the deck |
| `py deck.py --new-token` | Make a new token (the old phone link stops working) |
| `py deck.py --remove-startup` | Stop it starting at login |
| `py deck.py --firewall` | Allow it through the Windows firewall |

See `phone-deck/README.md` for USB mode, Files, Keyboard and the screen saver.

## Quick start: Pico deck (work laptop)
1. Download **CircuitPython** for the Pico 2 W: https://circuitpython.org/board/raspberry_pi_pico2_w/
   Hold **BOOTSEL**, plug it in, and drag the `.uf2` onto the **RP2350** drive.
2. Copy everything in `pico-deck/` onto the **CIRCUITPY** drive.
3. Rename `settings.example.toml` to `settings.toml` and set your Wi-Fi password, PIN and keyboard layout.
4. On the iPhone, join the Pico's Wi-Fi and open **http://192.168.4.1**.
5. For work mode, delete `usb_drive_on` and replug. The Pico is then only a keyboard.

**Drive disappeared?** That's work mode. Go to **Tools → Settings → Show the USB drive next time**
on the phone, then replug. See `pico-deck/PICO-SETUP.md` for everything else.

## Quick start: Raspberry Pi Zero deck
1. Flash **Raspberry Pi OS Lite** with Raspberry Pi Imager (https://www.raspberrypi.com/software/). In
   Edit settings, set the hostname `phonedeck`, your home Wi-Fi, and turn on SSH.
2. From your PC, run `scp -r zero-deck YOURNAME@phonedeck.local:~` then `ssh YOURNAME@phonedeck.local`
3. On the Zero, run:
   ```
   cd zero-deck
   cp settings.example.toml settings.toml
   nano settings.toml
   sudo bash setup.sh
   ```
4. Plug the Zero's **USB** port (not PWR) into the laptop and wait ~40 s. Join its Wi-Fi and open **http://192.168.4.1**.

See `zero-deck/ZERO-SETUP.md` for home Wi-Fi mode, updates and troubleshooting.

## Editing the buttons
- **On a computer:** open the designer, build your layout, and use **Export** to save `config.json`.
- **On the Pico or Zero:** **Tools → ✏️ Edit buttons**, then **Save** with your PIN.
- Button types: open a website, open an app, hotkey (with hold), sound, stop sounds, PC usage tile,
  command, type text and LED.
- Each button can show an emoji or your own picture.

## Keep these out of GitHub
These files are private or made automatically. Don't upload them (`.gitignore` already lists them):
- `pico-deck/settings.toml` and `zero-deck/settings.toml`: your Wi-Fi password and PIN
- `phone-deck/token.txt`: your phone's access token
- `certs/` folders: the private keys for the Air mouse's HTTPS certificate
- `deck.log`, `__pycache__/`, `usb_drive_on`

`config.json` contains your commands and app paths. If you don't want people to see them, keep the
repository **private**.

## Security
- Only buttons listed in `config.json` can run. The phone can't send arbitrary commands.
- The Python deck needs a secret token in the link, and **Stop** only works from the PC itself.
- The Pico's and Zero's Wi-Fi are password protected, and editing needs the PIN.
- Ask IT before plugging anything into a work computer.

## Links
- CircuitPython for the Pico 2 W: https://circuitpython.org/board/raspberry_pi_pico2_w/
- Raspberry Pi Imager (for the Zero): https://www.raspberrypi.com/software/
- Python: https://www.python.org/downloads/
