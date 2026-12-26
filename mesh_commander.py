#!/usr/bin/env python3
"""Mesh Commander: a landscape MeshCore companion app for the uConsole.

Connects to the MeshCore companion service on 127.0.0.1:5000 (MeshCoreRPI
driving the internal SX1262). Layout is built for the 1280x720 screen and a
keyboard: tabs down the left, list and conversation side by side.

Shortcuts: Ctrl+1..5 switch tabs, Ctrl+F search, Ctrl+N join channel,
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
from PyQt6.QtGui import (QPalette, QAction, QBrush, QColor, QFont, QGuiApplication, QIcon, QKeySequence, QPainter,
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
QDialog, QMessageBox, QInputDialog {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
QComboBox QAbstractItemView {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {SEP};
  selection-background-color: {BLUE}; selection-color: {TEXT}; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 0 8px; }}
QMenu {{ background: {PANEL2}; border: 1px solid {SEP}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {BLUE}; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {SEP}; padding: 6px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; }}
"""


def dark_palette() -> QPalette:
    """Dark palette so native pop-ups (message boxes, menus, combo lists) match the stylesheet."""
    pal = QPalette()
    for role, col in ((QPalette.ColorRole.Window, PANEL), (QPalette.ColorRole.WindowText, TEXT),
                      (QPalette.ColorRole.Base, PANEL2), (QPalette.ColorRole.AlternateBase, PANEL),
                      (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.Button, PANEL2),
                      (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.ToolTipBase, PANEL2),
                      (QPalette.ColorRole.ToolTipText, TEXT), (QPalette.ColorRole.Highlight, BLUE),
                      (QPalette.ColorRole.HighlightedText, TEXT), (QPalette.ColorRole.PlaceholderText, SUB),
                      (QPalette.ColorRole.Link, BLUE)):
        pal.setColor(role, QColor(col))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(SUB))
    return pal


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
    elif kind == "manage":   # repeater tower with a gear-like hub
        p.drawLine(QPointF(s * .5, s * .3), QPointF(s * .3, s * .9))
        p.drawLine(QPointF(s * .5, s * .3), QPointF(s * .7, s * .9))
        p.drawLine(QPointF(s * .38, s * .65), QPointF(s * .62, s * .65))
        p.drawEllipse(QPointF(s * .5, s * .22), s * .07, s * .07)
        p.drawArc(QRectF(s * .28, s * .0, s * .44, s * .44), 30 * 16, 120 * 16)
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


def when(ts: int) -> str:
    a = ago(ts)
    return "just now" if a == "now" else f"{a} ago"


def snr_text(snr) -> str:
    """SNR in dB with a plain-words rating for LoRa."""
    if snr is None:
        return "?"
    word = ("excellent" if snr >= 5 else "good" if snr >= 0 else "fair" if snr >= -7 else
            "weak" if snr >= -13 else "very weak")
    return f"SNR {snr:+.1f} dB ({word})"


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

        self._signal_card(c)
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

    def _signal_card(self, c: dict) -> None:
        pk = c["public_key"]
        rpt = c.get("type") in (2, 3)
        f, fl = card("Signal check")
        last = self.app.store.last_telemetry(pk, "ping")
        if last:
            ts, r = last
            if not r.get("ok"):
                fl.addWidget(label(f"No reply to the last ping ({when(ts)}). It may be out of range, or (for a person) "
                                   "not sharing telemetry with you.", "sub", wrap=True))
            elif r.get("kind") == "trace":
                rows = [(f"{leg['from']} → {leg['to']}", snr_text(leg.get("snr"))) for leg in r.get("legs", [])]
                rows.append(("Round trip", f"{r.get('rtt', 0):.1f} s"))
                fl.addLayout(kv_grid(rows))
                fl.addWidget(label(f"Pinged {when(ts)}. Each line is how well that hop was heard.", "sub", wrap=True))
            else:
                rows = [("Its reply, heard here", snr_text(r.get("snr")) +
                         (f" · RSSI {r['rssi']} dBm" if r.get("rssi") is not None else "")),
                        ("Round trip", f"{r.get('rtt', 0):.1f} s")]
                fl.addLayout(kv_grid(rows))
                fl.addWidget(label(f"Pinged {when(ts)}. Over several hops this is the last hop's signal.",
                                   "sub", wrap=True))
        else:
            fl.addWidget(label("Measures the signal between you. Repeaters and rooms report both directions." if rpt else
                               "Asks it for telemetry and measures the reply's signal. It only answers if its "
                               "telemetry sharing allows you.", "sub", wrap=True))
        row = QHBoxLayout()
        busy = self.app.pending.get(pk)
        b = QPushButton("Pinging…" if busy == "ping" else "Ping")
        b.setObjectName("primary")
        b.setEnabled(not busy and self.app.connected)
        b.clicked.connect(lambda: self.app.ping(pk))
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


