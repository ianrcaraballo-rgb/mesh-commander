# Mesh Commander

A landscape [MeshCore](https://github.com/meshcore-dev/MeshCore) messenger for the
ClockworkPi **uConsole**, built for its 1280×720 screen and keyboard. It talks to the
uConsole's internal LoRa radio (the SX1262 on the HackerGadgets AIO V2 board) running
as a MeshCore companion on Linux, so no phone and no extra radio are needed.

- **Chats**: channels and direct messages side by side with the conversation, with delivery status, hops and SNR.
- **Contacts**: people, repeaters, rooms and favourites; route, location, ping with signal strength (SNR both ways for repeaters), telemetry, repeater status and login,
  and per-contact telemetry permissions.
- **Map**: OpenStreetMap with every located node; tiles you've viewed stay available offline.
  Gamepad: A zooms in, B zooms out, D-pad pans.
- **Manage**: log in to your own repeaters and room servers over the mesh and change their settings
  (name, location, owner info, repeating, advert intervals, timing, guest access, radio, TX power, admin password),
  see status and neighbours, advert, sync the clock, reboot, or type any repeater command.
- **Radio**: node name, your public key and a QR code to share your contact, location (from the uConsole GPS via gpsd), adverts with or without your location,
  TX power, telemetry sharing and channels (#hashtag or private).
- Keys: F11 full screen, Ctrl+1–5 tabs, Ctrl+F search, Ctrl+N join channel, Enter send.

## Requirements

- uConsole with a **CM4 or CM5** on **64-bit Raspberry Pi OS Bookworm**
- **HackerGadgets AIO V2** board (its SX1262 LoRa on SPI1). Other SX1262 wiring works by editing
  `/etc/raspberrypimc/companion.env`.
- Internet the first time (packages, the radio build, map tiles)

## Install

```bash
git clone https://github.com/ianrcaraballo-rgb/mesh-commander.git ~/MeshCommander
cd ~/MeshCommander
./radio/setup-radio.sh us      # or: eu   (sets up the MeshCore radio service; about 5 minutes)
./install.sh                   # installs the app and its menu entry
```

Keep the uConsole on external power while the radio software builds.

`setup-radio.sh` builds [MeshCoreRPI](https://github.com/engperini/MeshCoreRPI) (MeshCore running natively
on the Pi) with two uConsole fixes in `radio/meshcorerpi-uconsole.patch`: telemetry reports the real battery
voltage, and includes your location when you allow it. It stops Meshtastic (`meshtasticd`) if present,
because only one program can use the radio.

Then open **Mesh Commander** from the menu, set your node name on the Radio tab and send an advert.

## Good to know

- Only one app can be connected to the radio at a time.
- The companion port (TCP 5000) has no password and can be reached from your network. Use it on networks you trust.
- Radio settings (frequency, bandwidth, SF, CR, TX power) are set on the Radio tab and kept on the radio;
  `/etc/raspberrypimc/companion.env` only seeds the first start. Everyone on your
  mesh must match. Make sure your settings are legal where you are.
- History: `~/.local/share/mesh-commander/`, map tiles: `~/.cache/mesh-commander/tiles`.
- Telemetry: "Selected contacts" means the ticks on each contact's page, not favourites (that's how MeshCore works).

## Files

`mesh_commander.py` (UI), `backend.py` (radio link and history), `mapview.py` (map), `gps.py` (gpsd),
`gamepad.py` (uConsole buttons), `radio/` (radio service setup).

MIT licensed. Map data © OpenStreetMap contributors.
