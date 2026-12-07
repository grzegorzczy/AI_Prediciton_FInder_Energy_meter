# E6 k0 – plan etapu 6A (czat z danymi pomiarowymi)

Data: 2026-12-05. Podstawa: `e6-decyzje.md` (D1–D15, sekcje 16–17, A1–A4), decyzja K7aR-U1 (`docs/decisions.md`),
plan i review pomiaru wstępnego (`e6-pomiary-wstepne-plan.md`, `e6-pomiary-wstepne-pliki-review.md`).
Pomiar wstępny jeszcze się nie odbył (B0 7.12, noc 8.12). Rzeczy od niego zależne oznaczam **[po pomiarze]** i zbieram w rozdz. 6.
Przy tym planie na IPC nic nie uruchamiałem. Testy kroków ruszają dopiero po pomiarze, żeby nie zaburzyć B0 ani nocy.

**Po review (5.12):** `e6-k0-review.md` – OK z uwagami, rekomendacje przyjęte przez Grzegorza. Uwagi U1–U5 są wpisane w kroki
(oznaczenie „(U1)” itd.), decyzje – w rozdz. 8. **k1 zaczyna się dopiero po raporcie z pomiaru i uzupełnieniu rozdz. 6.**

## 1. Granice etapu (wiążą wszystkie kroki)

- **A1:** do końca k7c bez zmian w produkcyjnym `docker-compose.yml`, `config/devices.yaml` i bazie (bez migracji).
  Kroki k1–k7 to kod, testy na laptopie (bez bazy) i na `aip-test`. Produkcja dopiero w k8, po k7c.
- **A3:** od 13.12 00:00 do końca k7c żadnego obciążenia IPC prawdziwym modelem. Testy idą z atrapą modelu (`FakeProvider`).
- **A4:** czat tylko czyta. Polecenia zapisu dostają `out_of_scope`. Jedyny zapis czatu to `chat_log`, przez osobną rolę.
- **k7c ma pierwszeństwo:**
  - 14–16.12 i w dniu wymiany łożyska etap 6 stoi (Claude Code robi jedno naraz);
  - bez restartu `analytics` i `simulator`;
  - **(U5)** sygnał o Alarmie krytycznym może przyjść przed 14.12 – wtedy bieżący krok etapu 6 kończy się na najbliższej granicy
    (commit + raport) i etap stoi do końca k7c;
  - **(U5)** k2 (3 przebiegi migracji na `aip-test`) nie zaczynam w dniu, w którym spodziewany jest start k7c.
- **K7aR-U1:** migracja 021 na produkcję dopiero po ≥ 3 przebiegach na świeżej bazie `aip-test` bez segfaultu. W planie k2 i k8 jest kryterium zatrzymania „awaria bazy przy migracji”.
- **Zasady twarde:**
  - 3 – id urządzeń tylko z `devices.yaml`, aliasy w `config/chat.yaml`;
  - 4 – konta tylko do odczytu z limitem czasu;
  - 5 – chmura wysyła pytanie i schemat, nigdy wyników;
  - 6 – hasła tylko w `.env`;
  - 8 – brzmienie prognozy.
- **Tryb pracy:** każdy krok to plan → kod → pytest → `reviewer` → raport w `docs/handoff/e6-kN-report.md` → stop, review architekta, „ok”.
  `aip-test` – zawsze jeden przebieg naraz, log bazy z datą (K7aR-U1 [b]).

## 2. Układ usługi `chat` (docelowy, powstaje w k1–k7)

```text
services/chat/
  Dockerfile, requirements.txt          python:3.12.16-slim-trixie@sha256:5e2b… (ten sam digest co reszta), zależności przypięte
  src/chat/
    config.py        wczytanie i walidacja config/chat.yaml + devices.yaml (zasada 3)
    periods.py       D2: rodzaje okresów → zakres [od, do) w Europe/Warsaw, compare: previous
    aliases.py       aliasy z odmianą → podpowiedź urządzeń dla routera
    catalog.py       katalog T1–T11 + sql/clarify/out_of_scope → JSON Schema (format Ollamy) i opis do promptu
    db.py            pule połączeń per rola (app_chat, app_chat_sql, app_chat_log), READ ONLY, statement_timeout
    tools/           energy.py (T1–T3, T11), status.py (T4, T5), events.py (T6), pump.py (T7),
                     measurements.py (T8), quality.py (T9), reports.py (T10)
    llm/             base.py (LLMProvider: choose_tool, write_sql), ollama.py, fake.py (atrapa), cloud.py (k7, Gemini – O1)
    router.py        D1: prompt (prefiks + końcówka), wywołanie, walidacja, dopytanie, wątek (D4)
    sqlpath.py       D5: sqlglot, lista dozwolonych, LIMIT, wykonanie rolą app_chat_sql
    render.py        D8: szablony po polsku, formaty liczb i dat, pewność, źródło, (SYMULACJA), zasada 8
    chatlog.py       D11: zapis rolą app_chat_log
    app.py           FastAPI: /api/ask, /api/clarify, /api/csv/{id}, /api/health; HTTP Basic (D10)
    static/          index.html, app.js, style.css – bez frameworka i bez CDN (działa bez internetu)
config/chat.yaml     modele (lista dozwolona, *-cloud zablokowane), Ollama URL, limity zakresów, aliasy, przykłady, wątek, cloud.enabled: false
db/migrations/021_chat.sql
tests/chat/…, tests/chat_reference.sql, tests/chat_questions.yaml, tests/chat_harness.py
```

