# E6 k0 – plan etapu 6A (czat z danymi pomiarowymi)

Data: 2026-12-05. Podstawa: `e6-decyzje.md` (D1–D15, sekcje 16–17, A1–A4), decyzja K7aR-U1 (`docs/decisions.md`),
plan i review pomiaru wstępnego (`e6-pomiary-wstepne-plan.md`, `e6-pomiary-wstepne-pliki-review.md`).
Pomiar wstępny jeszcze się nie odbył (B0 7.12, noc 8.12). Rzeczy od niego zależne oznaczam **[po pomiarze]** i zbieram w rozdz. 6.
Przy tym planie na IPC nic nie uruchamiałem. Testy kroków ruszają dopiero po pomiarze, żeby nie zaburzyć B0 ani nocy.

## 1. Granice etapu (wiążą wszystkie kroki)

- **A1:** do końca k7c bez zmian w produkcyjnym `docker-compose.yml`, `config/devices.yaml` i bazie (bez migracji).
  Kroki k1–k7 to kod, testy na laptopie (bez bazy) i na `aip-test`. Produkcja dopiero w k8, po k7c.
- **A3:** od 13.12 00:00 do końca k7c żadnego obciążenia IPC prawdziwym modelem. Testy idą z atrapą modelu (`FakeProvider`).
- **A4:** czat tylko czyta. Polecenia zapisu dostają `out_of_scope`. Jedyny zapis czatu to `chat_log`, przez osobną rolę.
- **k7c ma pierwszeństwo:**
  - 14–16.12 i w dniu wymiany łożyska etap 6 stoi (Claude Code robi jedno naraz);
  - bez restartu `analytics` i `simulator`.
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
    llm/             base.py (LLMProvider: choose_tool, write_sql), ollama.py, fake.py (atrapa), cloud.py (k7, O1)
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
promptu o ok. 10–15 %. To trzeba uwzględnić przy `num_ctx` **[po pomiarze]**.

## 3. Kroki k1–k8

### k1 – konfiguracja, katalog, okresy, aliasy (bez bazy, bez modelu)

| | |
| --- | --- |
| Pliki | `config/chat.yaml`; `services/chat/{Dockerfile,requirements.txt}`; `src/chat/{config,periods,aliases,catalog}.py`; `tests/chat/test_config.py`, `test_periods.py`, `test_aliases.py`, `test_catalog.py` |
| Zakres | walidator `chat.yaml`; katalog z dozwolonymi wartościami (D3 + luki z rozdz. 4 przyjęte w review); `periods.resolve(kind, n/date/from/to, now)` dla wszystkich 15 rodzajów z D2 + `compare: previous`; limity zakresu (92 / 366 / 31 dni) |
| Testy | zamrożony zegar: doby 23 h i 25 h (29.03 i 25.10.2026), tydzień od poniedziałku, „ostatnie N dni” kroczące, `days_ago`, `last_weekend` w poniedziałek i w niedzielę, `compare` dla „tego tygodnia”; każde id aliasu istnieje w `devices.yaml`, każde urządzenie ma ≥ 1 alias, alias nie wskazuje dwóch urządzeń; odmiana („pasteryzatora”, „pompie”, „P-101”); schemat odrzuca nieznane narzędzie i wartość spoza listy; zgodność nazw z `tests/bench/tools_catalog.json` |
| Gdzie | laptop/`aip-test` (pytest bez bazy) |
| Koniec | testy zielone, `reviewer`, raport |

### k2 – migracja 021: role, widoki `chat_*`, `chat_log` (tylko `aip-test`)

