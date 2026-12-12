"""Диалоги ввода."""
from datetime import datetime, timedelta

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
                               QMessageBox, QPlainTextEdit, QSpinBox, QVBoxLayout)

from .. import theme
from .common import ComboBox


class FormDialog(QDialog):
    """Универсальная форма: fields = [(ключ, подпись, виджет), ...]; values() -> dict."""

    def __init__(self, parent, title, fields, ok_text="OK", hint=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.fields = fields
        form = QFormLayout()
        for _, label, widget in fields:
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self):
        out = {}
        for key, _, w in self.fields:
            if isinstance(w, QLineEdit):
                out[key] = w.text().strip()
            elif isinstance(w, QPlainTextEdit):
                out[key] = w.toPlainText().strip()
            elif isinstance(w, QComboBox):
                out[key] = w.currentData()
            elif isinstance(w, QSpinBox):
                out[key] = w.value()
            elif isinstance(w, QDateTimeEdit):
                out[key] = w.dateTime().toPython().astimezone()      # локальное время -> aware
        return out


def severity_combo():
    box = ComboBox()
    for key in ("critical", "high", "medium", "low"):
        box.addItem(theme.SEVERITY_RU[key], key)
    box.setCurrentIndex(2)
    return box


def register_incident(parent):
    title, host, desc = QLineEdit(), QLineEdit(), QPlainTextEdit()
    desc.setFixedHeight(90)
    sev = severity_combo()
    dlg = FormDialog(parent, "Регистрация инцидента",
                     [("title", "Название*", title), ("host", "Хост / система*", host),
                      ("severity", "Критичность", sev), ("description", "Описание", desc)], "Зарегистрировать")
    return dlg.values() if dlg.exec() else None


def assign_incident(parent, engineers):
    """engineers: [(user_id, full_name, open_incidents)]"""
    box = ComboBox()
    for uid, name, open_count in engineers:
        box.addItem(f"{name} — открытых: {open_count}", uid)
    comment = QLineEdit()
    dlg = FormDialog(parent, "Назначение исполнителя", [("engineer", "Инженер", box), ("comment", "Комментарий", comment)],
                     "Назначить")
    return dlg.values() if dlg.exec() else None


def new_sla(parent, severity="medium"):
    sev = severity_combo()
    sev.setCurrentIndex(max(0, sev.findData(severity)))
    resp, resv = QSpinBox(), QSpinBox()
    for sp, val in ((resp, 60), (resv, 1440)):
        sp.setRange(1, 100000)
        sp.setValue(val)
    name, descr = QLineEdit(), QLineEdit()
    dlg = FormDialog(parent, "Утверждение новой версии SLA",
                     [("severity", "Критичность", sev), ("response", "Срок реакции, мин", resp),
                      ("resolve", "Срок устранения, мин", resv), ("name", "Название", name),
                      ("description", "Описание", descr)], "Утвердить")
    return dlg.values() if dlg.exec() else None


def new_user(parent, roles=("engineer", "admin", "observer", "head")):
    login, password, full_name, email = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
    password.setEchoMode(QLineEdit.EchoMode.Password)
    role = ComboBox()
    for key in roles:
        role.addItem(theme.ROLE_RU[key], key)
    dlg = FormDialog(parent, "Новый пользователь",
                     [("login", "Логин*", login), ("password", "Пароль* (от 6 символов)", password),
                      ("full_name", "ФИО*", full_name), ("email", "E-mail*", email), ("role", "Роль", role)], "Создать")
    return dlg.values() if dlg.exec() else None


def new_report(parent):
    kind = ComboBox()
    for key, label in (("daily", "Суточный (за вчера)"), ("weekly", "Недельный (7 суток)"),
                       ("monthly", "Месячный (30 суток)"), ("custom", "Произвольный период")):
        kind.addItem(label, key)
    end = datetime.now().replace(minute=0, second=0, microsecond=0)
    start_edit, end_edit = QDateTimeEdit(), QDateTimeEdit()
    for edit, value in ((start_edit, end - timedelta(days=1)), (end_edit, end)):
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("dd.MM.yyyy HH:mm")
        edit.setDateTime(QDateTime(value))
    title = QLineEdit()
    dlg = FormDialog(parent, "Формирование отчёта",
                     [("type", "Тип отчёта", kind), ("start", "Начало периода", start_edit),
                      ("end", "Конец периода", end_edit), ("title", "Название (необязательно)", title)], "Сформировать")
    if not dlg.exec():
        return None
    values = dlg.values()
    now = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    presets = {"daily": (timedelta(days=1), timedelta(days=0)), "weekly": (timedelta(days=7), timedelta(0)),
               "monthly": (timedelta(days=30), timedelta(0))}
    if values["type"] in presets:                                # для типовых отчётов период берётся автоматически
        back, _ = presets[values["type"]]
        midnight = now.replace(hour=0)
        values["end"], values["start"] = midnight, midnight - back
    if values["end"] <= values["start"]:
        QMessageBox.warning(parent, "Отчёт", "Конец периода должен быть позже начала")
        return None
    return values