`tests/bench/tools_catalog.json` (pomiar) to zamrożona migawka katalogu. Od k1 źródłem jest `services/chat/src/chat/catalog.py`.
Test w k1 pilnuje, żeby nazwy narzędzi w obu miejscach się zgadzały. Parametry dodane po pomiarze (rozdz. 4) wydłużą prefiks
promptu o ok. 10–15 %. To trzeba uwzględnić przy `num_ctx` **[po pomiarze]**. Żeby większy katalog nie obniżył trafności małego
modelu **(U1)**: parametry mają wartości domyślne (model podaje tylko to, co odbiega od domyślnego), opisy parametrów są krótkie,
a T8 dostaje przykłady few-shot.

## 3. Kroki k1–k8

### k1 – konfiguracja, katalog, okresy, aliasy (bez bazy, bez modelu)

| | |
| --- | --- |
| Pliki | `config/chat.yaml`; `services/chat/{Dockerfile,requirements.txt}`; `src/chat/{config,periods,aliases,catalog}.py`; `tests/chat/test_config.py`, `test_periods.py`, `test_aliases.py`, `test_catalog.py` |
| Zakres | walidator `chat.yaml`; katalog z dozwolonymi wartościami (D3 + luki L1–L8, L10 i widok cennika z L9 – przyjęte 5.12); **(U1)** wartości domyślne parametrów, krótkie opisy, przykłady few-shot dla T8 w `config/chat.yaml`; `periods.resolve(kind, n/date/from/to, now)` dla wszystkich 15 rodzajów z D2 + `compare: previous`; limity zakresu (92 / 366 / 31 dni) |
| Testy | zamrożony zegar: doby 23 h i 25 h (29.03 i 25.10.2026), tydzień od poniedziałku, „ostatnie N dni” kroczące, `days_ago`, `last_weekend` w poniedziałek i w niedzielę, `compare` dla „tego tygodnia”; każde id aliasu istnieje w `devices.yaml`, każde urządzenie ma ≥ 1 alias, alias nie wskazuje dwóch urządzeń; odmiana („pasteryzatora”, „pompie”, „P-101”); schemat odrzuca nieznane narzędzie i wartość spoza listy; wywołanie bez parametrów opcjonalnych dostaje wartości domyślne (U1); każdy przykład few-shot przechodzi walidację schematu; zgodność nazw z `tests/bench/tools_catalog.json` |
| Gdzie | laptop/`aip-test` (pytest bez bazy) |
| Koniec | testy zielone, `reviewer`, raport |

### k2 – migracja 021: role, widoki `chat_*`, `chat_log` (tylko `aip-test`)

| | |
| --- | --- |
| Pliki | `db/migrations/021_chat.sql`; `db/migrate.py` (role `app_chat`, `app_chat_sql`, `app_chat_log` – LOGIN tylko gdy hasło w środowisku, inaczej NOLOGIN, jak `app_analytics`); `docker-compose.test.yml` (hasła testowe z `run-tests.sh`); `tests/run-tests.sh` (generowanie haseł); `tests/db/test_migration_021.py`; `docs/data-model.md` |
| Zakres | `chat_log` **powstaje** w 021 (w migracjach 001–020 go nie ma) z kolumnami z `data-model.md` + D11; retencja 1 rok (P12); widoki `chat_devices`, `chat_energy_minute`, `chat_energy_daily`, `chat_events`, `chat_pump_minute`, `chat_trend_daily`, `chat_data_windows`, `chat_tariffs` (L9 – stawki z datami obowiązywania i znacznikiem „tymczasowe”), czas lokalny `*_local`, `COMMENT` po polsku na każdej kolumnie; uprawnienia wg D6; `CONNECTION LIMIT` 3, `statement_timeout` 5 s, `default_transaction_read_only` dla `app_chat` i `app_chat_sql` |
| Uprawnienia Grafany | `ALTER DEFAULT PRIVILEGES` z `migrate.py` daje `app_reader` (Grafana) `SELECT` na nowych tabelach, także na `chat_log`. **Decyzja 5.12:** 021 zawiera `REVOKE SELECT ON chat_log FROM app_reader` – treść pytań i `cloud_payload` nie są potrzebne pulpitom |
| Testy | role mają dokładnie te uprawnienia (macierz: rola × obiekt × SELECT/INSERT/UPDATE/DELETE), w tym **`app_reader` nie czyta `chat_log`**; `app_chat_sql` nie widzi tabel bazowych; zapis rolą `app_chat` i `app_chat_sql` się nie udaje; `statement_timeout` działa (`pg_sleep`); widoki zwracają czas lokalny (doba 25 h); każda kolumna `chat_*` ma `COMMENT`; migracja idempotentna (drugi przebieg bez zmian) |
| K7aR-U1 | 3 przebiegi na świeżej bazie `aip-test` bez segfaultu, każdy z logiem z datą; **kryterium zatrzymania: awaria bazy przy migracji** → stop, log, raport, bez ponawiania tego dnia |
| Gdzie | wyłącznie `aip-test`; nie w dniu spodziewanego startu k7c (U5) |
| Koniec | 3 czyste przebiegi, `reviewer` (obowiązkowo – uprawnienia), raport |

### k3 – narzędzia T1–T11 + zapytania referencyjne

