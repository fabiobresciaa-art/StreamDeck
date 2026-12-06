#!/usr/bin/env python3
# Makes the Raspberry Pi Zero show up as a USB keyboard (+ media keys + mouse) on the computer it's plugged into.
# Runs at boot as root (setup.sh installs it as the "phonedeck-gadget" service).
#   sudo python3 hid_gadget.py           set it up
#   sudo python3 hid_gadget.py --remove  take it down
# Needs dtoverlay=dwc2 in config.txt, and the cable in the Zero's "USB" port (not "PWR").
import os
import subprocess
import sys
import time

CONFIGFS = os.environ.get("GADGET_CONFIGFS", "/sys/kernel/config/usb_gadget")
UDC_DIR = os.environ.get("GADGET_UDC_DIR", "/sys/class/udc")
NAME = "phonedeck"
FUNCS = ("hid.usb0", "hid.usb1", "hid.usb2", "hid.usb3")

# Standard boot keyboard: 8-byte reports (modifiers, reserved, 6 keys) + LED output report.
KEYBOARD_DESC = bytes.fromhex(
    "05010906a101"          # Generic Desktop, Keyboard, Application collection
    "050719e029e71500250175019508 8102"  # 8 modifier bits
    "950175088103"          # reserved byte
    "9505750105081901290591029501750391 03"  # 5 LEDs + padding
    "95067508150025650507190029658100"      # 6 key codes
    "c0".replace(" ", ""))
# Consumer control (volume, play/pause...): one 16-bit usage per report.
MEDIA_DESC = bytes.fromhex(
    "050c0901a101" "150026ff03" "19002aff03" "751095018100" "c0")


# Relative mouse (Mouse pad): buttons, dx, dy, wheel - 4 bytes.
MOUSE_DESC = bytes.fromhex(
    "05010902a1010901a100" "050919012903150025019503750181029501750581 03".replace(" ", "")
    + "05010930093109381581257f750895038106" "c0c0")
# Absolute pointer (Air mouse): buttons, x (0..32767), y - 5 bytes. Points at an exact spot on the screen.
ABS_DESC = bytes.fromhex(
    "05010902a1010901a100" "0509190129031500250195037501810295017505810 3".replace(" ", "")
    + "0501093009311500 26ff7f751095028102".replace(" ", "") + "c0c0")


def write(path, data):
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def serial_number():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("Serial"):
                    return line.split(":")[1].strip()
    except OSError:
        pass
    return "0000000000000001"


def remove():
    g = os.path.join(CONFIGFS, NAME)
    if not os.path.isdir(g):
        return
    try:
        write(os.path.join(g, "UDC"), "\n")
    except OSError:
        pass
    for fn in FUNCS:
        link = os.path.join(g, "configs/c.1", fn)
        if os.path.islink(link):
            os.unlink(link)
    for d in ["configs/c.1/strings/0x409", "configs/c.1"] + ["functions/" + f for f in FUNCS] + ["strings/0x409"]:
        try:
            os.rmdir(os.path.join(g, d))
        except OSError:
            pass
    try:
        os.rmdir(g)
    except OSError:
        pass
    print("USB keyboard removed.")


def setup():
    if CONFIGFS.startswith("/sys/"):
        subprocess.call(["modprobe", "libcomposite"])
    g = os.path.join(CONFIGFS, NAME)
    if os.path.isdir(g):
        try:
            with open(os.path.join(g, "UDC")) as f:
                if f.read().strip():
                    print("USB keyboard already set up.")
                    return 0
        except OSError:
            pass
        remove()

    os.makedirs(os.path.join(g, "strings/0x409"))
    write(os.path.join(g, "idVendor"), "0x1d6b")   # Linux Foundation
    write(os.path.join(g, "idProduct"), "0x0104")  # Multifunction Composite Gadget
    write(os.path.join(g, "bcdDevice"), "0x0100")
    write(os.path.join(g, "bcdUSB"), "0x0200")
    write(os.path.join(g, "strings/0x409/serialnumber"), serial_number())
    write(os.path.join(g, "strings/0x409/manufacturer"), "Phone Deck")
    write(os.path.join(g, "strings/0x409/product"), "Phone Deck Keyboard")

    os.makedirs(os.path.join(g, "configs/c.1/strings/0x409"))
    write(os.path.join(g, "configs/c.1/strings/0x409/configuration"), "Keyboard")
    write(os.path.join(g, "configs/c.1/MaxPower"), "250")

    for fn, proto, sub, length, desc in (("hid.usb0", "1", "1", "8", KEYBOARD_DESC),
                                         ("hid.usb1", "0", "0", "2", MEDIA_DESC),
                                         ("hid.usb2", "2", "1", "4", MOUSE_DESC),
                                         ("hid.usb3", "0", "0", "5", ABS_DESC)):
        d = os.path.join(g, "functions", fn)
        os.makedirs(d, exist_ok=True)
        write(os.path.join(d, "protocol"), proto)
        write(os.path.join(d, "subclass"), sub)
        write(os.path.join(d, "report_length"), length)
        write(os.path.join(d, "report_desc"), desc)
        os.symlink(d, os.path.join(g, "configs/c.1", fn))

    udcs = []
    for _ in range(20):  # the USB controller can take a moment to appear at boot
        udcs = sorted(os.listdir(UDC_DIR)) if os.path.isdir(UDC_DIR) else []
        if udcs:
            break
        time.sleep(0.5)
    if not udcs:
        print("No USB controller found. Check that config.txt has dtoverlay=dwc2 and reboot.")
        return 1
    write(os.path.join(g, "UDC"), udcs[0])
    print("USB keyboard ready (%s): /dev/hidg0 keys, hidg1 media, hidg2 mouse, hidg3 pointer." % udcs[0])
    return 0


if __name__ == "__main__":
    if "--remove" in sys.argv:
        remove()
    else:
        sys.exit(setup())
