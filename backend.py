"""Radio link and message history for Mesh Commander.

The meshcore library is asyncio based; it runs in its own thread and talks to
the Qt GUI through signals. GUI code calls `Radio.call(coro_fn, ...)`.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from PyQt6.QtCore import QObject, pyqtSignal

from meshcore import EventType, MeshCore

DATA_DIR = Path(os.environ.get("MC_DATA_DIR") or Path.home() / ".local" / "share" / "mesh-commander")

CONTACT_TYPES = {1: "Chat", 2: "Repeater", 3: "Room", 4: "Sensor"}


# --------------------------------------------------------------------------- store
class Store:
    """SQLite history, one file per radio identity (public key)."""

    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db: Optional[sqlite3.Connection] = None
        self.lock = threading.Lock()

    def open_for(self, pubkey: str) -> None:
        path = DATA_DIR / f"history-{pubkey[:16]}.db"
        with self.lock:
            if self.db:
                self.db.close()
            self.db = sqlite3.connect(path, check_same_thread=False)
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  conv TEXT NOT NULL,          -- 'c:<pubkey>' or 'ch:<idx>'
                  outgoing INTEGER NOT NULL,
                  sender TEXT,
                  text TEXT NOT NULL,
                  ts INTEGER NOT NULL,         -- sender timestamp (s)
                  rx_ts INTEGER NOT NULL,      -- local time (s)
                  status TEXT,                 -- pending/sent/delivered/failed (outgoing)
                  snr REAL, hops INTEGER, ack TEXT, dedup TEXT UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_conv ON messages(conv, rx_ts);
                CREATE TABLE IF NOT EXISTS read_marks (conv TEXT PRIMARY KEY, rx_ts INTEGER);
                CREATE TABLE IF NOT EXISTS contact_cache (pubkey TEXT PRIMARY KEY, name TEXT);
                CREATE TABLE IF NOT EXISTS telemetry (pubkey TEXT, ts INTEGER, kind TEXT, data TEXT);
                CREATE INDEX IF NOT EXISTS idx_tel ON telemetry(pubkey, kind, ts);
                """
            )
            self.db.commit()

    def _q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self.lock:
            if not self.db:
                return []
            cur = self.db.execute(sql, args)
            rows = cur.fetchall()
            self.db.commit()
            return rows

    def add(self, conv: str, outgoing: bool, sender: str, text: str, ts: int,
            status: Optional[str] = None, snr=None, hops=None, ack=None) -> Optional[int]:
        dedup = None if outgoing else hashlib.sha1(f"{conv}|{sender}|{ts}|{text}".encode()).hexdigest()
        with self.lock:
            if not self.db:
                return None
            try:
                cur = self.db.execute(
                    "INSERT INTO messages(conv,outgoing,sender,text,ts,rx_ts,status,snr,hops,ack,dedup)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (conv, int(outgoing), sender, text, ts, int(time.time()), status, snr, hops, ack, dedup),
                )
                self.db.commit()
                return cur.lastrowid
            except sqlite3.IntegrityError:
                return None  # duplicate (heard twice via different paths)

    def set_status(self, msg_id: int, status: str, ack: Optional[str] = None) -> None:
        if ack is None:
            self._q("UPDATE messages SET status=? WHERE id=?", (status, msg_id))
        else:
            self._q("UPDATE messages SET status=?, ack=? WHERE id=?", (status, ack, msg_id))

    def messages(self, conv: str, limit: int = 300) -> list[dict]:
        rows = self._q(
            "SELECT id,outgoing,sender,text,ts,rx_ts,status,snr,hops FROM messages"
            " WHERE conv=? ORDER BY rx_ts DESC, id DESC LIMIT ?", (conv, limit))
        keys = ("id", "outgoing", "sender", "text", "ts", "rx_ts", "status", "snr", "hops")
        return [dict(zip(keys, r)) for r in reversed(rows)]

    def summaries(self) -> dict[str, dict]:
        rows = self._q(
            "SELECT m.conv, m.sender, m.text, m.rx_ts, m.outgoing,"
            " (SELECT COUNT(*) FROM messages u WHERE u.conv=m.conv AND u.outgoing=0 AND"
            "   u.rx_ts > COALESCE((SELECT rx_ts FROM read_marks r WHERE r.conv=m.conv),0))"
            " FROM messages m JOIN (SELECT conv, MAX(id) mid FROM messages GROUP BY conv) l ON m.id=l.mid")
        peers = dict(self._q("SELECT conv, sender FROM messages WHERE outgoing=0 GROUP BY conv HAVING MAX(id)"))
        return {r[0]: {"sender": r[1], "text": r[2], "rx_ts": r[3], "outgoing": r[4], "unread": r[5],
                       "peer": peers.get(r[0])} for r in rows}

    def mark_read(self, conv: str) -> None:
        self._q("INSERT OR REPLACE INTO read_marks(conv, rx_ts) VALUES(?,?)", (conv, int(time.time())))

    def add_telemetry(self, pubkey: str, kind: str, data) -> None:
        import json
        self._q("INSERT INTO telemetry(pubkey, ts, kind, data) VALUES(?,?,?,?)",
                (pubkey, int(time.time()), kind, json.dumps(data)))

    def last_telemetry(self, pubkey: str, kind: str) -> Optional[tuple[int, object]]:
        import json
        rows = self._q("SELECT ts, data FROM telemetry WHERE pubkey=? AND kind=? ORDER BY ts DESC LIMIT 1",
                       (pubkey, kind))
        return (rows[0][0], json.loads(rows[0][1])) if rows else None

    def delete_conv(self, conv: str) -> None:
        self._q("DELETE FROM messages WHERE conv=?", (conv,))