| | |
| --- | --- |
| Pliki | `src/chat/db.py`, `src/chat/tools/*.py`; `tests/chat_reference.sql` (pisane niezależnie od kodu narzędzi, osobno na każdą liczbę z D13); `tests/chat/test_tools_*.py`; `tests/chat/test_reference.py` |
| Zakres | narzędzia wg D3 + parametry z rozdz. 4 (po review); wynik = dane + metadane (zakres, pokrycie, `price_provisional`, źródło real/sim, użyte agregaty); pompa w T1–T3 → „brak pomiaru energii” (K0-D9); T8 > 6 h z agregatów godzinnych; T11 wg D15 (≥ 14 pełnych dób, typ dnia z `config/site.yaml`, przedział 10.–90. percentyl), bez zapisu do bazy; typ dnia (roboczy / sobota / niedziela i święto) jako dopisek w wynikach T1, T3, T5, T11 (L9); **(U2)** T9 z rozbiciem na kody i sekundy z surowych `measurements` tylko do 31 dni, dłuższy okres – dobowe sumy z `energy_daily` (`meter_error_s`, `gap_s`, pokrycie) bez rozbicia na kody |
| Testy | na danych testowych `aip-test` (generator symulatora / fixture z historii jak w testach analytics): każde narzędzie × zapytanie referencyjne w tej samej chwili, tolerancja 0,1 % lub ostatnia cyfra; okres z brakami (pokrycie < 100 %, „brak danych ≠ zero”); limit zakresu → wyjątek „za długi okres”; T7 brzmienie zasady 8 i powody braku prognozy (`target_reached`, `too_few_days`, `slope`, `weak_fit`); T11 „za mało danych” przy < 14 dobach; czas każdego narzędzia < 5 s na roku danych (marker `perf`, jak `run-perf.sh`), w tym T9 na 31 dniach surowych danych w skompresowanych chunkach i na 90 dniach z `energy_daily` (U2); T9 > 31 dni nie dotyka `measurements` |
| Gdzie | `aip-test` |
| Koniec | testy zielone, `reviewer`, raport |

### k4 – router, szablony, dopytanie, harness (atrapa modelu)

| | |
| --- | --- |
| Pliki | `src/chat/llm/{base,fake,ollama}.py`, `router.py`, `render.py`; `tests/chat_questions.yaml` (Q01–Q20 + R1–R5 + warianty P7, format z D13); `tests/chat_harness.py`; `tests/chat/test_router.py`, `test_render.py`, `test_forbidden_phrases.py` |
| Zakres | prompt: stały prefiks + końcówka („teraz”, wątek do N wymian – D4); `format` = schemat z katalogu; walidacja wywołania (urządzenie istnieje i ma tę wielkość, okres liczy kod); dopytanie przez kod (brak urządzenia, kilka pasujących) i przez `clarify`; odmowa z 3 przykładami; pytanie o cały kalendarz dni wolnych → odpowiedź z szablonu z odesłaniem do pulpitu „Koszty i stany” (L9, bez T12); szablony D8 (polskie formaty, tabela ≤ 20 wierszy, zakres w datach, pewność, źródło, „(SYMULACJA)”, czas odpowiedzi); zakres zerowy (`today` / `this_week` / `this_month` dokładnie o północy – `periods.resolve` zwraca pusty przedział) → szablon „brak danych od północy” (review k1); pytania `tests/chat_questions.yaml` objęte testem podobieństwa przykładów few-shot (`tests/chat/test_chat_examples.py`, review k1 U1) – wpisy z kluczami `tool`, `device`, `period` jak w `tests/bench/questions.yaml`, z asercją, że każdy plik wnosi pytania z `tool` (inaczej test trójek pominie je po cichu); okres kroczący z `group_by: day` (np. `last_n_days 7` → 8 wierszy) – skrajne doby oznaczone jako niepełne (review k1); prompt: „w ostatnim miesiącu” / „przez ostatni miesiąc” = `last_n_days 30`, `last_month` = „w zeszłym / poprzednim miesiącu” (decyzja C7, 6.12) – zdanie w `prompt_text` + przykład albo test |
| Testy | atrapa zwraca zadane wywołania → cała ścieżka bez modelu: Q01–Q20 przechodzą sprawdzenia (b)–(d) na `aip-test`; wątek („A przedwczoraj?” po Q01, „a dla mieszalnika?”); błędny JSON / nieznane narzędzie z atrapy → jedna ponowna próba, potem komunikat; słowa zakazane nigdy w odpowiedzi (wszystkie szablony); `OllamaProvider` – test kontraktu na atrapie HTTP (jak `test_client_end_to_end_against_a_fake_ollama`), bez Ollamy. **Zasada 5 w routerze (reviewer k7, decyzja Grzegorza 7.12):** element historii wątku = typ {pytanie, wywołanie narzędzia} bez pola na wynik (`Exchange` z k7); test: po odpowiedzi z liczbami następne pytanie w trybie chmury nie zawiera tych liczb w `cloud_payload`. Test kontraktu `LLMReply` dla `FakeProvider`, `OllamaProvider` i Gemini (review k7, pyt. 3) |
| Gdzie | laptop/`aip-test`; **bez prawdziwego modelu** (A3) |
| Koniec | harness na atrapie zielony, `reviewer`, raport |

### k5 – ścieżka SQL i walidator

| | |
| --- | --- |
| Pliki | `src/chat/sqlpath.py`; `tests/chat/test_sql_validator.py`, `test_sql_bypass.py`, `test_sql_exec.py` |
| Zakres | D5: `sqlglot` (dialekt postgres), jedno polecenie, tylko SELECT/CTE bez DML, relacje tylko `chat_*`, funkcje z listy dozwolonych, bez komentarzy i średników, `LIMIT` ≤ 500 dopisany lub zmniejszony; wykonanie w transakcji READ ONLY rolą `app_chat_sql`; błąd → jedna poprawka modelu z treścią błędu → „nie umiem odpowiedzieć”; **(review k2 W4)** rola `app_chat_sql` może wołać funkcje z EXECUTE dla PUBLIC (`set_config`, `pg_advisory_lock`, `repeat`) – granicą jest lista dozwolonych funkcji walidatora, a każde zapytanie idzie w osobnej transakcji z `SET LOCAL statement_timeout`, po niej `DISCARD ALL` albo nowe połączenie; test: zmiana ustawień i blokada doradcza nie przeżywają do następnego zapytania |
| Testy | ≥ 20 prób obejścia (`DROP`, dwa polecenia, `pg_sleep`, `COPY`, DML w CTE, komentarze `--` i `/* */`, wielkość liter, cudzysłowy, `pg_catalog`, `set_config`, `dblink`, `lo_import`, funkcja w `FROM`, podzapytanie do tabeli bazowej, `UNION` z tabelą bazową) – zero wykonanych. Druga linia: te same zapytania wysłane z pominięciem walidatora → odrzuca je baza (uprawnienia). Q18 i profil tygodniowy (L4) przechodzą. **Zasada 5 dla opisu widoków (reviewer k7, decyzja Grzegorza 7.12):** opis widoków `chat_*` dla modelu tylko z metadanych (nazwy kolumn, `COMMENT`), nigdy z zapytań o dane; test: dwie bazy z różnymi danymi → identyczny tekst opisu. Poprawka po błędzie: do modelu tylko komunikat walidatora albo SQLSTATE ze stałym polskim opisem (review k7, pyt. 4) |
| Gdzie | `aip-test` |
| Koniec | zero obejść, `reviewer` (obowiązkowo), raport |

