#!/bin/sh
# E6 B0: pobieranie obrazu Ollamy i modeli PO KOLEI, z przerwaniem przez sondę (e6-pomiary-wstepne-plan.md, uwagi U2 i U6).
# Pobieranie idzie tym samym łączem enp2s0 co Modbus TCP, więc przez cały czas działa impact_probe.sh (S1–S3):
#   1. setsid nohup sh tests/bench/impact_probe.sh --run b0 </dev/null >/dev/null 2>&1 &   # sonda odłączona od ssh
#   2. po ≥ 10 min (odniesienie bez pobierania – skrypt to sprawdza):
#      sh tests/bench/pull_models.sh --image ollama/ollama:<tag>      # tylko obraz → digest do docker-compose.bench.yml
#   3. docker compose -p aip-bench -f docker-compose.bench.yml up -d ollama   (po commicie z digestem)
#   4. sh tests/bench/pull_models.sh                         # modele z D7 + embeddingi, po kolei
#   5. touch ~/aip-bench/PROBE_END                           # koniec sondy
# Przed każdą pozycją i co 2 s w trakcie sprawdza ~/aip-bench/STOP i to, czy sonda żyje: przy STOP albo martwej sondzie
# przerywa bieżące pobieranie i kończy (kod 3); dokończenie po 22:00 tego samego dnia (U2).
# Brakujący tag (U6): pomija, zapisuje „brak tagu”, bez podmiany. Wynik: ~/aip-bench/pulls.csv.
set -u
export LC_ALL=C
cd "$(dirname "$0")/../.."

OUT=${BENCH_OUT:-$HOME/aip-bench}
OLLAMA=aip-bench-ollama-1
CSV="$OUT/pulls.csv"
REFERENCE_S=${PULL_REFERENCE_S:-600}
DEFAULT_MODELS="qwen2.5:3b llama3.2:3b gemma3:4b qwen3.5:4b bge-m3 qwen3-embedding:0.6b embeddinggemma nomic-embed-text"
IMAGE=""
if [ "${1:-}" = --image ]; then IMAGE=${2:?podaj obraz, np. ollama/ollama:<tag>}; shift 2; fi
MODELS=${*:-$DEFAULT_MODELS}
mkdir -p "$OUT"
[ -f "$CSV" ] || echo "ts_utc;item;result;seconds;detail" > "$CSV"

record() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ);$1;$2;$3;$4" >> "$CSV"; echo "$1: $2 ($3 s) $4"; }
probe_alive() { [ -e "$OUT/probe.pid" ] && kill -0 "$(cat "$OUT/probe.pid")" 2>/dev/null; }
halt_reason() {  # pusty = można pobierać
    if [ -e "$OUT/STOP" ]; then cat "$OUT/STOP"; elif ! probe_alive; then echo "sonda nie działa (U2)"; fi
}

# run_cut <plik wyjścia> <polecenie…>: w tle; przy STOP albo martwej sondzie zabija i zwraca 130. Zabicie klienta
# `docker exec` nie kończy `ollama pull` w kontenerze, więc dodatkowo zatrzymuje Ollamę (tylko aip-bench).
run_cut() {
    logf=$1; shift
    "$@" >"$logf" 2>&1 &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        if [ -n "$(halt_reason)" ]; then
            kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
            timeout 120 docker compose -p aip-bench -f docker-compose.bench.yml stop ollama >/dev/null 2>&1
            return 130
        fi
        sleep 2
    done
    wait "$pid"
}

reason=$(halt_reason)
[ -n "$reason" ] && { echo "nie pobieram: $reason" >&2; exit 3; }
started=$(cat "$OUT/probe.start" 2>/dev/null || echo 0)
ref=$(( $(date +%s) - started ))
[ "$ref" -ge "$REFERENCE_S" ] || { echo "sonda działa dopiero $ref s – odniesienie bez pobierania ≥ $REFERENCE_S s (U2)" >&2; exit 2; }
TMP="$OUT/pull-last.log"

if [ -n "$IMAGE" ]; then
    t0=$(date +%s)
    run_cut "$TMP" docker pull "$IMAGE"; rc=$?
    s=$(( $(date +%s) - t0 ))
    if [ "$rc" -eq 130 ]; then record "$IMAGE" "przerwane" "$s" "$(halt_reason)"; exit 3; fi
    if [ "$rc" -ne 0 ]; then record "$IMAGE" "błąd $rc" "$s" "$(tail -1 "$TMP" | tr ';' ',')"; exit 1; fi
    record "$IMAGE" ok "$s" "$(docker image inspect -f '{{index .RepoDigests 0}} {{.Size}}' "$IMAGE")"
    exit 0
fi

timeout 20 docker exec "$OLLAMA" ollama list >/dev/null 2>&1 || { echo "Ollama (aip-bench) nie działa – up -d ollama" >&2; exit 2; }
for m in $MODELS; do
    reason=$(halt_reason)
    [ -n "$reason" ] && { record "$m" "nie rozpoczęte" 0 "$reason"; exit 3; }
    t0=$(date +%s)
    run_cut "$TMP" docker exec "$OLLAMA" ollama pull "$m"; rc=$?
    s=$(( $(date +%s) - t0 ))
    reason=$(halt_reason)
    if [ "$rc" -eq 130 ] || { [ "$rc" -ne 0 ] && [ -n "$reason" ]; }; then record "$m" "przerwane" "$s" "$reason"; exit 3; fi
    if [ "$rc" -ne 0 ]; then
        if grep -qi -e "file does not exist" -e "not found" -e "manifest unknown" "$TMP"; then
            record "$m" "brak tagu (U6) – pominięty" "$s" ""
        else
            record "$m" "błąd $rc" "$s" "$(tail -1 "$TMP" | tr ';' ',')"
        fi
        continue
    fi
    size=$(timeout 20 docker exec "$OLLAMA" ollama list | awk -v m="$m" '$1 == m || $1 == m ":latest" { print $3 $4 }')
    record "$m" ok "$s" "$size"
done
