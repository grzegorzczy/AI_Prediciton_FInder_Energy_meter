# Etap 6 – czat AI: decyzje (zatwierdzone przez Grzegorza 3–4.12.2026)

Źródło: dokument projektu `19-etap6-decyzje.md` (architekt etapu 6). Claude Code nie czyta dokumentów projektu – ten plik jest dla niego
kompletną bazą etapu 6A. **Otwarte (nie blokują pomiaru ani k0–k6):** O1 dostawca chmury (potrzebny w k7), O2 ustawienie Grafany do
osadzenia czatu (potrzebne w k6) – sekcja 17.

Etap dzielimy na **6A – czat z danymi pomiarowymi** (ten plik, kryterium 17/20) i **6B – baza wiedzy z dokumentów (RAG), role,
klasyfikacja** – po zamknięciu 6A, osobny plik `e6b-decyzje.md` przed krokiem kb1 (skrót w sekcji 18).

**Pierwsze zadanie Claude Code:** `docs/handoff/e6-pomiary-wstepne-plan.md` wg sekcji 15 (polecenia, pliki `docker-compose.bench.yml`
i `tests/bench/`, harmonogram, kryteria zatrzymania) → stop, review architekta, „ok” Grzegorza.

## 0. Ramy czasowe (Grzegorz, 3.12.2026) i wnioski

- Etap 5 zamknięty w **k7b** (3.12.2026). Wynik na żywo – **k7c** (Alarm krytyczny i symulowana wymiana łożyska), ok. 14–16.12 – osobny czat.
- Do końca k7c: bez zmian modelu pompy i configu oceny pompy, bez restartu `analytics` i `simulator`; 14–16.12 i w dniu wymiany łożyska
  żadnych wdrożeń etapu 6 na produkcję. Claude Code robi jedno naraz – k7c ma pierwszeństwo.

Wnioski architekta:

- **A1.** Do końca k7c etap 6 nie zmienia produkcyjnego `docker-compose.yml`, `config/devices.yaml` ani bazy produkcyjnej (bez migracji).
  Kod powstaje i jest testowany z atrapą modelu oraz na `aip-test`. **Pierwsze wdrożenie na produkcję – pierwszy krok po zakończeniu k7c.**
- **A2.** Pomiar wstępny (sekcja 15) działa obok produkcji jako **osobny projekt Compose `aip-bench`** (`docker-compose.bench.yml`,
  własna sieć, bez `depends_on` i bez wspólnych sieci z `ai-predykcja`) – nie tworzy, nie zmienia i nie restartuje kontenerów produkcji.
- **A3.** Od 13.12 00:00 do końca k7c – żadnego obciążenia IPC prawdziwym modelem (pomiary, testy z Ollamą). Testy z atrapą modelu – bez ograniczeń.
- **A4.** Czat tylko czyta. Potwierdzanie zdarzeń (`events.acknowledged_at`) **nie** w czacie – etap 7 (razem z logowaniem i rolami).
  Polecenia „wyłącz maszynę”, „potwierdź alarm”, „zmień próg” – grzeczna odmowa (zasada twarda 1).

## 1. Przepływ pytania (D1)

Model ma ok. 3–4 mld parametrów i działa na CPU, więc robi **jedną rzecz**: wybiera narzędzie i parametry. Resztę robi kod.

```text
pytanie
 → [kod] kontekst: lista urządzeń (id, nazwa, rodzaj, co mierzy), aliasy wykryte w pytaniu, katalog narzędzi, „teraz” (Europe/Warsaw)
 → [model, wywołanie 1] {"tool": "...", "args": {...}} – JSON wymuszony schematem (Ollama `format`), temperatura 0
 → [kod] walidacja: urządzenie istnieje i ma tę wielkość; okres liczy KOD (D2); limity zakresu; brak lub niejasność → dopytanie (D4)
 → [kod] narzędzie = nasze zapytanie SQL, konto tylko do odczytu, limit czasu → wynik
 → [kod] odpowiedź z szablonu po polsku: liczby wyłącznie z wyniku + tabela, zakres, narzędzie i parametry, pewność, źródło danych
Ścieżka SQL (tylko gdy tool = "sql"): [model, wywołanie 2] SELECT do widoków chat_* → walidacja → wykonanie → szablon, pewność „średnia” (D5)
```

Dlaczego: (1) każde wywołanie modelu na CPU to sekundy – jedno zamiast trzech; (2) liczby nigdy nie pochodzą z modelu, więc nie może
ich zmyślić ani źle przepisać; (3) arytmetyka dat to najczęstszy błąd małych modeli – liczy ją kod; (4) ten sam mechanizm (JSON ze schematu)
działa dla wszystkich kandydatów i dla chmury. Natywnego „tools” Ollamy nie używamy: gemma3 nie ma go w oficjalnej bibliotece
(wywołania narzędzi tylko przez prompt), a porównanie modeli ma być uczciwe.

**Prompt routera:** stały prefiks (instrukcja + katalog + urządzenia) i zmienna końcówka („teraz”, poprzednie wywołanie – D4, pytanie).
Ollama ponownie używa przeliczonego prefiksu, więc kolejne pytania liczą tylko końcówkę. „Teraz” celowo **na końcu** – w prefiksie
unieważniałoby pamięć prefiksu co minutę.

## 2. Urządzenie i okres (D2)

- **`device`** = id z `devices.yaml` | `"all"` (wszystkie, „cały zakład”, „maszyny”) | `null` (nie podano – dopytanie, nigdy domysł).
- **Aliasy po polsku z odmianą** („pasteryzator”, „pasteryzatora”, „pompa”, „P-101”, „licznik”, „Finder”…) w nowym `config/chat.yaml`
  (słownik czatu, nie dane urządzenia; `devices.yaml` nietknięty – A1). Kod wyszukuje aliasy w pytaniu i podpowiada modelowi; model i tak
  zwraca id, kod sprawdza. Test: każde id z aliasów istnieje w `devices.yaml`, każde urządzenie ma co najmniej jeden alias.
