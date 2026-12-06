# Phone Deck on the Raspberry Pi Zero (W / WH / 2 W)

This works just like the Pico version. The Zero plugs into the laptop and shows up as an ordinary
**keyboard** called "Phone Deck Keyboard", and your iPhone joins the Zero's own Wi-Fi. The laptop needs no
software and no drivers, and the VPN doesn't matter.

It's the same deck, buttons, designer, Keyboard tool and screen saver as on the Pico. The differences:

| | Pico 2 W | Zero |
|---|---|---|
| Starts in | ~2 seconds | ~40 seconds (it boots Linux) |
| Software | CircuitPython | Raspberry Pi OS Lite + Python (already included) |
| Update files | Drag onto the USB drive | Copy over Wi-Fi (`scp`) |
| Extra options | none | Can stay on your home Wi-Fi instead of making a hotspot |

You need a **Zero W, WH or 2 W**. The original Zero without "W" has no Wi-Fi, so it won't work. You also need a
microSD card (8 GB or more) and a **micro-USB data cable**. Some cables only charge; those won't work.

## 1. Prepare the SD card (on your PC)
1. Install **Raspberry Pi Imager**: https://www.raspberrypi.com/software/
2. Choose your device (Raspberry Pi Zero or Zero 2 W), then **Raspberry Pi OS Lite**. Use 32-bit for the
   Zero W/WH; either works on the Zero 2 W.
3. When it asks about OS customisation, click **Edit settings**:
   - Hostname: `phonedeck`
   - A username and password (remember them)
   - Your **home Wi-Fi** and your **Wi-Fi country** (GB)
   - **Services** tab: turn on **SSH** with password login
4. Write the card, put it in the Zero, and power it from the port marked **PWR**. Wait 2 minutes.

## 2. Copy the deck onto the Zero
Open a terminal on your PC. On Windows, open **Terminal** or **PowerShell**; `ssh` and `scp` are built in.
Go to the folder that contains `zero-deck`, then run:
```
scp -r zero-deck YOURNAME@phonedeck.local:~
ssh YOURNAME@phonedeck.local
```
(Replace YOURNAME with the username from step 1. Type `yes` the first time it asks.)

## 3. Settings and install (on the Zero, in the ssh window)
```
cd zero-deck
cp settings.example.toml settings.toml
nano settings.toml
```
Set the Wi-Fi password, PIN, keyboard layout (`uk`) and `windows`/`mac`, the same as on the Pico.
Save with **Ctrl+O, Enter**, then exit with **Ctrl+X**. Then run:
```
sudo bash setup.sh
```
Answer **Y** to reboot.

**Hotspot mode** (the default) means that after the reboot the Zero leaves your home Wi-Fi and makes its own
network. To SSH into it later, join that network and run `ssh YOURNAME@192.168.4.1`.

## 4. Use it
1. Plug the laptop into the Zero's port marked **USB**, the one nearer the middle. That one cable powers the
   Zero and makes it a keyboard. Don't use PWR.
2. Wait about 40 seconds.
3. On the iPhone, join your **PhoneDeckZero** Wi-Fi ("No Internet Connection" is normal), and open
   **http://192.168.4.1**
4. Tap **Share → Add to Home Screen**.

## Mouse pad, Air mouse and LED
The Tools row has three more buttons:
- **🖱️ Mouse pad:** works like a touchpad. Slide to move, tap to click, use two fingers to scroll, or tap with two
  fingers to right-click.
- **💡 LED:** turns the Zero's green light on or off, or makes it blink.
- **🎯 Air mouse:** point the phone at the screen and the pointer follows. The Zero puts the pointer on the exact
  spot you point at. It opens on `https://192.168.4.1/air`, because the iPhone only shares its motion sensors with
  secure pages. **Once:** on the Air mouse screen, tap **Install certificate**. Then go to iPhone **Settings → General →
  VPN & Device Management → Phone Deck CA → Install**, and **About → Certificate Trust Settings → turn on Phone Deck CA**.
  After that, tap **Start**, point at the top-left corner of your screen and tap Set, then the bottom-right corner and tap Set.

If you're updating from an older version, run `sudo bash setup.sh` again. It adds the mouse to the USB keyboard.

## Changing buttons
- **On the phone:** go to **Tools → ✏️ Edit buttons**, then tap **Save to Zero** and enter your PIN.
- **From the PC:** copy a new `config.json` into the `zero-deck` folder, then run
  `sudo bash setup.sh --replace-buttons`.

## Updating to a new version
Copy the new `zero-deck` folder over the old one with `scp` (as in step 2), then run `sudo bash setup.sh`.
Your buttons and settings are kept.

## Home Wi-Fi mode
Set `DECK_WIFI_MODE = "home"` and run `sudo bash setup.sh` again. The Zero then stays on your home Wi-Fi,
and the phone opens **http://phonedeck.local**. This only works where that Wi-Fi exists, so use hotspot mode at work.

## Troubleshooting
| Problem | Fix |
|---|---|
| The laptop doesn't see a keyboard | Use the **USB** port, not PWR, and a data cable. Check with `systemctl status phonedeck-gadget` |
| "Is the deck plugged in?" on the phone | The laptop is asleep or the cable is in the wrong port |
| No PhoneDeckZero Wi-Fi | Wait a full minute after plugging in. Check the Wi-Fi country was set in Imager |
| Deck page won't load | `sudo journalctl -u phonedeck -f` shows what's happening |
| Can't SSH any more | Join the PhoneDeckZero Wi-Fi first, then run `ssh YOURNAME@192.168.4.1` |
| Board LED on/off swapped | Set `DECK_LED_INVERT = "true"` or `"false"` and run setup again |
| Remove everything | `sudo bash setup.sh --uninstall` |

The Zero is a small computer with an SD card. Pulling the cable is normally fine, but if you shut the laptop
down mid-save, the SD card can occasionally get corrupted. Keep a copy of your `config.json`; it's in your designer anyway.
