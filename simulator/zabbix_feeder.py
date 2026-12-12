#!/usr/bin/env python3
"""Наполнитель Zabbix: создаёт через API группу, шаблон, триггеры и хосты,
затем каждые N секунд отправляет значения по протоколу zabbix_sender (порт 10051).

Значения берутся из модели fleet.py, поэтому у хостов периодически «горят»
триггеры (CPU, память, диск, задержка, ошибки, недоступность) и затем восстанавливаются.
Повторный запуск безопасен: уже существующие объекты не пересоздаются.

Переменные окружения:
  ZABBIX_URL      http://zabbix-web:8080/api_jsonrpc.php  (для Zabbix на хосте: http://<ip>/zabbix/api_jsonrpc.php)
  ZABBIX_SERVER   zabbix-server                            (адрес trapper-порта 10051)
  ZABBIX_PORT     10051
  ZABBIX_USER     Admin
  ZABBIX_PASSWORD zabbix
  SEND_INTERVAL   10
  EPISODE_EVERY_SEC 90
"""
import json
import os
import socket
import struct
import sys
import time
import urllib.request

from fleet import Fleet, ZBX_HOSTS

URL = os.getenv("ZABBIX_URL", "http://zabbix-web:8080/api_jsonrpc.php")
SERVER = os.getenv("ZABBIX_SERVER", "zabbix-server")
PORT = int(os.getenv("ZABBIX_PORT", "10051"))
USER = os.getenv("ZABBIX_USER", "Admin")
PASSWORD = os.getenv("ZABBIX_PASSWORD", "zabbix")
INTERVAL = float(os.getenv("SEND_INTERVAL", "10"))

GROUP_NAME = "Incident Demo Servers"
TEMPLATE_NAME = "Template Incident Demo Server"

# метрика модели -> (ключ элемента данных, название, множитель)
ITEMS = {
    "cpu":     ("sim.cpu.util",    "Загрузка CPU, %",              1.0),
    "mem":     ("sim.mem.util",    "Использование памяти, %",      1.0),
    "disk":    ("sim.disk.util",   "Занято на диске /, %",         1.0),
    "latency": ("sim.http.latency", "Задержка HTTP p95, с",         1.0),
    "errors":  ("sim.http.errors", "Ошибки HTTP 5xx, %",           100.0),
    "up":      ("sim.ping",        "Доступность хоста (1/0)",      1.0),
}

# ключ -> (описание триггера, условие, приоритет Zabbix: 2 warning, 3 average, 4 high, 5 disaster)
TRIGGERS = [
    ("sim.cpu.util",     "Загрузка CPU выше 90%",                         ">90", 4),
    ("sim.mem.util",     "Использование памяти выше 90%",                 ">90", 3),
    ("sim.disk.util",    "Мало свободного места на диске / (занято >90%)", ">90", 4),
    ("sim.http.latency", "Высокая задержка HTTP (более 1 с)",             ">1",  2),
    ("sim.http.errors",  "Доля HTTP-ошибок 5xx выше 5%",                  ">5",  3),
    ("sim.ping",         "Хост недоступен",                               "=0",  5),
]


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class ZabbixError(Exception):
    pass


class Zabbix:
    def __init__(self, url, user, password):
        self.url, self.user, self.password = url, user, password
        self.token = None
        self.bearer = False
        self.version = (0, 0)
        self._id = 0

    def call(self, method, params, auth=True):
        self._id += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params, "id": self._id}
        headers = {"Content-Type": "application/json-rpc"}
        if auth and self.token:
            if self.bearer:
                headers["Authorization"] = "Bearer " + self.token
            else:
                body["auth"] = self.token
        req = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        if "error" in data:
            err = data["error"]
            raise ZabbixError(f"{method}: {err.get('message')} {err.get('data', '')}")
        return data["result"]

    def login(self):
        ver = self.call("apiinfo.version", {}, auth=False)
        major, minor = (int(x) for x in ver.split(".")[:2])
        self.version = (major, minor)
        self.bearer = self.version >= (6, 4)
        key = "username" if self.version >= (5, 4) else "user"
        self.token = self.call("user.login", {key: self.user, "password": self.password}, auth=False)
        log(f"Zabbix API {ver}: вход выполнен")


