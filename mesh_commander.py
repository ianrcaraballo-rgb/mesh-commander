#!/usr/bin/env python3
"""Mesh Commander: a landscape MeshCore companion app for the uConsole.

Connects to the MeshCore companion service on 127.0.0.1:5000 (MeshCoreRPI
driving the internal SX1262). Layout is built for the 1280x720 screen and a
keyboard: tabs down the left, list and conversation side by side.

Shortcuts: Ctrl+1..4 switch tabs, Ctrl+F search, Ctrl+N join channel,
Enter sends, Esc returns to the list.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QAction, QBrush, QColor, QFont, QGuiApplication, QIcon, QKeySequence, QPainter,
                         QPainterPath, QPen, QPixmap, QShortcut)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                             QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
                             QToolButton, QVBoxLayout, QWidget)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import CONTACT_TYPES, Radio, Store  # noqa: E402
from mapview import MapView  # noqa: E402
from gamepad import Gamepad  # noqa: E402

APP_NAME = "Mesh Commander"
VERSION = "1.0"

# iOS-like dark palette
BG = "#000000"
PANEL = "#1c1c1e"
PANEL2 = "#2c2c2e"
SEP = "#38383a"
TEXT = "#ffffff"
SUB = "#8e8e93"
BLUE = "#0a84ff"
GREEN = "#30d158"
ORANGE = "#ff9f0a"
RED = "#ff453a"
PURPLE = "#bf5af2"
TEAL = "#64d2ff"
YELLOW = "#ffd60a"

TYPE_COLORS = {1: BLUE, 2: GREEN, 3: PURPLE, 4: ORANGE}
MAX_TEXT = 150  # MeshCore text payload is 160 bytes; leave room for framing

STYLE = f"""
* {{ color: {TEXT}; font-family: 'Noto Sans'; font-size: 15px; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#sidebar {{ background: {PANEL}; border-right: 1px solid {SEP}; }}
QWidget#listpane {{ background: {BG}; border-right: 1px solid {SEP}; }}
QWidget#header {{ background: {PANEL}; border-bottom: 1px solid {SEP}; }}
QWidget#composer {{ background: {PANEL}; border-top: 1px solid {SEP}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; border: none; }}
QListWidget {{ background: {BG}; border: none; outline: none; }}
QListWidget::item {{ border-bottom: 1px solid {PANEL2}; }}
QListWidget::item:selected {{ background: {PANEL2}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
  background: {PANEL2}; border: 1px solid {SEP}; border-radius: 10px; padding: 7px 10px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {BLUE}; }}
QLineEdit#search {{ border-radius: 12px; padding: 8px 12px; }}
QLineEdit#compose {{ border-radius: 18px; padding: 9px 14px; font-size: 16px; }}
QPushButton {{ background: {PANEL2}; border: none; border-radius: 10px; padding: 9px 16px; font-weight: 600; }}
QPushButton:hover {{ background: #3a3a3c; }}
QPushButton:pressed {{ background: #48484a; }}
QPushButton#primary {{ background: {BLUE}; }}
QPushButton#primary:disabled {{ background: #1c3a5e; color: {SUB}; }}
QPushButton#danger {{ color: {RED}; }}
QPushButton#seg {{ border-radius: 8px; padding: 6px 6px; font-weight: 600; color: {SUB}; background: transparent; }}
QPushButton#seg:checked {{ background: #636366; color: {TEXT}; }}
QToolButton#nav {{ border: none; border-radius: 14px; padding: 8px 2px; color: {SUB}; font-size: 12px; font-weight: 600; }}
QToolButton#nav:checked {{ color: {BLUE}; background: #0a2a4a; }}
QToolButton#nav:hover {{ background: {PANEL2}; }}
QLabel#title {{ font-size: 26px; font-weight: 800; }}
QLabel#h2 {{ font-size: 18px; font-weight: 700; }}
QLabel#sub {{ color: {SUB}; font-size: 13px; }}
QLabel#cardtitle {{ color: {SUB}; font-size: 12px; font-weight: 700; letter-spacing: 1px; }}
QFrame#card {{ background: {PANEL}; border-radius: 14px; }}
QSplitter::handle {{ background: {SEP}; width: 1px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #48484a; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


# --------------------------------------------------------------------------- helpers
def nav_icon(kind: str, color: str, size: int = 30) -> QIcon:
    """Simple vector icons so we don't depend on an icon theme or emoji font."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    pen = QPen(QColor(color), 2.2, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    s = size
    if kind == "chats":
        path = QPainterPath()
        path.addRoundedRect(QRectF(s * .12, s * .15, s * .76, s * .55), 8, 8)
        p.drawPath(path)
        p.drawLine(QPointF(s * .3, s * .7), QPointF(s * .22, s * .88))
        p.drawLine(QPointF(s * .22, s * .88), QPointF(s * .45, s * .7))
    elif kind == "contacts":
        p.drawEllipse(QPointF(s * .5, s * .35), s * .17, s * .17)
        path = QPainterPath()
        path.moveTo(s * .18, s * .88)
        path.cubicTo(s * .2, s * .55, s * .8, s * .55, s * .82, s * .88)
        p.drawPath(path)
    elif kind == "map":
        path = QPainterPath()
        path.moveTo(s * .5, s * .9)
        path.cubicTo(s * .1, s * .5, s * .2, s * .1, s * .5, s * .1)
        path.cubicTo(s * .8, s * .1, s * .9, s * .5, s * .5, s * .9)
        p.drawPath(path)
        p.drawEllipse(QPointF(s * .5, s * .4), s * .1, s * .1)
    elif kind == "radio":
        p.drawLine(QPointF(s * .5, s * .45), QPointF(s * .5, s * .9))
        p.drawEllipse(QPointF(s * .5, s * .4), s * .06, s * .06)
        for r in (.18, .32):
            p.drawArc(QRectF(s * (.5 - r), s * (.4 - r), s * 2 * r, s * 2 * r), 40 * 16, 100 * 16)
            p.drawArc(QRectF(s * (.5 - r), s * (.4 - r), s * 2 * r, s * 2 * r), 220 * 16, 100 * 16)
    p.end()
    return QIcon(pm)


def avatar(text: str, color: str, size: int = 44, hashtag: bool = False) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(0, 0, size, size))
    p.setPen(QColor("white"))
    f = QFont("Noto Sans")
    f.setPixelSize(int(size * (0.5 if hashtag else 0.38)))
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "#" if hashtag else initials(text))
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").replace("_", " ").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def color_for(key: str) -> str:
    palette = [BLUE, GREEN, ORANGE, PURPLE, TEAL, "#ff375f", "#5e5ce6", "#ac8e68"]
    return palette[int(hashlib.md5(key.encode()).hexdigest(), 16) % len(palette)]


def ago(ts: int) -> str:
    if not ts:
        return "never"
    d = time.time() - ts
    if d < 0:
        d = 0
    if d < 60:
        return "now"
    if d < 3600:
        return f"{int(d // 60)}m"
    if d < 86400:
        return f"{int(d // 3600)}h"
    if d < 86400 * 7:
        return f"{int(d // 86400)}d"
    return datetime.fromtimestamp(ts).strftime("%b %d")


def clock(ts: int) -> str:
    dt = datetime.fromtimestamp(ts)
    if dt.date() == datetime.now().date():
        return dt.strftime("%H:%M")
    return dt.strftime("%b %d %H:%M")


def has_loc(c: dict) -> bool:
    lat, lon = c.get("adv_lat") or 0, c.get("adv_lon") or 0
    return bool(lat or lon) and -90 <= lat <= 90 and -180 <= lon <= 180


def telemetry_loc(store, pk: str):
    """(lat, lon, ts) from the newest telemetry reading with a GPS fix, or None."""
    last = store.last_telemetry(pk, "lpp") if store else None
    if not last:
        return None
    ts, data = last
    for r in data or []:
        v = r.get("value")
        if r.get("type") == "gps" and isinstance(v, dict) and (v.get("latitude") or v.get("longitude")):
            if -90 <= v["latitude"] <= 90 and -180 <= v["longitude"] <= 180:
                return v["latitude"], v["longitude"], ts
    return None


def hops_text(c: dict) -> str:
    n = c.get("out_path_len", -1)
    if n is None or n < 0 or n == 255:
        return "flood"
    return "direct" if n == 0 else f"{n} hop" + ("s" if n != 1 else "")


LPP_UNITS = {"voltage": ("Battery", "V"), "temperature": ("Temperature", "°C"), "humidity": ("Humidity", "%"),
             "barometer": ("Pressure", "hPa"), "current": ("Current", "A"), "power": ("Power", "W"),
             "illuminance": ("Light", "lux"), "altitude": ("Altitude", "m"), "percentage": ("Level", "%"),
             "distance": ("Distance", "m"), "energy": ("Energy", "kWh"), "frequency": ("Frequency", "Hz")}


def format_lpp(readings) -> list[tuple[str, str]]:
    rows = []
    for r in readings or []:
        kind, val, ch = r.get("type", "?"), r.get("value"), r.get("channel")
        name, unit = LPP_UNITS.get(kind, (kind.replace("_", " ").capitalize(), ""))
        if ch and ch > 1:
            name += f" (ch {ch})"
        if isinstance(val, dict):
            if "latitude" in val:
                txt = f"{val['latitude']:.5f}, {val['longitude']:.5f}"
                if val.get("altitude") is not None:
                    txt += f"  ·  {val['altitude']:.0f} m"
                rows.append(("Position" if kind == "gps" else name, txt))
            else:
                rows.append((name, ", ".join(f"{k} {v}" for k, v in val.items())))
        else:
            rows.append((name, f"{val:g} {unit}".strip() if isinstance(val, (int, float)) else str(val)))
    return rows


def format_status(st: dict) -> list[tuple[str, str]]:
    rows = []
    if st.get("bat"):
        rows.append(("Battery", f"{st['bat'] / 1000:.2f} V"))
    if "uptime" in st:
        u = int(st["uptime"])
        rows.append(("Uptime", f"{u // 86400} d {u % 86400 // 3600} h {u % 3600 // 60} m"))
    if "noise_floor" in st:
        rows.append(("Noise floor", f"{st['noise_floor']} dBm"))
    if "last_rssi" in st:
        rows.append(("Last RSSI / SNR", f"{st['last_rssi']} dBm / {st.get('last_snr', 0)} dB"))
    if "nb_recv" in st:
        rows.append(("Packets heard / sent", f"{st['nb_recv']} / {st.get('nb_sent', 0)}"))
    if "sent_flood" in st:
        rows.append(("Sent flood / direct", f"{st['sent_flood']} / {st.get('sent_direct', 0)}"))
    if "airtime" in st:
        rows.append(("Airtime", f"{st['airtime']} s"))
    if "tx_queue_len" in st:
        rows.append(("TX queue", str(st["tx_queue_len"])))
    return rows


def kv_grid(rows: list[tuple[str, str]]) -> QGridLayout:
    g = QGridLayout()
    g.setHorizontalSpacing(18)
    g.setVerticalSpacing(4)
    for i, (k, v) in enumerate(rows):
        a = QLabel(k)
        a.setStyleSheet(f"color:{SUB};")
        b = QLabel(v)
        b.setStyleSheet("font-weight:600;")
        b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        g.addWidget(a, i, 0)
        g.addWidget(b, i, 1)
    g.setColumnStretch(1, 1)
    return g


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(8)
    if title:
        t = QLabel(title.upper())
        t.setObjectName("cardtitle")
        lay.addWidget(t)
    return f, lay


def label(text: str, obj: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if obj:
        lab.setObjectName(obj)
    lab.setWordWrap(wrap)
    return lab


# --------------------------------------------------------------------------- list rows
class ConvRow(QWidget):
    def __init__(self, title: str, preview: str, when: str, unread: int, pix: QPixmap, subtitle: str = "") -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(12)
        av = QLabel()
        av.setPixmap(pix)
        av.setFixedSize(44, 44)
        lay.addWidget(av)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        top = QHBoxLayout()
        t = QLabel(title)
        t.setStyleSheet("font-weight:700; font-size:16px;")
        top.addWidget(t, 1)
        w = QLabel(when)
        w.setStyleSheet(f"color:{BLUE if unread else SUB}; font-size:13px;")
        top.addWidget(w)
        mid.addLayout(top)
        bot = QHBoxLayout()
        pv = QLabel(preview or subtitle)
        pv.setStyleSheet(f"color:{SUB}; font-size:14px;")
        pv.setMaximumWidth(260)
        fm = pv.fontMetrics()
        pv.setText(fm.elidedText(preview or subtitle, Qt.TextElideMode.ElideRight, 250))
        bot.addWidget(pv, 1)
        if unread:
            b = QLabel(str(unread))
            b.setAlignment(Qt.AlignmentFlag.AlignCenter)
            b.setMinimumWidth(22)
            b.setStyleSheet(f"background:{BLUE}; border-radius:11px; padding:1px 7px; font-size:12px; font-weight:700;")
            bot.addWidget(b)
        mid.addLayout(bot)
        lay.addLayout(mid, 1)


class Bubble(QWidget):
    def __init__(self, msg: dict, show_sender: bool) -> None:
        super().__init__()
        out = bool(msg["outgoing"])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 2, 14, 2)
        col = QVBoxLayout()
        col.setSpacing(2)
        if show_sender and not out and msg.get("sender"):
            s = QLabel(msg["sender"])
            s.setStyleSheet(f"color:{color_for(msg['sender'])}; font-size:12px; font-weight:700; padding-left:12px;")
            col.addWidget(s)
        body = QLabel(msg["text"])
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fm = body.fontMetrics()
        f = body.font(); f.setPixelSize(16); fm = __import__("PyQt6.QtGui", fromlist=["QFontMetrics"]).QFontMetrics(f)
        natural = max(fm.horizontalAdvance(line) for line in (msg["text"] or " ").splitlines() or [" "]) + 34
        body.setWordWrap(natural > 520)
        body.setFixedWidth(min(520, max(60, natural)))
        body.setStyleSheet(
            f"background:{BLUE if out else PANEL2}; border-radius:18px; padding:9px 14px; font-size:16px;")
        col.addWidget(body, 0, Qt.AlignmentFlag.AlignRight if out else Qt.AlignmentFlag.AlignLeft)
        meta = clock(msg["rx_ts"])
        if out:
            meta += {"pending": "  · sending…", "sent": "  · sent", "delivered": "  · delivered ✓",
                     "failed": "  · not delivered"}.get(msg.get("status") or "", "")
        else:
            extra = []
            if msg.get("hops") is not None:
                extra.append("direct" if msg["hops"] == 0 else f"{msg['hops']} hops")
            if msg.get("snr") is not None:
                extra.append(f"SNR {msg['snr']:.1f}")
            if extra:
                meta += "  · " + " · ".join(extra)
        m = QLabel(meta)
        color = RED if out and msg.get("status") == "failed" else SUB
        m.setStyleSheet(f"color:{color}; font-size:11px; padding: 0 12px;")
        col.addWidget(m, 0, Qt.AlignmentFlag.AlignRight if out else Qt.AlignmentFlag.AlignLeft)
        if out:
            lay.addStretch(1)
            lay.addLayout(col)
        else:
            lay.addLayout(col)
            lay.addStretch(1)


# --------------------------------------------------------------------------- chats page
class ChatsPage(QWidget):
    def __init__(self, app: "MainWindow") -> None:
        super().__init__()
        self.app = app
        self.current: Optional[str] = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # list pane
        left = QWidget()
        left.setObjectName("listpane")
        left.setFixedWidth(380)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 0)
        ll.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Chats", "title"), 1)
        self.join_btn = QPushButton("+ Channel")
        self.join_btn.setToolTip("Join a channel (Ctrl+N)")
        self.join_btn.clicked.connect(self.app.join_channel_dialog)
        top.addWidget(self.join_btn)
        ll.addLayout(top)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search")
        self.search.textChanged.connect(self.refresh_list)
        ll.addWidget(self.search)
        self.list = QListWidget()
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(self._picked)
        ll.addWidget(self.list, 1)
        lay.addWidget(left)

        # conversation pane
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        header = QWidget()
        header.setObjectName("header")
        header.setFixedHeight(64)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 6, 12, 6)
        self.h_avatar = QLabel()
        self.h_avatar.setFixedSize(44, 44)
        hl.addWidget(self.h_avatar)
        hv = QVBoxLayout()
        hv.setSpacing(0)
        self.h_title = label("", "h2")
        self.h_sub = label("", "sub")
        hv.addWidget(self.h_title)
        hv.addWidget(self.h_sub)
        hl.addLayout(hv, 1)
        self.h_info = QPushButton("Details")
        self.h_info.clicked.connect(self._details)
        hl.addWidget(self.h_info)
        rl.addWidget(header)

        self.stack = QStackedWidget()
        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch(1)
        e1 = label("Pick a chat", "h2")
        e1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e2 = label("Channels and direct messages show up on the left.\n"
                   "Start a direct message from Contacts.", "sub")
        e2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(e1)
        el.addWidget(e2)
        el.addStretch(1)
        self.stack.addWidget(empty)

        conv = QWidget()
        cl = QVBoxLayout(conv)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.msgs = QWidget()
        self.msgs_lay = QVBoxLayout(self.msgs)
        self.msgs_lay.setContentsMargins(0, 12, 0, 12)
        self.msgs_lay.setSpacing(4)
        self.msgs_lay.addStretch(1)
        self.scroll.setWidget(self.msgs)
        cl.addWidget(self.scroll, 1)
        comp = QWidget()
        comp.setObjectName("composer")
        kl = QHBoxLayout(comp)
        kl.setContentsMargins(14, 10, 14, 10)
        self.input = QLineEdit()
        self.input.setObjectName("compose")
        self.input.setPlaceholderText("Message")
        self.input.returnPressed.connect(self.send)
        self.input.textChanged.connect(self._count)
        kl.addWidget(self.input, 1)
        self.counter = label("", "sub")
        self.counter.setMinimumWidth(56)
        self.counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        kl.addWidget(self.counter)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send)
        kl.addWidget(self.send_btn)
        cl.addWidget(comp)
        self.stack.addWidget(conv)
        rl.addWidget(self.stack, 1)
        lay.addWidget(right, 1)
        self._set_header(None)

    # ---- list
    def conversations(self) -> list[dict]:
        sums = self.app.store.summaries()
        convs = []
        for ch in self.app.radio.channel_list:
            key = f"ch:{ch['idx']}"
            s = sums.get(key, {})
            convs.append({"key": key, "title": ch["name"], "channel": ch, "sum": s,
                          "sort": s.get("rx_ts", 0) or 1})
        for key, s in sums.items():
            if key.startswith("c:"):
                pk = key[2:]
                c = self.app.radio.contact_map.get(pk) or self.app.radio.contact_by_prefix(pk)
                title = (c or {}).get("adv_name") or s.get("peer") or pk[:8]
                convs.append({"key": key, "title": title, "contact": c, "sum": s, "sort": s.get("rx_ts", 0)})
        if self.current and self.current.startswith("c:") and not any(c["key"] == self.current for c in convs):
            pk = self.current[2:]
            c = self.app.radio.contact_map.get(pk)
            convs.append({"key": self.current, "title": (c or {}).get("adv_name", pk[:8]), "contact": c,
                          "sum": {}, "sort": time.time()})
        convs.sort(key=lambda c: -c["sort"])
        return convs

    def refresh_list(self) -> None:
        q = self.search.text().strip().lower()
        self.list.blockSignals(True)
        self.list.clear()
        select_row = None
        for conv in self.conversations():
            if q and q not in conv["title"].lower() and q not in (conv["sum"].get("text") or "").lower():
                continue
            s = conv["sum"]
            preview = ""
            if s:
                who = "You: " if s.get("outgoing") else (f"{s['sender']}: " if conv.get("channel") and s.get("sender") else "")
                preview = who + (s.get("text") or "")
            is_ch = "channel" in conv
            pix = avatar(conv["title"], TEAL if is_ch else color_for(conv["key"]), hashtag=is_ch)
            sub = "Channel" if is_ch else "Direct message"
            row = ConvRow(conv["title"], preview, ago(s.get("rx_ts", 0)) if s else "", s.get("unread", 0) if s else 0,
                          pix, sub)
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, conv["key"])
            item.setSizeHint(QSize(340, 66))
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
            if conv["key"] == self.current:
                select_row = self.list.count() - 1
        if select_row is not None:
            self.list.setCurrentRow(select_row)
        self.list.blockSignals(False)
        self.app.update_badge()

    def _picked(self, item: Optional[QListWidgetItem], _prev=None) -> None:
        if item:
            self.open(item.data(Qt.ItemDataRole.UserRole))

    # ---- conversation
    def open(self, key: str) -> None:
        self.current = key
        self.app.store.mark_read(key)
        self._set_header(key)
        self.stack.setCurrentIndex(1)
        self.load_messages()
        self.refresh_list()
        self.input.setFocus()

    def _set_header(self, key: Optional[str]) -> None:
        if not key:
            self.h_title.setText("")
            self.h_sub.setText("")
            self.h_avatar.clear()
            self.h_info.hide()
            return
        self.h_info.show()
        if key.startswith("ch:"):
            idx = int(key[3:])
            ch = next((c for c in self.app.radio.channel_list if c["idx"] == idx), {"name": f"Channel {idx}"})
            self.h_title.setText(ch["name"])
            self.h_sub.setText("Public channel · everyone with the key can read" if ch["name"].lower() == "public"
                               else "Channel · group chat")
            self.h_avatar.setPixmap(avatar(ch["name"], TEAL, hashtag=True))
        else:
            pk = key[2:]
            c = self.app.radio.contact_map.get(pk) or {}
            name = c.get("adv_name", pk[:8])
            self.h_title.setText(name)
            self.h_sub.setText(f"{CONTACT_TYPES.get(c.get('type'), 'Node')} · {hops_text(c)} · heard {ago(c.get('last_advert', 0))} ago"
                               if c else "Not in your contacts")
            self.h_avatar.setPixmap(avatar(name, color_for(key)))
        self._count()

    def load_messages(self) -> None:
        while self.msgs_lay.count() > 1:
            w = self.msgs_lay.takeAt(1).widget()
            if w:
                w.deleteLater()
        if not self.current:
            return
        msgs = self.app.store.messages(self.current)
        is_ch = self.current.startswith("ch:")
        last_day = None
        for m in msgs:
            day = datetime.fromtimestamp(m["rx_ts"]).strftime("%A, %b %d")
            if day != last_day:
                d = QLabel(day)
                d.setAlignment(Qt.AlignmentFlag.AlignCenter)
                d.setStyleSheet(f"color:{SUB}; font-size:12px; font-weight:600; padding:8px;")
                self.msgs_lay.addWidget(d)
                last_day = day
            self.msgs_lay.addWidget(Bubble(m, is_ch))
        if not msgs:
            hint = QLabel("No messages yet. Say hello!")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint.setStyleSheet(f"color:{SUB}; padding:30px;")
            self.msgs_lay.addWidget(hint)
        QTimer.singleShot(30, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def limit(self) -> int:
        if self.current and self.current.startswith("ch:"):
            return MAX_TEXT - len(self.app.radio.me.get("name", "").encode()) - 2
        return MAX_TEXT

    def _count(self) -> None:
        n = len(self.input.text().encode())
        lim = self.limit()
        self.counter.setText(f"{lim - n}")
        self.counter.setStyleSheet(f"color:{RED if n > lim else SUB}; font-size:13px;")
        self.send_btn.setEnabled(0 < n <= lim and self.app.connected)

    def send(self) -> None:
        text = self.input.text().strip()
        if not text or not self.current or not self.app.connected:
            return
        if len(text.encode()) > self.limit():
            self.app.show_toast("Message is too long for one LoRa packet")
            return
        self.input.clear()
        if self.current.startswith("ch:"):
            self.app.radio.call(self.app.radio.send_channel, int(self.current[3:]), text)
        else:
            c = self.app.radio.contact_map.get(self.current[2:])
            if not c:
                self.app.show_toast("This contact isn't on the radio any more")
                return
            self.app.radio.call(self.app.radio.send_dm, c, text)

    def _details(self) -> None:
        if not self.current:
            return
        if self.current.startswith("c:"):
            self.app.show_contact(self.current[2:])
        else:
            idx = int(self.current[3:])
            ch = next((c for c in self.app.radio.channel_list if c["idx"] == idx), None)
            if ch:
                self.app.channel_dialog(ch)

    def on_message(self, conv: str) -> None:
        if conv == self.current and self.app.pages.currentIndex() == 0 and self.app.isActiveWindow():
            self.app.store.mark_read(conv)
        if conv == self.current:
            self.load_messages()
        self.refresh_list()


# --------------------------------------------------------------------------- contacts page
class ContactsPage(QWidget):
    def __init__(self, app: "MainWindow") -> None:
        super().__init__()
        self.app = app
        self.filter = 0
        self.selected: Optional[str] = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        left = QWidget()
        left.setObjectName("listpane")
        left.setFixedWidth(380)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 0)
        ll.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Contacts", "title"), 1)
        self.count = label("", "sub")
        top.addWidget(self.count)
        ll.addLayout(top)
        seg = QHBoxLayout()
        seg.setSpacing(4)
        self.seg_group = QButtonGroup(self)
        for i, name in enumerate(["All", "★ Favs", "People", "Repeaters", "Rooms"]):
            b = QPushButton(name)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(i == 0)
            self.seg_group.addButton(b, i)
            seg.addWidget(b)
        self.seg_group.idClicked.connect(self._filter)
        segw = QWidget()
        segw.setStyleSheet(f"background:{PANEL2}; border-radius:10px;")
        segw.setLayout(seg)
        seg.setContentsMargins(3, 3, 3, 3)
        ll.addWidget(segw)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search contacts")
        self.search.textChanged.connect(self.refresh)
        ll.addWidget(self.search)
        self.list = QListWidget()
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(lambda it, _p=None: it and self.show(it.data(Qt.ItemDataRole.UserRole)))
        ll.addWidget(self.list, 1)
        lay.addWidget(left)

        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail = QWidget()
        self.dl = QVBoxLayout(self.detail)
        self.dl.setContentsMargins(28, 24, 28, 24)
        self.dl.setSpacing(14)
        self.detail_scroll.setWidget(self.detail)
        lay.addWidget(self.detail_scroll, 1)
        self._empty()

    def _filter(self, i: int) -> None:
        self.filter = i
        self.refresh()

    def refresh(self) -> None:
        q = self.search.text().strip().lower()
        want = {0: None, 1: None, 2: {1, 4}, 3: {2}, 4: {3}}[self.filter]
        favs_only = self.filter == 1
        contacts = sorted(self.app.radio.contact_map.values(),
                          key=lambda c: (not (int(c.get("flags") or 0) & 1), -(c.get("last_advert") or 0)))
        self.list.blockSignals(True)
        self.list.clear()
        sel = None
        for c in contacts:
            if want and c.get("type") not in want:
                continue
            fav = bool(int(c.get("flags") or 0) & 1)
            if favs_only and not fav:
                continue
            name = c.get("adv_name") or c["public_key"][:8]
            if q and q not in name.lower():
                continue
            t = c.get("type", 1)
            pix = avatar(name, TYPE_COLORS.get(t, BLUE))
            sub = f"{CONTACT_TYPES.get(t, 'Node')} · {hops_text(c)}"
            row = ConvRow(("★ " if fav else "") + name, sub, ago(c.get("last_advert", 0)), 0, pix)
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, c["public_key"])
            it.setSizeHint(QSize(340, 66))
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
            if c["public_key"] == self.selected:
                sel = self.list.count() - 1
        if sel is not None:
            self.list.setCurrentRow(sel)
        self.list.blockSignals(False)
        self.count.setText(f"{len(contacts)} on radio")
        if self.selected:
            self.show(self.selected, from_refresh=True)

    def _clear(self) -> None:
        # Rebuild the detail panel from scratch; takeAt() leaves nested layouts' widgets behind.
        self.detail = QWidget()
        self.dl = QVBoxLayout(self.detail)
        self.dl.setContentsMargins(28, 24, 28, 24)
        self.dl.setSpacing(14)
        self.detail_scroll.setWidget(self.detail)  # deletes the old panel

    def _empty(self) -> None:
        self._clear()
        self.dl.addStretch(1)
        t = label("Your mesh", "h2")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s = label("Nodes appear here when the radio hears their adverts.\n"
                  "Send an advert from the Radio tab so others can find you.", "sub")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dl.addWidget(t)
        self.dl.addWidget(s)
        self.dl.addStretch(1)

    def show(self, pk: str, from_refresh: bool = False) -> None:
        c = self.app.radio.contact_map.get(pk)
        if not c:
            self.selected = None
            self._empty()
            return
        self.selected = pk
        self._clear()
        name = c.get("adv_name") or pk[:8]
        t = c.get("type", 1)
        head = QHBoxLayout()
        av = QLabel()
        av.setPixmap(avatar(name, TYPE_COLORS.get(t, BLUE), 72))
        av.setFixedSize(72, 72)
        head.addWidget(av)
        hv = QVBoxLayout()
        hv.addWidget(label(name, "title"))
        hv.addWidget(label(f"{CONTACT_TYPES.get(t, 'Node')} · last heard {ago(c.get('last_advert', 0))} ago", "sub"))
        head.addLayout(hv, 1)
        self.dl.addLayout(head)

        actions = QHBoxLayout()
        if t in (1, 3, 4):
            m = QPushButton("Message")
            m.setObjectName("primary")
            m.clicked.connect(lambda: self.app.open_chat(f"c:{pk}"))
            actions.addWidget(m)
        fav = bool(int(c.get("flags") or 0) & 1)
        fb = QPushButton("★ Favourite" if fav else "☆ Add to favourites")
        fb.setToolTip("Favourites are stored on the radio and listed first")
        if fav:
            fb.setStyleSheet(f"color:{YELLOW};")
        fb.clicked.connect(lambda: self.app.radio.call(self.app.radio.set_favourite, c, not fav))
        actions.addWidget(fb)
        rp = QPushButton("Reset path")
        rp.setToolTip("Forget the learned route; the next message floods the mesh to find a new one")
        rp.clicked.connect(lambda: self.app.radio.call(self.app.radio.reset_path, c))
        actions.addWidget(rp)
        if has_loc(c) or telemetry_loc(self.app.store, pk):
            mp = QPushButton("Show on map")
            mp.clicked.connect(lambda: self.app.show_on_map(pk))
            actions.addWidget(mp)
        rm = QPushButton("Remove")
        rm.setObjectName("danger")
        rm.clicked.connect(lambda: self._remove(c))
        actions.addWidget(rm)
        actions.addStretch(1)
        self.dl.addLayout(actions)

        f, fl = card("Route")
        fl.addWidget(label(f"Outgoing path: {hops_text(c)}"))
        path = c.get("out_path") or ""
        if path:
            hop_ids = [path[i:i + 2] for i in range(0, len(path), 2)]
            names = []
            for h in hop_ids:
                rep = next((x.get("adv_name") for x in self.app.radio.contact_map.values()
                            if x["public_key"].startswith(h) and x.get("type") == 2), None)
                names.append(rep or h.upper())
            fl.addWidget(label("Via: " + "  →  ".join(names), "sub", wrap=True))
        self.dl.addWidget(f)

        f, fl = card("Location")
        tloc = telemetry_loc(self.app.store, pk)
        if has_loc(c):
            lat, lon, src = c["adv_lat"], c["adv_lon"], "From its advert"
        elif tloc:
            lat, lon, src = tloc[0], tloc[1], f"From telemetry, {ago(tloc[2])} ago"
        else:
            lat = lon = None
            src = ""
        if lat is not None:
            fl.addWidget(label(f"{lat:.5f}, {lon:.5f}"))
            me = self.app.radio.me
            extra = src
            if has_loc(me):
                extra += f" · {distance_km(me['adv_lat'], me['adv_lon'], lat, lon):.1f} km from you"
            fl.addWidget(label(extra, "sub"))
        else:
            fl.addWidget(label("Not shared. Request telemetry to get its GPS position.", "sub"))
        self.dl.addWidget(f)

        self._telemetry_card(c)
        if t == 1:
            self._permission_card(c)
        if t in (2, 3):
            self._status_card(c)

        f, fl = card("Public key")
        k = label(pk, wrap=True)
        k.setStyleSheet("font-family: 'Noto Sans Mono', monospace; font-size: 13px;")
        k.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fl.addWidget(k)
        cp = QPushButton("Copy key")
        cp.clicked.connect(lambda: (QGuiApplication.clipboard().setText(pk), self.app.show_toast("Key copied")))
        fl.addWidget(cp, 0, Qt.AlignmentFlag.AlignLeft)
        self.dl.addWidget(f)
        self.dl.addStretch(1)

    def _telemetry_card(self, c: dict) -> None:
        pk = c["public_key"]
        f, fl = card("Telemetry")
        last = self.app.store.last_telemetry(pk, "lpp")
        if last:
            ts, data = last
            rows = format_lpp(data)
            if rows:
                fl.addLayout(kv_grid(rows))
            else:
                fl.addWidget(label("The node answered but shared no sensor readings.", "sub", wrap=True))
            fl.addWidget(label(f"Received {ago(ts)} ago", "sub"))
        else:
            fl.addWidget(label("Ask this node for its battery, sensors and position. The other node decides: "
                               "in its own app, telemetry sharing must allow this uConsole.", "sub", wrap=True))
        row = QHBoxLayout()
        busy = self.app.pending.get(pk) == "telemetry"
        b = QPushButton("Waiting for reply…" if busy else "Request telemetry")
        b.setEnabled(not busy and self.app.connected)
        b.clicked.connect(lambda: self.app.request(pk, "telemetry"))
        row.addWidget(b)
        row.addStretch(1)
        fl.addLayout(row)
        self.dl.addWidget(f)

    def _permission_card(self, c: dict) -> None:
        """MeshCore 'allow by contact' telemetry: bits 1-3 of the contact's flags on this radio."""
        flags = int(c.get("flags") or 0)
        f, fl = card("What this contact may read from your uConsole")
        modes = self.app.radio.me
        row = QHBoxLayout()
        boxes = []
        for bit, text, key in ((1, "Battery and stats", "base"), (2, "Location", "loc"), (3, "Sensors", "env")):
            cb = QCheckBox(text)
            cb.setChecked(bool(flags & (1 << bit)))
            mode = int(modes.get(f"telemetry_mode_{key}") or 0)
            if mode == 2:
                cb.setChecked(True)
                cb.setEnabled(False)
                cb.setToolTip("Shared with everyone (Radio tab)")
            elif mode == 0:
                cb.setEnabled(False)
                cb.setToolTip("Shared with nobody (Radio tab)")
            boxes.append((bit, cb))
            row.addWidget(cb)
        row.addStretch(1)
        fl.addLayout(row)
        def save():
            nf = int(c.get("flags") or 0) & 1
            for bit, cb in boxes:
                if cb.isChecked():
                    nf |= 1 << bit
            self.app.radio.call(self.app.radio.set_contact_flags, c, nf)
        for _bit, cb in boxes:
            cb.toggled.connect(lambda _v: save())
        fl.addWidget(label("Used when the Radio tab is set to \"Selected contacts\". Battery must be allowed "
                           "for the uConsole to answer at all.", "sub", wrap=True))
        self.dl.addWidget(f)

    def _status_card(self, c: dict) -> None:
        pk = c["public_key"]
        f, fl = card("Repeater status" if c.get("type") == 2 else "Room server status")
        last = self.app.store.last_telemetry(pk, "status")
        if last:
            ts, data = last
            fl.addLayout(kv_grid(format_status(data)))
            fl.addWidget(label(f"Received {ago(ts)} ago", "sub"))
        else:
            fl.addWidget(label("Battery, uptime, noise floor and traffic counters. Most repeaters answer only "
                               "after you log in (leave the password empty for guest access).", "sub", wrap=True))
        row = QHBoxLayout()
        busy = self.app.pending.get(pk)
        b = QPushButton("Waiting for reply…" if busy == "status" else "Request status")
        b.setEnabled(not busy and self.app.connected)
        b.clicked.connect(lambda: self.app.request(pk, "status"))
        row.addWidget(b)
        lg = QPushButton("Logging in…" if busy == "login" else "Log in")
        lg.setEnabled(not busy and self.app.connected)
        lg.clicked.connect(lambda: self.app.login_dialog(c))
        row.addWidget(lg)
        row.addStretch(1)
        fl.addLayout(row)
        self.dl.addWidget(f)

    def _remove(self, c: dict) -> None:
        if QMessageBox.question(self, "Remove contact",
                                f"Remove {c.get('adv_name', 'this contact')} from the radio?\n"
                                "It will come back if the radio hears its advert again.") == QMessageBox.StandardButton.Yes:
            self.selected = None
            self.app.radio.call(self.app.radio.remove_contact, c)
            self._empty()


def distance_km(lat1, lon1, lat2, lon2) -> float:
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# --------------------------------------------------------------------------- map page
class MapPage(QWidget):
    def __init__(self, app: "MainWindow") -> None:
        super().__init__()
        self.app = app
        self.fitted = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.map = MapView()
        self.map.marker_clicked.connect(self._clicked)
        lay.addWidget(self.map)
        bar = QWidget(self.map)
        bar.setStyleSheet(f"background: rgba(28,28,30,215); border-radius: 12px;")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 6, 6, 6)
        for text, fn in (("Fit all", self.map.fit), ("−", lambda: self.map.zoom_by(-1)), ("+", lambda: self.map.zoom_by(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bl.addWidget(b)
        self.legend = label("", "sub")
        bl.addWidget(self.legend)
        bar.move(14, 14)
        bar.adjustSize()
        self.bar = bar

    def refresh(self) -> None:
        markers = []
        me = self.app.radio.me
        if has_loc(me):
            markers.append({"id": "me", "lat": me["adv_lat"], "lon": me["adv_lon"], "label": me.get("name", "Me"),
                            "color": RED})
        n = 0
        for c in self.app.radio.contact_map.values():
            loc = (c["adv_lat"], c["adv_lon"]) if has_loc(c) else (telemetry_loc(self.app.store, c["public_key"]) or (None,))[:2]
            if loc and loc[0] is not None:
                n += 1
                markers.append({"id": c["public_key"], "lat": loc[0], "lon": loc[1],
                                "label": c.get("adv_name", ""), "color": TYPE_COLORS.get(c.get("type"), BLUE)})
        self.map.set_markers(markers)
        self.legend.setText(f"  {n} nodes with location   ● people  ● repeaters  ● rooms  ● you")
        self.legend.setText(
            f"  {n} located  <span style='color:{BLUE}'>●</span> people "
            f"<span style='color:{GREEN}'>●</span> repeaters <span style='color:{PURPLE}'>●</span> rooms "
            f"<span style='color:{RED}'>●</span> you")
        self.bar.adjustSize()
        if markers and not self.fitted:
            self.fitted = True
            QTimer.singleShot(50, self.map.fit)

    def focus(self, pk: str) -> None:
        c = self.app.radio.contact_map.get(pk)
        if c:
            if has_loc(c):
                self.map.center = (c["adv_lon"], c["adv_lat"])
            else:
                t = telemetry_loc(self.app.store, pk)
                if not t:
                    return
                self.map.center = (t[1], t[0])
            self.map.zoom = max(self.map.zoom, 13)
            self.map.update()

    def _clicked(self, mid: str) -> None:
        if mid != "me":
            self.app.show_contact(mid)


# --------------------------------------------------------------------------- radio page
def qr_pixmap(text: str, size: int) -> QPixmap:
    """Black-on-white QR code (segno), drawn with a quiet zone."""
    import segno
    m = segno.make(text, error="m").matrix
    n = len(m) + 8
    cell = max(1, size // n)
    pm = QPixmap(cell * n, cell * n)
    pm.fill(QColor("white"))
    p = QPainter(pm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("black"))
    for y, row in enumerate(m):
        for x, v in enumerate(row):
            if v:
                p.drawRect((x + 4) * cell, (y + 4) * cell, cell, cell)
    p.end()
    return pm


class ShareDialog(QDialog):
    """Your contact as a QR code (the MeshCore app's contact format), key and advert link."""

    def __init__(self, app: "MainWindow", me: dict) -> None:
        super().__init__(app)
        from urllib.parse import quote
        self.app = app
        self.setWindowTitle("Share my contact")
        self.setStyleSheet(STYLE + f"QDialog {{ background:{PANEL}; }}")
        pk, name = me["public_key"], me.get("name", "")
        qr_text = f"meshcore://contact/add?name={quote(name)}&public_key={pk}&type=1"
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 22, 22, 22)
        lay.setSpacing(22)
        q = QLabel()
        q.setPixmap(qr_pixmap(qr_text, 300))
        lay.addWidget(q, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.addWidget(label(name or "This node", "title"))
        col.addWidget(label("Scan with the MeshCore app on a phone (Contacts, then the QR scanner) "
                            "to add this uConsole.", "sub", wrap=True))
        col.addSpacing(8)
        col.addWidget(label("PUBLIC KEY", "cardtitle"))
        k = QLineEdit(pk)
        k.setReadOnly(True)
        k.setMinimumWidth(460)
        col.addWidget(k)
        self.link = ""
        row = QHBoxLayout()
        b = QPushButton("Copy key")
        b.clicked.connect(lambda: self._copy(pk, "Public key copied"))
        row.addWidget(b)
        self.lb = QPushButton("Copy contact link")
        self.lb.setToolTip("Your signed advert as a meshcore:// link: paste it into "
                           "Import contact in another MeshCore app")
        self.lb.setEnabled(False)
        self.lb.clicked.connect(lambda: self._copy(self.link, "Contact link copied"))
        row.addWidget(self.lb)
        row.addStretch(1)
        col.addLayout(row)
        col.addStretch(1)
        d = QPushButton("Done")
        d.setObjectName("primary")
        d.clicked.connect(self.accept)
        col.addWidget(d, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(col, 1)
        app.radio.contact_link.connect(self._got_link)
        app.radio.call(app.radio.export_self)

    def _got_link(self, uri: str) -> None:
        self.link = uri
        self.lb.setEnabled(bool(uri))

    def _copy(self, text: str, msg: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.app.show_toast(msg)


class RadioPage(QScrollArea):
    def __init__(self, app: "MainWindow") -> None:
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        w = QWidget()
        self.setWidget(w)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(24, 18, 24, 24)
        outer.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("Radio", "title"), 1)
        self.conn = label("", "sub")
        top.addWidget(self.conn)
        outer.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        outer.addLayout(grid)

        # identity
        f, fl = card("This node")
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setMaxLength(31)
        self.name.setPlaceholderText("Node name")
        row.addWidget(self.name, 1)
        b = QPushButton("Save name")
        b.clicked.connect(self._save_name)
        row.addWidget(b)
        fl.addLayout(row)
        self.key = label("", "sub", wrap=True)
        self.key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fl.addWidget(self.key)
        row = QHBoxLayout()
        b = QPushButton("Share my contact")
        b.setObjectName("primary")
        b.setToolTip("QR code to scan with the MeshCore phone app, plus your key and contact link to copy")
        b.clicked.connect(self._share_dialog)
        row.addWidget(b)
        b = QPushButton("Copy key")
        b.clicked.connect(self._copy_key)
        row.addWidget(b)
        row.addStretch(1)
        fl.addLayout(row)
        self.fw = label("", "sub")
        fl.addWidget(self.fw)
        fl.addStretch(1)
        grid.addWidget(f, 0, 0)

        # adverts
        f, fl = card("Let others find you")
        fl.addWidget(label("An advert announces your name and key, and your location if you choose.", "sub", wrap=True))
        self.share_loc = QCheckBox("Include my location in adverts")
        self.share_loc.toggled.connect(self._loc_toggled)
        fl.addWidget(self.share_loc)
        self.gps_refresh = QCheckBox("Update it from GPS before each advert")
        self.gps_refresh.setChecked(self.app.prefs.get("gps_refresh", True))
        self.gps_refresh.toggled.connect(lambda v: self.app.set_pref("gps_refresh", v))
        fl.addWidget(self.gps_refresh)
        row = QHBoxLayout()
        z = QPushButton("Advert nearby")
        z.setToolTip("Zero-hop: only nodes that hear you directly")
        z.clicked.connect(lambda: self._advert(False))
        fl_ = QPushButton("Advert whole mesh")
        fl_.setObjectName("primary")
        fl_.setToolTip("Flood: repeated across the mesh. Use sparingly")
        fl_.clicked.connect(lambda: self._advert(True))
        row.addWidget(z)
        row.addWidget(fl_)
        fl.addLayout(row)
        fl.addStretch(1)
        grid.addWidget(f, 0, 1)

        # location
        f, fl = card("Location")
        row = QHBoxLayout()
        self.lat = QDoubleSpinBox()
        self.lat.setRange(-90, 90)
        self.lat.setDecimals(5)
        self.lon = QDoubleSpinBox()
        self.lon.setRange(-180, 180)
        self.lon.setDecimals(5)
        row.addWidget(label("Lat"))
        row.addWidget(self.lat, 1)
        row.addWidget(label("Lon"))
        row.addWidget(self.lon, 1)
        fl.addLayout(row)
        row = QHBoxLayout()
        g = QPushButton("Use GPS")
        g.setToolTip("Read a fix from gpsd (start FoxtrotGPS or gpsd from Field Commander first)")
        g.clicked.connect(self._gps)
        s = QPushButton("Save location")
        s.clicked.connect(self._save_loc)
        c = QPushButton("Clear")
        c.clicked.connect(lambda: (self.lat.setValue(0), self.lon.setValue(0), self._save_loc()))
        row.addWidget(g)
        row.addWidget(s)
        row.addWidget(c)
        row.addStretch(1)
        fl.addLayout(row)
        self.follow = QCheckBox("Keep it updated from GPS (checks every 5 minutes)")
        self.follow.setChecked(self.app.prefs.get("follow_gps", False))
        self.follow.toggled.connect(self._follow_toggled)
        fl.addWidget(self.follow)
        fl.addWidget(label("Saved on the radio. It is only sent when \"Include my location in adverts\" is on.", "sub", wrap=True))
        fl.addStretch(1)
        grid.addWidget(f, 1, 0)

        # radio settings
        f, fl = card("LoRa settings")
        self.params = label("", wrap=True)
        fl.addWidget(self.params)
        row = QHBoxLayout()
        row.addWidget(label("TX power"))
        self.tx = QSpinBox()
        self.tx.setRange(1, 22)
        self.tx.setSuffix(" dBm")
        row.addWidget(self.tx)
        b = QPushButton("Apply")
        b.clicked.connect(lambda: self.app.radio.call(self.app.radio.set_tx_power, self.tx.value()))
        row.addWidget(b)
        row.addStretch(1)
        fl.addLayout(row)
        fl.addWidget(label("Frequency, bandwidth, SF and CR are set in /etc/raspberrypimc/companion.env "
                           "(US preset). Everyone on your mesh must match them.", "sub", wrap=True))
        fl.addStretch(1)
        grid.addWidget(f, 1, 1)

        # stats
        f, fl = card("Radio activity")
        self.stats = label("Waiting for the radio…", wrap=True)
        fl.addWidget(self.stats)
        r = QPushButton("Refresh")
        r.clicked.connect(lambda: self.app.radio.call(self.app.radio.refresh_stats))
        fl.addWidget(r, 0, Qt.AlignmentFlag.AlignLeft)
        fl.addStretch(1)
        grid.addWidget(f, 2, 0)

        # telemetry
        f, fl = card("Telemetry")
        fl.addWidget(label("Who may request telemetry from this uConsole. For \"Selected contacts\", tick what each "
                           "person may read on their page in Contacts. To read another node, change that node's "
                           "own setting.", "sub", wrap=True))
        self.tel_boxes = {}
        tg = QGridLayout()
        tg.setHorizontalSpacing(12)
        for i, (key, text) in enumerate((("base", "Battery and stats"), ("loc", "Location"), ("env", "Sensors"))):
            tg.addWidget(label(text), i, 0)
            cb = QComboBox()
            cb.addItems(["Nobody", "Selected contacts", "Everyone"])
            self.tel_boxes[key] = cb
            tg.addWidget(cb, i, 1)
        fl.addLayout(tg)
        row = QHBoxLayout()
        sv = QPushButton("Save sharing")
        sv.clicked.connect(lambda: self.app.radio.call(
            self.app.radio.set_telemetry_modes, *(self.tel_boxes[k].currentIndex() for k in ("base", "loc", "env"))))
        row.addWidget(sv)
        mine = QPushButton("Show my telemetry")
        mine.clicked.connect(lambda: self.app.radio.call(self.app.radio.self_telemetry))
        row.addWidget(mine)
        row.addStretch(1)
        fl.addLayout(row)
        self.my_tel = QVBoxLayout()
        fl.addLayout(self.my_tel)
        fl.addStretch(1)
        grid.addWidget(f, 3, 0)

        # channels
        f, fl = card("Channels")
        self.chan_box = QVBoxLayout()
        fl.addLayout(self.chan_box)
        j = QPushButton("+ Join channel")
        j.clicked.connect(self.app.join_channel_dialog)
        fl.addWidget(j, 0, Qt.AlignmentFlag.AlignLeft)
        fl.addStretch(1)
        grid.addWidget(f, 2, 1, 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        outer.addStretch(1)

    def _copy_key(self) -> None:
        pk = self.app.radio.me.get("public_key", "")
        if pk:
            QGuiApplication.clipboard().setText(pk)
            self.app.show_toast("Public key copied")

    def _share_dialog(self) -> None:
        me = self.app.radio.me
        if not me.get("public_key"):
            self.app.show_toast("Not connected to the radio")
            return
        ShareDialog(self.app, me).exec()

    def set_self(self, me: dict) -> None:
        if not self.name.hasFocus():
            self.name.setText(me.get("name", ""))
        pk = me.get("public_key", "")
        self.key.setText("Public key " + " ".join(pk[i:i + 8] for i in range(0, len(pk), 8)))
        if not (self.lat.hasFocus() or self.lon.hasFocus()):
            self.lat.setValue(me.get("adv_lat") or 0)
            self.lon.setValue(me.get("adv_lon") or 0)
        if not self.tx.hasFocus():
            self.tx.setRange(1, max(22, int(me.get("max_tx_power") or 22)))
            self.tx.setValue(int(me.get("tx_power") or 22))
        self.share_loc.blockSignals(True)
        self.share_loc.setChecked(bool(me.get("adv_loc_policy")))
        self.share_loc.blockSignals(False)
        self.gps_refresh.setEnabled(self.share_loc.isChecked())
        for key in ("base", "loc", "env"):
            cb = self.tel_boxes[key]
            if not cb.hasFocus():
                cb.setCurrentIndex(max(0, min(2, int(me.get(f"telemetry_mode_{key}") or 0))))
        self.params.setText(
            f"<b>{me.get('radio_freq', 0):.3f} MHz</b> · BW {me.get('radio_bw', 0):g} kHz · "
            f"SF {me.get('radio_sf', '')} · CR {me.get('radio_cr', '')}")

    def set_device(self, d: dict) -> None:
        self.fw.setText(f"Firmware {d.get('ver', '?')} · {d.get('model', '').strip()}".strip(" ·"))

    def set_stats(self, s: dict) -> None:
        if not s:
            return
        bits = []
        if "noise_floor" in s:
            bits.append(f"Noise floor <b>{s['noise_floor']} dBm</b>")
        if "last_rssi" in s:
            bits.append(f"Last RSSI {s['last_rssi']} dBm · SNR {s.get('last_snr', 0)}")
        if "recv" in s or "sent" in s:
            bits.append(f"Packets heard {s.get('recv', 0)} · sent {s.get('sent', 0)}")
        if "uptime_secs" in s:
            bits.append(f"Uptime {int(s['uptime_secs']) // 3600} h {int(s['uptime_secs']) % 3600 // 60} m")
        if "tx_air_secs" in s:
            bits.append(f"Airtime TX {s['tx_air_secs']} s · RX {s.get('rx_air_secs', 0)} s")
        self.stats.setText("<br>".join(bits) or json.dumps(s)[:300])

    def set_channels(self, chans: list) -> None:
        while self.chan_box.count():
            item = self.chan_box.takeAt(0)
            lay = item.layout()
            if lay:
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w:
                        w.deleteLater()
        for ch in chans:
            row = QHBoxLayout()
            row.addWidget(label(f"#{ch['idx']}  {ch['name']}"), 1)
            b = QPushButton("Share / leave")
            b.clicked.connect(lambda _=False, c=ch: self.app.channel_dialog(c))
            row.addWidget(b)
            self.chan_box.addLayout(row)

    def _follow_toggled(self, on: bool) -> None:
        self.app.set_pref("follow_gps", on)
        if on:
            self.app.radio.call(self.app.radio.follow_gps, 0.0)
            self.app.show_toast("Location will follow the GPS")

    def _loc_toggled(self, on: bool) -> None:
        self.gps_refresh.setEnabled(on)
        self.app.radio.call(self.app.radio.set_loc_policy, on)

    def _advert(self, flood: bool) -> None:
        share = self.share_loc.isChecked()
        if share and not self.gps_refresh.isChecked() and not (self.lat.value() or self.lon.value()):
            self.app.show_toast("No location saved yet: use GPS or enter one first")
            return
        self.app.radio.call(self.app.radio.advert, flood, share, share and self.gps_refresh.isChecked())

    def set_my_telemetry(self, data) -> None:
        while self.my_tel.count():
            item = self.my_tel.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                lay = item.layout()
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w:
                        w.deleteLater()
        rows = format_lpp(data)
        if rows:
            self.my_tel.addLayout(kv_grid(rows))
        else:
            self.my_tel.addWidget(label("This node reports no sensor readings.", "sub"))

    def _save_name(self) -> None:
        n = self.name.text().strip()
        if n:
            self.app.radio.call(self.app.radio.set_name, n)

    def _save_loc(self) -> None:
        self.app.radio.call(self.app.radio.set_coords, self.lat.value(), self.lon.value())

    def _gps(self) -> None:
        fix = read_gpsd()
        if fix:
            self.lat.setValue(fix[0])
            self.lon.setValue(fix[1])
            self.app.show_toast("GPS fix loaded. Press Save location to use it")
        else:
            self.app.show_toast("No GPS fix from gpsd yet")


from gps import read_gpsd  # noqa: E402


# --------------------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 690)
        self.store = Store()
        self.radio = Radio(self.store)
        self.connected = False
        self.pending: dict[str, str] = {}      # pubkey -> request kind in flight
        self.prefs_path = Path.home() / ".config" / "mesh-commander.json"
        try:
            self.prefs = json.loads(self.prefs_path.read_text())
        except (OSError, ValueError):
            self.prefs = {}

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(88)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 14, 8, 12)
        sl.setSpacing(6)
        self.nav = QButtonGroup(self)
        self.nav_btns = []
        for i, (kind, text) in enumerate((("chats", "Chats"), ("contacts", "Contacts"), ("map", "Map"), ("radio", "Radio"))):
            b = QToolButton()
            b.setObjectName("nav")
            b.setText(text)
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(30, 30))
            b.setFixedSize(72, 70)
            b.setToolTip(f"{text} (Ctrl+{i + 1})")
            b.setProperty("kind", kind)
            self.nav.addButton(b, i)
            self.nav_btns.append(b)
            sl.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        sl.addStretch(1)
        self.dot = QLabel("●")
        self.dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dot_text = QLabel("")
        self.dot_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dot_text.setWordWrap(True)
        self.dot_text.setStyleSheet(f"color:{SUB}; font-size:11px;")
        sl.addWidget(self.dot)
        sl.addWidget(self.dot_text)
        lay.addWidget(side)

        self.pages = QStackedWidget()
        self.chats = ChatsPage(self)
        self.contacts = ContactsPage(self)
        self.mapp = MapPage(self)
        self.radiop = RadioPage(self)
        for p in (self.chats, self.contacts, self.mapp, self.radiop):
            self.pages.addWidget(p)
        lay.addWidget(self.pages, 1)
        self.nav.idClicked.connect(self.go)
        self.nav_btns[0].setChecked(True)
        self._paint_nav()

        self.toast = QLabel(self)
        self.toast.setStyleSheet(f"background: rgba(58,58,60,240); border-radius: 14px; padding: 10px 18px; font-weight:600;")
        self.toast.hide()
        self.toast_timer = QTimer(self, singleShot=True, timeout=self.toast.hide)

        for i in range(4):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda i=i: self.go(i))
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.join_channel_dialog)
        QShortcut(QKeySequence("Escape"), self, activated=lambda: self.chats.list.setFocus())

        r = self.radio
        r.status.connect(self.on_status)
        r.self_info.connect(self.on_self)
        r.contacts.connect(self.on_contacts)
        r.channels.connect(self.on_channels)
        r.message.connect(self.chats.on_message)
        r.device.connect(self.radiop.set_device)
        r.stats.connect(self.radiop.set_stats)
        r.toast.connect(self.show_toast)
        self.gamepad = Gamepad()
        self.gamepad.button.connect(self.on_pad_button)
        self.gamepad.axis.connect(self.on_pad_axis)
        self.pad_timer = QTimer(self, interval=60, timeout=self._pad_pan)
        self.pad_dir = (0, 0)
        r.telemetry.connect(self.on_telemetry)
        r.node_status.connect(self.on_node_status)
        r.busy.connect(self.on_busy)
        self.tick = QTimer(self, interval=60000, timeout=self._minute)
        self.tick.start()
        self.on_status("connecting", "")
        r.start()

    # ---- nav
    def go(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        self.nav_btns[i].setChecked(True)
        self._paint_nav()
        if i == 2:
            self.mapp.refresh()
            self.mapp.map.setFocus()
        if i == 3:
            self.radio.call(self.radio.refresh_stats)

    def _paint_nav(self) -> None:
        for b in self.nav_btns:
            b.setIcon(nav_icon(b.property("kind"), BLUE if b.isChecked() else SUB))
        self.update_badge()

    def update_badge(self) -> None:
        try:
            n = sum(s.get("unread", 0) for s in self.store.summaries().values())
        except Exception:
            n = 0
        self.nav_btns[0].setText(f"Chats ({n})" if n else "Chats")
        self.setWindowTitle(f"{APP_NAME} ({n})" if n else APP_NAME)

    def _focus_search(self) -> None:
        page = self.pages.currentWidget()
        if hasattr(page, "search"):
            page.search.setFocus()
            page.search.selectAll()

    def open_chat(self, key: str) -> None:
        self.go(0)
        self.chats.open(key)

    def show_contact(self, pk: str) -> None:
        self.go(1)
        self.contacts.selected = pk
        self.contacts.refresh()
        self.contacts.show(pk)

    def show_on_map(self, pk: str) -> None:
        self.go(2)
        self.mapp.focus(pk)

    # ---- uConsole gamepad: A/B zoom the map, D-pad pans it
    def on_pad_button(self, b: str) -> None:
        if not self.isActiveWindow() or self.pages.currentIndex() != 2:
            return
        if b == "A":
            self.mapp.map.zoom_by(1)
        elif b == "B":
            self.mapp.map.zoom_by(-1)

    def on_pad_axis(self, dx: int, dy: int) -> None:
        self.pad_dir = (dx, dy)
        if (dx or dy) and self.isActiveWindow() and self.pages.currentIndex() == 2:
            self._pad_pan()
            self.pad_timer.start()
        else:
            self.pad_timer.stop()

    def _pad_pan(self) -> None:
        dx, dy = self.pad_dir
        if not (dx or dy) or self.pages.currentIndex() != 2:
            self.pad_timer.stop()
            return
        self.mapp.map.pan_by(dx * 40, dy * 40)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
        else:
            self.showFullScreen()
            self.show_toast("Full screen. Press F11 to exit")

    def set_pref(self, key: str, value) -> None:
        self.prefs[key] = value
        try:
            self.prefs_path.write_text(json.dumps(self.prefs, indent=2))
        except OSError:
            pass

    def request(self, pk: str, kind: str) -> None:
        c = self.radio.contact_map.get(pk)
        if not c or not self.connected:
            return
        self.pending[pk] = kind
        fn = self.radio.request_telemetry if kind == "telemetry" else self.radio.request_status
        self.radio.call(fn, c)
        self._refresh_contact(pk)

    def login_dialog(self, c: dict) -> None:
        d = QDialog(self)
        d.setWindowTitle(f"Log in to {c.get('adv_name', '')}")
        d.setStyleSheet(STYLE + f"QDialog {{ background:{PANEL}; }}")
        f = QFormLayout(d)
        f.addRow(label("Leave empty for guest access. Admin passwords are set by the repeater's owner.", "sub", wrap=True))
        pw = QLineEdit()
        pw.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Password", pw)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.pending[c["public_key"]] = "login"
            self.radio.call(self.radio.login, c, pw.text())
            self._refresh_contact(c["public_key"])

    def _refresh_contact(self, pk: str) -> None:
        if self.contacts.selected == pk:
            self.contacts.show(pk)

    def on_busy(self, pk: str, busy: bool) -> None:
        if not busy:
            self.pending.pop(pk, None)
            self._refresh_contact(pk)

    def on_telemetry(self, pk: str, data) -> None:
        if pk == "self":
            self.radiop.set_my_telemetry(data)
            return
        name = self.radio.contact_map.get(pk, {}).get("adv_name", "node")
        self.show_toast(f"Telemetry received from {name}" if data is not None else
                        f"No telemetry reply from {name}. Check its telemetry sharing settings", 5000)
        self._refresh_contact(pk)

    def on_node_status(self, pk: str, data) -> None:
        name = self.radio.contact_map.get(pk, {}).get("adv_name", "node")
        self.show_toast(f"Status received from {name}" if data is not None
                        else f"No status reply from {name}. Try logging in first")
        self._refresh_contact(pk)

    # ---- radio events
    def on_status(self, state: str, detail: str) -> None:
        self.connected = state == "connected"
        color = {"connected": GREEN, "connecting": YELLOW, "busy": ORANGE, "offline": RED}.get(state, SUB)
        self.dot.setStyleSheet(f"color:{color}; font-size:20px;")
        self.dot_text.setText({"connected": "Online", "connecting": "Connecting", "busy": "Radio busy",
                               "offline": "Offline"}.get(state, state))
        self.dot_text.setToolTip(detail)
        self.dot.setToolTip(detail)
        self.radiop.conn.setText(detail if state != "connected" else "Connected to the internal LoRa radio")
        if state in ("busy", "offline") and detail:
            self.show_toast(detail, 5000)
        self.chats._count()

    def on_self(self, me: dict) -> None:
        self.radiop.set_self(me)
        if self.pages.currentIndex() == 2:
            self.mapp.refresh()

    def on_contacts(self, _c: dict) -> None:
        self.contacts.refresh()
        self.chats.refresh_list()
        if self.pages.currentIndex() == 2:
            self.mapp.refresh()

    def on_channels(self, chans: list) -> None:
        self.radiop.set_channels(chans)
        self.chats.refresh_list()
        if self.chats.current is None and chans:
            pass

    def _minute(self) -> None:
        self._minutes = getattr(self, "_minutes", 0) + 1
        if self.connected and self.prefs.get("follow_gps") and self._minutes % 5 == 0:
            self.radio.call(self.radio.follow_gps)
        self.chats.refresh_list()
        if self.connected:
            self.radio.call(self.radio.refresh_stats)

    # ---- dialogs
    def join_channel_dialog(self) -> None:
        if not self.connected:
            self.show_toast("Connect to the radio first")
            return
        d = QDialog(self)
        d.setWindowTitle("Join a channel")
        d.setStyleSheet(STYLE + f"QDialog {{ background:{PANEL}; }}")
        f = QFormLayout(d)
        name = QLineEdit()
        name.setPlaceholderText("#hashtag or channel name")
        key = QLineEdit()
        key.setPlaceholderText("32 hex characters (leave empty for #hashtag channels)")
        f.addRow(label("Hashtag channels (like #puertorico) need only the name: the key comes from it.\n"
                       "Private channels need the secret key from whoever made them.", "sub", wrap=True))
        f.addRow("Name", name)
        f.addRow("Key", key)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        n, k = name.text().strip(), key.text().strip().replace(" ", "")
        if not n:
            return
        if k and (len(k) != 32 or any(ch not in "0123456789abcdefABCDEF" for ch in k)):
            self.show_toast("The key must be 32 hex characters")
            return
        if not k and not n.startswith("#"):
            self.show_toast("Private channels need a key. Or start the name with # for a hashtag channel")
            return
        self.radio.call(self.radio.join_channel, n, k)

    def channel_dialog(self, ch: dict) -> None:
        d = QDialog(self)
        d.setWindowTitle(ch["name"])
        d.setStyleSheet(STYLE + f"QDialog {{ background:{PANEL}; }}")
        v = QVBoxLayout(d)
        v.addWidget(label(ch["name"], "h2"))
        v.addWidget(label("Share this key with people you want in the channel:", "sub"))
        k = QLineEdit(ch["secret"])
        k.setReadOnly(True)
        v.addWidget(k)
        row = QHBoxLayout()
        cp = QPushButton("Copy key")
        cp.clicked.connect(lambda: (QGuiApplication.clipboard().setText(ch["secret"]), self.show_toast("Key copied")))
        row.addWidget(cp)
        lv = QPushButton("Leave channel")
        lv.setObjectName("danger")
        def leave():
            if QMessageBox.question(d, "Leave channel", f"Leave {ch['name']}? Its history stays on this uConsole."
                                    ) == QMessageBox.StandardButton.Yes:
                self.radio.call(self.radio.leave_channel, ch["idx"])
                if self.chats.current == f"ch:{ch['idx']}":
                    self.chats.current = None
                    self.chats.stack.setCurrentIndex(0)
                    self.chats._set_header(None)
                d.accept()
        lv.clicked.connect(leave)
        row.addWidget(lv)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(d.accept)
        row.addWidget(close)
        v.addLayout(row)
        d.resize(520, 180)
        d.exec()

    def show_toast(self, text: str, ms: int = 2600) -> None:
        self.toast.setText(text)
        self.toast.adjustSize()
        self.toast.move((self.width() - self.toast.width()) // 2 + 44, self.height() - self.toast.height() - 90)
        self.toast.raise_()
        self.toast.show()
        self.toast_timer.start(ms)

    def changeEvent(self, ev) -> None:
        super().changeEvent(ev)
        if self.isActiveWindow() and self.chats.current and self.pages.currentIndex() == 0:
            self.store.mark_read(self.chats.current)
            QTimer.singleShot(0, self.chats.refresh_list)

    def closeEvent(self, ev) -> None:
        self.radio.shutdown()
        ev.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("mesh-commander")
    icon = Path(__file__).resolve().parent / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyleSheet(STYLE)
    w = MainWindow()
    if "--windowed" not in sys.argv:
        w.showMaximized()
    else:
        w.show()
    snap = os.environ.get("MC_SNAPSHOT_DIR")
    if snap:  # testing aid: save each tab as a PNG, then quit
        def shoot(i=0):
            if i == 4:
                app.quit()
                return
            w.go(i)
            if i == 0 and w.chats.list.count():
                w.chats.list.setCurrentRow(0)
            if i == 1 and w.contacts.list.count():
                w.contacts.list.setCurrentRow(0)
            QTimer.singleShot(2500 if i == 2 else 800, lambda: (w.grab().save(f"{snap}/tab{i}.png"), shoot(i + 1)))
        QTimer.singleShot(int(os.environ.get("MC_SNAPSHOT_DELAY", "12000")), shoot)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