| | |
| --- | --- |
| Pliki | `db/migrations/021_chat.sql`; `db/migrate.py` (role `app_chat`, `app_chat_sql`, `app_chat_log` – LOGIN tylko gdy hasło w środowisku, inaczej NOLOGIN, jak `app_analytics`); `docker-compose.test.yml` (hasła testowe z `run-tests.sh`); `tests/run-tests.sh` (generowanie haseł); `tests/db/test_migration_021.py`; `docs/data-model.md` |
| Zakres | `chat_log` **powstaje** w 021 (w migracjach 001–020 go nie ma) z kolumnami z `data-model.md` + D11; retencja 1 rok (P12); widoki `chat_devices`, `chat_energy_minute`, `chat_energy_daily`, `chat_events`, `chat_pump_minute`, `chat_trend_daily`, `chat_data_windows` (+ `chat_tariffs`, jeśli L9 przyjęte), czas lokalny `*_local`, `COMMENT` po polsku na każdej kolumnie; uprawnienia wg D6; `CONNECTION LIMIT` 3, `statement_timeout` 5 s, `default_transaction_read_only` dla `app_chat` i `app_chat_sql` |
| Uwaga | `ALTER DEFAULT PRIVILEGES` z `migrate.py` daje `app_reader` (Grafana) `SELECT` na nowych tabelach, także na `chat_log`. Proponuję w 021 `REVOKE SELECT ON chat_log FROM app_reader`: treść pytań i `cloud_payload` nie są potrzebne pulpitom. Do decyzji w review k2 |
| Testy | role mają dokładnie te uprawnienia (macierz: rola × obiekt × SELECT/INSERT/UPDATE/DELETE); `app_chat_sql` nie widzi tabel bazowych; zapis rolą `app_chat` i `app_chat_sql` się nie udaje; `statement_timeout` działa (`pg_sleep`); widoki zwracają czas lokalny (doba 25 h); każda kolumna `chat_*` ma `COMMENT`; migracja idempotentna (drugi przebieg bez zmian) |
| K7aR-U1 | 3 przebiegi na świeżej bazie `aip-test` bez segfaultu, każdy z logiem z datą; **kryterium zatrzymania: awaria bazy przy migracji** → stop, log, raport, bez ponawiania tego dnia |
| Gdzie | wyłącznie `aip-test` |
| Koniec | 3 czyste przebiegi, `reviewer` (obowiązkowo – uprawnienia), raport |

### k3 – narzędzia T1–T11 + zapytania referencyjne

| | |
| --- | --- |
| Pliki | `src/chat/db.py`, `src/chat/tools/*.py`; `tests/chat_reference.sql` (pisane niezależnie od kodu narzędzi, osobno na każdą liczbę z D13); `tests/chat/test_tools_*.py`; `tests/chat/test_reference.py` |
| Zakres | narzędzia wg D3 + parametry z rozdz. 4 (po review); wynik = dane + metadane (zakres, pokrycie, `price_provisional`, źródło real/sim, użyte agregaty); pompa w T1–T3 → „brak pomiaru energii” (K0-D9); T8 > 6 h z agregatów godzinnych; T11 wg D15 (≥ 14 pełnych dób, typ dnia z `config/site.yaml`, przedział 10.–90. percentyl), bez zapisu do bazy |
| Testy | na danych testowych `aip-test` (generator symulatora / fixture z historii jak w testach analytics): każde narzędzie × zapytanie referencyjne w tej samej chwili, tolerancja 0,1 % lub ostatnia cyfra; okres z brakami (pokrycie < 100 %, „brak danych ≠ zero”); limit zakresu → wyjątek „za długi okres”; T7 brzmienie zasady 8 i powody braku prognozy (`target_reached`, `too_few_days`, `slope`, `weak_fit`); T11 „za mało danych” przy < 14 dobach; czas każdego narzędzia < 5 s na roku danych (marker `perf`, jak `run-perf.sh`) |
| Gdzie | `aip-test` |
| Koniec | testy zielone, `reviewer`, raport |

### k4 – router, szablony, dopytanie, harness (atrapa modelu)