# ----------------------------------------------------------------- repeater remote admin
# MeshCore repeater/room-server CLI settings: key -> (label, kind, hint). kind: text, num, onoff, choice:a|b
RPT_SETTINGS = [
    ("Identity", [
        ("name", "Name", "text", ""),
        ("lat", "Latitude", "num", "Shown in its adverts"),
        ("lon", "Longitude", "num", ""),
        ("owner.info", "Owner info", "text", "Contact details for other operators. | starts a new line"),
    ]),
    ("Repeating", [
        ("repeat", "Repeat packets", "onoff", "Off turns it into a listen-only node"),
        ("flood.max", "Max flood hops", "num", "Floods that already took more hops are not repeated (up to 64)"),
        ("advert.interval", "Nearby advert every (min)", "num", "Zero-hop advert. 0 turns it off, otherwise 60-240"),
        ("flood.advert.interval", "Mesh advert every (hours)", "num", "Flood advert. 0 turns it off, otherwise 3-168"),
        ("loop.detect", "Loop detection", "choice:off|minimal|moderate|strict", "Newer firmware only"),
    ]),
    ("Timing", [
        ("txdelay", "Flood TX delay factor", "num", "Random wait before repeating a flood (0-2)"),
        ("direct.txdelay", "Direct TX delay factor", "num", "Same for direct-routed packets (0-2)"),
        ("rxdelay", "RX delay base", "num", "Favours stronger signals when several copies arrive. 0 is off"),
        ("af", "Airtime factor", "num", "Duty-cycle budget. 0 means no limit"),
        ("multi.acks", "Extra ACKs", "num", "0 or 1"),
    ]),
    ("Access", [
        ("guest.password", "Guest password", "text", "Lets people read status. Empty means no guest login"),
        ("allow.read.only", "Allow read-only logins", "onoff", "Lets anyone log in without a password and read"),
    ]),
]
RPT_RADIO_KEYS = ("radio", "tx")
# MeshCore app presets: name, MHz, kHz, SF, CR
LORA_PRESETS = [
    ("USA/Canada (recommended)", 910.525, 62.5, 7, 5),
    ("EU/UK narrow", 869.618, 62.5, 8, 8),
    ("EU/UK long range", 869.525, 250.0, 11, 5),
]
RPT_BWS = ["7.8", "10.4", "15.6", "20.8", "31.25", "41.7", "62.5", "125", "250", "500"]


def _cli_value(reply: Optional[str]) -> Optional[str]:
    """'> 62.5' -> '62.5'. None for no reply or an error/unknown setting."""
    if reply is None:
        return None
    r = reply.strip()
    if r.startswith(">"):
        return r[1:].strip()
    return None


