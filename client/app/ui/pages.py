"""Остальные разделы: контроль сроков SLA, отчёты, справочники источников мониторинга и пользователей."""
import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from .. import theme
from . import dialogs
from .common import BasePage, ComboBox, SqlTable

SEVERITY_ORDER = "CASE severity WHEN 'critical' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3 ELSE 4 END"


def caption(text):
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600; font-size: 11pt;")
    return label


class SimpleTablePage(BasePage):
    """Страница из одной таблицы, наполняемой одним SQL-запросом, и необязательной панели кнопок."""

    SQL = ""
    MAPS = None
    HIDDEN = ()
    KEY = None

    def __init__(self, ctx):
        super().__init__(ctx)
        self.table = SqlTable(self.MAPS, self.HIDDEN, self.KEY)
        self.bar = QHBoxLayout()
        self.bar.addStretch(1)
        export = QPushButton("Экспорт CSV")
        export.clicked.connect(lambda: self.table.export_csv())
        self.bar.addWidget(export)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 12, 16, 12)
        self.layout_.addLayout(self.bar)
        self.layout_.addWidget(self.table, 1)

    def add_button(self, text, slot, primary=False):
        button = QPushButton(text)
        if primary:
            button.setObjectName("primary")
        button.clicked.connect(slot)
        self.bar.insertWidget(self.bar.count() - 2, button)
        return button

    def refresh(self, force=False):
        if force:
            self._busy = False
        self.run(lambda: self.db.query(self.SQL), lambda res: self.table.load(*res))

    def _done(self, _result=None):
        self.refresh(force=True)


# ============================================================================= контроль сроков SLA
class SlaControlPage(BasePage):
    """Нормативы SLA, их выполнение и список инцидентов с нарушенными сроками (кто отвечает, на сколько просрочено)."""

    title = "Контроль сроков SLA"
    open_incident = Signal(int)

    SQL_NORMS = ("SELECT policy_id, name, severity, response_minutes, resolve_minutes, total_incidents, in_sla, "
                 f"breached, compliance_pct FROM v_sla_summary ORDER BY {SEVERITY_ORDER}")
    SQL_BREACHES = ("SELECT incident_id, title, host, severity, status, engineer, created_at, response_deadline, "
                    "resolve_deadline, response_overdue_min, resolve_overdue_min FROM v_sla_breaches "
                    "ORDER BY GREATEST(COALESCE(resolve_overdue_min, 0), COALESCE(response_overdue_min, 0)) DESC "
                    "LIMIT 3000")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.norms = SqlTable({"severity": theme.SEVERITY_RU}, hidden=("policy_id",), key="policy_id")
        self.breaches = SqlTable(theme.INCIDENT_MAPS, key="incident_id")
        self.breaches.row_activated.connect(lambda row: self._open())
        self.breaches.row_selected.connect(lambda row: self.btn_open.setEnabled(row is not None))

        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию, хосту, исполнителю…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply)
        self.chk_open = QCheckBox("Только открытые")
        self.chk_open.setChecked(True)
        self.chk_open.toggled.connect(self._apply)
        self.btn_open = QPushButton("Открыть инцидент")
        self.btn_open.setObjectName("primary")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open)
        export = QPushButton("Экспорт CSV")
        export.clicked.connect(lambda: self.breaches.export_csv())

        bar = QHBoxLayout()
        bar.addWidget(caption("Инциденты с нарушенным сроком реакции или устранения"))
        bar.addStretch(1)
        bar.addWidget(self.search, 1)
        for w in (self.chk_open, self.btn_open, export):
            bar.addWidget(w)

        upper, lower = QWidget(), QWidget()
        upper_layout, lower_layout = QVBoxLayout(upper), QVBoxLayout(lower)
        for box in (upper_layout, lower_layout):
            box.setContentsMargins(0, 0, 0, 0)
        upper_layout.addWidget(caption("Нормативы SLA и их выполнение за последние 30 суток"))
        upper_layout.addWidget(self.norms)
        lower_layout.addLayout(bar)
        lower_layout.addWidget(self.breaches, 1)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(upper)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(splitter)

    def refresh(self, force=False):
        if force:
            self._busy = False
        db = self.db

        def work():
            return db.query(self.SQL_NORMS), db.query(self.SQL_BREACHES)

        def show(res):
            self.norms.load(*res[0])
            self.breaches.load(*res[1])
            self._apply()

        self.run(work, show)

    def _apply(self, *_):
        only_open = self.chk_open.isChecked()
        self.breaches.set_text_filter(self.search.text())
        self.breaches.set_predicate(lambda r: not only_open or r["status"] in theme.OPEN_STATUSES)

    def _open(self):
        row = self.breaches.current_row()
        if row:
            self.open_incident.emit(int(row["incident_id"]))