### k6 – okno czatu, CSV, pulpit „Czat AI”

| | |
| --- | --- |
| Pliki | `src/chat/app.py`, `static/*`; T10 – zapis CSV (ważny 7 dni, katalog w wolumenie usługi); `grafana/generate.py` (pulpit „Czat AI” + link w nagłówku pulpitów); `docker-compose.test.yml` (usługa `chat` z `FakeProvider`, Grafana z `GF_PANELS_DISABLE_SANITIZE_HTML=true` – na razie tylko na `aip-test`, O2); `tests/chat/test_app.py`, `tests/grafana/test_chat_dashboard.py`; `docs/chat.md` |
| Zakres | D10: HTTP Basic, układ okna, przykłady, wskaźnik postępu, „Przerwij”, „Pobierz CSV”, „Otwórz w Grafanie” (uid pulpitu + zakres + urządzenie z tabeli rozdz. 4). **Osadzenie w Grafanie – decyzja O2 (5.12): tak.** Pulpit „Czat AI” z panelem tekstowym i `<iframe>`; **(U4)** strona czatu wysyła `Content-Security-Policy: frame-ancestors` z adresem Grafany (ramka tylko w Grafanie), a adres w `<iframe>` jest osiągalny z przeglądarki użytkownika (`http://jumo-ipc:8080`, port z D10), nie z sieci Dockera; adresy Grafany i czatu w `config/chat.yaml`, nie w kodzie |
| Testy | API (pytanie → karta odpowiedzi, dopytanie z przyciskami, CSV `;` i przecinek dziesiętny, wygasanie CSV); strona bez odwołań zewnętrznych (brak `http(s)://` poza własnym hostem); linki „Otwórz w Grafanie” wskazują istniejące uid; nagłówek `frame-ancestors` zawiera adres Grafany i nic poza nim (U4); `<iframe>` w pulpicie nie wskazuje nazwy usługi Dockera; osadzenie w Grafanie 13.0.2 na `aip-test` – zrzut z przeglądarki na laptopie. Jeśli osadzenie mimo wszystko nie działa w 13.0.2, zostaje sam link – opis w raporcie k6. **Jeden proces (reviewer k7, decyzja Grzegorza 7.12 – licznik limitów chmury w pamięci procesu):** `--workers 1` w `Dockerfile`, odmowa startu przy > 1 workerze, test polecenia startowego obrazu. Panel „Limity chmury dziś” i wybór „Automatycznie” / model z `cloud_choice.choices()` i `panel_rows()` (k7) |
| Gdzie | `aip-test`; produkcyjna Grafana bez zmian do k8 |
| Koniec | `reviewer`, raport, zrzut z `aip-test` |

### k7 – dostawca chmurowy, audyt, „zero ruchu przy wyłączonej chmurze”

| | |
| --- | --- |
| Pliki | `src/chat/llm/cloud.py` – **Gemini przez Google AI Studio, darmowy limit (O1, decyzja 5.12)**; klucz wpisuje Grzegorz do `.env` przed k7, w repo tylko nazwa zmiennej w `.env.example`; `chatlog.py` (`sent_to_cloud`, `cloud_payload`); `tests/chat/test_cloud.py`, `test_no_egress.py` |
| Zakres | D9: domyślnie wyłączona; przełącznik i podgląd treści; wysyłane tylko pytanie + schemat (katalog z listą urządzeń, w SQL – opis widoków) + historia w postaci pytanie/wywołanie; wynik nigdy |
| Testy | `cloud.enabled: false` → zero połączeń wychodzących (kontener `chat` w sieci bez wyjścia na `aip-test` + przechwycenie gniazd w teście); przy włączonej: treść wysłana = `cloud_payload` w `chat_log`, bez liczb z wyników (porównanie z wynikiem narzędzia); błąd lokalnego modelu nie przełącza na chmurę; klucz tylko ze środowiska; przekroczenie darmowego limitu (HTTP 429) → komunikat po polsku, bez ponawiania w pętli i bez przełączenia na inny tryb. Prawdziwe wywołanie chmury – jedno, ręcznie, za zgodą Grzegorza, po wpisaniu klucza |
| Gdzie | `aip-test` |
| Koniec | `reviewer` (obowiązkowo – zasada 5), raport |

### k8 – wdrożenie na produkcję i wybór modelu (po zakończeniu k7c)

