# E5-k7b – raport: zamknięcie etapu 5 bez wyniku na żywo

Data: 2026-12-03. Wykonanie wg `e5-k7b-plan.md` (`a3511ae`) i `e5-k7b-review.md` (K7b-U1…U6), po „ok” Grzegorza.

**Commity (wszystkie na `main`):**
- `87c51a2` – review i zrzut 22;
- `36cc202` – Grafana;
- `8a38304` – dokumentacja;
- commit raportu.

**Produkcja:** tylko pliki pulpitów (`git pull --ff-only` z `b625f68` do `8a38304`, 16:31). Bez restartu kontenerów i bez zmian w bazie. `analytics`, `simulator`, `collector`, `config/devices.yaml` i migracje bez zmian.

## 1. K7aR-U1 – restarty bazy testowej

**Wniosek (jedno zdanie):** restarty bazy testowej 1.12, 2.12 i 3.12 to **segfault rozszerzenia TimescaleDB 2.32.1 w procesie PostgreSQL**, a nie brak pamięci (OOM), limit `aip-test` ani sygnał z zewnątrz.

**Dowody:**

| Skąd | Co |
| --- | --- |
| `journalctl -k` (grupa `adm`, bez sudo) | trzy wpisy `postgres[…]: segfault`:<br>1.12 09:33:09 – `timescaledb-2.32.1.so`;<br>2.12 13:55:30 i 2.12 23:44:51 – `timescaledb-tsl-2.32.1.so`, ten sam adres w module (`…985`, `segfault at 0`).<br>Ani jednego `oom` / `Killed process` od 1.12. |
| `~/aip-e5k6-t4.log` (2.12 12:55:30 UTC) i `~/aip-e5k6-k7a-an.log` (2.12 22:44:52 UTC) | w obu przypadkach serwer padł **w trakcie `db/migrate.py`, zaraz po 018, na migracji `019_condition.sql`**, na świeżej bazie testowej (fikstura `migrated_db`). Potem „not yet accepting connections”, czyli odtwarzanie po awarii. Godziny zgadzają się co do sekundy z dziennikiem jądra (CET = UTC+1). |
| `~/aip-test-db-last.log` | log jest nadpisywany przy każdym przebiegu. Obecny (3.12 08:54–08:57) pochodzi z przebiegu bez awarii, więc nie zawiera zdarzenia. Komunikaty `terminating background worker … due to administrator command` to normalny skutek `DROP DATABASE … WITH (FORCE)` w fiksturach. |
| Produkcja | `aip-timescaledb` Up 5 dni, `RestartCount` 0, `OOMKilled` false; ten sam obraz `2.32.1-pg16` (ten sam skrót). |
| Pamięć `aip-test` w trakcie testów | `aip-test-db-1` `anon` 8 MiB + `shmem` 79 z 896 MiB (`mem-anon.sh`, 3.12 15:50). |

**W k7b:**
- Zestawy uruchamiałem pojedynczo (K7b-U4), każdy z własnym logiem bazy (`AIP_TEST_DB_LOG=~/aip-e5k7b-db-<zestaw>.log` w wywołaniu, bez zmian w repo).
- Ani jednego segfaultu (dziennik jądra od 15:50) i 0 restartów.

**Propozycja do decyzji Grzegorza** (k7b na nią nie czeka – zestawy przechodzą):
- **[a] zostawić** (rekomendacja na teraz). Awaria jest rzadka (3 razy w ciągu 3 dni intensywnych testów; „3.12” z review k7a to przebieg z 2.12 23:44, zakończony po północy), dotyczy tylko świeżej bazy testowej przy tworzeniu obiektów 019, a ponowny przebieg przechodzi. Produkcja migrację 019 ma już za sobą (k5).
- **[b] wpisy na stałe:**
  - `tests/run-tests.sh` zapisuje log bazy przy każdym przebiegu z datą (dziś nadpisuje), żeby następna awaria miała pełny log;
  - przy następnej awarii zgłoszenie do TimescaleDB z logiem i adresem w module.
