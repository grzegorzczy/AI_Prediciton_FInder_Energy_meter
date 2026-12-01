# E5-k5 – plan: wdrożenie oceny stanu na produkcję i przebieg wsteczny od 5.09

Data: 2026-12-02. Podstawa:
- `e5-k4-report-review.md` (K4R-U1 – plan przed wdrożeniem, K4R-U2 – zawartość raportu);
- decyzje Grzegorza: D9 – 256 MiB; restart także symulatora (1.12); `condition_state` poza CLAUDE.md (2.12).

**Stan produkcji (2.12, odczyt):**
- `~/ai-predykcja` na `d9b7971`, czysty katalog roboczy;
- 7 kontenerów `aip-*` healthy;
- dysk: 865 GB wolne;
- pamięć: używane 1,7 z 15,7 GB.

**Cel:**
- migracja 019;
- nowy kod `analytics` (ocena stanu, 256 MiB) i `simulator` (akceptuje blok `condition`);
- przebieg wsteczny od 5.09;
- pętla oceny stanu na żywo.

`collector`, `ingest`, broker, baza i Grafana – **bez restartu**. Ich kod czyta nowy config bez zmian; sprawdził to pełny zestaw testów w k4. Grafana dopiero w k6.

## Okno czasowe

**Poza pracą pompy:** pn–pt po 22:00, sob. po 14:00 albo niedziela. Wtedy luka symulatora nie trafia w minuty oceny (D3), nie tworzy fałszywego „startu” pompy ani zdarzenia `machine`.

**Termin:** pierwsze okno po „ok” Grzegorza – **dziś, 2.12 (środa), od 22:15** albo kolejny wieczór. Całość ok. 30–45 min plus godzina obserwacji pętli.

Długie kroki (restart symulatora, przebieg wsteczny) uruchamiam skryptem odłączonym od ssh (`setsid`, log w `~/aip-e5k5/`), jak w E4-k4 (K4-U2).

## Kroki (kolejność wiążąca)

