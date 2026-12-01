# Phone Deck

Turn an old iPhone (even one with a broken screen edge) into a futuristic **Stream Deck**: big neon
buttons in Safari that open apps, press shortcuts, play sounds, run commands, type text and show
PC usage. There's also a Files tool, a Keyboard tool and an OLED-friendly screen saver.

There are two ways to run it, and both use the same button layout (`config.json`):

| | **phone-deck** (Python) | **pico-deck** (Raspberry Pi Pico 2 W) |
|---|---|---|
| Runs on | Your own PC (Windows, Mac, Linux) | A Pico plugged in by USB |
| Computer needs | Python 3 + 3 libraries | Nothing: it's seen as a keyboard |
| Phone connects by | Same Wi-Fi (QR code) or USB cable | The Pico's own Wi-Fi |
| Good for | Home PC | Work laptop with VPN / no installs |
| Sounds, PC usage, Files, weather | ✅ | ❌ (keyboard only) |
| Edit buttons from the phone | Designer | ✅ built in (PIN protected) |

## Folders

```
phone-deck/        Python deck for your own PC
  deck.py          the deck server: run this
  qr.py, qr_window.py, Show QR.pyw   QR code window to connect the phone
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
1. Install **CircuitPython** for the Pico 2 W: hold BOOTSEL, plug it in, and drag the `.uf2` onto **RP2350**.
2. Copy everything in `pico-deck/` onto the **CIRCUITPY** drive.
3. Rename `settings.example.toml` to `settings.toml` and set your Wi-Fi password, PIN and keyboard layout.
4. On the iPhone, join the Pico's Wi-Fi and open **http://192.168.4.1**.
5. For work mode, delete `usb_drive_on` and replug. The Pico is then only a keyboard.

**Drive disappeared?** That's work mode. Go to **Tools → Settings → Show the USB drive next time**
on the phone, then replug. See `pico-deck/PICO-SETUP.md` for everything else.

## Editing the buttons
- **On a computer:** open the designer, build your layout, and use **Export** to save `config.json`.
- **On the Pico:** **Tools → ✏️ Edit buttons**, then **Save to Pico** with your PIN.
- Button types: open a website, open an app, hotkey (with hold), sound, stop sounds, PC usage tile,
  command, type text and LED.
- Each button can show an emoji or your own picture.

## Keep these out of GitHub
These files are private or made automatically. Don't upload them (`.gitignore` already lists them):
- `pico-deck/settings.toml`: your Wi-Fi password and PIN
- `phone-deck/token.txt`: your phone's access token
- `deck.log`, `__pycache__/`, `usb_drive_on`

`config.json` contains your commands and app paths. If you don't want people to see them, keep the
repository **private**.

## Security
- Only buttons listed in `config.json` can run. The phone can't send arbitrary commands.
- The Python deck needs a secret token in the link, and **Stop** only works from the PC itself.
- The Pico's Wi-Fi is password protected, and editing needs the PIN.
- Ask IT before plugging anything into a work computer.
