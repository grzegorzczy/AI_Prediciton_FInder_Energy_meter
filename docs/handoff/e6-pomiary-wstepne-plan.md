# E6 – plan pomiaru wstępnego modeli lokalnych na IPC (M)

Data: 2026-12-04. Podstawa: `e6-decyzje.md` (sekcja 15 M1–M7, D3, D7, D12, D13, A1–A3) i decyzja K7aR-U1 (`docs/decisions.md`).
Etap 5 zamknięty w k7b (`e5-k7b-visual-review.md`). Na IPC nic jeszcze nie uruchamiałem i nic nie pobierałem.

## 1. Co i po co

Zanim powstanie kod czatu, mierzę na IPC (CPU, bez GPU):
1. czas odpowiedzi czterech kandydatów (qwen2.5:3b, llama3.2:3b, gemma3:4b, qwen3.5:4b) z realnym promptem routera (D1, D3, D13);
2. RAM i CPU Ollamy w kontenerze z limitami;
3. wpływ na produkcję: collector (odstępy i wiek odczytów Findera, wiersze/s), `analytics`, baza, smartWARE.

Z wyników powstaną:
- `mem_limit` Ollamy (wzór D12);
- wariant CPU (W1–W3);
- `num_ctx` i `keep_alive`;
- lista modeli do porównania trafności w k8.

Trafności tu nie mierzę, bo nie ma jeszcze narzędzi. Wybrane narzędzie zapisuję tylko informacyjnie.

**Granice (A1–A3):**
- osobny projekt Compose `aip-bench`, bez wspólnych sieci z `ai-predykcja`, bez `depends_on`;
- bez zmian w produkcyjnym `docker-compose.yml`, `config/`, bazie i kontenerach;
- do bazy produkcyjnej tylko `SELECT` kontem `app_reader` (`docker exec aip-timescaledb psql -U app_reader`, jak w k7b);
- pomiar najpóźniej 11.12, a od 13.12 żadnego obciążenia prawdziwym modelem;
- bez `sudo`.

## 2. Pliki

