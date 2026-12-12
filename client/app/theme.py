"""Словари перевода, цвета и общий стиль приложения."""
import json
from datetime import datetime
from decimal import Decimal

SEVERITY_RU = {"low": "Низкая", "medium": "Средняя", "high": "Высокая", "critical": "Критическая"}
SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}

INCIDENT_STATUS_RU = {"new": "Новый", "assigned": "Назначен", "in_progress": "В работе",
                      "resolved": "Устранён", "closed": "Закрыт"}
INCIDENT_STATUS_RANK = {"new": 0, "assigned": 1, "in_progress": 2, "resolved": 3, "closed": 4}
OPEN_STATUSES = ("new", "assigned", "in_progress")

ALERT_STATUS_RU = {"firing": "Активен", "resolved": "Восстановлен"}
SLA_RU = {"ok": "В норме", "warning": "Риск", "breached": "Нарушен"}
SLA_RANK = {"breached": 0, "warning": 1, "ok": 2}
SOURCE_TYPE_RU = {"zabbix": "Zabbix", "prometheus": "Prometheus"}
ROLE_RU = {"head": "Руководитель ИТ", "admin": "Администратор", "engineer": "Инженер поддержки", "observer": "Наблюдатель"}
EVENT_RU = {"created": "Создан", "alert_attached": "Повторный алерт", "assigned": "Назначение",
            "status_changed": "Смена статуса", "comment": "Комментарий", "escalated": "Эскалация",
            "auto_resolved": "Автоустранение", "sla_breach": "Нарушение SLA"}
REPORT_TYPE_RU = {"daily": "Суточный", "weekly": "Недельный", "monthly": "Месячный", "custom": "Произвольный"}

INCIDENT_MAPS = {"severity": SEVERITY_RU, "status": INCIDENT_STATUS_RU, "sla_state": SLA_RU}
ALERT_MAPS = {"severity": SEVERITY_RU, "status": ALERT_STATUS_RU, "source_type": SOURCE_TYPE_RU}
HISTORY_MAPS = {"event_type": EVENT_RU, "old_status": INCIDENT_STATUS_RU, "new_status": INCIDENT_STATUS_RU}
USER_MAPS = {"role": ROLE_RU}
REPORT_MAPS = {"report_type": REPORT_TYPE_RU}
SOURCE_MAPS = {"source_type": SOURCE_TYPE_RU}

HEADERS = {
    "incident_id": "№ инц.", "title": "Название", "host": "Хост", "severity": "Критичность", "status": "Статус",
    "engineer": "Исполнитель", "created_at": "Создан", "resolve_deadline": "Срок устранения",
    "response_deadline": "Срок реакции", "sla_state": "SLA", "alerts_count": "Алертов",
    "first_response_at": "Взят в работу", "resolved_at": "Устранён", "closed_at": "Закрыт",
    "policy_name": "Политика SLA", "resolution": "Решение", "description": "Описание",
    "alert_id": "№ алерта", "fired_at": "Время", "source_name": "Источник", "source_type": "Тип источника",
    "alert_name": "Алерт", "message": "Сообщение", "received_at": "Получен",
    "event_time": "Время", "event_type": "Событие", "author": "Автор", "old_status": "Было", "new_status": "Стало",
    "details": "Подробности", "assigned_by": "Назначил", "assigned_at": "Назначен", "released_at": "Снят",
    "is_current": "Текущий", "comment": "Комментарий",
    "user_id": "ID", "full_name": "ФИО", "open_incidents": "Открытых", "resolved_30d": "Решено за 30 дн.",
    "avg_resolve_min": "Ср. время, мин", "sla_breached": "Нарушений SLA", "is_active": "Активен",
    "login": "Логин", "email": "E-mail", "role": "Роль",
    "policy_id": "ID", "name": "Название", "response_minutes": "Реакция, мин", "resolve_minutes": "Устранение, мин",
    "total_incidents": "Инцидентов", "in_sla": "В срок", "breached": "Нарушено", "compliance_pct": "Выполнение SLA, %",
    "approved_by": "Утвердил", "approved_at": "Утверждён",
    "report_id": "№", "report_type": "Тип", "period_start": "Начало периода", "period_end": "Конец периода",
    "generated_by": "Сформировал", "generated_at": "Сформирован", "resolved_incidents": "Устранено",
    "breached_incidents": "Нарушений SLA",
    "source_id": "ID", "base_url": "Адрес", "poll_interval_sec": "Опрос, с", "is_enabled": "Включён",
    "last_poll_at": "Последний опрос", "last_poll_status": "Результат опроса", "alerts_total": "Алертов всего",
    "alerts_firing": "Активных", "last_alert_at": "Последний алерт", "created_at_user": "Создан",
    "waiting_min": "Ожидает, мин", "response_overdue_min": "Просрочка реакции, мин",
    "resolve_overdue_min": "Просрочка устранения, мин",
}

