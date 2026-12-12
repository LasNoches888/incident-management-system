#!/usr/bin/env bash
# Показывает, что уже есть на виртуальной машине: контейнеры, порты, адреса Zabbix / Prometheus / PostgreSQL.
# Ничего не меняет и не читает пароли. Запуск на ВМ:  bash discover.sh
# Вывод можно целиком прислать — по нему заполняется vm/.env.

echo "=== Docker ==="
if command -v docker >/dev/null 2>&1; then
    docker --version
    docker compose version 2>/dev/null || echo "(docker compose v2 не найден: sudo apt install docker-compose-v2)"
    echo
    docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Status}}' 2>/dev/null \
        || echo "(нет доступа к docker: запустите через sudo или добавьте пользователя в группу docker)"
else
    echo "Docker не установлен"
fi

echo
echo "=== Слушающие порты (Zabbix 80/8080/8081/10051, Prometheus 9090, PostgreSQL 5432) ==="
(ss -tlnH 2>/dev/null || netstat -tln 2>/dev/null) | awk '{print $4}' | grep -E ':(80|8080|8081|10051|9090|9100|5432|3000)$' | sort -u

echo
echo "=== Службы systemd (если установлено без Docker) ==="
systemctl list-units --type=service --no-legend 2>/dev/null | awk '{print $1, $3}' | grep -Ei 'zabbix|prometheus|postgres|node.exporter' || echo "(не найдено)"

echo
echo "=== Адрес виртуальной машины ==="
hostname -I 2>/dev/null

probe() { curl -s -m 4 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null; }

echo
echo "=== Prometheus ==="
for url in http://127.0.0.1:9090; do
    code=$(probe "$url/-/ready")
    echo "$url -> HTTP $code"
    if [ "$code" = "200" ]; then
        echo "  активных алертов в /api/v1/alerts: $(curl -s -m 4 "$url/api/v1/alerts" | grep -o '"state"' | wc -l)"
        echo "  файл конфигурации/правил:"
        curl -s -m 4 "$url/api/v1/status/flags" | grep -o '"config.file":"[^"]*"' || true
    fi
done

echo
echo "=== Zabbix API (apiinfo.version) ==="
for url in http://127.0.0.1/zabbix/api_jsonrpc.php http://127.0.0.1:8080/api_jsonrpc.php \
           http://127.0.0.1:8081/api_jsonrpc.php http://127.0.0.1/api_jsonrpc.php; do
    ver=$(curl -s -m 4 -H 'Content-Type: application/json-rpc' \
          -d '{"jsonrpc":"2.0","method":"apiinfo.version","params":{},"id":1}' "$url" 2>/dev/null | grep -o '"result":"[^"]*"')
    echo "$url -> ${ver:-нет ответа}"
done

echo
echo "=== PostgreSQL ==="
if command -v docker >/dev/null 2>&1; then
    docker ps --format '{{.Names}}\t{{.Image}}\t{{.Ports}}' 2>/dev/null | grep -i postgres || echo "(контейнеры с postgres не найдены)"
    echo
    echo "Если в колонке портов для БД нет вида 0.0.0.0:5432->5432/tcp, порт не опубликован:"
    echo "десктопное приложение и сборщик не смогут подключиться — контейнер надо пересоздать с  -p 5432:5432."
fi
