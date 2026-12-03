#!/bin/sh
# Pamięć kontenerów aip-* z cgroup v2 (E5-k7a, zasada twarda 2; miara z review k6c). Bez sudo, tylko odczyt plików cgroup.
# Kryterium: anon (memory.stat – pamięć anonimowa, bez pamięci podręcznej plików) ≤ MEM_ANON_MAX_PCT (80) % memory.max
# i oom_kill (memory.events) = 0. memory.peak (od startu kontenera, z pamięcią podręczną) i shmem (pamięć współdzielona, np.
# shared_buffers PostgreSQL – w memory.stat poza anon) – tylko informacyjnie.
# K7-U6: gdy plik cgroup nie jest czytelny bez sudo – stop (kod 3) i polecenie dla Grzegorza, bez obejść.
# Kody wyjścia: 0 kryterium spełnione; 1 kontener ponad kryterium; 2 brak kontenerów aip-*, kontener bez limitu albo brak pola
#               oom_kill (nie da się ocenić); 3 brak albo nieczytelny plik cgroup. Kod 1 ma pierwszeństwo przed 2.
set -u
export LC_ALL=C

MAX_PCT=${MEM_ANON_MAX_PCT:-80}
PREFIX=${MEM_ANON_PREFIX:-aip-}
CGROUP=${MEM_ANON_CGROUP:-/sys/fs/cgroup/system.slice}

if ! all=$(docker ps --format '{{.Names}}'); then
    echo "docker ps nie działa (uprawnienia do dockera?) – pomiar niemożliwy" >&2
    exit 2
fi
names=$(echo "$all" | grep "^$PREFIX" | sort)
if [ -z "$names" ]; then
    echo "brak uruchomionych kontenerów $PREFIX*" >&2
    exit 2
fi

mib() { awk -v b="$1" 'BEGIN { printf "%.0f", b / 1048576 }'; }

ROW='%-24s %9s %9s %6s %10s %10s %8s %s\n'
printf "$ROW" "kontener" "anon_MiB" "limit_MiB" "anon_%" "shmem_MiB" "peak_MiB" "oom_kill" "ocena"
code=0
for name in $names; do
    id=$(docker inspect -f '{{.Id}}' "$name" 2>/dev/null)
    cg="$CGROUP/docker-$id.scope"
    for f in memory.stat memory.max memory.events; do
        if [ -z "$id" ] || [ ! -e "$cg/$f" ]; then
            # przegląd k7a B1: brak pliku ≠ brak uprawnień (kontener zniknął albo inny sterownik cgroup, np. cgroupfs)
            echo "STOP: brak $cg/$f ($name) – kontener zatrzymany w trakcie albo inny sterownik cgroup;" >&2
            echo "Grzegorz, wklej wynik: docker info --format '{{.CgroupDriver}} {{.CgroupVersion}}'" >&2
            exit 3
        fi
        if [ ! -r "$cg/$f" ]; then
            echo "" >&2
            echo "STOP (K7-U6): $cg/$f nieczytelny bez sudo ($name). Nie obchodzę tego." >&2
            echo "Grzegorz, wykonaj na komputerze i wklej wynik:" >&2
            echo "  ls -l $cg/$f; id; stat -fc %T /sys/fs/cgroup" >&2
            exit 3
        fi
    done
    anon=$(awk '$1 == "anon" { print $2 }' "$cg/memory.stat")
    max=$(cat "$cg/memory.max")
    shmem=$(awk '$1 == "shmem" { print $2 }' "$cg/memory.stat")
    oom=$(awk '$1 == "oom_kill" { print $2 }' "$cg/memory.events")
    oom=${oom:-brak}                                   # przegląd k7a B3: brak pola = „brak”, nie „ponad kryterium”
    peak=$(cat "$cg/memory.peak" 2>/dev/null || echo "")
    if [ "$max" = "max" ]; then
        printf "$ROW" "$name" "$(mib "$anon")" "brak" "-" "$(mib "$shmem")" "${peak:+$(mib "$peak")}" "$oom" \
            "BRAK LIMITU (mem_limit wymagany)"
        [ "$code" -eq 0 ] && code=2                    # nie nadpisuje kodu 1 (przegląd k7a B5)
        continue
    fi
    pct=$(awk -v a="$anon" -v m="$max" 'BEGIN { printf "%.1f", 100 * a / m }')
    ok=$(awk -v p="$pct" -v x="$MAX_PCT" -v o="$oom" \
         'BEGIN { if (o == "brak") print "BRAK oom_kill w memory.events"; else print (p <= x && o == 0) ? "ok" : "PONAD" }')
    printf "$ROW" "$name" "$(mib "$anon")" "$(mib "$max")" "$pct" "$(mib "$shmem")" \
        "${peak:+$(mib "$peak")}" "$oom" "$ok"
    case "$ok" in
        ok) ;;
        PONAD) code=1 ;;                               # ponad kryterium ma pierwszeństwo przed kodem 2
        *) [ "$code" -eq 0 ] && code=2 ;;              # brak oom_kill – nie da się ocenić (przegląd k7a, 2. runda)
    esac
done
echo "kryterium: anon ≤ ${MAX_PCT} % limitu i oom_kill = 0; shmem i peak (z pamięcią podręczną) informacyjnie"
echo "baza: shmem (shared_buffers) też zajmuje limit – zapas bazy oceniaj po anon + shmem"
exit $code
