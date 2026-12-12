"""Главное окно: боковое меню (набор разделов зависит от роли), автообновление, строка состояния."""
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import theme
from .alerts import AlertsPage
from .common import AppContext
from .dashboard import DashboardPage
from .incidents import IncidentsPage
from .pages import ReportingPage, SlaControlPage, SourcesPage, UsersPage
from .sql_console import SqlConsolePage

ALL = ("head", "admin", "engineer", "observer")
MANAGERS = ("head", "admin")

# (название в меню, класс страницы, роли, у которых раздел доступен)
PAGES = [
    ("Обзор", DashboardPage, ALL),
    ("Инциденты", IncidentsPage, ALL),
    ("Алерты", AlertsPage, ALL),
    ("Контроль SLA", SlaControlPage, ALL),
    ("Отчёты", ReportingPage, MANAGERS),
    ("Источники", SourcesPage, MANAGERS),
    ("Пользователи", UsersPage, MANAGERS),
    ("SQL-консоль", SqlConsolePage, ("head",)),
]

REFRESH_MS = 10_000


class MainWindow(QMainWindow):
    logout = Signal()

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.user = db.user
        self.ctx = AppContext(db, db.user)
        self.setWindowTitle("Система управления инцидентами")
        self.resize(1360, 820)
        self.setMinimumSize(1100, 680)

        # ---- боковое меню
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        brand = QLabel("Инциденты")
        brand.setObjectName("brand")
        sub = QLabel("Zabbix · Prometheus")
        sub.setObjectName("brandSub")
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(190)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 18, 12, 12)
        side_layout.setSpacing(0)
        caption = QLabel("РАЗДЕЛЫ")
        caption.setObjectName("navCaption")
        self.nav.setAccessibleName("Разделы приложения")
        side_layout.addWidget(brand)
        side_layout.addWidget(sub)
        side_layout.addWidget(caption)
        side_layout.addWidget(self.nav, 1)

        # ---- страницы
        self.stack = QStackedWidget()
        self.pages = []
        for name, cls, roles in PAGES:
            if self.user.role not in roles:
                continue
            page = cls(self.ctx)
            page.message.connect(self.show_message)
            self.pages.append(page)
            self.stack.addWidget(page)
            item = QListWidgetItem(name)
            item.setSizeHint(QSize(0, 38))
            self.nav.addItem(item)
        self.alerts_page = next(p for p in self.pages if isinstance(p, AlertsPage))
        self.incidents_page = next(p for p in self.pages if isinstance(p, IncidentsPage))
        self.alerts_page.open_incident.connect(self.show_incident)
        self.sla_page = next(p for p in self.pages if isinstance(p, SlaControlPage))
        self.sla_page.open_incident.connect(self.show_incident)

        # ---- верхняя панель
        self.page_title = QLabel()
        self.page_title.setObjectName("pageTitle")
        badge = QLabel(f"{self.user.full_name} · {theme.ROLE_RU[self.user.role]}")
        badge.setObjectName("userBadge")
        refresh = QPushButton("Обновить")
        refresh.setShortcut(QKeySequence("F5"))
        refresh.setToolTip("Обновить текущий раздел (F5)")
        refresh.clicked.connect(self.refresh_current)
        out = QPushButton("Выйти")
        out.setObjectName("flat")
        out.clicked.connect(self.logout.emit)
        topbar = QFrame()
        topbar.setObjectName("topbar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(18, 10, 18, 10)
        top_layout.addWidget(self.page_title)
        top_layout.addStretch(1)
        for w in (badge, refresh, out):
            top_layout.addWidget(w)

        content = QWidget()
        content.setObjectName("page")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(topbar)
        content_layout.addWidget(self.stack, 1)

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(sidebar)
        root_layout.addWidget(content, 1)
        self.setCentralWidget(root)

        connection = QLabel(f"База данных · {db.host} / {db.dbname}")
        connection.setObjectName("muted")
        connection.setTextFormat(Qt.TextFormat.PlainText)
        connection.setToolTip("Текущие параметры подключения")
        self.statusBar().addPermanentWidget(connection)
        self.statusBar().showMessage("Автообновление каждые 10 секунд")

        self.nav.currentRowChanged.connect(self._page_changed)
        self.nav.setCurrentRow(0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_current)
        self.timer.start(REFRESH_MS)

    def _page_changed(self, row):
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self.page_title.setText(self.pages[row].title)
        self.refresh_current()

    def refresh_current(self):
        row = self.stack.currentIndex()
        if row >= 0:
            self.pages[row].refresh()

    def show_message(self, text):
        self.statusBar().showMessage(f"{datetime.now():%H:%M:%S}  {text}", 8000)

    def show_incident(self, incident_id):
        self.nav.setCurrentRow(self.pages.index(self.incidents_page))
        self.incidents_page.select_incident(incident_id)

    def closeEvent(self, event):
        self.timer.stop()
        self.db.close()
        super().closeEvent(event)
