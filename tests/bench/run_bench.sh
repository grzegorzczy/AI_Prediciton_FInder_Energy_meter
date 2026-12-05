#!/bin/sh
# E6 pomiar wstępny: dyrygent nocy (e6-pomiary-wstepne-plan.md rozdz. 4 + uwagi U1–U6). Bez sudo; produkcji nie zmienia.
# Uruchomienie (z ~/ai-predykcja-dev, odłączone od ssh):
#   setsid nohup sh tests/bench/run_bench.sh --until 00:45 --temp-limit <C z B0> [--cpuset 1,2,3] [--smartware URL] \
#     </dev/null >/dev/null 2>&1 &
# --temp-limit obowiązkowy (próg S4 odczytany w B0, 60–105 °C; U5). Bez --cpuset wariant W3 jest pomijany (rdzenie z
# `lscpu -e` w B0, bez zgadywania). Opcje: --models "m1 m2 …" (domyślnie 4 z D7), --embed-models "…",
# --c-variant W1|W2|W3 (domyślnie W2), --baseline-min 30 --final-min 15 --c-min 15 (skrócone tylko do próby).
# Log od pierwszej linii: ~/aip-bench/run-<run>.log (także błędy argumentów).
# Fazy: linia bazowa → A → B → SQL / wątek / dokumenty / embeddingi → C → linia końcowa → impact_report.sql.
# Czas: C i linia końcowa mieszczą się przed --until (jak w planie: C, linia końcowa, twardy koniec). Części opcjonalne
# startują tylko, gdy ich szacowany czas mieści się przed rezerwą; pomijane w kolejności: dokumenty/embeddingi → wątek →
# SQL → B. Twardy koniec --until: Ollama zatrzymana niezależnie od stanu.
# Plik ~/aip-bench/STOP (sonda S1–S3 albo twardy koniec) kończy obciążenie i blokuje ponowny start Ollamy; linia końcowa
# i raport i tak się wykonują (powrót do normy). S1–S3 w linii bazowej = pomiar nieważny (U1). Po S4 (plik S4_SEEN) dalej
# tylko W2/W3 (M6); pauza S4 dłuższa niż rezerwa czasu kończy fazę.
# RAM przy dwóch modelach (M4 pkt 4): najlepszy model czatu + każdy model embeddingów (układ 6B: czat i wyszukiwanie naraz).
set -u
export LC_ALL=C
cd "$(dirname "$0")/../.."

OUT=${BENCH_OUT:-$HOME/aip-bench}
RUN=$(date +%Y%m%d-%H%M)
mkdir -p "$OUT"
exec >>"$OUT/run-$RUN.log" 2>&1
say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }
WATCHDOG=""; PROBE=""; GUARD=""
die() {
    say "BŁĄD: $*"
    [ -n "$WATCHDOG" ] && kill "$WATCHDOG" 2>/dev/null
    [ -n "$GUARD" ] && kill "$GUARD" 2>/dev/null
    [ -n "$PROBE" ] && { touch "$OUT/PROBE_END"; kill "$PROBE" 2>/dev/null; }
    exit 1
}

UNTIL=00:45; CPUSET=""; TEMP_LIMIT=""; SMARTWARE=""; C_VARIANT=W2
MODELS="qwen2.5:3b llama3.2:3b gemma3:4b qwen3.5:4b"
EMBED_MODELS="bge-m3 qwen3-embedding:0.6b embeddinggemma nomic-embed-text"
BASELINE_MIN=30; FINAL_MIN=15; C_MIN=15
say "polecenie: $0 $*"
while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || die "brak wartości dla $1"
    case "$1" in
        --until) UNTIL=$2 ;;
        --cpuset) CPUSET=$2 ;;
        --temp-limit) TEMP_LIMIT=$2 ;;
        --smartware) SMARTWARE=$2 ;;
        --models) MODELS=$2 ;;
        --embed-models) EMBED_MODELS=$2 ;;
        --c-variant) C_VARIANT=$2 ;;
        --baseline-min) BASELINE_MIN=$2 ;;
        --final-min) FINAL_MIN=$2 ;;
        --c-min) C_MIN=$2 ;;
        *) die "nieznany argument: $1" ;;
    esac
    shift 2
done

export BENCH_OUT="$OUT" BENCH_UID="$(id -u)" BENCH_GID="$(id -g)"
BASE="docker compose -p aip-bench -f docker-compose.bench.yml"
OLLAMA=aip-bench-ollama-1
RESULTS=/out/results-$RUN.csv            # ścieżka w kontenerze bench
PHASES="$OUT/phases-$RUN.csv"

grep -q '^ *image: ollama/ollama:[^@ ]*@sha256:[0-9a-f]\{64\}' docker-compose.bench.yml \
    || die "obraz Ollamy nieprzypięty digestem (B0) – nie startuję"