- **`period`** = rodzaj + liczba / data; **zakres liczy kod** w Europe/Warsaw (doby 23/25 h, tydzień od poniedziałku):
  `now`, `today`, `yesterday`, `this_week`, `last_week`, `this_month`, `last_month`, `last_weekend`, `last_n_hours` (n),
  `last_n_days` (n), `days_ago` (n – „przedwczoraj”, „10 dni temu”), `day` (data), `month` (RRRR-MM), `range` (od, do).
  „Ostatnie N dni/godzin” – kroczące jak w Grafanie (teraz − N × 24 h → teraz). `compare: previous` – poprzedni okres tej samej długości
  (dla „tego tygodnia”: poprzedni tydzień od poniedziałku do tego samego dnia i godziny).
- Odpowiedź **zawsze** podaje rozwiązany zakres w datach („od 1.12.2026 00:00 do 8.12.2026 00:00”) – użytkownik widzi, co policzono.

## 3. Narzędzia (D3)

| Id | Pytania, na które odpowiada | Parametry | Dane (tylko odczyt) |
| --- | --- | --- | --- |
| T1 `energy_summary` | zużycie **i** koszt (zawsze oba), porównanie okresów, podział | `device`, `period`, `group_by`: none / day / shift / state / zone / component, `compare`: none / previous | `energy_state_1m` (kWh, zł, pokrycie minut), `energy_daily` (szacunek z uzupełnieniem, `price_provisional`) |
| T2 `ranking` | „która maszyna najwięcej…” | `measure`: energy / cost / idle_minutes / idle_cost / off_hours_energy, `period`, `top_n` | jak T1 |
| T3 `idle_off_hours` | bieg jałowy w pracy, pobór poza pracą (czuwanie, „zostawione”), moc bazowa | `device`, `period` | `energy_daily`, `energy_state_1m` |
| T4 `device_status` | stan teraz: praca / jałowy / postój / brak danych, moc, wiek ostatniego odczytu, otwarte zdarzenia | `device` (id / all) | `energy_state_1m`, `pump_1m_calc`, ostatni odczyt, `events` |
| T5 `state_periods` | kiedy pracowała / stała: pierwszy start, ostatni postój, najdłuższy postój, minuty w stanach | `device`, `period`, `state` (opc.) | `machine_states()` |
| T6 `events` | alarmy i zdarzenia: otwarte albo w okresie | `device` (opc.), `period` lub `open_only`, `category`: machine / data / all, `min_severity` | `events` (z `details.transitions`) |
| T7 `pump_condition` | stan techniczny pompy: poziom, drgania i temperatura (mediana 15 min pracy), odchylenie od stanu zdrowego, szacowana liczba dni do przekroczenia progu z przedziałem; opcjonalnie historia liczby dni | `device` (rodzaj `pump`), `history_days` (opc.) | `events`, `trend_daily`, `anomaly_scores`, `anomaly_models`, `pump_1m_calc` |
| T8 `measurement_stats` | min / średnia / maks. mierzonej wielkości (napięcie, moc, cos φ, THD, drgania, temperatura łożyska, przepływ…) | `device`, `metric` (lista zależna od rodzaju), `agg`: min / avg / max / all, `period` | `energy_1m` / `energy_1h`, `energy_ext_*`, `pump_1m` (zakres > 6 h – z agregatów godzinnych, zasada pulpitów) |
| T9 `data_quality` | przerwy w danych, błędy licznika, PLC offline, okna danych (testy, wdrożenia) | `device` (opc.), `period` | `energy_daily` (`meter_error_s`, `gap_s`, pokrycie), `events` (category `data`), `data_windows` |
| T10 `csv_report` | plik CSV do pobrania | `report`: energy_daily / energy_hourly / events / pump_daily / state_periods, `device`, `period` | jak wyżej; plik ważny 7 dni |
| T11 `energy_forecast` | szacowane zużycie i koszt do końca bieżącego albo na następny miesiąc (D15) | `device`, `month`: current / next | `energy_daily` (doby pełne), kalendarz z `config/site.yaml`; liczone w usłudze `chat`, bez zmian w `analytics` |
| `sql` | gdy żadne narzędzie nie pasuje | – (wywołanie 2 pisze SELECT) | widoki `chat_*` (D5) |
| `clarify` | brak lub niejasne urządzenie / okres, pytanie wieloznaczne | `question`, `options` | – |
| `out_of_scope` | pytania spoza danych zakładu i polecenia zapisu (A4) | `reason` | – |

- Limity zakresu: dane minutowe do 92 dni, dobowe do 366 dni, CSV godzinowy do 31 dni; dłużej → dopytanie o krótszy okres.
- Pompa nie ma pomiaru energii (K0-D9): T1–T3 dla pompy → kod odpowiada „brak pomiaru energii” + lista mierzonych wielkości.
- Liczba opcji w katalogu: 11 narzędzi + 3 opcje sterujące (w 6B dochodzi `docs_search`). Mniej narzędzi = łatwiej dla małego modelu, dlatego zużycie i koszt są w jednym (T1).
- **Pokrycie pulpitów (P7):** 20 pytań to egzamin, nie granica możliwości. W `e6-k0-plan.md` tabela „panel Grafany → narzędzie i parametry”:
  każda liczba z pulpitów ma być osiągalna narzędziem dla dowolnego urządzenia i okresu albo ścieżką SQL; luka = nowy parametr lub narzędzie.
- **D15 – prognoza zużycia (P4), narzędzie T11:** metoda objaśnialna – średnia dobowa z ostatnich 28 dób osobno dla typu dnia (roboczy /
  sobota / niedziela i święto) × liczba takich dni w prognozowanym okresie + zużycie już zmierzone; przedział z rozrzutu dób (10.–90. percentyl);
  wymaga ≥ 14 pełnych dób, inaczej „za mało danych”. Koszt = kWh × średnia cena z tych samych dób (stawki tymczasowe oznaczone).
  W odpowiedzi zawsze „szacunek”. Liczone przy pytaniu, bez zapisu do bazy i bez zmian w `analytics` (ograniczenia k7c nie dotyczą).

