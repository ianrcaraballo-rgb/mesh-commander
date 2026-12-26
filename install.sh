#!/usr/bin/env bash
# Install Mesh Commander for the current user (uConsole / Raspberry Pi OS Bookworm).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
sudo apt-get install -y --no-upgrade python3-pyqt6 python3-venv
python3 -m venv --system-site-packages "$HERE/.venv"
"$HERE/.venv/bin/pip" install -q -r "$HERE/requirements.txt"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/mesh-commander.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Mesh Commander
Comment=MeshCore messenger for the uConsole's internal LoRa radio
Exec=$HERE/mesh-commander.sh
Icon=$HERE/icon.png
Terminal=false
Categories=Network;HamRadio;InstantMessaging;
DESK
echo "Mesh Commander installed. Open it from the menu (Internet), or run $HERE/mesh-commander.sh"
if ! systemctl is-active --quiet raspberrypimc-companion 2>/dev/null; then
  echo "The MeshCore radio service isn't running yet: run ./radio/setup-radio.sh first."
fi
