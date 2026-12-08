#!/bin/sh
# E6 k5b (review k5, p. 1): czas ścieżki SQL przy slotach Ollamy – gemma3:4b, num_ctx 8192, baza aip-test, Ollama z aip-bench.
# Warianty "NUM_PARALLEL:START[:NUM_BATCH[:CACHE_RAM]]": START shared = prompt SQL zaczyna się prefiksem routera (stan k5), own =
# część SQL przed prefiksem; NUM_BATCH – opcja num_batch Ollamy (-b/-ub llama-server), pusta = domyślna; CACHE_RAM – pamięć
# promptów llama-server w MiB (LLAMA_ARG_CACHE_RAM, review k5b), pusta = 8192 (domyślna). Pomiar przed k8: "1:shared::1536".
# Użycie (na IPC, długie – przez nohup): nohup sh tests/k5b-measure.sh [OUT] [warianty...] > ~/k5b.log 2>&1 &
# Na końcu wypisuje KONIEC. Ollama z aip-bench zatrzymywana na końcu (bez `down` – modele zostają w aip_ollama).
set -u
cd "$(dirname "$0")/.."
OUT="${1:-$HOME/k5b}"
[ $# -gt 0 ] && shift
VARIANTS="${*:-1:shared 2:shared:256 1:shared:256 2:own:256}"
mkdir -p "$OUT"
BENCH="docker compose -p aip-bench -f docker-compose.bench.yml"
export CHAT_HARNESS_MODEL=gemma3:4b CHAT_K5B=1 AIP_TEST_COMPOSE_EXTRA=docker-compose.harness.yml

sampler() {   # co 5 s: anon + file_mapped kontenera Ollamy (wzór D12) i MemAvailable hosta, MiB
    cg="/sys/fs/cgroup/system.slice/docker-$1.scope"
    while [ -f "$cg/memory.stat" ]; do
        a=$(awk '$1=="anon"{print int($2/1048576)}' "$cg/memory.stat")
        f=$(awk '$1=="file_mapped"{print int($2/1048576)}' "$cg/memory.stat")
        m=$(awk '$1=="MemAvailable:"{print int($2/1024)}' /proc/meminfo)
        echo "$(date +%H:%M:%S);$a;$f;$((a + f));$m"
        sleep 5
    done
}

for v in $VARIANTS; do
    np=$(echo "$v" | cut -d: -f1); start=$(echo "$v" | cut -d: -f2); nb=$(echo "$v" | cut -s -d: -f3)
    cr=$(echo "$v" | cut -s -d: -f4)
    tag="np${np}-${start}${nb:+-b$nb}${cr:+-cr$cr}"
    echo "=== $tag $(date +%H:%M:%S)"
    export BENCH_NUM_PARALLEL="$np" CHAT_K5B_SQL_START="$start" CHAT_K5B_NUM_BATCH="$nb" BENCH_CACHE_RAM="${cr:-8192}"
    $BENCH up -d --force-recreate ollama
    id=$(docker inspect -f '{{.Id}}' aip-bench-ollama-1)
    echo "czas;anon_mib;file_mapped_mib;suma_mib;memavailable_mib" > "$OUT/$tag-ram.csv"
    sampler "$id" >> "$OUT/$tag-ram.csv" &
    sp=$!
    sh tests/run-tests.sh tests/chat/test_harness_db.py -m model -k k5b -s -q > "$OUT/$tag.log" 2>&1
    echo "pytest exit $? $(date +%H:%M:%S)"
    kill "$sp" 2>/dev/null
    docker logs aip-bench-ollama-1 > "$OUT/$tag-ollama.log" 2>&1
    grep -m1 "prompt cache is enabled" "$OUT/$tag-ollama.log"      # czy LLAMA_ARG_CACHE_RAM doszło do llama-server
    grep -E "K5B_JSON|  (router|sql): n=" "$OUT/$tag.log" | cut -c1-300
    awk -F';' 'NR>1 && $4>m{m=$4} NR>1 && (n==""||$5<n){n=$5} END{print "RAM maks. anon+file_mapped " m " MiB, min. MemAvailable " n " MiB"}' "$OUT/$tag-ram.csv"
done
$BENCH stop ollama
echo KONIEC