# ---- цвета --------------------------------------------------------------------
SEVERITY_COLORS = {            # фон, текст
    "critical": ("#fde2e1", "#a4161a"), "high": ("#ffe8cc", "#b45309"),
    "medium": ("#fff6cc", "#8a6d00"), "low": ("#e3f2fd", "#1565c0"),
}
SLA_COLORS = {"breached": ("#fde2e1", "#a4161a"), "warning": ("#fff6cc", "#8a6d00"), "ok": ("#e6f4ea", "#1b6e3a")}
STATUS_COLORS = {
    "new": "#1565c0", "assigned": "#6a1b9a", "in_progress": "#b45309", "resolved": "#1b6e3a", "closed": "#6b7280",
    "firing": "#a4161a",
}
CHART_COLORS = {"zabbix": "#d9534f", "prometheus": "#e6822e", "critical": "#c62828", "high": "#ef6c00",
                "medium": "#f9a825", "low": "#42a5f5", "new": "#1976d2", "assigned": "#7b1fa2",
                "in_progress": "#f57c00", "resolved": "#2e7d32", "closed": "#90a4ae"}


def fmt_value(col, value, maps):
    if value is None:
        return ""
    if col in maps and isinstance(value, str):
        return maps[col].get(value, value)
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, datetime):
        return value.astimezone().strftime("%d.%m.%Y %H:%M:%S")
    if isinstance(value, (Decimal, float)):
        return f"{float(value):.1f}"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def sort_key(col, value):
    if col == "severity":
        return SEVERITY_RANK.get(value, 99)
    if col == "sla_state":
        return SLA_RANK.get(value, 99)
    if col == "status" and value in INCIDENT_STATUS_RANK:
        return INCIDENT_STATUS_RANK[value]
    return value


def cell_colors(col, value):
    """-> (фон, текст) в виде строк '#rrggbb' или None."""
    if col == "severity" and value in SEVERITY_COLORS:
        return SEVERITY_COLORS[value]
    if col == "sla_state" and value in SLA_COLORS:
        return SLA_COLORS[value]
    if col in ("status", "new_status") and value in STATUS_COLORS:
        return None, STATUS_COLORS[value]
    return None, None


