# Phone Deck on the Raspberry Pi Pico 2 W

The Pico plugs into the laptop and shows up as an ordinary **keyboard**. It makes its own small
Wi-Fi network that only your iPhone joins. The laptop needs no software, no drivers and no network
changes, and your VPN doesn't matter.

Do steps 1–4 once, on your **home PC**.

## 1. Install CircuitPython (2 minutes)
1. Download the CircuitPython **.uf2** file for the Pico 2 W from
   https://circuitpython.org/board/raspberry_pi_pico2_w/ (the "DOWNLOAD .UF2 NOW" button, stable version).
2. **Hold the white BOOTSEL button** on the Pico and plug it into the PC with the cable. Let go once a
   drive called **RP2350** appears.
3. Drag the .uf2 file onto that drive. The Pico restarts and a new drive called **CIRCUITPY** appears.

## 2. Copy the deck files
Copy **everything in this folder except `pc-tools`** onto the CIRCUITPY drive and replace the files that are already there:
`boot.py`, `code.py`, `deck_core.py`, `index.html`, `editor.html`, `air.html`, `config.json`, `settings.toml`, `usb_drive_on`,
`apple-touch-icon.png`, `icon-192.png`, and the `certs` folder (for the Air mouse; make it with `py pc-tools/make_cert.py`).

If there's no `settings.toml` (for example, you downloaded the project from GitHub), rename
`settings.example.toml` to `settings.toml` first.

## 3. Check your settings
Open `settings.toml` on the CIRCUITPY drive with Notepad:
- `DECK_WIFI_NAME` / `DECK_WIFI_PASSWORD`: the Wi-Fi network your iPhone will join. A random
  password is already set, and you can change it if you want (at least 8 characters).
- `DECK_PIN`: needed to change the buttons from the phone.
- `DECK_LAYOUT`: `uk`, `us` or `it`. It has to match the keyboard layout of the computer the Pico is plugged into.
- `DECK_OS`: `windows` or `mac`.

Save the file. The Pico restarts by itself and its LED blinks when it's ready.

## 4. Connect the iPhone
1. On the iPhone, go to **Settings → Wi-Fi** and join **PhoneDeck** using the password from `settings.toml`.
   iOS will say "No Internet Connection". That's normal, so stay connected.
2. Open Safari and go to **http://192.168.4.1**
3. Tap **Share → Add to Home Screen**.
4. Try a button, for example **Desk → Pico LED → Blink**, or **Work → Apps → Notepad**.

## 5. Switch to work mode, then use it on the laptop
While the file `usb_drive_on` is on the drive, the Pico also shows up as a USB drive. That's handy for
setting up, but not wanted on a work laptop.
1. **Delete `usb_drive_on`** from the CIRCUITPY drive.
2. Unplug the Pico and plug it into the work laptop. It now shows up **only as a keyboard** called
   "Phone Deck Keyboard": no drive and no serial port.

## Changing buttons later (right on the phone)
1. On the deck, open **Tools → ✏️ Edit buttons**. This is the same designer, running on the Pico, and it
   works without internet.
2. Change, add, move or delete buttons. You can test them with the Test/Edit switch, just like the online designer.
3. Enter your PIN and tap **Save to Pico**. Go back to the deck and the new buttons are there.

You can still use the online designer instead: tap **Copy config.json** there, then paste it under
**Tools → Settings** on the deck.

Note: the Pico's buttons and the online designer don't sync with each other, because the Pico has no internet.
To move a layout from one to the other, use **Copy config.json** and **Import** in the designer.

If you need the USB drive back (for example to edit `settings.toml`), use **Settings → Show the USB drive
next time**, then plug the Pico into your home PC.

## What the buttons can do on the Pico
- **Shortcuts and media keys:** Teams mute and camera, Lock PC, volume, play/pause, and any key combination.
- **Open links and apps:** the Pico presses Win+R, types the address or program name, and presses Enter.
- **Type text:** snippets like "Kind regards," (button type `type_text`).
- **Keyboard app:** type on the iPhone and the text appears on the computer.
- **Pico LED:** on, off, toggle or blink (button type `led`).
- **Not on the Pico:** CPU/RAM tiles, sounds, file transfer and command output, because the Pico can only
  send keys. Emoji can't be typed by a keyboard either; the phone tells you when something was skipped.

## Mouse pad and LED
The Tools row has three more buttons:
- **🖱️ Mouse pad:** works like a touchpad. Slide to move, tap to click, use two fingers to scroll, or tap with two
  fingers to right-click. **Left** and **Right** work like real mouse buttons, and **Drag lock** keeps the left
  button held down until you tap it again.
- **💡 LED:** turns the Pico's green light on or off, or makes it blink. It's handy to check the Pico is listening.
- **🎯 Air mouse with ZIG SIM:** point the phone at the screen and the pointer goes to that spot. A web page can't
  read the iPhone's motion sensors without HTTPS, and the Pico's firmware can't finish the iPhone's secure handshake,
  so the free **ZIG SIM** app sends the motion straight to the Pico instead.
  1. Install **ZIG SIM** (or ZIG SIM PRO) from the App Store.
  2. ZIG SIM → **Settings**: Data Destination **OTHER APP**, Protocol **UDP**, IP Address **192.168.4.1**,
     Port Number **50000**, Message Format **JSON**, Message Rate **60**.
  3. ZIG SIM → **Sensor**: turn on **Gravity**, **Gyro** and **Touch**.
  4. Allow **Local Network** when iOS asks.
  5. On the deck, go to Tools → 🎯 Air mouse → **Calibrate**. Then open ZIG SIM and tap **Start**. Point at the top-left
     corner of your screen and tap ZIG SIM's screen, then point at the bottom-right corner and tap again. The Pico's light
     stays on while it's calibrating.
  6. In ZIG SIM, a tap is a left click and a two-finger tap is a right click. Hold one finger for 1 second to re-centre,
     or tap with three fingers to calibrate again.
  The calibration is saved on the Pico (in work mode).

The mouse needs the new `boot.py`. Copy `boot.py`, `code.py`, `deck_core.py` and `index.html`
onto the Pico, then unplug it and plug it back in. The computer then sees a mouse and a pointer as well as the keyboard.

## Screen saver
After 1 minute without a touch, the deck shows a dim clock on a black screen to save the phone's battery.
Tap to wake. The weather only appears with the Python deck at home, because the Pico has no internet.
To change the delay, add `"screensaver": {"after": 120}` to config.json, or `"enabled": false` to switch it off.

## If something goes wrong
- **Wrong characters** (for example `@` or `/`): `DECK_LAYOUT` doesn't match the computer's keyboard layout.
- **Win+R does nothing:** the work laptop may block the Run box. In `config.json`, add `"search": true` to
  that app button and the Pico will use the Start menu search instead.
- **The PhoneDeck Wi-Fi doesn't appear:** unplug and replug the Pico and wait about 5 seconds.
- **Starting completely over:** hold BOOTSEL while plugging in and copy the .uf2 again. Your files stay on the
  Pico. To get the drive back, use the phone's Settings page as described above.
