"""Окно входа: логотип, логин и пароль. Параметры подключения к БД спрятаны в «Настройки» (справа внизу)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from .. import config
from ..async_utils import run_async
from ..db import Database
from ..logo import make_logo


class SettingsDialog(QDialog):
    """Адрес и параметры подключения к базе данных на виртуальной машине."""

    def __init__(self, parent, cfg):
        super().__init__(parent)
        self.setWindowTitle("Настройки подключения")
        self.setMinimumWidth(440)
        self.host = QLineEdit(cfg["host"])
        self.port = QLineEdit(cfg["port"])
        self.dbname = QLineEdit(cfg["dbname"])
        self.dbuser = QLineEdit(cfg["user"])
        self.dbpass = QLineEdit(cfg["password"])
        self.dbpass.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Адрес ВМ", self.host)
        form.addRow("Порт", self.port)
        form.addRow("База данных", self.dbname)
        form.addRow("Служебный пользователь", self.dbuser)
        form.addRow("Пароль служебного пользователя", self.dbpass)

        self.test_button = QPushButton("Проверить подключение")
        self.test_button.clicked.connect(self._test)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(self.test_button)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addLayout(row)
        layout.addWidget(self.note)
        layout.addWidget(buttons)

    def values(self):
        return {"host": self.host.text().strip(), "port": self.port.text().strip(), "dbname": self.dbname.text().strip(),
                "user": self.dbuser.text().strip(), "password": self.dbpass.text()}

    def _problem(self, v):
        if not (v["host"] and v["port"].isdigit() and v["dbname"] and v["user"]):
            return "Заполните адрес, порт (числом), базу данных и служебного пользователя."
        return None

    def _show(self, text, ok=False):
        self.note.setStyleSheet("color: #1b6e3a;" if ok else "color: #b42318;")
        self.note.setText(text)

    def _accept(self):
        problem = self._problem(self.values())
        if problem:
            self._show(problem)
            return
        self.accept()

    def _test(self):
        v = self.values()
        problem = self._problem(v)
        if problem:
            self._show(problem)
            return
        self.test_button.setEnabled(False)
        self.note.setStyleSheet("color: #4b5563;")
        self.note.setText(f"Подключение к {v['host']}:{v['port']} …")

        def work():
            db = Database()
            db.connect(v["host"], v["port"], v["dbname"], v["user"], v["password"])
            db.close()

        def done(_):
            self.test_button.setEnabled(True)
            self._show("Подключение установлено.", ok=True)

        def fail(text):
            self.test_button.setEnabled(True)
            self._show(text)

        run_async(work, done, fail)


class LoginWindow(QWidget):
    logged_in = Signal(object)                # Database с выполненным входом

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.setWindowTitle("Система управления инцидентами — вход")
        self.setWindowIcon(QIcon(make_logo(64)))
        self.setMinimumSize(430, 500)
        self.resize(450, 540)
        self.cfg = config.load()

        logo = QLabel()
        logo.setPixmap(make_logo(76))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("Управление инцидентами")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setObjectName("pageTitle")
        sub = QLabel("Интеграция Zabbix и Prometheus")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.login = QLineEdit(self.cfg["last_login"])
        self.login.setPlaceholderText("Введите логин")
        self.password = QLineEdit()
        self.password.setPlaceholderText("Введите пароль")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        for field in (self.login, self.password):
            field.setMinimumHeight(38)
        self.button = QPushButton("Войти")
        self.button.setObjectName("primary")
        self.button.setDefault(True)
        self.button.setMinimumHeight(42)
        self.button.clicked.connect(self.connect_clicked)
        self.password.returnPressed.connect(self.connect_clicked)
        self.login.returnPressed.connect(self.password.setFocus)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.server = QLabel()
        self.server.setObjectName("muted")
        self.server.setTextFormat(Qt.TextFormat.PlainText)
        self.server.setWordWrap(True)
        settings = QPushButton("Настройки")
        settings.setObjectName("flat")
        settings.setCursor(Qt.CursorShape.PointingHandCursor)
        settings.clicked.connect(self.open_settings)
        bottom = QHBoxLayout()
        bottom.addWidget(self.server, 1)
        bottom.addWidget(settings)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(44, 28, 44, 14)
        layout.setSpacing(10)
        layout.addStretch(2)
        layout.addWidget(logo)
        layout.addSpacing(4)
        layout.addWidget(title)
        layout.addWidget(sub)
        layout.addSpacing(12)
        for caption, field in (("&Логин", self.login), ("&Пароль", self.password)):
            label = QLabel(caption)
            label.setBuddy(field)
            label.setObjectName("sectionTitle")
            layout.addWidget(label)
            layout.addWidget(field)
        layout.addSpacing(4)
        layout.addWidget(self.button)
        layout.addWidget(self.status)
        layout.addStretch(3)
        layout.addLayout(bottom)
        self._show_server()
        (self.password if self.login.text() else self.login).setFocus()

    def _show_server(self):
        self.server.setText(f"Сервер: {self.cfg['host']}:{self.cfg['port']}")

    def open_settings(self):
        dialog = SettingsDialog(self, self.cfg)
        if dialog.exec():
            self.cfg.update(dialog.values())
            config.save(self.cfg)
            self._show_server()
            self.status.setText("")

    def connect_clicked(self):
        login, password = self.login.text().strip(), self.password.text()
        if not (login and password):
            self.status.setStyleSheet("color: #b42318;")
            self.status.setText("Введите логин и пароль.")
            return
        cfg = dict(self.cfg, last_login=login)
        config.save(cfg)
        self.button.setEnabled(False)
        self.status.setStyleSheet("color: #4b5563;")
        self.status.setText(f"Подключение к {cfg['host']}:{cfg['port']} …")

        def work():
            db = Database()
            db.connect(cfg["host"], cfg["port"], cfg["dbname"], cfg["user"], cfg["password"])
            try:
                db.login(login, password)
            except Exception:
                db.close()
                raise
            return db

        run_async(work, self._ok, self._fail)

    def _ok(self, db):
        self.logged_in.emit(db)

    def _fail(self, text):
        self.button.setEnabled(True)
        self.status.setStyleSheet("color: #b42318;")
        hint = ""
        if "password" not in text.lower() and "Неверный" not in text and "пароль" not in text.lower():
            hint = ("\nПроверьте адрес и порт в «Настройки», что ВМ включена, контейнер БД запущен "
                    "и порт 5432 открыт.")
        self.status.setText(text + hint)
