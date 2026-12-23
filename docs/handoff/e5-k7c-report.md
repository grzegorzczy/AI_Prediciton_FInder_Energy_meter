# E5-k7c – raport: Alarm krytyczny na żywo, wymiana łożyska, zamknięcie etapów 5 i 6

Data: 2026-12-23. Plan: `e5-k7c-czesc2-plan.md` (architekt), decyzja Grzegorza 23.12: plan i zamknięcie etapów 5 i 6 dziś.
**Wariant A** – dostęp do IPC był (`ssh jumo@jumo-ipc "hostname"` → `jumo-ipc`, 1. próba, ok. 09:08), start przed 14:00, zrzuty 12 i
13 zrobione (odpowiedź Grzegorza). Kryteria zatrzymania nie wystąpiły – powrotu nie było.
Granice dotrzymane: odtworzone tylko `simulator`, `analytics`, `chat` (+ jednorazowy `migrate`); `ollama`, baza, collector, ingest,
Grafana, smartWARE, Docker i IPC bez zmian; chmura wyłączona; bez `.env`, sudo i pobierania pakietów.

Czasy: lokalne (CET) albo UTC – oznaczone.

## 1. Git (krok 1 polecenia)

| Commit | Co |
| --- | --- |
| `a0f9477` | `git revert -m 1 926a9a1` – kod czatu na `main` = `e18b1e4` (pusty diff `services/chat` względem `e18b1e4`); poprawki 2a–2d zostają na gałęzi `e6-poprawki-1` |
| `2240d0a` | plan `e5-k7c-czesc2-plan.md` i `AI_Predykcja_dokumentacja_v6.1.docx` (25 148 365 B, bez zmian) |
| `d88f993` | `config/devices.yaml`: `bearing_installed_at: "2026-12-23T08:45:00Z"`, `anomaly.train_from: "2026-12-24"` |
| `2b6e0d2` | zrzuty etapu 5: 12, 12b, 13, 13b, 13c (zapisał architekt) |
| `287169a` | migracja 022 (`sim_reset` + `sim_backfill`) i test okien danych |
| (ten commit) | poprawka 5 testów analityki przypiętych do starego configu; etap-5, etap-6, plan, decisions; ten raport |

## 2. Przebieg wariantu A (kroki 2–6 planu)

| Krok | Czas | Wynik |
| --- | --- | --- |
| 2. Stan przed | 08:21 UTC | repo IPC `926a9a1` → `git pull` do `2240d0a` (compose bez różnic, config bez zmian); `MemAvailable` 8,06 GB; real 19,7 wierszy/s, sim 28,5/s; 21 migracji; pompa w pracy, drgania 5,65 mm/s, łożysko 71,9 °C; otwarte zdarzenia pompy: krytyczne drgań (od 20.10), Informacja IF (od 23.11), Ostrzeżenie temperatury (od 14.12). Pliki: `~/k7c2/pre.log` |
| 2. Tagi powrotu | 08:22 UTC | `aip-analytics:pre-k7c` = `be1321239023`, `aip-simulator:pre-k7c` = `7c8576f1094a` |
| 2. Build (przed zmianą configu) | 08:22 UTC | kod 0, `pip install` CACHED w obu – nic nie pobierano. Symulator bez zmian (`7c8576f1094a`). **Analityka – nowy obraz `f3cb067bf35c`**: działający obraz był z 2.12 (k5), w repo jest kod D12 [b] z k7a (`e77f925`: `trend_from`, pierwsza pełna doba po montażu, `window_open`), który wg raportu k7a miał być wdrożony **razem z wymianą łożyska** – zgodne z planem, więc bez zatrzymania |
| 3. Config | 08:23 UTC | `bearing_installed_at` = 2026-12-23T08:45:00Z (09:45 lokalnie, pełna minuta kilkanaście minut po restarcie; między restartem a 08:45 postęp x = 0 – `max(0, x)`), `train_from` 2026-12-24. Kontrola nowymi obrazami na kopii configu: `analytics.config --check` – OK („IF: nauka 2026-12-24…2027-01-22”, wersja configu oceny `55b5c559ab3592f4`); loader symulatora – OK. Commit `d88f993`, push |
| 4. Odtworzenie | 08:24:36 UTC | `git pull` (2b6e0d2), `docker compose up -d --no-build --no-deps --force-recreate simulator analytics`: simulator healthy 08:24:53, analytics 08:25:14 (< 5 min). Log symulatora: „montaż łożyska 2026-12-23T08:45:00+00:00, postęp x = 0.000”. Potem `chat` (bez buildu, obraz `59c3def0e837` = `e18b1e4`): model gotowy po 14 s, prompt SQL rozgrzany po 85 s. smartWARE bez zmian. Skrypt i log: `~/k7c2/deploy.sh`, `deploy.log` |
| 5. Luka restartu | 08:24:37–08:24:44 UTC | ostatni wiersz `vibration_rms` pompy przed i pierwszy po (liczniki sim – te same chwile); dane real bez przerwy (największy odstęp 1,0 s) |
| 5. `sim-fill-gaps.sh` | 08:26:54 UTC | `--from 08:24Z --to 08:30Z`: kod 0, „brakujących minut urządzeń przed 20 … po 0”, 7 200 wiadomości, odświeżono w 1 s, `pump_1m` / `energy_1m` 0 brakujących minut. **Uwaga:** koniec zakresu był po chwili uruchomienia – narzędzie wysłało też minuty 08:27–08:29 z wyprzedzeniem. Sprawdzone w bazie: wiersze na minutę jak zwykle (360 / 300), liczniki energii monotoniczne. Z kodu (nie z pomiaru): próbki są deterministyczne, więc wartości te same co na żywo, a duplikaty pomija `ON CONFLICT DO NOTHING`. Minuta pompy 08:24 zostaje z 54 z 60 próbek (jak w 020). Ulepszenie w `plan.md` |
| 5. Migracja 022 | 10:54 UTC | `022_data_windows_sim_reset.sql`: `sim_reset` 08:24:37–08:24:44 (wyłączone z analityki), `sim_backfill` 08:26:54.427–08:27:00.800 (adnotacja). Na świeżej `aip-test`: 3 × `tests/db` – 199 passed, **1 failed** (stała liczba okien 24 w `test_reader_reads_and_writer_and_reader_cannot_change` – poprawiona na 26), bez segfaultu w logach bazy testowej (`aip-test-db-20261223-092900/094040/095218.log`: 0); po poprawce `test_data_windows.py` 16 passed. Na produkcji: build `migrate` z cache (bez pobierania), „applied 022 … 1 applied, 21 already applied”, `schema_migrations` 22 |
| 6. Kontrole | 10:52–11:00 UTC (ok. 2,5 h po wymianie) | niżej |

