# E5-k4 – raport: ocena stanu w usłudze analytics

Data: 2026-12-01. Plan `e5-k0-plan.md` (k4), review `e5-k3-report-review.md` („ok” Grzegorza; luka > 31 min = nowy start – tak; „od 5 / od 30 min” – tak).

**Bez wdrożenia na produkcję.** Produkcja zostaje na `d9b7971`, bez `git pull`. Obraz `analytics` zbudowany tylko testowo (`aip-analytics:k4test`); produkcyjny `aip-analytics:local` nietknięty.

## 1. Co powstało

| Plik | Co robi |
| --- | --- |
| `condition_service.py` (nowy) | `ConditionRunner` – jedna ścieżka dla pętli i przebiegu wstecznego; `replay()`; `loop_pass()` |
| `condition_store.py` (nowy) | SQL: odczyt `pump_1m_calc`, `link_status`, `energy_daily`, `energy_state_1m`; zapis wyników, trendu, zdarzeń i stanu; blokada; warunki przebiegu wstecznego |
| `main.py` | ocena stanu co 5 min w tej samej pętli, na osobnym połączeniu (błąd oceny nie zatrzymuje kosztów energii i odwrotnie); CLI `condition-replay --from … [--overwrite-live]` (kody wyjścia: 0 – wykonany, 1 – błąd bazy lub przerwanie, 2 – config, 3 – odmowa) |
| `019_condition.sql` | nowa tabela **`condition_state`** (stan śledzenia; sekcja 2) |
| `docker-compose.yml` | `aip-analytics` **128 → 256 MiB** (D9); test budżetu: suma 2 816 MiB |
| `config.py` | pole `plc` (id PLC i metryka stanu łącza z `devices.yaml`) – bez danych urządzeń w kodzie |

**Jak liczy `ConditionRunner`:**
- **Minuty pompy** idą porcjami po dobie lokalnej (K0-U5). Każda porcja jest czytana z zapasem 105 min wstecz (2 × rozgrzewanie + okno mediany + 15 min), więc mediana i start pracy wychodzą jak przy przebiegu ciągłym (kontrakt W4).
  - W jednej transakcji porcji: progi drgań i temperatury, wyniki IF, Informacja z IF, trend (gdy doba się zamknęła), zdarzenia i stan.
  - Ocena kończy się na **ostatniej minucie obecnej w `pump_1m`**. Dane spóźnione (np. zaległa kolejka brokera po awarii bazy) czekają na ocenę, nie przepadają.
- **Trend** jest liczony raz na dobę, po zamknięciu doby lokalnej. Mediany poprzednich dób pochodzą z `trend_daily`, dzięki czemu przebieg nie czyta 14 dób minut.
- **IF:** nauka raz na proces (ok. 3 s z importem). Przy braku danych do nauki powstaje jedno zdarzenie `data/model_unavailable`; zamyka się po udanej nauce. Próba nauki powtarza się raz na dobę.
- **Diagnostyka danych (D10):**
  - stan łącza z PLC – od pierwszej próbki `link_status` (23.11). Przebieg od 5.09 nie zrobi więc „braku danych” za okres, kiedy collector jeszcze tego nie publikował;
  - błędy licznika z `energy_daily` – mianownik to **pełna doba**, `day_seconds` (K3R-U1, test na bazie);
  - bieg jałowy z `energy_state_1m` – tylko minuty już policzone przez energię, z opóźnieniem 10 min na ustalenie flagi.
- **Pochodzenie (`source`):** minuty starsze niż godzina to `replay`, nowsze `live`; porcja jest cięta na tej granicy. Pierwszy start bez stanu nadrabia historię sam (jak energia). **W k5 wdrożenie od razu odtworzy historię od 5.09** z `source = replay`, bez osobnego polecenia.
- **K2R-U3:** usługa nie odświeża `pump_1m`. Czyta widok agregatu z `materialized_only = false`, więc nie ściga się z zadaniami TimescaleDB.

## 2. Stan śledzenia – tabela `condition_state` (dopisana do 019)

