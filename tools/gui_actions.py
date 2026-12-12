#!/usr/bin/env python3
"""Сценарий «нажимаем кнопки» без монитора (Qt offscreen). ИЗМЕНЯЕТ ДАННЫЕ — запускать на тестовой БД.

Диалоги ввода подменяются заготовленными ответами, а сами кнопки нажимаются программно, поэтому
проверяются настоящие обработчики клиента и вызовы хранимых процедур под ролями admin / engineer / head.

  python tools/gui_actions.py --port 55432 --dbname incidents_test   (интерпретатор из client/.venv)
"""
import argparse
import os
import pathlib
import sys
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "client"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton  # noqa: E402

from app import theme  # noqa: E402
from app.db import Database  # noqa: E402
from app.ui import dialogs  # noqa: E402
from app.ui.incidents import IncidentsPage  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.pages import (ReportingPage, ReportsPage, SlaControlPage, SlaNormsPage, SourcesPage,  # noqa: E402
                          UnassignedPage, UsersPage)

failed = []
popups = []


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def check(name, ok):
    print(("  PASS  " if ok else "  FAIL  ") + name)
    if not ok:
        failed.append(name)


def button(page, prefix):
    return next(b for b in page.findChildren(QPushButton) if b.text().startswith(prefix))


def part_of(reporting, cls):
    """Вкладка страницы «Отчёты» по классу; делает её текущей."""
    part = next(p for _, p in reporting.parts if isinstance(p, cls))
    reporting.tabs.setCurrentWidget(part)
    pump(1500)
    return part


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", default="5432")
    ap.add_argument("--dbname", default="incidents_test")
    args = ap.parse_args()

    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE)
    QMessageBox.warning = staticmethod(lambda *a, **k: popups.append(a[2] if len(a) > 2 else "?"))
    QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: ("Проверка из GUI-теста", True))

    def open_window(login, password):
        db = Database()
        db.connect(args.host, args.port, args.dbname, "incident_app", "incident_app_pwd")
        db.login(login, password)
        win = MainWindow(db)
        win.resize(1360, 820)
        win.show()
        return win

    def goto(win, cls):
        page = next(p for p in win.pages if isinstance(p, cls))
        win.nav.setCurrentRow(win.pages.index(page))
        pump(1500)
        return page

    def board(win, inc_id):
        rows = win.db.fetch("SELECT status, engineer FROM v_incident_board WHERE incident_id = %s", (inc_id,))
        return rows[0] if rows else (None, None)

    # ------------------------------------------------------------ администратор: регистрация и назначение
    print("== Администратор")
    admin = open_window("admin", "admin123")
    page = goto(admin, IncidentsPage)
    dialogs.register_incident = lambda parent: {"title": "GUI-тест: не работает VPN", "host": "vpn-gw-01",
                                                 "severity": "high", "description": "создан из gui_actions"}
    page.btn_register.click()
    pump(2500)
    row = page.table.current_row()
    check("регистрация: новый инцидент выбран в таблице", bool(row) and row["title"] == "GUI-тест: не работает VPN")
    inc = row["incident_id"] if row else None
    eng_id = admin.db.fetch("SELECT user_id FROM v_engineer_load WHERE full_name LIKE 'Петров%'")[0][0]
    dialogs.assign_incident = lambda parent, engineers: {"engineer": eng_id, "comment": "из GUI-теста"}
    page.btn_assign.click()
    pump(2500)
    status, engineer = board(admin, inc)
    check("назначение: статус «Назначен», исполнитель Петров", status == "assigned" and (engineer or "").startswith("Петров"))

    now = datetime.now().astimezone()
    reporting = goto(admin, ReportingPage)
    reports = part_of(reporting, ReportsPage)
    before = admin.db.fetch("SELECT count(*) FROM v_reports")[0][0]
    dialogs.new_report = lambda parent: {"type": "custom", "start": now - timedelta(hours=6), "end": now, "title": "GUI-тест"}
    button(reports, "Сформировать").click()
    pump(2500)
    check("администратор сформировал отчёт", admin.db.fetch("SELECT count(*) FROM v_reports")[0][0] == before + 1)
    check("у администратора нет кнопки «Утвердить» (нормативы SLA утверждает руководитель)",
          not any(b.text().startswith("Утвердить") for b in part_of(reporting, SlaNormsPage).findChildren(QPushButton)))

    users = goto(admin, UsersPage)
    dialogs.new_user = lambda parent, roles=(): {"login": "gui_user", "password": "guipass1", "full_name": "GUI Пользователь",
                                                  "email": "gui@corp.local", "role": "observer"}
    button(users, "＋").click()
    pump(2500)
    check("администратор создал пользователя", bool(admin.db.fetch("SELECT 1 FROM v_users_public WHERE login='gui_user'")))
    try:
        admin.db.call("SELECT sp_create_user(%s,'gui_boss','guipass1','Босс','boss@corp.local','head')", (admin.user.user_id,))
        denied = False
    except Exception as exc:  # noqa: BLE001
        denied = "только инженеров" in str(exc)
    check("администратор не может создать руководителя (отказ СУБД)", denied)

    sources = goto(admin, SourcesPage)
    sources.table.view.setCurrentIndex(sources.table.proxy.index(0, 0))
    pump(300)
    src = sources.table.current_row()
    button(sources, "Включить").click()
    pump(2500)
    toggled = admin.db.fetch("SELECT is_enabled FROM v_sources WHERE source_id=%s", (src["source_id"],))[0][0]
    check("администратор переключил источник", toggled != src["is_enabled"])
    admin.db.call("SELECT sp_set_source_enabled(%s, %s, %s)", (admin.user.user_id, src["source_id"], src["is_enabled"]))
    admin.close()

    # ------------------------------------------------------------ инженер
    print("== Инженер")
    eng = open_window("engineer", "engineer123")
    page = goto(eng, IncidentsPage)
    page.table.select_where("incident_id", inc)
    pump(800)
    check("свой инцидент виден, «Взять в работу» активна", page.btn_take.isEnabled())
    page.btn_take.click()
    pump(2500)
    check("взят в работу", board(eng, inc)[0] == "in_progress")
    page.table.select_where("incident_id", inc)
    pump(500)
    page.btn_comment.click()
    pump(1500)
    page.btn_resolve.click()
    pump(2500)
    check("устранён (с описанием решения)", board(eng, inc)[0] == "resolved")
    comments = eng.db.fetch("SELECT count(*) FROM v_incident_history WHERE incident_id=%s AND event_type='comment'", (inc,))[0][0]
    check("комментарий попал в историю", comments >= 1)
    free = eng.db.fetch("SELECT incident_id FROM v_incident_board WHERE status='new' LIMIT 1")
    if free:
        page.chk_mine.setChecked(False)
        pump(300)
        page.table.select_where("incident_id", free[0][0])
        pump(600)
        check("на неназначенном инциденте у инженера нет доступных действий",
              not page.btn_take.isEnabled() and not page.btn_resolve.isEnabled())
    eng.close()

    # ------------------------------------------------------------ руководитель
    print("== Руководитель")
    head = open_window("head", "head123")
    page = goto(head, IncidentsPage)
    page.table.select_where("incident_id", inc)
    pump(500)
    page.btn_close.click()
    pump(2500)
    check("инцидент закрыт", board(head, inc)[0] == "closed")

    reporting = goto(head, ReportingPage)
    norms = part_of(reporting, SlaNormsPage)
    dialogs.new_sla = lambda parent, severity="medium": {"severity": "low", "response": 120, "resolve": 2880,
                                                         "name": "SLA: низкий (GUI)", "description": ""}
    button(norms, "Утвердить").click()
    pump(2500)
    check("утверждена новая версия SLA",
          head.db.fetch("SELECT response_minutes FROM sla_policies WHERE severity='low' AND is_active")[0][0] == 120)

    control = goto(head, SlaControlPage)
    check("Контроль SLA: нормативы SLA и список нарушений загружены", control.norms.model.rowCount() > 0 and control.breaches.model.rowCount() > 0)
    proxy, model = control.breaches.proxy, control.breaches.model
    shown = [model.row_dict(proxy.mapToSource(proxy.index(r, 0)).row()) for r in range(proxy.rowCount())]
    check("Контроль SLA: по умолчанию показаны только открытые нарушения",
          bool(shown) and all(row["status"] in theme.OPEN_STATUSES for row in shown))

    goto(head, ReportingPage)
    for _, part in reporting.parts:
        reporting.tabs.setCurrentWidget(part)
        pump(1500)
    check("Отчёты: все вкладки открываются без ошибок", not popups)
    by_source = reporting.parts[0][1]
    reporting.tabs.setCurrentWidget(by_source)
    pump(1500)
    check("Отчёты: отчёт «по источнику» заполнен", by_source.table.model.rowCount() > 0)
    unassigned = part_of(reporting, UnassignedPage)
    check("Отчёты: неназначенные инциденты — только со статусом «Новый»",
          all(unassigned.table.model.row_dict(i)["status"] == "new" for i in range(unassigned.table.model.rowCount())))

    check("ни одного окна с ошибкой во время сценария", not popups)
    if popups:
        print("   окна с ошибками:", popups)
    head.close()

    print(f"\nИтог: {'все проверки пройдены' if not failed else 'НЕ ПРОЙДЕНО: ' + '; '.join(failed)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