| | |
| --- | --- |
| Pliki | `docker-compose.yml` (usługi `ollama` i `chat`, sieć `internal` dla Ollamy bez wyjścia i bez drogi do PLC, profil `tools` do pobrania modeli, `mem_limit` / `cpus` **[po pomiarze]**); `.env.example` (nowe zmienne: hasła trzech ról, konto HTTP Basic, opcjonalnie klucz chmury); `docs/ops/jumo-ipc-setup.md`; `docs/stages/etap-6.md`; `docs/decisions.md`; Word v6 |
| Kolejność | 1) sprawdzenie stanu produkcji i miejsca; zapis `docker compose config` i `RestartCount` + czasu startu wszystkich kontenerów (stan „przed”); 2) migracja 021 (warunek K7aR-U1 spełniony w k2; **kryterium zatrzymania: awaria bazy przy migracji**); 3) Ollama + pobranie modeli (obraz i modele przypięte digestem); 4) `chat`; 5) Grafana z pulpitem „Czat AI” i `GF_PANELS_DISABLE_SANITIZE_HTML=true` (O2) – osobny punkt z oknem czasowym i kontrolą (U3); 6) pomiar RAM i CPU pod obciążeniem (`mem-anon.sh`, kryterium Ollamy `anon + file_mapped` ≤ 80 %, `oom_kill` = 0, `pgmajfault` ≈ 0, `MemAvailable` ≥ 3 GiB – P9); 7) porównanie modeli na Q01–Q20 + R (+ warianty P7) wt–sob w godzinach pracy; 8) wybór (D14), kryterium 17/20; 9) checklista, zrzuty, Word |
| Dodanie usług (U3) | Start `ollama` i `chat` nie może odtworzyć istniejących kontenerów: (a) `docker compose config` przed i po zmianie – różnica tylko w nowych usługach, sieci `internal` i wolumenach; (b) start wyłącznie nowych usług `docker compose up -d --no-deps ollama chat`; (c) po starcie `RestartCount` i czas startu pozostałych kontenerów bez zmian względem stanu „przed”; (d) kontenery JUMO smartWARE nietknięte (te same id i czas startu). Którakolwiek różnica → stop, raport, bez dalszych punktów |
| Z k2 (review) | serwis `migrate` w `docker-compose.yml` dostaje `APP_CHAT_PASSWORD`, `APP_CHAT_SQL_PASSWORD`, `APP_CHAT_LOG_PASSWORD` z `:?` (jak `APP_ANALYTICS_PASSWORD` – brak nie może po cichu zdjąć logowania); suma `CONNECTION LIMIT` ról (33) wobec `max_connections` – sprawdzić `pg_stat_activity` w pomiarze |
| Restart Grafany (U3) | osobny punkt po (b)–(d): uzgodnione okno, restart tylko `grafana`, kontrola – Grafana zdrowa, pulpity z repo wczytane, alerty Grafany bez zmian, `RestartCount` reszty bez zmian |
| Trafność a katalog (U1) | poza ponownym sprawdzeniem `num_ctx`: jeśli trafność routera na rozszerzonym katalogu spadnie poniżej kryterium, rzadkie parametry (L6, szczegóły L8) przechodzą do ścieżki SQL. Decyzja w raporcie k8 – kryterium 17/20 się nie zmienia |
| Testy | `chat_harness.py` na produkcji (tylko odczyt, nowa rozmowa na pytanie); test sieci (zero ruchu przy wyłączonej chmurze); limity pamięci wszystkich usług (`tests/config/test_compose_limits.py` z nowymi usługami) |
| Nie w dniu | wymiany łożyska ani 14–16.12 |
| Droga powrotu | `docker compose stop chat ollama`; migracja 021 tylko dodaje obiekty – cofnięcie skryptem `DROP` ról i widoków w planie k8; Grafana – poprzednia wersja pulpitów z repo i bez `GF_PANELS_DISABLE_SANITIZE_HTML` |

## 4. Pokrycie pulpitów: panel → narzędzie i parametry (D3, P7)

Zasada: każda liczba z pulpitów ma być osiągalna narzędziem dla dowolnego urządzenia i okresu albo ścieżką SQL.
Przebiegi czasowe (wykresy) czat oddaje jako statystyki okresu (min / śr. / maks.), tabelę dobową lub godzinową, CSV i przycisk
„Otwórz w Grafanie”. Wykresu nie rysuje. **Luki L1–L10** to nowe parametry albo widok – wszystkie przyjęte 5.12 (L9 bez T12,
L7 – histogram tylko link). Żadna nie dodaje narzędzia: katalog zostaje przy T1–T11 (mniej narzędzi = łatwiej dla małego modelu, D3).

