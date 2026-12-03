#!/bin/sh
# Uzupełnianie luk symulatora JEDNYM poleceniem: narzędzie `simulator.backfill --fill-gaps` (konto app_reader, K5-D1), potem
# odświeżenie agregatów ciągłych kontem administratora w kontenerze bazy i kontrola, że agregaty mają minuty z zakresu
# (E5-k7a, K5R-U1: dawniej narzędzie tylko wypisywało polecenia odświeżenia; luka starsza niż okno polityki – 7 dni agregatów
# minutowych, 30 dni godzinowych – zostawała w agregatach na zawsze, gdy ktoś o nich zapomniał).
#
# Użycie (z katalogu repo na komputerze, bez sudo):
#   sh docs/ops/sim-fill-gaps.sh --from 2026-12-02T09:00:00Z --to 2026-12-02T09:10:00Z [--devices all|meters|pump] [--no-refresh]
# Pozostałe opcje idą do narzędzia bez zmian (np. --chunk-messages, --rate). --no-refresh: tylko narzędzie (noc wgrywania pod
# strażnikiem – odświeżenie po wznowieniu kompresji, runbook).
#
# K7-U1 (review k7): kontem administratora idą WYŁĄCZNIE linie `CALL refresh_continuous_aggregate('<agregat z listy>', '<chwila>',
# '<chwila>');` z wyniku narzędzia. Każda inna linia w bloku poleceń (po linii „odśwież agregaty”) albo jakakolwiek inna linia
# zaczynająca się od CALL = błąd, kod 3 i nic nie jest wykonane. Hasło administratora zostaje w kontenerze bazy (skrypt nie czyta .env).
#
# Kody wyjścia: 0 – luki uzupełnione, agregaty odświeżone i sprawdzone; 1 – narzędzie zakończone kodem 1 (zostały luki albo
# przerwane; bez odświeżania); 2 – błąd argumentów / configu; 3 – nieoczekiwane polecenie w wyniku narzędzia (nic nie wykonane);
# 4 – błąd odświeżania albo zapytania kontroli; 5 – po odświeżeniu w agregatach brakuje minut z zakresu. Inny kod narzędzia
# (np. 125 / 130 z docker compose) przekazywany bez zmian, bez odświeżania.
# Poza liniami CALL konto administratora wykonuje tylko zapytania SELECT kontroli minut (daty po walidacji ISO, przegląd k7a A1).
#
# Zmienne (testy, tests/ops/fill-gaps-test.sh): FILL_GAPS_TOOL – polecenie narzędzia, FILL_GAPS_PSQL – psql administratora
# czytający SQL ze standardowego wejścia (z -qtA i ON_ERROR_STOP).
set -eu
cd "$(dirname "$0")/../.."

TOOL="${FILL_GAPS_TOOL:-docker compose run --rm -T simulator-tools python -m simulator.backfill}"
PSQL="${FILL_GAPS_PSQL:-docker compose exec -T timescaledb sh -c 'psql -qtA -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\"'}"
# Agregaty z simulator.backfill.REFRESH_VIEWS; wzorzec pilnuje test tests/simulator/test_sim_backfill.py (zgodność z narzędziem).
VIEWS="energy_1m|energy_ext_1m|energy_1h|energy_ext_1h|pump_1m"
MOMENT="[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]+)?Z"
PATTERN="^CALL refresh_continuous_aggregate\\('($VIEWS)', '$MOMENT', '$MOMENT'\\);\$"
MARKER="odśwież agregaty kontem administratora"
CHECK_MAX_S=$((2 * 86400))          # kontrola minut tylko dla zakresu do 2 dób (większy – noc wgrywania, kontrola w runbooku)

refresh=1 from="" to="" devices=all prev=""
for a in "$@"; do                    # wartości opcji w osobnych argumentach (--from X), jak w runbooku
    case "$a" in --from=*|--to=*|--devices=*)
        echo "sim-fill-gaps: podaj wartość osobno (np. --from 2026-12-15T21:30:00Z), nie ${a%%=*}=…" >&2; exit 2 ;; esac
    case "$prev" in --from) from=$a ;; --to) to=$a ;; --devices) devices=$a ;; esac
    prev=$a
done
args=""
for a in "$@"; do
    [ "$a" = "--no-refresh" ] && { refresh=0; continue; }
    args="$args '$(printf %s "$a" | sed "s/'/'\\\\''/g")'"
done
if [ -z "$from" ] || [ -z "$to" ]; then
    echo "sim-fill-gaps: podaj --from i --to (ISO 8601 ze strefą, pełne minuty)" >&2
    exit 2
