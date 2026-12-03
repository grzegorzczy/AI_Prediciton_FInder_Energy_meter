#!/bin/sh
# Test skryptu docs/ops/sim-fill-gaps.sh (E5-k7a, K5R-U1, K7-U1) na projekcie Compose aip-test, na komputerze (bez sudo).
# Narzędzie historii zastępuje atrapa, która wypisuje to, co narzędzie: blok poleceń odświeżenia z PRAWDZIWEJ funkcji
# simulator.backfill.refresh_statements (zgodność formatu). Dane minut symulatora wpisane SQL-em 10 dni wstecz – poza oknem polityk
# agregatów (7 dni), czyli bez skryptu nigdy by do agregatów nie trafiły.
# Przypadki: obca linia w bloku i obce CALL poza blokiem → kod 3, nic nie wykonane; narzędzie kodem 1 → bez odświeżania;
# --no-refresh → bez odświeżania; odświeżenie tylko części agregatów → kontrola minut, kod 5; pełny przebieg → kod 0 i minuty
# w pump_1m / energy_1m; pomiar: odświeżenie doby licznika (1 s, 6 metryk) w skompresowanym chunku.
# Sprząta tylko projekt aip-test. Użycie: sh tests/ops/fill-gaps-test.sh
set -eu
cd "$(dirname "$0")/../.."
. tests/aip-test-lock.sh            # K2R-U2: jeden przebieg aip-test naraz

for v in TEST_POSTGRES_PASSWORD TEST_MQTT_COLLECTOR_PASSWORD TEST_MQTT_INGEST_PASSWORD TEST_MQTT_SIM_PASSWORD \
         TEST_APP_READER_PASSWORD TEST_GRAFANA_ADMIN_PASSWORD TEST_GRAFANA_SECRET_KEY; do
    eval "export $v=$(openssl rand -hex 16)"
done
COMPOSE="docker compose -p aip-test -f docker-compose.test.yml"
DB=aip-test-db-1
WORK=$(mktemp -d)
FAILS=0

cleanup() {
    $COMPOSE down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$WORK"
}
trap cleanup EXIT

sql() { docker exec "$DB" psql -U postgres -d energy -tA -v ON_ERROR_STOP=1 -c "$1" </dev/null; }
check() {   # check OPIS WARUNEK_SH
    if eval "$2"; then echo "OK   $1"; else echo "BŁĄD $1"; FAILS=$((FAILS + 1)); fi
}

$COMPOSE build -q pytest
$COMPOSE up -d --wait db >/dev/null
$COMPOSE run --rm -T --no-deps -e POSTGRES_DB=energy -e POSTGRES_USER=postgres -e MIGRATIONS_DIR=/repo/db/migrations \
    -e APP_WRITER_PASSWORD="$(openssl rand -hex 16)" -e APP_READER_PASSWORD="$TEST_APP_READER_PASSWORD" \
    pytest python /repo/db/migrate.py 2>&1 | tail -1
sql "INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES
     ('t_pump', 'Pompa testowa', 'zaklad1', 'linia2', 'pump', 'sim', '{}'),
     ('t_meter', 'Licznik testowy', 'zaklad1', 'linia2', 'energy_meter', 'sim', '{}')" >/dev/null

# Minuty symulatora: pompa 5 metryk co 60 s, licznik active_power co 60 s; $1 = początek (wyrażenie SQL), $2 = liczba minut.
minutes() {
    sql "INSERT INTO measurements (time, device_id, metric, value, unit, source)
         SELECT $1 + make_interval(mins => i), 't_pump', m, 1.5, '', 'sim'
         FROM generate_series(0, $2 - 1) i, unnest(ARRAY['vibration_rms','bearing_temperature','motor_current','flow','speed']) m
         UNION ALL SELECT $1 + make_interval(mins => i), 't_meter', 'active_power', 100, 'W', 'sim' FROM generate_series(0, $2 - 1) i" >/dev/null
}
T0="date_trunc('hour', now() - interval '10 days')"
T2="date_trunc('hour', now() - interval '12 days')"
minutes "$T0" 30
minutes "$T2" 10
minutes "date_trunc('minute', now()) - interval '30 minutes'" 10
# Znacznik materializacji przy „teraz”: starszy, niezmaterializowany zakres jest niewidoczny w agregacie (real-time tylko powyżej)
sql "CALL refresh_continuous_aggregate('pump_1m', now() - interval '2 hours', date_trunc('minute', now()) - interval '1 minute')" >/dev/null
sql "CALL refresh_continuous_aggregate('energy_1m', now() - interval '2 hours', date_trunc('minute', now()) - interval '1 minute')" >/dev/null
count() { sql "SELECT count(*) FROM $1 WHERE device_id = '$2' AND bucket >= $3 AND bucket < $3 + interval '1 hour'"; }
iso() { sql "SELECT to_char(($1) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"; }
F0=$(iso "$T0"); F1=$(iso "$T0 + interval '30 minutes'"); G0=$(iso "$T2"); G1=$(iso "$T2 + interval '10 minutes'")
check "warunek wstępny: minuty sprzed 10 dni niewidoczne w agregatach" \
      '[ "$(count pump_1m t_pump "$T0")" = 0 ] && [ "$(count energy_1m t_meter "$T0")" = 0 ]'