| | |
| --- | --- |
| Pliki | `src/chat/llm/{base,fake,ollama}.py`, `router.py`, `render.py`; `tests/chat_questions.yaml` (Q01–Q20 + R1–R5 + warianty P7, format z D13); `tests/chat_harness.py`; `tests/chat/test_router.py`, `test_render.py`, `test_forbidden_phrases.py` |
| Zakres | prompt: stały prefiks + końcówka („teraz”, wątek do N wymian – D4); `format` = schemat z katalogu; walidacja wywołania (urządzenie istnieje i ma tę wielkość, okres liczy kod); dopytanie przez kod (brak urządzenia, kilka pasujących) i przez `clarify`; odmowa z 3 przykładami; szablony D8 (polskie formaty, tabela ≤ 20 wierszy, zakres w datach, pewność, źródło, „(SYMULACJA)”, czas odpowiedzi) |
| Testy | atrapa zwraca zadane wywołania → cała ścieżka bez modelu: Q01–Q20 przechodzą sprawdzenia (b)–(d) na `aip-test`; wątek („A przedwczoraj?” po Q01, „a dla mieszalnika?”); błędny JSON / nieznane narzędzie z atrapy → jedna ponowna próba, potem komunikat; słowa zakazane nigdy w odpowiedzi (wszystkie szablony); `OllamaProvider` – test kontraktu na atrapie HTTP (jak `test_client_end_to_end_against_a_fake_ollama`), bez Ollamy |
| Gdzie | laptop/`aip-test`; **bez prawdziwego modelu** (A3) |
| Koniec | harness na atrapie zielony, `reviewer`, raport |

### k5 – ścieżka SQL i walidator

| | |
| --- | --- |
| Pliki | `src/chat/sqlpath.py`; `tests/chat/test_sql_validator.py`, `test_sql_bypass.py`, `test_sql_exec.py` |
| Zakres | D5: `sqlglot` (dialekt postgres), jedno polecenie, tylko SELECT/CTE bez DML, relacje tylko `chat_*`, funkcje z listy dozwolonych, bez komentarzy i średników, `LIMIT` ≤ 500 dopisany lub zmniejszony; wykonanie w transakcji READ ONLY rolą `app_chat_sql`; błąd → jedna poprawka modelu z treścią błędu → „nie umiem odpowiedzieć” |
| Testy | ≥ 20 prób obejścia (`DROP`, dwa polecenia, `pg_sleep`, `COPY`, DML w CTE, komentarze `--` i `/* */`, wielkość liter, cudzysłowy, `pg_catalog`, `set_config`, `dblink`, `lo_import`, funkcja w `FROM`, podzapytanie do tabeli bazowej, `UNION` z tabelą bazową) – zero wykonanych. Druga linia: te same zapytania wysłane z pominięciem walidatora → odrzuca je baza (uprawnienia). Q18 i profil tygodniowy (L4) przechodzą |
| Gdzie | `aip-test` |
| Koniec | zero obejść, `reviewer` (obowiązkowo), raport |

### k6 – okno czatu, CSV, pulpit „Czat AI”

| | |
| --- | --- |
| Pliki | `src/chat/app.py`, `static/*`; T10 – zapis CSV (ważny 7 dni, katalog w wolumenie usługi); `grafana/generate.py` (pulpit „Czat AI” + link w nagłówku pulpitów); `docker-compose.test.yml` (usługa `chat` z `FakeProvider`, Grafana z `GF_PANELS_DISABLE_SANITIZE_HTML` tylko na `aip-test` – O2); `tests/chat/test_app.py`, `tests/grafana/test_chat_dashboard.py`; `docs/chat.md` |
| Zakres | D10: HTTP Basic, układ okna, przykłady, wskaźnik postępu, „Przerwij”, „Pobierz CSV”, „Otwórz w Grafanie” (uid pulpitu + zakres + urządzenie z tabeli rozdz. 4) |
| Testy | API (pytanie → karta odpowiedzi, dopytanie z przyciskami, CSV `;` i przecinek dziesiętny, wygasanie CSV); strona bez odwołań zewnętrznych (brak `http(s)://` poza własnym hostem); linki „Otwórz w Grafanie” wskazują istniejące uid; osadzenie w Grafanie 13.0.2 na `aip-test` – działa albo zostaje sam link (O2) |
| Gdzie | `aip-test`; produkcyjna Grafana bez zmian do k8 |
| Koniec | `reviewer`, raport, zrzut z `aip-test` |

### k7 – dostawca chmurowy, audyt, „zero ruchu przy wyłączonej chmurze”