def ensure_setup(z: Zabbix):
    # группа хостов
    res = z.call("hostgroup.get", {"filter": {"name": [GROUP_NAME]}, "output": ["groupid"]})
    group_id = res[0]["groupid"] if res else z.call("hostgroup.create", {"name": GROUP_NAME})["groupids"][0]

    # шаблон (с Zabbix 6.2 шаблоны лежат в группах шаблонов)
    if z.version >= (6, 2):
        res = z.call("templategroup.get", {"filter": {"name": [GROUP_NAME]}, "output": ["groupid"]})
        tgroup_id = res[0]["groupid"] if res else z.call("templategroup.create", {"name": GROUP_NAME})["groupids"][0]
    else:
        tgroup_id = group_id
    res = z.call("template.get", {"filter": {"host": [TEMPLATE_NAME]}, "output": ["templateid"]})
    if res:
        tmpl_id = res[0]["templateid"]
    else:
        tmpl_id = z.call("template.create", {"host": TEMPLATE_NAME, "groups": [{"groupid": tgroup_id}]})["templateids"][0]
        log("создан шаблон " + TEMPLATE_NAME)

    # элементы данных (trapper) шаблона
    have = {i["key_"] for i in z.call("item.get", {"hostids": tmpl_id, "output": ["key_"]})}
    for key, name, _ in ITEMS.values():
        if key not in have:
            z.call("item.create", {"name": name, "key_": key, "hostid": tmpl_id,
                                   "type": 2, "value_type": 0, "history": "3d", "trends": "30d"})

    # триггеры шаблона
    have = {t["description"] for t in z.call("trigger.get", {"hostids": tmpl_id, "output": ["description"]})}
    for key, descr, cond, prio in TRIGGERS:
        if descr in have:
            continue
        if z.version >= (5, 4):
            expr = f"last(/{TEMPLATE_NAME}/{key}){cond}"
        else:
            expr = "{%s:%s.last()}%s" % (TEMPLATE_NAME, key, cond)
        z.call("trigger.create", {"description": descr, "expression": expr, "priority": prio})

    # хосты
    for host in ZBX_HOSTS:
        if z.call("host.get", {"filter": {"host": [host]}, "output": ["hostid"]}):
            continue
        z.call("host.create", {
            "host": host, "name": host,
            "groups": [{"groupid": group_id}],
            "templates": [{"templateid": tmpl_id}],
            "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": "127.0.0.1", "dns": "", "port": "10050"}],
        })
        log("создан хост " + host)


def send_values(items):
    payload = json.dumps({"request": "sender data", "data": items}).encode()
    packet = b"ZBXD\x01" + struct.pack("<Q", len(payload)) + payload
    with socket.create_connection((SERVER, PORT), timeout=10) as s:
        s.sendall(packet)
        chunks = []
        while True:
            part = s.recv(4096)
            if not part:
                break
            chunks.append(part)
    raw = b"".join(chunks)
    return json.loads(raw[13:].decode()) if len(raw) > 13 else {}


def main():
    fleet = Fleet(ZBX_HOSTS, episode_every=float(os.getenv("EPISODE_EVERY_SEC", "90")))
    z = Zabbix(URL, USER, PASSWORD)

    while True:                                         # ждём, пока Zabbix поднимется
        try:
            z.login()
            ensure_setup(z)
            break
        except Exception as exc:                        # noqa: BLE001
            log(f"Zabbix ещё недоступен ({exc}); повтор через 15 с")
            time.sleep(15)

    log(f"отправка значений каждые {INTERVAL:.0f} с на {SERVER}:{PORT}, хостов: {len(ZBX_HOSTS)}")
    while True:
        fleet.step()
        items = []
        for host, metrics in fleet.snapshot().items():
            for metric, (key, _, mult) in ITEMS.items():
                items.append({"host": host, "key": key, "value": f"{metrics[metric] * mult:.3f}"})
        try:
            info = send_values(items).get("info", "")
            log("отправлено: " + info)
        except Exception as exc:                        # noqa: BLE001
            log(f"ошибка отправки: {exc}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
