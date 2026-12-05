# E6 – review plików pomiaru wstępnego (architekt, 5.12.2026)

Commit `39e45a1` (pliki `tests/bench/`, `docker-compose.bench*.yml`, testy 38 / 0 na `aip-test`), plan z uwagami U1–U6 w rozdz. 9.
**Werdykt: OK – można robić B0 w poniedziałek 7.12.**

## Sprawdzone

- Każde polecenie `docker` w `tests/bench/*.sh` dotyczy wyłącznie projektu `aip-bench` (`-p aip-bench`, `name: aip-bench`) albo jest
  odczytem (`inspect`, `ps`, `logs`, `stats`, `exec … psql -U app_reader`). `docker pull` tylko obrazu Ollamy. Produkcji nic nie zatrzymuje
  ani nie restartuje.
- Compose: brak sieci `aip_backend`, brak `.env`, port Ollamy tylko `127.0.0.1`, `mem_limit` 7 g (Ollama) i 256 m (klient), wolumen
  `aip_ollama`; W3 w osobnym pliku z wymaganym `BENCH_CPUSET`. Skrypt nocy nie wystartuje bez digestu obrazu.
- U1: S1 z `link_status` (zmierzone 4.12: odstęp p50 = p99 = maks. 1,00 s, publikowany także przy błędzie licznika); sekundy
  `meter_status ≠ 0` osobno. U2–U6 – wprowadzone zgodnie z review.
- Poprawki po `reviewer` (wieczna pauza przy progu 0 °C, przerwanie pobierania przy martwej sondzie, RAM czat + embedding, błędny argument
  polecenia nocy) – przyjęte. Odstępstwa z rozdz. 9 (fragmenty embeddingów z `docs/*.md` z SHA-256, `memory.peak` poza T1) – przyjęte.
- Świadomie otwarte (brak testów przebiegu dyrygenta w trakcie nocy, brak tabeli faz embeddingów i dokumentów, limit pauzy na tryb) –
  przyjęte do raportu.

## Uwagi na B0 i wieczór

- N1 – raport B0 krótko w `e6-pomiary-b0.md` (CPU / rdzenie W3, termika i próg S4, rozszerzenia `vector` / `vectorscale`, rozmiary i czasy
  pobierania, odstępy `link_status` w trakcie pobierania vs odniesienie, adres smartWARE, wynik próby w dzień). Commit razem z digestem.
- N2 – brak tagu modelu albo przerwanie pobierania przez S1: pomiar wtorkowy tylko z modelami pobranymi w całości; braki w raporcie B0.
- N3 – start nocy wymaga sesji Claude Code ok. 21:45 we wtorek (polecenie startowe z rozdz. 3 po poprawce); po starcie skrypt działa sam.
