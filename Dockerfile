FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# All durable state lives in PostgreSQL (DATABASE_URL), so no volume is needed.
# Render provides $PORT; default to 8080 for local `docker run`.
ENV PORT=8080
EXPOSE 8080

# One worker keeps DB writes simple; threads cover the light concurrency.
CMD ["sh", "-c", "gunicorn -b 0.0.0.0:${PORT:-8080} --workers 1 --threads 4 run:app"]
