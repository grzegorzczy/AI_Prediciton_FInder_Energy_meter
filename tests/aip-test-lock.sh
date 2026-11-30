# Blokada projektu Compose `aip-test` (K2R-U2): jeden przebieg naraz. Wczytywane (`. tests/aip-test-lock.sh`) przez każdy skrypt,
# który tworzy lub sprząta `aip-test`: run-tests.sh, run-perf.sh, tests/ops/guard-test.sh. Drugi przebieg kończy się od razu
# kodem 75 z komunikatem (dawniej: zderzenie – sprzątanie jednego usuwało kontenery drugiego, E4-k2).
# Blokada trzymana na deskryptorze 9 do końca skryptu (także przez procesy potomne); zwalnia ją jądro po wyjściu.
AIP_TEST_LOCK="${AIP_TEST_LOCK:-/tmp/aip-test.lock}"
exec 9>>"$AIP_TEST_LOCK"
if ! flock -n 9; then
    echo "aip-test zajęty: trwa inny przebieg testów (blokada $AIP_TEST_LOCK). Sprawdź: pgrep -af 'run-tests.sh|run-perf.sh|guard-test.sh'" >&2
    exit 75
fi
