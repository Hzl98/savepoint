"""Small shared painting helpers and widgets."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from ..models import PLATFORMS, Game, SyncState


def paint_cover(painter: QPainter, rect: QRect, game: Game, large: bool = False) -> None:
    """Placeholder box art: platform-coloured gradient with the game's initials.
    Swap for real cover images once the scanner can fetch or import them."""
    platform = PLATFORMS[game.platform]
    base = QColor(platform.color)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, base.lighter(118))
    grad.setColorAt(1.0, base.darker(280))
    painter.fillRect(rect, grad)

    painter.save()
    painter.setClipRect(rect)
    painter.setPen(QPen(QColor(255, 255, 255, 12), 6))
    step = 22 if large else 16
    for x in range(rect.left() - rect.height(), rect.right() + step, step):
        painter.drawLine(x, rect.bottom(), x + rect.height(), rect.top())
    painter.restore()

    f = QFont()
    f.setPixelSize(int(rect.height() * (0.26 if large else 0.24)))
    f.setBold(True)
    painter.setFont(f)
    painter.setPen(QColor(255, 255, 255, 235))
    painter.drawText(rect, Qt.AlignCenter, game.initials)

    f2 = QFont()
    f2.setPixelSize(13 if large else 11)
    f2.setBold(True)
    f2.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
    painter.setFont(f2)
    painter.setPen(QColor(255, 255, 255, 165))
    pad = 14 if large else 10
    painter.drawText(rect.adjusted(pad, 0, -pad, -pad + 2), Qt.AlignLeft | Qt.AlignBottom, platform.short)


def paint_status_pill(painter: QPainter, top_right: QPoint, state: SyncState) -> None:
    f = QFont()
    f.setPixelSize(11)
    f.setBold(True)
    fm = QFontMetrics(f)
    text = state.label
    w = fm.horizontalAdvance(text) + 26
    h = 22
    rect = QRectF(top_right.x() - w, top_right.y(), w, h)
    path = QPainterPath()
    path.addRoundedRect(rect, h / 2, h / 2)
    painter.fillPath(path, QColor(10, 12, 16, 200))
    color = QColor(state.color)
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QRectF(rect.left() + 9, rect.center().y() - 3.5, 7, 7))
    painter.setPen(color.lighter(115))
    painter.setFont(f)
    painter.drawText(rect.adjusted(20, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, text)


class CoverWidget(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._game: Game | None = None
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_game(self, game: Game | None) -> None:
        self._game = game
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._game:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 12, 12)
        p.setClipPath(path)
        paint_cover(p, self.rect(), self._game, large=True)


class StatusBadge(QLabel):
    def set_state(self, state: SyncState) -> None:
        c = QColor(state.color)
        self.setText(f"●  {state.label}")
        self.setStyleSheet(
            f"QLabel {{ color: {state.color}; background: rgba({c.red()},{c.green()},{c.blue()},40);"
            f" border-radius: 11px; padding: 3px 10px; font-weight: 600; }}"
        )
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl
