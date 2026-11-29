FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./frontend/
RUN cd frontend && npm ci
COPY frontend/*.js frontend/*.mjs ./frontend/
RUN cd frontend && npm run build

FROM python:3.15-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/data
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 knowledge && useradd --uid 10001 --gid knowledge --no-create-home knowledge \
    && install -d -o knowledge -g knowledge -m 0700 /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN install -d -m 0755 /usr/share/doc/pkaa
COPY --chmod=0644 LICENSE /usr/share/doc/pkaa/LICENSE
COPY scripts/python_notices.py /tmp/python_notices.py
RUN python /tmp/python_notices.py /usr/share/doc/pkaa/PYTHON_NOTICES.txt && rm /tmp/python_notices.py
COPY --chown=10001:10001 app/*.py app/
COPY --chown=10001:10001 app/static/*.css app/static/
COPY --chown=10001:10001 app/templates/*.html app/templates/
COPY --chown=10001:10001 migrations/*.sql migrations/
COPY --chown=10001:10001 integrations/codex/*.json integrations/codex/
COPY --from=frontend --chown=10001:10001 /build/app/static/build/ app/static/build/
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "flask --app app migrate && flask --app app bootstrap && flask --app app recover && exec gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --access-logfile /dev/null 'app:create_app()'"]