| Plik | Zawartość |
| --- | --- |
| `docker-compose.bench.yml` | `name: aip-bench` (chroni przed pomyłką bez `-p`).<br>Usługa `ollama`: obraz `ollama/ollama:<tag>@sha256:<digest>` – tag i digest wpisuję w B0 po pobraniu, osobnym commitem przed wieczorem.<br>Wolumen o stałej nazwie `aip_ollama` – modele zostają na etap 6.<br>Port `127.0.0.1:11434:11434`.<br>`mem_limit` = `memswap_limit` = 7g.<br>`cpu_shares` 128; `cpus` i `cpuset` ze zmiennych `BENCH_CPUS` / `BENCH_CPUSET` (warianty W1–W3).<br>Środowisko: `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=${BENCH_MAX_LOADED:-1}`, `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_KEEP_ALIVE=30m`.<br>Sieć własna `aip-bench_default` (zwykły most z wyjściem, bo z niej pobieram modele; produkcja dostanie sieć `internal` – D7). Bez healthchecku zależnego od produkcji. |
| | Usługa `bench` (profil `client`): obraz `aip-pytest:local` – jest już na IPC, zbudowany z `python:3.12.16-slim-trixie@sha256:5e2b…` (ten sam digest co usługi) i ma PyYAML 6.0.4, więc nic nie pobiera.<br>Montuje `tests/bench` tylko do odczytu i `~/aip-bench` do zapisu.<br>Tylko sieć `aip-bench_default`, bez haseł i bez `aip_backend`. |
| `tests/bench/llm_bench.py` | Klient, tylko biblioteka standardowa i PyYAML.<br>Wysyła do `/api/chat` z `format` = JSON Schema odpowiedzi routera (`{"tool", "args"}`), `temperature` 0, stały `seed`, `num_ctx` i `num_thread` z argumentów, `think: false` dla qwen3.5.<br>Zapisuje wiersz CSV na zapytanie: model, wariant, faza, id pytania, powtórzenie, `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration`, `total_duration`, czas klienta, JSON poprawny, narzędzie (vs oczekiwane), skrót odpowiedzi (SHA-256 – do zgodności w powtórce).<br>Tryby: `router`, `sql`, `thread` (historia 6 wymian), `docs` (kontekst ok. 1 500 tokenów, odpowiedź ≤ 200), `embed` (200 fragmentów → fragmenty/s), `concurrent` (2 naraz), `soak` (pytania bez przerwy przez N min).<br>Przerywa się sam, gdy istnieje plik `~/aip-bench/STOP` (ustawia go sonda). |
| `tests/bench/router_prompt.md` | Stały prefiks: instrukcja (tylko JSON, wybór narzędzia, `clarify` / `out_of_scope`, A4), katalog, lista urządzeń.<br>Zmienna końcówka: „teraz” (Europe/Warsaw), poprzednie wywołanie (D4), pytanie.<br>Urządzenia i aliasy wstawia skrypt z `config/devices.yaml` montowanego tylko do odczytu (zasada 3 – w plikach `tests/bench` nie ma id urządzeń). |
| `tests/bench/tools_catalog.json` | T1–T11 + `sql`, `clarify`, `out_of_scope` z parametrami i dozwolonymi wartościami (D2, D3) jako JSON Schema; z niego też `format` odpowiedzi. |
| `tests/bench/questions.yaml` | Q01–Q20 + R1–R5 (D13): pytanie, oczekiwane narzędzie i rodzaj okresu.<br>Urządzenia jako aliasy z pytania; oczekiwane id wyliczam z `devices.yaml` przy starcie, więc w pliku ich nie ma. |
| `tests/bench/sql_prompt.md`, `docs_prompt.md`, `embed_chunks.txt` | Prompt ścieżki SQL (opis proponowanych widoków `chat_*` z D5 – tylko tekst, bez bazy); prompt z fragmentami dokumentów (tekst z repo, `docs/*.md`); 200 próbnych fragmentów z `docs/*.md`. |
| `tests/bench/impact_probe.sh` | Sonda na hoście, co 5 s, do `~/aip-bench/probe-<data>.csv`. Mierzy:<br>– temperaturę i MHz (sysfs);<br>– `MemAvailable`, load;<br>– cgroup Ollamy: `memory.stat` (`anon`, `file`, `file_mapped`, `pgmajfault`), `memory.peak`, `memory.events`, `cpu.stat` (`nr_throttled`, `throttled_usec`) – ścieżka jak w `mem-anon.sh`;<br>– stan produkcji: `docker inspect` (`RestartCount`, health, `OOMKilled`);<br>– wiek ostatniego odczytu Findera – jedno `SELECT` kontem `app_reader`, id licznika z argumentu `--device` (polecenie w planie);<br>– co 10 s `docker stats --no-stream`.<br>Automatycznie egzekwuje S1–S4 (rozdz. 5). |
| `tests/bench/impact_report.sql` | Zapytania po fakcie (tylko `SELECT`, `app_reader`, `statement_timeout` 60 s, parametry `psql -v`):<br>– odstępy między odczytami Findera (maks., p99, liczba > 2 s) i wiersze/s `real` / `sim` w oknach 10 s, osobno dla każdej fazy (granice z `phases.csv`);<br>– odniesienie: linia bazowa. |
| `tests/bench/run_bench.sh` | Dyrygent nocy (`setsid`, log `~/aip-bench/run-<data>.log`): fazy z rozdz. 4 po kolei, `phases.csv` z czasami.<br>Twardy koniec 00:45 – czego nie zdąży, pomija w kolejności: docs/embeddingi → wątek → SQL → faza B.<br>Na końcu zawsze `docker compose -p aip-bench stop` i linia końcowa. |
| `tests/bench/summarize.py` | CSV → tabele T1–T3 do raportu (p50 / p95 / maks., tok/s, RAM). |
| `tests/test_bench_files.py` | Testy na `aip-test`, bez modelu:<br>– katalog i pytania się parsują;<br>– każde narzędzie z pytań jest w katalogu;<br>– w `tests/bench` brak id urządzeń;<br>– compose ma `name: aip-bench`, nie ma sieci `aip_backend` ani `env_file`, ma port tylko na 127.0.0.1 i `mem_limit`;<br>– `impact_report.sql` ma wyłącznie `SELECT`. |

