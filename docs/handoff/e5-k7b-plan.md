# E5-k7b – plan: zamknięcie etapu 5 bez wyniku na żywo

Data: 2026-12-03. Podstawa:
- decyzja Grzegorza 3.12: nie czekamy na Alarm krytyczny, etap 5 dzielimy na k7b (teraz) i k7c (ok. 14–16.12);
- `e5-k7a-report-review.md` (K7aR-U1);
- `e5-k7a-visual-review.md` (K7aV-U1).

**k7c (bez zmian treści, tylko nowa nazwa):** dawny zakres „k7b” z `e5-k7-plan.md`:
- Alarm krytyczny na żywo, zrzuty 12–13;
- liczby kryterium pkt 1 (K7-U5);
- wymiana łożyska D12 [b] z planem do review (K7aR-U2);
- uzupełnienie Worda.

**Etap 6** rusza równolegle u architekta. Moja praca nad nim zaczyna się dopiero po zamknięciu k7b.

**k7b nie zmienia:**
- kodu i configu `analytics`, `simulator`, `collector`;
- `config/devices.yaml`, `docker-compose.yml`, migracji;
- `docs/modbus-map.md`.

Na produkcję trafia tylko Grafana (pliki pulpitów) i dokumentacja, bez restartu kontenerów.

## Kroki (kolejność wiążąca)