| | |
| --- | --- |
| Pliki | `src/chat/llm/cloud.py` (jeden dostawca – O1, decyzja Grzegorza przed k7); `chatlog.py` (`sent_to_cloud`, `cloud_payload`); `tests/chat/test_cloud.py`, `test_no_egress.py` |
| Zakres | D9: domyślnie wyłączona; przełącznik i podgląd treści; wysyłane tylko pytanie + schemat (katalog z listą urządzeń, w SQL – opis widoków) + historia w postaci pytanie/wywołanie; wynik nigdy |
| Testy | `cloud.enabled: false` → zero połączeń wychodzących (kontener `chat` w sieci bez wyjścia na `aip-test` + przechwycenie gniazd w teście); przy włączonej: treść wysłana = `cloud_payload` w `chat_log`, bez liczb z wyników (porównanie z wynikiem narzędzia); błąd lokalnego modelu nie przełącza na chmurę; klucz tylko ze środowiska. Prawdziwe wywołanie chmury – jedno, ręcznie, za zgodą Grzegorza |
| Gdzie | `aip-test` |
| Koniec | `reviewer` (obowiązkowo – zasada 5), raport |

### k8 – wdrożenie na produkcję i wybór modelu (po zakończeniu k7c)

| | |
| --- | --- |
| Pliki | `docker-compose.yml` (usługi `ollama` i `chat`, sieć `internal` dla Ollamy bez wyjścia i bez drogi do PLC, profil `tools` do pobrania modeli, `mem_limit` / `cpus` **[po pomiarze]**); `.env.example` (nowe zmienne: hasła trzech ról, konto HTTP Basic, opcjonalnie klucz chmury); `docs/ops/jumo-ipc-setup.md`; `docs/stages/etap-6.md`; `docs/decisions.md`; Word v6 |
| Kolejność | 1) sprawdzenie stanu produkcji i miejsca; 2) migracja 021 (warunek K7aR-U1 spełniony w k2; **kryterium zatrzymania: awaria bazy przy migracji**); 3) Ollama + pobranie modeli (obraz i modele przypięte digestem); 4) `chat`; 5) Grafana z pulpitem „Czat AI” (+ O2) – restart Grafany; 6) pomiar RAM i CPU pod obciążeniem (`mem-anon.sh`, kryterium Ollamy `anon + file_mapped` ≤ 80 %, `oom_kill` = 0, `pgmajfault` ≈ 0, `MemAvailable` ≥ 3 GiB – P9); 7) porównanie modeli na Q01–Q20 + R (+ warianty P7) wt–sob w godzinach pracy; 8) wybór (D14), kryterium 17/20; 9) checklista, zrzuty, Word |
| Testy | `chat_harness.py` na produkcji (tylko odczyt, nowa rozmowa na pytanie); test sieci (zero ruchu przy wyłączonej chmurze); limity pamięci wszystkich usług (`tests/config/test_compose_limits.py` z nowymi usługami) |
| Nie w dniu | wymiany łożyska ani 14–16.12 |
| Droga powrotu | `docker compose stop chat ollama`; migracja 021 tylko dodaje obiekty – cofnięcie skryptem `DROP` ról i widoków w planie k8; Grafana – poprzednia wersja pulpitów z repo |

## 4. Pokrycie pulpitów: panel → narzędzie i parametry (D3, P7)

