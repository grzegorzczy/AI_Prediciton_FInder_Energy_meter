# E6 – B0: przygotowanie pomiaru wstępnego (raport)

Data: sobota 5.12.2026, 22:49–00:20 (czas lokalny; w tabelach UTC = lokalny − 1 h). Plan: `e6-pomiary-wstepne-plan.md` rozdz. 3
i 9 (U1–U6), review plików N1–N2. Termin zmieniony przez Grzegorza 5.12 (rozdz. 9 planu): **noc pomiaru – niedziela 6.12 od 22:00**,
rezerwa pn 7.12 – wt 8.12.

**Wynik: B0 zakończone bez zadziałania S1–S4.** Obraz i wszystkie 8 modeli pobrane w całości (N2 – braków nie ma). Produkcja
bez restartu i bez segfaultu bazy. Próba z jednym pytaniem przeszła. Ollama (`aip-bench`) zatrzymana, sonda zakończona.

## 1. CPU i rdzenie do W3

| Fakt | Odczyt |
| --- | --- |
| Procesor | i5-10210U, 4 rdzenie fizyczne × 2 wątki (8 CPU), 1 gniazdo |
| Rodzeństwo HT (`lscpu -e`) | rdzeń 0: CPU 0 i 4; rdzeń 1: 1 i 5; rdzeń 2: 2 i 6; rdzeń 3: 3 i 7 |
| **W3 (`--cpuset`)** | **1,2,3** – rdzenie fizyczne 1–3, po jednym wątku, bez rdzenia 0 |
| Governor | `powersave` na wszystkich 8 CPU |
| **Turbo** | **wyłączone**: `intel_pstate/no_turbo = 1`, `CPU max MHz` = 1600 (procesor ma turbo do 4,2 GHz). Wszystkie wyniki nocy będą przy maks. 1,6 GHz |
| Pamięć przed B0 | 15 748 MiB, `available` 13 016 MiB, swap 2 047 MiB (28 MiB zajęte) |
| Dysk `/` (też `/var/lib/docker`) | przed: 26 G zajęte / 865 G wolne; po: 43 G / 847 G |

**Pytanie do Grzegorza (zasada 7, nie blokuje nocy):** czy wyłączone turbo to świadome ustawienie IPC (BIOS albo konfiguracja
systemu, np. ze względu na temperaturę w szafie)? Nic nie zmieniam (wymagałoby `sudo` albo BIOS-u). Pomiar odzwierciedla obecny stan –
jeśli turbo zostanie włączone, czasy z nocy trzeba będzie powtórzyć w rezerwie.

## 2. Termika i próg S4

| Strefa | Odczyt |
| --- | --- |
| `x86_pkg_temp` (CPU) | punkty `passive` = −274 °C → **niezaprogramowane** |
| `acpitz` | `critical` 103 °C; `active` 71 / 55 / 50 / 45 / 40 °C (wentylator) |
| `coretemp` (hwmon3) | `temp1_crit` (Package id 0) = 100 °C |
| **Próg S4** | wg U5: `coretemp temp1_crit − 10 °C` = **90 °C** (`--temp-limit 90`) |
| Temperatura w B0 | 37–43 °C przy pobieraniu, maks. **46 °C** w próbie (2 CPU) |

## 3. Rozszerzenia bazy (6B)

`pg_available_extensions` (`app_reader`): **`vector` 0.8.7 – dostępne, niezainstalowane**; **`vectorscale` – niedostępne** w obrazie
`timescale/timescaledb:2.32.1-pg16`. Dla 6B: pgvector jest, pgvectorscale wymagałby innego obrazu bazy – do `e6b-decyzje.md`.

## 4. Pobieranie: rozmiary, czasy, digesty

Sonda od 22:50:12 (`impact_probe.sh --run b0 --temp-limit 90 --smartware https://127.0.0.1/`), odniesienie bez pobierania 10 min
(22:50–23:00), potem pobieranie po kolei przez `pull_models.sh`.

