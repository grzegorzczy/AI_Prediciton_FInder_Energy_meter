# E6 – pomiar wstępny modeli lokalnych na IPC (raport M7)

Noc nd 6.12 → pn 7.12.2026, run `20261206-2145`. Czasy lokalne (CET). Plan: `e6-pomiary-wstepne-plan.md` (rozdz. 4, 5, 9),
B0: `e6-pomiary-b0.md`, uwagi N4–N7 z `e6-pomiary-b0-review.md`. Start 21:45:23 poleceniem z rozdz. 8 raportu B0, bez zmian.

**Wynik: pomiar ważny, S1–S4 nie zadziałały, produkcja bez wpływu.** Koniec 00:43, `status=ok`, Ollama (`aip-bench`) zatrzymana.
**Pełne wyniki fazy A (zimny start, 2 × 25 pytań, 2 naraz) mają wszystkie cztery modele, także qwen3.5:4b.** Dyrygent przyciął
resztę nocy, bo qwen3.5:4b zajął 61 min zamiast ok. 11 (rozdz. 2). Pominięte: B dla qwen2.5:3b, cały W3, `num_ctx` 4096,
dokumenty i embeddingi. Dokumentów i embeddingów nie powtarzamy (6B poza zakresem do wyjazdu) – tylko odnotowuję.

## 1. Przebieg

| Faza | Okno | Co |
| --- | --- | --- |
| Linia bazowa | 21:45–22:15 | Ollama zatrzymana |
| A (W1: `cpus` 4, `num_thread` 4, `num_ctx` 8192) | 22:15–23:57 | qwen2.5:3b, llama3.2:3b, gemma3:4b po ok. 11 min; qwen3.5:4b 61 min |
| B (W2: `cpus` 3, `num_thread` 3) | 00:00–00:07 | tylko gemma3:4b (25 pytań); reszta B pominięta (brak czasu) |
| S, T | 00:07–00:12 | gemma3:4b W2: 2 pytania SQL, 3 pytania wątku (historia 6 wymian) |
| D, E | – | pominięte (czas) – 6B, bez powtórki |
| C | 00:12–00:27 | gemma3:4b W2, 15 min ciągłych pytań (77 pytań) |
| Linia końcowa | 00:27–00:42 | Ollama zatrzymana |

## 2. Modele – faza A (`summarize.py`, T1)

| Model | Zimny start: ładowanie + prompt = razem [s] | Ciepłe p50 / p95 / maks. [s] | JSON | Narzędzie (inf.) | Zgodność powtórki | 2 naraz [s] | RAM `anon` maks. [MiB] |
| --- | --- | --- | --- | --- | --- | --- | ---: |
| qwen2.5:3b | 5,1 + 74,7 = **87,2** | 9,8 / 15,0 / 17,4 | 25/25 | 21/25 | 18/25 | 9,9 / 19,3 | 2 469 |
| llama3.2:3b | 6,7 + 76,4 = **89,2** | 10,7 / 17,8 / 18,3 | 25/25 | 19/25 | 21/25 | 8,8 / 18,9 | 3 164 |
| gemma3:4b | 9,3 + 89,6 = **108,0** | **10,2 / 13,4 / 15,5** | 25/25 | **23/25** | 23/25 | 10,2 / 21,2 | 4 754 |
| qwen3.5:4b | 10,0 + 99,5 = **118,4** | **68,5 / 73,1 / 77,3** | 25/25 | 23/25 | 24/25 | 68,5 / 138,5 | 4 189 |

- „Narzędzie” to tylko informacja (bez narzędzi i harnessu, trafność mierzy Z8). `file_mapped` ≤ 1 MiB we wszystkich oknach.
- **qwen3.5:4b nie korzysta z pamięci prefiksu w Ollamie 0.40.21.** Ciepłe pytanie przetwarza cały prompt od nowa
  (1 667 tokenów w 61,7 s, 27 tok/s; inne modele 500–780 tok/s w części, która się zmienia). Dlatego p50 wynosi 68,5 s, ponad cel
  P10. Przyczyny nie ustalałem. Dla 2 × 25 pytań zabrało to 61 min. `run_bench.sh` sprawdza budżet 900 s tylko przed
  startem modelu, nie w trakcie – stąd przycięcie dalszych faz.
- `--pick 2` wybrał gemma3:4b i qwen2.5:3b (p95, potem JSON).

## 3. N5 – prefiks i zimny start (4 wątki, 1,6 GHz bez turbo)

Prefiks routera: **1 644 tokenów** (qwen2.5, llama3.2), **1 667** (qwen3.5), **1 726** (gemma3 – inny tokenizer). Zimny start przy
4 wątkach: **87–118 s**, z czego ładowanie wag tylko 5–10 s, reszta to przetworzenie prefiksu (19–22 tok/s). Przy W2 (3 wątki)
pierwsze pytanie gemma3:4b w B: **135 s** (9 + 115 s prompt). Luki L1–L10 (+10–15 % prefiksu) dodadzą ok. 10–15 s.
**Wniosek dla k4/k8: rozgrzewanie modelu przy starcie usługi `chat` (jedno pytanie z pełnym prefiksem) i `keep_alive` stały.**
Bez tego pierwsze pytanie po restarcie trwa ponad 2 min.