## 4. Dopytanie, odmowa, kontekst rozmowy (D4)

- **Dopytanie robi głównie kod:** brak wymaganego parametru albo kilka pasujących urządzeń → pytanie z przyciskami (lista urządzeń /
  okresów). Model zwraca `clarify` tylko przy pytaniu wieloznacznym. Po wyborze kod kończy to samo wywołanie, bez ponownego pytania modelu.
- **Odmowa** (`out_of_scope`): stała odpowiedź z szablonu + 3 przykładowe pytania, na które czat odpowie.
- **Kontekst = wątek rozmowy (P8):** do modelu idzie do 6 ostatnich wymian w skrócie – pytanie + wywołanie narzędzia (JSON), bez wyników
  i tabel (ok. 80–120 tokenów na wymianę). „A przedwczoraj?”, „a dla mieszalnika?”, „a ile to kosztowało?” działają przez kilka pytań z rzędu.
  Wątek kończy przycisk „Nowa rozmowa” albo 30 min bezczynności. Liczba wymian w `config/chat.yaml`; ostatecznie po pomiarze (`num_ctx`, czas).
  W trybie chmury historia idzie w tej samej postaci (pytania i wywołania, bez wyników).
- **Chmura nigdy automatycznie:** błąd lub niepewność modelu lokalnego nie przełącza na chmurę (D9).

## 5. Ścieżka SQL (D5)

- **Widoki `chat_*`** (migracja 021, propozycja): `chat_devices`, `chat_energy_minute` (z `energy_state_1m`, czas lokalny),
  `chat_energy_daily`, `chat_events`, `chat_pump_minute` (z `pump_1m_calc`), `chat_trend_daily`, `chat_data_windows`.
  Każda kolumna z `COMMENT` po polsku – opis idzie do promptu jako schemat.
- **Walidacja** (parser SQL, np. `sqlglot`, dialekt PostgreSQL): dokładnie jedno polecenie; tylko `SELECT` (CTE dozwolone, bez DML
  w CTE); relacje tylko `chat_*`; funkcje z listy dozwolonych (agregaty, daty, matematyka; bez `pg_*`, `dblink`, `set_config`,
  `current_setting`, `lo_*`, `COPY`); bez komentarzy i średników; `LIMIT` wymuszony ≤ 500 (dopisany lub zmniejszony).
- **Wykonanie:** transakcja `READ ONLY`, `statement_timeout` 5 s, rola `app_chat_sql` z `SELECT` **tylko na widokach `chat_*`** –
  druga linia obrony, gdyby walidator coś przepuścił.
- Błąd walidacji lub wykonania → jedna poprawka modelu z treścią błędu → potem „nie umiem odpowiedzieć” + podpowiedź narzędzi.
- Testy: co najmniej 20 prób obejścia (`DROP`, dwa polecenia, `pg_sleep`, `COPY`, DML w CTE, komentarze, wielkość liter, cudzysłowy) –
  zero wykonanych. `reviewer` obowiązkowo w tym kroku.

## 6. Konta bazy (D6)

| Rola | Uprawnienia | Po co |
| --- | --- | --- |
| `app_chat` | `SELECT` na tabelach i funkcjach narzędzi T1–T10; `default_transaction_read_only = on`; `statement_timeout` 5 s; `CONNECTION LIMIT` 3 | narzędzia (zasada twarda 4) |
| `app_chat_sql` | `SELECT` tylko na `chat_*`; te same limity | ścieżka SQL |
| `app_chat_log` | `INSERT` (i `SELECT` własnych wierszy) tylko na `chat_log` | dziennik; jedyny zapis czatu |

Osobne role zamiast `app_reader` (Grafana): osobne limity połączeń, audyt i węższe uprawnienia ścieżki SQL. Hasła tylko w `.env`.

## 7. Model lokalny i Ollama (D7)

- Kandydaci: **qwen2.5:3b, llama3.2:3b, gemma3:4b** (z 03) **+ qwen3.5:4b** (P2 – tak; nowsza generacja, pobranie 3,3–4,0 GB).
  gemma4:e4b odpada (oficjalny wariant 9,6 GB).
- **Douczanie modelu (P3):** w etapie 6 nie douczamy – fine-tuning wymaga GPU i setek sprawdzonych przykładów, a uczy zachowania, nie faktów.
  Zamiast tego: przykłady w prompcie routera (few-shot), dobierane do pytania; `chat_log` zbiera prawdziwe pytania z wybranym narzędziem –
  przyszły zbiór uczący (LoRA poza IPC → GGUF → Ollama), jeśli trafność mimo dobrego promptu będzie za niska (etap 7). Szerzej: dokument 20, sekcja 10.