case "$TEMP_LIMIT" in ''|*[!0-9]*) die "--temp-limit wymagany (liczba całkowita °C z B0)" ;; esac
[ "$TEMP_LIMIT" -ge 60 ] && [ "$TEMP_LIMIT" -le 105 ] || die "--temp-limit $TEMP_LIMIT poza 60–105 °C"
[ -e "$OUT/STOP" ] && die "istnieje $OUT/STOP z poprzedniego przebiegu – przejrzyj i usuń ręcznie"
rm -f "$OUT/PAUSE" "$OUT/S4_SEEN"

END=$(date -d "$UNTIL" +%s) || die "--until $UNTIL"
[ "$END" -le "$(date +%s)" ] && END=$(date -d "tomorrow $UNTIL" +%s)
C_END=$(( END - FINAL_MIN * 60 ))        # C kończy się przed linią końcową, ta przed twardym końcem
RESERVE=$(( (C_MIN + FINAL_MIN + 2) * 60 ))
[ $(( END - $(date +%s) )) -ge $(( BASELINE_MIN * 60 + RESERVE )) ] \
    || die "za mało czasu do --until $UNTIL: linia bazowa + C + linia końcowa się nie mieszczą"

set -- $($BASE --profile client run --rm -T bench --mode ids)
PLC=${1:-}; LINK=${2:-}; METERS=${3:-}
[ -n "$PLC" ] && [ -n "$LINK" ] && [ -n "$METERS" ] || die "bench --mode ids: brak id PLC, metryki łącza albo licznika"
say "start run=$RUN until=$UNTIL plc=$PLC link=$LINK meters=$METERS models=$MODELS temp_limit=$TEMP_LIMIT cpuset=${CPUSET:-brak}"

stopped() { [ -e "$OUT/STOP" ]; }
left() { echo $(( END - RESERVE - $(date +%s) )); }   # sekundy do granicy części opcjonalnych
fits() { [ "$(left)" -ge "$1" ] && ! stopped; }        # fits <szacowany czas bloku w s>
cpu_temp() {     # jak w sondzie: x86_pkg_temp, inaczej maksimum coretemp (U5)
    for z in /sys/class/thermal/thermal_zone*; do
        [ "$(cat "$z/type" 2>/dev/null)" = x86_pkg_temp ] && { awk '{ printf "%.1f", $1 / 1000 }' "$z/temp"; return; }
    done
    for h in /sys/class/hwmon/hwmon*; do
        [ "$(cat "$h/name" 2>/dev/null)" = coretemp ] && { cat "$h"/temp*_input | sort -n | tail -1 | awk '{ printf "%.1f", $1 / 1000 }'; return; }
    done
}
PH_START=""; PH_NAME=""; PH_LABEL=""; PH_TEMP=""
[ -f "$PHASES" ] || echo "run;phase;label;start_utc;end_utc;temp_start_c;note" > "$PHASES"
phase_begin() { PH_NAME=$1; PH_LABEL=$2; PH_START=$(date -u +%Y-%m-%dT%H:%M:%SZ); PH_TEMP=$(cpu_temp); say "faza $1 $2 (CPU $PH_TEMP °C)"; }
phase_end() { echo "$RUN;$PH_NAME;$PH_LABEL;$PH_START;$(date -u +%Y-%m-%dT%H:%M:%SZ);$PH_TEMP;${1:-}" >> "$PHASES"; }
wait_min() {     # czeka N minut; przerywa przy STOP, gdy $2 = stop-aware
    t=$(( $(date +%s) + $1 * 60 ))
    while [ "$(date +%s)" -lt "$t" ]; do
        [ "${2:-}" = stop-aware ] && stopped && return
        sleep 10
    done
}
wait_pause() {   # S4: czeka na zdjęcie PAUSE; false przy STOP albo gdy skończył się czas części opcjonalnych
    while [ -e "$OUT/PAUSE" ]; do
        stopped && return 1
        [ "$(left)" -le 0 ] && { say "pauza S4 do granicy czasu – koniec części opcjonalnych"; return 1; }
        sleep 10
    done
    ! stopped
}

