"""Точка входа desktop-клиента: окно входа, главное окно и режим самопроверки.

Запуск: `python main.py` (или `run_client.bat`, он сам создаёт venv и ставит зависимости).
Сборка exe: `build_exe.bat`. Автопроверка без пользователя: `IncidentClient.exe --selftest report.txt`.
"""
import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from app import theme
from app.logo import make_logo
from app.ui.login import LoginWindow
from app.ui.main_window import MainWindow


class Controller:
    def __init__(self):
        self.login = None
        self.main = None

    def show_login(self):
        self.login = LoginWindow()
        self.login.logged_in.connect(self.on_login)
        self.login.show()

    def on_login(self, db):
        self.main = MainWindow(db)
        self.main.logout.connect(self.on_logout)
        self.main.show()
        self.login.close()

    def on_logout(self):
        old, self.main = self.main, None
        self.show_login()                 # сначала новое окно, чтобы приложение не завершилось
        old.close()


def selftest(report_path):
    """Проверка без участия пользователя (для собранного exe): подключение, вход под head, обход всех разделов.
    Результат записывается в файл: у приложения без консоли stdout нет.  Запуск: IncidentClient.exe --selftest report.txt"""
    import traceback

    from PySide6.QtCore import QEventLoop, QTimer

    from app import config
    from app.db import Database

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    lines, failed = [], False
    try:
        cfg = config.load()
        db = Database()
        db.connect(cfg["host"], cfg["port"], cfg["dbname"], cfg["user"], cfg["password"])
        user = db.login("head", "head123")
        lines.append(f"подключено: {cfg['host']}:{cfg['port']}/{cfg['dbname']}, роль {user.role}")
        win = MainWindow(db)
        win.resize(1360, 820)
        win.show()
        errors = []
        for page in win.pages:
            page.message.connect(lambda text, e=errors: e.append(text) if "Ошибка" in text else None)
        for row in range(len(win.pages)):
            win.nav.setCurrentRow(row)
            pump(1500)
        lines.append(f"разделов открыто: {len(win.pages)}, ошибок запросов: {len(errors)}")
        failed = bool(errors)
        win.close()
    except Exception:  # noqa: BLE001
        lines.append(traceback.format_exc())
        failed = True
    lines.append("РЕЗУЛЬТАТ: " + ("ОШИБКА" if failed else "OK"))
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return 1 if failed else 0


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(theme.STYLE)
    app.setWindowIcon(QIcon(make_logo(64)))
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        sys.exit(selftest(sys.argv[2]))
    controller = Controller()
    controller.show_login()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
