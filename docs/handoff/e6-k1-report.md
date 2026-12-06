# E6 k1 – raport: konfiguracja, katalog, okresy, aliasy (bez bazy, bez modelu)

Data: niedziela 6.12.2026. Podstawa: `e6-k0-plan.md` (rozdz. 3 k1, rozdz. 4 luki, rozdz. 8 decyzje, U1), `e6-decyzje.md` (D1–D4),
`e6-k0-review.md`. Zgoda Grzegorza 6.12 na k1 przed nocą pomiaru, z wartościami [po pomiarze] jako miejscami do uzupełnienia.
Bez zmian w `tests/bench/` i `docker-compose.bench*.yml`. Produkcja i baza bez zmian (A1). Model nieużywany.

**Wynik:** testy **221 / 221** na `aip-test` (`tests/chat`, `tests/test_bench_files.py`, `tests/config`); pełny zestaw repo 1353 passed,
2 failed (`tests/db/test_data_windows.py`, stara rozbieżność po migracji 020 z 2.12, niezwiązana z k1 – rozdz. 6). Agent `reviewer`: 1 błąd, 3 ważne i 8 drobnych uwag – wszystkie poprawione albo opisane niżej (rozdz. 5).

## 1. Pliki

| Plik | Zawartość |
| --- | --- |
| `config/chat.yaml` | ustawienia czatu: `llm` (Ollama, lista dozwolona modeli), `thread`, `response_time_target`, `limits`, `quality`, `cloud` (Gemini, wyłączona), `aliases`, `examples` (few-shot) |
| `services/chat/src/chat/catalog.py` | katalog T1–T11 + `sql` / `clarify` / `out_of_scope`, wielkości T8, JSON Schema dla Ollamy (luźny i ścisły), opis do promptu, walidacja wywołań, `missing` |
| `services/chat/src/chat/periods.py` | `resolve` (14 rodzajów okresów z D2), `previous` (`compare: previous`), `check_length` (limity) |
| `services/chat/src/chat/aliases.py` | aliasy z odmianą, normalizacja, wykrywanie konfliktów, `find` / `devices` / `mentions_all` |
| `services/chat/src/chat/config.py` | wczytanie i walidacja `chat.yaml` z `devices.yaml` i `site.yaml`; `pending`, `--strict`; CLI `python -m chat.config --check` |
| `services/chat/src/chat/errors.py` | `ConfigError`, `PeriodError`, `PeriodTooLong`, `CallError` (komunikaty po polsku) |
| `services/chat/{Dockerfile,requirements.txt}` | obraz jak pozostałe usługi (ten sam digest Pythona), użytkownik `chat` (uid 10006); w k1 obraz tylko sprawdza config; FastAPI itd. w k3–k6. Obrazu nie budowałem, usługi nie ma w żadnym Compose |
| `tests/chat/test_chat_{config,catalog,periods,aliases}.py`, `conftest.py` | testy k1 (bez bazy i modelu) |

Odstępstwo od nazw z planu: testy mają przedrostek `test_chat_` – `tests/analytics/test_config.py` już istnieje, a katalogi testów
nie mają `__init__.py`, więc dwa pliki `test_config.py` kolidowałyby w jednym przebiegu pytest.

## 2. Katalog (D3 + luki + U1)

- **Luki** (przyjęte 5.12) – w katalogu:
  - **L1:** czas wystąpienia min/maks – to wynik T8 (k3), parametr niepotrzebny;
  - **L2:** T8 `group_by: none/hour/day`, T10 raport `measurement_hourly` z wielkością;
  - **L3:** T1 `group_by: hour`;
  - **L4:** ścieżka SQL; parametru `weekday_hour` nie dodałem – to rezerwa na wypadek wyniku k5;
  - **L5:** T8 `compare`;
  - **L6:** wielkość `reactive_energy`, tylko `agg: sum`;
  - **L7:** `agg: outside_band` tylko dla napięcia i częstotliwości, wielkość `reactive_ratio`; histogram tylko jako link;
  - **L8:** treść wyniku T9 (k3), limit 31 dni surowych danych w `limits.raw_measurements_days` (U2);
  - **L9:** bez T12 (test pilnuje); widok `chat_tariffs` – k2;
  - **L10:** T5 dla pompy tylko `run` / `off`, a `idle` dla pompy to błąd wywołania.