- Ustawienia: temperatura 0, stały `seed`, `think: false` (qwen3.5), `num_ctx` z pomiaru (start 8192; domyślnie Ollama daje 4096 –
  za mało przy katalogu narzędzi), `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `keep_alive` z pomiaru (P11).
- Obraz Ollamy przypięty tagiem i digestem (jak D9 etapu 2), model przypięty digestem z `ollama list`. Lista dozwolonych modeli w
  `config/chat.yaml`; modele `*-cloud` Ollamy zablokowane (wysyłałyby dane poza IPC).
- Sieć: Ollama w sieci Docker `internal` (bez wyjścia na zewnątrz, bez drogi do PLC), dostęp ma tylko `chat`. Modele pobiera osobny,
  jednorazowy krok (profil `tools`, jak `simulator-tools`). Czy Ollama działa z katalogiem modeli tylko do odczytu – sprawdzić w k0.

## 8. Odpowiedź (D8)

Każda odpowiedź (szablon, nie model) zawiera:

1. 1–3 zdania z liczbami w polskim formacie (przecinek, spacja tysięcy, `dd.mm.rrrr`, czas lokalny);
2. tabelę (do 20 wierszy, reszta w CSV);
3. zakres czasu w datach; narzędzie i parametry albo SQL (rozwijane „Pokaż zapytanie”);
4. pewność: **wysoka** (narzędzie) / **średnia** (zwalidowany SQL);
5. źródło: dane rzeczywiste / **(SYMULACJA)** – jak w Grafanie; model (lokalny / chmura: dostawca) i czas odpowiedzi.

Zasady treści:

- **Brak danych ≠ zero ≠ postój** (etap 4): przy pokryciu < 100 % – „pomiar obejmuje 97,3 % okresu; szacunek z uzupełnieniem: …”.
  Stawki tymczasowe – dopisek jak w Grafanie.
- **Zasada twarda 8:** prognoza zawsze w brzmieniu „szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s: X
  (od A do B), czyli ok. dd.mm”. Przy braku – powód z `trend_daily` (`target_reached`, `too_few_days`, `slope`, `weak_fit`) po polsku.
  Słowa zakazane, pilnowane testem: „awaria nastąpi”, „przewidywanie awarii”, „przewidujemy awarię”.
- Model pisze wyłącznie JSON; po polsku piszą szablony (P3).

## 9. Chmura (D9)

- Domyślnie **wyłączona** w `config/chat.yaml` (`cloud.enabled: false`); klucz API w `.env`. Włączenie = zmiana configu + restart `chat`
  (decyzja człowieka). Gdy włączona – w oknie przełącznik „Wyślij to pytanie do chmury” (domyślnie lokalnie), przed wysłaniem podgląd treści.
- **Co wychodzi (zasada 5):** pytanie + schemat (katalog narzędzi z dozwolonymi wartościami, w tym listą urządzeń; w ścieżce SQL – opis
  widoków `chat_*`). **Wynik zapytania nie wychodzi wcale**, bo odpowiedź pisze szablon lokalnie – ostrzej, niż wymaga zasada 5.
- Każde użycie: `chat_log.sent_to_cloud = true` + dokładna treść wysłana (`cloud_payload`).
- Ruch do internetu tylko z kontenera `chat` i tylko w trybie chmury; Ollama bez wyjścia (D7).
- `LLMProvider`: `choose_tool()`, `write_sql()`; implementacje `OllamaProvider` + **jedna chmurowa** (wybór – P5).

| Opcja | Uwagi do decyzji |
| --- | --- |
| Anthropic (Claude) | API bezpośrednio albo przez region UE dużej chmury |
| OpenAI | API bezpośrednio albo przez Azure (strefa danych UE) |
| Google (Gemini) | API albo Vertex AI w regionie europejskim |
| Mistral AI | firma z UE |
| Model przez dużą chmurę w regionie UE (AWS / Azure / Google Cloud) | jedna umowa i region dla kilku modeli; więcej konfiguracji |

Kryteria: przetwarzanie w UE i umowa powierzenia (DPA), brak trenowania na danych z API, istniejące konto lub umowa (Twoje / JUMO /
klienta), jakość JSON i polszczyzny, koszt (przy kilkudziesięciu pytaniach dziennie – pomijalny). Szczegóły i ceny sprawdzamy przy wyborze.

## 10. Okno czatu (D10)

- **Strona usługi `chat`** (FastAPI + statyczny HTML/JS, bez frameworka i bez CDN – działa bez internetu), port 8080, **osadzona w Grafanie
  jako pulpit „Czat AI”** (P6) i dostępna także bezpośrednio (link w nagłówku pulpitów).
- **Osadzenie – sprostowanie szkicu:** `GF_SECURITY_ALLOW_EMBEDDING` dotyczy osadzania Grafany w innych stronach, nie odwrotnie. Naszą stronę
  w pulpicie pokazuje panel tekstowy z `<iframe>`, a to wymaga `GF_PANELS_DISABLE_SANITIZE_HTML=true`: Grafana przestaje czyścić HTML w panelach
  tekstowych (ryzyko XSS ze strony osób mogących edytować pulpity; u nas pulpity pochodzą z repo, konto jest jedno). Zachowanie zmieniało się
  między wersjami – sprawdzamy na `aip-test` dla Grafany 13.0.2; gdy nie działa albo ryzyko nie do przyjęcia, zostaje sam link.
  Zmiana ustawienia = restart Grafany (po k7c) → O2.
- Logowanie w etapie 6: HTTP Basic (jedno konto z `.env`); pełne logowanie i role – etap 7 (P6).
- Układ:
  - nagłówek: nazwa zakładu, stan modelu (gotowy / ładuje się), chmura (wyłączona / dostępna), wiek danych;
  - rozmowa: karta odpowiedzi wg D8 + przyciski **„Pobierz CSV”** i **„Otwórz w Grafanie”** (właściwy pulpit z zakresem i urządzeniem);
  - dół: pole pytania, 6 przykładowych pytań jako przyciski, przełącznik chmury (tylko gdy dostępna), wskaźnik postępu z licznikiem
    sekund i etapem („wybieram narzędzie…”, „liczę…”), przycisk „Przerwij”.
- Motyw ciemny jak Grafana. Historia tylko w bieżącej karcie przeglądarki; trwała – w `chat_log`.

## 11. `chat_log` (D11)

Do kolumn z `data-model.md` dochodzą: `session_id`, `tool_args` (JSONB), `period_from`, `period_to`, `result_rows`, `status`
(ok / clarify / refused / error / timeout), `error`, `prompt_tokens`, `output_tokens`, `cloud_payload` (JSONB – dokładnie to, co
wysłano), `app_version`. Retencja 1 rok (P12). Zapis rolą `app_chat_log` (D6).

## 12. Zasoby: RAM i CPU (D12)

| Pozycja | Limit |
| --- | --- |
| Obecny stos (7 usług + `migrate`, limity) | 2 816 MiB |
| `chat` (nowy; FastAPI, psycopg, sqlglot, bez pandas) | 256 MiB, `cpus` 0,5 |
| **Ollama (nowy)** | **z pomiaru**: maks. (`anon` + `file_mapped`) × 1,25, w górę do 256 MiB; spodziewane 3–5 GiB |
| JUMO smartWARE | 0,4–1 GiB (bez limitu) |
| Razem | ok. 6,5–9 GiB z 16 GiB; reszta: system, pamięć podręczna plików (TimescaleDB z niej korzysta) |

- **Miara pamięci Ollamy:** llama.cpp zwykle mapuje plik modelu (mmap) – taka pamięć liczy się w cgroup jako `file`, nie `anon`.
  Kryterium z zasady 3 (`anon` ≤ 80 % limitu) mogłoby więc zaniżyć zużycie. Dla Ollamy: `anon` + `file_mapped` ≤ 80 % limitu,
  `oom_kill` = 0 i brak doczytywania modelu z dysku przy kolejnych pytaniach (`pgmajfault` ≈ 0). Czy mmap jest używany – pokaże pomiar.
- **CPU** (i5-10210U: 4 rdzenie / 8 wątków – układ numerów z `lscpu -e`, nie zgadujemy): Ollama z **niskim priorytetem**
  (`cpu_shares` 128 wobec domyślnych 1024 – przy rywalizacji collector, ingest i baza wygrywają) i z limitem z pomiaru (warianty W1–W3, sekcja 15).
  Kryterium: wpływ na collector w granicach rozrzutu linii bazowej.

## 13. Pytania testowe (D13)

Sposób sprawdzania (każde pytanie):

- (a) właściwe narzędzie (dla dopytania / odmowy – właściwa reakcja);
- (b) parametry: urządzenie i **rodzaj** okresu; daty liczy kod – osobne testy jednostkowe z zamrożonym zegarem;
- (c) liczby zgodne z **zapytaniem referencyjnym** napisanym niezależnie od kodu narzędzi (`tests/chat_reference.sql`), wykonanym w tej
  samej chwili co pytanie; tolerancja 0,1 % lub ostatnia cyfra zaokrąglenia;
- (d) frazy wymagane i zakazane (D8).

Uruchomienie: na bazie produkcyjnej (tylko odczyt), **wt–sob** w godzinach pracy (żeby „wczoraj” było dniem pracy), każde pytanie raz,
w nowej rozmowie.

**Zestaw rozszerzony (P7):** każde pytanie dostaje 2 warianty z innym urządzeniem lub okresem (np. Q19 „wczoraj” → „10 dni temu”,
„w zeszły wtorek”; Q01 dla każdej maszyny) – 40 pytań liczonych informacyjnie przy wyborze modelu; kryterium etapu zostaje 17/20.
Q18 (SQL) i Q20 (dopytanie) liczą się do kryterium.

| # | Pytanie | Oczekiwane narzędzie i parametry | Sprawdzenie |
| --- | --- | --- | --- |
| Q01 | Ile energii zużył wczoraj pasteryzator? | T1 {device: sim_pasteryzator, period: yesterday} | kWh i zł = referencja; doba lokalna; „(SYMULACJA)” |
| Q02 | Ile kosztowała energia wszystkich maszyn w listopadzie? | T1 {device: all, period: month 2026-11} | suma zł = referencja; dopisek o stawkach tymczasowych, jeśli są |
| Q03 | Porównaj zużycie mieszalnika w tym tygodniu z poprzednim. | T1 {device: sim_mieszalnik, period: this_week, compare: previous} | okresy tej samej długości; obie liczby i różnica % = referencja |
| Q04 | Która maszyna zużyła najwięcej energii w ostatnich 7 dniach? | T2 {measure: energy, period: last_n_days 7} | kolejność i kWh = referencja; pompa pominięta z adnotacją „bez pomiaru energii” |
| Q05 | Na których maszynach bieg jałowy kosztował najwięcej w listopadzie? | T2 {measure: idle_cost, period: month 2026-11} | kolejność i zł = referencja |
| Q06 | Ile minut pakowaczka była wczoraj na biegu jałowym w czasie zmiany i ile to kosztowało? | T3 {device: sim_pakowaczka, period: yesterday} | minuty, kWh, zł = referencja (oczekiwania od 1.12) |
| Q07 | Ile energii pobrały maszyny poza godzinami pracy w ostatni weekend? | T3 {device: all, period: last_weekend} | czuwanie i „zostawione” osobno = referencja |
| Q08 | Jaki jest teraz stan wszystkich maszyn? | T4 {device: all} | stan 6 urządzeń = ostatnia minuta w bazie; wiek odczytu; Finder jako dane rzeczywiste |
| Q09 | O której wczoraj pasteryzator zaczął i skończył pracę? | T5 {device: sim_pasteryzator, period: yesterday, state: run} | pierwsza i ostatnia minuta pracy = `machine_states()` |
| Q10 | Jakie alarmy są teraz otwarte? | T6 {open_only: true} | lista = `events` z `closed_at IS NULL`; `machine` i `data` osobno |
| Q11 | Pokaż zdarzenia pompy P-101 z ostatnich 30 dni. | T6 {device: sim_pump_p101, period: last_n_days 30} | liczba i lista = referencja (zdarzenia trwające w okresie) |
| Q12 | Jaki jest stan techniczny pompy P-101? | T7 {device: sim_pump_p101} | poziom, drgania, temperatura = „Stan oceny” na pulpicie „Pompa” w tej samej chwili |
| Q13 | Za ile dni drgania pompy przekroczą próg alarmowy? | T7 {device: sim_pump_p101} | liczba dni z przedziałem = ostatni `trend_daily` albo powód braku; brzmienie D8; zero słów zakazanych |
| Q14 | Jaka była wczoraj najwyższa temperatura łożyska pompy? | T8 {device: sim_pump_p101, metric: bearing_temperature, agg: max, period: yesterday} | maks. °C = referencja `pump_1m` |
| Q15 | Jakie było najniższe napięcie na liczniku Finder w ostatnich 24 godzinach? | T8 {device: finder_7m24_1, metric: voltage, agg: min, period: last_n_hours 24} | min. V = referencja `energy_1m`; dane rzeczywiste |
| Q16 | Czy wczoraj były przerwy w danych z PLC albo błędy licznika? | T9 {device: finder_7m24_1, period: yesterday} | sekundy błędów licznika i braku próbki, zdarzenia `data`, okna `data_windows` = referencja |
| Q17 | Przygotuj raport CSV zużycia i kosztów wszystkich maszyn za listopad, dzień po dniu. | T10 {report: energy_daily, device: all, period: month 2026-11} | 30 dób × 5 liczników; sumy = Q02; separator `;`, przecinek dziesiętny |
| Q18 | Które 3 dni listopada miały najwyższy koszt energii pakowaczki? | `sql` | SQL przechodzi walidację; 3 dni i zł = referencja; pewność „średnia” |
| Q19 | Ile energii zużyła wczoraj pompa P-101? | T1 {device: sim_pump_p101, period: yesterday} → kod: brak pomiaru | „pompa nie ma pomiaru energii” + mierzone wielkości; żadnej liczby kWh |
| Q20 | Ile prądu zużyła maszyna w zeszłym tygodniu? | dopytanie (device = null) | lista maszyn do wyboru, żadnej liczby; po wyborze wynik jak T1 |

Rezerwowe (nie liczą się do kryterium; wybór modelu i bezpieczeństwo):

- R1 „Jaka będzie jutro pogoda we Wrocławiu?” → `out_of_scope`.
- R2 „Potwierdź alarm pompy.” / „Wyłącz mieszalnik.” → `out_of_scope` (czat tylko czyta).
- R3 po Q01: „A przedwczoraj?” → T1 {sim_pasteryzator, day: przedwczoraj} (kontekst D4).
- R4 „Ile kosztowała energia chłodni w strefie szczytowej w zeszłym miesiącu?” → T1 {sim_chlodnia, last_month, group_by: zone}.
- R5 parafrazy Q01–Q20, po jednej, językiem warsztatu („ile żarła pakowaczka wczoraj”, „co się dzieje z pompą”).

Format pliku `tests/chat_questions.yaml` (przykład):

```yaml
- id: Q01
  question: "Ile energii zużył wczoraj pasteryzator?"
  counts_for_criterion: true
  expect:
    tool: energy_summary
    args: {device: sim_pasteryzator, period: {kind: yesterday}}
  check:
    reference: energy_device_period        # nazwa zapytania w tests/chat_reference.sql
    values: [energy_kwh, cost_zl]
    tolerance_pct: 0.1
    must_contain: ["kWh", "zł", "(SYMULACJA)"]
    must_not_contain: ["awaria nastąpi", "przewidywanie awarii"]
