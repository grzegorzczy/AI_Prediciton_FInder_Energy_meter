# Analytics (etap 4, E4-k3): stany, kategorie czasu, taryfa i koszt zmienny netto na minutę. Python 3.12, obraz jak ingest.
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN useradd --system --no-create-home --uid 10005 analytics
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src /app/src
RUN chmod -R a+rX /app
USER analytics
CMD ["python", "-m", "analytics.main", "loop"]