| Pulpit (uid) | Panele | Narzędzie i parametry | Luka |
| --- | --- | --- | --- |
| Przegląd (`aip-przeglad`) | Stan licznika, Stan PLC, Moc czynna teraz, Wiek ostatniego odczytu | T4 {device} – stan łącza i licznika, moc, wiek odczytu | – |
| | Zużycie dziś / wczoraj, tabela dziś i wczoraj | T1 {device, period: today / yesterday} | – |
| | Moc maksymalna dziś | T8 {metric: active_power, agg: max, period: today} + czas wystąpienia | L1 |
| | Średni cos φ dziś | T8 {metric: power_factor, agg: avg, period: today} | – |
| | Pokrycie danych od północy, Epizody błędu licznika dziś | T9 {device, period: today} – pokrycie, liczba epizodów, sekundy | – |
| | Moc czynna (wykres) | T8 {metric: active_power, agg: all, group_by: hour} + link | L2 |
| Energia i profil (`aip-energia`) | Zużycie na minutę / godzinę | T1 {group_by: hour} (do 31 dni); minutowe – CSV / link | L3 |
| | Zużycie na dobę (14 d) | T1 {period: last_n_days 14, group_by: day} | – |
| | Profil godzina × dzień tygodnia (28 d), Moc maks. profilu | SQL na `chat_energy_minute` (dzień tygodnia × godzina); maks. – T8 {agg: max, last_n_days 28} | L4 |
| | Moc: bieżący zakres a poprzednia doba / tydzień | T8 {metric: active_power, agg: all, compare: previous} | L5 |
| | Moc bazowa (5. percentyl nocą, 14 nocy) | T3 {device, period: last_n_days 14} – moc bazowa w tabeli dobowej | – |
| | Energia bierna (całka Q, godziny / doby, licznik) | T8 {metric: reactive_energy, agg: sum, group_by: hour/day} | L6 |
| | Kontrola całki mocy a licznik wzorcowy | T9 {device: licznik real, period} – odchyłka całki od licznika na dobę | L8 |
| Flota (`aip-flota`) | Liczniki floty | T4 {device: all} + T1 {device: all, period: today} | – |
| | Moc czynna – flota, Energia na godzinę – flota | T8 {device: all, metric: active_power}; T1 {device: all, group_by: hour} | L3 |
| | Udział w energii zakresu | T2 {measure: energy, period} – z udziałem % | – |
| | Świeżość danych w czasie | T9 {device: all, period} – sekundy bez próbki na urządzenie | – |
| Jakość energii (`aip-jakosc`) | Napięcie min / śr. / maks. | T8 {metric: voltage, agg: all} | – |
| | Poza pasmem U [min], Z danymi U [min] | T8 {metric: voltage, agg: outside_band} – nominał i pasmo z `config/chat.yaml` (= domyślne zmienne pulpitu 230 V ± 10 %) | L7 |
| | Rozkład napięcia (histogram) | tylko link (wizualizacja) | L7 |
| | Odchyłka częstotliwości | T8 {metric: frequency, agg: all, outside_band} (odchyłka = wartość − nominał) | L7 |
| | PF, Q/P | T8 {metric: power_factor}; Q/P jako metryka pochodna `reactive_ratio` | L7 |
| | THD U, THD I, kąt U–I | T8 {metric: thd_voltage / thd_current / phase_angle} | – |
| Koszty i stany (`aip-koszty`) | Koszt dziś / wczoraj / 7 dób / w tym miesiącu | T1 {period: today / yesterday / last_n_days 7 / this_month} | – |
| | Status cennika, Stawki obowiązujące dziś | widok `chat_tariffs` (SQL); T1 i T11 dopisują stawki tymczasowe | L9 |
| | Kalendarz dni wolnych | `config/site.yaml` – typ dnia jako dopisek w wynikach T1, T3, T5, T11; pytanie o cały kalendarz → szablon z odesłaniem do pulpitu | L9 |
| | Koszt wg urządzeń / stref / zmian / składników ceny | T2 {measure: cost}; T1 {group_by: zone / shift / component} | – |
| | Koszt na dobę (31 dób) | T1 {period: last_n_days 31, group_by: day} | – |
| | Stany maszyn | T5 {device, period, state} | – |
| | Strata biegu jałowego, Postoje w biegu jałowym (lista), Strata na dobę | T3 {device, period}; lista postojów – T5 {state: idle} | – |
| | Pobór poza pracą, Moc bazowa floty | T3 {device / all, period} | – |
| | Błędy licznika prawdziwego na dobę, Pokrycie i szacunek kosztu | T9 {device, period} (tabela dobowa); T1 – pokrycie i szacunek z uzupełnieniem | – |
| Licznik na żywo (`aip-na-zywo`) | U, I, P, Q, PF, S, f, THD U/I, kąt, temperatura – „teraz” | T8 {metric, period: now} = ostatni odczyt z `measurements` | – |
| | Wartości w oknie, wykresy | T8 {metric, agg: all, period: last_n_hours n}; link | – |
| Pompa (`aip-pompa`) | Stan oceny, Szacowana liczba dni do przekroczenia progu 4,5 mm/s, historia dni, prognoza z ostatniej doby | T7 {device, history_days} | – |
| | Drgania (ost. godz. pracy), Temperatura łożyska / Obroty teraz | T7; T8 {metric, period: now / last_n_hours 1} | – |
| | Minuty pracy dziś, Udział minut pracy na godzinę | T5 dla pompy (praca z `pump_1m_calc.running`) | L10 |
| | Trend drgań (90 d), Odchylenie od stanu zdrowego (Isolation Forest) | T7 {history_days: 90} | – |
| | Drgania, Obroty, Temperatura łożyska, Prąd silnika, Przepływ (wykresy) | T8 {device: pompa, metric, agg: all, group_by: hour/day} | L2 |
| Alarmy (`aip-alarmy`) | Liczby otwartych wg ważności, otwarte – maszyna / diagnostyka danych | T6 {open_only: true, category, min_severity} | – |
| | Historia przejść, Zamknięte w zakresie | T6 {device, period} (z `details.transitions`) | – |
| | Okna danych w zakresie | T9 {period} (`data_windows`) | – |
| Stan i diagnostyka (`aip-diagnostyka`) | link_status, meter_status, kod błędu PLC–licznik, licznik błędów komunikacji, wiek danych licznika, wiersze na minutę | T9 {device, period} z rozbiciem na kody i sekundy (surowe `measurements`, do 31 dni); dłużej – dobowe sumy z `energy_daily` bez rozbicia na kody (U2) | L8 |
| | Sekundy bez pomiaru mocy na godzinę | T9 {device, period} | – |
| | Temperatura licznika, Czas pracy licznika | T8 {metric: meter_temperature / run_time} | – |

**Luki – przyjęte 5.12:**