## 4. N4 – czy prompt SQL / wątku wypycha prefiks routera

| Pytanie (gemma3:4b, W2) | Tokeny | Prompt [s] | Razem [s] | Stan pamięci prefiksu |
| --- | ---: | ---: | ---: | --- |
| S01 (pierwsze SQL, po B) | 610 | 39,9 | 65,4 | prompt SQL liczony w całości |
| S02 | 614 | 39,8 | 53,9 | **też w całości** – nie powtórzył prefiksu SQL z S01 (przyczyny nie znam; do k5) |
| H01 (wątek, pierwsze po SQL) | 2 052 | **137,8** | 147,0 | **zimne – SQL wypchnął prefiks routera** |
| H02 (ta sama historia, inna minuta) | 2 058 | 26,3 | 32,8 | prefiks routera ciepły, historia liczona od nowa |
| H03 (ta sama minuta co H02) | 2 052 | 1,6 | 7,6 | ciepłe w całości |
| C Q01 (pierwsze w C, po wątku) | 1 726 | 2,5 | 12,9 | **ciepłe** – wątek dzieli prefiks z routerem |

H02 i H03 mają tę samą historię 6 wymian. Różnica 26 s vs 1,6 s wynika z tego, że w promptcie pomiaru „Now:” (z dokładnością do
minuty) stoi **przed** historią: zmiana minuty unieważnia całą historię w pamięci prefiksu.

**Wniosek (wymaganie do rozdz. 6 k0, dla k4 i k5):** przy `OLLAMA_NUM_PARALLEL=1` jedno pytanie SQL kasuje pamięć prefiksu
routera – następne pytanie routera kosztuje ok. 2 min. Wątek pamięci nie psuje, jeśli historia stoi zaraz po stałym prefiksie,
rośnie tylko na końcu, a „teraz” idzie **za** historią, obok pytania (inaczej co minutę ok. 25 s straty). Do wyboru w k4/k5: (a) wspólny początek promptu routera i SQL (katalog i urządzenia jako wspólny
prefiks), (b) ponowne rozgrzanie routera w tle po pytaniu SQL, (c) `NUM_PARALLEL` 2 (więcej RAM na KV – niezmierzone).
Ścieżka SQL sama trwa 54–65 s przy W2, czyli ponad cel P10 p95 45 s – cel dla Q18 do ustalenia w k5.

## 5. Wariant CPU – B, C i wpływ na produkcję

| Faza | Czas p50 / p95 [s] | Wiek `link_status` p99 / maks. [s] | Maks. odstęp `link_status` [s] | Odstępy > 2 s | Wiersze/s real / sim | `MemAvailable` min. [MiB] | Temp. maks. [°C] |
| --- | --- | --- | --- | ---: | --- | ---: | ---: |
| Linia bazowa | – | 2,0 / 2,0 | 1,00 | 0 | 20,0 / 29,0 | 12 942 | 41 |
| A gemma3:4b (W1) | 10,2 / 13,4 | 1,9 / 2,0 | 1,00 | 0 | 20,0 / 29,0 | 8 127 | 54 |
| A qwen3.5:4b (W1, 61 min) | 68,5 / 73,1 | 1,9 / 2,0 | 1,01 | 0 | 20,0 / 29,0 | 8 661 | 58 |
| B gemma3:4b (W2) | 12,5 / 17,2 | 1,9 / 1,9 | 1,00 | 0 | 20,0 / 29,0 | 8 351 | 55 |
| **C gemma3:4b (W2, 15 min)** | **11,7 / 16,7** (maks. 17,1) | 2,0 / 2,0 | 1,00 | 0 | 20,0 / 29,0 | **8 071** | 54 |
| Linia końcowa | – | 2,0 / 2,0 | 1,00 | 0 | 20,0 / 29,0 | 12 947 | 50 |

Pozostałe fazy (A qwen2.5/llama3.2, S, T) tak samo: `link_status` ≤ 1,01 s, zero odstępów > 2 s, zero wartości ≠ 0;
`meter_status ≠ 0` = 0 s w każdej fazie. Throttling W2: 1 107 okresów, łącznie 1,1 s w 7 min.

- **Produkcja:** `RestartCount` 0 i czasy startu bez zmian we wszystkich `aip-*`, wszystkie `healthy`, `OOMKilled` false;
  `docker logs aip-timescaledb` od 21:40 – `terminated by signal`: 0; `journalctl -k` – segfault: 0 (U4).
- **`analytics`:** przebieg co minutę – mediana 0,7 s w linii bazowej, **1,0 s w fazie A** (maks. 1,2 s), 0,9 s w B–C, 0,8 s na końcu.
  „Ocena stanu” co 5 min – **0,1–0,2 s przez całą noc** (odniesienie 0,1–0,2 s). Odstęp 5–6 min także w linii bazowej.