# --- warianty CPU (M2) --------------------------------------------------------------------------------------------------------
VARIANT=""; NUM_THREAD=4
variant() {      # W1 cpus 4 / W2 cpus 3 / W3 cpuset (3 rdzenie) – zmiana = up -d --force-recreate ollama (tylko aip-bench)
    stopped && { say "STOP – Ollama nie startuje ponownie"; return 1; }
    v=$1
    [ "$v" = W1 ] && [ -e "$OUT/S4_SEEN" ] && { say "S4 było – zamiast W1 wariant W2"; v=W2; }
    [ "$v" = "$VARIANT" ] && return 0
    files="-f docker-compose.bench.yml"
    case "$v" in
        W1) export BENCH_CPUS=4; NUM_THREAD=4 ;;
        W2) export BENCH_CPUS=3; NUM_THREAD=3 ;;
        W3) [ -n "$CPUSET" ] || { say "W3 pominięty: brak --cpuset"; return 1; }
            export BENCH_CPUS=3 BENCH_CPUSET="$CPUSET"; NUM_THREAD=3; files="$files -f docker-compose.bench-cpuset.yml" ;;
        *) say "nieznany wariant $v"; return 1 ;;
    esac
    docker compose -p aip-bench $files up -d --force-recreate ollama || { say "up ollama $v nieudane"; VARIANT=""; return 1; }
    stopped && { say "STOP w trakcie startu – Ollama zatrzymana"; $BASE stop ollama; VARIANT=""; return 1; }   # wyścig z sondą
    i=0
    until timeout 10 docker exec "$OLLAMA" ollama list >/dev/null 2>&1; do
        i=$((i + 1)); [ $i -gt 30 ] && { say "Ollama $v nie odpowiada"; VARIANT=""; return 1; }; sleep 2
    done
    VARIANT=$v; say "wariant $v (cpus=$BENCH_CPUS${CPUSET:+, cpuset=$CPUSET w W3}, num_thread=$NUM_THREAD)"
}
has_model() { timeout 20 docker exec "$OLLAMA" ollama list 2>/dev/null | awk 'NR > 1 { print $1 }' | grep -qx -e "$1" -e "$1:latest"; }
bench() {        # bench <faza> <model> <argumenty llm_bench.py>
    ph=$1; m=$2; shift 2
    $BASE --profile client run --rm -T bench --run "$RUN" --phase "$ph" --variant "$VARIANT" --model "$m" \
        --num-thread "$NUM_THREAD" --out "$RESULTS" "$@" || say "bench $ph $m $* – kod $?"
}
summ() { $BASE --profile client run --rm -T --entrypoint python bench /bench/summarize.py --run "$RUN" "$@"; }

# --- sonda (kończy się sama 10 min po twardym końcu, gdyby dyrygent zginął) -----------------------------------------------------
rm -f "$OUT/PROBE_END"
sh tests/bench/impact_probe.sh --run "$RUN" --plc "$PLC" --link "$LINK" --temp-limit "$TEMP_LIMIT" \
    --until "$(date -d "@$((END + 600))" +%H:%M)" ${SMARTWARE:+--smartware "$SMARTWARE"} &
PROBE=$!
sleep 5; kill -0 "$PROBE" 2>/dev/null || die "sonda nie wystartowała"
# Strażnik: sonda zginęła → STOP i Ollama zatrzymana (bez sondy nie ma S1–S3)
( while kill -0 "$PROBE" 2>/dev/null; do sleep 5; done
  [ -e "$OUT/PROBE_END" ] && exit 0
  say "sonda nie działa – STOP"; [ -e "$OUT/STOP" ] || echo "sonda nie działa" > "$OUT/STOP"; $BASE stop ollama ) &
GUARD=$!

# Twardy koniec: niezależnie od stanu Ollama zatrzymana o --until
( sleep $(( END - $(date +%s) )); say "twardy koniec $UNTIL"; [ -e "$OUT/STOP" ] || echo "twardy koniec $UNTIL" > "$OUT/STOP"
  $BASE stop ollama ) &
WATCHDOG=$!
STATUS=ok

# --- 1. linia bazowa ----------------------------------------------------------------------------------------------------------
$BASE stop ollama >/dev/null 2>&1
phase_begin baseline ollama-stopped; wait_min "$BASELINE_MIN" stop-aware; phase_end
if stopped; then STATUS="NIEWAŻNY: S1–S3 w linii bazowej ($(cat "$OUT/STOP"))"; say "$STATUS"; fi

# --- 2. faza A: każdy model, W1, num_ctx 8192 (ok. 15 min na model z przerwą) -------------------------------------------------
run_a() {
    for m in $MODELS; do
        fits 900 || { say "A: brak czasu albo STOP – pomijam $m i dalsze"; return; }
        wait_pause || return
        variant W1 || return              # po S4: W2 (M6)
        has_model "$m" || { say "A: brak modelu $m (U6) – pominięty, bez podmiany"; continue; }
        phase_begin A "$m"
        bench A "$m" --mode router --cold --repeat 2 --num-ctx 8192
        bench A "$m" --mode concurrent --num-ctx 8192
        bench A "$m" --mode unload
        phase_end "$VARIANT"
        wait_min 3 stop-aware
    done
}
stopped || run_a

