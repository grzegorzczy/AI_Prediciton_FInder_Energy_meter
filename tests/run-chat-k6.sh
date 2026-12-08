#!/bin/sh
# E6 k6: okno czatu z atrapą modelu na aip-test – do zrzutu osadzenia w Grafanie 13.0.2 (przeglądarka na laptopie).
# Projekt Compose aip-test, profil chat (docker-compose.test.yml): baza w tmpfs → migracje i dane tests/chat/tooldata.py
# (zegar 2.12.2026 10:17:30) → usługa chat (port 18080) i Grafana z GF_PANELS_DISABLE_SANITIZE_HTML=true (port 13000).
# Produkcja bez zmian; bez prawdziwego modelu (A3). Jeden przebieg aip-test naraz (blokada). Koniec: Ctrl+C – sprząta aip-test.
# Hasła testowe losowe, wypisane na końcu startu (tylko ta sesja).
set -eu
cd "$(dirname "$0")/.."
. tests/aip-test-lock.sh

rand() { openssl rand -hex 16; }
TEST_POSTGRES_PASSWORD="$(rand)"; TEST_APP_READER_PASSWORD="$(rand)"
TEST_GRAFANA_ADMIN_PASSWORD="$(rand)"; TEST_GRAFANA_SECRET_KEY="$(rand)"
TEST_APP_CHAT_PASSWORD="$(rand)"; TEST_APP_CHAT_SQL_PASSWORD="$(rand)"; TEST_APP_CHAT_LOG_PASSWORD="$(rand)"
TEST_CHAT_BASIC_PASSWORD="$(rand)"
# Mosquitto nie startuje w tym przebiegu, ale plik Compose wymaga zmiennych
TEST_MQTT_COLLECTOR_PASSWORD="$(rand)"; TEST_MQTT_INGEST_PASSWORD="$(rand)"; TEST_MQTT_SIM_PASSWORD="$(rand)"
export TEST_POSTGRES_PASSWORD TEST_APP_READER_PASSWORD TEST_GRAFANA_ADMIN_PASSWORD TEST_GRAFANA_SECRET_KEY
export TEST_APP_CHAT_PASSWORD TEST_APP_CHAT_SQL_PASSWORD TEST_APP_CHAT_LOG_PASSWORD TEST_CHAT_BASIC_PASSWORD
export TEST_MQTT_COLLECTOR_PASSWORD TEST_MQTT_INGEST_PASSWORD TEST_MQTT_SIM_PASSWORD

COMPOSE="docker compose -p aip-test -f docker-compose.test.yml --profile chat"
DB_LOG_DIR="$HOME/aip-test-db-logs"
DB_LOG="$DB_LOG_DIR/aip-test-db-chat-k6-$(date +%Y%m%d-%H%M%S).log"
cleanup() {
    mkdir -p "$DB_LOG_DIR"
    $COMPOSE logs --no-color --timestamps db > "$DB_LOG" 2>&1 || true
    $COMPOSE logs --no-color --timestamps chat > "${DB_LOG%.log}-chat.log" 2>&1 || true
    echo "logi: $DB_LOG, ${DB_LOG%.log}-chat.log" >&2
    $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM

$COMPOSE build pytest chat
$COMPOSE up -d --wait db
$COMPOSE run --rm --no-deps -T \
    -e APP_WRITER_PASSWORD="$(rand)" -e APP_READER_PASSWORD="$TEST_APP_READER_PASSWORD" -e APP_ANALYTICS_PASSWORD="$(rand)" \
    -e APP_CHAT_PASSWORD="$TEST_APP_CHAT_PASSWORD" -e APP_CHAT_SQL_PASSWORD="$TEST_APP_CHAT_SQL_PASSWORD" \
    -e APP_CHAT_LOG_PASSWORD="$TEST_APP_CHAT_LOG_PASSWORD" -e POSTGRES_DB=energy \
    pytest python tests/chat/k6_setup.py
$COMPOSE up -d --wait chat grafana-chat
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' aip-test-chat-1 aip-test-grafana-chat-1 || true

cat <<EOF

Gotowe (aip-test, profil chat). Z przeglądarki na laptopie:
  Grafana:  http://jumo-ipc:13000/d/aip-czat   login admin / $TEST_GRAFANA_ADMIN_PASSWORD
  Czat:     http://jumo-ipc:18080/              login czat  / $TEST_CHAT_BASIC_PASSWORD
Najpierw otwórz czat w osobnej karcie i zaloguj się (HTTP Basic), potem pulpit „Czat AI” w Grafanie.
Ctrl+C kończy i sprząta projekt aip-test.
EOF
while :; do sleep 3600; done
