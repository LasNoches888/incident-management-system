#!/usr/bin/env python3
"""Установка БД с вашего компьютера: создаёт базу и применяет db/*.sql по сети.
Файлы на ВМ копировать не нужно — достаточно, чтобы порт PostgreSQL был доступен с этого компьютера.

  python tools/install_db.py --host <IP_ВМ> --user <суперпользователь БД>   (интерпретатор из client/.venv)

Пароль суперпользователя спросит сам скрипт (или возьмёт из переменной PGPASSWORD) — в командной строке его писать не нужно.
Создаётся ОТДЕЛЬНАЯ база (по умолчанию incidents); другие базы на сервере не затрагиваются.
Если база уже есть, скрипт остановится; ключ --recreate удалит её и создаст заново.
"""
import argparse
import getpass
import os
import pathlib
import sys
import time

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description="Установка БД системы управления инцидентами")
    ap.add_argument("--host", required=True, help="адрес ВМ")
    ap.add_argument("--port", type=int, default=5432)
    ap.add_argument("--user", default="postgres", help="суперпользователь БД (POSTGRES_USER из вашего compose)")
    ap.add_argument("--password", default=None, help="не рекомендуется: лучше ввести по запросу")
    ap.add_argument("--dbname", default="incidents")
    ap.add_argument("--recreate", action="store_true", help="удалить и создать базу заново (данные в ней будут потеряны)")
    args = ap.parse_args()

    password = args.password or os.environ.get("PGPASSWORD") or getpass.getpass(f"Пароль пользователя {args.user}: ")
    try:
        admin = psycopg.connect(host=args.host, port=args.port, dbname="postgres", user=args.user,
                                password=password, autocommit=True, connect_timeout=8)
    except psycopg.Error as exc:
        print("Не удалось подключиться:", str(exc).strip().splitlines()[0])
        print("Проверьте: ВМ включена и доступна; порт БД опубликован наружу (в compose \"5432:5432\", а не \"127.0.0.1:5432:5432\");\n"
              "имя и пароль суперпользователя совпадают с POSTGRES_USER / POSTGRES_PASSWORD из compose.")
        sys.exit(1)

    exists = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.dbname,)).fetchone()
    if exists and not args.recreate:
        print(f"База «{args.dbname}» уже существует — ничего не изменено. Чтобы создать заново: добавьте --recreate")
        print("(все данные в ней будут удалены).")
        sys.exit(1)
    if exists:
        print(f"Удаляю существующую базу «{args.dbname}» ...")
        admin.execute(f'DROP DATABASE "{args.dbname}" WITH (FORCE)')
    print(f"Создаю базу «{args.dbname}» ...")
    admin.execute(f'CREATE DATABASE "{args.dbname}"')
    admin.close()

    db = psycopg.connect(host=args.host, port=args.port, dbname=args.dbname, user=args.user,
                         password=password, autocommit=True)
    for path in sorted((ROOT / "db").glob("0*.sql")):
        started = time.perf_counter()
        try:
            db.execute(path.read_text(encoding="utf-8"))
        except psycopg.Error as exc:
            print(f"Ошибка в {path.name}: {exc}")
            sys.exit(1)
        print(f"  {path.name}: готово ({time.perf_counter() - started:.1f} с)")

    print("\nКоличество строк в таблицах:")
    for table in ("users", "monitoring_sources", "sla_policies", "incidents", "alerts",
                  "incident_assignments", "incident_history", "reports"):
        print(f"  {table:<22}{db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]:>6}")
    print(f"\nГотово. Адрес для приложения: {args.host}:{args.port}, база {args.dbname}.")
    print("Учебные пароли служебных ролей — в db/04_roles.sql; при желании смените: ALTER ROLE incident_app PASSWORD '...';")


if __name__ == "__main__":
    main()
