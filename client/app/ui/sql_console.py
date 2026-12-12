"""SQL-консоль руководителя: произвольные SELECT-запросы (транзакция только для чтения)."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout)

from ..async_utils import run_async
from .common import BasePage, ComboBox, SqlTable

EXAMPLES = [
    ("Инцидентов по хостам",
     "SELECT host, count(*) AS incidents\nFROM incidents\nGROUP BY host\nORDER BY incidents DESC;"),
    ("Среднее время устранения по критичности",
     "SELECT p.severity, count(*) AS resolved,\n       round(avg(extract(epoch FROM i.resolved_at - i.created_at)) / 60) AS avg_minutes\n"
     "FROM incidents i JOIN sla_policies p USING (policy_id)\nWHERE i.resolved_at IS NOT NULL\nGROUP BY p.severity\nORDER BY avg_minutes;"),
    ("Алерты по источникам",
     "SELECT s.name, s.source_type, count(*) AS alerts,\n       count(*) FILTER (WHERE a.status = 'firing') AS firing\n"
     "FROM alerts a JOIN monitoring_sources s USING (source_id)\nGROUP BY s.name, s.source_type\nORDER BY alerts DESC;"),
    ("Инциденты по суткам",
     "SELECT date_trunc('day', created_at)::date AS day, count(*) AS incidents\nFROM incidents\nGROUP BY 1\nORDER BY 1 DESC\nLIMIT 14;"),
    ("Просроченные открытые инциденты",
     "SELECT incident_id, title, severity, status, engineer, resolve_deadline\nFROM v_incident_board\n"
     "WHERE status IN ('new', 'assigned', 'in_progress') AND sla_state = 'breached'\nORDER BY resolve_deadline;"),
    ("Нагрузка инженеров (по назначениям)",
     "SELECT u.full_name, count(*) AS assignments,\n       count(*) FILTER (WHERE a.is_current) AS current\n"
     "FROM incident_assignments a JOIN users u ON u.user_id = a.engineer_id\nGROUP BY u.full_name\nORDER BY assignments DESC;"),
    ("Последние события журнала",
     "SELECT event_time, incident_id, event_type, new_status, details\nFROM incident_history\nORDER BY event_time DESC\nLIMIT 50;"),
]


class SqlConsolePage(BasePage):
    title = "SQL-консоль"

    def __init__(self, ctx):
        super().__init__(ctx)
        self._started = False
        self.examples = ComboBox()
        self.examples.addItem("Примеры запросов…", None)
        for name, query in EXAMPLES:
            self.examples.addItem(name, query)
        self.examples.currentIndexChanged.connect(self._example)
        self.run_button = QPushButton("Выполнить (Ctrl+Enter)")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self._execute)
        self.editor = QPlainTextEdit()
        mono = QFont("Consolas", 11)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.editor.setFont(mono)
        self.editor.setPlaceholderText("SELECT ... — разрешены только запросы на чтение (одна команда)")
        self.editor.setPlainText(EXAMPLES[0][1])
        QShortcut(QKeySequence("Ctrl+Return"), self.editor, activated=self._execute)
        self.result = SqlTable()
        self.status = QLabel("Запросы выполняются от имени роли app_head в транзакции READ ONLY, таймаут 10 с.")
        self.status.setObjectName("muted")

        bar = QHBoxLayout()
        bar.addWidget(self.examples, 1)
        bar.addWidget(self.run_button)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.editor)
        splitter.addWidget(self.result)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.status)

    def refresh(self):
        if not self._started:                                 # при первом открытии сразу показываем результат
            self._started = True
            self._execute()

    def _example(self, index):
        query = self.examples.itemData(index)
        if query:
            self.editor.setPlainText(query)
            self._execute()

    def _execute(self):
        query = self.editor.toPlainText().strip().rstrip(";")
        if not query:
            return
        self.run_button.setEnabled(False)
        self.status.setText("Выполняется…")
        db = self.db

        def done(res):
            self.run_button.setEnabled(True)
            cols, rows, elapsed, truncated = res
            self.result.load(cols, rows)
            note = " (показаны первые 1000)" if truncated else ""
            self.status.setText(f"Строк: {len(rows)}{note} · {elapsed * 1000:.0f} мс" if cols
                                else f"Команда выполнена · {elapsed * 1000:.0f} мс")

        def fail(text):
            self.run_button.setEnabled(True)
            self.status.setText("Ошибка: " + text)

        run_async(lambda: db.readonly_query(query), done, fail)
