# Phone Deck

Turn your iPhone into a Stream Deck: big buttons in Safari that control your computer.

## Setup (once)
1. Install Python 3 from python.org. On Windows, tick **"Add Python to PATH"**.
2. Open a terminal in this folder and run:
   ```
   pip install pynput pygame-ce psutil
   ```
3. Start it once by hand to check it works:
   ```
   python deck.py
   ```
   The first time, a window opens with a **QR code**. Scan it with the **iPhone Camera app** and tap the link. The phone must be on the same Wi-Fi.
4. In Safari, tap **Share → Add to Home Screen** to get a full-screen app icon.
5. Make it start with the computer:
   ```
   python deck.py --install-startup
   ```
   From then on the deck runs silently in the background whenever you log in, with no window. Messages go to `deck.log`. To undo this, run `python deck.py --remove-startup`.

### Wi-Fi or USB
When you run `py deck.py`, it asks how the phone is connected. To skip the question, start it with a mode:
- `py deck.py --wifi`: the phone and computer are on the same Wi-Fi.
- `py deck.py --usb`: the iPhone is plugged into the computer with a cable. Use this for a work computer with a VPN, or when there's no shared Wi-Fi.

**USB mode setup:**
1. **On the iPhone:** go to Settings → Personal Hotspot and turn on **Allow Others to Join**. This needs a SIM with a data plan that allows hotspot. If Personal Hotspot is missing or greyed out, USB mode can't work on that phone.
2. **On Windows:** install **Apple Devices** from the Microsoft Store, or iTunes. It provides the USB network driver.
3. Plug in the cable, tap **Trust** on the iPhone, then run `py deck.py --usb` and `py deck.py --qr --usb`.

**In USB mode, only the iPhone on the cable can use the deck.** Requests over Wi-Fi, the office network or the VPN are refused.

**Before using USB mode on a work computer:** ask IT first. Plugging in a phone with Personal Hotspot on gives the computer a second network connection. Some VPNs block it, and some company policies don't allow it.

To start in USB mode with the computer, run `py deck.py --install-startup --usb`.

### Home Screen icon
When you tap **Share → Add to Home Screen**, the deck uses its own icon: a grid of glowing neon keys. If you added
the deck before this update, delete the old icon and add it again to get the new one.

### Tools: Files and Keyboard
The Profiles screen has a **Tools** row that works with every profile.

**📁 Files**
- **Send to computer:** tap **Choose photos or files** and pick from Photos or the Files app. They're saved on the computer in `Downloads/Phone Deck/From phone`.
- **From computer:** put files in `Downloads/Phone Deck/To phone`, tap **Refresh**, then tap a file to download it to the iPhone.
- To use different folders, set `"share_folder"` in `config.json`. To change the upload size limit (4 GB by default), set `"max_upload_mb"`.

**⌨️ Keyboard**
- **Live:** every letter you type goes straight to the computer.
- **Write, then send:** write the whole text first, then tap **Type it** or **Type it + Enter**. This is good for messages, and emoji work too.
- **Special keys:** Esc, Tab, Backspace, Delete, Enter, the arrows, Home and End.
- **Modifiers:** tap Ctrl, Alt, Shift or Win, then a letter, for example Ctrl then C.
- **Shortcuts:** Copy, Paste, Cut, Undo, Redo, Select all, Save and Find. On a Mac these use ⌘ automatically.

### Tools: Mouse pad and Air mouse
**🖱️ Mouse pad** works like a laptop touchpad:
- Slide one finger to move the pointer, and tap to left-click.
- Use two fingers to scroll, or tap with two fingers to right-click.
- **Left** and **Right** work like real mouse buttons: hold one down while you slide on the pad to drag.
- **Drag lock** keeps the left button held down until you tap it again. **Speed** sets how fast the pointer moves.

