#!/usr/bin/env bash
# One-time system setup for AlphaBot2-Pi on Raspberry Pi OS (bookworm/trixie).
# Run on the Pi as a normal sudo user. Safe to run again.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="$HOME/alphabot2-venv"
CONFIG=/boot/firmware/config.txt
[ -f "$CONFIG" ] || CONFIG=/boot/config.txt
REBOOT=0

echo "==> Boot config ($CONFIG)"
[ -f "$CONFIG.bak-alphabot2" ] || sudo cp "$CONFIG" "$CONFIG.bak-alphabot2"
if ! grep -q '^dtparam=i2c_arm=on' "$CONFIG"; then
    if grep -q '^#dtparam=i2c_arm=on' "$CONFIG"; then
        sudo sed -i 's/^#dtparam=i2c_arm=on/dtparam=i2c_arm=on/' "$CONFIG"
    else
        echo 'dtparam=i2c_arm=on' | sudo tee -a "$CONFIG" >/dev/null
    fi
    REBOOT=1
fi
if ! grep -q '^dtparam=audio=off' "$CONFIG"; then
    if grep -q '^dtparam=audio=on' "$CONFIG"; then
        sudo sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$CONFIG"
    else
        echo 'dtparam=audio=off' | sudo tee -a "$CONFIG" >/dev/null
    fi
    REBOOT=1
fi
# Joystick uses GPIO 7-11 (the SPI0 pins), so SPI must stay off.
if grep -q '^dtparam=spi=on' "$CONFIG"; then
    sudo sed -i 's/^dtparam=spi=on/#dtparam=spi=on/' "$CONFIG"
    REBOOT=1
fi
grep -q '^i2c-dev' /etc/modules || echo i2c-dev | sudo tee -a /etc/modules >/dev/null

echo "==> System packages"
sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    python3-venv python3-pip python3-dev build-essential swig \
    python3-rpi-lgpio python3-lgpio python3-gpiozero \
    python3-smbus python3-spidev python3-numpy python3-bottle \
    python3-picamera2 python3-simplejpeg i2c-tools >/dev/null

echo "==> Python venv ($VENV)"
[ -d "$VENV" ] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install -q --upgrade rpi_ws281x

echo "==> Services"
for unit in "$HERE"/systemd/*.service; do
    sed -e "s#@HOME@#$HOME#g" -e "s#@USER@#$(whoami)#g" "$unit" \
        | sudo tee "/etc/systemd/system/$(basename "$unit")" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable alphabot2-camera alphabot2-web >/dev/null 2>&1

if [ "$REBOOT" = 1 ]; then
    echo "==> Boot config changed: rebooting in 5 s (Ctrl-C to skip)"
    sleep 5
    sudo reboot
else
    sudo systemctl restart alphabot2-camera alphabot2-web
    echo "==> Done. Control panel: http://$(hostname -I | cut -d' ' -f1):8000"
fi