STYLE = """
QWidget { color: #18263a; }
QMainWindow, QWidget#page, QDialog { background: #f1f5fa; }
QWidget#sidebar, QListWidget#nav { background: #15243a; }
QListWidget#nav { border: none; outline: none; color: #d1deed; }
QListWidget#nav::item { padding: 9px 12px; margin: 2px 0; border: 1px solid transparent; border-radius: 8px; }
QListWidget#nav::item:hover { background: #233953; }
QListWidget#nav::item:selected { background: #24496b; color: #ffffff; font-weight: 600; }
QListWidget#nav::item:focus { border-color: #6bb8ff; }
QLabel#brand { color: #ffffff; font-size: 15pt; font-weight: 700; }
QLabel#brandSub, QLabel#navCaption { color: #a8bdd5; font-size: 9pt; }
QLabel#navCaption { font-weight: 600; padding: 14px 4px 3px; }
QFrame#topbar { background: #ffffff; border-bottom: 1px solid #dce5ef; }
QLabel#pageTitle { font-size: 17pt; font-weight: 700; color: #15243a; }
QLabel#userBadge { background: #e8f0fa; color: #24496b; border-radius: 8px; padding: 5px 10px; }
QFrame#kpi, QFrame#card { background: #ffffff; border: 1px solid #dce5ef; border-radius: 10px; }
QLabel#kpiValue { font-size: 22pt; font-weight: 700; }
QLabel#kpiTitle, QLabel#muted { color: #4b6079; }
QLabel#sectionTitle { font-size: 11pt; font-weight: 700; }
QTableView#dataTable { background: #ffffff; alternate-background-color: #f6f9fd; border: 1px solid #dce5ef;
                       border-radius: 7px; selection-background-color: #d9eaff; selection-color: #142d48; }
QTableView#dataTable::item { padding: 2px 5px; }
QHeaderView#dataTableHeader::section { background: #eaf0f8; color: #30455e; padding: 7px 9px; border: none;
                                       border-right: 1px solid #dce5ef; border-bottom: 1px solid #dce5ef; font-weight: 600; }
QHeaderView#dataTableHeader::section:hover { background: #dce8f6; }
QPushButton { background: #ffffff; border: 1px solid #bfcde0; border-radius: 7px; padding: 6px 11px; }
QPushButton:hover { background: #eef5fd; border-color: #8caacf; }
QPushButton:pressed { background: #dceafa; }
QPushButton:disabled { color: #64758b; background: #eef2f7; border-color: #dce5ef; }
QPushButton#primary { background: #1e5dcc; color: #ffffff; border-color: #1e5dcc; font-weight: 600; }
QPushButton#primary:hover { background: #184da9; }
QPushButton#primary:pressed { background: #143f89; }
QPushButton#primary:disabled { color: #556982; background: #e4ecf7; border-color: #d6e2f1; }
QPushButton#flat { background: transparent; border-color: transparent; color: #344f70; }
QPushButton#flat:hover { background: #e8f0fa; }
QPushButton#danger { color: #a42118; border-color: #e8a9a3; }
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QSpinBox, QDateTimeEdit {
    background: #ffffff; border: 1px solid #bfcde0; border-radius: 7px; padding: 5px 8px; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right;
                       width: 28px; border: none; background: transparent; }
QComboBox:disabled { background: #eef2f7; color: #64758b; }
QPushButton:focus, QPushButton#primary:focus, QPushButton#flat:focus, QLineEdit:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDateTimeEdit:focus { border-color: #4285db; }
QPushButton#primary:focus { border-color: #a2ccff; }
QTabWidget::pane { border: 1px solid #dce5ef; background: #ffffff; border-radius: 7px; }
QTabBar::tab { padding: 7px 13px; background: #e9eff7; border: 1px solid #dce5ef; border-bottom: none;
               border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 3px; }
QTabBar::tab:selected { background: #ffffff; color: #1e5dcc; font-weight: 600; }
QSplitter::handle { background: #dce5ef; }
QStatusBar { background: #ffffff; border-top: 1px solid #dce5ef; }
QStatusBar::item { border: none; }
QMenu { background: #ffffff; border: 1px solid #dce5ef; border-radius: 8px; padding: 5px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: #e8f0fa; color: #15243a; }
QMenu::separator { height: 1px; background: #e7edf5; margin: 4px 8px; }
QToolTip { background: #ffffff; color: #18263a; border: 1px solid #bfcde0; border-radius: 6px; padding: 5px 8px; }
/* Календарь QDateTimeEdit: его внутренняя таблица не должна подхватывать стиль таблиц данных. */
QCalendarWidget QWidget#qt_calendar_navigationbar { background: #1e5dcc; }
QCalendarWidget QToolButton { color: #ffffff; background: transparent; border: none; padding: 3px 6px; }
QCalendarWidget QToolButton:hover { background: #2a6bd8; border-radius: 6px; }
QCalendarWidget QAbstractItemView { background: #ffffff; color: #18263a;
                                    selection-background-color: #1e5dcc; selection-color: #ffffff; }
"""