| # | Krok | Kontrola (do raportu) |
| --- | --- | --- |
| **B1** | **Stan przed**, każdy kontener `aip-*`: commit, `StartedAt` i `RestartCount`. Ponadto: liczba migracji, rozmiar bazy, real / sim wierszy na sekundę (ok. 20 / 29), `docker stats`, ostatnia minuta `energy_state_1m` i `pump_1m` | odczyty |
| **B2** | **Kopie obrazów do powrotu:** `docker tag aip-analytics:local aip-analytics:pre-e5k5`, `docker tag aip-simulator:local aip-simulator:pre-e5k5`. Usunięcie testowego `aip-analytics:k4test` (z pomiaru k4) | `docker images` – obie kopie są |
| **B3** | `git pull --ff-only` (commit z planem k5); `docker compose config -q`; **budowa obrazów bez restartu:** `docker compose build analytics simulator` (błąd budowania, np. brak PyPI = stop, produkcja bez zmian) | `git log -1`; config OK; obrazy zbudowane, rozmiar `analytics` |
| **B4** | **Migracja 019:** `docker compose up -d --build migrate` | `schema_migrations` = 19; tabele `anomaly_models`, `anomaly_scores` (hypertable, kompresja, retencja), `trend_daily`, `events`, `condition_state`; uprawnienia `app_analytics` i `app_reader`; `StartedAt` pozostałych kontenerów bez zmian |
| **B5** | **Symulator:** `docker compose up -d --build --no-deps simulator` | czas startu (log: pierwszy wiersz sim), luka sim (ostatni wiersz przed i pierwszy po), healthy, sim 29 wierszy/s; real 20 wierszy/s przez cały czas; brak nowego „startu” pompy (pompa stoi – poza pracą) |
| **B6** | **`--fill-gaps`** dla luki: `docker compose run --rm simulator-tools python -m simulator.backfill --from <luka − 5 min> --to <luka + 5 min> --fill-gaps --devices meters`, potem to samo z `--devices pump` | log narzędzia: „po 0” brakujących minut |
| **B7** | **Zatrzymanie starej analityki:** `docker compose stop analytics`. Energia nie gubi minut – po starcie liczy od ostatniej minuty minus 2 h | ostatnia minuta `energy_state_1m` przed zatrzymaniem |
| **B8** | **Przebieg wsteczny od 5.09** w osobnym kontenerze (osobny szczyt pamięci, K0-U5), obrazem z B3: `docker compose run --rm --no-deps analytics sh -c 'python -m analytics.main condition-replay --from 2026-09-05T00:00:00+02:00; rc=$?; cat /sys/fs/cgroup/memory.peak; exit $rc'`. Tabele są puste – bez odmowy i bez `--overwrite-live` | kod wyjścia 0; log: minuty, wyniki IF, doby trendu, zdarzenia, czas; **`memory.peak` przebiegu wstecznego**; model IF: wersja, 20 500 minut nauki, pokrycie 100 % |
| **B9** | **Start pętli:** `docker compose up -d --no-deps analytics` (obraz z B8). Pętla przejmuje od stanu z B8: energia dolicza minuty z przerwy B7, ocena stanu liczy minuty od końca B8 | log: przebieg energii bez `BŁĄD`, „ocena stanu: …” co 5 min bez `BŁĄD`; healthy; `condition_state.pump_minutes` przyrasta; **wersja configu energii = `3953965bf19a6a1b`** (`energy_state_1m` z ostatnich 10 min) |
| **B10** | **Migracja 020 `data_windows`:** okno `deploy` (restart symulatora – luka sim; dane real bez przerwy) i `sim_backfill` (praca `--fill-gaps`), granice z bazy i logów; `docker compose up -d --build migrate` | `schema_migrations` = 20; okna w bazie |
| **B11** | **Obserwacja pętli przez co najmniej godzinę** | `memory.peak` kontenera `aip-analytics` (**pętla**, osobno od B8), `docker stats` wszystkich `aip-*` przy sumie limitów 2 816 MiB, `RestartCount` bez zmian, rozmiar bazy przed i po |
| **B12** | **Kryterium etapu (pkt 1)** z produkcji, porównanie z k3 (sekcja niżej) | tabela w raporcie |
| **B13** | Raport `e5-k5-report.md`, stop | – |

## Kryteria zatrzymania

Gdy którekolwiek wystąpi – przerywam, wracam do poprzedniego stanu i opisuję to w raporcie:
- migracja 019 albo 020 z błędem (kod ≠ 0, ERROR w logu `migrate`);
- `analytics` albo `simulator` kończy się błędem configu (kod 2, `ConfigError`) albo restartuje w pętli (`RestartCount` rośnie);
- kontener `aip-*` unhealthy dłużej niż 2 min;
- dane real < 18 wierszy/s dłużej niż 60 s albo błędy ingestu w logu;
- przebieg wsteczny z kodem ≠ 0 (3 – odmowa przy pustych tabelach oznacza nieoczekiwany stan; 1 – błąd bazy) albo `memory.peak` > **80 % limitu (205 MiB)**;
- pętla: `memory.peak` > 80 % limitu, `energy_state_1m` nie przyrasta dłużej niż 5 min, „ocena stanu nieudana” w trzech przebiegach z rzędu.

## Powrót

1. `docker compose stop analytics simulator`
2. `git checkout d9b7971` – stary config bez bloku `condition`, którego stary kod nie zna
3. `docker tag aip-analytics:pre-e5k5 aip-analytics:local` oraz `docker tag aip-simulator:pre-e5k5 aip-simulator:local`
4. `docker compose up -d --no-build --no-deps analytics simulator`
5. `--fill-gaps` dla luki sim – starym obrazem `simulator-tools`, czyli tym samym obrazem `aip-simulator:local`

