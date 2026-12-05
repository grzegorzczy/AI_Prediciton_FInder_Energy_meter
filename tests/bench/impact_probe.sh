#!/bin/sh
# E6 pomiar wstępny: sonda wpływu na hoście (e6-pomiary-wstepne-plan.md rozdz. 2 i 5, uwagi U1–U5). Bez sudo, tylko odczyt:
# sysfs, /proc, pliki cgroup, docker inspect/stats/logs i jedno SELECT kontem app_reader co 5 s. Produkcji nie zmienia.
#
# Użycie (z katalogu repo, np. ~/ai-predykcja-dev; samodzielnie zawsze odłączona od ssh, żeby zerwanie sesji jej nie zabiło):
#   setsid nohup sh tests/bench/impact_probe.sh [--run ETYKIETA] [--plc ID --link METRYKA] [--temp-limit C]
#                                  [--smartware URL] [--until HH:MM] </dev/null >/dev/null 2>&1 &
#   Bez --plc/--link: id PLC i nazwa metryki łącza z config/devices.yaml (klient `bench --mode ids`, zasada 3).
#   Kończy się: plikiem ~/aip-bench/PROBE_END, sygnałem (kill `cat ~/aip-bench/probe.pid`) albo o --until.
#
# Wyniki w ~/aip-bench (BENCH_OUT): probe-<run>.csv (co 5 s), stats-<run>.csv (docker stats co 10 s),
# smartware-<run>.csv (co 5 min, gdy --smartware), probe-<run>.log (zdarzenia); probe.pid, probe.start (czas startu, U2).
# query_ms = czas całego `docker exec … psql` (z narzutem docker exec i połączenia), nie sam czas SQL (U3); to samo
# zapytanie działa w linii bazowej, więc porównanie faz jest uczciwe.
#
# Kryteria (rozdz. 5 + U1, U3–U5):
#   S1 wiek ostatniego link_status > 5 s dłużej niż 30 s, odstęp między kolejnymi link_status > 5 s, albo 30 s samych
#      nieudanych zapytań (brak wiedzy o łączu)
#   S2 restart / unhealthy / zatrzymanie / OOMKilled / nowy oom_kill w cgroup kontenera produkcji aip-* (bez aip-bench-*,
#      aip-test-*), segfault bazy w `docker logs aip-timescaledb` ("terminated by signal", U4; co 60 s)
#   S3 MemAvailable < 2048 MiB
#   → plik STOP (z powodem) + docker compose -p aip-bench stop; raz, sonda mierzy dalej (powrót do normy).
#   S4 temperatura CPU ≥ próg → plik PAUSE (+ S4_SEEN), zdjęcie PAUSE po spadku o 5 °C. Próg: --temp-limit, inaczej punkt
#      `passive` strefy x86_pkg_temp, inaczej coretemp temp1_crit − 10 °C (U5). Próg spoza 60–105 °C (np. 0 albo −274 przy
#      niezaprogramowanym trip point) jest odrzucany; bez ważnego progu S4 nieaktywne (log).
# Każde wywołanie docker/psql ma `timeout` – zawieszony demon nie zatrzyma sondy (S2/S3 dalej działają).
# Zmienne tylko do testów: PROBE_TICK_S (5), PROBE_S1_S (30), THERMAL_DIR, HWMON_DIR, MEMINFO.
set -u
export LC_ALL=C
cd "$(dirname "$0")/../.."

OUT=${BENCH_OUT:-$HOME/aip-bench}
RUN=$(date +%Y%m%d-%H%M)
PLC=""; LINK=""; TEMP_LIMIT=""; SMARTWARE=""; UNTIL=""
while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || { echo "brak wartości dla $1" >&2; exit 2; }
    case "$1" in
        --run) RUN=$2 ;;
        --plc) PLC=$2 ;;
        --link) LINK=$2 ;;
        --temp-limit) TEMP_LIMIT=$2 ;;
        --smartware) SMARTWARE=$2 ;;
        --until) UNTIL=$2 ;;
        *) echo "nieznany argument: $1" >&2; exit 2 ;;
    esac
    shift 2
