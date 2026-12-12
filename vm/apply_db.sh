#!/usr/bin/env bash
# Устанавливает схему, процедуры, роли и тестовые данные в УЖЕ работающий контейнер PostgreSQL.
#
#   bash apply_db.sh <контейнер> [суперпользователь=postgres] [имя_БД=incidents] [--recreate]
#
# Примеры:
#   bash apply_db.sh my-postgres                 # создаст БД incidents (если нет) и применит db/*.sql
#   bash apply_db.sh my-postgres postgres incidents --recreate    # удалит и создаст БД заново
#
# Внутри официального образа postgres вход суперпользователя по локальному сокету не требует пароля.
# Скрипты выполняются от суперпользователя (для загрузки данных нужны его права).
set -euo pipefail

CONTAINER="${1:?Укажите имя контейнера PostgreSQL (docker ps)}"
SUPERUSER="${2:-postgres}"
DB="${3:-incidents}"
RECREATE="${4:-}"
DIR="$(cd "$(dirname "$0")/../db" && pwd)"
DOCKER="docker"
$DOCKER ps >/dev/null 2>&1 || DOCKER="sudo docker"

psql_in() { $DOCKER exec -i "$CONTAINER" psql -U "$SUPERUSER" -v ON_ERROR_STOP=1 "$@"; }

exists="$($DOCKER exec "$CONTAINER" psql -U "$SUPERUSER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$DB'" || true)"

if [ "$exists" = "1" ] && [ "$RECREATE" = "--recreate" ]; then
    echo "==> Удаляю существующую БД $DB"
    psql_in -d postgres -c "DROP DATABASE \"$DB\" WITH (FORCE)"
    exists=""
fi
if [ "$exists" = "1" ]; then
    echo "БД $DB уже существует. Чтобы установить схему заново, добавьте 4-м аргументом --recreate"
    echo "(все данные в этой БД будут удалены!)."
    exit 1
fi

echo "==> Создаю БД $DB"
psql_in -d postgres -c "CREATE DATABASE \"$DB\""

for f in "$DIR"/0*.sql; do
    echo "==> $(basename "$f")"
    psql_in -d "$DB" -q < "$f" > /dev/null
done

echo "==> Объём данных:"
psql_in -d "$DB" -c "SELECT 'incidents' AS t, count(*) FROM incidents UNION ALL SELECT 'alerts', count(*) FROM alerts UNION ALL SELECT 'incident_history', count(*) FROM incident_history UNION ALL SELECT 'reports', count(*) FROM reports"
echo
echo "Готово. Пароли служебных ролей — учебные (db/04_roles.sql); при необходимости смените:"
echo "  docker exec -i $CONTAINER psql -U $SUPERUSER -c \"ALTER ROLE incident_app PASSWORD '...'\""