Najpierw (10:53) `docker compose up -d --no-deps migrate` bez buildu – „0 applied”: migracje są w obrazie `migrate`, potrzebny był
build; bez skutków.

## 3. Kontrole po wymianie (krok 6)

| Co | Wynik |
| --- | --- |
| Zdarzenia drgań i temperatury | krytyczne drgań (id 1) i Ostrzeżenie temperatury (id 6) **zamknięte 23.12 08:32 UTC, `below_hysteresis`** |
| Drgania, temperatura | mediana 30 min: **1,08 mm/s**, łożysko 53,9 °C (przed: 5,65 mm/s, 71,9 °C) |
| Informacja o uczeniu | zdarzenie `model_unavailable` (kategoria `data`, `reason: window_open`, `train_from` 2026-12-24, `train_to` 2027-01-23 – bez tej doby), otwarte 08:24:41 UTC |
| Modele IF | nadal jeden – `44010fd4c56d72c6` (5.09–5.10); nowy po końcu okna nauki |
| Jedno otwarte na urządzenie × rodzaj | 0 wierszy |
| Energia | `energy_state_1m` 08:00–10:46 UTC: 167 minut dla każdego z 5 liczników – bez dziur |
| Czat T7 (jednorazowy kontener z obrazu czatu, 2 pytania, `chat_log` 174–175) | „Jaki jest stan techniczny pompy P-101?” → `pump_condition`: „…Drgania (ostatnia godzina pracy) 1,09 mm/s, temperatura łożyska 54,1 °C. Trwa uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – do 22.01.2027; ocena odchylenia od 23.01.2027. Trend drgań jest liczony od nowa od 24.12.2026 – szacowanej liczby dni do przekroczenia progu jeszcze nie podaję…” – **poprawnie** (zasada 8) |
| Czat – inne pytania (`chat_log` 171–173) | „Jaki jest stan pompy P-101?” → T4 `device_status`: „praca. Otwarte zdarzenia: 2”; „Czy model odchyleń pompy P-101 jest już wyuczony?” → odmowa (poza zakresem); **Q13** „Za ile dni drgania pompy przekroczą próg alarmowy?” → `idle_off_hours` (błędnie) |
| `mem-anon.sh` | kod 0; najwyżej **Ollama 5 724 / 7 168 MiB (79,9 %)** – tuż pod progiem 80 % (22.12: 80,6 % w czasie pytań, 74,1 % po); analytics 63/256, czat 57/256; `oom_kill` 0 |
| `docker compose ps` | 9 × Up (healthy), `RestartCount` 0; `MemAvailable` 7,9 GB |
| `tests/analytics` (pkt 6 etapu 5) | 1. przebieg: 252 passed, **5 failed** – testy czytające `config/devices.yaml` z repo z oczekiwaniami starego łożyska (montaż 4.09, nauka 5.09–5.10). Kod analityki bez zmian; oczekiwania poprawione (nowe okno, a przypadki starego łożyska ustawiają swój montaż jawnie). 2. przebieg: **257 passed, 0 failed** |
| Pozostałe zestawy czytające config (`chat`, `simulator`, `grafana`, `config`, `ingest`, `collector`) | `chat` + `simulator` + `grafana`: 1572 passed, **1 failed**, 28 skipped; `config` + `ingest` + `collector`: 365 passed, **1 failed**. Oba błędy – data starego łożyska wpisana w teście (`test_sim_config.py`, `test_devices_yaml.py`); poprawione, ponownie `test_sim_config.py` + `tests/config`: **91 passed, 0 failed** (pełnych zestawów nie powtarzałem) |