- **Po co:** kontrakt W4/W5 z k3 wymaga zapamiętania „do której minuty / doby przeliczono” i „ciągu w toku” (np. 40 z 60 minut poza progiem IF) także wtedy, gdy żadne zdarzenie nie jest otwarte. Bez tego zapas minut po restarcie mógłby ponownie otworzyć zamknięte zdarzenie.
- **Klucz:** urządzenie × śledzenie, czyli rodzaj zdarzenia albo `pump_minutes`.
- **Gdzie trafiła:** do 019, bo 019 nie jest na produkcji.
- **CLAUDE.md:** to tabela techniczna, jak `data_windows`, więc **nie dopisuję jej** do listy tabel. Opis jest w `docs/data-model.md`. **Do potwierdzenia.**

## 3. Przebieg wsteczny (K2R-U1)

**Działanie `condition-replay --from`:** trzyma blokadę doradczą przez cały przebieg (pętla w tym czasie pomija ocenę stanu). Najpierw sprawdza zakres i w jednej transakcji:
- usuwa wyniki, trend i zdarzenia zakresu;
- ustawia znaczniki wszystkich śledzeń na chwilę przed `--from`.

Potem liczy do teraz z `source = replay`.

**Warunki odmowy:**
- **wiersze `live` w zakresie** – odmowa bez `--overwrite-live`; z flagą liczba nadpisanych wierszy trafia do logu;
- **zdarzenie potwierdzone** (`acknowledged_at`) – zawsze odmowa;
- **zdarzenie trwające w chwili `--from`** – zawsze odmowa; historia sprzed zakresu zostaje nietknięta.
- **Zdarzenia dobowe** (trend, błędy licznika) należą do zakresu według doby, z której je policzono (`details.opened_day`), a nie według chwili otwarcia o 00:00 następnej doby (W2 reviewera).
- `model_unavailable` to stan procesu – poza przebiegiem.

**Przejęcie przez pętlę:** zdarzenie otwarte przez przebieg wsteczny pętla aktualizuje i zamyka w tym samym wierszu, a `source` zostaje `replay` (test).

**Przerwany przebieg** (Ctrl-C, błąd) zostawia znaczniki na `--from`, więc pętla dokończy od tego miejsca, a nie od początku historii (B1 reviewera, test).

## 4. Testy

**Nowe – `tests/analytics/test_condition_db.py`** (15 testów, `aip-test`, konto `app_analytics`, prawdziwy `pump_1m_calc`, 3 min):

| Test | Co sprawdza |
| --- | --- |
| **replay po dobie = przebieg ciągły** (K3R) | Jeden przebieg nadrabiający 10 dób i przebiegi co 97 min (przecinają pracę, doby, okno mediany i ciągi IF) dają identyczny zapis: wyniki IF, trend, zdarzenia z `details`, `updated_at`, komunikaty i `condition_state`. Scenariusz otwiera zdarzenia drgań, trendu i IF |
| restart z późniejszym „teraz” | wynik jak jeden przebieg; ponowny start bez nowych minut nic nie zmienia; jeden wiersz `anomaly_models` |
| przebieg wsteczny (K2R-U1) | odmowa przy `live` bez flagi (nic nie usunięto); z flagą – wszystko `replay`; przejęcie przez pętlę; zawsze odmowa przy potwierdzonym i przy zdarzeniu trwającym w chwili `--from`; zdarzenia dobowe na granicy doby |
| przerwany przebieg wsteczny (B1) | pętla nie liczy historii od nowa, zamknięte zdarzenie sprzed `--from` zostaje jedno |
| blokada | pętla pomija ocenę, gdy blokadę trzyma inne połączenie |
| brak okna nauki (K0-U4) | jedno zdarzenie `data/model_unavailable` przy dwóch startach; progi działają; brak wyników IF |
| luka 20 min w pracy (kryterium 3) | brak wyników IF dla tych minut, brak zdarzenia maszyny |
| PLC (D10, K1R-U3) | 6 min bez wierszy → `data/plc_offline` z `cause = no_rows`; nic sprzed pierwszej próbki |
| licznik (plan k0, test 2) | epizody błędu RS485 6,1 % doby → `data/meter_errors`; doba w normie zamyka; 60 s o 00:05 nie otwiera (K3R-U1) |
| bieg jałowy (D10) | 40 min w pracy → Informacja `data/idle_waste` od pierwszej minuty ciągu, zamknięta po powrocie do pracy |
| CLI | kody wyjścia 0 / 3 / 2 |

