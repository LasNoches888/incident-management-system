#!/usr/bin/env python3
"""Сборщик алертов: Zabbix / Prometheus -> PostgreSQL (таблица alerts -> инциденты).

Два способа получения данных:
  1. Опрос по расписанию  (Prometheus: GET /api/v1/alerts, Zabbix: JSON-RPC problem.get/event.get).
     Интервал задаётся в monitoring_sources.poll_interval_sec; источники включаются/выключаются в БД.
  2. Webhook-приёмник     (POST /webhook/alertmanager, POST /webhook/zabbix, GET /health).

Всю бизнес-логику выполняет БД: сборщик лишь вызывает процедуры ingest_alert / sp_resolve_*,
а триггеры создают и присоединяют инциденты.

Переменные окружения:
  DB_HOST DB_PORT DB_NAME DB_USER DB_PASSWORD   (или DATABASE_URL)
  PROMETHEUS_URL, ZABBIX_URL, ZABBIX_USER, ZABBIX_PASSWORD   (переопределяют base_url первого источника типа)
  WEBHOOK_PORT (8088, 0 = выключить), WEBHOOK_TOKEN (необязательный общий секрет, заголовок X-Token)
  TICK_SECONDS (5), LOG_LEVEL (INFO)
"""
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg
from psycopg.types.json import Jsonb

log = logging.getLogger("collector")

SEV_ZBX_NUM = {0: "low", 1: "low", 2: "medium", 3: "medium", 4: "high", 5: "critical"}
SEV_ZBX_NAME = {"not classified": "low", "information": "low", "warning": "medium",
                "average": "medium", "high": "high", "disaster": "critical"}
SEV_PROM = {"info": "low", "low": "low", "warning": "medium", "medium": "medium",
            "error": "high", "high": "high", "critical": "critical", "page": "critical"}


# --------------------------------------------------------------------------- БД
class Db:
    """Одно соединение с автоматическим переподключением (autocommit)."""

    def __init__(self, dsn):
        self.dsn = dsn
        self.conn = None
        self.lock = threading.RLock()

    def _connect(self):
        self.conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=10)

    def execute(self, sql, params=None, fetch=False):
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.conn is None or self.conn.closed:
                        self._connect()
                    with self.conn.cursor() as cur:
                        cur.execute(sql, params)
                        return cur.fetchall() if fetch else None
                except psycopg.OperationalError:
                    try:
                        if self.conn is not None:
                            self.conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self.conn = None
                    if attempt == 2:
                        raise

    def sources(self):
        rows = self.execute("SELECT source_id, name, source_type, base_url, poll_interval_sec "
                            "FROM monitoring_sources WHERE is_enabled ORDER BY source_id", fetch=True)
        return [dict(id=r[0], name=r[1], type=r[2], url=r[3], interval=r[4]) for r in rows]

    def ingest(self, source_id, ext_id, host, name, severity, status, message, labels, fired_at, resolved_at=None):
        self.execute("SELECT ingest_alert(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                     (source_id, str(ext_id), host, name[:250], severity, status, message,
                      Jsonb(labels), fired_at, resolved_at))

    def resolve_alert(self, source_id, ext_id, when):
        return self.execute("SELECT sp_resolve_alert(%s, %s, %s)", (source_id, str(ext_id), when), fetch=True)[0][0]

    def resolve_missing(self, source_id, active_ids):
        return self.execute("SELECT sp_resolve_missing(%s, %s::text[])", (source_id, list(active_ids)), fetch=True)[0][0]

    def firing_ids(self, source_id):
        return [r[0] for r in self.execute("SELECT external_id FROM fn_firing_external_ids(%s)", (source_id,), fetch=True)]

    def touch(self, source_id, status):
        self.execute("SELECT sp_touch_source(%s, %s)", (source_id, status))

    def check_sla(self):
        return self.execute("SELECT sp_check_sla()", fetch=True)[0][0]