fi
# Przegląd k7a A1: daty trafiają do zapytań kontroli (konto administratora) – tylko ścisła postać ISO 8601 ze strefą
ISO="^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?(Z|[+-][0-9]{2}:?[0-9]{2})\$"
for v in "$from" "$to"; do
    if [ "$(printf '%s' "$v" | wc -l)" -ne 0 ] || ! printf '%s' "$v" | grep -Eq "$ISO"; then
        echo "sim-fill-gaps: '$v' nie jest chwilą ISO 8601 ze strefą (np. 2026-12-15T21:30:00Z)" >&2
        exit 2
    fi
done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "sim-fill-gaps: narzędzie --fill-gaps $from – $to ($devices)"
set +e
eval "$TOOL $args --fill-gaps" >"$work/tool.log" 2>&1
code=$?
set -e
cat "$work/tool.log"
if [ "$code" -ne 0 ]; then
    echo "sim-fill-gaps: narzędzie zakończone kodem $code – agregatów nie odświeżam" >&2
    exit "$code"
fi
if [ "$refresh" -eq 0 ]; then
    echo "sim-fill-gaps: --no-refresh – agregaty NIE odświeżone (polecenia wyżej; runbook: po wznowieniu kompresji)"
    exit 0
fi

# Blok poleceń: wszystko po linii z MARKER; do tego każda linia zaczynająca się od CALL w całym wyniku.
awk -v m="$MARKER" 'found && NF { print } index($0, m) { found = 1 }' "$work/tool.log" >"$work/block"
grep '^CALL' "$work/tool.log" >>"$work/block" || true
sort -u "$work/block" >"$work/candidates"
if [ ! -s "$work/candidates" ]; then
    echo "sim-fill-gaps: w wyniku narzędzia brak poleceń odświeżenia – nic nie wykonane" >&2
    exit 3
fi
if grep -Evq "$PATTERN" "$work/candidates"; then
    echo "sim-fill-gaps: nieoczekiwane linie w bloku poleceń – NIC nie wykonane (K7-U1):" >&2
    grep -Ev "$PATTERN" "$work/candidates" >&2
    exit 3
fi
# Kolejność z narzędzia (minutowe przed godzinowymi, pompa na końcu), bez powtórzeń.
grep -E "$PATTERN" "$work/tool.log" | awk '!seen[$0]++' >"$work/refresh.sql"
echo "sim-fill-gaps: odświeżanie agregatów ($(wc -l <"$work/refresh.sql") poleceń)"
t0=$(date +%s)
if ! eval "$PSQL" <"$work/refresh.sql"; then
    echo "sim-fill-gaps: błąd odświeżania agregatów" >&2
    exit 4
fi
echo "sim-fill-gaps: odświeżono w $(( $(date +%s) - t0 )) s"

span=$(( $(date -d "$to" +%s) - $(date -d "$from" +%s) ))
if [ "$span" -gt "$CHECK_MAX_S" ]; then
    echo "sim-fill-gaps: zakres > 2 doby – kontrola minut w agregatach pominięta (runbook: kontrola po nocy wgrywania)"
    exit 0
fi
pump="vibration_rms', 'bearing_temperature', 'motor_current', 'flow', 'speed"
missing() {   # $1 agregat, $2 rodzaj urządzeń, $3 metryki: minuty (urządzenie × minuta) symulatora z measurements bez wiersza agregatu
    printf "%s\n" "SELECT count(*) FROM (SELECT DISTINCT m.device_id, time_bucket('1 minute', m.time) AS b FROM measurements m
        JOIN devices d ON d.device_id = m.device_id WHERE d.source = 'sim' AND d.kind = '$2' AND m.metric IN ('$3')
        AND m.time >= '$from' AND m.time < '$to') x LEFT JOIN $1 a ON a.device_id = x.device_id AND a.bucket = x.b
        WHERE a.bucket IS NULL;" | eval "$PSQL"
}
fail_check() { echo "sim-fill-gaps: błąd zapytania kontroli minut" >&2; exit 4; }
num() { case "$1" in ''|*[!0-9]*) fail_check ;; esac; }       # pusta albo nieliczbowa odpowiedź psql – też kod 4
lost=0
if [ "$devices" != "meters" ]; then n=$(missing pump_1m pump "$pump") || fail_check; num "$n"; echo "sim-fill-gaps: pump_1m – brakujących minut $n"; lost=$((lost + n)); fi
if [ "$devices" != "pump" ]; then n=$(missing energy_1m energy_meter active_power) || fail_check; num "$n"; echo "sim-fill-gaps: energy_1m – brakujących minut $n"; lost=$((lost + n)); fi
if [ "$lost" -ne 0 ]; then
    echo "sim-fill-gaps: po odświeżeniu w agregatach brakuje $lost minut z zakresu" >&2
    exit 5
fi
echo "sim-fill-gaps: gotowe – luki uzupełnione, agregaty odświeżone i sprawdzone"
