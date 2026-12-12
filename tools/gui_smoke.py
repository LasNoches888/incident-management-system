#!/usr/bin/env python3
"""Дымовая проверка клиента без монитора (Qt offscreen): вход под каждой ролью, обход всех разделов,
скриншоты в указанную папку, подсчёт ошибок.

  python tools/gui_smoke.py --port 5432 --dbname incidents --out shots   (интерпретатор из client/.venv)
"""
import argparse
import os
import pathlib
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")   # у offscreen-плагина нет системных шрифтов
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "client"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import theme  # noqa: E402
from app.db import Database  # noqa: E402
from app.ui.incidents import IncidentsPage  # noqa: E402
from app.ui.login import LoginWindow  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.pages import ReportingPage  # noqa: E402

ACCOUNTS = [("head", "head123"), ("admin", "admin123"), ("engineer", "engineer123"), ("observer", "observer123")]
EXPECTED_PAGES = {"head": 8, "admin": 7, "engineer": 4, "observer": 4}
errors = []


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def hook(exc_type, exc, tb):
    errors.append("".join(traceback.format_exception(exc_type, exc, tb)))
    traceback.print_exception(exc_type, exc, tb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", default="5432")
    ap.add_argument("--dbname", default="incidents")
    ap.add_argument("--out", default="shots")
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sys.excepthook = hook

    app = QApplication([])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(theme.STYLE)

    login = LoginWindow()
    login.show()
    pump(300)
    login.grab().save(str(out / "00_login.png"))

    for name, password in ACCOUNTS:
        db = Database()
        db.connect(args.host, args.port, args.dbname, "incident_app", "incident_app_pwd")
        user = db.login(name, password)
        win = MainWindow(db)
        win.resize(1360, 820)
        win.show()
        messages = []
        for page in win.pages:
            page.message.connect(lambda text, m=messages: m.append(text))
        titles = [p.title for p in win.pages]
        print(f"[{name}] роль={user.role}, разделов: {len(titles)} -> {titles}")
        if len(titles) != EXPECTED_PAGES[name]:
            errors.append(f"{name}: ожидалось разделов {EXPECTED_PAGES[name]}, получено {len(titles)}")

        for i, page in enumerate(win.pages):
            win.nav.setCurrentRow(i)
            pump(1800)
            if isinstance(page, IncidentsPage):                   # покажем карточку выбранного инцидента
                page.table.view.selectRow(0)
                pump(1200)
            safe = "".join(ch if ch.isalnum() else "_" for ch in page.title)
            win.grab().save(str(out / f"{name}_{i + 1:02d}_{safe}.png"))

            if isinstance(page, ReportingPage):                       # «Отчёты»: обходим вкладки
                for k, (tab_name, part) in enumerate(page.parts):
                    page.tabs.setCurrentIndex(k)
                    pump(1500)
                    win.grab().save(str(out / f"{name}_{i + 1:02d}_{safe}_{k + 1}.png"))
                page.tabs.setCurrentIndex(0)
        bad = [m for m in messages if "Ошибка" in m]
        for m in bad:
            errors.append(f"{name}: {m}")
        print(f"    сообщений об ошибках запросов: {len(bad)}")
        win.close()

    print("\nИтог:", "ошибок нет" if not errors else f"ОШИБОК: {len(errors)}")
    for e in errors:
        print(" -", e.strip().splitlines()[-1])
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
