FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

# A non-root user (uid 1000, as some hosts require) that owns /app, where the app writes its SQLite database
RUN useradd --create-home --uid 1000 app

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app . .
RUN chown app:app /app
USER app

EXPOSE 8000

# PORT is 8000 here and in docker-compose; hosts that assign their own (Render, Railway, Koyeb) set it
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips '*'"]