done

TICK=${PROBE_TICK_S:-5}
S1_S=${PROBE_S1_S:-30}
SEGV_EVERY=$((60 / TICK)); [ "$SEGV_EVERY" -lt 1 ] && SEGV_EVERY=1     # segfault co 60 s
THERMAL=${THERMAL_DIR:-/sys/class/thermal}
HWMON=${HWMON_DIR:-/sys/class/hwmon}
MEMINFO=${MEMINFO:-/proc/meminfo}
COMPOSE="docker compose -p aip-bench -f docker-compose.bench.yml"
OLLAMA=aip-bench-ollama-1
DB=aip-timescaledb
CGROUP=${MEM_ANON_CGROUP:-/sys/fs/cgroup/system.slice}
mkdir -p "$OUT"
CSV="$OUT/probe-$RUN.csv"; STATS="$OUT/stats-$RUN.csv"; SW="$OUT/smartware-$RUN.csv"; LOG="$OUT/probe-$RUN.log"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$LOG"; }

if [ -z "$PLC" ] || [ -z "$LINK" ]; then
    export BENCH_OUT="$OUT" BENCH_UID="$(id -u)" BENCH_GID="$(id -g)"
    set -- $(timeout 120 $COMPOSE --profile client run --rm -T bench --mode ids 2>>"$LOG")
    PLC=${1:-}; LINK=${2:-}
fi
if [ -z "$PLC" ] || [ -z "$LINK" ]; then
    echo "brak id PLC / metryki łącza (bench --mode ids) – sonda nie startuje" >&2
    exit 2
fi

END_EPOCH=""
if [ -n "$UNTIL" ]; then
    END_EPOCH=$(date -d "$UNTIL" +%s)
    [ "$END_EPOCH" -le "$(date +%s)" ] && END_EPOCH=$(date -d "tomorrow $UNTIL" +%s)
fi

# --- czujniki hosta ---------------------------------------------------------------------------------------------------------
cpu_temp() {     # °C, strefa x86_pkg_temp; bez niej maksimum z hwmon coretemp
    for z in "$THERMAL"/thermal_zone*; do
        [ "$(cat "$z/type" 2>/dev/null)" = x86_pkg_temp ] && { awk '{ printf "%.1f", $1 / 1000 }' "$z/temp"; return; }
    done
    for h in "$HWMON"/hwmon*; do
        [ "$(cat "$h/name" 2>/dev/null)" = coretemp ] && { cat "$h"/temp*_input | sort -n | tail -1 | awk '{ printf "%.1f", $1 / 1000 }'; return; }
    done
}
valid_limit() { case "$1" in ''|*[!0-9]*) return 1 ;; esac; [ "$1" -ge 60 ] && [ "$1" -le 105 ]; }
auto_temp_limit() {
    for z in "$THERMAL"/thermal_zone*; do
        [ "$(cat "$z/type" 2>/dev/null)" = x86_pkg_temp ] || continue
        for t in "$z"/trip_point_*_type; do
            [ "$(cat "$t" 2>/dev/null)" = passive ] || continue
            v=$(awk '{ printf "%.0f", $1 / 1000 }' "${t%_type}_temp" 2>/dev/null)
            if valid_limit "$v"; then echo "$v"; return; fi
            log "S4: punkt passive $v °C poza 60–105 – pomijam"
        done
    done
    for h in "$HWMON"/hwmon*; do
        [ "$(cat "$h/name" 2>/dev/null)" = coretemp ] && [ -r "$h/temp1_crit" ] || continue
        v=$(awk '{ printf "%.0f", $1 / 1000 - 10 }' "$h/temp1_crit")
        if valid_limit "$v"; then echo "$v"; return; fi
        log "S4: temp1_crit − 10 = $v °C poza 60–105 – pomijam"
    done
}
if [ -n "$TEMP_LIMIT" ] && ! valid_limit "$TEMP_LIMIT"; then
    echo "--temp-limit $TEMP_LIMIT poza 60–105 °C" >&2
    exit 2
