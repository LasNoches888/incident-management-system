"""Инциденты: список, фильтры, карточка (история, алерты, назначения) и действия по роли."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from .. import theme
from ..async_utils import run_async
from . import dialogs
from .common import BasePage, ComboBox, SqlTable

SQL_LIST = ("SELECT incident_id, title, host, severity, status, engineer, created_at, resolve_deadline, "
            "sla_state, alerts_count, engineer_id FROM v_incident_board ORDER BY created_at DESC LIMIT 3000")
SQL_BOARD_ONE = "SELECT * FROM v_incident_board WHERE incident_id = %s"
SQL_HISTORY = ("SELECT event_time, event_type, author, old_status, new_status, details FROM v_incident_history "
               "WHERE incident_id = %s ORDER BY event_time, history_id")
SQL_ALERTS = ("SELECT alert_id, fired_at, source_name, alert_name, severity, status, resolved_at, message "
              "FROM v_alerts_feed WHERE incident_id = %s ORDER BY fired_at")
SQL_ASSIGN = ("SELECT engineer, assigned_by, assigned_at, released_at, is_current, comment FROM v_assignments "
              "WHERE incident_id = %s ORDER BY assigned_at")
SQL_ENGINEERS = ("SELECT user_id, full_name, open_incidents FROM v_engineer_load WHERE is_active "
                 "ORDER BY open_incidents, full_name")


class IncidentsPage(BasePage):
    title = "Инциденты"

    def __init__(self, ctx):
        super().__init__(ctx)
        role = self.user.role
        self._pending_select = None
        self._detail_id = None
        self._loading = False

        # ---- фильтры
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию, хосту, исполнителю…")
        self.search.setClearButtonEnabled(True)
        self.cb_status = ComboBox()
        self.cb_status.addItem("Все статусы", None)
        self.cb_status.addItem("Открытые", "open")
        for key, label in theme.INCIDENT_STATUS_RU.items():
            self.cb_status.addItem(label, key)
        self.cb_sev = ComboBox()
        self.cb_sev.addItem("Любая критичность", None)
        for key in ("critical", "high", "medium", "low"):
            self.cb_sev.addItem(theme.SEVERITY_RU[key], key)
        self.chk_breach = QCheckBox("Нарушен SLA")
        self.chk_unassigned = QCheckBox("Не назначены")
        self.chk_mine = QCheckBox("Только мои")
        self.chk_mine.setVisible(role == "engineer")
        self.chk_mine.setChecked(role == "engineer")
        for w in (self.search,):
            w.textChanged.connect(self._apply_filters)
        for w in (self.cb_status, self.cb_sev):
            w.currentIndexChanged.connect(self._apply_filters)
        for w in (self.chk_breach, self.chk_unassigned, self.chk_mine):
            w.toggled.connect(self._apply_filters)

        # ---- кнопки действий (набор зависит от роли)
        self.btn_register = QPushButton("＋ Зарегистрировать")
        self.btn_register.setObjectName("primary")
        self.btn_assign = QPushButton("Назначить исполнителя…")
        self.btn_take = QPushButton("Взять в работу")
        self.btn_resolve = QPushButton("Устранён…")
        self.btn_reopen = QPushButton("Вернуть в работу")
        self.btn_close = QPushButton("Закрыть")
        self.btn_comment = QPushButton("Комментарий…")
        self.btn_export = QPushButton("Экспорт CSV")
        self.btn_register.clicked.connect(self._register)
        self.btn_assign.clicked.connect(self._assign)
        self.btn_take.clicked.connect(lambda: self._change("in_progress"))
        self.btn_resolve.clicked.connect(self._resolve)
        self.btn_reopen.clicked.connect(lambda: self._change("in_progress", "Возвращён в работу"))
        self.btn_close.clicked.connect(self._close_incident)
        self.btn_comment.clicked.connect(self._comment)
        self.btn_export.clicked.connect(lambda: self.table.export_csv())
        manager = role in ("admin", "head")
        writer = role in ("admin", "head", "engineer")
        self.btn_register.setVisible(manager)
        self.btn_assign.setVisible(manager)
        self.btn_close.setVisible(manager)
        for b in (self.btn_take, self.btn_resolve, self.btn_reopen, self.btn_comment):
            b.setVisible(writer)

        filters = QHBoxLayout()
        for w in (self.search, self.cb_status, self.cb_sev, self.chk_breach, self.chk_unassigned, self.chk_mine):
            filters.addWidget(w, 1 if w is self.search else 0)
        actions = QHBoxLayout()
        for b in (self.btn_register, self.btn_assign, self.btn_take, self.btn_resolve, self.btn_reopen,
                  self.btn_close, self.btn_comment):
            actions.addWidget(b)
        actions.addStretch(1)
        actions.addWidget(self.btn_export)

        # ---- таблица и карточка
        self.table = SqlTable(theme.INCIDENT_MAPS, hidden=("engineer_id",), key="incident_id")
        self.table.row_selected.connect(self._selected)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addLayout(filters)
        top_layout.addLayout(actions)
        top_layout.addWidget(self.table, 1)

        self.summary = QTextBrowser()
        self.history = SqlTable(theme.HISTORY_MAPS)
        self.alerts = SqlTable(theme.ALERT_MAPS)
        self.assignments = SqlTable()
        self.tabs = QTabWidget()
        self.tabs.addTab(self.summary, "Сведения")
        self.tabs.addTab(self.history, "История")
        self.tabs.addTab(self.alerts, "Алерты источников")
        self.tabs.addTab(self.assignments, "Назначения")

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(splitter)
        self._update_buttons(None)

    # ---- данные --------------------------------------------------------------
    def refresh(self, force=False):
        if force:
            self._busy = False
        self.run(lambda: self.db.query(SQL_LIST), self._loaded)

    def _loaded(self, result):
        self._loading = True                    # повторный выбор строки после обновления не должен очищать карточку
        try:
            self.table.load(*result)
            self._apply_filters()
        finally:
            self._loading = False
        if self._pending_select is not None:
            self.table.select_where("incident_id", self._pending_select)
            self._pending_select = None

    def select_incident(self, incident_id):
        """Перейти к инциденту (например, из списка алертов)."""
        self.search.clear()
        self.cb_status.setCurrentIndex(0)
        self.cb_sev.setCurrentIndex(0)
        self.chk_breach.setChecked(False)
        self.chk_unassigned.setChecked(False)
        self.chk_mine.setChecked(False)
        self._pending_select = incident_id
        self.refresh(force=True)

    def _apply_filters(self, *_):
        status, sev = self.cb_status.currentData(), self.cb_sev.currentData()
        breach, mine, uid = self.chk_breach.isChecked(), self.chk_mine.isChecked(), self.user.user_id
        unassigned = self.chk_unassigned.isChecked()

        def predicate(row):
            if status == "open" and row["status"] not in theme.OPEN_STATUSES:
                return False
            if status not in (None, "open") and row["status"] != status:
                return False
            if sev and row["severity"] != sev:
                return False
            if breach and row["sla_state"] != "breached":
                return False
            if unassigned and not (row["status"] == "new" and row["engineer_id"] is None):
                return False
            if mine and row["engineer_id"] != uid:
                return False
            return True

        self.table.set_text_filter(self.search.text())
        self.table.set_predicate(predicate)

    # ---- карточка --------------------------------------------------------------
    def _selected(self, row):
        if row is None and self._loading:
            return
        self._update_buttons(row)
        self._detail_id = row["incident_id"] if row else None
        if row:
            self._load_detail(row["incident_id"])
        else:
            self.summary.clear()
            for t in (self.history, self.alerts, self.assignments):
                t.load([], [])

    def _load_detail(self, incident_id):
        db = self.db

        def work():
            return {"id": incident_id, "board": db.query(SQL_BOARD_ONE, (incident_id,)),
                    "history": db.query(SQL_HISTORY, (incident_id,)), "alerts": db.query(SQL_ALERTS, (incident_id,)),
                    "assign": db.query(SQL_ASSIGN, (incident_id,))}

        run_async(work, self._show_detail, lambda text: self.info("Ошибка запроса: " + text))

    def _show_detail(self, data):
        if data["id"] != self._detail_id:
            return                                     # пользователь уже выбрал другой инцидент
        cols, rows = data["board"]
        if rows:
            self.summary.setHtml(self._summary_html(dict(zip(cols, rows[0]))))
        self.history.load(*data["history"])
        self.alerts.load(*data["alerts"])
        self.assignments.load(*data["assign"])

    @staticmethod
    def _summary_html(r):
        def f(col, value):
            return html.escape(theme.fmt_value(col, value, theme.INCIDENT_MAPS)) or "—"

        def row(label, value):
            return f"<tr><td style='color:#6b7280;padding:2px 14px 2px 0'>{label}</td><td>{value}</td></tr>"

        sev_bg, sev_fg = theme.SEVERITY_COLORS.get(r["severity"], ("#eee", "#333"))
        sla_bg, sla_fg = theme.SLA_COLORS.get(r["sla_state"], ("#eee", "#333"))
        parts = [
            f"<h3 style='margin:0 0 6px 0'>#{r['incident_id']} · {html.escape(r['title'])}</h3>",
            "<table>",
            row("Хост", f(" ", r["host"])),
            row("Критичность", f"<span style='background:{sev_bg};color:{sev_fg}'>&nbsp;{f('severity', r['severity'])}&nbsp;</span>"),
            row("Статус", f("status", r["status"])),
            row("Исполнитель", f("engineer", r["engineer"])),
            row("SLA", f"<span style='background:{sla_bg};color:{sla_fg}'>&nbsp;{f('sla_state', r['sla_state'])}&nbsp;</span> "
                       f"· политика «{html.escape(r['policy_name'])}»"),
            row("Создан", f("x", r["created_at"])),
            row("Срок реакции", f("x", r["response_deadline"]) + ("  <b style='color:#b42318'>нарушен</b>" if r["response_breached"] else "")),
            row("Срок устранения", f("x", r["resolve_deadline"]) + ("  <b style='color:#b42318'>нарушен</b>" if r["resolve_breached"] else "")),
            row("Взят в работу", f("x", r["first_response_at"])),
            row("Устранён", f("x", r["resolved_at"])),
            row("Алертов источников", f("x", r["alerts_count"])),
            "</table>",
        ]
        if r.get("description"):
            parts.append(f"<p><b>Описание.</b> {html.escape(r['description'])}</p>")
        if r.get("resolution"):
            parts.append(f"<p><b>Решение.</b> {html.escape(r['resolution'])}</p>")
        return "".join(parts)

    # ---- кнопки ------------------------------------------------------------------
    def _update_buttons(self, row):
        st = row["status"] if row else None
        self.btn_assign.setEnabled(st in theme.OPEN_STATUSES)
        self.btn_take.setEnabled(st == "assigned")
        self.btn_resolve.setEnabled(st == "in_progress")
        self.btn_reopen.setEnabled(st == "resolved")
        self.btn_close.setEnabled(st in ("new", "assigned", "in_progress", "resolved"))
        self.btn_comment.setEnabled(row is not None)

    def _current_id(self):
        row = self.table.current_row()
        return row["incident_id"] if row else None

    def _after_action(self, _result=None):
        self.refresh(force=True)

    def _register(self):
        values = dialogs.register_incident(self)
        if not values:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_register_incident(%s, %s, %s, %s, %s)",
                                         (uid, values["title"], values["description"], values["host"], values["severity"])),
                    lambda new_id: (setattr(self, "_pending_select", new_id), self._after_action()),
                    "Инцидент зарегистрирован")

    def _assign(self):
        inc = self._current_id()
        if inc is None:
            return
        try:
            engineers = self.db.fetch(SQL_ENGINEERS)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка", str(exc))
            return
        if not engineers:
            QMessageBox.information(self, "Назначение", "Нет активных инженеров поддержки.")
            return
        values = dialogs.assign_incident(self, engineers)
        if not values:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_assign_incident(%s, %s, %s, %s)",
                                         (inc, values["engineer"], uid, values["comment"] or None)),
                    self._after_action, "Исполнитель назначен")

    def _change(self, new_status, comment=None):
        inc = self._current_id()
        if inc is None:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_change_status(%s, %s, %s, %s)", (inc, new_status, uid, comment)),
                    self._after_action, f"Статус изменён: {theme.INCIDENT_STATUS_RU[new_status]}")

    def _resolve(self):
        text, ok = QInputDialog.getMultiLineText(self, "Инцидент устранён", "Что было сделано для устранения?")
        if ok:
            self._change("resolved", text)

    def _close_incident(self):
        text, ok = QInputDialog.getMultiLineText(self, "Закрытие инцидента", "Комментарий (необязательно):")
        if ok:
            self._change("closed", text or "Закрыт")

    def _comment(self):
        inc = self._current_id()
        if inc is None:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Комментарий", "Текст комментария:")
        if not ok:
            return
        uid = self.user.user_id
        self.action(lambda: self.db.call("SELECT sp_add_comment(%s, %s, %s)", (inc, uid, text)),
                    self._after_action, "Комментарий добавлен")