Zasada: każda liczba z pulpitów ma być osiągalna narzędziem dla dowolnego urządzenia i okresu albo ścieżką SQL.
Przebiegi czasowe (wykresy) czat oddaje jako statystyki okresu (min / śr. / maks.), tabelę dobową lub godzinową, CSV i przycisk
„Otwórz w Grafanie”. Wykresu nie rysuje. **Luki L1–L10** to propozycje do review (nowy parametr albo widok). Żadna nie wymaga nowego narzędzia
poza ewentualnym T12 z L9.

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
| | Rozkład napięcia (histogram) | tylko link (wizualizacja) – do decyzji | L7 |
| | Odchyłka częstotliwości | T8 {metric: frequency, agg: all, outside_band} (odchyłka = wartość − nominał) | L7 |
| | PF, Q/P | T8 {metric: power_factor}; Q/P jako metryka pochodna `reactive_ratio` | L7 |
| | THD U, THD I, kąt U–I | T8 {metric: thd_voltage / thd_current / phase_angle} | – |
| Koszty i stany (`aip-koszty`) | Koszt dziś / wczoraj / 7 dób / w tym miesiącu | T1 {period: today / yesterday / last_n_days 7 / this_month} | – |
| | Status cennika, Stawki obowiązujące dziś | widok `chat_tariffs` (SQL); T1 i T11 dopisują stawki tymczasowe | L9 |
| | Kalendarz dni wolnych | `config/site.yaml` – do decyzji: T12 `calendar` albo dopisek typu dnia w T1/T3/T11 | L9 |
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
| Stan i diagnostyka (`aip-diagnostyka`) | link_status, meter_status, kod błędu PLC–licznik, licznik błędów komunikacji, wiek danych licznika, wiersze na minutę | T9 {device, period} z rozbiciem na kody i sekundy (surowe `measurements`, do 90 dni) | L8 |
| | Sekundy bez pomiaru mocy na godzinę | T9 {device, period} | – |
| | Temperatura licznika, Czas pracy licznika | T8 {metric: meter_temperature / run_time} | – |

**Luki – propozycje:**

| Luka | Propozycja |
| --- | --- |
| L1 | T8 zwraca czas wystąpienia minimum i maksimum (`at`) |
| L2 | T8 `group_by`: none / hour / day (tabela ≤ 20 wierszy, reszta w CSV); T10 dostaje raport `measurement_hourly` |
| L3 | T1 `group_by`: + `hour` (limit 31 dni jak CSV godzinowy) |
| L4 | profil dzień tygodnia × godzina – ścieżka SQL na `chat_energy_minute`. Jeśli w k5 zapytanie przekroczy 5 s na 28 dniach – parametr T1 `group_by: weekday_hour` |
| L5 | T8 `compare: previous` (ten sam mechanizm co T1, D2) |
| L6 | T8 metryka `reactive_energy` (całka Q i przyrost licznika energii biernej) z `agg: sum`; zakres przez funkcję z ograniczeniem czasu (K6-U4) |
| L7 | T8 `agg: outside_band` (minuty poza pasmem i minuty z danymi) dla napięcia i częstotliwości, nominał i pasmo w `config/chat.yaml`; metryka pochodna `reactive_ratio` (Q/P); histogram napięcia – tylko link |
| L8 | T9 rozszerzony: sekundy wg kodu `meter_error_code` i `link_status`, przyrost licznika błędów, wiek danych licznika (maks.), wiersze na minutę, odchyłka całki mocy od licznika wzorcowego na dobę |
| L9 | widok `chat_tariffs` w 021 (stawki z datami obowiązywania, znacznik „tymczasowe”); kalendarz dni wolnych – do decyzji: T12 `calendar` (czy dzień jest wolny / lista dni wolnych w miesiącu) albo tylko dopisek typu dnia w wynikach T1/T3/T11 |
| L10 | T5 dla urządzeń rodzaju `pump`: stany praca / postój z `pump_1m_calc.running` (pompa nie ma `energy_state_1m`) |

Wszystkie luki to nowe wartości parametrów w katalogu i więcej pracy w k1 (katalog) oraz k3 (narzędzia). W fazie A nocy 8.12 katalog jest
mierzony w wersji z pomiaru. Po dopisaniu luk prefiks rośnie, więc `num_ctx` sprawdzam ponownie w k8 **[po pomiarze]**.

## 5. Co na `aip-test`, a co na produkcji

| Krok | Laptop / `aip-test` (przed k7c) | Produkcja (po k7c, w k8) |
| --- | --- | --- |
| k1 | całość (pytest bez bazy) | – |
| k2 | migracja 021, role, widoki – 3 świeże przebiegi | migracja 021 (K7aR-U1) |
| k3 | narzędzia + zapytania referencyjne na danych testowych | harness odczytem |
| k4 | router i szablony z atrapą, harness na atrapie | harness z wybranym modelem |
| k5 | walidator, ≥ 20 obejść, druga linia uprawnień | – (kod już przetestowany) |
| k6 | usługa `chat` z atrapą, pulpit „Czat AI”, próba osadzenia (O2) | Grafana z pulpitem + restart |
| k7 | dostawca chmurowy (atrapa HTTP), test braku ruchu | test sieci na produkcji |
| k8 | – | Ollama, `chat`, modele, pomiar RAM/CPU, porównanie, wybór |