# --------------------------------------------------------------------------- radio
class Radio(QObject):
    """Owns the MeshCore connection in a background asyncio thread."""

    status = pyqtSignal(str, str)            # state ('connecting'|'connected'|'busy'|'offline'), detail
    self_info = pyqtSignal(dict)
    contacts = pyqtSignal(dict)
    channels = pyqtSignal(list)
    message = pyqtSignal(str)                # conv key that changed
    device = pyqtSignal(dict)
    stats = pyqtSignal(dict)
    toast = pyqtSignal(str)
    telemetry = pyqtSignal(str, object)
    ping_result = pyqtSignal(str, object)   # public key, result dict or None
    contact_link = pyqtSignal(str)
    rpt = pyqtSignal(str, str, object)   # repeater public key, kind, data (remote admin)      # pubkey ('self' for this node), list of LPP readings or None
    node_status = pyqtSignal(str, object)    # pubkey, status dict or None
    busy = pyqtSignal(str, bool)             # pubkey, request in flight

    def __init__(self, store: Store, host: str = "127.0.0.1", port: int = 5000) -> None:
        super().__init__()
        self.store = store
        self.host, self.port = host, port
        self.mc: Optional[MeshCore] = None
        self.loop = asyncio.new_event_loop()
        self.channel_list: list[dict] = []
        self.contact_map: dict[str, dict] = {}
        self.me: dict = {}
        self.max_channels = 8
        self._stop = False
        self._last_state = ""
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        """Call after the GUI has connected its slots."""
        self.thread.start()

    # ---- thread plumbing
    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.create_task(self._supervisor())
        self.loop.run_forever()

    def call(self, fn: Callable[..., Any], *args, done: Optional[Callable[[Any], None]] = None) -> None:
        """Run `await fn(*args)` on the radio thread. `done(result)` runs on that thread."""
        async def wrapper():
            try:
                res = await fn(*args)
                if done:
                    done(res)
            except Exception as exc:  # surfaced to the user, never fatal
                self.toast.emit(f"Error: {exc}")
        asyncio.run_coroutine_threadsafe(wrapper(), self.loop)

    def shutdown(self) -> None:
        self._stop = True
        async def close():
            if self.mc:
                try:
                    await self.mc.disconnect()
                except Exception:
                    pass
        fut = asyncio.run_coroutine_threadsafe(close(), self.loop)
        try:
            fut.result(timeout=3)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)

    def _emit_status(self, state: str, detail: str) -> None:
        changed = state != self._last_state
        self._last_state = state
        if changed or state == "connected":
            self.status.emit(state, detail)

    # ---- connection
    async def _supervisor(self) -> None:
        while not self._stop:
            if self.mc is None or not self.mc.is_connected:
                try:
                    await self._connect()
                except RuntimeError:
                    return  # window closed while connecting
                except Exception as exc:
                    self._emit_status("offline", f"Connection error: {exc}")
            await asyncio.sleep(15 if self._last_state == "busy" else 4)

    async def _connect(self) -> None:
        if self._last_state not in ("busy", "offline"):
            self._emit_status("connecting", f"{self.host}:{self.port}")
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 3)
            writer.close()
        except Exception:
            self._emit_status("offline", "MeshCore companion is not running. Start it from Field Commander.")
            return
        try:
            mc = await asyncio.wait_for(MeshCore.create_tcp(self.host, self.port, default_timeout=8), 12)
        except Exception:
            mc = None
        if mc is None:
            self._emit_status("busy", "Radio did not answer. Another app (MeshCore Open?) may be connected.")
            return
        self.mc = mc
        mc.auto_update_contacts = True
        self.me = dict(mc.self_info or {})
        self.store.open_for(self.me.get("public_key", "unknown"))
        mc.subscribe(EventType.CONTACT_MSG_RECV, self._on_dm)
        mc.subscribe(EventType.CHANNEL_MSG_RECV, self._on_chan)
        mc.subscribe(EventType.CONTACTS, self._on_contacts)
        mc.subscribe(EventType.ADVERTISEMENT, self._on_advert)
        mc.subscribe(EventType.NEW_CONTACT, self._on_advert)
        mc.subscribe(EventType.SELF_INFO, self._on_self)
        mc.subscribe(EventType.DISCONNECTED, self._on_disconnect)
        self.self_info.emit(self.me)
        self._emit_status("connected", self.me.get("name", ""))
        try:
            # keep the node's clock right (the Pi's clock is NTP-synced)
            await mc.commands.set_time(int(time.time()))
        except Exception:
            pass
        try:
            dev = await mc.commands.send_device_query()
            if dev and dev.type != EventType.ERROR:
                self.max_channels = int(dev.payload.get("max_channels", 8) or 8)
                self.device.emit(dict(dev.payload))
        except Exception:
            pass
        await mc.ensure_contacts()
        self.contact_map = dict(mc.contacts)
        self.contacts.emit(self.contact_map)
        await self.refresh_channels()
        await mc.start_auto_message_fetching()
        await self.refresh_stats()

    async def _on_disconnect(self, ev) -> None:
        self.mc = None
        self._emit_status("offline", "Connection lost, retrying…")

    # ---- events
    async def _on_self(self, ev) -> None:
        self.me = dict(ev.payload)
        self.self_info.emit(self.me)

    async def _on_contacts(self, ev) -> None:
        if self.mc:
            self.contact_map = dict(self.mc.contacts)
            self.contacts.emit(self.contact_map)

    async def _on_advert(self, ev) -> None:
        if self.mc:
            await self.mc.ensure_contacts()
            self.contact_map = dict(self.mc.contacts)
            self.contacts.emit(self.contact_map)

    def contact_by_prefix(self, prefix: str) -> Optional[dict]:
        for key, c in self.contact_map.items():
            if key.startswith(prefix):
                return c
        return None

    async def _on_dm(self, ev) -> None:
        p = ev.payload
        if p.get("txt_type") == 1:          # CLI reply from a repeater or room server we manage
            q = self._cli_queues.get(p.get("pubkey_prefix", "")[:12])
            if q is not None:
                q.put_nowait(p.get("text", ""))
            return
        c = self.contact_by_prefix(p.get("pubkey_prefix", ""))
        key = c["public_key"] if c else p.get("pubkey_prefix", "")
        name = c.get("adv_name") if c else p.get("pubkey_prefix", "?")
        conv = f"c:{key}"
        hops = p.get("path_len")
        if self.store.add(conv, False, name, p.get("text", ""), int(p.get("sender_timestamp") or time.time()),
                          snr=p.get("SNR"), hops=None if hops in (None, 255, -1) else hops) is not None:
            self.message.emit(conv)

    async def _on_chan(self, ev) -> None:
        p = ev.payload
        text = p.get("text", "")
        sender, body = ("", text)
        if ": " in text:
            sender, body = text.split(": ", 1)
        conv = f"ch:{p.get('channel_idx', 0)}"
        hops = p.get("path_len")
        if self.store.add(conv, False, sender, body, int(p.get("sender_timestamp") or time.time()),
                          snr=p.get("SNR"), hops=None if hops in (None, 255, -1) else hops) is not None:
            self.message.emit(conv)

    # ---- actions
    async def refresh_channels(self) -> None:
        if not self.mc:
            return
        chans = []
        for i in range(self.max_channels):
            try:
                r = await self.mc.commands.get_channel(i)
            except Exception:
                break
            if r is None or r.type == EventType.ERROR:
                break
            name = r.payload.get("channel_name", "")
            secret = r.payload.get("channel_secret", b"")
            if name or any(secret or b""):
                chans.append({"idx": i, "name": name or f"Channel {i}", "secret": bytes(secret).hex()})
        self.channel_list = chans
        self.channels.emit(chans)

    async def refresh_stats(self) -> None:
        if not self.mc:
            return
        out: dict = {}
        for fn in ("get_stats_radio", "get_stats_packets", "get_stats_core"):
            try:
                r = await getattr(self.mc.commands, fn)()
                if r and r.type != EventType.ERROR:
                    out.update(r.payload)
            except Exception:
                pass
        self.stats.emit(out)

    async def send_dm(self, contact: dict, text: str) -> None:
        conv = f"c:{contact['public_key']}"
        mid = self.store.add(conv, True, self.me.get("name", "me"), text, int(time.time()), status="pending")
        self.message.emit(conv)
        res = await self.mc.commands.send_msg_with_retry(contact, text, max_attempts=3, flood_after=2)
        ok = res is not None and res.type != EventType.ERROR
        if mid:
            self.store.set_status(mid, "delivered" if ok else "failed")
        self.message.emit(conv)

    async def send_channel(self, idx: int, text: str) -> None:
        conv = f"ch:{idx}"
        mid = self.store.add(conv, True, self.me.get("name", "me"), text, int(time.time()), status="pending")
        self.message.emit(conv)
        res = await self.mc.commands.send_chan_msg(idx, text)
        if mid:
            self.store.set_status(mid, "sent" if res and res.type != EventType.ERROR else "failed")
        self.message.emit(conv)

    async def advert(self, flood: bool, share_loc: bool = False, refresh_gps: bool = False) -> None:
        """Send an advert, with or without this node's location."""
        if share_loc and refresh_gps:
            from gps import read_gpsd
            fix = await asyncio.get_running_loop().run_in_executor(None, read_gpsd)
            if fix:
                await self.mc.commands.set_coords(fix[0], fix[1])
            else:
                self.toast.emit("No GPS fix: sending the last saved location")
        await self.mc.commands.set_advert_loc_policy(1 if share_loc else 0)
        await self.mc.commands.send_appstart()
        r = await self.mc.commands.send_advert(flood=flood)
        if r is None or r.type == EventType.ERROR:
            self.toast.emit("Advert failed")
        else:
            self.toast.emit("Advert sent to the whole mesh" if flood else "Advert sent to nearby nodes")

    async def set_loc_policy(self, share: bool) -> None:
        await self.mc.commands.set_advert_loc_policy(1 if share else 0)
        await self.mc.commands.send_appstart()

    async def set_telemetry_modes(self, base: int, loc: int, env: int) -> None:
        """0 = nobody, 1 = favourite contacts only, 2 = everyone."""
        await self.mc.commands.set_telemetry_mode_base(base)
        await self.mc.commands.set_telemetry_mode_loc(loc)
        await self.mc.commands.set_telemetry_mode_env(env)
        await self.mc.commands.send_appstart()
        self.toast.emit("Telemetry sharing saved")

    async def request_telemetry(self, contact: dict) -> None:
        pk = contact["public_key"]
        self.busy.emit(pk, True)
        try:
            lpp = await self.mc.commands.req_telemetry_sync(contact, min_timeout=10)
        finally:
            self.busy.emit(pk, False)
        if lpp is not None:
            self.store.add_telemetry(pk, "lpp", lpp)
        self.telemetry.emit(pk, lpp)

    async def request_status(self, contact: dict) -> None:
        pk = contact["public_key"]
        self.busy.emit(pk, True)
        try:
            st = await self.mc.commands.req_status_sync(contact, min_timeout=10)
        finally:
            self.busy.emit(pk, False)
        if st is not None:
            st = {k: v for k, v in st.items() if isinstance(v, (int, float, str))}
            self.store.add_telemetry(pk, "status", st)
        self.node_status.emit(pk, st)

    async def login(self, contact: dict, password: str) -> None:
        pk = contact["public_key"]
        self.busy.emit(pk, True)
        try:
            r = await self.mc.commands.send_login_sync(contact, password, min_timeout=10)
        finally:
            self.busy.emit(pk, False)
        self.toast.emit(f"Logged in to {contact.get('adv_name', '')}" if r and r.type == EventType.LOGIN_SUCCESS
                        else "Login failed or no reply")

    async def self_telemetry(self) -> None:
        r = await self.mc.commands.get_self_telemetry()
        self.telemetry.emit("self", r.payload.get("lpp") if r and r.type != EventType.ERROR else None)

    async def set_name(self, name: str) -> None:
        await self.mc.commands.set_name(name)
        await self.mc.commands.send_appstart()
        self.toast.emit(f"Name set to {name}")

    async def set_coords(self, lat: float, lon: float) -> None:
        await self.mc.commands.set_coords(lat, lon)
        await self.mc.commands.send_appstart()
        self.toast.emit("Location saved (shared in your next advert)")

    async def set_radio_params(self, freq: float, bw: float, sf: int, cr: int) -> None:
        r = await self.mc.commands.set_radio(freq, bw, sf, cr)
        if r is None or r.type == EventType.ERROR:
            self.toast.emit("The radio refused those settings")
            return
        await self.mc.commands.send_appstart()
        self.toast.emit(f"Radio now on {freq:.3f} MHz, {bw:g} kHz, SF {sf}, CR {cr}")

    async def follow_gps(self, min_move_m: float = 100.0) -> None:
        """Keep the node's saved location (used in adverts and telemetry) near the gpsd fix."""
        if not self.mc:
            return
        from gps import read_gpsd
        import math
        fix = await asyncio.get_running_loop().run_in_executor(None, read_gpsd)
        if not fix:
            return
        lat0, lon0 = self.me.get("adv_lat") or 0, self.me.get("adv_lon") or 0
        d = math.hypot((fix[0] - lat0) * 111320, (fix[1] - lon0) * 111320 * math.cos(math.radians(fix[0])))
        if d >= min_move_m:
            await self.mc.commands.set_coords(fix[0], fix[1])
            await self.mc.commands.send_appstart()

    async def set_tx_power(self, dbm: int) -> None:
        await self.mc.commands.set_tx_power(dbm)
        await self.mc.commands.send_appstart()
        self.toast.emit(f"TX power set to {dbm} dBm")

    async def join_channel(self, name: str, secret_hex: str) -> None:
        used = {c["idx"] for c in self.channel_list}
        free = next((i for i in range(self.max_channels) if i not in used), None)
        if free is None:
            self.toast.emit("No free channel slots")
            return
        secret = bytes.fromhex(secret_hex) if secret_hex else None
        r = await self.mc.commands.set_channel(free, name, secret)
        self.toast.emit(f"Joined {name}" if r.type != EventType.ERROR else "Could not add channel")
        await self.refresh_channels()

    async def leave_channel(self, idx: int) -> None:
        await self.mc.commands.set_channel(idx, "", bytes(16))
        await self.refresh_channels()

    async def reset_path(self, contact: dict) -> None:
        await self.mc.commands.reset_path(contact["public_key"])
        await self.mc.ensure_contacts()
        self.toast.emit("Path reset: next message will flood")

    async def set_favourite(self, contact: dict, on: bool) -> None:
        """MeshCore keeps 'favourite' as bit 0 of the contact flags, on the radio itself."""
        flags = int(contact.get("flags") or 0)
        flags = flags | 1 if on else flags & ~1
        r = await self.mc.commands.change_contact_flags(contact, flags)
        if r is None or r.type == EventType.ERROR:
            self.toast.emit("Could not change favourite")
            return
        pk = contact["public_key"]
        if pk in self.mc._contacts:
            self.mc._contacts[pk]["flags"] = flags
        self.contact_map = dict(self.mc.contacts)
        self.contacts.emit(self.contact_map)
        name = contact.get("adv_name", "")
        self.toast.emit(f"{name} added to favourites" if on else f"{name} removed from favourites")

    # ---- remote administration of repeaters and room servers
    @property
    def _cli_queues(self) -> dict:
        if not hasattr(self, "_cliq"):
            self._cliq = {}
            self._cli_lock = asyncio.Lock()
        return self._cliq

    async def rpt_login(self, contact: dict, password: str) -> None:
        pk = contact["public_key"]
        self.rpt.emit(pk, "busy", "Logging in…")
        try:
            r = await self.mc.commands.send_login_sync(contact, password, min_timeout=12)
        finally:
            self.rpt.emit(pk, "busy", "")
        if r and r.type == EventType.LOGIN_SUCCESS:
            self.rpt.emit(pk, "login", {"ok": True, "admin": bool(r.payload.get("is_admin")),
                                        "perms": r.payload.get("permissions")})
        else:
            self.rpt.emit(pk, "login", {"ok": False})

    async def _cli(self, contact: dict, cmd: str, tries: int = 2) -> Optional[str]:
        """Send one CLI command and wait for its reply. None when nothing came back."""
        q = self._cli_queues.setdefault(contact["public_key"][:12], asyncio.Queue())
        async with self._cli_lock:
            for _ in range(tries):
                while not q.empty():            # drop late replies to earlier commands
                    q.get_nowait()
                r = await self.mc.commands.send_cmd(contact, cmd)
                if r is None or r.type == EventType.ERROR:
                    return None
                wait = max(10.0, (r.payload.get("suggested_timeout") or 0) / 1000 * 1.5)
                try:
                    return await asyncio.wait_for(q.get(), wait)
                except asyncio.TimeoutError:
                    continue
            return None

    async def rpt_get(self, contact: dict, keys: list) -> None:
        pk = contact["public_key"]
        for i, key in enumerate(keys):
            self.rpt.emit(pk, "busy", f"Reading settings {i + 1} of {len(keys)}…")
            reply = await self._cli(contact, f"get {key}")
            self.rpt.emit(pk, "value", (key, reply))
        self.rpt.emit(pk, "busy", "")
        self.rpt.emit(pk, "values_done", None)

    async def rpt_run(self, contact: dict, cmds: list) -> None:
        """Run CLI commands in order; each reply is emitted as ("reply", (cmd, text or None))."""
        pk = contact["public_key"]
        for i, cmd in enumerate(cmds):
            shown = cmd if not cmd.startswith(("password ", "set password", "set guest.password")) else cmd.split(" ")[0] + " …"
            self.rpt.emit(pk, "busy", f"Sending {shown} ({i + 1} of {len(cmds)})…" if len(cmds) > 1 else f"Sending {shown}…")
            reply = await self._cli(contact, cmd, tries=1 if cmd in ("reboot", "advert", "advert.zerohop") else 2)
            self.rpt.emit(pk, "reply", (shown, reply))
        self.rpt.emit(pk, "busy", "")
        self.rpt.emit(pk, "run_done", None)

    async def rpt_status(self, contact: dict) -> None:
        pk = contact["public_key"]
        self.rpt.emit(pk, "busy", "Requesting status…")
        try:
            st = await self.mc.commands.req_status_sync(contact, min_timeout=12)
        finally:
            self.rpt.emit(pk, "busy", "")
        if st is not None:
            st = {k: v for k, v in st.items() if isinstance(v, (int, float, str))}
            self.store.add_telemetry(pk, "status", st)
        self.rpt.emit(pk, "status", st)

    async def rpt_neighbours(self, contact: dict) -> None:
        pk = contact["public_key"]
        self.rpt.emit(pk, "busy", "Asking for neighbours…")
        try:
            res = await self.mc.commands.fetch_all_neighbours(contact, min_timeout=15)
        finally:
            self.rpt.emit(pk, "busy", "")
        self.rpt.emit(pk, "neighbours", res)

    # ---- ping / signal check
    async def ping(self, contact: dict) -> None:
        """Repeaters and rooms: a trace there and back (SNR both ways). Others: a telemetry
        request, timing the reply and reading its signal from the radio's receive log."""
        pk = contact["public_key"]
        self.busy.emit(pk, True)
        try:
            res = await (self._ping_trace(contact) if contact.get("type") in (2, 3) else self._ping_req(contact))
        except Exception:
            res = None
        finally:
            self.busy.emit(pk, False)
        if res is not None:
            res["ts"] = int(time.time())
            self.store.add_telemetry(pk, "ping", res)
        self.ping_result.emit(pk, res)

    async def _ping_trace(self, contact: dict) -> Optional[dict]:
        hl = int(contact.get("out_path_hash_len") or 1)
        out = contact.get("out_path") or ""
        n = contact.get("out_path_len", -1)
        hops = [out[i:i + 2 * hl] for i in range(0, len(out), 2 * hl)] if n not in (None, -1, 255) else []
        target = contact["public_key"][:2 * hl]
        path = hops + [target] + hops[::-1]
        t0 = time.monotonic()
        r = await self.mc.commands.send_trace(path=",".join(path))
        if r is None or r.type == EventType.ERROR:
            return None
        wait = max(10.0, (r.payload.get("suggested_timeout") or 0) / 1000 * 1.5)
        ev = await self.mc.dispatcher.wait_for_event(EventType.TRACE_DATA, attribute_filters={"tag": int.from_bytes(r.payload["expected_ack"], "little")},
                                                    timeout=wait)
        if ev is None:
            return {"kind": "trace", "ok": False, "routed": bool(hops)}
        nodes = ev.payload.get("path") or []
        names = []
        for h in path:
            c = self.contact_by_prefix(h)
            names.append(c.get("adv_name", h) if c else h)
        legs = []   # (from, to, snr) for each transmission we know the SNR of
        senders = ["You"] + names
        for i, node in enumerate(nodes):
            to = names[i] if i < len(names) else "You"
            legs.append({"from": senders[i], "to": to, "snr": node.get("snr")})
        return {"kind": "trace", "ok": True, "rtt": round(time.monotonic() - t0, 1), "legs": legs,
                "routed": bool(hops)}

    async def _ping_req(self, contact: dict) -> Optional[dict]:
        heard = []
        sub = self.mc.subscribe(EventType.RX_LOG_DATA, lambda ev: heard.append((time.monotonic(), ev.payload)))
        t0 = time.monotonic()
        try:
            r = await self.mc.commands.req_telemetry_sync(contact, min_timeout=10)
        finally:
            self.mc.unsubscribe(sub)
        if r is None:
            return {"kind": "reply", "ok": False}
        t1 = time.monotonic()
        snr = rssi = None
        for ts, p in reversed(heard):           # the reply is the last packet heard before it was decoded
            if ts <= t1 + 0.5 and p.get("payload_typename") == "RESPONSE":
                snr, rssi = p.get("snr"), p.get("rssi")
                break
        if r:
            self.store.add_telemetry(contact["public_key"], "lpp", r)
        return {"kind": "reply", "ok": True, "rtt": round(t1 - t0, 1), "snr": snr, "rssi": rssi}

    async def export_self(self) -> None:
        r = await self.mc.commands.export_contact()
        self.contact_link.emit(r.payload.get("uri", "") if r and r.type == EventType.CONTACT_URI else "")

    async def set_contact_flags(self, contact: dict, flags: int) -> None:
        r = await self.mc.commands.change_contact_flags(contact, flags)
        if r is None or r.type == EventType.ERROR:
            self.toast.emit("Could not save permissions")
            return
        pk = contact["public_key"]
        if pk in self.mc._contacts:
            self.mc._contacts[pk]["flags"] = flags
        self.contact_map = dict(self.mc.contacts)
        self.contacts.emit(self.contact_map)
        self.toast.emit("Telemetry permissions saved")

    async def remove_contact(self, contact: dict) -> None:
        await self.mc.commands.remove_contact(contact["public_key"])
        self.mc._contacts.pop(contact["public_key"], None)
        self.contact_map = dict(self.mc.contacts)
        self.contacts.emit(self.contact_map)
        self.toast.emit(f"Removed {contact.get('adv_name', '')}")

    async def resync_contacts(self) -> None:
        await self.mc.commands.get_contacts()
        self.contact_map = dict(self.mc.contacts)
        self.contacts.emit(self.contact_map)