- **smartWARE `https://127.0.0.1/`:** 36 × HTTP 200, 9–18 ms, bez zmian w fazach.
- Temperatura maks. 58 °C (próg S4 90 °C), taktowanie stałe 1,6 GHz.

## 6. N6 – RAM i `mem_limit` (wzór D12)

Ollama 0.40.21 trzyma wagi w `anon` (`file_mapped` ≤ 1 MiB) – zgodnie z N6 w kryterium zostaje `anon + file_mapped`.
Maks. `anon + file_mapped` z całej nocy: gemma3:4b **4 834 MiB** (faza C), qwen3.5:4b 4 190, llama3.2:3b 3 164, qwen2.5:3b 2 469
(wszystko przy `num_ctx` 8192). D12: × 1,25, w górę do 256 MiB → gemma3:4b **6 144 MiB**, qwen3.5:4b 5 376, llama3.2:3b 4 096,
qwen2.5:3b 3 328. `MemAvailable` hosta pod obciążeniem gemma3:4b min. **8 071 MiB** (P9: ≥ 3 GiB – spełnione z zapasem).

## 7. `meter_status ≠ 0` w dobach 5.12 i 6.12 (obserwacja E2-PLC1, k7c)

Finder, cała doba lokalna (`app_reader`): **5.12 – 396 s (0,46 %), 6.12 – 352 s (0,41 %)**. W zakresie dób 25.11–1.12
(0,35–0,57 %), poniżej progu 1 % (K7R-D2 → K0-D3). 4,3 % z okna B0 (5.12, 23:06–23:52) to krótki epizod, nie zmiana poziomu.

## 8. Propozycje do rozdz. 6 planu k0 i `config/chat.yaml` (do review)

| Pozycja | Propozycja | Podstawa |
| --- | --- | --- |
| Modele do porównania w Z8 | **gemma3:4b, qwen2.5:3b, llama3.2:3b**; qwen3.5:4b **poza porównaniem** (p50 68,5 s bez pamięci prefiksu) | rozdz. 2 |
| Model domyślny (tymczasowo, wybór w Z8) | gemma3:4b: najniższe p95, 23/25 narzędzi (inf.), największy RAM | rozdz. 2, 6 |
| `mem_limit` = `memswap_limit` Ollamy (k8) | **6 144 MiB** przy gemma3:4b; przy qwen2.5:3b – 3 328 MiB | rozdz. 6 |
| CPU (k8) | **W2: `cpus` 3, `num_thread` 3** – zmierzony w C (15 min). W1 (4 wątki) też bez wpływu na `link_status`, ok. 1–2 s szybszy, ale zostawia mniej czasu CPU dla produkcji i smartWARE; W3 niezmierzony | rozdz. 5 |
| `num_ctx` | **8192** (zmierzony). Największy prompt + odpowiedź: 2 092 tokenów (wątek), z lukami L1–L10 ok. 2 400 – 4096 by się zmieścił, ale nie był mierzony (RAM, czas) | rozdz. 3, 4 |
| `keep_alive` | **"-1"** (model stale w pamięci) + **rozgrzewanie przy starcie `chat`** | N5 |
| `thread.max_exchanges` | **6** – +326 tokenów; ciepłe 7,6 s, przy zmianie minuty 32,8 s (do poprawy kolejnością w k4) | rozdz. 4 |
| Cel czasu (P10) | **p50 ≤ 20 s / p95 ≤ 45 s – potwierdzony** dla ciepłej ścieżki routera (C: 11,7 / 16,7 s, sam wybór narzędzia). Nie spełniają go: pierwsze pytanie po starcie i po SQL (130–150 s), ścieżka SQL (54–65 s) | rozdz. 4, 5 |
| `MemAvailable` ≥ 3 GiB (P9) | spełnione: min. 8 071 MiB | rozdz. 5 |
| Ollama z katalogiem modeli tylko do odczytu (D7) | bez zmian: próba bez ładowania modelu na `aip-bench` przed 13.12 albo w k8 | – |

Digesty manifestów (SHA-256 pliku manifestu w `aip_ollama`, zgodne z B0) – w `config/chat.yaml`.

## 9. Pytania do architekta

1. **qwen3.5:4b** – wykluczyć z Z8 (propozycja) czy dołączyć mimo czasu? W Z8 jego 25 pytań to ok. 30 min nocy.
2. **W3 i `num_ctx` 4096** – nie zmierzone. Dołączyć jako krótką fazę do nocy Z8 (ok. 15 min, gemma3:4b), czy zostajemy przy W2 / 8192?
3. **N4 (prefiks po SQL)** – który wariant (a)–(c) do k4/k5? Proponuję (a) + (b): wspólny początek promptów i rozgrzanie routera
   w tle po pytaniu SQL; (c) zwiększa RAM bez pomiaru.

Pliki wyników na IPC: `~/aip-bench/*-20261206-2145.*` (results, probe, phases, impact, stats, smartware, run). Na produkcji nic
nie zmieniałem. Do PLC nic nie pisałem.