Uwagi:
- **019 i 020 zostają.** Tylko dodają obiekty, a stary kod ich nie używa.
- Wyniki oceny stanu w nowych tabelach zostają i nie przeszkadzają; przy ponownym wdrożeniu przebieg wsteczny z `--overwrite-live` albo od pustych tabel.
- Powrót do `main` dopiero po wyjaśnieniu przyczyny i poprawce (nowy krok z review).

## Kryterium etapu – co podam w raporcie (K4R-U2)

**Porównanie produkcji z k3 (prawdziwe minuty z CSV):**

| Wielkość | k3 | k5 (produkcja) |
| --- | --- | --- |
| Ostrzeżenie z drgań (mediana 15 min ≥ 1,8) | 20.10 10:02 | `events` vibration – `opened_at` |
| Ostrzeżenie z trendu (górna ≤ 30) | 19.11 | `events` trend – `transitions[0]` (doba z `opened_day`) |
| Alarm z trendu (dolna ≤ 14) | 29.11 – 15,3 dnia (13,8–16,8) → 14.12 | `transitions` alarm; prognoza z `trend_daily` tej doby |
| Prognoza „dziś” | 1.12: 13,1 (11,8–14,4) → 14.12 | `trend_daily` ostatniej zakończonej doby |
| Przekroczenie 4,5 mm/s | model: 12–14.12 | jeszcze nie – faktyczna data w k7 |
| Wyprzedzenie Alarmu | ok. 14–15 dni | z dat wyżej |
| Isolation Forest – pierwsza Informacja, odsetek minut poza progiem | 23.11; 0,50 / 2,77 / 53,5 / 88,8 % | `events` anomaly, `anomaly_scores` według okresów |

Dla porównania z k3 uruchamiam też zapytanie z danych do 1.12. Różnice mogą wyjść tylko z danych po 1.12 i z zapasu minut na granicach; jeśli się pojawią, wyjaśnię je w raporcie.

**Ponadto w raporcie:**
- zdarzenia otwarte „dziś” – rodzaj, poziom, od kiedy, `source`;
- diagnostyka danych z historii:
  - `plc_offline` – znane okna: wgrania PLC, restart IPC 27.11, przeniesienie kabla;
  - `meter_errors` – Finder 0,35–0,57 % doby, więc bez zdarzeń;
  - `idle_waste` – postoje pakowaczki od 1.12, krótsze niż 30 min, więc bez zdarzeń;
- czas przebiegu wstecznego;
- `memory.peak` osobno dla przebiegu wstecznego (B8) i pętli (B11);
- wersja configu energii (bez zmian), luka symulatora i wynik `--fill-gaps`;
- zdanie z K3R-U3: Informacja z IF przyszła **po** Ostrzeżeniach z drgań i trendu – potwierdza dryf, nie wyprzedza.

## Ryzyka

| Ryzyko | Postępowanie |
| --- | --- |
| Restart symulatora: długi start (przeliczenie pamięci sum dobowych, jeśli klucz obejmuje zmieniony config) | mierzony; poza pracą pompy; luka uzupełniana `--fill-gaps` |
| Przebieg wsteczny wolniejszy na bazie niż na CSV (88 dób odczytu `pump_1m_calc` z agregatu w czasie rzeczywistym, `link_status` co sekundę od 23.11) | szacunek: kilka minut; postęp w logu; energia w tym czasie stoi (B7), a po starcie dolicza z zapasem 2 h – nie gubi minut |
| Przebieg wsteczny otworzy wiele zdarzeń `plc_offline` z historii (testy PLC, zanik zasilania, przeniesienie kabla) | to zgodne z D10 – kategoria `data`, nie maszyna; podam listę z oknami `data_windows` obok |
| Obraz `analytics` 413 MB (pobieranie pakietów z PyPI podczas `build` na IPC) | budowa w B3, przed migracją i restartami – przy błędzie stop, produkcja bez zmian (poza `git pull` – powrót `git checkout d9b7971`) |
| Grafana nie zna nowych tabel | do k6; nic nie psuje |

Czekam na review i „ok”.
