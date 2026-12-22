#!/bin/sh
# E6 poprawki 1 – przebieg nocny (review nocy 21.12, decyzja 2): 20 pytań (Q01–Q20, a–d) i holdout v2 (N01–N28, a–b)
# na kodzie gałęzi e6-poprawki-1 – INFORMACYJNIE, bez nowego progu. Produkcja bez zmian i restartów.
#
# Gdzie: Ollama z projektu aip-bench (3 CPU, cache 2 GB – jak produkcja), baza aip-test z danymi testowymi i zamrożonym
# zegarem (tests/run-harness-model.sh). Wyniki nie są porównywalne 1:1 z produkcją (inne dane, ten sam model i prompt).
# Uruchamia człowiek albo Claude Code w sesji – NIE przez zaplanowane zadanie (decyzja 15.12).
#
# Przygotowanie (z laptopa, katalog roboczy – nie produkcyjne ~/ai-predykcja):
#   git archive e6-poprawki-1 | ssh jumo@jumo-ipc 'rm -rf ~/e6p1-noc && mkdir ~/e6p1-noc && tar -x -C ~/e6p1-noc'
# Uruchomienie (IPC):
#   nohup sh ~/e6p1-noc/tests/e6p1-night.sh > ~/e6p1-noc.log 2>&1 &
# Wynik: ~/e6p1-noc-out/ (stan przed/po, logi obu przebiegów, podsumowanie summary.txt).
set -u
cd "$(dirname "$0")/.."
OUT="${E6P1_OUT:-$HOME/e6p1-noc-out}"
MODEL="${E6P1_MODEL:-gemma3:4b}"
MIN_AVAIL_MB="${E6P1_MIN_AVAIL_MB:-7000}"     # Ollama aip-bench z gemma3:4b: szczyt ok. 5 GiB (noc 20/21.12) + baza aip-test
export BENCH_CPUS="${BENCH_CPUS:-3}" BENCH_CACHE_RAM="${BENCH_CACHE_RAM:-2048}"
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/summary.txt"; }

state() {   # $1 = before / after; produkcja = projekt Compose ai-predykcja (nazwa, stan, restarty, start)
    docker inspect -f "{{.Name}} {{.State.Status}} restarts={{.RestartCount}} started={{.State.StartedAt}}" \
        $(docker ps -aq --filter label=com.docker.compose.project=ai-predykcja) 2>&1 | sort > "$OUT/$1-prod.txt"
    { date; free -m; docker ps -a --filter name=aip- --format "{{.Names}} {{.Status}}" | sort; } > "$OUT/$1-host.txt" 2>&1
}

log "start, model $MODEL, katalog $(pwd)"
# --- 0. warunki: jeden przebieg na modelu naraz, wolna pamięć ---------------------------------------------------------------
if docker ps --format "{{.Names}}" | grep -q -e "^aip-test" -e "^aip-bench"; then
    log "STOP: działa już aip-test albo aip-bench – jeden przebieg naraz"; exit 1
fi
avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
if [ "$avail" -lt "$MIN_AVAIL_MB" ]; then
    log "STOP: MemAvailable ${avail} MB < ${MIN_AVAIL_MB} MB – produkcji nie zatrzymuję, decyzja do review"; exit 1
fi
log "MemAvailable ${avail} MB"
state before

# --- 1. holdout v2 w miejscu zbioru niewidzianego (tylko w tej kopii roboczej) ------------------------------------------------
cp tests/chat_holdout2.yaml tests/chat_holdout.yaml
log "holdout v2: sha256 $(sha256sum tests/chat_holdout2.yaml | cut -c1-8)"

# --- 2. 20 pytań (a–d), potem holdout v2 (a–b) --------------------------------------------------------------------------------
for sections in questions holdout; do
    log "przebieg: $sections"
    t0=$(date +%s)
    sh tests/run-harness-model.sh "$MODEL" "$sections" > "$OUT/harness-$sections.log" 2>&1
    rc=$?
    log "koniec: $sections, rc=$rc, $(( $(date +%s) - t0 )) s"
    grep -E "^(Model:|questions|holdout|Czas odpowiedzi)|Kryterium" "$OUT/harness-$sections.log" | tee -a "$OUT/summary.txt"
done

# --- 3. stan po: aip-bench zatrzymany (run-harness-model.sh), produkcja jak przed -----------------------------------------------
state after
docker ps --format "{{.Names}}" | grep -e "^aip-bench" -e "^aip-test" && log "UWAGA: aip-bench / aip-test nadal działa"
if cmp -s "$OUT/before-prod.txt" "$OUT/after-prod.txt"; then
    log "produkcja: kontenery, stan, restarty i czasy startu bez zmian"
else
    log "UWAGA: stan kontenerów produkcji różni się – porównaj before-prod.txt i after-prod.txt"
fi
log "KONIEC"