**🎯 Air mouse:** point the phone at the screen and the pointer follows.
- It opens on a secure page (`https://…:8443`), because the iPhone only shares its motion sensors with secure pages.
- **Once:** on the Air mouse screen, tap **Install certificate** and Allow. Then go to iPhone **Settings → General → VPN & Device
  Management → Phone Deck CA → Install**, and **Settings → General → About → Certificate Trust Settings → turn on Phone Deck CA**.
  The certificate is made on your computer and is only for your deck. Its private key never leaves the `certs` folder.
- **Calibrate:** tap **Start** and allow motion access. Point at the **top-left** corner of your screen and tap Set, then the
  **bottom-right** corner and tap Set.
- **Using it:** tap the big area to click, or hold it to right-click. Hold **Hold to drag** while you point to drag. If the pointer
  drifts, point at the middle of the screen and tap **Re-centre**. The slider trades speed for steadiness.
- On Windows, run `py deck.py --firewall` again so port 8443 is allowed too.
- To switch the Air mouse off, set `"https_port": 0` in `config.json`.

### Tools: ✏️ Edit buttons and 🌙 Screen saver (on the phone)
- **✏️ Edit buttons** opens the designer on the phone, working directly on this PC's `config.json`. Change buttons, profiles
  and pictures, then tap **Save to PC**. The deck uses the changes straight away, with no restart and no PIN, because it's
  protected by your deck link. The previous version is kept as `config.json.bak`.
- **🌙 Screen saver** opens the same editor on the screen saver settings: clock style, colour, brightness, weather town,
  PC usage and the rest. Tap **Save to PC** when you're done.
- Saving from the phone never changes your token or port numbers.
- Keep `editor.html` next to `deck.py`.

### Home Screen icon
The icon is built into `deck.py`, so it works even if the PNG files are missing. If your Home Screen still shows a letter
or a screenshot, delete the shortcut, open the deck in Safari and tap **Share → Add to Home Screen** again. iOS saves the
icon at the moment you add it.

### Tools: 🎮 Joypad and 🏎️ F1 wheel (games)
Both turn the phone into a **virtual Xbox 360 controller** on the PC, so any game that supports a controller works:
Steam, Forza, F1, Assetto Corsa, emulators and so on.
- **Install once (Windows):** `py -m pip install vgamepad`. This also runs the installer for the **ViGEmBus** controller
  driver: accept, click Install, then Finish. Restart the deck afterwards. On macOS there's no virtual controller driver, so
  these two tiles don't appear there.
- **🎮 Joypad:** two sticks, a D-pad, A/B/X/Y, LB/RB, LT/RT, Back/Start/Guide and L3/R3. Every button works with several
  fingers at once. Hold the phone sideways. Two phones connected at the same time count as two players.
- **🏎️ F1 wheel:** hold the phone sideways like a steering wheel and **turn it to steer** (left stick). Your thumbs go on
  **Throttle** (RT) and **Brake** (LT): the higher your thumb, the harder you press. The top paddles shift down and up
  (LB / RB). Next to the screen are **DRS** (Y), **PIT** (X), **BOX** (Back), **OK** (A), **RADIO** (B) and **MENU** (Start).
  The lights fill up with the throttle.
  - Steering uses the motion sensors, so the wheel opens on the secure page with the same certificate as the Air mouse.
  - **Centre** sets "straight ahead". **Invert** swaps the steering direction if it's backwards. **Lock** sets how far you
    turn for full lock (45°, 90°, 135° or 180°).
  - Turn on **Portrait Orientation Lock** in Control Centre so the screen doesn't flip while you steer. The page turns
    itself sideways, and **⟲ flip** swaps which way.
