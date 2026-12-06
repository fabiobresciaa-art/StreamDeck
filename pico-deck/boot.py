# Phone Deck - runs once when the Pico is plugged in, before code.py.
#
# WORK MODE (default): the computer sees ONLY a keyboard - no USB drive, no serial port.
#   The Pico can then save new button layouts sent from the phone.
# SETUP MODE: if a file called "usb_drive_on" exists, the CIRCUITPY drive stays visible so you
#   can copy files from your home PC. Delete that file (or use the phone's Settings page) to go
#   back to work mode.
import os

import storage
import usb_hid

try:
    import supervisor
    supervisor.set_usb_identification("Phone Deck", "Phone Deck Keyboard")
except Exception:
    pass

# Absolute pointer for the Air mouse: puts the pointer on an exact spot (x, y = 0..32767), report ID 4.
POINTER = usb_hid.Device(
    report_descriptor=bytes((
        0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x04, 0x09, 0x01, 0xA1, 0x00,
        0x05, 0x09, 0x19, 0x01, 0x29, 0x03, 0x15, 0x00, 0x25, 0x01, 0x95, 0x03, 0x75, 0x01, 0x81, 0x02,
        0x95, 0x01, 0x75, 0x05, 0x81, 0x03,
        0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x15, 0x00, 0x26, 0xFF, 0x7F, 0x75, 0x10, 0x95, 0x02, 0x81, 0x02,
        0xC0, 0xC0)),
    usage_page=0x01, usage=0x02, report_ids=(4,), in_report_lengths=(5,), out_report_lengths=(0,))

usb_hid.enable((usb_hid.Device.KEYBOARD, usb_hid.Device.CONSUMER_CONTROL, usb_hid.Device.MOUSE, POINTER))

try:
    import usb_midi
    usb_midi.disable()
except Exception:
    pass

if "usb_drive_on" not in os.listdir("/"):
    storage.disable_usb_drive()
    try:
        import usb_cdc
        usb_cdc.disable()
    except Exception:
        pass
    storage.remount("/", readonly=False)  # lets code.py save layouts sent from the phone