Plików produkcji nie zmieniam. Nowy wpis w `.gitignore` nie jest potrzebny – wyniki trafiają na IPC do `~/aip-bench`, poza repo.

## 3. Polecenia na IPC (po „ok”, w kolejności)

Pliki trafiają do `~/ai-predykcja-dev` tak jak przy testach (tar przez ssh). Wszystko uruchamiam stamtąd, zawsze z `-p aip-bench -f docker-compose.bench.yml`. Katalog `~/ai-predykcja` (produkcja) – tylko odczyt.

**B0 – przygotowanie (dzień, bez obciążenia modelem)**

```sh
lscpu -e; nproc; free -m; df -h /var/lib/docker ~; cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort | uniq -c
for z in /sys/class/thermal/thermal_zone*; do echo "$z $(cat $z/type) $(cat $z/temp) $(cat $z/trip_point_*_type 2>/dev/null | tr '\n' ' ')"; done
docker stats --no-stream; sh ~/ai-predykcja/docs/ops/mem-anon.sh
docker exec aip-timescaledb psql -U app_reader -d energy -c "SELECT name, default_version FROM pg_available_extensions WHERE name IN ('vector','vectorscale')"
# pobieranie WYŁĄCZNIE przez sondę + pull_models.sh (U2, rozdz. 9) – nigdy ręczną pętlą:
setsid nohup sh tests/bench/impact_probe.sh --run b0 </dev/null >/dev/null 2>&1 &   # potem ≥ 10 min odniesienia
sh tests/bench/pull_models.sh --image ollama/ollama:<najnowszy stabilny tag z dnia>   # rozmiar, czas, digest → commit
docker compose -p aip-bench -f docker-compose.bench.yml up -d ollama        # BENCH_CPUS=4
sh tests/bench/pull_models.sh                                               # modele po kolei, czasy w ~/aip-bench/pulls.csv
docker exec aip-bench-ollama-1 ollama list; for m in …; do docker exec aip-bench-ollama-1 ollama show $m; done
docker compose -p aip-bench -f docker-compose.bench.yml stop               # do wieczora zatrzymana
```

**Wybór CPU do W3.** Z `lscpu -e` biorę 3 rdzenie fizyczne bez rdzenia 0, po jednym wątku na rdzeń (np. 1,2,3, jeśli rodzeństwo HT to 4–7). Wpisuję je do raportu B0, bez zgadywania. `passive` / `trip_point` strefy CPU to próg S4.

**Próba bez obciążenia, dzień (5 min):** jedno pytanie na najmniejszym modelu (`llm_bench.py --mode router --limit 1`). Sprawdzam tylko, czy klient, CSV i sonda działają – S1–S3 aktywne. To jedyne obciążenie modelem w dzień; uzasadnienie w rozdz. 6.

**Wieczór** (jedno polecenie, odłączone od ssh):

```sh
setsid nohup sh tests/bench/run_bench.sh --until 00:45 --temp-limit <próg S4 z B0> [--cpuset <3 rdzenie z B0>] [--smartware <adres z B0>] </dev/null >/dev/null 2>&1 &
# id PLC, metryka łącza i liczniki skrypt bierze sam z config/devices.yaml (zasada 3); log: ~/aip-bench/run-<data>.log
```

## 4. Harmonogram wieczoru (pn–pt, P1)

Propozycja: **wtorek 8.12, 22:00**, rezerwa śr 9.12 albo czw 10.12. Najpóźniej 11.12, bo od 13.12 obowiązuje A3.