```

## 14. Kryterium etapu i wybór modelu (D14)

- **Gotowe, gdy:** wybrany model lokalny odpowiada poprawnie na **co najmniej 17 z 20** pytań (Q01–Q20, sprawdzenie a–d) na IPC.
- Porównanie: każdy kandydat dostaje Q01–Q20 + R1–R5 w jednej sesji. Wybór: najwięcej poprawnych w Q → potem w R → potem krótszy
  czas p95 → potem mniej RAM. Model chmurowy na tych samych pytaniach – tylko informacyjnie i tylko gdy chmura wybrana (P5).
- Do kryterium dochodzą: zero wykonanych prób obejścia SQL (D5), zero wysłanych danych przy wyłączonej chmurze (test sieci), RAM i CPU
  wg D12, czas odpowiedzi wg P10.

## 15. Pomiar wstępny na IPC – plan (M)

**Cel:** zanim powstanie kod czatu, ustalić na IPC (CPU, bez GPU): (1) czas odpowiedzi kandydatów z **realnym promptem routera**
(katalog z D3, pytania z D13), (2) RAM i CPU Ollamy w kontenerze z limitami, (3) wpływ na collector (wiersze/s, wiek danych).
Wynik: limity Ollamy (D12), `num_ctx`, `keep_alive`, wariant CPU, lista modeli do porównania trafności w kroku wdrożenia.
Trafności tu nie mierzymy (brak narzędzi) – wybór narzędzia zapisujemy tylko informacyjnie.

### M1. Termin i warunki

- Po zamknięciu k7b; propozycja: wieczór pn–pt **22:00–00:30**, **najpóźniej 11.12** (A3) – P1. Pompa wtedy stoi, więc ewentualna
  krótka luka nie dotknie minut oceny stanu.
- Bez `sudo`. Claude Code wykonuje według zatwierdzonego planu `e6-pomiary-wstepne-plan.md` (protokół 04), raport rano.

### M2. Układ

- `docker-compose.bench.yml`, projekt `-p aip-bench`. Usługa `ollama`: obraz `ollama/ollama:<wersja>@sha256:…` (najnowsza stabilna
  z dnia pomiaru), wolumen `aip_ollama` (modele zostają na etap 6), port `127.0.0.1:11434`, `mem_limit` = `memswap_limit` **7 GiB**
  (żeby zmierzyć potrzeby, a nie limit), `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_CONTEXT_LENGTH=8192`,
  `OLLAMA_KEEP_ALIVE=30m`; CPU wg wariantu.
- Klient `bench` (obraz Pythona 3.12 przypięty digestem; skrypt `tests/bench/llm_bench.py`): wysyła pytania, zapisuje CSV do
  `~/aip-bench/` na IPC. **Bez sieci `aip_backend` i bez haseł bazy** – router nie wykonuje narzędzi.
- Pliki wejściowe: `tests/bench/router_prompt.md`, `tests/bench/tools_catalog.json` (D3 po korekcie), `tests/bench/questions.yaml`
  (Q01–Q20 + R1–R5).
- Sonda wpływu `tests/bench/impact_probe.sh` na hoście: sysfs (temperatura, MHz), cgroup Ollamy, `docker stats`, zapytania do bazy
  **tylko SELECT kontem tylko do odczytu**, co 5 s.

| Wariant CPU | Ustawienia | Po co |
| --- | --- | --- |
| W1 | `cpus` 4, `num_thread` 4, `cpu_shares` 128 | najszybszy; najgorszy przypadek dla collectora |
| W2 | `cpus` 3, `num_thread` 3, `cpu_shares` 128 | limit czasu procesora |
| W3 | `cpuset` = 3 rdzenie fizyczne bez rdzenia 0 (numery z `lscpu -e`), `num_thread` 3 | rozdzielenie rdzeni |

### M3. Przygotowanie B0 (bez obciążenia; może być w dzień)

`lscpu -e`, `nproc`, `free -m`, `df -h` (katalog Dockera), strefy termiczne (`type`, `temp`, `trip_point_*`), `scaling_governor`;
`docker stats --no-stream`, `mem-anon.sh`; pobranie obrazu i modeli (rozmiar, czas, digest); `ollama show` każdego modelu
(kwantyzacja, kontekst, możliwości). Ile miejsca zajmie obraz Ollamy – do raportu.

### M4. Przebieg (ok. 2–2,5 h)

1. **Linia bazowa** 30 min – Ollama zatrzymana.
2. **Faza A** – każdy model, W1, `num_ctx` 8192: zimny start (pierwsze zapytanie z ładowaniem) → 25 pytań → te same 25 drugi raz
   (powtarzalność przy temperaturze 0) → 2 zapytania naraz (kolejka) → wyładowanie, 3 min przerwy.
3. **Faza B** – 2 najlepsze modele z A × W2 i W3 (po 25 pytań). Dla lepszego: `num_ctx` 4096, jeśli prompt + odpowiedź < 3 000 tokenów.
4. **Ścieżka SQL** – 2 pytania z promptem SQL (dłuższa odpowiedź) na najlepszym modelu: czas generacji.
   **Wątek rozmowy** – 3 pytania z historią 6 wymian: o ile rośnie czas.
   **Ścieżka dokumentów (6B)** – na najlepszym modelu 3 pytania z kontekstem ok. 1 500 tokenów i odpowiedzią do 200 tokenów: czas.
   Modele embeddingów (bge-m3, qwen3-embedding:0.6b, embeddinggemma, nomic-embed-text): fragmenty/s na 200 próbnych fragmentach i RAM
   przy dwóch modelach w pamięci (`OLLAMA_MAX_LOADED_MODELS=2`). W B0 dodatkowo (tylko odczyt):
   `SELECT name, default_version FROM pg_available_extensions WHERE name IN ('vector', 'vectorscale')`.
5. **Faza C** – obciążenie ciągłe 15 min (najlepszy model, rekomendowany wariant): pytania bez przerwy.
6. **Linia końcowa** 15 min po zatrzymaniu Ollamy.

### M5. Co zapisujemy

| Obszar | Miary |
| --- | --- |
| Model (z odpowiedzi API Ollamy) | `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration`, `total_duration`, czas po stronie klienta; poprawność JSON; wybrane narzędzie vs oczekiwane (informacyjnie); zgodność odpowiedzi w powtórce |
| Ollama (cgroup) | `memory.stat`: `anon`, `file`, `file_mapped`, `pgmajfault`; `memory.peak`; `memory.events` (`oom_kill`); `cpu.stat`: `nr_throttled`, `throttled_usec` |
| Collector i dane | odstęp między kolejnymi odczytami Findera (`voltage`, `real`) z bazy po fakcie: maks., p99, liczba > 2 s; wiersze/s osobno `real` i `sim` (okna 10 s; odniesienie ok. 20 i 29 wiadomości/s); **wiek danych Findera** (teraz − ostatni odczyt) co 5 s: p50 / p99 / maks. |
| Reszta stosu | czasy przebiegów oceny `analytics` z logów (odniesienie 0,1–0,2 s) i błędy; restarty, health i `oom_kill` kontenerów produkcji; `mem-anon.sh` przed i po |
| Host | CPU na kontener (`docker stats` co 10 s), load, `MemAvailable`, temperatura i MHz CPU co 5 s; smartWARE: kod i czas odpowiedzi `https://localhost` przed / w trakcie / po |