**Zmienione testy:** `test_condition_schema` (`condition_state`: uprawnienia, CHECK) i `test_compose_limits` (256 MiB, suma 2 816).

**Pełny zestaw testów (K3R-U2):** po wszystkich poprawkach reviewera, `aip-test`, `AIP_SLOW_PANELS=1`: **1157 passed, 6 skipped, 0 failed** (47 min 16 s; pominięte – te same 6 pomiarów wydajności co w k2: `tests/run-perf.sh`).

## 5. Pamięć i czas (D9, zasada 2)

**Pomiar:** obraz `aip-analytics:k4test`, kontener z limitem **256 MiB**, bez sieci, cała ścieżka obliczeń na prawdziwych minutach pompy (CSV z pomiarów wstępnych, 4.09–1.12). Dwa przebiegi:

| Etap | cgroup `memory.peak` | Czas |
| --- | --- | --- |
| import (psycopg, PyYAML, numpy, scikit-learn, moduły) | 36 MiB | 1,4 s |
| wczytanie 126 tys. minut do pamięci | 94 MiB | – |
| nauka IF (20 500 minut) | 151 MiB | 3,1 s |
| ocena 88 dób porcjami + trend dzień po dniu | **152 MiB (59 % limitu)** | 3,8 s |

**Interpretacja:**
- Pomiar zawyża wynik: trzyma całą historię w pamięci (ok. 60 MiB), a usługa czyta porcje po dobie (ok. 1 500 minut z zapasem).
- Szczyt usługi szacuję na ok. 100–120 MiB, osobno dla pętli i przebiegu wstecznego (K0-U5).
- Pomiar `memory.peak` na produkcji – w raporcie k5, osobno dla nadrabiania historii i pętli.

**Obraz:** 136 → **413 MB** (numpy, scipy, scikit-learn z zależnościami) – więcej, niż szacowałem w planie (+140 MB). Dysk: bez znaczenia (NVMe 1 TB). Do instalacji offline (etap 7) lista pakietów jest w `docs/ops`.

## 6. Reviewer

**Werdykt: nie do akceptacji przed poprawką B1; po poprawkach – wszystkie uwagi B i W rozstrzygnięte.**