fi
[ -z "$TEMP_LIMIT" ] && TEMP_LIMIT=$(auto_temp_limit)
if [ -n "$TEMP_LIMIT" ]; then log "S4: próg temperatury $TEMP_LIMIT °C"; else log "S4 NIEAKTYWNE: brak ważnego progu (passive / temp1_crit)"; fi

mhz() { awk -F: '/^cpu MHz/ { s += $2; n++ } END { if (n) printf "%.0f", s / n }' /proc/cpuinfo; }
mem_avail_mib() { awk '/^MemAvailable:/ { printf "%.0f", $2 / 1024 }' "$MEMINFO"; }
stat_val() { awk -v k="$2" '$1 == k { print $2 }' "$1" 2>/dev/null; }
mib() { [ -n "$1" ] && awk -v b="$1" 'BEGIN { printf "%.0f", b / 1048576 }'; }

ollama_cg() {    # pola cgroup Ollamy (puste, gdy kontener nie działa)
    id=$(timeout 10 docker inspect -f '{{if .State.Running}}{{.Id}}{{end}}' "$OLLAMA" 2>/dev/null)
    cg="$CGROUP/docker-$id.scope"
    if [ -z "$id" ] || [ ! -r "$cg/memory.stat" ]; then echo ";;;;;;;;"; return; fi
    printf '%s;%s;%s;%s;%s;%s;%s;%s;%s' \
        "$(mib "$(stat_val "$cg/memory.stat" anon)")" "$(mib "$(stat_val "$cg/memory.stat" file)")" \
        "$(mib "$(stat_val "$cg/memory.stat" file_mapped)")" "$(stat_val "$cg/memory.stat" pgmajfault)" \
        "$(mib "$(cat "$cg/memory.peak" 2>/dev/null)")" "$(stat_val "$cg/memory.events" oom_kill)" \
        "$(stat_val "$cg/cpu.stat" nr_throttled)" "$(stat_val "$cg/cpu.stat" throttled_usec)" "$(stat_val "$cg/cpu.stat" usage_usec)"
}

# --- łącze z PLC (U1, U3): wiek ostatniego link_status i największy odstęp w ostatnich 30 s, okno 2 min -----------------------
LINK_SQL="SET statement_timeout = '3s';
SELECT coalesce(round(extract(epoch FROM now() - max(time))::numeric, 1)::text, 'none'),
       coalesce(round(extract(epoch FROM max(gap) FILTER (WHERE time > now() - interval '30 seconds'))::numeric, 1)::text, '0')
FROM (SELECT time, time - lag(time) OVER (ORDER BY time) AS gap
      FROM measurements
      WHERE device_id = :'plc' AND metric = :'link' AND time > now() - interval '2 minutes') s;"
link_query() {   # "wiek;odstęp;ms" albo "err;;ms"
    t0=$(date +%s%N)
    res=$(echo "$LINK_SQL" | timeout 10 docker exec -i "$DB" psql -U app_reader -d energy -X -q -At -F ';' \
          -v plc="$PLC" -v link="$LINK" 2>/dev/null | tail -1)
    ms=$(( ($(date +%s%N) - t0) / 1000000 ))
    case "$res" in *\;*) echo "$res;$ms" ;; *) echo "err;;$ms" ;; esac
}