| # | Co | Gdzie | Wynik sprawdzalny |
| --- | --- | --- | --- |
| 1 | Odczyt stanu produkcji: `git status`/`log -1` w `~/ai-predykcja`, `docker compose ps` | IPC, tylko odczyt | czysty katalog, commit `b625f68` lub późniejszy z `main`, 7 kontenerów healthy |
| 2 | **K7aR-U1:** analiza `~/aip-test-db-last.log` (restarty bazy testowej 1.12, 2.12, 3.12). Szukam: `out of memory`, `terminated by signal 9`, `shutdown request`, czas względem uruchomień testów. Dodatkowo `docker inspect` kontenera bazy testowej: `OOMKilled`, `RestartCount`, limit | IPC, tylko odczyt | jedno zdanie wniosku w raporcie: OOM w kontenerze testowym, limit `aip-test` albo sygnał z zewnątrz |
| 3 | **K7aV-U1 (a):** zapytanie tylko do odczytu (`SELECT`, przez `psql` w kontenerze bazy, nie przez Grafanę – K6c-U1) | IPC, produkcja | tabela w raporcie: kody ≠ 0 z `meter_error_code` z 90 dni; dla 166 – pierwsze i ostatnie wystąpienie, liczba epizodów i sekund w każdej dobie |
| 4 | **K7aV-U1 (b):** nazwa kodu 166 (16#A6) – **pytam Grzegorza** o odczyt `MB_ErrorCodes` w CODESYS (biblioteka IoDrvModbus). Do potwierdzenia w panelu „kod nieznany” | – | pytanie w raporcie; bez zgadywania (zasada 7) |
| 5 | **K7aV-U1 (c):** generator – kod spoza `docs/status-codes.md` w kolorze błędu | laptop → `~/ai-predykcja-dev` | patrz „Panel kodów błędów” niżej; test generatora |
| 6 | `docs/decisions.md` i zmiana nazwy „k7b” → „k7c” | laptop | patrz „Decyzje” niżej |
| 7 | `docs/stages/etap-5.md` – checklista bez punktów na żywo | IPC (odczyt) + laptop | patrz „Checklista” niżej |
| 8 | Testy na `aip-test` (jeden przebieg naraz), **dopiero po kroku 2**: `tests/grafana` z `AIP_SLOW_PANELS=1`, `tests/analytics` (pkt 6 checklisty), `tests/collector/test_status_doc.py` | `aip-test` | 0 failed |
| 9 | Agent reviewer (przy zawieszeniu – czas w raporcie, wg review k7a) | – | uwagi poprawione albo opisane |
| 10 | Commit, push; wdrożenie Grafany: `git pull --ff-only` w `~/ai-predykcja`, bez restartu (provisioning przeładowuje co 30 s) | IPC | `tests/grafana/prod_panels.py`: 0 błędów, 0 nowych ostrzeżeń; odczyt panelu przez API pokazuje mapowanie „kod nieznany”; `docs/ops/mem-anon.sh` kod 0 |
| 11 | Prośba o zrzut dla Grzegorza: „Stan i diagnostyka”, panel „Kod błędu komunikacji PLC–licznik”, zakres obejmujący epizod 166 (z kroku 3), Ctrl+F5. Proponowana nazwa: `22-diagnostyka-kod-bledu-nieznany.png` | – | zrzut do przeglądu architekta |
| 12 | Raport `e5-k7b-report.md` → stop | laptop | – |

## Panel kodów błędów (K7aV-U1 c)

**Przyczyna:**
- Panel nie ma własnych progów.
- Wartość bez mapowania dostaje kolor bazowy z domyślnych progów Grafany, czyli zielony.
- Dlatego 166 wygląda jak „Brak błędu”.

**Zmiana tylko w `grafana/generate.py`:**
- Mapowanie wartości (0, 161, 162, 163) bez zmian.
- **Za nim** mapowanie zakresu 1–65535 z tekstem „kod nieznany” i kolorem czerwonym. Grafana bierze pierwsze pasujące mapowanie, więc znane kody zachowują nazwy.
- Próg bazowy panelu czerwony, jako druga zapora.
- Opis panelu dostaje zdanie: „Kod spoza docs/status-codes.md – czerwony, »kod nieznany«; numer w podpowiedzi”.
- Czy tekst mapowania może pokazać numer (`${__value.raw}`), sprawdzę na `aip-test` w Grafanie 13. Jeśli nie, zostaje sam tekst „kod nieznany”, a numer podaje raport i tabela z kroku 3.

**Test generatora:**
- Każda opcja mapowania z kodem ≠ 0 ma kolor inny niż kolor „Brak błędu”.
- Istnieje mapowanie zakresu od 1, ustawione po mapowaniu wartości.
- Próg bazowy panelu nie jest zielony.

**Nazwa 166 po potwierdzeniu – nie w k7b:** wymaga wpisu w `docs/status-codes.md` i w `ERROR_CODE_NAMES` collectora (pilnuje tego `test_status_doc.py`), a to oznacza restart collectora. Termin do ustalenia (k7c albo osobny krok). `link_status` i `meter_status` mają ten sam wzór mapowania, ale bez zgłoszonej usterki – w raporcie tylko uwaga.

## Decyzje (`docs/decisions.md`)

Nowe wiersze w sekcji etapu 5:
- **Wyjątek od „jeden etap naraz”** (decyzja Grzegorza 3.12): etap 6 rusza, zanim zamkniemy etap 5. Moja praca nad etapem 6 zaczyna się po zamknięciu k7b.
- **Zasady do końca k7c:**
  - bez zmian modelu pompy w symulatorze i configu oceny pompy (`condition` w `config/devices.yaml`);
  - restart `analytics` i `simulator` tylko w k7c;
  - bez wdrożeń etapu 6 na produkcję 14–16.12 i w dniu wymiany łożyska.

Zmiana nazwy „k7b” → „k7c” (zakres na żywo) w plikach poza `docs/handoff`:
- `docs/decisions.md` (kryterium etapu 5, K7-U5);
- `docs/plan.md` (stan etapu 5: k7b – zamknięcie bez wyniku na żywo, k7c – na żywo ok. 14–16.12);
- `docs/stages/etap-5.md`;
- `docs/ops/jumo-ipc-setup.md` (procedura wymiany łożyska „E5-k7b” → „E5-k7c”).

Plany i raporty w `docs/handoff` zostają bez zmian, to zapis historii.

## Checklista (`docs/stages/etap-5.md`)

| Punkt | k7b | k7c |
| --- | --- | --- |
| 1 `docker compose ps`, 2 `mem-anon.sh`, 3 progi w configu, 7 zasada 8, 8 kolory diagnostyki, 9 jedno otwarte zdarzenie, 10 `app_reader` tylko `SELECT`, 13 obrazy `pre-e5k5` | wykonuję i wpisuję wynik z datą | ponownie 1, 2, 9 po wymianie łożyska |
| 6 testy analytics | wynik z kroku 8 | ponownie po wymianie |
| 4 kryterium pkt 1 (Alarm krytyczny, wyprzedzenie), 5 zrzuty 12–13, 11 nowy model po oknie nauki, 12 `sim-fill-gaps.sh` na produkcji, 14 D12 [b] | oznaczone „k7c” | wykonanie |

Dodatkowo w `etap-5.md`:
- nagłówek „Stan” – wersja k7b, ostateczna w k7c;
- w wynikach kroków wiersze k7b i k7c;
- zrzut 22 w liście zrzutów;
- K7aV-U1 w „Otwartych kwestiach” (nazwa 166).

## Pliki

| Plik | Zmiana |
| --- | --- |
| `grafana/generate.py`, `grafana/dashboards/diagnostyka.json` (wygenerowany) | mapowanie „kod nieznany”, próg bazowy, opis panelu |
| `tests/grafana/test_grafana_generator.py` | test: żaden kod ≠ 0 nie ma koloru „Brak błędu” |
| `docs/decisions.md`, `docs/plan.md`, `docs/stages/etap-5.md`, `docs/ops/jumo-ipc-setup.md` | decyzje, zmiana nazwy, checklista |
| `docs/grafana.md`, `docs/status-codes.md` | zdanie o kodzie spoza tablicy (czerwony, „kod nieznany”), 166 – nazwa do potwierdzenia |
| `docs/handoff/e5-k7b-report.md` | raport |

## Kryteria zatrzymania

- **Krok 1:** katalog produkcji nieczysty albo `git pull --ff-only` niemożliwy → stop, bez wdrożenia.
- **Krok 2:** OOM bazy testowej albo przyczyna, której nie umiem wskazać → bez pełnych testów; opis w raporcie i pytanie (limit `aip-test` to budżet pamięci, zasada 2).
- **Krok 3:**
  - Kod 166 pokrywa się z przerwami w danych licznika → tylko opis w raporcie; diagnoza RS485 to etap 7, nic nie zmieniam.
  - Zapytanie trwa dłużej niż 60 s → przerywam i zawężam do 30 dni.
- **Krok 5:** jeśli zmiana wymagałaby collectora, mapy Modbus albo nowej metryki → stop i zgłoszenie (kontrakt z PLC).
- **Kroki 8–9:** test nie przechodzi → poprawka przed wdrożeniem, nigdy wdrożenie z błędem.
- **Krok 10:**
  - `prod_panels.py` z błędem albo nowym ostrzeżeniem → droga powrotu;
  - `mem-anon.sh` z kodem ≠ 0 → stop i raport (Grafana bez restartu, więc zmiana pamięci nie wynika z k7b).

## Droga powrotu

- **Grafana:** `git revert` commitu z generatorem na laptopie, push, `git pull --ff-only` na IPC. Provisioning wraca do poprzednich pulpitów w ciągu 30 s. Bez restartu i bez zmian w bazie.
- **Dokumentacja:** nie działa w czasie pracy systemu, poprawka zwykłym commitem.

Krok 3 jest tylko do odczytu, a pozostałe kroki nie dotykają produkcji poza plikami pulpitów, więc nie ma czego cofać w bazie ani w kontenerach.

## Czas

- Od „ok”: ok. 2–3 h.
- Testy na `aip-test` z `AIP_SLOW_PANELS=1` trwają ok. 40 min.
- Okno poza pracą pompy nie jest potrzebne: bez restartu nie ma luki w danych.