- **Make the wheel a real wheel device (recommended, Windows):** without this, the wheel appears to games as an Xbox
  controller. With **vJoy** it becomes its own joystick device, with steering, throttle and brake on separate axes, which
  is what racing games expect from a wheel.
  1. Install vJoy from https://github.com/BrunnerInnovation/vJoy/releases. This fork is signed for Windows 10 and 11.
     Restart Windows if it asks.
  2. Open **Configure vJoy**, check that device **1** is enabled with the **X, Y and Z** axes and at least **8 buttons**,
     then click Apply.
  3. Run `py -m pip install pyvjoy`, then restart the deck.
  4. Open the wheel. The status line says "Wheel connected". If it says the wheel shows as an Xbox controller, vJoy isn't
     ready yet.
  5. In the game, pick **Wheel** (or a custom device) and map: steering = **X axis**, throttle = **Y axis**,
     brake = **Z axis**. The buttons are 1 SHIFT−, 2 SHIFT+, 3 DRS, 4 PIT, 5 BOX, 6 OK, 7 RADIO, 8 MENU.
  - The device is called "vJoy Device", so a game that only recognises branded wheels (Logitech and similar) may list it
    as a joystick. Map the axes as above.
  - In `config.json`, `"wheel_output": "vjoy"` forces vJoy and shows an error if it's missing, `"xbox"` always uses the
    Xbox controller, and `"auto"` (the default) uses vJoy when it's installed.
- With the Xbox controller instead: steering = left stick, throttle = RT, brake = LT. Each phone is exactly one
  controller, and an unused leftover controller unplugs itself after a few seconds.
- For safety, if the phone disconnects or goes to sleep, the PC releases every button and pedal within about a second.

### Screen saver
After a minute without a touch, the deck switches to a **black** screen with a dim futuristic clock. The iPhone's OLED
pixels are off where the screen is black, so this saves battery. The layout shifts slightly every minute so nothing burns
into the screen. Tap anywhere to wake it; the tap never presses a button.

**Set it up in the designer:** tap **🌙 Screen saver** for a live preview and all the settings:
- **Clock styles:** Neon, Orbit (rings for hours, minutes and seconds), Binary (lights), Radar (sweeping scanner) and Minimal.
- **Colour** (presets or any colour) and **brightness**.
- **Date, seconds and 12-hour clock** on or off.
- **Weather for the next hours:** type your town. Python deck only, because it needs internet.
- **A second clock** for another city, for example Milan.
- **A message**, for example ON AIR or DO NOT DISTURB.
- **PC usage:** CPU and RAM. Python deck only.
- **Starfield background:** slowly drifting stars. Uses a little more battery.

The settings are saved with your layout, as `"screensaver"` and `"weather"` in `config.json`. The weather comes from
Open-Meteo, which is free and needs no account.

### Stopping the deck
- If you started it in a Command Prompt, press **Ctrl+C** or close the window.
- If it's running in the background, run `py deck.py --stop`, or click **Stop deck** in the QR window.
- To start it again, run `py deck.py`, or click **Start deck** in the QR window.

### Showing the QR code again
You only need it for a new phone, after `--new-token`, or if the computer's network address changes. Run:
```
python deck.py --qr
```
Or double-click **Show QR.pyw**. The window shows the QR code and the link, lets you switch addresses, and says whether the deck is running. If it isn't, there's a **Start deck** button.

### If the phone keeps loading
- **Windows:** close the deck, run `python deck.py --firewall` once, click **Yes**, then start the deck again. Windows Firewall blocking the connection is the most common cause.
- Try the **other codes** on the Connect page. Computers with WSL, VirtualBox or a VPN have several network addresses, and only one of them is your Wi-Fi.
- Make sure the phone isn't on a **guest network**, on mobile data, or using a VPN.
- **Mac:** click **Allow** when macOS asks about incoming connections.

The first run creates a random security token and saves it in `token.txt`. It stays the same from then on, so your phone link and Home Screen icon keep working, even when you paste a new `config.json` from the designer or update the deck. **When you update, keep `token.txt`.**
- If you want a token you choose yourself, put it in `config.json` as `"token": "your-token"`.
- To make a new token (for example, if someone saw your link), run `python deck.py --new-token`, then scan the new QR code.