# --------------------------------------------------------------------------- утилиты
def http_json(url, body=None, headers=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers or {})
    if data is not None:
        req.add_header("Content-Type", "application/json-rpc" if "jsonrpc" in body else "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def parse_ts(value):
    """RFC3339 (в том числе с наносекундами и 'Z') -> aware datetime."""
    value = value.strip().replace("Z", "+00:00")
    value = re.sub(r"(\.\d{6})\d+", r"\1", value)
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def from_epoch(sec):
    return datetime.fromtimestamp(int(sec), tz=timezone.utc)


def fingerprint(labels):
    return hashlib.sha1(json.dumps(labels, sort_keys=True).encode()).hexdigest()[:16]


def host_from_labels(labels):
    host = labels.get("host") or labels.get("hostname") or labels.get("instance") or "unknown"
    return re.sub(r":\d+$", "", host)


def chunks(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# --------------------------------------------------------------------------- Prometheus
def prometheus_alert_args(a):
    """Общий разбор алерта (из /api/v1/alerts и из webhook Alertmanager)."""
    labels = a.get("labels", {})
    ann = a.get("annotations", {})
    name = labels.get("alertname", "unknown")
    sev = SEV_PROM.get(str(labels.get("severity", "")).lower(), "medium")
    msg = ann.get("summary") or ann.get("description") or name
    return fingerprint(labels), host_from_labels(labels), name, sev, msg, labels


def poll_prometheus(db, src):
    data = http_json(src["url"].rstrip("/") + "/api/v1/alerts")
    active = []
    for a in data["data"]["alerts"]:
        if a.get("state") != "firing":
            continue
        ext, host, name, sev, msg, labels = prometheus_alert_args(a)
        db.ingest(src["id"], ext, host, name, sev, "firing", msg, labels, parse_ts(a["activeAt"]))
        active.append(ext)
    resolved = db.resolve_missing(src["id"], active)
    return f"OK: активных алертов {len(active)}, восстановлено {resolved}"


# --------------------------------------------------------------------------- Zabbix
class ZabbixApi:
    def __init__(self, url, user, password):
        self.url, self.user, self.password = url, user, password
        self.token = None
        self.bearer = False
        self._id = 0

    def call(self, method, params, auth=True):
        self._id += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params, "id": self._id}
        headers = {}
        if auth and self.token:
            if self.bearer:
                headers["Authorization"] = "Bearer " + self.token
            else:
                body["auth"] = self.token
        data = http_json(self.url, body, headers)
        if "error" in data:
            raise RuntimeError(f"Zabbix {method}: {data['error'].get('message')} {data['error'].get('data', '')}")
        return data["result"]

    def login(self):
        ver = self.call("apiinfo.version", {}, auth=False)
        major, minor = (int(x) for x in ver.split(".")[:2])
        self.bearer = (major, minor) >= (6, 4)
        key = "username" if (major, minor) >= (5, 4) else "user"
        self.token = self.call("user.login", {key: self.user, "password": self.password}, auth=False)


_zbx_clients = {}


def zabbix_client(src, cfg):
    key = (src["id"], src["url"])
    if key not in _zbx_clients:
        _zbx_clients[key] = ZabbixApi(src["url"], cfg["zabbix_user"], cfg["zabbix_password"])
    return _zbx_clients[key]


def zabbix_event_args(ev):
    hosts = ev.get("hosts") or [{}]
    host = hosts[0].get("name") or hosts[0].get("host") or "unknown"
    sev = SEV_ZBX_NUM.get(int(ev.get("severity", 3)), "medium")
    labels = {"host": host, "eventid": ev["eventid"], "objectid": ev.get("objectid"),
              "zabbix_severity": ev.get("severity")}
    return host, ev["name"], sev, labels


def zabbix_first_call(z, method, params):
    """Первый вызов за цикл: при необходимости входим, а при устаревшем токене входим заново."""
    if z.token is None:
        z.login()
    try:
        return z.call(method, params)
    except RuntimeError as exc:
        if re.search(r"auth|session|login|token", str(exc), re.I):
            z.login()
            return z.call(method, params)
        raise


def poll_zabbix(db, src, cfg):
    z = zabbix_client(src, cfg)
    problems = zabbix_first_call(z, "problem.get", {"output": ["eventid"], "source": 0, "object": 0})

    # 1) активные проблемы -> alerts (подробности и хосты запрашиваем через event.get)
    ids = [p["eventid"] for p in problems]
    active = set(ids)
    for part in chunks(ids, 100):
        for ev in z.call("event.get", {"output": "extend", "eventids": part, "selectHosts": ["host", "name"]}):
            host, name, sev, labels = zabbix_event_args(ev)
            db.ingest(src["id"], ev["eventid"], host, name, sev, "firing", name, labels, from_epoch(ev["clock"]))

    # 2) то, что в БД «горит», а в Zabbix уже не активно -> восстановлено
    resolved = 0
    gone = [x for x in db.firing_ids(src["id"]) if x.isdigit() and x not in active]
    for part in chunks(gone, 100):
        evs = {e["eventid"]: e for e in z.call("event.get", {"output": ["eventid", "r_eventid"], "eventids": part})}
        recovery_ids = [e["r_eventid"] for e in evs.values() if e.get("r_eventid") not in (None, "0")]
        clocks = {}
        if recovery_ids:
            clocks = {e["eventid"]: int(e["clock"])
                      for e in z.call("event.get", {"output": ["eventid", "clock"], "eventids": recovery_ids})}
        for eid in part:
            ev = evs.get(eid)
            rid = ev.get("r_eventid") if ev else None
            when = from_epoch(clocks[rid]) if rid in clocks else datetime.now(timezone.utc)
            resolved += db.resolve_alert(src["id"], eid, when)
    return f"OK: активных проблем {len(ids)}, восстановлено {resolved}"


# --------------------------------------------------------------------------- расписание
def effective_sources(db, cfg):
    """Источники из БД; base_url первого источника каждого типа можно переопределить переменной окружения."""
    seen = set()
    out = []
    for s in db.sources():
        override = cfg["prometheus_url"] if s["type"] == "prometheus" else cfg["zabbix_url"]
        if override and s["type"] not in seen:
            s = dict(s, url=override)
        seen.add(s["type"])
        out.append(s)
    return out


def poll(db, src, cfg):
    if src["type"] == "prometheus":
        return poll_prometheus(db, src)
    if src["type"] == "zabbix":
        return poll_zabbix(db, src, cfg)
    raise ValueError("неизвестный тип источника " + src["type"])


def scheduler(db, cfg):
    next_run = {}
    last_sla = 0.0
    while True:
        try:
            now = time.time()
            for src in effective_sources(db, cfg):
                if now < next_run.get(src["id"], 0):
                    continue
                next_run[src["id"]] = now + src["interval"]
                try:
                    status = poll(db, src, cfg)
                    log.info("%s: %s", src["name"], status)
                except Exception as exc:  # noqa: BLE001
                    status = f"ОШИБКА: {exc}"
                    log.warning("%s: %s", src["name"], status)
                db.touch(src["id"], status)
            if now - last_sla >= 60:
                last_sla = now
                n = db.check_sla()
                if n:
                    log.info("зафиксировано нарушений SLA: %s", n)
        except Exception as exc:  # noqa: BLE001
            log.error("сбой цикла опроса: %s", exc)
        time.sleep(cfg["tick"])


# --------------------------------------------------------------------------- webhook
def make_handler(db, cfg):
    def source_id(kind):
        for s in db.sources():
            if s["type"] == kind:
                return s["id"]
        raise LookupError(f"нет включённого источника типа {kind}")

    def handle_alertmanager(payload):
        sid = source_id("prometheus")
        n = 0
        for a in payload.get("alerts", []):
            ext, host, name, sev, msg, labels = prometheus_alert_args(a)
            fired = parse_ts(a["startsAt"])
            resolved = a.get("status") == "resolved"
            ends = a.get("endsAt")
            ended = parse_ts(ends) if resolved and ends and not ends.startswith("0001") else None
            db.ingest(sid, ext, host, name, sev, "resolved" if resolved else "firing", msg, labels, fired, ended)
            n += 1
        return n

    def handle_zabbix(payload):
        # ожидаемый JSON: {"eventid","host","name","severity","status":"PROBLEM|OK","clock","message"}
        sid = source_id("zabbix")
        sev_raw = payload.get("severity", "Average")
        sev = SEV_ZBX_NAME.get(str(sev_raw).lower()) or SEV_ZBX_NUM.get(int(sev_raw) if str(sev_raw).isdigit() else 3, "medium")
        fired = from_epoch(payload.get("clock") or time.time())
        resolved = str(payload.get("status", "PROBLEM")).upper() == "OK"
        labels = {"host": payload.get("host"), "eventid": payload.get("eventid")}
        db.ingest(sid, payload["eventid"], payload.get("host", "unknown"), payload["name"], sev,
                  "resolved" if resolved else "firing", payload.get("message") or payload["name"], labels, fired,
                  datetime.now(timezone.utc) if resolved else None)
        return 1

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] == "/health":
                self._reply(200, {"status": "ok"})
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self):
            if cfg["webhook_token"] and self.headers.get("X-Token") != cfg["webhook_token"]:
                return self._reply(401, {"error": "bad token"})
            path = self.path.split("?")[0]
            handlers = {"/webhook/alertmanager": handle_alertmanager, "/webhook/zabbix": handle_zabbix}
            if path not in handlers:
                return self._reply(404, {"error": "not found"})
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode() or "{}")
                self._reply(200, {"accepted": handlers[path](payload)})
            except Exception as exc:  # noqa: BLE001
                log.warning("webhook %s: %s", path, exc)
                self._reply(400, {"error": str(exc)})

        def log_message(self, *args):
            pass

    return Handler


