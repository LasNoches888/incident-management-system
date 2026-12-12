"""Настройки подключения к БД (файл config.ini рядом с приложением, переменные INCIDENT_DB_* имеют приоритет)."""
import configparser
import os
import sys
from pathlib import Path

# у собранного exe файл настроек лежит рядом с ним (внутри упакованного приложения писать нельзя)
if getattr(sys, "frozen", False):
    CONFIG_PATH = Path(sys.executable).resolve().parent / "config.ini"
else:
    CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.ini"

DEFAULTS = {
    "host": "127.0.0.1",
    "port": "5432",
    "dbname": "incidents",
    "user": "incident_app",          # служебная учётная запись приложения (см. db/04_roles.sql)
    "password": "incident_app_pwd",
    "last_login": "",
}


def load() -> dict:
    cfg = dict(DEFAULTS)
    parser = configparser.ConfigParser()
    if CONFIG_PATH.exists():
        parser.read(CONFIG_PATH, encoding="utf-8")
        if parser.has_section("database"):
            cfg.update({k: v for k, v in parser["database"].items() if k in DEFAULTS})
    for key in ("host", "port", "dbname", "user", "password"):
        env = os.environ.get("INCIDENT_DB_" + key.upper())
        if env:
            cfg[key] = env
    return cfg


def save(cfg: dict) -> None:
    parser = configparser.ConfigParser()
    parser["database"] = {k: str(cfg.get(k, DEFAULTS[k])) for k in DEFAULTS}
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            parser.write(fh)
    except OSError:
        pass                                              # не критично: просто не запомним параметры
