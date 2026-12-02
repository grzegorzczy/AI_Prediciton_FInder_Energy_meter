#!/bin/sh
# Uruchamia testy w izolowanym projekcie Compose `aip-test` (dane w tmpfs, losowe hasła testowe).
# Nie dotyka stosu produkcyjnego ani smartWARE; sprząta tylko projekt aip-test.
# Użycie: sh tests/run-tests.sh [argumenty pytest]   np.  sh tests/run-tests.sh -m "not slow"
set -eu
cd "$(dirname "$0")/.."
. tests/aip-test-lock.sh            # K2R-U2: jeden przebieg aip-test naraz

TEST_POSTGRES_PASSWORD="$(openssl rand -hex 16)"
TEST_MQTT_COLLECTOR_PASSWORD="$(openssl rand -hex 16)"
TEST_MQTT_INGEST_PASSWORD="$(openssl rand -hex 16)"
TEST_MQTT_SIM_PASSWORD="$(openssl rand -hex 16)"
TEST_APP_READER_PASSWORD="$(openssl rand -hex 16)"
TEST_GRAFANA_ADMIN_PASSWORD="$(openssl rand -hex 16)"
TEST_GRAFANA_SECRET_KEY="$(openssl rand -hex 16)"
export TEST_POSTGRES_PASSWORD TEST_MQTT_COLLECTOR_PASSWORD TEST_MQTT_INGEST_PASSWORD TEST_MQTT_SIM_PASSWORD
export TEST_APP_READER_PASSWORD TEST_GRAFANA_ADMIN_PASSWORD TEST_GRAFANA_SECRET_KEY

COMPOSE="docker compose -p aip-test -f docker-compose.test.yml"
# K6R-U2 (E4) / E5-k6: przed sprzątaniem log bazy testowej (restart serwera w trakcie testów – przyczyna do ustalenia)
DB_LOG="${AIP_TEST_DB_LOG:-$HOME/aip-test-db-last.log}"
cleanup() {
    $COMPOSE logs --no-color --timestamps db > "$DB_LOG" 2>&1 || true
    $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

$COMPOSE build pytest
# AIP_SLOW_PANELS=1: także panele „Flota” i „Pompa” na danych z historii symulatora (K6-D4, ok. 10 min)
$COMPOSE run --rm -T -e AIP_SLOW_PANELS="${AIP_SLOW_PANELS:-}" pytest pytest -c /repo/pytest.ini "$@"
