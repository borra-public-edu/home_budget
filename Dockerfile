# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_DB_PATH=/app/data/db.sqlite3 \
    DJANGO_DEBUG=0 \
    GUNICORN_WORKERS=3

WORKDIR /app

# Системный пользователь без прав root
RUN addgroup --system app && adduser --system --ingroup app --home /app app

# Зависимости отдельным слоем — кэшируются при изменении кода
COPY requirements.txt .
RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Каталог для SQLite (переживает перезапуск через volume)
RUN mkdir -p /app/data \
    && python manage.py collectstatic --noinput \
    && chown -R app:app /app

USER app

EXPOSE 8000

ENTRYPOINT ["sh", "/app/docker/entrypoint.sh"]
CMD ["sh", "-c", "gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${GUNICORN_WORKERS:-3} --timeout 60"]
