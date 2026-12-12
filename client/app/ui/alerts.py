"""Лента алертов, полученных из Zabbix и Prometheus."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout

from .. import theme
from .common import BasePage, ComboBox, SqlTable

SQL = ("SELECT alert_id, fired_at, source_name, source_type, host, alert_name, severity, status, "
       "resolved_at, incident_id, message FROM v_alerts_feed ORDER BY fired_at DESC LIMIT 2000")


class AlertsPage(BasePage):
    title = "Алерты"
    open_incident = Signal(int)

    def __init__(self, ctx):
        super().__init__(ctx)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по хосту, названию, сообщению…")
        self.search.setClearButtonEnabled(True)
        self.cb_source = ComboBox()
        self.cb_source.addItem("Все источники", None)
        for key, label in theme.SOURCE_TYPE_RU.items():
            self.cb_source.addItem(label, key)
        self.cb_status = ComboBox()
        self.cb_status.addItem("Любой статус", None)
        self.cb_status.addItem("Активные", "firing")
        self.cb_status.addItem("Восстановленные", "resolved")
        self.cb_sev = ComboBox()
        self.cb_sev.addItem("Любая критичность", None)
        for key in ("critical", "high", "medium", "low"):
            self.cb_sev.addItem(theme.SEVERITY_RU[key], key)
        self.btn_open = QPushButton("Открыть инцидент")
        self.btn_open.setObjectName("primary")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open)
        self.btn_export = QPushButton("Экспорт CSV")
        self.btn_export.clicked.connect(lambda: self.table.export_csv())

        self.search.textChanged.connect(self._apply)
        for box in (self.cb_source, self.cb_status, self.cb_sev):
            box.currentIndexChanged.connect(self._apply)

        self.table = SqlTable(theme.ALERT_MAPS, key="alert_id")
        self.table.row_selected.connect(lambda row: self.btn_open.setEnabled(bool(row and row["incident_id"])))
        self.table.row_activated.connect(lambda row: self._open())

        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        for w in (self.cb_source, self.cb_status, self.cb_sev, self.btn_open, self.btn_export):
            bar.addWidget(w)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)

    def refresh(self):
        self.run(lambda: self.db.query(SQL), self._loaded)

    def _loaded(self, result):
        self.table.load(*result)
        self._apply()

    def _apply(self, *_):
        src, status, sev = self.cb_source.currentData(), self.cb_status.currentData(), self.cb_sev.currentData()
        self.table.set_text_filter(self.search.text())
        self.table.set_predicate(lambda r: (not src or r["source_type"] == src) and (not status or r["status"] == status)
                                 and (not sev or r["severity"] == sev))

    def _open(self):
        row = self.table.current_row()
        if row and row["incident_id"]:
            self.open_incident.emit(int(row["incident_id"]))