# ============================================================================= отчёты
class SourceIncidentsPage(BasePage):
    """Отчёт 1: полная информация об инцидентах по выбранному источнику мониторинга."""

    SQL_SOURCES = "SELECT source_id, name, source_type FROM v_sources ORDER BY source_id"
    SQL = ("SELECT incident_id, title, host, severity, status, engineer, created_at FROM v_rep_incidents_by_source "
           "WHERE source_id = %s ORDER BY created_at DESC")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.source = ComboBox()
        self.source.setMinimumWidth(260)
        self.source.currentIndexChanged.connect(self._load)
        self.table = SqlTable(theme.INCIDENT_MAPS, key="incident_id")
        export = QPushButton("Экспорт CSV")
        export.clicked.connect(lambda: self.table.export_csv())
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Источник мониторинга:"))
        bar.addWidget(self.source)
        bar.addStretch(1)
        bar.addWidget(export)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)

    def refresh(self, force=False):
        if force:
            self._busy = False
        self.run(lambda: self.db.query(self.SQL_SOURCES), self._fill_sources)

    def _fill_sources(self, result):
        _cols, rows = result
        keep = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        for source_id, name, source_type in rows:
            self.source.addItem(f"{name} ({theme.SOURCE_TYPE_RU.get(source_type, source_type)})", source_id)
        index = self.source.findData(keep)
        self.source.setCurrentIndex(index if index >= 0 else 0)
        self.source.blockSignals(False)
        self._load()

    def _load(self, *_):
        source_id = self.source.currentData()
        if source_id is None:
            return
        db = self.db
        self.run(lambda: db.query(self.SQL, (source_id,)), lambda res: self.table.load(*res))


class BreachesReportPage(SimpleTablePage):
    """Отчёт 2: список инцидентов с нарушенным сроком устранения — просрочка и ответственный исполнитель."""

    SQL = SlaControlPage.SQL_BREACHES
    MAPS = theme.INCIDENT_MAPS
    KEY = "incident_id"


class EngineersPage(SimpleTablePage):
    """Отчёт 3: загруженность исполнителей по числу активных инцидентов."""

    SQL = ("SELECT user_id, full_name, is_active, open_incidents, resolved_30d, avg_resolve_min, sla_breached "
           "FROM v_engineer_load ORDER BY open_incidents DESC, full_name")
    KEY = "user_id"
    HIDDEN = ("user_id",)


class UnassignedPage(SimpleTablePage):
    """Отчёт 4: открытые неназначенные инциденты — критичность и время с момента регистрации."""

    SQL = ("SELECT incident_id, title, host, severity, status, created_at, waiting_min, response_deadline "
           f"FROM v_rep_unassigned ORDER BY {SEVERITY_ORDER}, created_at")
    MAPS = theme.INCIDENT_MAPS
    KEY = "incident_id"


class ReportsPage(BasePage):
    """Сводные отчёты за период (сохраняются в базе); формируют администратор и руководитель."""

    title = "Сводные отчёты"
    SQL = ("SELECT report_id, title, report_type, period_start, period_end, generated_by, generated_at, "
           "total_incidents, resolved_incidents, breached_incidents, avg_resolve_min, details "
           "FROM v_reports ORDER BY period_start DESC, report_id DESC")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.table = SqlTable(theme.REPORT_MAPS, hidden=("details",), key="report_id")
        self.table.row_selected.connect(self._show_details)
        self.text = QTextBrowser()

        bar = QHBoxLayout()
        bar.addStretch(1)
        if self.user.role in ("head", "admin"):
            button = QPushButton("Сформировать отчёт…")
            button.setObjectName("primary")
            button.clicked.connect(self._generate)
            bar.addWidget(button)
        export = QPushButton("Экспорт CSV")
        export.clicked.connect(lambda: self.table.export_csv())
        bar.addWidget(export)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.text)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)

    def refresh(self, force=False):
        if force:
            self._busy = False
        self.run(lambda: self.db.query(self.SQL), self._loaded)

    def _loaded(self, res):
        self.table.load(*res)
        if self.table.current_row() is None and self.table.proxy.rowCount():
            self.table.view.selectRow(0)

    def _show_details(self, row):
        if not row:
            self.text.clear()
            return
        fmt = lambda col, v: theme.fmt_value(col, v, {})                                  # noqa: E731
        d = row.get("details") or {}
        sev = "; ".join(f"{theme.SEVERITY_RU.get(k, k)} — {v}" for k, v in (d.get("by_severity") or {}).items()) or "—"
        hosts = "; ".join(f"{h['host']} — {h['incidents']}" for h in (d.get("top_hosts") or [])) or "—"
        avg = row["avg_resolve_min"]
        self.text.setHtml(
            f"<h3 style='margin:0'>{html.escape(row['title'])}</h3>"
            f"<p>Период: {fmt('x', row['period_start'])} — {fmt('x', row['period_end'])}<br>"
            f"Сформировал: {html.escape(row['generated_by'])}, {fmt('x', row['generated_at'])}</p>"
            f"<p>Инцидентов: <b>{row['total_incidents']}</b>, устранено: <b>{row['resolved_incidents']}</b>, "
            f"нарушений SLA: <b>{row['breached_incidents']}</b>, "
            f"среднее время устранения: <b>{'—' if avg is None else f'{float(avg):.1f} мин'}</b><br>"
            f"Алертов от систем мониторинга: <b>{d.get('alerts_total', 0)}</b></p>"
            f"<p>По критичности: {sev}<br>Чаще всего проблемные хосты: {html.escape(hosts)}</p>")

    def _generate(self):
        values = dialogs.new_report(self)
        if not values:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_generate_report(%s, %s, %s, %s, %s)",
                                         (uid, values["type"], values["start"], values["end"], values["title"] or None)),
                    lambda _: self.refresh(force=True), "Отчёт сформирован")