# --- 3. faza B: 2 najlepsze z A × W2 i W3; lepszy dodatkowo num_ctx 4096 (ok. 7 min na przebieg) ------------------------------
BEST=""; stopped || BEST=$(summ --pick 2 2>/dev/null)
TOP=$(echo "$BEST" | awk '{ print $1 }')
say "najlepsze z A: ${BEST:-brak}"
run_b() {
    for v in W2 W3; do
        for m in $BEST; do
            fits 420 || { say "B: brak czasu albo STOP – pomijam resztę B"; return; }
            wait_pause || return
            variant "$v" || continue
            phase_begin B "$m/$v"; bench B "$m" --mode router --repeat 1 --num-ctx 8192; bench B "$m" --mode unload; phase_end "$v"
        done
    done
    if [ "$(summ --ctx-fits "$TOP" 2>/dev/null)" = yes ] && fits 420 && wait_pause && variant W2; then
        phase_begin B "$TOP/W2/ctx4096"; bench B "$TOP" --mode router --repeat 1 --num-ctx 4096; bench B "$TOP" --mode unload
        phase_end W2
    fi
}
[ -n "$BEST" ] && run_b

# --- 4. SQL, wątek, dokumenty, embeddingi (najlepszy model) -------------------------------------------------------------------
if [ -n "$TOP" ] && ! stopped && { variant "$C_VARIANT" || variant W2; }; then
    if fits 240; then phase_begin S "$TOP/sql"; bench S "$TOP" --mode sql --num-ctx 8192; phase_end "$VARIANT"
    else say "SQL pominięty (czas/STOP)"; fi
    if fits 180; then phase_begin T "$TOP/thread"; bench T "$TOP" --mode thread --num-ctx 8192; phase_end "$VARIANT"
    else say "wątek pominięty (czas/STOP)"; fi
    if fits 900; then
        phase_begin D "$TOP/docs"; bench D "$TOP" --mode docs --num-ctx 4096; phase_end "$VARIANT"
        export BENCH_MAX_LOADED=2; VARIANT=""
        if variant "$C_VARIANT" || variant W2; then
            for e in $EMBED_MODELS; do
                fits 150 || { say "embeddingi: brak czasu albo STOP – pomijam $e i dalsze"; break; }
                has_model "$e" || { say "embeddingi: brak modelu $e (U6) – pominięty"; continue; }
                phase_begin E "$e+$TOP"
                bench E "$TOP" --mode router --limit 1 --num-ctx 8192     # model czatu w pamięci obok embeddera
                bench E "$e" --mode embed
                bench E "$e" --mode unload
                phase_end "$VARIANT"
            done
        fi
        export BENCH_MAX_LOADED=1; VARIANT=""
    else say "dokumenty i embeddingi pominięte (czas/STOP)"; fi
fi

# --- 5. faza C: obciążenie ciągłe, zawsze (gdy jest model i nie było STOP) ---------------------------------------------------
if [ -n "$TOP" ] && ! stopped && { variant "$C_VARIANT" || variant W2; }; then
    mins=$(( (C_END - $(date +%s)) / 60 - 1 )); [ "$mins" -gt "$C_MIN" ] && mins=$C_MIN
    if [ "$mins" -ge 1 ]; then
        [ "$mins" -lt "$C_MIN" ] && say "C skrócone do $mins min (czas)"
        phase_begin C "$TOP/$VARIANT"; bench C "$TOP" --mode soak --minutes "$mins" --num-ctx 8192; phase_end "${mins} min"
    else say "C pominięte: brak czasu przed linią końcową"; fi
fi

# --- 6. linia końcowa ---------------------------------------------------------------------------------------------------------
$BASE stop ollama >/dev/null 2>&1
kill "$WATCHDOG" 2>/dev/null
phase_begin final ollama-stopped; wait_min "$FINAL_MIN"; phase_end
kill "$GUARD" 2>/dev/null
touch "$OUT/PROBE_END"; sleep 6; kill "$PROBE" 2>/dev/null

# --- 7. raport wpływu z bazy (tylko SELECT, app_reader) -----------------------------------------------------------------------
REPORT="$OUT/impact-$RUN.csv"
echo "phase;item;value" > "$REPORT"
tail -n +2 "$PHASES" | grep "^$RUN;" | while IFS=';' read -r r ph label from to temp note; do
    timeout 90 docker exec -i aip-timescaledb psql -U app_reader -d energy -X -q -At -F ';' \
        -v phase="$ph:$label" -v from="$from" -v to="$to" -v plc="$PLC" -v link="$LINK" -v meters="$METERS" \
        < tests/bench/impact_report.sql >> "$REPORT" || say "impact_report $ph $label – kod $?"
done
[ -e "$OUT/STOP" ] && [ "$STATUS" = ok ] && STATUS="przerwany: $(cat "$OUT/STOP")"
say "KONIEC run=$RUN status=$STATUS wyniki=$OUT (results-$RUN.csv, probe-$RUN.csv, phases-$RUN.csv, impact-$RUN.csv)"
