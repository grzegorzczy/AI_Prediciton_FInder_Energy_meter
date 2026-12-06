#!/bin/sh
# Pomiar wydajnosci na roku danych syntetycznych (K6-U4, k7): projekt Compose `aip-test` z baza poza tmpfs.
# Sprzata tylko projekt aip-test (wraz z wolumenem aip_perf_data). Uzycie: sh tests/run-perf.sh [argumenty pytest]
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

COMPOSE="docker compose -p aip-test -f docker-compose.test.yml -f docker-compose.perf.yml"
cleanup() { $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true; }
# AIP_PERF_DAYS=N: krótszy zbiór (szybka próba). AIP_PERF_KEEP=1: baza z rokiem danych zostaje do ręcznych eksperymentów (sprzątanie: docker compose -p aip-test ... down -v)
[ -n "${AIP_PERF_KEEP:-}" ] || trap cleanup EXIT

$COMPOSE build pytest
$COMPOSE run --rm -T -e AIP_PERF_KEEP="${AIP_PERF_KEEP:-}" -e AIP_PERF_DAYS="${AIP_PERF_DAYS:-365}" pytest pytest -c /repo/pytest.ini -s -m perf "$@"