| Czas | Faza | Szczegóły |
| --- | --- | --- |
| 22:00–22:30 | Linia bazowa | Ollama zatrzymana; sonda i `mem-anon.sh` |
| 22:30–23:15 | **A** | każdy z 4 modeli, W1, `num_ctx` 8192: zimny start → 25 pytań → te same 25 drugi raz → 2 naraz → wyładowanie (`keep_alive` 0) + 3 min przerwy |
| 23:15–23:40 | **B** | 2 najlepsze z A (p95, potem JSON) × W2 i W3, po 25 pytań. Zmiana wariantu: `up -d --force-recreate ollama` z innymi `BENCH_*` (tylko `aip-bench`). Dla lepszego `num_ctx` 4096, jeśli prompt + odpowiedź < 3 000 tokenów |
| 23:40–00:05 | SQL, wątek, 6B | SQL: 2 pytania; wątek: 3 pytania z historią 6 wymian; dokumenty: 3 pytania; embeddingi: 4 modele × 200 fragmentów, z `BENCH_MAX_LOADED=2` (RAM przy dwóch modelach) |
| 00:05–00:20 | **C** | 15 min ciągłych pytań – najlepszy model, rekomendowany wariant |
| 00:20–00:35 | Linia końcowa | `docker compose -p aip-bench stop`, sonda dalej |
| 00:45 | Twardy koniec | `stop` niezależnie od stanu |

**Szacunek czasu A:**
- dla 3–4B na tym CPU zgaduję ok. 10–15 s na pytanie po zapamiętaniu prefiksu, a pierwsze z ładowaniem 30–90 s;
- 4 × (52 pytania + ładowanie) ≈ 40–50 min.

Jeśli A się przeciągnie, dyrygent przycina resztę według kolejności z rozdz. 2. C i linia końcowa zostają zawsze.

**Rano:** `impact_report.sql`, logi `analytics` z okna nocy (`docker logs aip-analytics --since … | grep "ocena stanu"` – czasy przebiegów, odniesienie 0,1–0,2 s), `mem-anon.sh`, `summarize.py` → `e6-pomiary-wstepne.md` (M7).

smartWARE: `curl -sk -o /dev/null -w "%{http_code} %{time_total}"` na stronę główną smartWARE – przed, co 5 min w trakcie i po. Adres strony biorę z `ss -ltn` / dokumentacji (porty 80/443); jeśli nie jest jednoznaczny, pytam (zasada 7).

## 5. Kryteria zatrzymania (S1–S5)

| Id | Warunek | Działanie | Kto pilnuje |
| --- | --- | --- | --- |
| S1 | wiek odczytu Findera > 5 s dłużej niż 30 s albo odstęp między odczytami > 5 s | natychmiast `docker compose -p aip-bench stop`, plik `STOP`, zapis, koniec pomiaru | sonda (wiek – co 5 s); odstęp – też po fakcie z `impact_report.sql` |
| S2 | restart, `unhealthy` albo `oom_kill` w kontenerze produkcji `aip-*` (bez `aip-bench-*`) | jak S1 | sonda |
| S3 | `MemAvailable` hosta < 2 GiB | jak S1 | sonda |
| S4 | temperatura CPU ≥ punkt `passive` z B0 | pauza (plik `PAUSE`) do spadku o 5 °C, dalej tylko W2 / W3 | sonda + dyrygent |
| S5 | cokolwiek wymagałoby `sudo` albo zmiany w projekcie `ai-predykcja` | stop i pytanie do Grzegorza | ja |

**Dodatkowo (K7aR-U1):** segfault w dzienniku jądra (`journalctl -k`) w trakcie pomiaru = S2, nawet bez restartu kontenera. Sprawdzam go po fakcie i w sondzie co 60 s.

Wiek danych mierzony co 5 s z bazy jest zgrubny – zapytanie samo widzi opóźnienie ingestu. Dlatego S1 ma 30 s ciągłości, a dokładne odstępy liczy `impact_report.sql`.

## 6. Droga powrotu

- `docker compose -p aip-bench -f docker-compose.bench.yml down` – **bez `-v`**, modele zostają w `aip_ollama`.
- Produkcja niezmieniona, więc nic więcej do cofania.
- Pełne usunięcie, tylko na życzenie Grzegorza: `docker volume rm aip_ollama` i `docker image rm ollama/ollama:<tag>`.

**Uwaga do review:** sekcja M3 dopuszcza B0 w dzień, ale bez obciążenia. Próba z jednym pytaniem w dzień (rozdz. 3) to ok. 1–2 min pracy CPU przy aktywnych S1–S3. Jeśli architekt woli bez niej, robię ją o 21:45 przed linią bazową.

## 7. Miejsce na dysku (szacunek, B0 zmierzy)