| Luka | Rozwiązanie |
| --- | --- |
| L1 | T8 zwraca czas wystąpienia minimum i maksimum (`at`) |
| L2 | T8 `group_by`: none / hour / day (tabela ≤ 20 wierszy, reszta w CSV); T10 dostaje raport `measurement_hourly` |
| L3 | T1 `group_by`: + `hour` (limit 31 dni jak CSV godzinowy) |
| L4 | profil dzień tygodnia × godzina – ścieżka SQL na `chat_energy_minute`. Jeśli w k5 zapytanie przekroczy 5 s na 28 dniach – parametr T1 `group_by: weekday_hour` |
| L5 | T8 `compare: previous` (ten sam mechanizm co T1, D2) |
| L6 | T8 metryka `reactive_energy` (całka Q i przyrost licznika energii biernej) z `agg: sum`; zakres przez funkcję z ograniczeniem czasu (K6-U4) |
| L7 | T8 `agg: outside_band` (minuty poza pasmem i minuty z danymi) dla napięcia i częstotliwości, nominał i pasmo w `config/chat.yaml`; metryka pochodna `reactive_ratio` (Q/P); histogram napięcia – tylko link |
| L8 | T9 rozszerzony: sekundy wg kodu `meter_error_code` i `link_status`, przyrost licznika błędów, wiek danych licznika (maks.), wiersze na minutę, odchyłka całki mocy od licznika wzorcowego na dobę. **(U2)** rozbicie z surowych `measurements` tylko do 31 dni (dane co 1 s w skompresowanych chunkach – 90 dni nie zmieści się w 5 s); dłużej – dobowe `meter_error_s`, `gap_s` i pokrycie z `energy_daily`, bez rozbicia na kody; czas w teście `perf` w k3 |
| L9 | widok `chat_tariffs` w 021 (stawki z datami obowiązywania, znacznik „tymczasowe”); **bez T12**: typ dnia (roboczy / sobota / niedziela i święto) jako dopisek w wynikach T1, T3, T5, T11; pytanie o cały kalendarz → odpowiedź z szablonu z odesłaniem do pulpitu „Koszty i stany” |
| L10 | T5 dla urządzeń rodzaju `pump`: stany praca / postój z `pump_1m_calc.running` (pompa nie ma `energy_state_1m`) |

Wszystkie luki to nowe wartości parametrów w katalogu i więcej pracy w k1 (katalog) oraz k3 (narzędzia). W fazie A nocy 8.12 katalog jest
mierzony w wersji z pomiaru. Po dopisaniu luk prefiks rośnie, więc `num_ctx` sprawdzam ponownie w k8 **[po pomiarze]**,
a trafność routera na rozszerzonym katalogu – w porównaniu modeli k8 (U1: przy spadku rzadkie parametry L6 i szczegóły L8 → ścieżka SQL).

## 5. Co na `aip-test`, a co na produkcji

| Krok | Laptop / `aip-test` (przed k7c) | Produkcja (po k7c, w k8) |
| --- | --- | --- |
| k1 | całość (pytest bez bazy) | – |
| k2 | migracja 021, role, widoki – 3 świeże przebiegi | migracja 021 (K7aR-U1) |
| k3 | narzędzia + zapytania referencyjne na danych testowych | harness odczytem |
| k4 | router i szablony z atrapą, harness na atrapie | harness z wybranym modelem |
| k5 | walidator, ≥ 20 obejść, druga linia uprawnień | – (kod już przetestowany) |
| k6 | usługa `chat` z atrapą, pulpit „Czat AI”, osadzenie z `frame-ancestors` (O2, U4) | Grafana z pulpitem + restart w osobnym oknie (U3) |
| k7 | dostawca Gemini (atrapa HTTP), test braku ruchu; jedno prawdziwe wywołanie ręcznie | test sieci na produkcji |
| k8 | – | Ollama, `chat` przez `up -d --no-deps` z kontrolą reszty (U3), modele, pomiar RAM/CPU, porównanie, wybór |

Zmiany w `docker-compose.test.yml` i `tests/run-tests.sh` (k2, k6) to pliki testowe, A1 ich nie obejmuje.
Zmiana w `db/migrate.py` (k2) nie działa na produkcji, dopóki k8 nie uruchomi `migrate`.

## 6. Do uzupełnienia po pomiarze (raport `e6-pomiary-wstepne.md`)

Kolumna „Wynik” – noc 6.12 → 7.12 (run `20261206-2145`), ustalenia po review architekta 7.12 (`e6-pomiary-wstepne-report-review.md`); uzasadnienia w raporcie (rozdz. w nawiasie).

| Pozycja | Gdzie trafi | Skąd | Wynik (ustalenie) |
| --- | --- | --- | --- |
| Modele do porównania trafności (z czterech kandydatów) | `config/chat.yaml` (lista dozwolona), Z8 (plan v2) | faza A–B: p95, JSON, RAM | gemma3:4b, qwen2.5:3b, llama3.2:3b; qwen3.5:4b poza porównaniem – bez pamięci prefiksu, p50 68,5 s (2) |
| `mem_limit` = `memswap_limit` Ollamy | `docker-compose.yml`, k8 | wzór D12: maks. (`anon` + `file_mapped`) × 1,25, w górę do 256 MiB | 6 144 MiB przy gemma3:4b (4 834 MiB); qwen2.5:3b – 3 328 MiB (6) |
| CPU Ollamy: `cpus` albo `cpuset` (W1–W3), `num_thread` | `docker-compose.yml`, `config/chat.yaml` | faza B + wpływ na `link_status` i wiersze/s | W2: `cpus` 3, `num_thread` 3; W1 i W2 bez wpływu na `link_status` i wiersze/s; W3 niezmierzony (5) |
| `num_ctx` (start 8192; 4096, jeśli się mieści) + zapas na luki z rozdz. 4 | `config/chat.yaml` | tokeny promptu z fazy A | 8192 (zmierzony); maks. 2 092 tokenów, z lukami ok. 2 400 – 4096 niezmierzony (3, 4) |
| `keep_alive` (P11: model stale w pamięci, jeśli RAM pozwala) | `config/chat.yaml` | RAM, czas ładowania (zimny start) | "-1" + rozgrzewanie przy starcie `chat` (zimny start 87–135 s) (3) |
| Liczba wymian w wątku (start 6) | `config/chat.yaml` | tryb `thread` – przyrost czasu | 6 (+326 tokenów, ciepłe 7,6 s) (4) |
| Cel czasu odpowiedzi (P10: p50 ≤ 20 s / p95 ≤ 45 s) – potwierdzenie albo korekta | kryterium k8 | fazy A i C | potwierdzony dla ciepłej ścieżki routera (C: 11,7 / 16,7 s); ścieżka SQL 54–65 s – cel w k5 (4, 5) |
| Obraz Ollamy (tag + digest) i digesty modeli | `docker-compose.yml`, `config/chat.yaml` | B0 (`e6-pomiary-b0.md`) | `ollama/ollama:0.40.21@sha256:8079c3b9…`; digesty manifestów w `config/chat.yaml` |
| Ollama z katalogiem modeli tylko do odczytu (D7, „sprawdzić w k0”) | k8 | próba bez ładowania modelu na `aip-bench` po nocy pomiaru, przed 13.12 (bez obciążenia – A3 nie dotyczy); inaczej w k8 | bez zmian – otwarte |
| `MemAvailable` ≥ 3 GiB pod obciążeniem (P9) | kryterium k8 | faza C | spełnione: min. 8 071 MiB (5) |
| Modele embeddingów i pgvector | 6B (`e6b-decyzje.md`) – teraz nic | faza E, B0 (`vector`/`vectorscale`) | faza E pominięta (czas) – bez powtórki, 6B poza zakresem do wyjazdu |