- **[c] zmiana wersji TimescaleDB** – poza etapem 5 i nie przed k7c (zmiana obrazu bazy produkcyjnej).

## 2. K7aV-U1 – kod 166

### (a) Zapytanie (K7b-U1)

Konto `app_reader` (`docker exec aip-timescaledb psql -U app_reader -d energy`), `SET statement_timeout = '60s'`, zakres 90 dni. Czas wykonania poniżej 60 s, więc zawężanie do 30 dni nie było potrzebne.

```sql
SELECT device_id, value::int AS code, count(*), min(time), max(time)
FROM measurements WHERE metric = 'meter_error_code' AND time > now() - interval '90 days' GROUP BY 1, 2;
-- epizody 166: przerwa > 2 s = nowy epizod; doba lokalna Europe/Warsaw; wiersz = 1 s (mediana odstępu 1 s)
```

| Kod | Wiersze (= s) | Pierwszy | Ostatni |
| --- | --- | --- | --- |
| 161 | 732 | 24.11 17:23:50 | 3.12 11:41:21 |
| 162 | 2681 | 24.11 17:23:51 | 3.12 11:41:24 |
| **166** | **19** | **25.11 15:44:39** | **30.11 23:33:58** |

| Doba | Epizody 166 | Sekundy | Początki |
| --- | --- | --- | --- |
| 25.11 | 1 | 3 | 15:44:39 |
| 27.11 | 2 | 6 | 15:04:06, 15:56:22 |
| 28.11 | 1 | 4 | 09:03:33 |
| 30.11 | 2 | 6 | 04:32:36, 23:33:56 |

**Sąsiedztwo kodów:**
- 166 sąsiaduje z 161 (6 razy po 166, 5 razy przed nim) i raz z 162;
- 7 razy 166 występuje między dwoma 166.

Wygląda to na inny wariant tego samego chronicznego błędu RS485 (E2-PLC1). Opisuję tylko dane – diagnoza to etap 7.

Typ rejestru `error_code` to UINT (`docs/modbus-map.md`, offset 11), więc wartości od 0 do 65535. Zakres „kod nieznany” obejmuje −2³¹…2³¹−1, czyli też wartości ujemne.

### (b) Nazwa

**Pytanie do Grzegorza:** jaką nazwę ma 16#A6 (166) w `MB_ErrorCodes` biblioteki IoDrvModbus w CODESYS?

Do potwierdzenia:
- w panelu „166 kod nieznany” (czerwony);
- w `docs/status-codes.md` zdanie pod tabelą, nie wiersz (K7b-U3).

Wiersz tabeli i `ERROR_CODE_NAMES` w collectorze wpisuję razem, przy najbliższym potrzebnym restarcie collectora po k7c, najpóźniej w etapie 7. Generator ma `assert`: kod z nazwą w tabeli nie może zostać w `UNNAMED_ERROR_CODES` (review k7b C2).

### (c) Reguła „wartość nieznana” (K7b-U2)

**Przyczyna:** pola paneli miały `color.mode = palette-classic`, a wartość bez mapowania dostawała pierwszy kolor palety, czyli zielony.

**Poprawka** w `grafana/generate.py`, funkcja `unknown_in_red()`:
- za mapowaniem wartości jest mapowanie zakresu na czerwony tekst „wartość nieznana” (kod błędu: „kod nieznany”);
- kolor pola jest stały czerwony;
- Grafana bierze pierwsze pasujące mapowanie, a kolor z mapowania ma pierwszeństwo przed kolorem pola, więc znane wartości i wartowniki (100–104, „nie dotyczy”) zostają bez zmian.

**Zakres – 7 paneli** (odczyt z API Grafany na produkcji, 16:33):