| Pozycja | Czas [s] | Rozmiar | Digest / ID |
| --- | ---: | --- | --- |
| `ollama/ollama:0.40.21` (stabilny, = `latest`, wydany 4.12) | 367 | 3,47 GB skompr. / 5,14 GB | `sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd` (zgodny z Docker Hub) |
| qwen2.5:3b (3,1B, Q4_K_M, ctx 32k) | 185 | 1,9 GB | ID `357c53fb659c`, manifest `cd232a7a8d59…88be0` |
| llama3.2:3b (3,2B, Q4_K_M) | 192 | 2,0 GB | ID `a80c4f17acd5`, manifest `a52a4a87c5af…06c94` |
| gemma3:4b (3,9B, Q4_K_M) | 316 | 3,4 GB | ID `68ceab7e468a`, manifest `01e634c54b8d…252c1` |
| qwen3.5:4b (4,2B, Q4_K_M) | 314 | 3,3 GB | ID `d8b0f5e9760c`, manifest `e0b8c85c75aa…2222d` |
| bge-m3 | 110 | 1,2 GB | ID `790764642607` |
| qwen3-embedding:0.6b | 62 | 639 MB | ID `ac6da0dfba84` |
| embeddinggemma | 62 | 621 MB | ID `85462619ee72` |
| nomic-embed-text | 30 | 274 MB | ID `0a109f422b47` |
| **Razem modele** | **1 271 (21 min)** | **13,3 GB** (wolumen `aip_ollama`) | |

ID = kolumna `ollama list`; manifest = SHA-256 pliku manifestu w wolumenie (pełne wartości w `~/aip-bench` na IPC, do `config/chat.yaml`
w k8). Szybkość: obraz ok. 76 Mb/s, modele ok. 84 Mb/s – łącze `enp2s0` (100 Mb/s) praktycznie wysycone.
Brakujących tagów nie było (U6). Obraz przypięty w `docker-compose.bench.yml` (ten commit).

## 5. Wpływ pobierania na produkcję (U1, U2)

`impact_report.sql` (`app_reader`) dla okien z `pulls.csv`:

| Okno (UTC) | Próbek `link_status` | Odstęp maks. / p99 [s] | Odstępy > 2 s | Wiersze/s real (śr. / min) | `meter_status ≠ 0` [s] |
| --- | ---: | --- | ---: | --- | --- |
| Odniesienie 21:50–22:00 | 600 | 1,00 / 1,00 | 0 | 19,7 / 14 | 12 (2,0 %) |
| Obraz 22:00–22:06 | 367 | 1,00 / 1,00 | 0 | 19,5 / 14 | 12 (3,3 %) |
| Bez obciążenia 22:06:34–22:52:00 | 2 726 | 1,01 / 1,00 | 0 | 19,4 / 14 | 116 (4,3 %) |
| Modele 22:51:30–23:14:05 | 1 355 | 1,01 / 1,00 | 0 | 19,8 / 14 | 20 (1,5 %) |
| Próba 23:14:56–23:18:28 | 212 | 1,00 / 1,00 | 0 | 20,0 / 20 | 0 |

Okna „bez obciążenia” i „modele” zachodzą na siebie o 30 s (start Ollamy i dodatkowy margines przed pierwszym `ollama pull`
o 22:52:13) – bez wpływu na wynik, w obu oknach zero odstępów > 2 s.

- **`link_status` bez zmian** w żadnym oknie: odstęp ≤ 1,01 s, zero przerw > 2 s, zero wartości ≠ 0. Pobieranie przy wysyconym łączu
  nie zakłóciło Modbus TCP.
- `meter_status ≠ 0` (znane epizody błędu licznika, z nimi minimum 14 wierszy/s i odstępy `voltage` 5 s) występuje tak samo bez
  pobierania (4,3 % w oknie bez obciążenia) – brak związku z pobieraniem.
- Sonda przez cały B0: wiek `link_status` maks. 2,0 s, `query_ms` maks. 211 ms, `MemAvailable` min. 10 418 MiB (próba), STOP/PAUSE nie powstały.
- Produkcja po B0: `RestartCount` 0 i czasy startu bez zmian we wszystkich `aip-*`, wszystkie `healthy`; `docker logs aip-timescaledb`
  od 21:50 UTC – `terminated by signal`: 0 (U4). Kontenery smartWARE nietknięte.

## 6. smartWARE