- **U1:**
  - każdy parametr nie-wymagany ma wartość domyślną (świadome `None` tylko dla 4 filtrów, lista w teście);
  - `validate` uzupełnia pominięte parametry i zamienia `null` od modelu na wartość domyślną;
  - opis do promptu jest krótki i pokazuje wartości domyślne, kończy go zdanie „pomiń argumenty równe domyślnym”;
  - 8 przykładów few-shot w `chat.yaml`, z czego 6 dla T8 (L1, L2, L5, L6, L7 i „teraz”). Każdy przykład przechodzi walidację, a test pilnuje, żeby przykłady nie podawały wartości domyślnych.
- **Rozmiar opisu katalogu:** 3 079 znaków (ok. 400 słów). Dla porównania JSON narzędzi z migawki pomiaru ma 3 487 znaków. Format jest inny, więc nie wynika z tego wprost liczba tokenów. Tokeny prefiksu zmierzy dopiero k4 / k8 (N5).
- **Brak urządzenia albo okresu to nie błąd:** `validate` przepuszcza `None`, a `missing` zwraca listę braków do dopytania (D4). Przykład: Q20 → `["device"]`. Przy `events` bez okresu kod ustawia `open_only = true` (D3: „okres albo open_only”).
- **Walidacja z listą urządzeń:**
  - urządzenie musi istnieć;
  - T7 przyjmuje tylko pompę;
  - urządzenie musi mierzyć daną wielkość, np. symulator nie ma częstotliwości ani THD, a pompa napięcia.
- **Wielkości urządzeń** pochodzą z konfiguracji, nie z kodu:
  - Finder – z profilu rejestrów w `devices.yaml`;
  - liczniki symulatora – stały zestaw, który test porównuje z `simulator.samples.METER_METRICS`;
  - pompa – zestaw porównywany z `PUMP_METRICS`;
  - pochodne L6 i L7 – tam, gdzie jest moc bierna.
- **Schemat odpowiedzi dla Ollamy (`format`):** domyślnie **luźny**, taki jak w pomiarze (nazwa narzędzia z listy i dowolny obiekt `args`), a argumenty sprawdza kod. Wariant **ścisły** (`anyOf`, osobny schemat argumentów każdego narzędzia) jest gotowy pod `llm.strict_schema`. Reviewer sprawdził go jako poprawny JSON Schema; zgodności z gramatyką Ollamy nikt jeszcze nie sprawdził – to k4 / k8 na modelu.
- Nazwy narzędzi, ich identyfikatory i rodzaje okresów są zgodne z `tests/bench/tools_catalog.json` (test).

## 3. Okresy (D2)

- Zakres `[od, do)` liczony jest w strefie z `site.yaml`. Długości i porównania idą w UTC, bo Python odejmuje daty z tą samą strefą zegarowo i doba 25 h wychodziłaby jako 24 h – test łapie ten błąd.
- **Rozstrzygnięcia do review:**
  - okresy bieżące (`today`, `this_week`, `this_month`, bieżący `month` i `day`) kończą się na „teraz”;
  - `last_weekend` to ostatni **zakończony** weekend. W sobotę i niedzielę oznacza to poprzedni weekend, a nie trwający;
  - `range`: data bez godziny w `to` obejmuje cały ten dzień („od 1 do 5 grudnia” = do 6.12 00:00), a koniec zakresu jest przycinany do teraz;
  - nieistniejąca godzina lokalna (np. 29.03 02:30) jest normalizowana do 03:30 czasu letniego;
  - `compare: previous`:
    - dla okresów bieżących – poprzedni dzień, tydzień albo miesiąc do tej samej godziny zegara; koniec miesiąca jest przycinany (31.12 → 30.11);
    - dla okresów kroczących i `range` – tyle samo czasu tuż wcześniej;
    - dla „teraz” – błąd;
  - limity: `check_length` ma tolerancję 1 h, żeby październik z dobą 25 h mieścił się w limicie 31 dni;
  - zabezpieczenia: `n` w zakresie 1–3660, daty od 2000-01-01. Absurdalne wartości dają `PeriodError` z polskim komunikatem, a nie przepełnienie.