class RepeaterPage(QWidget):
    """Log in to your own repeaters and room servers and change their settings over the mesh."""

    def __init__(self, app: "MainWindow") -> None:
        super().__init__()
        self.app = app
        self.selected: Optional[str] = None
        self.state: dict[str, dict] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        left = QWidget()
        left.setObjectName("listpane")
        left.setFixedWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 0)
        ll.setSpacing(10)
        ll.addWidget(label("Manage", "title"))
        ll.addWidget(label("Repeaters and room servers you can log in to as admin.", "sub", wrap=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search repeaters")
        self.search.textChanged.connect(self.refresh_list)
        ll.addWidget(self.search)
        self.list = QListWidget()
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(self._picked)
        ll.addWidget(self.list, 1)
        lay.addWidget(left)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.detail_scroll, 1)
        self._empty()
        app.radio.rpt.connect(self.on_rpt)

    # ---- list
    def refresh_list(self) -> None:
        q = self.search.text().strip().lower()
        saved = self.app.prefs.get("rpt_pw", {})
        cs = [c for c in self.app.radio.contact_map.values() if c.get("type") in (2, 3)]
        cs.sort(key=lambda c: (c["public_key"] not in saved and not self.state.get(c["public_key"], {}).get("login"),
                               -(c.get("last_advert") or 0)))
        self.list.blockSignals(True)
        self.list.clear()
        sel = None
        for c in cs:
            name = c.get("adv_name") or c["public_key"][:8]
            if q and q not in name.lower():
                continue
            pk = c["public_key"]
            st = self.state.get(pk, {})
            tag = "Admin · " if st.get("admin") else ("Saved · " if pk in saved else "")
            row = ConvRow(name, f"{tag}{CONTACT_TYPES.get(c.get('type'), 'Node')} · {hops_text(c)}",
                          ago(c.get("last_advert", 0)), 0, avatar(name, TYPE_COLORS.get(c.get("type"), BLUE)))
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, pk)
            it.setSizeHint(QSize(300, 66))
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
            if pk == self.selected:
                sel = self.list.count() - 1
        if sel is not None:
            self.list.setCurrentRow(sel)
        self.list.blockSignals(False)

    def _picked(self, it) -> None:
        if it:
            self.selected = it.data(Qt.ItemDataRole.UserRole)
            self.build()

    # ---- detail
    def _new_panel(self) -> None:
        self.detail = QWidget()
        self.dl = QVBoxLayout(self.detail)
        self.dl.setContentsMargins(28, 24, 28, 24)
        self.dl.setSpacing(14)
        self.detail_scroll.setWidget(self.detail)

    def _empty(self) -> None:
        self._new_panel()
        self.dl.addStretch(1)
        t = label("Pick a repeater to manage it", "sub")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dl.addWidget(t)
        t = label("It must be in your contacts: send an advert from it, or wait to hear one.", "sub", wrap=True)
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dl.addWidget(t)
        self.dl.addStretch(2)

    def contact(self) -> Optional[dict]:
        return self.app.radio.contact_map.get(self.selected or "")

    def st(self) -> dict:
        return self.state.setdefault(self.selected, {"values": {}, "log": []})

    def build(self) -> None:
        c = self.contact()
        if not c:
            self._empty()
            return
        st = self.st()
        self._new_panel()
        self.fields: dict[str, QWidget] = {}
        head = QHBoxLayout()
        name = c.get("adv_name", "")
        a = QLabel()
        a.setPixmap(avatar(name, TYPE_COLORS.get(c.get("type"), BLUE), 64))
        head.addWidget(a)
        col = QVBoxLayout()
        col.addWidget(label(name, "title"))
        col.addWidget(label(f"{CONTACT_TYPES.get(c.get('type'), 'Node')} · {hops_text(c)} · last heard "
                            f"{ago(c.get('last_advert', 0))} ago", "sub"))
        head.addLayout(col, 1)
        self.dl.addLayout(head)
        self.busy_lbl = label(st.get("busy", ""), "sub")
        self.busy_lbl.setStyleSheet(f"color:{ORANGE}; font-weight:600;")
        self.dl.addWidget(self.busy_lbl)

        # login
        f, fl = card("Admin login")
        row = QHBoxLayout()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw.setPlaceholderText("Admin password")
        self.pw.setText(self.app.prefs.get("rpt_pw", {}).get(self.selected, ""))
        self.pw.returnPressed.connect(self._login)
        row.addWidget(self.pw, 1)
        self.remember = QCheckBox("Remember on this uConsole")
        self.remember.setChecked(self.selected in self.app.prefs.get("rpt_pw", {}))
        row.addWidget(self.remember)
        self.login_btn = QPushButton("Log in")
        self.login_btn.setObjectName("primary")
        self.login_btn.clicked.connect(self._login)
        row.addWidget(self.login_btn)
        fl.addLayout(row)
        if st.get("login"):
            fl.addWidget(label("Logged in as admin: you can change settings." if st.get("admin") else
                               "Logged in, but not as admin: settings can be read, not changed.", "sub"))
        else:
            fl.addWidget(label("Log in with the admin password set when the repeater was flashed "
                               "(MeshCore's default is \"password\"; change it below once you're in). "
                               "A remembered password is stored unencrypted in ~/.config/mesh-commander.json.",
                               "sub", wrap=True))
        self.dl.addWidget(f)
        self._status_card()
        if not st.get("login"):
            self.dl.addStretch(1)
            return
        self._actions_card()
        self._settings_cards()
        self._neigh_card()
        self._console_card()
        self.dl.addStretch(1)
        self._fill_values()

    def _status_card(self) -> None:
        f, fl = card("Status")
        self.status_box = QVBoxLayout()
        fl.addLayout(self.status_box)
        row = QHBoxLayout()
        b = QPushButton("Refresh status")
        b.clicked.connect(lambda: self._do(self.app.radio.rpt_status))
        row.addWidget(b)
        row.addStretch(1)
        fl.addLayout(row)
        self.dl.addWidget(f)
        self._show_status()

    def _show_status(self) -> None:
        while self.status_box.count():
            it = self.status_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                w = QWidget()
                w.setLayout(it.layout())
                w.deleteLater()
        last = self.app.store.last_telemetry(self.selected, "status")
        if last:
            w = QWidget()
            w.setLayout(kv_grid(format_status(last[1])))
            self.status_box.addWidget(w)
            self.status_box.addWidget(label(f"Received {ago(last[0])} ago", "sub"))
        else:
            self.status_box.addWidget(label("No status yet.", "sub"))

    def _actions_card(self) -> None:
        f, fl = card("Actions")
        row = QHBoxLayout()
        rows = [row]
        for n, (text, cmds, tip) in enumerate( (("Advert whole mesh", ["advert"], "Flood advert now"),
                                ("Advert nearby", ["advert.zerohop"], "Zero-hop advert now"),
                                ("Sync clock", None, "Set its clock to this uConsole's time"),
                                ("Clear stats", ["clear stats"], "Reset its packet counters"),
                                ("Firmware version", ["ver"], ""))):
            if n == 3:
                row.addStretch(1)
                row = QHBoxLayout()
                rows.append(row)
            b = QPushButton(text)
            b.setToolTip(tip)
            if cmds is None:
                b.clicked.connect(self._sync_clock)
            else:
                b.clicked.connect(lambda _=False, cmds=cmds: self._run(cmds))
            row.addWidget(b)
        row.addStretch(1)
        rb = QPushButton("Reboot")
        rb.setObjectName("danger")
        rb.clicked.connect(self._reboot)
        row.addWidget(rb)
        for r in rows:
            fl.addLayout(r)
        self.dl.addWidget(f)

    def _field(self, key: str, kind: str) -> QWidget:
        if kind == "onoff":
            w = QComboBox()
            w.addItems(["", "on", "off"])
        elif kind.startswith("choice:"):
            w = QComboBox()
            w.addItems([""] + kind[7:].split("|"))
        else:
            w = QLineEdit()
            w.setPlaceholderText("not read yet")
        self.fields[key] = w
        return w

    @staticmethod
    def _get_w(w: QWidget) -> str:
        return w.currentText() if isinstance(w, QComboBox) else w.text().strip()

    @staticmethod
    def _set_w(w: QWidget, v: Optional[str]) -> None:
        if isinstance(w, QComboBox):
            i = w.findText(v or "")
            w.setCurrentIndex(max(0, i))
            w.setEnabled(v is not None)
        else:
            w.setText(v or "")
            w.setPlaceholderText("not supported or no reply" if v is None else "")

    def _settings_cards(self) -> None:
        top = QHBoxLayout()
        top.addWidget(label("Settings", "title"), 1)
        rd = QPushButton("Read settings")
        rd.setToolTip("Asks the repeater for each setting, one at a time over the mesh")
        rd.clicked.connect(self._read_all)
        top.addWidget(rd)
        sv = QPushButton("Save changes")
        sv.setObjectName("primary")
        sv.clicked.connect(self._save)
        top.addWidget(sv)
        self.dl.addLayout(top)
        self.dl.addWidget(label("Read first. Save sends only the settings you changed.", "sub"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        cards = list(RPT_SETTINGS)
        for i, (title, items) in enumerate(cards):
            f, fl = card(title)
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(6)
            r = 0
            for key, text, kind, hint in items:
                g.addWidget(label(text), r, 0)
                w = self._field(key, kind)
                if hint:
                    w.setToolTip(hint)
                g.addWidget(w, r, 1)
                r += 1
            g.setColumnStretch(1, 1)
            fl.addLayout(g)
            fl.addStretch(1)
            grid.addWidget(f, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.dl.addLayout(grid)

        # radio
        f, fl = card("Radio (careful)")
        g = QHBoxLayout()
        for key, text, w in (("freq", "MHz", QLineEdit()), ("bw", "BW kHz", QComboBox()),
                             ("sf", "SF", QSpinBox()), ("cr", "CR", QSpinBox()), ("tx", "TX dBm", QSpinBox())):
            if isinstance(w, QComboBox):
                w.addItems([""] + RPT_BWS)
            if isinstance(w, QSpinBox):
                w.setRange(*{"sf": (5, 12), "cr": (5, 8), "tx": (-9, 30)}[key])
                w.setSpecialValueText(" ")
                w.setMinimum(w.minimum() - 1)
                w.setValue(w.minimum())
            self.fields[key] = w
            if key == "tx":
                g.addStretch(1)
                fl.addLayout(g)
                g = QHBoxLayout()
                g.addWidget(label(text))
            if key != "tx":
                g.addWidget(label(text))
            g.addWidget(w, 1 if key == "freq" else 0)
        g.addStretch(1)
        b = QPushButton("Apply radio")
        b.clicked.connect(self._save_radio)
        g.addWidget(b)
        fl.addLayout(g)
        fl.addWidget(label("Changing frequency, bandwidth, SF or CR moves the repeater off your mesh until it "
                           "reboots, and then you can only reach it on the new settings. TX power applies at once.",
                           "sub", wrap=True))
        self.dl.addWidget(f)

        # admin password
        f, fl = card("Change admin password")
        row = QHBoxLayout()
        self.newpw = QLineEdit()
        self.newpw.setEchoMode(QLineEdit.EchoMode.Password)
        self.newpw.setPlaceholderText("New admin password (up to 15 characters)")
        self.newpw.setMaxLength(15)
        row.addWidget(self.newpw, 1)
        b = QPushButton("Change password")
        b.clicked.connect(self._change_pw)
        row.addWidget(b)
        fl.addLayout(row)
        self.dl.addWidget(f)

    def _neigh_card(self) -> None:
        f, fl = card("Neighbours (repeaters it hears directly)")
        self.neigh_box = QVBoxLayout()
        fl.addLayout(self.neigh_box)
        row = QHBoxLayout()
        b = QPushButton("Get neighbours")
        b.clicked.connect(lambda: self._do(self.app.radio.rpt_neighbours))
        row.addWidget(b)
        row.addStretch(1)
        fl.addLayout(row)
        self.dl.addWidget(f)
        self._show_neigh()

    def _show_neigh(self) -> None:
        while self.neigh_box.count():
            it = self.neigh_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        res = self.st().get("neigh")
        if res is None:
            self.neigh_box.addWidget(label("Not asked yet.", "sub"))
            return
        if not res.get("neighbours"):
            self.neigh_box.addWidget(label("It hasn't heard any other repeater directly.", "sub"))
            return
        rows = []
        for n in sorted(res["neighbours"], key=lambda n: n.get("secs_ago", 1e9)):
            c = self.app.radio.contact_by_prefix(n.get("pubkey", ""))
            nm = c.get("adv_name") if c else n.get("pubkey", "")[:8]
            rows.append((nm, f"SNR {n.get('snr', 0):.1f} dB · heard {ago(time.time() - n.get('secs_ago', 0))} ago"))
        w = QWidget()
        w.setLayout(kv_grid(rows))
        self.neigh_box.addWidget(w)

    def _console_card(self) -> None:
        f, fl = card("Command line")
        self.out = QLabel()
        self.out.setWordWrap(True)
        self.out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.out.setStyleSheet("font-family: monospace; font-size: 13px;")
        self.out.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        fl.addWidget(self.out)
        row = QHBoxLayout()
        self.cmd = QLineEdit()
        self.cmd.setPlaceholderText("Any MeshCore repeater command, e.g. get radio, neighbors, log, set af 1")
        self.cmd.returnPressed.connect(self._send_cmd)
        row.addWidget(self.cmd, 1)
        b = QPushButton("Send")
        b.clicked.connect(self._send_cmd)
        row.addWidget(b)
        fl.addLayout(row)
        self.dl.addWidget(f)
        self._show_log()

    def _show_log(self) -> None:
        if hasattr(self, "out"):
            try:
                log = self.st()["log"][-14:]
                self.out.setText("\n".join(log) if log else "Replies to actions and commands appear here.")
            except RuntimeError:
                pass

    # ---- actions
    def _do(self, fn, *args) -> None:
        c = self.contact()
        if c and self.app.connected:
            self.app.radio.call(fn, c, *args)
        elif not self.app.connected:
            self.app.show_toast("Not connected to the radio")

    def _login(self) -> None:
        pw = self.pw.text()
        saved = dict(self.app.prefs.get("rpt_pw", {}))
        if self.remember.isChecked():
            saved[self.selected] = pw
        else:
            saved.pop(self.selected, None)
        self.app.set_pref("rpt_pw", saved)
        self._do(self.app.radio.rpt_login, pw)

    def _run(self, cmds: list) -> None:
        self._do(self.app.radio.rpt_run, cmds)

    def _sync_clock(self) -> None:
        self._run(["clock sync"])

    def _reboot(self) -> None:
        if QMessageBox.question(self, "Reboot repeater",
                                f"Reboot {self.contact().get('adv_name', 'the repeater')}? It stops repeating "
                                "for a few seconds, and you'll need to log in again.") == QMessageBox.StandardButton.Yes:
            self._run(["reboot"])
            self.st()["login"] = False

    def _read_all(self) -> None:
        keys = [k for _t, items in RPT_SETTINGS for k, *_ in items] + list(RPT_RADIO_KEYS)
        self._do(self.app.radio.rpt_get, keys)

    def _fill_values(self) -> None:
        v = self.st()["values"]
        for key, w in getattr(self, "fields", {}).items():
            if key in ("freq", "bw", "sf", "cr"):
                parts = (v.get("radio") or "").split(",")
                if len(parts) == 4:
                    val = dict(zip(("freq", "bw", "sf", "cr"), parts))[key]
                    if isinstance(w, QSpinBox):
                        w.setValue(int(float(val)))
                    elif isinstance(w, QComboBox):
                        b = str(float(val)).rstrip("0").rstrip(".")
                        if w.findText(b) < 0:
                            w.addItem(b)
                        w.setCurrentIndex(w.findText(b))
                    else:
                        w.setText(val)
                continue
            if key == "tx":
                if v.get("tx") not in (None, ""):
                    try:
                        w.setValue(int(float(v["tx"])))
                    except ValueError:
                        pass
                continue
            if key in v:
                self._set_w(w, v[key])

    def _save(self) -> None:
        v = self.st()["values"]
        if not v:
            self.app.show_toast("Read the settings first")
            return
        cmds = []
        for _t, items in RPT_SETTINGS:
            for key, _text, _kind, _hint in items:
                w = self.fields[key]
                new = self._get_w(w)
                if key in v and v[key] is not None and new != v[key] and new != "":
                    cmds.append(f"set {key} {new}")
                elif key == "guest.password" and v.get(key) not in (None,) and new == "" and v[key] != "":
                    cmds.append("set guest.password ")
        if not cmds:
            self.app.show_toast("Nothing changed")
            return
        self.st()["pending_set"] = True
        self._run(cmds)

    def _save_radio(self) -> None:
        v = self.st()["values"]
        f = self.fields
        cmds = []
        if f["tx"].value() >= f["tx"].minimum() + 1 and str(f["tx"].value()) != (v.get("tx") or ""):
            cmds.append(f"set tx {f['tx'].value()}")
        radio = f"{f['freq'].text().strip()},{f['bw'].currentText()},{f['sf'].value()},{f['cr'].value()}"
        old = v.get("radio") or ""
        try:
            changed = [float(x) for x in radio.split(",")] != [float(x) for x in old.split(",")]
        except ValueError:
            changed = False
        if changed:
            if QMessageBox.warning(self, "Change repeater radio",
                                   f"Set the radio to {radio.replace(',', ', ')}?\n\nAfter its next reboot it will "
                                   "only talk to nodes on those settings, including this uConsole. Make sure that's "
                                   "what your mesh uses and that it's legal where the repeater is.",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) \
                    != QMessageBox.StandardButton.Yes:
                return
            cmds.append(f"set radio {radio}")
        if not cmds:
            self.app.show_toast("Read the settings first, or nothing changed")
            return
        self.st()["pending_set"] = True
        self._run(cmds)

    def _change_pw(self) -> None:
        pw = self.newpw.text()
        if not pw:
            return
        if QMessageBox.question(self, "Change admin password",
                                "Change the admin password? You'll need the new one to log in "
                                "from now on.") != QMessageBox.StandardButton.Yes:
            return
        self._run([f"password {pw}"])
        if self.remember.isChecked():
            saved = dict(self.app.prefs.get("rpt_pw", {}))
            saved[self.selected] = pw
            self.app.set_pref("rpt_pw", saved)
        self.newpw.clear()

    def _send_cmd(self) -> None:
        t = self.cmd.text().strip()
        if t:
            self.cmd.clear()
            self._run([t])

    # ---- radio events
    def on_rpt(self, pk: str, kind: str, data) -> None:
        st = self.state.setdefault(pk, {"values": {}, "log": []})
        here = pk == self.selected
        if kind == "busy":
            st["busy"] = data
            if here and hasattr(self, "busy_lbl"):
                try:
                    self.busy_lbl.setText(data)
                except RuntimeError:
                    pass
        elif kind == "login":
            st["login"] = data["ok"]
            st["admin"] = data.get("admin", False)
            name = self.app.radio.contact_map.get(pk, {}).get("adv_name", "")
            self.app.show_toast(f"Logged in to {name}" if data["ok"] else "Login failed or no reply")
            if data["ok"]:
                self.app.radio.call(self.app.radio.rpt_status, self.app.radio.contact_map[pk])
            self.refresh_list()
            if here:
                self.build()
        elif kind == "status":
            if data is None and here:
                self.app.show_toast("No status reply")
            if here and hasattr(self, "status_box"):
                try:
                    self._show_status()
                except RuntimeError:
                    pass
        elif kind == "neighbours":
            st["neigh"] = data
            if data is None:
                self.app.show_toast("No reply to the neighbours request")
            if here:
                try:
                    self._show_neigh()
                except RuntimeError:
                    pass
        elif kind == "value":
            key, reply = data
            st["values"][key] = _cli_value(reply)
        elif kind == "values_done":
            if here:
                self._fill_values()
            got = sum(1 for x in st["values"].values() if x is not None)
            self.app.show_toast(f"Read {got} settings" if got else "No replies: log in again or move closer")
        elif kind == "reply":
            cmd, reply = data
            st["log"].append(f"> {cmd}\n  {reply if reply is not None else '(no reply)'}")
            if here:
                self._show_log()
        elif kind == "run_done":
            if st.pop("pending_set", False):
                self.app.show_toast("Done. Reading settings back…")
                if here:
                    self._read_all()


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
        row.addWidget(label("Preset"))
        self.preset = QComboBox()
        self.preset.addItems([p[0] for p in LORA_PRESETS] + ["Custom"])
        self.preset.activated.connect(self._preset_picked)
        row.addWidget(self.preset, 1)
        fl.addLayout(row)
        row = QHBoxLayout()
        self.r_freq = QDoubleSpinBox()
        self.r_freq.setDecimals(3)
        self.r_freq.setRange(150.0, 960.0)
        self.r_freq.setSuffix(" MHz")
        self.r_freq.setSingleStep(0.025)
        row.addWidget(self.r_freq, 1)
        self.r_bw = QComboBox()
        self.r_bw.addItems([f"{b} kHz" for b in RPT_BWS])
        row.addWidget(self.r_bw)
        row.addWidget(label("SF"))
        self.r_sf = QSpinBox()
        self.r_sf.setRange(5, 12)
        row.addWidget(self.r_sf)
        row.addWidget(label("CR"))
        self.r_cr = QSpinBox()
        self.r_cr.setRange(5, 8)
        row.addWidget(self.r_cr)
        for w in (self.r_freq, self.r_sf, self.r_cr):
            w.valueChanged.connect(self._radio_edited)
        self.r_bw.currentIndexChanged.connect(self._radio_edited)
        b = QPushButton("Apply")
        b.clicked.connect(self._apply_radio)
        row.addWidget(b)
        fl.addLayout(row)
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
        fl.addWidget(label("Everyone on your mesh must use the same frequency, bandwidth, SF and CR. "
                           "Changes are saved on the radio and kept after a restart.", "sub", wrap=True))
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
            f"Now: <b>{me.get('radio_freq', 0):.3f} MHz</b> · BW {me.get('radio_bw', 0):g} kHz · "
            f"SF {me.get('radio_sf', '')} · CR {me.get('radio_cr', '')}")
        if not any(w.hasFocus() for w in (self.r_freq, self.r_bw, self.r_sf, self.r_cr, self.preset)):
            self._show_radio(me.get("radio_freq") or 0, me.get("radio_bw") or 0,
                             me.get("radio_sf") or 7, me.get("radio_cr") or 5)

    def _show_radio(self, freq: float, bw: float, sf: int, cr: int) -> None:
        for w in (self.r_freq, self.r_bw, self.r_sf, self.r_cr):
            w.blockSignals(True)
        self.r_freq.setValue(freq)
        b = f"{float(bw):g} kHz"
        if self.r_bw.findText(b) < 0:
            self.r_bw.addItem(b)
        self.r_bw.setCurrentIndex(self.r_bw.findText(b))
        self.r_sf.setValue(int(sf))
        self.r_cr.setValue(int(cr))
        for w in (self.r_freq, self.r_bw, self.r_sf, self.r_cr):
            w.blockSignals(False)
        self._radio_edited()

    def _radio_values(self) -> tuple:
        return (round(self.r_freq.value(), 3), float(self.r_bw.currentText().split()[0]),
                self.r_sf.value(), self.r_cr.value())

    def _radio_edited(self, *_a) -> None:
        cur = self._radio_values()
        for i, p in enumerate(LORA_PRESETS):
            if (p[1], p[2], p[3], p[4]) == cur:
                self.preset.setCurrentIndex(i)
                return
        self.preset.setCurrentIndex(len(LORA_PRESETS))

    def _preset_picked(self, i: int) -> None:
        if i < len(LORA_PRESETS):
            _n, f, b, sf, cr = LORA_PRESETS[i]
            self._show_radio(f, b, sf, cr)

    def _apply_radio(self) -> None:
        f, b, sf, cr = self._radio_values()
        me = self.app.radio.me
        if (f, b, sf, cr) == (round(me.get("radio_freq") or 0, 3), float(me.get("radio_bw") or 0),
                              me.get("radio_sf"), me.get("radio_cr")):
            self.app.show_toast("Already using these settings")
            return
        warn = ""
        if not 902.0 <= f <= 928.0:
            warn = "\n\nThat is outside the US 902-928 MHz band. Use it only where it's legal."
        if QMessageBox.question(self, "Change LoRa settings",
                                f"Switch this uConsole to {f:.3f} MHz, {b:g} kHz, SF {sf}, CR {cr}?\n\n"
                                "You'll only hear and reach nodes that use exactly the same settings." + warn) \
                != QMessageBox.StandardButton.Yes:
            return
        self.app.radio.call(self.app.radio.set_radio_params, f, b, sf, cr)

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
        for i, (kind, text) in enumerate((("chats", "Chats"), ("contacts", "Contacts"), ("map", "Map"), ("manage", "Manage"), ("radio", "Radio"))):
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
        self.rptp = RepeaterPage(self)
        self.radiop = RadioPage(self)
        for p in (self.chats, self.contacts, self.mapp, self.rptp, self.radiop):
            self.pages.addWidget(p)
        lay.addWidget(self.pages, 1)
        self.nav.idClicked.connect(self.go)
        self.nav_btns[0].setChecked(True)
        self._paint_nav()

        self.toast = QLabel(self)
        self.toast.setStyleSheet(f"background: rgba(58,58,60,240); border-radius: 14px; padding: 10px 18px; font-weight:600;")
        self.toast.hide()
        self.toast_timer = QTimer(self, singleShot=True, timeout=self.toast.hide)

        for i in range(5):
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
        r.ping_result.connect(self.on_ping)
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
            self.rptp.refresh_list()
        if i == 4:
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

    def ping(self, pk: str) -> None:
        c = self.radio.contact_map.get(pk)
        if not c or not self.connected:
            return
        self.pending[pk] = "ping"
        self.radio.call(self.radio.ping, c)
        self._refresh_contact(pk)

    def on_ping(self, pk: str, res) -> None:
        name = self.radio.contact_map.get(pk, {}).get("adv_name", "node")
        if not res or not res.get("ok"):
            self.show_toast(f"No reply from {name}", 4000)
        else:
            self.show_toast(f"{name} replied in {res.get('rtt', 0):.1f} s")
        self._refresh_contact(pk)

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
        if self.pages.currentIndex() == 3:
            self.rptp.refresh_list()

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
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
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