`ss -ltn`: porty 80 i 443 (oraz 3000 – Grafana) na `0.0.0.0`; 80 i 443 wystawia kontener smartWARE `reverse-proxy`. Oba adresy zwracają
**tę samą stronę główną** (HTTP 200), więc adres nie jest niejednoznaczny – na noc biorę **`https://127.0.0.1/`**. W B0 co 5 min:
17 × HTTP 200, czas 9–19 ms (bez zmian przy pobieraniu). Jeśli Grzegorz woli inny adres – zmiana jednego argumentu.

## 7. Próba z jednym pytaniem (zaraz po B0)

`BENCH_CPUS=2` (`up -d --force-recreate ollama` w `aip-bench`), qwen2.5:3b, `num_thread` 2, `num_ctx` 8192, Q01, zimny start + powtórka;
potem `stop ollama`. Wynik w `~/aip-bench/results-b0-trial.csv`.

| Zapytanie | Ładowanie [s] | Prompt [tok / s] | Odpowiedź [tok / s] | Razem [s] | JSON / narzędzie / okres / urządzenie |
| --- | ---: | --- | --- | ---: | --- |
| zimne (pierwsze) | 6,4 | 1 644 / 138,5 (11,9 tok/s) | 44 / 11,1 (4,0 tok/s) | **156,0** | tak / tak / tak / tak |
| ciepłe (prefiks w pamięci) | 0,0 | 1 644 / 4,4 (tylko końcówka) | 44 / 11,1 | **15,6** | tak / tak / tak / tak |

- Klient, CSV, sonda i `impact_report.sql` działają razem; S1–S3 aktywne, bez zadziałania.
- RAM Ollamy z modelem 3B (`memory.stat`): `anon` 2 467 MiB, `file_mapped` 4 MiB – Ollama 0.40.21 trzyma wagi w `anon`, więc we
  wzorze D12 praktycznie liczy się `anon`. `nr_throttled` 353 (oczekiwane przy `cpus` 2).
- **Wniosek na noc:** pamięć podręczna prefiksu działa (ciepłe 15,6 s przy 2 CPU – w okolicy celu P10). Zimny prompt jest drogi:
  przy 1,6 GHz bez turbo przetworzenie 1 644 tokenów prefiksu na 2 wątkach trwało 138 s; przy 4 wątkach spodziewam się mniej więcej
  połowy. Plan zakładał zimny start 30–90 s – dla modeli 4B może wyjść więcej. Dyrygent sam przytnie części opcjonalne (budżet A
  900 s na model), C i linia końcowa zostają. Rano raport pokaże, co pominął.

## 8. Noc 6.12 – polecenie startowe

Sesja Claude Code ok. 21:45 (N3); start o 22:00 z `~/ai-predykcja-dev`:

```sh
setsid nohup sh tests/bench/run_bench.sh --until 00:45 --temp-limit 90 --cpuset 1,2,3 --smartware https://127.0.0.1/ </dev/null >/dev/null 2>&1 &
```

Przed startem: brak `~/aip-bench/STOP` (jest czysto), Ollama zatrzymana, obraz przypięty (commit z tym raportem).

**Uwaga o dostępie:** w B0 laptop dwa razy stracił połączenie z IPC przez Tailscale (ok. 23:00–23:50 brak nazwy `jumo-ipc`, o 00:15
zerwane ssh w trakcie próby). Na IPC nic się nie przerwało – sonda i pobieranie działały odłączone (`setsid`), próba dokończyła się
sama. Noc jest odłączona tak samo, ale start ok. 21:45 wymaga działającego Tailscale na laptopie.

## 9. Zmiany w repo (ten commit)

- `docker-compose.bench.yml` – obraz `ollama/ollama:0.40.21@sha256:8079c3b9…` zamiast `pin-in-b0`.
- `tests/test_bench_files.py` – test compose wymaga digestu; test „odmowa bez digestu” działa na kopii z placeholderem (w repo obraz
  jest już przypięty). Testy 38 / 38 na `aip-test`. Agent `reviewer`: bez uwag blokujących (regex digestu pasuje, YAML z komentarzem
  w linii poprawny, sumy i przeliczenia w raporcie zgodne); dwie kosmetyczne uwagi o granicach okien w rozdz. 5 – poprawione.
- `docs/handoff/e6-pomiary-wstepne-plan.md` rozdz. 9 – nowe terminy (B0 5.12, noc 6.12, rezerwa 7–8.12).

Na produkcji nic nie zmieniałem. Do PLC nic nie pisałem.
