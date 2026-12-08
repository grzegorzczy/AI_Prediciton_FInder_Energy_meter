# Czat AI z danymi (etap 6A). Python 3.12, ten sam obraz bazowy co pozostałe usługi.
# k6: okno czatu (FastAPI + uvicorn) na porcie 8080, JEDEN proces (--workers 1 – decyzja 7.12: licznik limitów chmury i rozmowy
# w pamięci procesu; chat.app odmawia startu przy innej liczbie workerów). Sprawdzenie configu bez startu serwera:
#   docker run --rm … python -m chat.config --check --chat /config/chat.yaml --devices /config/devices.yaml --site /config/site.yaml
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN useradd --system --no-create-home --uid 10006 chat
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src /app/src
RUN chmod -R a+rX /app \
    && install -d -o chat -g chat -m 0750 /var/lib/chat   # licznik limitów chmury (k7), pliki CSV i chat.lock (k6); wolumen w k8
USER chat
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"]
CMD ["python", "-m", "chat.app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