# --------------------------------------------------------------------------- запуск
def load_config():
    env = os.environ.get
    dsn = env("DATABASE_URL") or (
        f"host={env('DB_HOST', 'localhost')} port={env('DB_PORT', '5432')} dbname={env('DB_NAME', 'incidents')} "
        f"user={env('DB_USER', 'incident_collector')} password={env('DB_PASSWORD', 'incident_collector_pwd')}")
    return {
        "dsn": dsn,
        "prometheus_url": env("PROMETHEUS_URL"),
        "zabbix_url": env("ZABBIX_URL"),
        "zabbix_user": env("ZABBIX_USER", "Admin"),
        "zabbix_password": env("ZABBIX_PASSWORD", "zabbix"),
        "webhook_port": int(env("WEBHOOK_PORT", "8088")),
        "webhook_token": env("WEBHOOK_TOKEN"),
        "tick": float(env("TICK_SECONDS", "5")),
    }


def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cfg = load_config()
    db = Db(cfg["dsn"])

    while True:                                              # ждём доступности БД
        try:
            db.execute("SELECT 1")
            break
        except Exception as exc:  # noqa: BLE001
            log.warning("БД недоступна (%s); повтор через 5 с", exc)
            time.sleep(5)
    log.info("подключено к БД; источников включено: %s", len(db.sources()))

    if cfg["webhook_port"]:
        server = ThreadingHTTPServer(("0.0.0.0", cfg["webhook_port"]), make_handler(db, cfg))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("webhook-приёмник: порт %s", cfg["webhook_port"])

    try:
        scheduler(db, cfg)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