| Pulpit | Panel |
| --- | --- |
| Stan i diagnostyka | Łącze z PLC, Stan licznika, Kod błędu (z „166 kod nieznany”) |
| Przegląd | kafelki „Stan licznika”, „Stan PLC” (review k7b W1 – K7b-U2 obejmuje i je) |
| Flota | Świeżość danych w czasie |
| Koszty | Stany maszyn |

**`${__value.raw}`:** nie użyłem. Zamiast tego 166 ma jawną opcję „166 kod nieznany”, a każdy inny nieznany kod pokaże „kod nieznany” bez numeru. Dlatego nie było czego sprawdzać na `aip-test`. Numer innego nieznanego kodu podaje zapytanie z (a).

**Testy:**
- `test_value_outside_the_mapping_is_red_and_named_unknown_in_every_state_panel` – wszystkie osie stanów: kolejność mapowań, zakres, kolor, unikalność `index`; żaden kod ≠ 0 w trzech panelach diagnostyki nie ma koloru „Brak błędu”; 166 bez nazwy;
- `test_single_threshold_tiles_keep_colours_from_mappings` – kafelki: zakres, kolor stały, kolory znanych wartości, unikalność `index`;
- test odcisku pulpitów etapu 2 cofa tylko zmiany k7b (13 pozycji, lista zamknięta), więc reszta paneli „Przeglądu” i „Diagnostyki” jest bez zmian.

**Do odnotowania:**
- 166 i „kod nieznany” mają ten sam czerwony co 162 (review k7b C1). Rozróżnia je tekst, ale przy epizodach uciętych do „16…” kolor już nie. Zgodne z K7b-U2; zmiana odcienia 162 – do decyzji.
- Wartość `null` (luki) ma teraz czerwony kolor pola zamiast koloru palety (C4). Oś luk nie rysuje, a legenda pomija puste etykiety – do potwierdzenia na zrzucie 14.

## 3. Dokumentacja

| Plik | Zmiana |
| --- | --- |
| `docs/decisions.md` | wiersze: „Podział etapu 5”, „Wyjątek od »jeden etap naraz«” (zasady do końca k7c), „K7aV-U1 / K7b-U2”; kryterium etapu 5: k7b → k7c |
| `CLAUDE.md` („Sposób pracy”, K7b-U6) | jedno zdanie o wyjątku z odsyłaczem do `decisions.md` |
| `docs/plan.md` | etap 5: k7b / k7c; etap 6 – równolegle z k7c, praca Claude Code po k7b |
| `docs/stages/etap-5.md` | wersja k7b: punkty 1–3, 6–10, 13 z wynikiem, punkty 4, 5, 11, 12, 14 jako **k7c**; zrzuty 09–11, 22; otwarte kwestie (nazwa 166, segfault TimescaleDB) |
| `docs/status-codes.md`, `docs/grafana.md` | zdanie o 166; reguła „wartość nieznana” (legenda osi pokazuje ją tylko, gdy taka wartość wystąpi – review k7b W2) |
| `docs/ops/jumo-ipc-setup.md` | procedura wymiany łożyska: E5-k7b → E5-k7c |

## 4. Testy (`aip-test`, zestawy pojedynczo)

| Zestaw | Wynik | Czas |
| --- | --- | --- |
| `tests/grafana` z `AIP_SLOW_PANELS=1` (po poprawkach W1/W2) | **222 passed, 0 failed** | 14 min 25 s |
| `tests/analytics` (pkt 6 checklisty) | **257 passed, 0 failed** | 6 min 1 s |
| `tests/collector` (w tym `test_status_doc.py`, `test_no_write.py`) | **147 passed, 0 failed** | 59 s |
| `test_grafana_tile_colors.py` + `test_grafana_generator.py` (po C1 z 2. rundy) | **45 passed** | 1 min 45 s |

Wcześniejszy przebieg `tests/grafana` (222 passed) poszedł przed poprawką W1, więc go nie liczę. Jeden przebieg generatora wykrył zmianę odcisku pulpitów etapu 2 (zamierzona zmiana, cofnięcie dopisane w teście).