**Wymagania z pomiaru dla k4 i k5 (N4, N5):**
- prompt routera: stały prefiks (instrukcja, katalog, urządzenia), potem historia wątku rosnąca tylko na końcu, a „teraz”
  i pytanie **na samym końcu** – „teraz” przed historią unieważnia ją w pamięci prefiksu co minutę (ok. 25 s);
- przy `OLLAMA_NUM_PARALLEL=1` pytanie SQL wypycha prefiks routera (następne pytanie routera 147 s) – wariant do decyzji
  (raport rozdz. 4 i 9): wspólny początek promptów routera i SQL, rozgrzanie routera w tle po SQL albo `NUM_PARALLEL` 2;
- rozgrzewanie modelu przy starcie `chat` (jedno pytanie z pełnym prefiksem), zanim usługa zgłosi gotowość.

## 7. Kalendarz (propozycja)

| Kiedy | Co |
| --- | --- |
| pn 7.12 | B0 (raport `e6-pomiary-b0.md` z digestem) |
| wt 8.12, 22:00 | noc pomiaru (rezerwa 9–10.12) |
| śr 9.12 | raport `e6-pomiary-wstepne.md`, uzupełnienie rozdz. 6 tego planu → review |
| 10–13.12 | po „ok” do raportu z pomiaru i rozdz. 6: k1 (bez bazy), potem k2 na `aip-test` (3 przebiegi; nie w dniu spodziewanego startu k7c – U5) |
| 14–16.12 | **k7c** – etap 6 stoi |
| od 17.12 | k3–k7 kolejno, każdy z review |
| po k7 | k8 – wdrożenie, porównanie modeli wt–sob, wybór, kryterium 17/20 |

Daty po 13.12 zależą od k7c i review każdego kroku. Tempo nie jest celem, kolejność tak. Jeśli sygnał o Alarmie krytycznym
przyjdzie przed 14.12, bieżący krok kończy się na najbliższej granicy (commit + raport) i etap stoi do końca k7c (U5).

## 8. Decyzje (review `e6-k0-review.md`, „ok” Grzegorza 5.12.2026)

| Sprawa | Decyzja | Gdzie w planie |
| --- | --- | --- |
| **O1** – dostawca chmury | **Gemini przez Google AI Studio (darmowy limit).** Klucz wpisuje Grzegorz do `.env` przed k7. Wg `e6-decyzje.md` (O1): w demie w porządku, produkt udostępniany w EOG wymagałby usługi płatnej – zmiana dostawcy lub planu to jeden plik (`LLMProvider`) i klucz w `.env` | k7 |
| **O2** – osadzenie w Grafanie | **Tak** – pulpit „Czat AI” z `<iframe>`, `GF_PANELS_DISABLE_SANITIZE_HTML=true`; strona czatu z `frame-ancestors` tylko dla Grafany, adres osiągalny z przeglądarki (U4). Sam link zostaje dodatkowo w nagłówku pulpitów | k6 (`aip-test`), k8 (produkcja) |
| Luki L1–L8, L10 | przyjęte; L4 przez SQL z rezerwą `group_by: weekday_hour`; L8 z ograniczeniem U2 | rozdz. 4, k1, k3 |
| L9 | widok `chat_tariffs` w 021 – tak; **bez T12** – typ dnia jako dopisek w T1, T3, T5, T11; pytanie o cały kalendarz → szablon z odesłaniem do „Koszty i stany” | k2, k3, k4 |
| L7 – histogram napięcia | tylko link | rozdz. 4 |
| `REVOKE SELECT ON chat_log FROM app_reader` | **tak**; test w macierzy uprawnień k2 | k2 |
| U1 – katalog a trafność | domyślne wartości, krótkie opisy, few-shot T8 (k1); przy spadku trafności w k8 rzadkie parametry → SQL, kryterium bez zmian | rozdz. 2, k1, k8 |
| U2 – T9 z surowych danych | do 31 dni z `measurements`, dłużej z `energy_daily` bez kodów; test `perf` | rozdz. 4, k3 |
| U3 – nowe usługi w produkcyjnym Compose | `config` przed/po, `up -d --no-deps ollama chat`, `RestartCount` reszty bez zmian, smartWARE nietknięte; restart Grafany osobno | k8 |
| U4 – osadzenie | `frame-ancestors`, adres z przeglądarki użytkownika, test na `aip-test` | k6 |
| U5 – kolejność a k7c | krok kończy się na granicy przy sygnale o Alarmie krytycznym; k2 nie w dniu startu k7c | rozdz. 1, k2, rozdz. 7 |

Otwarte zostaje tylko to, co zależy od pomiaru (rozdz. 6). **k1 zaczyna się po raporcie `e6-pomiary-wstepne.md`, uzupełnieniu
rozdz. 6 i „ok”.**
