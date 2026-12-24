"""Game grid: model, filter/sort proxy and card delegate."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, QSize, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from ..models import PLATFORMS, Game, fmt_ago, matches_filter
from . import theme
from .widgets import paint_cover, paint_status_pill

GAME_ROLE = Qt.UserRole + 1

CARD_W, CARD_H = 184, 300
COVER_H = 214


class LibraryModel(QAbstractListModel):
    def __init__(self, games: list[Game], parent=None):
        super().__init__(parent)
        self._games = list(games)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._games)

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        game = self._games[index.row()]
        if role == Qt.DisplayRole:
            return game.title
        if role == GAME_ROLE:
            return game
        if role == Qt.ToolTipRole:
            return f"{game.title}\n{PLATFORMS[game.platform].name} · {game.sync_state.label}"
        return None

    def games(self) -> list[Game]:
        return list(self._games)

    def set_games(self, games: list[Game]) -> None:
        self.beginResetModel()
        self._games = list(games)
        self.endResetModel()

    def add_game(self, game: Game) -> None:
        row = len(self._games)
        self.beginInsertRows(QModelIndex(), row, row)
        self._games.append(game)
        self.endInsertRows()

    def remove_game(self, game: Game) -> None:
        for row, g in enumerate(self._games):
            if g is game:
                self.beginRemoveRows(QModelIndex(), row, row)
                del self._games[row]
                self.endRemoveRows()
                return

    def game_changed(self, game: Game) -> None:
        for row, g in enumerate(self._games):
            if g is game:
                idx = self.index(row)
                self.dataChanged.emit(idx, idx)
                return


class LibraryProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._filter = "all"
        self._search = ""
        self._sort = "title"
        self.setDynamicSortFilter(True)

    def set_filter(self, key: str) -> None:
        self._filter = key
        self.invalidateFilter()

    def set_search(self, text: str) -> None:
        self._search = text.strip().casefold()
        self.invalidateFilter()

    def set_sort(self, key: str) -> None:
        self._sort = key
        self.invalidate()
        self.sort(0)

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        game: Game = self.sourceModel().index(row, 0, parent).data(GAME_ROLE)
        if self._search and self._search not in game.title.casefold():
            return False
        return matches_filter(game, self._filter)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        a: Game = left.data(GAME_ROLE)
        b: Game = right.data(GAME_ROLE)
        if self._sort == "last_played":
            return (a.last_played or datetime.min) > (b.last_played or datetime.min)
        if self._sort == "platform":
            return (PLATFORMS[a.platform].name, a.title.casefold()) < (PLATFORMS[b.platform].name, b.title.casefold())
        return a.title.casefold() < b.title.casefold()


class CardDelegate(QStyledItemDelegate):
    def sizeHint(self, _option, _index) -> QSize:
        return QSize(CARD_W, CARD_H)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        game: Game = index.data(GAME_ROLE)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)

        rect = option.rect.adjusted(6, 6, -6, -6)
        card = QPainterPath()
        card.addRoundedRect(QRectF(rect), 12, 12)
        painter.fillPath(card, QColor(theme.CARD_HOVER if hovered or selected else theme.CARD))

        cover = QRect(rect.left(), rect.top(), rect.width(), COVER_H)
        painter.save()
        painter.setClipPath(card)
        paint_cover(painter, cover, game)
        painter.restore()
        paint_status_pill(painter, QPoint(cover.right() - 8, cover.top() + 8), game.sync_state)

        text_left = rect.left() + 12
        text_w = rect.width() - 24
        title_font = QFont(option.font)
        title_font.setPixelSize(13)
        title_font.setBold(True)
        fm = QFontMetrics(title_font)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.TEXT))
        title = fm.elidedText(game.title, Qt.ElideRight, text_w)
        painter.drawText(QRect(text_left, cover.bottom() + 12, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, title)

        sub_font = QFont(option.font)
        sub_font.setPixelSize(12)
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.MUTED))
        sub = f"{PLATFORMS[game.platform].short}  ·  {fmt_ago(game.last_played)}"
        painter.drawText(QRect(text_left, cover.bottom() + 32, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, sub)

        if selected:
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 11, 11)
        painter.restore()


class LibraryView(QListView):
    game_activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setGridSize(QSize(CARD_W + 4, CARD_H + 4))
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setMouseTracking(True)
        self.setItemDelegate(CardDelegate(self))
        self.doubleClicked.connect(lambda idx: self.game_activated.emit(idx.data(GAME_ROLE)))