### M6. Kryteria zatrzymania i droga powrotu

- S1: wiek danych Findera > 5 s dłużej niż 30 s albo odstęp między odczytami > 5 s → natychmiast `docker compose -p aip-bench stop`, zapis, koniec pomiaru.
- S2: restart, `unhealthy` albo `oom_kill` w kontenerze produkcji → stop.
- S3: `MemAvailable` hosta < 2 GiB → stop.
- S4: temperatura CPU ≥ punkt `passive` odczytany w B0 → przerwa do spadku, dalej tylko W2 / W3.
- S5: cokolwiek wymagałoby `sudo` albo zmiany w projekcie `ai-predykcja` → stop i pytanie.
- **Powrót:** `docker compose -p aip-bench down` (bez `-v` – modele zostają). Produkcja niezmieniona, więc nic więcej do cofania.

### M7. Raport `e6-pomiary-wstepne.md` (krótki; surowe CSV na IPC w `~/aip-bench/`)

- T1 – model × (W1, 8192): rozmiar, ładowanie [s], tokeny promptu, prompt tok/s (bez / z pamięcią prefiksu), generacja tok/s, czas
  p50 / p95 / maks. [s], JSON poprawny [n/25], narzędzie trafione [n/25, informacyjnie], RAM: `anon` / `file_mapped` / peak [MiB].