| Pozycja | Szacunek |
| --- | --- |
| Obraz `ollama/ollama` | ok. 3–5 GB rozpakowany. Zawiera biblioteki GPU, których nie używamy – dokładnie w B0 |
| Modele LLM (wg biblioteki Ollamy, kwantyzacja domyślna) | qwen2.5:3b ok. 1,9 GB; llama3.2:3b ok. 2,0 GB; gemma3:4b ok. 3,3 GB; qwen3.5:4b 3,3–4,0 GB → **ok. 10,5–11 GB** |
| Modele embeddingów | bge-m3 ok. 1,2 GB; qwen3-embedding:0.6b ok. 0,6 GB; embeddinggemma ok. 0,6 GB; nomic-embed-text ok. 0,3 GB → **ok. 2,7 GB** |
| Klient | 0 (obraz `aip-pytest:local` już jest) |
| Wyniki CSV i logi | < 50 MB |
| **Razem** | **ok. 16–19 GB**; wolne 865 GB (odczyt 2.12, k5) – `df` w B0 |

Pobieranie ok. 16 GB – czas zależy od łącza internetowego zakładu (port `enp2s0` ma 100 Mb/s, więc co najmniej ok. 25 min). Zmierzę w B0.

## 8. Kolejność pracy po „ok”

1. Pliki z rozdz. 2 + `tests/test_bench_files.py` → testy na `aip-test` → reviewer → commit.
2. B0 (dzień) → commit z digestem obrazu Ollamy → krótki wpis do raportu (CPU, termika, rozszerzenia, rozmiary).
3. Wieczór wg rozdz. 4 → rano raport `e6-pomiary-wstepne.md` (M7) i propozycja `e6-k0-plan.md` → stop, review.

## 9. Uwagi z review (`e6-pomiary-wstepne-review.md`, OK Z UWAGAMI) – wiążą zamiast odpowiednich miejsc wyżej

**Terminy (Grzegorz, zmiana 5.12 – zastępuje terminy z 4.12 i rozdz. 4):** B0 **sobota 5.12 wieczorem** (albo niedziela 6.12 rano),
próba z jednym pytaniem zaraz po B0; noc pomiaru **niedziela 6.12 od 22:00** (twardy koniec 00:45); rezerwa **pn 7.12 – wt 8.12**.
Raport `e6-pomiary-b0.md` w jednym commicie z digestem obrazu Ollamy. Model niepobrany w całości → noc bez niego (N2).
S1 w czasie pobierania → przerwa, raport i decyzja Grzegorza o dokończeniu przed nocą (zamiast „po 22:00 tego samego dnia”).
Granice A3 bez zmian (najpóźniej 11.12, od 13.12 bez obciążenia modelem).

**U1 – S1 liczony z `link_status`, nie z odczytów Findera (E2-PLC1).**
- Sprawdzone 4.12 (`app_reader`, 60 min): `link_status` urządzenia PLC (id i nazwa metryki z `config/devices.yaml`: `plc.id`, `link_metric`) ma odstęp p50 = p99 = maks. = **1,00 s**. Według `docs/status-codes.md` jest publikowany w każdym cyklu, także przy `meter_status` ≠ 0 i przy niedostępnym PLC.
- `meter_status` też ma 1,00 s, ale znika przy `link_status` ≠ 0, więc S1 go nie używa.
- **S1 (nowe brzmienie):** wiek ostatniego `link_status` > 5 s dłużej niż 30 s albo odstęp między kolejnymi `link_status` > 5 s.
- `impact_report.sql` liczy odstępy i wiek z `link_status`. **Sekundy z `meter_status` ≠ 0 podaje osobno dla każdej fazy**, obok odstępów. Odstępy odczytów Findera (`voltage`) zostają tylko informacyjnie.
- Jeśli S1 zadziała w linii bazowej (Ollama zatrzymana), pomiar jest nieważny: stop, raport, bez powtarzania tej nocy.

