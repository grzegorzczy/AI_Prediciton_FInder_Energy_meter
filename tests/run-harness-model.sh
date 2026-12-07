#!/bin/sh
# E6 Z6/Z8: harness pytań czatu (tests/chat/test_harness_db.py -m model) na prawdziwym modelu – baza aip-test z danymi
# testowymi (zamrożony zegar), Ollama z projektu aip-bench. Wynik informacyjny (kryterium 17/20 liczy się na produkcji, k8).
# Użycie: sh tests/run-harness-model.sh MODEL [sekcje]   np.  sh tests/run-harness-model.sh gemma3:4b questions,reserve,variants
# Ollama z aip-bench startuje na czas przebiegu i jest zatrzymywana na końcu (bez `down` – modele zostają w aip_ollama).
set -eu
cd "$(dirname "$0")/.."
CHAT_HARNESS_MODEL="${1:?model z config/chat.yaml llm.models, np. gemma3:4b}"
CHAT_HARNESS_SECTIONS="${2:-questions,reserve}"
export CHAT_HARNESS_MODEL CHAT_HARNESS_SECTIONS

BENCH="docker compose -p aip-bench -f docker-compose.bench.yml"
$BENCH up -d ollama
trap '$BENCH stop ollama >/dev/null 2>&1 || true' EXIT

AIP_TEST_COMPOSE_EXTRA=docker-compose.harness.yml sh tests/run-tests.sh tests/chat/test_harness_db.py -m model -s -q
