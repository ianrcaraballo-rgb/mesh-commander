"""A small OpenStreetMap slippy map for PyQt6 (no WebEngine needed).

Tiles are cached on disk, so areas you've viewed once still show offline.
"""
from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import QWidget

TILE = 256
CACHE = Path.home() / ".cache" / "mesh-commander" / "tiles"
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = b"MeshCommander/1.0 (uConsole desktop MeshCore client)"


def lonlat_to_px(lon: float, lat: float, z: float) -> tuple[float, float]:
    n = TILE * (2 ** z)
    x = (lon + 180.0) / 360.0 * n
    lat = max(min(lat, 85.0511), -85.0511)
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def px_to_lonlat(x: float, y: float, z: float) -> tuple[float, float]:
    n = TILE * (2 ** z)
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lon, lat


class MapView(QWidget):
    marker_clicked = pyqtSignal(str)       # marker id

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 200)
        self.zoom = 10
        self.center = (-66.1, 18.2)          # lon, lat (Puerto Rico) until we know better
        self.tiles: dict[tuple[int, int, int], QPixmap] = {}
        self.pending: set[tuple[int, int, int]] = set()
        self.markers: list[dict] = []        # {id, lon, lat, label, color}
        self.net = QNetworkAccessManager(self)
        self.net.finished.connect(self._tile_done)
        self._drag = None
        self.offline = False
        CACHE.mkdir(parents=True, exist_ok=True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ---- public
    def set_markers(self, markers: list[dict]) -> None:
        self.markers = markers
        self.update()

    def fit(self) -> None:
        pts = [(m["lon"], m["lat"]) for m in self.markers]
        if not pts:
            return
        lons, lats = [p[0] for p in pts], [p[1] for p in pts]
        self.center = ((min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2)
        for z in range(16, 2, -1):
            x0, y0 = lonlat_to_px(min(lons), max(lats), z)
            x1, y1 = lonlat_to_px(max(lons), min(lats), z)
            if x1 - x0 < self.width() * 0.8 and y1 - y0 < self.height() * 0.8:
                self.zoom = z
                break
        self.update()

    def pan_by(self, dx: float, dy: float) -> None:
        cx, cy = lonlat_to_px(*self.center, self.zoom)
        self.center = px_to_lonlat(cx + dx, cy + dy, self.zoom)
        self.update()

    def zoom_by(self, d: int) -> None:
        self.zoom = max(2, min(18, self.zoom + d))
        self.update()

    # ---- tiles
    def _tile(self, z: int, x: int, y: int):
        key = (z, x, y)
        if key in self.tiles:
            return self.tiles[key]
        path = CACHE / str(z) / str(x) / f"{y}.png"
        if path.exists():
            pm = QPixmap(str(path))
            if not pm.isNull():
                self.tiles[key] = pm
                return pm
        if key not in self.pending and len(self.pending) < 24:
            self.pending.add(key)
            req = QNetworkRequest(QUrl(TILE_URL.format(z=z, x=x, y=y)))
            req.setRawHeader(b"User-Agent", USER_AGENT)
            reply = self.net.get(req)
            reply.setProperty("key", key)
        return None

    def _tile_done(self, reply: QNetworkReply) -> None:
        key = tuple(reply.property("key"))
        self.pending.discard(key)
        if reply.error() == QNetworkReply.NetworkError.NoError:
            data = reply.readAll()
            pm = QPixmap()
            if pm.loadFromData(data):
                z, x, y = key
                d = CACHE / str(z) / str(x)
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{y}.png").write_bytes(bytes(data))
                self.tiles[key] = pm
                self.offline = False
        else:
            self.offline = True
        reply.deleteLater()
        if len(self.tiles) > 600:
            self.tiles.clear()
        self.update()

    # ---- painting
    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#1c1c1e"))
        z = self.zoom
        cx, cy = lonlat_to_px(*self.center, z)
        ox, oy = cx - self.width() / 2, cy - self.height() / 2
        n = 2 ** z
        tx0, ty0 = int(ox // TILE), int(oy // TILE)
        tx1, ty1 = int((ox + self.width()) // TILE), int((oy + self.height()) // TILE)
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                if ty < 0 or ty >= n:
                    continue
                pm = self._tile(z, tx % n, ty)
                if pm:
                    p.drawPixmap(int(tx * TILE - ox), int(ty * TILE - oy), pm)
        # markers
        font = QFont(self.font())
        font.setPointSize(10)
        font.setBold(True)
        p.setFont(font)
        self._hit = []
        placed: list[QRectF] = []
        for m in sorted(self.markers, key=lambda m: m.get("id") != "me"):
            x, y = lonlat_to_px(m["lon"], m["lat"], z)
            sx, sy = x - ox, y - oy
            if not (-50 < sx < self.width() + 50 and -50 < sy < self.height() + 50):
                continue
            col = QColor(m.get("color", "#0a84ff"))
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(sx, sy), 8, 8)
            label = m.get("label", "")
            if label:
                w = p.fontMetrics().horizontalAdvance(label) + 12
                r = QRectF(sx + 11, sy - 11, w, 22)
                if any(r.intersects(o) for o in placed):
                    label = ""  # crowded: keep the dot, drop the name (zoom in to see it)
                else:
                    placed.append(r)
            if label:
                w = p.fontMetrics().horizontalAdvance(label) + 12
                r = QRectF(sx + 11, sy - 11, w, 22)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 170))
                p.drawRoundedRect(r, 8, 8)
                p.setPen(QColor("white"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
            self._hit.append((sx, sy, m["id"]))
        # attribution (required by OSM)
        p.setPen(QColor(0, 0, 0))
        p.fillRect(QRectF(self.width() - 190, self.height() - 18, 190, 18), QColor(255, 255, 255, 190))
        f2 = QFont(self.font()); f2.setPointSize(8); p.setFont(f2)
        p.drawText(QRectF(self.width() - 188, self.height() - 18, 186, 18),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "© OpenStreetMap contributors")
        if self.offline:
            p.setPen(QColor("#ffd60a"))
            p.drawText(QRectF(10, self.height() - 22, 300, 18), Qt.AlignmentFlag.AlignLeft,
                       "Offline: showing cached map tiles only")
        p.end()

    # ---- input
    def mousePressEvent(self, ev) -> None:
        pos = ev.position()
        for sx, sy, mid in getattr(self, "_hit", []):
            if (pos.x() - sx) ** 2 + (pos.y() - sy) ** 2 < 14 ** 2:
                self.marker_clicked.emit(mid)
                return
        self._drag = (pos, lonlat_to_px(*self.center, self.zoom))

    def mouseMoveEvent(self, ev) -> None:
        if self._drag and ev.buttons() & Qt.MouseButton.LeftButton:
            start, (cx, cy) = self._drag
            d = ev.position() - start
            self.center = px_to_lonlat(cx - d.x(), cy - d.y(), self.zoom)
            self.update()

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag = None

    def wheelEvent(self, ev) -> None:
        self.zoom_by(1 if ev.angleDelta().y() > 0 else -1)

    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        step = 80
        cx, cy = lonlat_to_px(*self.center, self.zoom)
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if k in moves:
            dx, dy = moves[k]
            self.center = px_to_lonlat(cx + dx, cy + dy, self.zoom)
            self.update()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1)
        elif k == Qt.Key.Key_Minus:
            self.zoom_by(-1)
        else:
            super().keyPressEvent(ev)
