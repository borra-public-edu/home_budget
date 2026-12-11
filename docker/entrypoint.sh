#!/bin/sh
# Точка входа контейнера: применяет миграции и запускает команду.
set -e

DB_PATH="${DJANGO_DB_PATH:-/app/data/db.sqlite3}"
mkdir -p "$(dirname "$DB_PATH")"

python manage.py migrate --noinput

exec "$@"
