#!/bin/sh
# E6-k8 (review planu k8, odpowiedź 3): siatka bez sudo na wypadek, gdy po restarcie IPC Docker wstanie przed Tailscale i port
# czatu (100.102.169.119:8080) się nie przypnie. Restart policy wtedy NIE ponawia startu (sprawdzone 8.12). Podstawowa ochrona
# to drop-in systemd (docs/ops/jumo-ipc-setup.md); ten skrypt jest drugą linią, uruchamianą z crontaba użytkownika jumo:
#   @reboot sh /home/jumo/ai-predykcja/docs/ops/chat-reboot-start.sh
# Startuje kontener aip-chat (docker start – bez odtwarzania, bez .env) TYLKO gdy nie wystartował przez port:
#   * stan `created` (kontener nigdy nie ruszył), albo
#   * stan `exited` z błędem startu o adresie (State.Error: „cannot assign requested address”).
# Kontener zatrzymany celowo (`docker compose stop chat` – Z3, wyjazd, k7c: `exited` bez błędu startu) zostaje zatrzymany.
# Wynik do ~/aip-chat-reboot.log. Próby co CHAT_REBOOT_STEP_S (30 s) przez CHAT_REBOOT_TRIES (10) – adres Tailscale bywa później.
set -u
NAME=${CHAT_REBOOT_CONTAINER:-aip-chat}
LOG=${CHAT_REBOOT_LOG:-$HOME/aip-chat-reboot.log}
WAIT=${CHAT_REBOOT_WAIT_S:-120}
STEP=${CHAT_REBOOT_STEP_S:-30}
TRIES=${CHAT_REBOOT_TRIES:-10}

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }

sleep "$WAIT"
i=0
while [ "$i" -lt "$TRIES" ]; do
    i=$((i + 1))
    state=$(docker inspect -f '{{.State.Status}}|{{.State.Error}}' "$NAME" 2>/dev/null) || {
        log "próba $i: brak kontenera $NAME albo Docker nie odpowiada"; sleep "$STEP"; continue; }
    status=${state%%|*}
    error=${state#*|}
    case "$status" in
        running)
            log "próba $i: $NAME działa – nic do zrobienia"; exit 0 ;;
        created) ;;
        exited)
            case "$error" in
                *"cannot assign requested address"*) ;;
                *) log "próba $i: $NAME zatrzymany bez błędu adresu (celowo?) – zostaje zatrzymany"; exit 0 ;;
            esac ;;
        *)
            log "próba $i: $NAME w stanie $status – bez zmian"; exit 0 ;;
    esac
    if docker start "$NAME" >/dev/null 2>>"$LOG"; then
        log "próba $i: $NAME uruchomiony (był: $status ${error:+– $error})"; exit 0
    fi
    log "próba $i: start $NAME nieudany"
    sleep "$STEP"
done
log "po $TRIES próbach $NAME nie działa – instrukcja w docs/chat.md („Czat nie wstał”)"
exit 1