## 5. Reviewer

**Runda 1 (3 min 42 s, bez zawieszenia):** brak B. Dwie uwagi W i sześć C:

| Uwaga | Co | Co zrobiłem |
| --- | --- | --- |
| W1 | kafelki stanu „Przeglądu” z tą samą usterką | poprawione |
| W2 | fałszywe zdanie o legendzie | poprawione |
| C1 | 166 w tym samym kolorze co 162 | opisane wyżej |
| C2 | 166 w krotce generatora może nadpisać potwierdzoną nazwę | `assert` w generatorze |
| C3 | brak testu unikalności `index` | test |
| C4 | `null` w czerwonym kolorze pola | do zrzutu 14 |
| C5 | `<data k7b>` w `etap-5.md` | poprawione |
| C6 | liczby przy 166 bez źródła | źródło – ten raport, sekcja 2 |

**Runda 2 (1 min 18 s):** brak B i W. Uwaga C1 (test kafelków bez kolorów znanych wartości) – poprawione.

## 6. Wdrożenie i sprawdzenia (produkcja, 3.12)

**Wdrożenie Grafany:**
- `git pull --ff-only` → `8a38304`, `generate.py --check` OK;
- po 40 s provisioning wczytał pulpity, kontener bez restartu.

**`tests/grafana/prod_panels.py`:** 484 zapytania, **0 błędów, 0 ostrzeżeń** (log `~/aip-e5k5/prod_panels-k7b.log`).

**API Grafany:** 7 paneli z regułą, „166 kod nieznany” na „Stanie i diagnostyce”.

**`docs/ops/mem-anon.sh` (16:33, kod 0):**

| Kontener | `anon` / limit | Uwagi |
| --- | --- | --- |
| Grafana | 185/512 MiB (36,2 %) | |
| analytics | 82/256 MiB (31,9 %) | |
| collector | 25/128 MiB | |
| ingest | 27/128 MiB | |
| simulator | 29/128 MiB | |
| mosquitto | 2/64 MiB | |
| baza | 29 + `shmem` 405 z 1536 MiB | |

`oom_kill` = 0 we wszystkich kontenerach.

**Checklista (odczyt):**
- 7 × Up (healthy), `RestartCount` 0;
- progi w configu bez zmian;
- 0 zdublowanych otwartych zdarzeń;
- `app_reader` tylko `SELECT` (274);
- `pre-e5k5` – brak obrazów.

## 7. Dla Grzegorza

1. **Zrzut 14** (K7b-U5). Kroki:
   - „Stan i diagnostyka”, Ctrl+F5;
   - zakres bezwzględny obejmujący epizod 166, np. **25.11.2026 15:40–15:50** (zaznacz myszą albo wpisz daty);
   - na zrzucie panel „Kod błędu komunikacji PLC–licznik” z czerwonym „166 kod nieznany” i legendą.

   Nazwa pliku: `14-diagnostyka-kod-bledu-nieznany.png`. Przy okazji widać C4 (luki) w podpowiedzi.
2. **Nazwa 16#A6** z biblioteki IoDrvModbus (`MB_ErrorCodes`) – wpis po k7c (K7b-U3).
3. **Decyzja K7aR-U1:** [a] zostawić / [b] log bazy z datą przy każdym przebiegu / [c] zmiana wersji TimescaleDB po etapie 5.

**Następny krok:**
- k7c ok. 14–16.12: Alarm krytyczny na żywo, liczby K7-U5, krótki `e5-k7c-plan.md` przed wymianą łożyska (K7aR-U2), uzupełnienie Worda.
- Do końca k7c obowiązują zasady z `decisions.md` (bez zmian modelu pompy i configu oceny, restart `analytics`/`simulator` tylko w k7c, bez wdrożeń etapu 6 w dniach 14–16.12 i w dniu wymiany).
- Pracę nad etapem 6 mogę zacząć po przyjęciu tego raportu.

Raport e5-k7b gotowy do przeglądu.
