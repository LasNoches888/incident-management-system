#!/usr/bin/env python3
"""Экспортёр метрик виртуальных серверов для Prometheus (формат text exposition).

Prometheus опрашивает его на :9101/metrics; правила vm/prometheus/rules.yml
превращают «плохие» значения в алерты.
"""
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fleet import Fleet, PROM_HOSTS

PORT = int(os.getenv("SIM_PORT", "9101"))
fleet = Fleet(PROM_HOSTS, episode_every=float(os.getenv("EPISODE_EVERY_SEC", "90")))

GAUGES = [
    ("sim_cpu_usage_percent",          "Загрузка CPU, %",                 "cpu",     "%.2f"),
    ("sim_memory_usage_percent",       "Использование памяти, %",         "mem",     "%.2f"),
    ("sim_disk_usage_percent",         "Занято на диске /, %",            "disk",    "%.2f"),
    ("sim_http_latency_p95_seconds",   "Задержка HTTP p95, с",            "latency", "%.3f"),
    ("sim_http_error_ratio",           "Доля ответов 5xx (0..1)",         "errors",  "%.4f"),
    ("sim_up",                         "Хост доступен (1) или нет (0)",   "up",      "%d"),
]


def render() -> str:
    snap = fleet.snapshot()
    lines = []
    for name, help_text, key, fmt in GAUGES:
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        for host, metrics in snap.items():
            lines.append(f'{name}{{host="{host}"}} ' + (fmt % metrics[key]))
    lines.append("# HELP sim_active_episodes Число активных эпизодов неисправностей")
    lines.append("# TYPE sim_active_episodes gauge")
    lines.append(f"sim_active_episodes {len(fleet.episodes)}")
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] == "/metrics":
            body = render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        else:
            body = b"sim_exporter: see /metrics\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def ticker():
    while True:
        fleet.step()
        time.sleep(1)


if __name__ == "__main__":
    threading.Thread(target=ticker, daemon=True).start()
    print(f"sim_exporter: http://0.0.0.0:{PORT}/metrics, хостов: {len(PROM_HOSTS)}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