## Make Discord mute work
Discord only listens to global shortcuts that you set yourself. In Discord, go to **Settings → Keybinds → Add a Keybind**:
- **Toggle Mute** → `Ctrl+Shift+F9`
- **Toggle Deafen** → `Ctrl+Shift+F10`

## Soundboard
- Put `.wav`, `.ogg` or `.mp3` files in `sounds/` and add a button for each one in `config.json`.
- **For your friends in Discord or your stream viewers to hear the sounds**, install a virtual audio cable:
  - Windows: VB-Audio Virtual Cable
  - Mac: BlackHole
- Run `python deck.py --list-devices`. Put the cable's name in `"sound_output_device"`, then pick the cable as your microphone in Discord or OBS.
- If you leave the setting as `null`, sounds play only through your speakers.

## Editing buttons (`config.json`)
| type | what it does | fields |
|---|---|---|
| `open_url` | opens links/app links (`discord://`, `spotify:`, `steam://`) | `target` |
| `open_app` | launches a program | `target`: an exe name or full path (Windows), an app name (Mac) |
| `hotkey` | presses keys | `keys`, e.g. `["ctrl","shift","m"]`, `["mute"]`, `["f13"]` |
| `sound` | plays a sound file | `file` |
| `stop_sounds` | stops all sounds | — |
| `command` | runs a command, like typing it in a terminal | `command` (text, or one per system: `windows`/`mac`/`linux`); optional `cwd` (folder), `confirm`, `show_output`, `window` |
| `stat` | live usage tile, refreshed every 2 s | `stat`: `cpu`, `ram`, `gpu`, `disk`; for disk an optional `path` such as `"D:\\"` |

You can also set `label`, `icon` (any emoji), `group` (the section it belongs to) and `color`.

Buttons live inside `"profiles"` (Gaming, Development, Work, Training…). Each profile has its own `name`, `icon`, `color`, `sections` and `buttons`. The deck opens on the profile you used last, and **‹ Profiles** takes you back to the list.

`"layout": "folders"` shows the section tiles first, and tapping a tile opens its buttons. Set `"layout": "flat"` to show everything on one screen. Each section's tile icon and colour go under `"sections"`. Restart `deck.py` after you edit the file.

Example of a full path on Windows:
`"target": "C:\\Program Files\\OBS Studio\\bin\\64bit\\obs64.exe"`

## Command buttons
- The command runs exactly as written in `config.json`. The phone can only press the button; it can't send or change the command.
- `"confirm": true` means you tap twice (the tile pulses amber and says TAP AGAIN). Use it for Shut down, Restart and anything destructive.
- `"show_output": true` waits for the command (up to 30 s) and shows the last few lines on the phone. Good for `git status`, `git pull` or looking up your IP.
- `"window": true` (Windows) opens the command in its own console. Use it for things that keep running, like `npm run dev`.
- `"cwd"` is the folder to run in. `~` and `%USERPROFILE%` work.
- The Git and dev-server examples point to `Projects/my-app`. Change that to your real project folder.
- Shut down and Restart wait 5 seconds on Windows. Run `shutdown /a` within that time to cancel.

## Live usage tiles
- CPU and RAM show how much is in use now. Disk shows how full the drive is.
- GPU needs an NVIDIA card; it reads from `nvidia-smi`, which comes with the driver. Other cards show a dash.

## Tips
- To use it sideways, turn off **Portrait Orientation Lock** in Control Centre (the padlock icon). The deck switches to a wide layout by itself.
- If you added the deck to your Home Screen before this update, delete that icon and add it again.
- Stop the iPhone from locking: **Settings → Display & Brightness → Auto-Lock → Never**, and keep it on the charger.
- On a Mac, the first time you use a key button, allow Terminal under **System Settings → Privacy & Security → Accessibility**.
- If the phone can't connect, allow Python through your computer's firewall when it asks.