# Blok poleceń jak w narzędziu (LOG.info w simulator.backfill.main) – z prawdziwej funkcji refresh_statements.
block() {   # block OD DO [agregaty…] – opcjonalnie tylko wybrane agregaty
    from=$1 to=$2; shift 2
    $COMPOSE run --rm -T --no-deps pytest python - "$from" "$to" "$@" <<'PY'
import sys
from datetime import datetime
from simulator.backfill import refresh_statements
ts = [int(datetime.fromisoformat(a.replace("Z", "+00:00")).timestamp()) for a in sys.argv[1:3]]
only = sys.argv[3:]
print("2026-12-02 10:00:00,000 INFO simulator.backfill odśwież agregaty kontem administratora (psql), w tej kolejności:")
print("\n".join(s for s in refresh_statements(*ts) if not only or any(f"'{v}'" in s for v in only)))
PY
}
block "$F0" "$F1" >"$WORK/block-ok"
block "$G0" "$G1" energy_1m >"$WORK/block-energy-only"
cat >"$WORK/tool.sh" <<'EOF'
#!/bin/sh
# atrapa narzędzia: linia wyniku --fill-gaps, blok z pliku $FAKE_OUT, kod $FAKE_CODE
echo "2026-12-02 10:00:00,000 INFO simulator.backfill uzupełnianie luk: brakujących minut urządzeń przed 0, wysłano 0 wiadomości, po 0"
cat "$FAKE_OUT"
exit "${FAKE_CODE:-0}"
EOF
export FILL_GAPS_TOOL="sh $WORK/tool.sh"
export FILL_GAPS_PSQL="docker exec -i $DB psql -qtA -v ON_ERROR_STOP=1 -U postgres -d energy"

run() {   # run PLIK_BLOKU KOD_NARZĘDZIA [opcje skryptu…] → kod skryptu w $rc, wynik w $WORK/out
    out=$1 code=$2; shift 2
    set +e
    FAKE_OUT=$out FAKE_CODE=$code sh docs/ops/sim-fill-gaps.sh "$@" >"$WORK/out" 2>&1
    rc=$?
    set -e
}
untouched() { [ "$(count pump_1m t_pump "$T0")" = 0 ] && [ "$(count energy_1m t_meter "$T0")" = 0 ] && [ "$(sql "SELECT count(*) FROM devices")" = 2 ]; }