# --- produkcja (S2) ------------------------------------------------------------------------------------------------------------
prod_names() { timeout 20 docker ps -a --format '{{.Names}}' | grep '^aip-' | grep -v -e '^aip-bench-' -e '^aip-test-' | sort; }
prod_state() {   # jedna linia na kontener: nazwa restarty status health oomkilled oom_kill(cgroup)
    for n in $PROD; do
        line=$(timeout 10 docker inspect -f '{{.RestartCount}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}} {{.State.OOMKilled}} {{.Id}}' "$n" 2>/dev/null)
        if [ -z "$line" ]; then echo "$n ? ? ? ? ?"; continue; fi    # brak odpowiedzi ≠ zmiana stanu
        set -- $line
        oom=$(stat_val "$CGROUP/docker-$5.scope/memory.events" oom_kill)
        echo "$n $1 $2 $3 $4 ${oom:-0}"
    done
}
PROD=$(prod_names)
BASE_STATE=$(prod_state)
[ -n "$PROD" ] || log "UWAGA: brak kontenerów produkcji aip-* – S2 bez odniesienia"
log "produkcja (stan odniesienia): $(echo "$BASE_STATE" | tr '\n' '|')"
prod_check() {   # pusty wynik = bez zmian; inaczej opis zmiany
    prod_state | while read -r n r st h k oom; do
        [ "$r" = "?" ] && continue
        b=$(echo "$BASE_STATE" | awk -v n="$n" '$1 == n')
        set -- $b
        [ "${2:-?}" = "?" ] && continue
        [ "$r" != "$2" ] && echo "$n restart $2→$r"
        [ "$3" = running ] && [ "$st" != running ] && echo "$n status $st"
        [ "$h" = unhealthy ] && [ "$4" != unhealthy ] && echo "$n unhealthy"
        [ "$k" = true ] && [ "$5" != true ] && echo "$n OOMKilled"
        [ "$oom" != "$6" ] && echo "$n oom_kill $6→$oom"
    done | tr '\n' ' '
}
SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
segv_count() { timeout 20 docker logs "$DB" --since "$SINCE" 2>&1 | grep -c "terminated by signal"; }
kern_segv() {    # U4: tylko informacyjnie, jeśli czytelny bez uprawnień administratora
    timeout 10 journalctl -k --since "@$START" --no-pager -q 2>/dev/null | grep -ci segfault
}

# --- akcje --------------------------------------------------------------------------------------------------------------------
STOPPED=0
stop_bench() {   # S1–S3: raz
    [ "$STOPPED" -eq 1 ] && return
    STOPPED=1
    [ -e "$OUT/STOP" ] || echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $1" > "$OUT/STOP"
    log "STOP: $1"
    timeout 120 $COMPOSE stop >>"$LOG" 2>&1 || log "compose stop: kod $?"
}

[ -f "$CSV" ] || echo "ts_utc;temp_c;mhz;mem_avail_mib;load1;ollama_anon_mib;ollama_file_mib;ollama_file_mapped_mib;ollama_pgmajfault;ollama_peak_mib;ollama_oom_kill;ollama_nr_throttled;ollama_throttled_usec;ollama_usage_usec;link_age_s;link_gap30_s;query_ms;paused;event" > "$CSV"   # ponowny start z tym samym --run dopisuje (U2: dokończenie B0)
[ -f "$STATS" ] || echo "ts_utc;name;cpu_pct;mem_usage" > "$STATS"
[ -n "$SMARTWARE" ] && { [ -f "$SW" ] || echo "ts_utc;http_code;time_total_s" > "$SW"; }
log "start: plc=$PLC link=$LINK run=$RUN tick=${TICK}s"

