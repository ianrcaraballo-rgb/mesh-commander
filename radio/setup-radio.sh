#!/usr/bin/env bash
# Turn the uConsole's internal LoRa (HackerGadgets AIO V2, SX1262) into a MeshCore
# companion that Mesh Commander talks to. Builds MeshCoreRPI from source with the
# uConsole fixes (real battery voltage and GPS location in telemetry).
#
#   ./radio/setup-radio.sh [us|eu]      (default: us)
#
# Undo: sudo systemctl disable --now raspberrypimc-companion
#       sudo apt remove raspberrypimc-native-companion
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PRESET="${1:-us}"
MESHCORERPI_REPO=https://github.com/engperini/MeshCoreRPI
MESHCORERPI_COMMIT=f68e48d29f9c77bc7ad2778e8138f03d1fedd351
WORK="${MC_BUILD_DIR:-$HOME/.cache/mesh-commander/build}"

case "$PRESET" in
  us) FREQ=910525000 BW=62500 SF=7 CR=5 NAME="USA/Canada 910.525 MHz" ;;
  eu) FREQ=869618000 BW=62500 SF=8 CR=8 NAME="EU/UK narrow 869.618 MHz" ;;
  *) echo "Unknown preset '$PRESET' (use us or eu, or edit /etc/raspberrypimc/companion.env afterwards)"; exit 1 ;;
esac

[[ "$(uname -m)" == "aarch64" ]] || { echo "This needs a 64-bit Raspberry Pi OS (aarch64)."; exit 1; }
[[ -e /dev/spidev1.0 ]] || { echo "/dev/spidev1.0 not found: is SPI1 enabled for the AIO V2 board?"; exit 1; }

# Main GPIO bank's sysfs base (CM5: pinctrl-rp1, CM4: pinctrl-bcm2711 / bcm2835).
BASE=""
for c in /sys/class/gpio/gpiochip*; do
  label=$(cat "$c/label" 2>/dev/null || true)
  case "$label" in pinctrl-rp1|pinctrl-bcm2711|pinctrl-bcm2835) BASE=$(cat "$c/base") ;; esac
done
[[ -n "$BASE" ]] || { echo "Could not find the main GPIO bank in /sys/class/gpio."; exit 1; }
echo "GPIO sysfs base: $BASE"

if systemctl is-enabled --quiet meshtasticd 2>/dev/null || systemctl is-active --quiet meshtasticd 2>/dev/null; then
  read -r -p "meshtasticd uses the same radio. Stop and disable it? [y/N] " a
  [[ "$a" =~ ^[Yy] ]] || { echo "Stopped: the radio can't be shared."; exit 1; }
  sudo systemctl disable --now meshtasticd
fi

echo "Installing build tools…"
sudo apt-get update
sudo apt-get install -y --no-upgrade git python3-venv build-essential libusb-1.0-0 python3-dbus python3-gi bluez

mkdir -p "$WORK"
if [[ ! -d "$WORK/MeshCoreRPI/.git" ]]; then
  git clone "$MESHCORERPI_REPO" "$WORK/MeshCoreRPI"
fi
cd "$WORK/MeshCoreRPI"
git fetch --quiet origin "$MESHCORERPI_COMMIT" || git fetch --quiet origin
git checkout --quiet --force "$MESHCORERPI_COMMIT"
git apply "$HERE/meshcorerpi-uconsole.patch"

[[ -x "$WORK/pio-venv/bin/pio" ]] || { python3 -m venv "$WORK/pio-venv"; "$WORK/pio-venv/bin/pip" install -q platformio; }
echo "Building MeshCore companion (about a minute; keep the uConsole on power)…"
rm -rf RaspberryPiMC/dist
"$WORK/pio-venv/bin/pio" run -e RaspberryPiMC_native_companion -j 2
DEB=$(ls RaspberryPiMC/dist/raspberrypimc-native-companion_*.deb | head -1)
sudo apt-get install -y --no-upgrade "./$DEB"

sed -e "s/@BASE@/$BASE/" -e "s/@PRESET@/$NAME/" -e "s/@FREQ@/$FREQ/" -e "s/@BW@/$BW/" \
    -e "s/@SF@/$SF/" -e "s/@CR@/$CR/" -e "s/@BUSY@/$((BASE + 24))/" -e "s/@RESET@/$((BASE + 25))/" \
    -e "s/@IRQ@/$((BASE + 26))/" "$HERE/companion.env.template" > /tmp/companion.env
if [[ -f /etc/raspberrypimc/companion.env ]] && ! grep -q 'uConsole' /etc/raspberrypimc/companion.env; then
  sudo cp /etc/raspberrypimc/companion.env "/etc/raspberrypimc/companion.env.bak-$(date +%s)"
fi
sudo install -m 644 /tmp/companion.env /etc/raspberrypimc/companion.env
sudo install -m 755 "$HERE/raspberrypimc-companion-run" /usr/local/sbin/raspberrypimc-companion-run
sudo install -d /etc/systemd/system/raspberrypimc-companion.service.d
sudo install -m 644 "$HERE/override.conf" /etc/systemd/system/raspberrypimc-companion.service.d/override.conf
sudo systemctl daemon-reload
sudo systemctl enable raspberrypimc-companion
sudo systemctl restart raspberrypimc-companion
sleep 5
if sudo journalctl -u raspberrypimc-companion -b --no-pager | grep -q '"dev_errors":0'; then
  echo "Radio is up ($NAME). Start Mesh Commander."
else
  echo "The radio did not report a clean start. Check: sudo journalctl -u raspberrypimc-companion -b"
fi
