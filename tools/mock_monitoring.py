#!/usr/bin/env python3
"""Заглушка систем мониторинга для проверки сборщика без реальных Prometheus/Zabbix.

Поднимает на одном порту (по умолчанию 9099):
  GET  /api/v1/alerts      — как Prometheus: активные алерты по правилам из simulator/fleet.py
  POST /api_jsonrpc.php    — как Zabbix API: apiinfo.version, user.login, problem.get, event.get

Алерты «загораются» и «гаснут» по эпизодам модели парка серверов.
Запуск:  python tools/mock_monitoring.py [порт]
Затем сборщик:  PROMETHEUS_URL=http://localhost:9099  ZABBIX_URL=http://localhost:9099/api_jsonrpc.php
"""
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "simulator"))
from fleet import PROM_HOSTS, ZBX_HOSTS, Fleet, firing_prom_rules  # noqa: E402

EVERY = float(os.getenv("EPISODE_EVERY_SEC", "25"))
LEN = (float(os.getenv("EPISODE_MIN_SEC", "40")), float(os.getenv("EPISODE_MAX_SEC", "120")))

prom = Fleet(PROM_HOSTS, episode_every=EVERY, episode_len=LEN)
zbx = Fleet(ZBX_HOSTS, episode_every=EVERY, episode_len=LEN)

# метрика, оператор, порог, название, приоритет Zabbix
ZBX_TRIGGERS = [
    ("cpu", ">", 90, "Загрузка CPU выше 90%", 4),
    ("mem", ">", 90, "Использование памяти выше 90%", 3),
    ("disk", ">", 90, "Мало свободного места на диске / (занято >90%)", 4),
    ("latency", ">", 1, "Высокая задержка HTTP (более 1 с)", 2),
    ("errors", ">", 0.05, "Доля HTTP-ошибок 5xx выше 5%", 3),
    ("up", "==", 0, "Хост недоступен", 5),
]

lock = threading.Lock()
prom_active = {}          # (alertname, host) -> время начала
zbx_events = {}           # eventid -> dict
zbx_active = {}           # (host, индекс триггера) -> eventid
_next_event = [1000]


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "000Z"


def update():
    now = time.time()
    prom.step(now)
    zbx.step(now)
    with lock:
        firing = {(n, h): (sev, v) for n, h, sev, v in firing_prom_rules(prom.snapshot())}
        for key in list(prom_active):
            if key not in firing:
                del prom_active[key]
        for key in firing:
            prom_active.setdefault(key, now)

        for host, metrics in zbx.snapshot().items():
            for idx, (metric, op, thr, name, prio) in enumerate(ZBX_TRIGGERS):
                bad = metrics[metric] > thr if op == ">" else metrics[metric] == thr
                key = (host, idx)
                if bad and key not in zbx_active:
                    _next_event[0] += 1
                    eid = str(_next_event[0])
                    zbx_events[eid] = {"eventid": eid, "source": "0", "object": "0", "objectid": str(100 + idx),
                                       "clock": str(int(now)), "value": "1", "name": name, "severity": str(prio),
                                       "r_eventid": "0", "hosts": [{"host": host, "name": host}]}
                    zbx_active[key] = eid
                elif not bad and key in zbx_active:
                    _next_event[0] += 1
                    rid = str(_next_event[0])
                    zbx_events[rid] = {"eventid": rid, "clock": str(int(now)), "value": "0", "r_eventid": "0"}
                    zbx_events[zbx_active.pop(key)]["r_eventid"] = rid


def ticker():
    while True:
        update()
        time.sleep(1)


def prometheus_alerts():
    with lock:
        snap = {(n, h): (sev, v) for n, h, sev, v in firing_prom_rules(prom.snapshot())}
        alerts = []
        for (name, host), started in prom_active.items():
            sev, value = snap.get((name, host), ("medium", 0))
            alerts.append({
                "labels": {"alertname": name, "host": host, "severity": sev, "job": "sim", "instance": "sim-exporter:9101"},
                "annotations": {"summary": f"{name} на {host}: значение {value:.2f}"},
                "state": "firing", "activeAt": iso(started), "value": f"{value:g}",
            })
    return {"status": "success", "data": {"alerts": alerts}}


def zabbix_rpc(req):
    method, params = req.get("method"), req.get("params", {})
    if method == "apiinfo.version":
        return "7.0.0"
    if method == "user.login":
        return "mock-token"
    with lock:
        if method == "problem.get":
            return [{"eventid": eid} for eid in zbx_active.values()]
        if method == "event.get":
            out = []
            for eid in params.get("eventids", []):
                ev = zbx_events.get(str(eid))
                if ev:
                    out.append({k: v for k, v in ev.items() if k != "hosts" or params.get("selectHosts")})
            return out
    raise ValueError("метод не поддерживается заглушкой: " + str(method))


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/v1/alerts"):
            self._send(prometheus_alerts())
        else:
            self._send({"mock": "monitoring", "endpoints": ["/api/v1/alerts", "/api_jsonrpc.php"]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode() or "{}")
        try:
            self._send({"jsonrpc": "2.0", "result": zabbix_rpc(req), "id": req.get("id")})
        except Exception as exc:  # noqa: BLE001
            self._send({"jsonrpc": "2.0", "error": {"code": -32500, "message": str(exc), "data": ""}, "id": req.get("id")})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9099
    threading.Thread(target=ticker, daemon=True).start()
    print(f"mock_monitoring: http://127.0.0.1:{port}  (эпизод каждые ~{EVERY:.0f} с)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