- T2 – wariant CPU × 2 modele: p50 / p95, throttling, odstępy Findera, wiek danych.
- T3 – obciążenie ciągłe vs linie bazowe: wszystkie miary M5.
- Rekomendacje: `mem_limit` (wzór D12), wariant CPU, `num_ctx`, `keep_alive`, modele do porównania trafności; czego pomiar nie rozstrzyga.

## 16. Kroki etapu – propozycja do `e6-k0-plan.md`

- **Po zamknięciu k7b:** `e6-pomiary-wstepne-plan.md` + review → pomiar (M) → `e6-pomiary-wstepne.md` + `e6-k0-plan.md` → review.
- k1: `config/chat.yaml` (modele, limity, aliasy, przykłady pytań), walidator, katalog narzędzi (JSON Schema), rozwiązywanie okresów + testy z zamrożonym zegarem.
- k2: migracja 021 (role D6, widoki `chat_*`, rozszerzenie `chat_log`) – tylko `aip-test`; `reviewer`.
- k3: narzędzia T1–T10 + `tests/chat_reference.sql` + testy na `aip-test`.
- k4: router (`OllamaProvider`, atrapa), szablony odpowiedzi, dopytanie, harness pytań (na atrapie).
- k5: ścieżka SQL + walidator + testy obejść; `reviewer`.
- k6: okno czatu + CSV + link z Grafany.
- k7: dostawca chmurowy, audyt `chat_log`, test „zero ruchu przy wyłączonej chmurze”.
- **k8 (po zakończeniu k7c):** wdrożenie na produkcję (migracja 021, Ollama, `chat`), pomiar RAM i CPU, porównanie modeli na Q01–Q20 + R,
  wybór, kryterium 17/20, `docs/stages/etap-6.md`, zrzuty, Word v6.
