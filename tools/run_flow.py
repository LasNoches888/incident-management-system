#!/usr/bin/env python3
"""Запуск потока данных одной командой (рассчитан на запуск прямо на ВМ):
  * сборщик алертов  — забирает алерты из Prometheus и Zabbix и кладёт их в БД;
  * наполнитель Zabbix — создаёт в Zabbix тестовые хосты/триггеры и шлёт им значения (чтобы в Zabbix были данные и проблемы).

  на ВМ:      python3 tools/run_flow.py
  с Windows:  python tools/run_flow.py --vm <IP_ВМ>   (интерпретатор из client/.venv)

Остановка — Ctrl+C (или kill: дочерние процессы завершаются вместе с ним).
Нужны доступные порты: БД 5432, Prometheus 9090, Zabbix web 8080 и trapper 10051 (на самой ВМ это 127.0.0.1).
"""
import argparse
import os
import pathlib
import signal
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def pump(proc, tag):
    for line in proc.stdout:
        print(f"[{tag}] {line.rstrip()}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Сборщик алертов + наполнитель Zabbix")
    ap.add_argument("--vm", default="127.0.0.1", help="адрес ВМ (по умолчанию 127.0.0.1 — запуск на самой ВМ)")
    ap.add_argument("--db-port", default="5432")
    ap.add_argument("--db-name", default="incidents")
    ap.add_argument("--db-password", default="incident_collector_pwd", help="пароль роли incident_collector (db/04_roles.sql)")
    ap.add_argument("--prometheus-url", default=None, help="по умолчанию http://<vm>:9090")
    ap.add_argument("--zabbix-url", default=None, help="по умолчанию http://<vm>:8080/api_jsonrpc.php")
    ap.add_argument("--zabbix-server", default=None, help="адрес trapper-порта Zabbix, по умолчанию <vm>")
    ap.add_argument("--zabbix-port", default="10051")
    ap.add_argument("--zabbix-user", default="Admin")
    ap.add_argument("--zabbix-password", default="zabbix")
    ap.add_argument("--no-feeder", action="store_true", help="не наполнять Zabbix, только собирать алерты")
    ap.add_argument("--episode", default="90", help="в среднем раз в N секунд у одного из тестовых хостов Zabbix начинается «авария»")
    args = ap.parse_args()

    zabbix_url = args.zabbix_url or f"http://{args.vm}:8080/api_jsonrpc.php"
    base = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")

    collector_env = dict(base, DB_HOST=args.vm, DB_PORT=args.db_port, DB_NAME=args.db_name,
                         DB_USER="incident_collector", DB_PASSWORD=args.db_password,
                         PROMETHEUS_URL=args.prometheus_url or f"http://{args.vm}:9090",
                         ZABBIX_URL=zabbix_url, ZABBIX_USER=args.zabbix_user, ZABBIX_PASSWORD=args.zabbix_password,
                         WEBHOOK_PORT="0")
    feeder_env = dict(base, ZABBIX_URL=zabbix_url, ZABBIX_SERVER=args.zabbix_server or args.vm,
                      ZABBIX_PORT=args.zabbix_port, ZABBIX_USER=args.zabbix_user,
                      ZABBIX_PASSWORD=args.zabbix_password, SEND_INTERVAL="10", EPISODE_EVERY_SEC=args.episode)

    jobs = [("сборщик", ROOT / "collector" / "collector.py", collector_env, ROOT / "collector")]
    if not args.no_feeder:
        jobs.append(("zabbix", ROOT / "simulator" / "zabbix_feeder.py", feeder_env, ROOT / "simulator"))

    procs = []
    for tag, script, env, cwd in jobs:
        proc = subprocess.Popen([sys.executable, str(script)], env=env, cwd=str(cwd), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=pump, args=(proc, tag), daemon=True).start()
        procs.append((tag, proc))

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print(f"Поток данных запущен (ВМ {args.vm}). Остановка — Ctrl+C.", flush=True)
    try:
        while True:
            time.sleep(1)
            for tag, proc in procs:
                if proc.poll() is not None:
                    print(f"[{tag}] завершился с кодом {proc.returncode}; останавливаю остальное", flush=True)
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    finally:
        for _, proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for _, proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("Остановлено.", flush=True)


if __name__ == "__main__":
    main()