# K7-U1: obca linia w bloku – nic nie wykonane (także poprawne linie przed nią)
{ cat "$WORK/block-ok"; echo "DROP TABLE devices;"; } >"$WORK/block-bad"
run "$WORK/block-bad" 0 --from "$F0" --to "$F1"
check "obca linia w bloku: kod 3, nic nie wykonane" '[ "$rc" = 3 ] && grep -q "DROP TABLE devices" "$WORK/out" && untouched'
# K7-U1: obce CALL poza blokiem (przed linią „odśwież agregaty”)
{ echo "CALL refresh_continuous_aggregate('measurements', '2026-01-01T00:00:00.000Z', '2026-01-02T00:00:00.000Z');"; cat "$WORK/block-ok"; } >"$WORK/block-call"
run "$WORK/block-call" 0 --from "$F0" --to "$F1"
check "obcy agregat w CALL poza blokiem: kod 3, nic nie wykonane" '[ "$rc" = 3 ] && untouched'
# przegląd k7a A1: data spoza ISO 8601 (trafiłaby do zapytań kontroli) – kod 2 przed narzędziem, nic nie wykonane
run "$WORK/block-ok" 0 --from "$F0'; DROP TABLE devices; --" --to "$F1"
check "zła data: kod 2, nic nie wykonane" '[ "$rc" = 2 ] && grep -q "nie jest chwilą ISO 8601" "$WORK/out" && untouched'
run "$WORK/block-ok" 0 --from="$F0" --to "$F1"
check "--from=X: kod 2 z podpowiedzią" '[ "$rc" = 2 ] && grep -q "podaj wartość osobno" "$WORK/out"'
# blok poprawny, ale narzędzie kodem 1 (zostały luki)
run "$WORK/block-ok" 1 --from "$F0" --to "$F1"
check "narzędzie kodem 1: kod 1, bez odświeżania" '[ "$rc" = 1 ] && grep -q "agregatów nie odświeżam" "$WORK/out" && untouched'
# --no-refresh
run "$WORK/block-ok" 0 --from "$F0" --to "$F1" --no-refresh
check "--no-refresh: kod 0, bez odświeżania" '[ "$rc" = 0 ] && grep -q "NIE odświeżone" "$WORK/out" && untouched'
# odświeżenie tylko energy_1m – pompa ma minuty bez wiersza agregatu → kontrola, kod 5
run "$WORK/block-energy-only" 0 --from "$G0" --to "$G1"
check "brak minut w pump_1m po odświeżeniu: kod 5" \
      '[ "$rc" = 5 ] && grep -q "pump_1m – brakujących minut 10" "$WORK/out" && grep -q "energy_1m – brakujących minut 0" "$WORK/out"'
# pełny przebieg
run "$WORK/block-ok" 0 --from "$F0" --to "$F1"
check "pełny przebieg: kod 0, minuty w agregatach" \
      '[ "$rc" = 0 ] && [ "$(count pump_1m t_pump "$T0")" = 30 ] && [ "$(count energy_1m t_meter "$T0")" = 30 ] &&
       grep -q "pump_1m – brakujących minut 0" "$WORK/out" && grep -q "gotowe" "$WORK/out"'
# tylko pompa: kontrola pomija liczniki
run "$WORK/block-ok" 0 --from "$F0" --to "$F1" --devices pump
check "--devices pump: kontrola tylko pump_1m" '[ "$rc" = 0 ] && ! grep -q "energy_1m – brakujących" "$WORK/out"'
sed -n '/odświeżanie agregatów/,$p' "$WORK/out"

# Pomiar (ryzyko z planu k7): doba licznika co 1 s (6 metryk) 9 dni wstecz, chunk skompresowany, potem luka 1 h uzupełniona
# (wstawki do skompresowanego chunka) i odświeżenie agregatów dla tej doby – czas.
D0="date_trunc('day', now() - interval '9 days')"
sql "INSERT INTO measurements (time, device_id, metric, value, unit, source)
     SELECT $D0 + make_interval(secs => s), 't_meter', m, 100, '', 'sim'
     FROM generate_series(0, 86399) s, unnest(ARRAY['active_power','reactive_power','voltage','current','power_factor','energy_import_wh']) m
     WHERE s NOT BETWEEN 36000 AND 39599" >/dev/null
sql "SELECT count(compress_chunk(c, true)) FROM show_chunks('measurements', older_than => now() - interval '8 days') c" >/dev/null
sql "INSERT INTO measurements (time, device_id, metric, value, unit, source)
     SELECT $D0 + make_interval(secs => s), 't_meter', m, 100, '', 'sim'
     FROM generate_series(36000, 39599) s, unnest(ARRAY['active_power','reactive_power','voltage','current','power_factor','energy_import_wh']) m" >/dev/null
H0=$(iso "$D0"); H1=$(iso "$D0 + interval '1 day'")
block "$H0" "$H1" >"$WORK/block-day"
t0=$(date +%s)
run "$WORK/block-day" 0 --from "$H0" --to "$H1" --devices meters
t1=$(date +%s)
n=$(sql "SELECT count(*) FROM energy_1m WHERE device_id = 't_meter' AND bucket >= $D0 AND bucket < $D0 + interval '1 day'")
check "doba licznika w skompresowanym chunku: kod 0, 1440 minut w energy_1m" '[ "$rc" = 0 ] && [ "$n" = 1440 ]'
echo "POMIAR: odświeżenie i kontrola doby licznika (518 400 wierszy, chunk skompresowany): $((t1 - t0)) s"
grep "odświeżono w" "$WORK/out" || true

echo
if [ "$FAILS" -eq 0 ]; then echo "fill-gaps-test: wszystkie przypadki OK"; else echo "fill-gaps-test: błędów $FAILS"; fi
[ "$FAILS" -eq 0 ]