| Uwaga | Rozstrzygnięcie |
| --- | --- |
| **B1** przerwany przebieg wsteczny kasował cały stan → pętla liczyła historię od nowa i dublowała zamknięte zdarzenia | poprawione: stan nie jest kasowany; znaczniki wszystkich śledzeń ustawione na chwilę przed `--from` w tej samej transakcji co usunięcie zakresu; test |
| **W1** blokada sesji znikała z zamknięciem połączenia (kod zamyka je po błędzie) | poprawione: blokada na osobnym połączeniu, sprawdzana przed każdą porcją; utrata = przerwanie przebiegu (`Stopped`), nie praca bez blokady |
| **W2** `--from` o północy gubił zdarzenia trendu i licznika z poprzedniej doby | poprawione: zdarzenia dobowe należą do zakresu według `details.opened_day`; zdarzenie z doby przed zakresem trwające w chwili `--from` → odmowa; test |
| **W3** dane spóźnione > 2 min pomijane na stałe | poprawione dla pompy (ocena do ostatniej minuty w bazie) i biegu jałowego (tylko minuty policzone przez energię). **Znane ograniczenie:** „brak danych z PLC” liczony w czasie rzeczywistym zostaje jako zdarzenie także wtedy, gdy zaległe dane przyjdą później (w bazie danych w tym czasie nie było) – opisane w `docs/ops` |
| **W4** testy nieszczelne | poprawione: patrz sekcja 4 (szczelne porównanie, IF i trend w scenariuszu, restart z późniejszym „teraz”, licznik i bieg jałowy na bazie, CLI) |
| D1 brak modelu na cały proces | ponowna nauka raz na dobę |
| D2 `model_unavailable` blokowało `--from` | poza warunkiem i poza kasowaniem |
| D3 trwały błąd oceny stanu nie wpływa na health | **przyjęte bez zmian:** błąd widać w logu (`ocena stanu nieudana`); health zostaje „pętla żyje”, a energia liczy dalej. Do rozważenia w etapie 6/7 (alarmy techniczne) |
| D4 zapytania `first_*` co 5 min | tylko bez stanu (PLC – raz na proces) |
| D5 `details.last` – UPDATE co przebieg | tylko gdy zdarzenie i tak się zmieniło |
| D6 minuty niepełne w rozgrzewaniu liczone jako oczekiwane | pomijalne (lekko zaniża pokrycie, ostrożnie) |
| D7 > 45 min niepełnych minut w zapasie | przypadek brzegowy: mediana porcji może się różnić od przebiegu ciągłego |
| D8 `last` jako TEXT | zostaje (minuta albo doba w jednej kolumnie); format pilnuje kod |
| D9 dodatkowe 256 MiB na czas `condition-replay` | dopisane w `docs/ops` |
| D10 brak `--to`, trend tylko po zamknięciu doby | **odstępstwo od planu k0:** przebieg wsteczny liczy zawsze do teraz – w zakresie „od–do” trzeba by odtworzyć stan na końcu zakresu i scalić z pętlą; trend „po starcie” tylko dla dób zakończonych (review k3, D4) |
| D11 `model_unavailable` z `source = replay` | zawsze `live` (otwierane „teraz”) |
| D12 okno odświeżania agregatu | rozwiązane razem z W3 |

## 7. Ważna obserwacja: Isolation Forest nie ekstrapoluje

- **Co zaszło:** w pierwszej wersji testu równoważności skok **samych drgań** z 1,1 na 2,2 mm/s przy stałych pozostałych cechach **nie** otworzył Informacji z IF. Wynik IF był taki jak dla minut z brzegu danych nauki (w dobie skoku 1 % minut poza progiem).
- **Przyczyna:** las izolacyjny dzieli tylko zakres danych nauki. Punkt daleko poza zakresem jednej cechy ląduje w tym samym liściu co skrajne punkty nauki.
- **Kiedy wynik spada:** gdy z normy wychodzi kilka cech naraz – drgania z temperaturą i prądem, jak w teście k3 i w nowym teście k4 – albo gdy zmienia się ich wzajemny układ.
- **Dla dema:** na prawdziwych danych pompy (k3) odsetek minut poza progiem rośnie z zużyciem (53,5 → 88,8 %), bo symulator zmienia drgania, temperaturę i prąd razem.
- **Wniosek** (zgodny z K3R-U3 i D5): IF to „odchylenie od stanu zdrowego” w układzie cech. Przekroczenie progu jednej wielkości wykrywają progi i trend, nie IF. Zapiszę to w dokumentacji etapu (k7).

## 8. Do k5

- Wdrożenie poza pracą pompy (pn–pt po 22:00, sob. po 14:00 albo niedziela):
  1. `git pull`;
  2. migracja 019;
  3. build i restart `analytics` (256 MiB) oraz `simulator`;
  4. `--fill-gaps` i okno w `data_windows`.
- Pierwszy start sam nadrobi historię od 5.09 (`source = replay`).
- Raport kryterium (pkt 1):
  - daty Ostrzeżenia, Alarmu z trendu i prognozy;
  - `memory.peak` osobno dla nadrabiania i dla pętli;
  - zdarzenia otwarte „dziś”.

Czekam na review i „ok”. Pytanie: `condition_state` poza listą tabel w CLAUDE.md (jak `data_windows`) – zgoda?
