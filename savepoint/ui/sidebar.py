"""Left navigation: library filters and platforms with counts."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from ..models import PLATFORMS, Game, matches_filter
from . import theme
from .widgets import label

KEY_ROLE = Qt.UserRole + 1
COUNT_ROLE = Qt.UserRole + 2
HEADER_ROLE = Qt.UserRole + 3
DOT_ROLE = Qt.UserRole + 4


class SidebarDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 36 if index.data(HEADER_ROLE) else 34)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(10, 1, -10, -1)
        text = index.data(Qt.DisplayRole)

        if index.data(HEADER_ROLE):
            f = QFont(option.font)
            f.setPixelSize(11)
            f.setBold(True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
            painter.setFont(f)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(r.adjusted(8, 0, 0, -4), Qt.AlignLeft | Qt.AlignBottom, text.upper())
            painter.restore()
            return

        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected or hovered:
            path = QPainterPath()
            path.addRoundedRect(QRectF(r), 8, 8)
            painter.fillPath(path, QColor(91, 140, 255, 50) if selected else QColor(255, 255, 255, 10))

        x = r.left() + 10
        dot = index.data(DOT_ROLE)
        if dot:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(dot))
            painter.drawEllipse(QRectF(x, r.center().y() - 4, 8, 8))
            x += 18

        f = QFont(option.font)
        f.setPixelSize(13)
        f.setBold(selected)
        painter.setFont(f)
        painter.setPen(QColor(theme.TEXT if selected else "#C9CED8"))
        painter.drawText(QRect(x, r.top(), r.right() - x - 30, r.height()), Qt.AlignLeft | Qt.AlignVCenter, text)

        count = index.data(COUNT_ROLE)
        if count is not None:
            attention = index.data(KEY_ROLE) == "attention" and count > 0
            painter.setPen(QColor(theme.DANGER if attention else theme.MUTED))
            f.setBold(attention)
            painter.setFont(f)
            painter.drawText(r.adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, str(count))
        painter.restore()


class Sidebar(QWidget):
    filter_changed = Signal(str)

    def __init__(self, games: list[Game], parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(232)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 20, 0, 14)
        layout.setSpacing(4)

        title = label("◆ Savepoint", "AppName")
        title.setContentsMargins(20, 0, 0, 0)
        tagline = label("Your saves, everywhere", "Muted")
        tagline.setContentsMargins(20, 0, 0, 10)
        layout.addWidget(title)
        layout.addWidget(tagline)

        self.list = QListWidget()
        self.list.setItemDelegate(SidebarDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        layout.addWidget(self.list, 1)

        self.footer = label("", "Muted", wrap=True)
        self.footer.setContentsMargins(20, 6, 16, 0)
        layout.addWidget(self.footer)

        self.list.currentItemChanged.connect(self._on_change)
        self.rebuild(games)

    def rebuild(self, games: list[Game]) -> None:
        """Rebuild the list (platforms come and go as games are added or removed)."""
        current = self.list.currentItem()
        key = current.data(KEY_ROLE) if current else "all"
        self.list.blockSignals(True)
        self.list.clear()
        self._add_header("Library")
        for k, name in [("all", "All games"), ("favorites", "Favorites"),
                        ("recent", "Recently played"), ("attention", "Needs attention")]:
            self._add_item(k, name)
        present = {g.platform for g in games}
        if present:
            self._add_header("Platforms")
        for pid, platform in PLATFORMS.items():
            if pid in present:
                self._add_item(f"platform:{pid}", platform.name, dot=platform.color)
        self.update_counts(games)
        row = next((i for i in range(self.list.count()) if self.list.item(i).data(KEY_ROLE) == key), 1)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        if self.list.item(row).data(KEY_ROLE) != key:
            self.filter_changed.emit(self.list.item(row).data(KEY_ROLE))

    def _add_header(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setData(HEADER_ROLE, True)
        item.setFlags(Qt.NoItemFlags)
        self.list.addItem(item)

    def _add_item(self, key: str, text: str, dot: str | None = None) -> None:
        item = QListWidgetItem(text)
        item.setData(KEY_ROLE, key)
        item.setData(DOT_ROLE, dot)
        self.list.addItem(item)

    def _on_change(self, current: QListWidgetItem | None, _prev) -> None:
        if current is not None and current.data(KEY_ROLE):
            self.filter_changed.emit(current.data(KEY_ROLE))

    def update_counts(self, games: list[Game]) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            key = item.data(KEY_ROLE)
            if key:
                item.setData(COUNT_ROLE, sum(matches_filter(g, key) for g in games))

    def set_footer(self, device: str, backend: str) -> None:
        self.footer.setText(f"This device: {device}\n{backend}")