- **Testy z zamrożonym zegarem:**
  - doby 23 h (29.03.2026) i 25 h (25.10.2026);
  - tydzień od poniedziałku, także w poniedziałek o 00:00;
  - miesiące i październik 31 × 24 + 1 h;
  - „ostatnie N dni” kroczące przez zmianę czasu (72 h bezwzględnie);
  - `days_ago`;
  - `last_weekend` dla pięciu dni tygodnia;
  - `compare` dla wszystkich rodzajów okresów, także `today` dzień po zmianie czasu;
  - błędne okresy.
- W planie k1 było „15 rodzajów z D2”. D2 i kod mają **14** – w planie była pomyłka w liczbie, a lista rodzajów jest ta sama.

## 4. Aliasy (D2)

- **Składnia aliasów:** słowo zakończone `*` oznacza początek słowa, np. „pomp*” pasuje do „pompa”, „pompy”, „pompie”, „pompę”. Normalizacja usuwa polskie znaki (zadziała „chlodnia”) i traktuje myślnik jak spację („P-101” = „p 101”). Początek słowa musi mieć co najmniej 4 znaki.
- **Testy:**
  - każde id istnieje w `devices.yaml`, a każde urządzenie ma alias;
  - tekst każdego aliasu przepuszczony przez `find` wskazuje tylko swój cel – to sprawdzenie niezależne od funkcji `conflicts`;
  - odmiana: „pasteryzatora”, „pompie”, „P-101”, „p101”, „chłodni”, „pakowaczce”, „agregatu chłodniczego”, „7M.24”, „prawdziwego licznika”;
  - aliasy całości: „wszystkich maszyn”, „całego zakładu”, „wszystkich licznikach”; samo „Która maszyna…” nie jest całością.
- **Konflikty (po uwadze reviewera W3):** wzorce o różnej liczbie słów też są porównywane. Para „pomp*” i „pompa p 102” jest odrzucana, bo inaczej „stan pompy P-102” wskazałby po cichu złe urządzenie. Gdy trafienie jednego celu leży wewnątrz dłuższego trafienia innego celu, odpada („wszystkie pompy” → całość, nie pompa). Częściowe nakładanie zostaje, np. „wszystkie liczniki prawdziwe” → całość i Finder, i wtedy dopytuje kod.
- **Decyzja do review:** samo słowo „licznik” **nie jest aliasem**. Każde urządzenie energii to licznik (Finder i 4 symulowane), więc „Ile zużył licznik?” ma trafić do dopytania, a nie do zgadywania. Finder ma aliasy „Finder”, „7M.24”, „licznik prawdziwy/rzeczywisty”.

## 5. Uwagi reviewera i co z nimi zrobiłem

