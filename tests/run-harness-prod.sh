#!/bin/sh
# E6-k8 (4.8): oficjalny przebieg 20 pytań na produkcji (tests/chat_harness_prod.py). Uruchamiać z ~/ai-predykcja przez nohup:
#   nohup sh tests/run-harness-prod.sh > ~/k8/harness-prod.log 2>&1 &
# Jednorazowy kontener (--rm, --no-deps) – usługi produkcji bez zmian. Wynik i KRYTERIUM na końcu logu.
set -eu
cd "$(dirname "$0")/.."
docker compose -f docker-compose.yml -f docker-compose.harness-prod.yml --profile harness \
    run --rm --no-deps -T chat-harness