**U2 – pobieranie w B0 idzie tym samym łączem `enp2s0` (100 Mb/s) co Modbus TCP.**
- Najpierw 10 min sondy bez pobierania (odniesienie).
- Potem sonda z S1–S3 aktywna przez całe pobieranie.
- Obraz i modele pobierane **po kolei**, nigdy równolegle. Pobieranie robi `tests/bench/pull_models.sh`: przed każdym modelem sprawdza `STOP`, a sonda w czasie pobierania przerywa bieżące `ollama pull`.
- Zadziałanie S1 przerywa pobieranie; dokończenie po 22:00 tego samego dnia.
- Raport B0: czas pobierania każdej pozycji i odstępy `link_status` w trakcie vs odniesienie.

**U3 – zapytanie sondy o wiek:**
- ograniczone do `time > now() - interval '2 minutes'` (bez skompresowanych chunków);
- czas samego zapytania zapisywany w CSV;
- to samo zapytanie działa w linii bazowej, więc koszt sondy jest w odniesieniu.

**U4 – segfault bazy (K7aR-U1):**
- podstawowe źródło: `docker logs aip-timescaledb --since <start>` (`terminated by signal`), w sondzie co 60 s i po fakcie;
- `journalctl -k` tylko informacyjnie, jeśli czytelny bez `sudo` (dziś jest – grupa `adm`); bez obchodzenia, gdy nie.

**U5 – S4 i kolejność modeli:**
- jeśli strefa CPU nie ma punktu `passive`, próg = `temp1_crit` z `hwmon` sterownika `coretemp` minus 10 °C (odczyt w B0, wartość do raportu);
- temperatura CPU na początku każdego modelu w fazie A trafia do CSV, bo kolejność modeli może faworyzować pierwszy.

**U6 – brakujący tag modelu:** pomijam i zgłaszam w raporcie B0, **bez podmiany** na inny model bez zgody Grzegorza.

**Decyzje do pytań planu:**
- **Próba w dzień – tak**, po B0: jedno pytanie na najmniejszym modelu, `BENCH_CPUS=2`, sonda z S1–S3 aktywna, potem `stop`.
- **Adres smartWARE** – ustalam w B0; niejednoznaczny → pytanie do Grzegorza.

Zmiana w liście plików (rozdz. 2): dochodzi `tests/bench/pull_models.sh` (U2). Układ (projekt, sieci, fazy, S1–S5) bez zmian.

**Po przeglądzie kodu (agent `reviewer`, 5.12) – doprecyzowania, układ bez zmian:**
- `embed_chunks.txt` nie jest w repo: 200 fragmentów powstaje z `docs/*.md` (krótkie akapity łączone do ≥ 300 znaków), a zestaw zapisuje się z SHA-256 jako `~/aip-bench/embed-chunks-<sha>.json`. W rezerwie i w k8 porównujemy wyniki tylko przy tym samym SHA.
- RAM przy dwóch modelach (M4 pkt 4) mierzę jako najlepszy model czatu + każdy model embeddingów, czyli układ 6B, nie dwa modele embeddingów.
- `--temp-limit` (próg S4 z B0, 60–105 °C) jest obowiązkowy. Sonda odrzuca próg spoza zakresu, np. 0 przy niezaprogramowanym `passive`.
- C i linia końcowa mieszczą się przed twardym końcem (jak w tabeli rozdz. 4). Części opcjonalne startują tylko, gdy ich szacowany czas mieści się przed tą rezerwą.
- `query_ms` sondy to czas całego `docker exec … psql`, nie sam SQL. Ten sam narzut jest w linii bazowej.
- `pull_models.sh` wymaga ≥ 10 min działania sondy (odniesienie). Przy STOP albo martwej sondzie zabija klienta i zatrzymuje Ollamę (`stop ollama`), bo samo zabicie `docker exec` nie kończy pobierania w kontenerze. Sondę uruchamiam przez `setsid nohup`.
- `run_bench.sh` ma strażnika sondy: gdy sonda zginie w trakcie nocy, powstaje STOP, a Ollama zostaje zatrzymana.
- T1: RAM modelu jako maksimum `anon`, `file_mapped` i ich sumy w oknie modelu. `memory.peak` rośnie od utworzenia kontenera, wspólnego dla modeli fazy A, więc nie mówi nic o pojedynczym modelu.

Plan e6-pomiary-wstepne gotowy do przeglądu.