class SlaNormsPage(SimpleTablePage):
    """Нормативы SLA: все версии регламента; новую версию утверждает руководитель ИТ-отдела."""

    title = "Нормативы SLA"
    SQL = ("SELECT policy_id, name, severity, response_minutes, resolve_minutes, approved_by, approved_at, is_active "
           "FROM v_sla_policies_all ORDER BY approved_at DESC")
    MAPS = {"severity": theme.SEVERITY_RU}
    HIDDEN = ("policy_id",)
    KEY = "policy_id"

    def __init__(self, ctx):
        super().__init__(ctx)
        if self.user.role == "head":
            self.add_button("Утвердить новую версию…", self._approve, primary=True)

    def _approve(self):
        row = self.table.current_row()
        values = dialogs.new_sla(self, row["severity"] if row else "medium")
        if not values:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_approve_sla(%s, %s, %s, %s, %s, %s)",
                                         (uid, values["severity"], values["response"], values["resolve"],
                                          values["name"] or None, values["description"] or None)),
                    self._done, "Новая версия SLA утверждена")


class ReportingPage(BasePage):
    """Отчёты: инциденты по источнику, нарушения SLA, загруженность исполнителей, неназначенные инциденты,
    сводные отчёты за период и нормативы SLA (новые нормативы утверждает руководитель)."""

    title = "Отчёты"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.parts = [
            ("Инциденты по источнику", SourceIncidentsPage(ctx)),
            ("Нарушения SLA", BreachesReportPage(ctx)),
            ("Загруженность исполнителей", EngineersPage(ctx)),
            ("Неназначенные инциденты", UnassignedPage(ctx)),
            ("Сводные отчёты", ReportsPage(ctx)),
            ("Нормативы SLA", SlaNormsPage(ctx)),
        ]
        self.tabs = QTabWidget()
        for name, part in self.parts:
            part.message.connect(self.message)
            self.tabs.addTab(part, name)
        self.tabs.currentChanged.connect(lambda _index: self.refresh())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(self.tabs)

    def refresh(self, force=False):
        part = self.tabs.currentWidget()
        if part is not None:
            part.refresh()


# ============================================================================= справочники
class SourcesPage(SimpleTablePage):
    title = "Источники мониторинга"
    SQL = ("SELECT source_id, name, source_type, base_url, poll_interval_sec, is_enabled, last_poll_at, "
           "last_poll_status, alerts_total, alerts_firing, last_alert_at FROM v_sources ORDER BY source_id")
    MAPS = theme.SOURCE_MAPS
    KEY = "source_id"
    HIDDEN = ("source_id",)

    def __init__(self, ctx):
        super().__init__(ctx)
        if self.user.role in ("head", "admin"):
            self.btn = self.add_button("Включить / отключить опрос", self._toggle, primary=True)

    def _toggle(self):
        row = self.table.current_row()
        if not row:
            return
        uid, sid, enable = self.user.user_id, row["source_id"], not row["is_enabled"]
        self.action(lambda: self.db.call("SELECT sp_set_source_enabled(%s, %s, %s)", (uid, sid, enable)),
                    self._done, "Источник " + ("включён" if enable else "отключён"))


class UsersPage(SimpleTablePage):
    title = "Пользователи"
    SQL = ("SELECT user_id, login, full_name, email, role, is_active, created_at FROM v_users_public "
           "ORDER BY CASE role WHEN 'head' THEN 1 WHEN 'admin' THEN 2 WHEN 'engineer' THEN 3 ELSE 4 END, full_name")
    MAPS = theme.USER_MAPS
    KEY = "user_id"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.add_button("＋ Новый пользователь…", self._create, primary=True)
        self.add_button("Заблокировать / разблокировать", self._toggle)

    def _create(self):
        # администратор заводит инженеров и наблюдателей; руководителей и администраторов — только руководитель
        roles = ("engineer", "observer") if self.user.role == "admin" else ("engineer", "admin", "observer", "head")
        v = dialogs.new_user(self, roles)
        if not v:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_create_user(%s, %s, %s, %s, %s, %s)",
                                         (uid, v["login"], v["password"], v["full_name"], v["email"], v["role"])),
                    self._done, "Пользователь создан")

    def _toggle(self):
        row = self.table.current_row()
        if not row:
            return
        uid, target, active = self.user.user_id, row["user_id"], not row["is_active"]
        if not active and QMessageBox.question(self, "Блокировка", f"Заблокировать «{row['full_name']}»?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.action(lambda: self.db.call("SELECT sp_set_user_active(%s, %s, %s)", (uid, target, active)),
                    self._done, "Пользователь " + ("разблокирован" if active else "заблокирован"))