Zmiany w `docker-compose.test.yml` i `tests/run-tests.sh` (k2, k6) to pliki testowe, A1 ich nie obejmuje.
Zmiana w `db/migrate.py` (k2) nie działa na produkcji, dopóki k8 nie uruchomi `migrate`.

## 6. Do uzupełnienia po pomiarze (raport `e6-pomiary-wstepne.md`)

| Pozycja | Gdzie trafi | Skąd |
| --- | --- | --- |
| Modele do porównania trafności w k8 (z czterech kandydatów) | `config/chat.yaml` (lista dozwolona), k8 | faza A–B: p95, JSON, RAM |
| `mem_limit` = `memswap_limit` Ollamy | `docker-compose.yml`, k8 | wzór D12: maks. (`anon` + `file_mapped`) × 1,25, w górę do 256 MiB |
| CPU Ollamy: `cpus` albo `cpuset` (W1–W3), `num_thread` | `docker-compose.yml`, `config/chat.yaml` | faza B + wpływ na `link_status` i wiersze/s |
| `num_ctx` (start 8192; 4096, jeśli się mieści) + zapas na luki z rozdz. 4 | `config/chat.yaml` | tokeny promptu z fazy A |
| `keep_alive` (P11: model stale w pamięci, jeśli RAM pozwala) | `config/chat.yaml` | RAM, czas ładowania (zimny start) |
| Liczba wymian w wątku (start 6) | `config/chat.yaml` | tryb `thread` – przyrost czasu |
| Cel czasu odpowiedzi (P10: p50 ≤ 20 s / p95 ≤ 45 s) – potwierdzenie albo korekta | kryterium k8 | fazy A i C |
| Obraz Ollamy (tag + digest) i digesty modeli | `docker-compose.yml`, `config/chat.yaml` | B0 (`e6-pomiary-b0.md`) |
| Ollama z katalogiem modeli tylko do odczytu (D7, „sprawdzić w k0”) | k8 | próba bez ładowania modelu na `aip-bench` po nocy pomiaru, przed 13.12 (bez obciążenia – A3 nie dotyczy); inaczej w k8 |
| `MemAvailable` ≥ 3 GiB pod obciążeniem (P9) | kryterium k8 | faza C |
| Modele embeddingów i pgvector | 6B (`e6b-decyzje.md`) – teraz nic | faza E, B0 (`vector`/`vectorscale`) |

## 7. Kalendarz (propozycja)

| Kiedy | Co |
| --- | --- |
| pn 7.12 | B0 (raport `e6-pomiary-b0.md` z digestem) |
| wt 8.12, 22:00 | noc pomiaru (rezerwa 9–10.12) |
| śr 9.12 | raport `e6-pomiary-wstepne.md`, uzupełnienie rozdz. 6 tego planu → review |
| 10–13.12 | k1 (bez bazy), potem k2 na `aip-test` (3 przebiegi) |
| 14–16.12 | **k7c** – etap 6 stoi |
| od 17.12 | k3–k7 kolejno, każdy z review |
| po k7 | k8 – wdrożenie, porównanie modeli wt–sob, wybór, kryterium 17/20 |

Daty po 13.12 zależą od k7c i review każdego kroku. Tempo nie jest celem, kolejność tak.

## 8. Otwarte decyzje

- **O1** – dostawca chmury (Claude albo Gemini): potrzebny przed k7.
- **O2** – `GF_PANELS_DISABLE_SANITIZE_HTML=true` albo sam link: potrzebne w k6 (próba na `aip-test`), wdrożenie w k8.
- **Luki L1–L10** (rozdz. 4) – które przyjmujemy. L9: T12 `calendar` czy dopisek. L7: histogram tylko jako link.
- **k2:** `REVOKE SELECT ON chat_log FROM app_reader` – tak / nie.

Plan e6-k0 gotowy do przeglądu.