| Id | Uwaga | Stan |
| --- | --- | --- |
| B1 | `null` od modelu nie dostawał wartości domyślnej (enum, int, `device` z domyślnym `all`) | poprawione: `null` = wartość domyślna; test |
| W1 | lista albo obiekt jako nazwa narzędzia / wielkość → `TypeError` zamiast `CallError` | poprawione (typ sprawdzany przed porównaniem); testy |
| W2 | brak górnej granicy `n` i dolnej granicy dat → przepełnienie, przesunięcie LMT | poprawione: `n` 1–3660 (katalog, schemat, `resolve`), daty ≥ 2000-01-01; testy |
| W3 | konflikty aliasów o różnej liczbie słów nie były wykrywane; test konfliktów tautologiczny | poprawione (rozdz. 4); test zastąpiony sprawdzeniem przez `find` |
| C1 | nieistniejąca godzina w `range` bez normalizacji | poprawione; test |
| C2 | `days_ago n=0`; zakresy zerowe o 00:00 | `n ≥ 1` także w `resolve`. Zakres zerowy (np. `today` o 00:00) jest poprawny – szablony k4 muszą go obsłużyć („brak danych od północy”) |
| C3 | „15 rodzajów” w planie | rozdz. 3 – pomyłka w planie, jest 14 |
| C4 | luki w testach (`previous` dla `day` / bieżącego `month` / zmiany czasu, wielkości pompy) | dopisane |
| C5 | słabe testy (domyślne enum/int, `glob`, nadpisany `PYTHONPATH`) | poprawione (jawna lista `None`, `rglob`, `PYTHONPATH` dopisany) |
| C6 | skrót modelu 12 znaków; adres Ollamy w chmurze; zgadywanie źródła urządzenia | wymagany pełny sha256 (64 znaki); `ollama.com` w adresie odrzucany; brak `source` albo `real` bez profilu → błąd configu |
| C7 | T5 `idle` dla pompy | odrzucane (L10); test |
| C8 | `args: []` przyjmowane jako brak argumentów | odrzucane; test |

Reviewer, żeby uruchomić testy lokalnie, doinstalował PyYAML, tzdata i psycopg do katalogu tymczasowego sesji na laptopie
(nie w repo). Pliki projektu nie są zależne od tej instalacji.

## 6. Testy

- `tests/chat` + `tests/test_bench_files.py` + `tests/config` na `aip-test`: **221 passed** (log bazy testowej
  `aip-test-db-20261206-091452.log`).
- Pełny zestaw repo (bez `perf`): **1353 passed, 2 failed, 29 skipped** (36:56, log bazy `aip-test-db-20261206-091602.log`). Obie porażki w `tests/db/test_data_windows.py` (`test_seed_windows_are_present_and_consistent`, `test_reader_reads_and_writer_and_reader_cannot_change`): w bazie 24 okna danych, test oczekuje 22. Przyczyna istniała przed k1: migracja `020_data_windows_e5_k5.sql` (commit fed963b, 2.12, wdrożenie E5-k5) dodała 2 okna (`deploy`, `sim_backfill`), a lista i liczba w teście zostały na stanie po migracji 017. k1 nie zmienia bazy, migracji ani `tests/db/` (migracje i test na IPC sprawdzone md5 – identyczne z repo). Poprawka to sama zmiana testu (dopisać 2 rodzaje okien i 24 zamiast 22) – poza zakresem k1, proponuję ją jako osobny mały commit po Twoim „ok”

## 7. Do uzupełnienia po pomiarze (miejsca w `config/chat.yaml`)

`python -m chat.config --check` wypisuje je jako „do uzupełnienia po pomiarze”, a `--strict` (start na produkcji, k8) odmawia startu,
dopóki są puste. Test pilnuje, że lista jest dokładnie taka:
`llm.models` (nazwa + pełny digest manifestu z B0), `llm.default_model`, `llm.num_ctx`, `llm.num_thread`, `llm.keep_alive`,
`thread.max_exchanges`, `response_time_target.p50_s`, `response_time_target.p95_s`. `cloud.model` (Gemini) – przed k7.
Z uwag N4 / N5 do raportu z nocy wyniknie też, czy k4 potrzebuje rozgrzewania modelu i wspólnego prefiksu promptów – to k4, nie config.

## 8. Do decyzji w review

1. `last_weekend` w sobotę i niedzielę = poprzedni (zakończony) weekend.
2. `range`: data bez godziny w `to` obejmuje cały dzień.
3. Samo „licznik” bez aliasu (dopytanie).
4. Domyślny schemat odpowiedzi luźny (jak w pomiarze); ścisły jako opcja do porównania w k8.

Na IPC: tylko testy na `aip-test` (rano, przed 10:00); Ollama i `aip-bench` nietknięte. O 21:45 start nocy wg rozdz. 8 raportu B0.