## 4. Kryterium etapu 5 – liczby (K7-U5)

| Co | Wartość |
| --- | --- |
| Alarm krytyczny drgań na żywo | **14.12.2026 06:44** lokalnie (05:44 UTC), mediana 15 min 4,514 mm/s; eskalacja w zdarzeniu z Ostrzeżenia 20.10 |
| Alarm z trendu | doba 29.11 (zdarzenie 29.11 23:00 UTC): 15,3 dnia (13,8–16,8) |
| Wyprzedzenie | Alarm z trendu → Alarm krytyczny: **14,3 doby**; Ostrzeżenie z trendu (doba 19.11) → 24,3 doby |
| Trafienie przedziału | doba 29.11: 15,3 (13,8–16,8), minęło 14,3–15,3 dnia – **w przedziale**; doba 1.12: 12,9 (11,6–14,1), minęło 12,3–13,3 dnia – **w przedziale** |

Kod liczy dni od doby wyniku (`x = 0` w `trend.py`), bez wskazania godziny; mniejsza liczba jest od końca tej doby, większa od jej
początku. Trafienie nie zależy od wyboru.

## 5. Ustalenia i rzeczy do decyzji (wpisane w `docs/plan.md`)

1. **Q13 na `e18b1e4`:** dziennik `~/dep2212/q13-e18b1e4.log` (22.12, po powrocie) – **0/5**, zawsze `idle_off_hours`; 23.12 to samo.
   Porażka Q13 przy wdrożeniu 22.12 nie wynikała więc z poprawek `926a9a1`; ta sama wersja 11.12 wybierała T7. Pytanie „stan
   techniczny pompy” trafia w T7 poprawnie.
2. **Zdarzenie IF z 23.11** (Informacja, stary model) zostaje otwarte – po wymianie nie ma modelu, więc nie ma oceny ani zamknięcia.
   Stąd T4 mówi „Otwarte zdarzenia: 2”, a T7 „bez otwartych zdarzeń”.
3. **Grafana „Pompa”** (uwaga Grzegorza, zrzut 13c): panele Obroty, Temperatura łożyska, Prąd silnika, Przepływ łączą linią przerwę
   16–20.12. Nie poprawiane dziś.
4. **`sim-fill-gaps.sh`** przyjmuje koniec zakresu w przyszłości (pkt 2 tabeli wyżej).

## 6. Niewykonane

- Etap 5: zrzuty 15+ (stan po wymianie, okno „wymiana łożyska” na „Alarmach” i „Pompie” – nie oglądałem pulpitów); nowy model IF
  (po 23.01.2027).
- Etap 6: zrzut 11 (pompa w czacie po wymianie) i 04; z polecenia 22.12 – poprawka harnessu Q13 c / d, ponowne wdrożenie `926a9a1`
  i pomiar po nim (zastąpione decyzją 23.12 o revercie); zbiór niewidziany v2 po poprawkach.
- Ulepszenia (`swa_full`, `aip-bench`, `e6-poprawki-1`, 6B, etap 7) – `docs/plan.md`, „Ulepszenia po zamknięciu etapów 5 i 6”.

## 7. Stan po

Produkcja: `main` = repo IPC (po tym commicie – tylko dokumentacja i testy), czat `e18b1e4`, analityka `f3cb067bf35c` (kod `e77f925`),
symulator `7c8576f1094a`, 22 migracje. Tagi `aip-analytics:pre-k7c` i `aip-simulator:pre-k7c` zostają (powrót niepotrzebny; do
usunięcia po zatwierdzeniu). Pliki robocze: `~/k7c2/` na IPC.
