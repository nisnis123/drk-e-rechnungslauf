FROM python:3.11-slim-trixie

RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements.lock.txt ./

RUN pip install --no-cache-dir -r requirements.lock.txt && pip uninstall -y setuptools wheel

COPY . .
ENV PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --user-group --uid 10001 appuser && mkdir -p /app/uploads && chown appuser:appuser /app/uploads
USER appuser

CMD ["sh", "-c", "python -m app.migrate && python -m app.identity_bootstrap && exec uvicorn app.app:app --host 0.0.0.0 --port 8000 --no-access-log"]
