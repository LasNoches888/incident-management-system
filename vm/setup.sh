#!/usr/bin/env bash
# Полная установка одной командой (запускать на ВМ):
#
#   bash ~/incident-system/vm/setup.sh [папка_с_вашим_docker-compose.yml]
#
# По умолчанию — ~/docker_install_project. Скрипт:
#   1. сохраняет ваш docker-compose.yml как docker-compose.yml.bak и кладёт на его место общий файл
#      (ваши сервисы + сборщик алертов + наполнитель Zabbix; порт базы открывается наружу);
#   2. дописывает демо-правила в alerts.yml (если их там ещё нет);
#   3. запускает всё: docker compose up -d --build;
#   4. создаёт базу incidents и заполняет её (если базы ещё нет).
# Повторный запуск безопасен.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"          # ~/incident-system/vm
ROOT="$(dirname "$HERE")"                      # ~/incident-system
STACK="${1:-$HOME/docker_install_project}"

SUDO=""; [ "$(id -u)" = "0" ] || SUDO="sudo"
DOCKER="$SUDO docker"

[ -f "$STACK/docker-compose.yml" ] || { echo "Не найден $STACK/docker-compose.yml — укажите папку первым аргументом."; exit 1; }
[ -d "$ROOT/db" ] || { echo "Нет папки $ROOT/db — скопируйте её с компьютера (scp -r db ...)."; exit 1; }
[ -d "$ROOT/collector" ] && [ -d "$ROOT/simulator" ] || { echo "Нет папок $ROOT/collector и $ROOT/simulator."; exit 1; }

echo "==> 1/4 Убираю ошибочный демо-стенд incident-system, если он был запущен"
(cd "$HERE" && $DOCKER compose -f docker-compose.yml down -v >/dev/null 2>&1) || true

echo "==> 2/4 Подготавливаю $STACK"
[ -f "$STACK/docker-compose.yml.bak" ] || $SUDO cp "$STACK/docker-compose.yml" "$STACK/docker-compose.yml.bak"
sed "s|__ROOT__|$ROOT|g" "$HERE/existing/docker-compose.single.yml" | $SUDO tee "$STACK/docker-compose.yml" >/dev/null
if [ -f "$STACK/alerts.yml" ]; then
    if grep -q "demo-incident-system" "$STACK/alerts.yml"; then
        echo "    демо-правила в alerts.yml уже есть"
    else
        { printf '\n'; cat "$HERE/existing/demo-rules.yml"; } | $SUDO tee -a "$STACK/alerts.yml" >/dev/null
        echo "    демо-правила добавлены в alerts.yml"
    fi
else
    echo "    ВНИМАНИЕ: $STACK/alerts.yml не найден — демо-правила не добавлены"
fi
grep -q "alerts.yml" "$STACK/prometheus.yml" 2>/dev/null || echo "    ВНИМАНИЕ: в prometheus.yml нет rule_files с alerts.yml — демо-алерты в Prometheus не появятся"

echo "==> 3/4 Запускаю все контейнеры (первая сборка занимает пару минут)"
cd "$STACK"
$DOCKER compose up -d --build

echo "==> 4/4 Создаю базу incidents"
CID="$($DOCKER compose ps -q postgres)"
for _ in $(seq 1 60); do
    $DOCKER exec "$CID" pg_isready -U metrics -q && break
    sleep 2
done
exists="$($DOCKER exec "$CID" psql -U metrics -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'incidents'" || true)"
if [ "$exists" = "1" ]; then
    echo "    база incidents уже есть — оставляю как есть"
else
    bash "$HERE/apply_db.sh" "$CID" metrics incidents
fi
$DOCKER compose restart incident-collector >/dev/null

IP="$(hostname -I | awk '{print $1}')"
echo
echo "Готово."
echo "  Приложение на компьютере: сервер $IP, порт 5432, база incidents, вход head / head123"
echo "  Prometheus: http://$IP:9090/alerts     Zabbix: http://$IP:8080"
echo "  Лог сборщика:  cd $STACK && $DOCKER compose logs -f incident-collector"
