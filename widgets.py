"""Custom widgets: treemap view for folder sizes."""
from __future__ import annotations

import colorsys
import hashlib

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from core import human_size


def _color_for(name: str, is_dir: bool, dark: bool = True) -> QColor:
    digest = hashlib.md5(name.lower().encode("utf-8", "ignore")).digest()
    hue = digest[0] / 255.0
    if dark:
        sat = 0.52 if is_dir else 0.30
        val = 0.62 if is_dir else 0.44
    else:
        sat = 0.42 if is_dir else 0.26
        val = 0.84 if is_dir else 0.92
    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return QColor(int(r * 255), int(g * 255), int(b * 255))


class TreemapWidget(QWidget):
    """Slice-and-dice treemap. Emits itemActivated on double-click (dirs)."""

    itemActivated = Signal(dict)
    itemSelected = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self._dark = True
        self._items: list[dict] = []
        self._rects: list[tuple[QRectF, dict]] = []
        self._hover_key: str | None = None
        self._selected_key: str | None = None

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_items(self, items: list[dict]) -> None:
        self._items = [item for item in items if item.get("size", 0) > 0]
        self._items.sort(key=lambda item: item["size"], reverse=True)
        self._rects = []
        self._hover_key = None
        self._selected_key = None
        self.update()

    def _compute_rects(self) -> None:
        self._rects = []
        if not self._items:
            return
        margin = 6
        x = float(margin)
        y = float(margin)
        w = max(1.0, self.width() - margin * 2)
        h = max(1.0, self.height() - margin * 2)
        total = sum(item["size"] for item in self._items) or 1
        remaining = total
        for item in self._items:
            share = item["size"] / remaining if remaining > 0 else 0
            remaining = max(0, remaining - item["size"])
            if w >= h:
                rw = max(1.0, w * share)
                rect = QRectF(x, y, rw, h)
                x += rw
                w = max(1.0, w - rw)
            else:
                rh = max(1.0, h * share)
                rect = QRectF(x, y, w, rh)
                y += rh
                h = max(1.0, h - rh)
            self._rects.append((rect, item))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        dark = self._dark
        bg = QColor("#0b1018") if dark else QColor("#f4f7fb")
        painter.fillRect(self.rect(), bg)
        if not self._items:
            painter.setPen(QColor("#5a6b80") if dark else QColor("#7b8aa0"))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(self.rect(), Qt.AlignCenter, "Aucune donnée — lance une analyse.")
            return
        self._compute_rects()
        name_font = QFont("Segoe UI", 9, QFont.DemiBold)
        size_font = QFont("Consolas", 8)
        base_border = QColor("#060a0f") if dark else QColor("#ffffff")
        accent = QColor("#b8ff3c") if dark else QColor("#2f8f00")
        hover = QColor("#e9f2fc") if dark else QColor("#14243a")
        text_color = QColor(9, 14, 20, 235) if dark else QColor(12, 22, 34, 235)
        for rect, item in self._rects:
            color = _color_for(item["name"], item.get("is_dir", False), dark)
            painter.fillRect(rect, color)
            border = base_border
            if item["path"] == self._selected_key:
                border = accent
            elif item["path"] == self._hover_key:
                border = hover
            painter.setPen(QPen(border, 2 if border != base_border else 1))
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
            if rect.width() > 56 and rect.height() > 26:
                painter.setPen(text_color)
                painter.setFont(name_font)
                name = item["name"]
                max_chars = max(3, int(rect.width() / 7.2))
                if len(name) > max_chars:
                    name = name[: max_chars - 1] + "…"
                painter.drawText(
                    rect.adjusted(6, 4, -6, -4),
                    Qt.AlignLeft | Qt.AlignTop,
                    name,
                )
                if rect.height() > 44:
                    painter.setFont(size_font)
                    painter.drawText(
                        rect.adjusted(6, 20, -6, -4),
                        Qt.AlignLeft | Qt.AlignTop,
                        human_size(item["size"]),
                    )
        painter.end()

    def _hit(self, pos: QPoint) -> tuple[QRectF, dict] | None:
        if not self._rects:
            self._compute_rects()
        point = QPoint(pos)
        for rect, item in self._rects:
            if rect.contains(point):
                return rect, item
        return None

    def mouseMoveEvent(self, event) -> None:
        hit = self._hit(event.pos())
        new_key = hit[1]["path"] if hit else None
        if new_key != self._hover_key:
            self._hover_key = new_key
            self.update()
        if hit:
            _, item = hit
            kind = "Dossier" if item.get("is_dir") else "Fichier"
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{item['path']}\n{kind} · {human_size(item['size'])}",
                self,
            )
        else:
            QToolTip.hideText()

    def mousePressEvent(self, event) -> None:
        hit = self._hit(event.pos())
        if hit:
            _, item = hit
            self._selected_key = item["path"]
            self.update()
            self.itemSelected.emit(item)

    def mouseDoubleClickEvent(self, event) -> None:
        hit = self._hit(event.pos())
        if hit and hit[1].get("is_dir"):
            self.itemActivated.emit(hit[1])

    def leaveEvent(self, event) -> None:
        self._hover_key = None
        self.update()
