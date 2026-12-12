"""Общие компоненты интерфейса: таблица на основе SQL-результата, карточки показателей, базовая страница."""
import csv
from dataclasses import dataclass
from decimal import Decimal

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QPoint, QPointF, QSortFilterProxyModel, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QHeaderView, QLabel, QListView,
                               QMenu, QMessageBox, QTableView, QVBoxLayout, QWidget)

from .. import theme
from ..async_utils import run_async
from ..db import Database, User


@dataclass
class AppContext:
    db: Database
    user: User


# ----------------------------------------------------------------------------- списки выбора
class ComboBox(QComboBox):
    """Список выбора с собственным оформлением выпадающего окна и видимой стрелкой.

    Общий стиль приложения задаёт QComboBox фон и рамку, из-за чего выпадающий список
    переходит на отрисовку через QStyleSheetStyle: выбранная строка рисуется тем же
    белым, что и фон, и пункт «пропадает» при выборе. Поэтому список создаётся явно —
    QListView с собственным стилем, — а стрелка рисуется вручную (при стилизации
    QComboBox штатная стрелка Fusion исчезает).
    """

    POPUP_STYLE = """
    QListView { background: transparent; border: none; padding: 5px; outline: 0; }
    QListView::item { min-height: 30px; padding: 0 7px; border: none; border-radius: 7px;
                      color: #18263a; }
    QListView::item:hover { background: #eef5fd; color: #15243a; }
    QListView::item:selected { background: #dceafa; color: #12325c; }
    QListView::item:selected:hover { background: #d3e5fa; }
    QScrollBar:vertical { background: transparent; width: 10px; margin: 6px 2px 6px 0; }
    QScrollBar::handle:vertical { background: #c9d6e6; border-radius: 4px; min-height: 24px; }
    QScrollBar::handle:vertical:hover { background: #aebfd6; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        view = QListView(self)
        view.setObjectName("comboPopupView")
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setStyleSheet(self.POPUP_STYLE)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setUniformItemSizes(True)
        view.setMouseTracking(True)
        view.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.verticalScrollBar().valueChanged.connect(lambda _value: self._hide_scrollers())
        view.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._hide_scrollers())
        self._scroller_timer = QTimer(self)
        self._scroller_timer.setInterval(60)
        self._scroller_timer.timeout.connect(self._hide_scrollers)
        self.setView(view)

    # ---- выпадающее окно -----------------------------------------------------
    def showPopup(self):
        super().showPopup()
        self._tune_popup()
        self._scroller_timer.start()

    def hidePopup(self):
        self._scroller_timer.stop()
        super().hidePopup()

    def _tune_popup(self):
        """Привести окно-контейнер списка к виду одной карточки.

        QComboBox показывает список в отдельном окне QComboBoxPrivateContainer,
        у которого своя рамка и фон родителя: получалась прямоугольная плашка,
        внутри которой скруглённый список — двойная рамка по краям. Контейнер
        делаем белым без рамки и отступов, а карточку рисует один QListView.
        Высоту задаём по числу строк: иначе Qt оставляет полосу под свой
        «скроллер» и последний пункт обрезается.
        """
        popup = self.view().window()
        view = self.view()
        if popup is None or popup is self or view is None:
            return

        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        popup.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        if isinstance(popup, QFrame):
            popup.setFrameShape(QFrame.Shape.NoFrame)
            popup.setLineWidth(0)
        popup.setStyleSheet("QComboBoxPrivateContainer { background: #ffffff; border: 1px solid #c9d6e6; }")

        layout = popup.layout()
        if layout is not None:
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            for index in range(layout.count()):          # служебные «скроллеры» Qt
                item = layout.itemAt(index).widget()
                if item is not None and item is not view:
                    item.hide()
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        rows = view.model().rowCount() if view.model() is not None else 0
        row_height = max(view.sizeHintForRow(0), 1) if rows else 0
        if layout is not None:
            layout.activate()
        inset = max(view.geometry().top(), 1)            # рамка + отступ контейнера
        content = rows * row_height + 10 + 2 + 2 * (inset - 1)
        width = max(popup.width(), self.width())

        screen = self.screen().availableGeometry() if self.screen() is not None else None
        bottom_left = self.mapToGlobal(QPoint(0, self.height()))
        top_left = self.mapToGlobal(QPoint(0, 0))
        if screen is not None:
            below = max(120, screen.bottom() - bottom_left.y() - 6)
            above = max(120, top_left.y() - screen.top() - 6)
            if content <= below or below >= above:
                height, top = min(content, below), bottom_left.y() + 2
            else:
                height, top = min(content, above), top_left.y() - min(content, above) - 2
        else:
            height, top = content, bottom_left.y() + 2
        left = bottom_left.x()
        if screen is not None and left + width > screen.right() - 6:
            left = max(screen.left() + 6, screen.right() - width - 6)

        popup.setFixedSize(width, height)
        popup.move(left, top)
        layout = popup.layout()
        if layout is not None:
            layout.activate()
        self._hide_scrollers()
        QTimer.singleShot(0, self._hide_scrollers)
        popup.update()

    def _hide_scrollers(self):
        """Спрятать служебные стрелки-скроллеры QComboBox: прокрутку даёт сам список."""
        view = self.view()
        popup = view.window() if view is not None else None
        if popup is None or popup is self:
            return
        layout = popup.layout()
        if layout is None:
            return
        for index in range(layout.count()):
            item = layout.itemAt(index).widget()
            if item is not None and item is not view and item.isVisible():
                item.hide()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#4b6079" if self.isEnabled() else "#a9b6c7"), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        centre_x, centre_y = self.width() - 15.0, self.height() / 2.0
        half_width, half_height = 4.0, 2.2
        painter.drawPolyline(QPolygonF([QPointF(centre_x - half_width, centre_y - half_height),
                                        QPointF(centre_x, centre_y + half_height),
                                        QPointF(centre_x + half_width, centre_y - half_height)]))
        painter.end()


# ----------------------------------------------------------------------------- модель
class RowsModel(QAbstractTableModel):
    """Результат SQL-запроса (столбцы + строки) с переводом значений и подсветкой."""

    def __init__(self, maps=None, hidden=(), parent=None):
        super().__init__(parent)
        self.maps = maps or {}
        self.hidden = set(hidden)
        self.columns, self.rows, self.visible, self.blobs = [], [], [], []

    def set_data(self, columns, rows):
        self.beginResetModel()
        self.columns = list(columns)
        self.rows = [tuple(r) for r in rows]
        self.visible = [i for i, c in enumerate(self.columns) if c not in self.hidden]
        self.blobs = [" ".join(self._text(r, i) for i in self.visible).lower() for r in range(len(self.rows))]
        self.endResetModel()

    def _text(self, row, src_col):
        return theme.fmt_value(self.columns[src_col], self.rows[row][src_col], self.maps)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            name = self.columns[self.visible[section]]
            return theme.HEADERS.get(name, name)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        src = self.visible[index.column()]
        col, value = self.columns[src], self.rows[index.row()][src]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(index.row(), src)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._text(index.row(), src) or None
        if role in (Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole):
            bg, fg = theme.cell_colors(col, value)
            colour = bg if role == Qt.ItemDataRole.BackgroundRole else fg
            return QBrush(QColor(colour)) if colour else None
        if role == Qt.ItemDataRole.TextAlignmentRole and isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
            return Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        return None

    # доступ к «сырым» значениям
    def sort_value(self, row, view_col):
        src = self.visible[view_col]
        return theme.sort_key(self.columns[src], self.rows[row][src])

    def row_dict(self, row):
        return dict(zip(self.columns, self.rows[row]))


class FilterProxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.text = ""
        self.predicate = None

    def filterAcceptsRow(self, source_row, parent):
        model = self.sourceModel()
        if self.text and self.text not in model.blobs[source_row]:
            return False
        if self.predicate is not None and not self.predicate(model.row_dict(source_row)):
            return False
        return True

    def lessThan(self, left, right):
        model = self.sourceModel()
        a, b = model.sort_value(left.row(), left.column()), model.sort_value(right.row(), right.column())
        if a is None:
            return b is not None
        if b is None:
            return False
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


# ----------------------------------------------------------------------------- таблица
class SqlTable(QWidget):
    """Таблица на основе результата SQL-запроса + строка «Показано N из M»."""

    row_selected = Signal(object)        # dict строки или None
    row_activated = Signal(object)

    def __init__(self, maps=None, hidden=(), key=None, parent=None):
        super().__init__(parent)
        self.key = key
        self._cols_sig = None
        self.model = RowsModel(maps, hidden, self)
        self.proxy = FilterProxy()
        self.proxy.setSourceModel(self.model)

        self.view = QTableView()
        self.view.setObjectName("dataTable")       # оформление таблицы в theme.STYLE привязано к этому имени
        self.view.horizontalHeader().setObjectName("dataTableHeader")
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setWordWrap(False)
        self.view.setShowGrid(False)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(30)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        self.view.selectionModel().currentRowChanged.connect(lambda cur, _prev: self._emit_selected(cur))
        self.view.doubleClicked.connect(lambda idx: self.row_activated.emit(self._row_at(idx)))

        self.count = QLabel()
        self.count.setObjectName("muted")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.count)

    # ---- данные ---------------------------------------------------------------
    def load(self, columns, rows):
        keep = self.current_key()
        self.model.set_data(columns, rows)
        sig = tuple(columns)
        if sig != self._cols_sig:
            self._cols_sig = sig
            self.view.resizeColumnsToContents()
            header = self.view.horizontalHeader()
            for i in range(self.model.columnCount()):
                header.resizeSection(i, min(max(header.sectionSize(i) + 14, 60), 420))
        if keep is not None:
            self.select_where(self.key, keep)
        self._update_count()

    def set_text_filter(self, text):
        self.proxy.text = text.strip().lower()
        self.proxy.invalidateFilter()
        self._update_count()

    def set_predicate(self, fn):
        self.proxy.predicate = fn
        self.proxy.invalidateFilter()
        self._update_count()

    def _update_count(self):
        visible, total = self.proxy.rowCount(), self.model.rowCount()
        if not total:
            text = "Нет записей"
        elif not visible:
            text = "По текущим фильтрам ничего не найдено"
        else:
            text = f"Показано записей: {visible} из {total}"
        self.count.setText(text)

    # ---- выбор ----------------------------------------------------------------
    def _row_at(self, proxy_index):
        if not proxy_index.isValid():
            return None
        return self.model.row_dict(self.proxy.mapToSource(proxy_index).row())

    def current_row(self):
        return self._row_at(self.view.currentIndex())

    def current_key(self):
        row = self.current_row()
        return row.get(self.key) if row and self.key else None

    def _emit_selected(self, proxy_index):
        self.row_selected.emit(self._row_at(proxy_index))

    def select_where(self, column, value):
        if column not in self.model.columns:
            return False
        src = self.model.columns.index(column)
        for r, row in enumerate(self.model.rows):
            if row[src] == value:
                idx = self.proxy.mapFromSource(self.model.index(r, 0))
                if idx.isValid():
                    self.view.setCurrentIndex(idx)
                    self.view.scrollTo(idx)
                    return True
        return False

    # ---- контекстное меню и экспорт ----------------------------------------------
    def _menu(self, pos):
        menu = QMenu(self)
        copy = menu.addAction("Копировать строку")
        export = menu.addAction("Экспорт таблицы в CSV…")
        chosen = menu.exec(self.view.viewport().mapToGlobal(pos))
        if chosen == copy:
            idx = self.view.indexAt(pos)
            if idx.isValid():
                cells = [self.proxy.index(idx.row(), c).data() for c in range(self.proxy.columnCount())]
                QGuiApplication.clipboard().setText("\t".join(str(c) for c in cells))
        elif chosen == export:
            self.export_csv()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт в CSV", "export.csv", "CSV (*.csv)")
        if not path:
            return
        cols = self.proxy.columnCount()
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerow([self.proxy.headerData(c, Qt.Orientation.Horizontal) for c in range(cols)])
            for r in range(self.proxy.rowCount()):
                writer.writerow([self.proxy.index(r, c).data() for c in range(cols)])


# ----------------------------------------------------------------------------- карточки
class KpiCard(QFrame):
    def __init__(self, title, accent="#2f6df6"):
        super().__init__()
        self.setObjectName("kpi")
        self.value = QLabel("—")
        self.value.setObjectName("kpiValue")
        self.title = QLabel(title)
        self.title.setObjectName("kpiTitle")
        self.title.setWordWrap(True)
        self.setMinimumWidth(98)
        self.accent = accent
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(2)
        layout.addWidget(self.value)
        layout.addWidget(self.title)
        self.value.setStyleSheet(f"color: {accent};")

    def set_value(self, value, alert=False):
        self.value.setText("—" if value is None else str(value))
        self.value.setStyleSheet(f"color: {'#b42318' if alert else self.accent};")


# ----------------------------------------------------------------------------- страница
class BasePage(QWidget):
    """Базовый класс страницы: доступ к БД, фоновые запросы, сообщения в строку состояния."""

    title = ""
    message = Signal(str)

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        self.db = ctx.db
        self.user = ctx.user
        self._busy = False

    def refresh(self):
        pass

    def run(self, work, done):
        """Фоновый запрос для обновления данных; ошибки уходят в строку состояния."""
        if self._busy:
            return
        self._busy = True

        def ok(result):
            self._busy = False
            done(result)

        def fail(text):
            self._busy = False
            self.message.emit("Ошибка запроса: " + text)

        run_async(work, ok, fail)

    def action(self, work, done=None, success=None):
        """Операция, изменяющая данные: при отказе СУБД показывает причину в окне."""
        def ok(result):
            if success:
                self.message.emit(success)
            if done:
                done(result)

        def fail(text):
            QMessageBox.warning(self, "Операция отклонена", text)

        run_async(work, ok, fail)

    def info(self, text):
        self.message.emit(text)