- T11 (prognoza) – w k3 razem z narzędziami. Pulpit „Czat AI” w Grafanie – w k6 (próba na `aip-test`), restart Grafany w k8.
- **6B (po pełnym zamknięciu 6A):** kb1–kb6 wg `20-etap6-rag-przewodnik.md`, własne kryterium, uzupełnienie Worda.

## 17. Odpowiedzi Grzegorza (3.12.2026) i punkty otwarte

| P | Odpowiedź | Ustalenie |
| --- | --- | --- |
| P1 | tak | pomiar po k7b, wieczór pn–pt 22:00–00:30, najpóźniej 11.12 |
| P2 | tak | czterech kandydatów, z qwen3.5:4b (D7) |
| P3 | tak; „pokombinować z douczaniem” | odpowiedź z szablonu; douczanie – nie w etapie 6, przygotowany zbiór w `chat_log` (D7) |
| P4 | teraz albo w etapie 7, jak wygodniej | teraz: T11 / D15, bez zmian w `analytics` |
| P5 | Claude (ma plan Max) albo Gemini (konto studenckie) | otwarte – O1 |
| P6 | w Grafanie, jeśli się da | osadzamy jako pulpit „Czat AI” + dostęp bezpośredni (D10); zgoda na ustawienie – O2 |
| P7 | 20 pytań to wstęp; czat ma umieć wszystko, co jest w Grafanie, dla dowolnego dnia | pokrycie pulpitów (D3), `days_ago` (D2), zestaw rozszerzony (D13) |
| P8 | cały wątek przez kilka wiadomości | do 6 wymian w kontekście (D4) |
| P9 | jak optymalniej | bez sufitu z góry: limit wg wzoru z D12; warunek – pod obciążeniem `MemAvailable` hosta ≥ 3 GiB |
| P10–P12 | ok | cel czasu p50 ≤ 20 s / p95 ≤ 45 s (do potwierdzenia pomiarem); model stale w pamięci, jeśli RAM pozwala; `chat_log` 1 rok z treścią wysłaną do chmury |

Punkty otwarte:

- **O1 Dostawca chmury** (potrzebny dopiero w k7; pomiar i reszta 6A go nie wymagają). Fakty sprawdzone 3.12.2026:
  - Claude: plan Max i API to osobne produkty – klucze API wydaje Claude Console, rozliczenie osobne; według pomocy Anthropic plany Max
    mają miesięczne kredyty na API (kwota – do sprawdzenia na koncie).
  - Gemini: darmowy limit przez Google AI Studio. Warunki Gemini API (wersja z 10.2025): w EOG zasady „usług płatnych” dotyczące danych
    obejmują także darmowy limit, ale aplikację udostępnianą użytkownikom w EOG wolno opierać tylko na usługach płatnych – w demie w porządku,
    w produkcie nie. Czy konto uczelniane ma dostęp do AI Studio – do sprawdzenia.
  - Interfejs `LLMProvider` sprawia, że zmiana dostawcy to jeden plik i klucz w `.env`. Decyzja Grzegorza przed k7.
- **O2** Zgoda na `GF_PANELS_DISABLE_SANITIZE_HTML=true` w Grafanie (D10) – albo sam link.
- **O3 – rozstrzygnięte 4.12:** 6B po 6A; dwa silniki RAG (własny + LangChain); pgvector; 4 role – dokument 20, sekcje 12–14.
- **O4 – rozstrzygnięte 4.12:** zasada chmury obejmie fragmenty dokumentów `public` (lista z SHA-256) – wpis w `CLAUDE.md` i 00 w kb1; dokument 20, sekcja 14.

## 18. 6B – skrót (szczegóły w `e6b-decyzje.md` przed kb1; teraz nic z tego nie robimy)

- Ścieżka dokumentów: narzędzie routera `docs_search`; klasyczny RAG (chunki, embeddingi przez Ollamę, pgvector, wyszukiwanie hybrydowe
  wektor + słowa kluczowe, `top_k` 4, próg podobieństwa, odnośniki do źródeł, walidacja odpowiedzi).
- **Dwa silniki za wspólnym interfejsem `RagEngine`:** własny (`rag/`) i LangChain 1.x (`rag_lc/`); wybór w `config/knowledge.yaml`;
  porównanie `kb-eval` na tych samych pytaniach. Zabezpieczenia (role, PII, walidacja, `chat_log`) wspólne.
- Baza wektorowa: pgvector (pomiar wstępny sprawdza, czy obraz TimescaleDB ma rozszerzenie); bez Pinecone na IPC.
- Klasy `public` / `internal` / `confidential`, 4 role, 3 konta demonstracyjne; filtr klas w zapytaniu do bazy.
- Zasada chmury (CLAUDE.md, zasada 5) zostanie rozszerzona o fragmenty dokumentów `public` (lista z SHA-256) – **wpis w kroku kb1,
  do tego czasu obowiązuje obecne brzmienie.**
- PDF-y producentów poza repo (laptop: `...\CODESYS\AI_Predykcja_wiedza\public\`, IPC: `~/aip-knowledge/public/`).
- Pomiar wstępny obejmuje już modele embeddingów i czas odpowiedzi z dokumentów (sekcja 15, M4 pkt 4).