START=$(date +%s)
echo $$ > "$OUT/probe.pid"
echo "$START" > "$OUT/probe.start"
rm -f "$OUT/PROBE_END"
tick=0; over_since=""; fail_since=""; paused=0
trap 'log "koniec (sygnał)"; [ "$paused" -eq 1 ] && rm -f "$OUT/PAUSE"; rm -f "$OUT/probe.pid" "$OUT/probe.start"; exit 0' INT TERM HUP
while :; do
    now=$(date +%s)
    [ -f "$OUT/PROBE_END" ] && break
    [ -n "$END_EPOCH" ] && [ "$now" -ge "$END_EPOCH" ] && break
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    event=""
    temp=$(cpu_temp); avail=$(mem_avail_mib)
    lq=$(link_query); age=${lq%%;*}; rest=${lq#*;}; gap=${rest%%;*}; qms=${rest#*;}

    # S1
    if [ "$age" = err ] || [ "$age" = none ]; then
        [ -z "$fail_since" ] && fail_since=$now
        [ $((now - fail_since)) -ge "$S1_S" ] && stop_bench "S1: brak wiedzy o link_status od $((now - fail_since)) s ($age)"
    else
        fail_since=""
        if awk -v a="$age" 'BEGIN { exit !(a > 5) }'; then
            [ -z "$over_since" ] && over_since=$now
            [ $((now - over_since)) -ge "$S1_S" ] && stop_bench "S1: wiek link_status $age s > 5 s od $((now - over_since)) s"
        else
            over_since=""
        fi
        awk -v g="$gap" 'BEGIN { exit !(g > 5) }' && stop_bench "S1: odstęp link_status $gap s > 5 s"
    fi
    # S3
    [ -n "$avail" ] && [ "$avail" -lt 2048 ] && stop_bench "S3: MemAvailable $avail MiB < 2048"
    # S2 (stan kontenerów co takt, segfault co 60 s)
    change=$(prod_check)
    [ -n "$change" ] && { event="S2 $change"; stop_bench "S2: $change"; }
    if [ $((tick % SEGV_EVERY)) -eq 0 ]; then
        segv=$(segv_count); [ "${segv:-0}" -gt 0 ] && { event="$event segv=$segv"; stop_bench "S2: segfault bazy ($segv× terminated by signal)"; }
        ks=$(kern_segv); [ "${ks:-0}" -gt 0 ] && event="$event kern_segfault=$ks"
    fi
    # S4
    if [ -n "$TEMP_LIMIT" ] && [ -n "$temp" ]; then
        if [ "$paused" -eq 0 ] && awk -v t="$temp" -v l="$TEMP_LIMIT" 'BEGIN { exit !(t >= l) }'; then
            paused=1; touch "$OUT/PAUSE" "$OUT/S4_SEEN"; event="$event S4 pauza $temp"; log "S4: $temp °C ≥ $TEMP_LIMIT – PAUSE"
        elif [ "$paused" -eq 1 ] && awk -v t="$temp" -v l="$TEMP_LIMIT" 'BEGIN { exit !(t <= l - 5) }'; then
            paused=0; rm -f "$OUT/PAUSE"; event="$event S4 koniec pauzy $temp"; log "S4: $temp °C – koniec PAUSE"
        fi
    fi

    echo "$ts;$temp;$(mhz);$avail;$(cut -d' ' -f1 /proc/loadavg);$(ollama_cg);$age;$gap;$qms;$paused;$event" >> "$CSV"

    if [ $((tick * TICK % 10)) -lt "$TICK" ]; then
        timeout 20 docker stats --no-stream --format '{{.Name}};{{.CPUPerc}};{{.MemUsage}}' 2>/dev/null | sed "s/^/$ts;/" >> "$STATS"
    fi
    if [ -n "$SMARTWARE" ] && [ $((tick * TICK % 300)) -lt "$TICK" ]; then
        echo "$ts;$(curl -sk -o /dev/null -m 10 -w '%{http_code};%{time_total}' "$SMARTWARE")" >> "$SW"
    fi

    tick=$((tick + 1))
    next=$((START + tick * TICK)); wait_s=$((next - $(date +%s)))
    [ "$wait_s" -gt 0 ] && sleep "$wait_s"
done
[ "$paused" -eq 1 ] && rm -f "$OUT/PAUSE"
log "koniec"
rm -f "$OUT/probe.pid" "$OUT/probe.start"
