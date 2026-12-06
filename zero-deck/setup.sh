#!/bin/bash
# Phone Deck - one-time setup for Raspberry Pi Zero W / WH / 2 W (Raspberry Pi OS Lite, Bookworm or newer).
#   sudo bash setup.sh                    install or update (keeps the buttons you edited on the phone)
#   sudo bash setup.sh --replace-buttons  install and overwrite the buttons with this folder's config.json
#   sudo bash setup.sh --uninstall        remove everything
set -e
if [ "$(id -u)" != "0" ]; then echo "Please run: sudo bash setup.sh"; exit 1; fi

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST=/opt/phone-deck

if [ "$1" = "--uninstall" ]; then
  systemctl disable --now phonedeck.service phonedeck-gadget.service 2>/dev/null || true
  python3 "$DEST/hid_gadget.py" --remove 2>/dev/null || true
  rm -f /etc/systemd/system/phonedeck.service /etc/systemd/system/phonedeck-gadget.service
  systemctl daemon-reload
  nmcli con delete PhoneDeck >/dev/null 2>&1 || true
  echo "Removed. Your buttons are still in $DEST (delete the folder if you don't need them)."
  echo "The dtoverlay=dwc2 line in config.txt was left in place; it does no harm."
  exit 0
fi

if [ ! -f "$SRC/settings.toml" ]; then
  cp "$SRC/settings.example.toml" "$SRC/settings.toml"
  echo "Created settings.toml. Edit it first (nano settings.toml), then run sudo bash setup.sh again."
  exit 1
fi

get() { python3 "$SRC/zero_deck.py" --get "$1" "$2"; }
MODE=$(get DECK_WIFI_MODE hotspot)
SSID=$(get DECK_WIFI_NAME PhoneDeckZero)
PASS=$(get DECK_WIFI_PASSWORD "")
if [ "$MODE" = "hotspot" ] && [ ${#PASS} -lt 8 ]; then
  echo "DECK_WIFI_PASSWORD in settings.toml must be at least 8 characters."; exit 1
fi

echo "1/4  Copying the deck to $DEST"
mkdir -p "$DEST"
for f in zero_deck.py hid_gadget.py deck_server.py deck_core.py devcert.py index.html editor.html air.html \
         apple-touch-icon.png icon-192.png settings.toml settings.example.toml; do
  cp "$SRC/$f" "$DEST/"
done
if [ ! -f "$DEST/config.json" ] || [ "$1" = "--replace-buttons" ]; then
  cp "$SRC/config.json" "$DEST/config.json"
else
  echo "     Kept your existing buttons (use --replace-buttons to overwrite them)."
fi
chmod 600 "$DEST/settings.toml"

echo "2/4  Turning on USB keyboard mode"
CFG=/boot/firmware/config.txt; [ -f "$CFG" ] || CFG=/boot/config.txt
if ! grep -q "^dtoverlay=dwc2" "$CFG"; then
  printf "\n[all]\ndtoverlay=dwc2,dr_mode=peripheral\n" >> "$CFG"
  NEED_REBOOT=1
fi
grep -q "^dwc2" /etc/modules || echo dwc2 >> /etc/modules
grep -q "^libcomposite" /etc/modules || echo libcomposite >> /etc/modules

echo "3/4  Installing the services (start at boot)"
cat > /etc/systemd/system/phonedeck-gadget.service <<EOF
[Unit]
Description=Phone Deck USB keyboard
After=sys-kernel-config.mount systemd-modules-load.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 $DEST/hid_gadget.py
ExecStop=/usr/bin/python3 $DEST/hid_gadget.py --remove

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/phonedeck.service <<EOF
[Unit]
Description=Phone Deck web server
After=phonedeck-gadget.service network.target
Wants=phonedeck-gadget.service

[Service]
ExecStart=/usr/bin/python3 $DEST/zero_deck.py
WorkingDirectory=$DEST
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable phonedeck-gadget.service phonedeck.service >/dev/null

echo "4/4  Wi-Fi: $MODE"
if [ "$MODE" = "hotspot" ]; then
  if ! command -v nmcli >/dev/null; then
    echo "NetworkManager (nmcli) not found. Use Raspberry Pi OS Bookworm or newer."; exit 1
  fi
  nmcli con delete PhoneDeck >/dev/null 2>&1 || true
  nmcli con add type wifi ifname wlan0 con-name PhoneDeck autoconnect yes ssid "$SSID" \
    802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared ipv4.addresses 192.168.4.1/24 \
    wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASS" connection.autoconnect-priority 100 >/dev/null
  NEED_REBOOT=1
  WHERE="join the Wi-Fi \"$SSID\" and open http://192.168.4.1"
else
  if nmcli con show PhoneDeck >/dev/null 2>&1; then nmcli con delete PhoneDeck >/dev/null; NEED_REBOOT=1; fi
  WHERE="open http://$(hostname).local  (or http://$(hostname -I | awk '{print $1}'))"
fi

echo
echo "Done. After the reboot, plug the Zero's USB port (not PWR) into the computer, wait ~40 seconds,"
echo "then on the iPhone $WHERE"
if [ "$MODE" = "hotspot" ]; then
  echo "Note: the Zero leaves your home Wi-Fi. To reach it again by SSH, join \"$SSID\" and use ssh $(logname 2>/dev/null || echo pi)@192.168.4.1"
fi
if [ -n "$NEED_REBOOT" ]; then
  read -r -p "Reboot now? [Y/n] " ans
  case "$ans" in n|N) echo "Run sudo reboot when you're ready." ;; *) reboot ;; esac
else
  systemctl restart phonedeck-gadget.service phonedeck.service
  echo "Deck restarted."
fi
