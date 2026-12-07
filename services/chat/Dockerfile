# Czat AI z danymi (etap 6A). Python 3.12, ten sam obraz bazowy co pozostałe usługi. k1: tylko config, katalog, okresy, aliasy;
# serwer HTTP (FastAPI) dochodzi w k6 – do tego czasu obraz sprawdza config (python -m chat.config --check).
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN useradd --system --no-create-home --uid 10006 chat
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src /app/src
RUN chmod -R a+rX /app \
    && install -d -o chat -g chat -m 0750 /var/lib/chat   # licznik limitów chmury (k7); wolumen w k8 przejmuje właściciela
USER chat
CMD ["python", "-m", "chat.config", "--check", "--chat", "/config/chat.yaml", "--devices", "/config/devices.yaml", "--site", "/config/site.yaml"]
