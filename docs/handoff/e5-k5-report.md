# E5-k5 – raport: wdrożenie oceny stanu na produkcję i przebieg wsteczny od 5.09

Data: 2026-12-02. Podstawa: `e5-k5-plan.md` (`8a8b4b9`), `e5-k5-review.md` (K5-U1…U5), zmiana terminu (Grzegorz, 2.12 rano):
wdrożenie **od razu, przy pracującej pompie**, z warunkami – luka sim zamknięta `--fill-gaps` przed B8, brak nowego startu pompy
(D3), brak zdarzenia `machine` z okna restartu. Reszta planu i kryteria zatrzymania – bez zmian.

**Wynik: wdrożone, bez powrotu.** Produkcja na `fed963b` (kod `292c699` + migracja 020). Żadne kryterium zatrzymania nie wystąpiło.

## 1. Przebieg (czas UTC; lokalny = UTC + 1 h)

Skrypt `~/aip-e5k5/deploy.sh` odłączony od ssh (`setsid`), log `~/aip-e5k5/deploy.log`. B1–B9 bez przerw: **09:04:11–09:10:08 (6 min)**.

| # | Czas | Wynik |
| --- | --- | --- |
| B1 | 09:04:11 | `d9b7971`, czysty katalog; 7 × healthy, `RestartCount` 0; migracje 18; baza 2 200 MB; real 19,7 / sim 28,5 wiersza/s; ostatnia minuta `energy_state_1m` 09:01 (5 liczników), `pump_1m` 09:04 – pompa w pracy od 06:00 lokalnie |
| B2 | 09:04:15 | kopie `aip-analytics:pre-e5k5` (136 MB) i `aip-simulator:pre-e5k5` (137 MB); `aip-analytics:k4test` usunięty |
| B3 | 09:04:16–09:04:25 | `git pull --ff-only` → `292c699`; `config -q` OK; budowa 9 s (warstwy z pamięci podręcznej po pomiarze k4) – `aip-analytics:local` **413 MB**, `aip-simulator:local` 137 MB |
| B4 | 09:04:25–09:04:30 | 019 zastosowana, kod 0; `schema_migrations` = 19; tabele `anomaly_models`, `anomaly_scores` (hypertable, kompresja, retencja), `condition_state`, `events`, `trend_daily`; uprawnienia `app_analytics` (SELECT/INSERT/UPDATE/DELETE; `anomaly_models` – SELECT/INSERT), `app_reader` SELECT; `StartedAt` pozostałych kontenerów bez zmian |
| B5 | 09:04:30–09:05:47 | symulator: kontener 09:04:31,5, pierwszy wiersz nowego procesu 09:04:37 (**start ok. 6 s**, bez przeliczania pamięci sum); healthy, `RestartCount` 0; real 19,7 wiersza/s przed i po |
| B6 | 09:05:47–09:06:10 | `--fill-gaps` 08:59–09:10: liczniki **24 → 0** brakujących minut urządzeń (8 640 wiadomości), pompa **3 → 0** (15 wiadomości); kod 0 |
| B7 | 09:06:10 | ostatnia minuta `energy_state_1m` przed zatrzymaniem: **09:03** (5 liczników); analityka zatrzymana 09:06:11 |
| B8 | 09:06:11–09:07:01 | `condition-replay --from 2026-09-05T00:00:00+02:00`: kod 0, **50 s**; 127 384 minut, 62 660 wyników IF, 88 dób trendu, 61 zmian zdarzeń; **`memory.peak` 111,4 MiB, `memory.max` 268435456** (limit 256 MiB działa w `compose run`) = 43,5 % |
| B9 | 09:07:01–09:10:08 | pętla healthy, `RestartCount` 0; energia: „5 urządzeń, 605 minut” (minuty z przerwy B7 dopisane), wersja configu **`3953965bf19a6a1b`**; ocena stanu 09:07:08 bez `BŁĄD` |
| B10 | 09:12:03 | migracja **020** (`fed963b`), kod 0; `schema_migrations` = 20; okna 23 `deploy` i 24 `sim_backfill` |
| B11 | 09:12–10:17 | obserwacja pętli – sekcja 5 |

**Uwaga do B6.** Narzędzie `simulator.backfill` po pracy tylko **wypisuje** polecenia odświeżenia agregatów (konto administratora); skrypt
ich nie wykonał. Odświeżyłem je ręcznie o 09:06:27 (`energy_ext_1m`, `energy_1h`, `energy_ext_1h`, `pump_1m`, zakres 08:00–10:00),
gdy przebieg wsteczny był na danych z jesieni (127 tys. minut w 44 s – grudzień czytał po odświeżeniu). Na wynik oceny nie wpływa:
`pump_1m` ma `materialized_only = false`, a minuta 09:04 po odświeżeniu ma ten sam stan co w surowych danych. Do skryptów kolejnych
wdrożeń: wykonać polecenia z logu narzędzia.

## 2. Warunek pracy pompy (zmiana terminu)

| Warunek | Wynik |
| --- | --- |
| Luka sim zamknięta przed B8 | luka **09:04:30–09:04:37** (7 s). `--fill-gaps` 09:05:54–09:06:10, przed B8 (09:06:11). Liczniki: w oknie 09:04:29–09:04:38 po 54 wiersze na licznik (6 metryk × 9 s) – pełne. Pompa: minuta 09:04 ma **54 z 60** próbek każdej z 5 metryk (09:04:31–09:04:36 bez próbek) – narzędzie uzupełnia brakujące **minuty**, nie sekundy |
| Brak nowego startu pompy (D3) | minuta 09:04: `speed_n = run_n = 54` → stan `run`, cechy obecne – minuta oceniana, praca trwa. Starty z `pump_1m` od 2.12 05:00 lokalnie: **tylko 06:00** (początek zmiany). Luka 7 s ≪ rozgrzewanie 30 min |
| Brak zdarzenia `machine` z okna restartu | zdarzenia `machine` otwarte albo z przejściem od 2.12 10:00 lokalnie: **0**. Wyniki IF 09:00–09:10: ciągłe, −0,648…−0,652 (próg −0,636), 09:00–09:03 `replay`, od 09:04 `live` – bez skoku na restarcie |

## 3. Kryterium etapu (pkt 1) – produkcja vs k3

k3 liczył na CSV z pomiarów wstępnych (**4.09 22:00 – 1.12 13:22 UTC**); produkcja ma dane do teraz.

| Wielkość | k3 | k5 (produkcja) |
| --- | --- | --- |
| Ostrzeżenie z drgań (mediana 15 min ≥ 1,8) | 20.10 10:02 | **20.10 10:02** (`events` 1, `transitions[0]`) – otwarte, najgorsza 3,70 mm/s |
| Ostrzeżenie z trendu (górna ≤ 30) | 19.11 – 27,2 dnia (24,5–29,9) | **19.11** – 27,2 (24,5–29,9) (`events` 2, `opened_day` 2026-11-19; zdarzenie otwarte o 00:00 doby następnej) |
| Alarm z trendu (dolna ≤ 14) | 29.11 – 15,3 dnia (13,8–16,8) → 14.12 | **29.11** – 15,3 (13,8–16,8) → 14.12 (`transitions[1]`, `trend_daily` 29.11) |
| Prognoza „dziś” (ostatnia zakończona doba) | 1.12: 13,1 (11,8–14,4) → 14.12 | **1.12: 12,9 (11,6–14,1) → 14.12** |
| Przekroczenie 4,5 mm/s | model: 12–14.12 | jeszcze nie – faktyczna data w k7 |
| Wyprzedzenie Alarmu | ok. 14–15 dni | ok. 13–15 dni (29.11 → 12–14.12) |
| IF – pierwsza Informacja | 23.11 11:08 | **23.11 11:08** (`events` 3, otwarte) |
| IF, poza progiem: nauka / 5.10–31.10 / 1.11–28.11 / od 28.11 | 0,50 / 2,77 / 53,5 / 88,8 % | **0,50 / 2,77 / 53,52 / 89,16 %** (te same granice co k3: 1.11 – 28.11 12:41 UTC, 28.11 12:41 – 1.12 13:22 UTC) |

Model IF: `44010fd4c56d72c6`, nauka 5.09–5.10, **20 500 z 20 500** oczekiwanych minut (100 %), próg −0,6363, scikit-learn 1.5.2.

**Różnice i ich przyczyny:**
- **Prognoza 1.12: 12,9 zamiast 13,1.** k3 miał dobę 1.12 tylko do 13:22 (414 minut oceny, mediana 3,536 mm/s); produkcja – pełną dobę
  (930 minut, mediana **3,559**). Wyższa mediana ostatniej doby skraca prognozę o 0,2 dnia. Doby do 30.11 – identyczne z k3.
- **IF od 28.11: 89,16 zamiast 88,8 %** (1 393 minuty) – różnica ok. 5 minut, z granic okresu (koniec CSV w środku minuty, mediana
  15 min na końcu danych). Pozostałe okresy zgodne co do setnej.
- W okresach dobowych (czas lokalny): 1.11–27.11 52,76 %, 28.11–1.12 90,70 %, 2.12 do 10:10 lokalnie – 94,7 % (207 minut).

**K3R-U3:** Informacja z Isolation Forest (23.11) przyszła **po** Ostrzeżeniach z drgań (20.10) i trendu (19.11) – potwierdza dryf, nie wyprzedza.

**Zdarzenia otwarte „dziś” (2.12):**

| id | Rodzaj | Poziom | Od | `source` |
| --- | --- | --- | --- | --- |
| 1 | vibration (`machine`) | Ostrzeżenie | 20.10 10:02 | replay |
| 2 | trend (`machine`) | Alarm (od 29.11) | 20.11 00:00 (doba 19.11) | replay |
| 3 | anomaly (`machine`) | Informacja | 23.11 11:08 | replay |

Źródło `replay` = otwarte przez przebieg wsteczny; pętla je kontynuuje (`updated_at` przyrasta, wyniki IF od 09:04 `live`).

## 4. Diagnostyka danych z historii (K5-U4)

**`plc_offline`** (diagnostyka od pierwszej próbki `link_status`: 23.11 23:38:26 lokalnie):

| Zdarzenie | Od – do (lokalnie) | Okno `data_windows` |
| --- | --- | --- |
| 4 – Ostrzeżenie, 457 min | 24.11 00:17 – 07:54 | 8 `power_outage` 24.11 00:16:57 – 07:52:43 |
| 5 – Ostrzeżenie, 14 min | 24.11 12:04 – 12:18 | 9 `collector_stopped` 24.11 12:03:53 – 12:18:57 |

Każde zdarzenie ma znane okno; **zdarzeń bez okna: 0**. Okna od 23.11 krótsze niż 5 min (testy LAN1 i Stop programu 23/24.11, wgrania
PLC 24–25.11, restarty IPC 25.11 i 28.11, przeniesienie kabla 27.11, wdrożenia) – poniżej progu D10 (od 5 min), więc bez zdarzeń.
Okna ≥ 5 min bez zdarzenia: `calm_window` (okno referencyjne, nie przerwa) i dwa `sim_backfill` 28.11 (tylko symulator, PLC działało).
Wgrania PLC z 24–25.11 sprzed `link_status` – poza zakresem diagnostyki (przyjęte w k4).

**`meter_errors`:** 0 zdarzeń – Finder najwyżej **0,569 %** doby (30.11), symulowane liczniki 0 %; próg od 1 %.
**`idle_waste`:** 0 zdarzeń – postoje pakowaczki 12–21 min (1.12), krótsze niż próg 30 min.

## 5. Pamięć i zasoby

**Przebieg wsteczny (B8, osobny kontener):** `memory.peak` **111,4 MiB** z 256 MiB (43,5 %); `memory.max` = 268435456 – limit
usługi działa także w `docker compose run`. k4 (cały CSV w pamięci): 152 MiB.

**Pętla (B11, 09:12–10:18 UTC, 14 próbek co 5 min, skrypt `observe.sh`):**

| Wielkość | Wynik |
| --- | --- |
| `aip-analytics` `memory.peak` (kontener pętli od 09:07) | **111,2 MiB z 256 MiB (43,4 %)** – bez zmian przez całą godzinę; szczyt z nauki IF przy starcie pętli; bieżąco 85,2–85,6 MiB |
| `docker stats` (10:18) | analytics 85,2 / simulator 22,1 / grafana 140,7 / collector 25,5 / ingest 27,8 / mosquitto 2,5 / timescaledb 797,2 MiB = **1 101 MiB** przy sumie limitów 2 816 MiB; host: używane 1,8 z 15,7 GB |
| `RestartCount` | 0 we wszystkich 7 kontenerach, healthy w każdej próbce |
| `energy_state_1m` | przyrasta co 5 min o 5 minut (09:09 → 10:15), opóźnienie 3 min (ustalenie 2 min + pętla) |
| Ocena stanu | 13 przebiegów 10:07–11:14 lokalnie, co 5–6 min (krok co 5 min liczony w pętli minutowej energii), 5–6 minut pompy i wyników IF na przebieg, **0,1–0,2 s**; bez `BŁĄD` / `ERROR` / „nieudana”. „1 zmiana zdarzeń” w każdym przebiegu = przedłużenie otwartej Informacji z IF (pompa w pracy, minuty poza progiem). `condition_state.pump_minutes` 09:04 → 10:11 UTC |
| Rozmiar bazy | 2 200 MB (B1) → 2 227 MB (po B8–B10) → **2 264 MB** (10:18); przebieg wsteczny dodał ok. 27 MB (62 660 wyników IF), dalej przyrost danych pomiarowych ok. 34 MB/h przed kompresją |

## 6. Uwagi review (K5-U1…U5)

| Uwaga | Wykonanie |
| --- | --- |
| K5-U1 | błąd budowania → `git checkout d9b7971` w skrypcie (nie wystąpił); B3–B9 jednym skryptem bez przerw, 6 min |
| K5-U2 | `memory.max` = 268435456 obok `memory.peak`; 80 % liczone względem 256 MiB (214 748 364 B) |
| K5-U3 | ostatnia minuta przed B7: 09:03; po B9 od 08:00 do 09:10 po **71 z 71** minut dla każdego z 5 liczników – bez dziur (dalej sekcja 5) |
| K5-U4 | sekcja 4 – 2 zdarzenia, oba z oknem |
| K5-U5 | ssh `jumo@jumo-ipc` (Tailscale) działało przy B1–B10; kontekst sesji skrócony przed wdrożeniem (`/compact`). Podczas B11 (ok. 09:26 UTC) jedno zerwanie: `Connection reset by peer`, potem `Permission denied` na porcie 22 przez Tailscale – dalej przez sieć stanowiska `192.168.0.215`; o 10:19 Tailscale znów działał. Skrypty na IPC były odłączone od ssh, więc obserwacja trwała bez przerwy. Przyczyna nieustalona (obserwacja) |

## 7. Pliki

- `db/migrations/020_data_windows_e5_k5.sql` – okna `deploy` (luka sim 7 s, `exclude_from_analytics = TRUE`, jak 016) i `sim_backfill`
  (czas pracy narzędzia, `FALSE`, jak 016–017).
- `docs/handoff/e5-k5-report.md` – ten raport.
- Na IPC: `~/aip-e5k5/` – `deploy.sh`, `deploy.log`, `build.log`, `migrate.log`, `migrate020.log`, `simgap.txt`, `fill-*.log`,
  `replay.log`, `observe.sh`, `observe.log`. Obrazy `pre-e5k5` zostają do akceptacji k5 (powrót), potem do usunięcia.

## 8. Dalej

k6 – Grafana „Alarmy” (zdarzenia, trend z przedziałem, wyniki IF), zrzuty. Czekam na review i „ok”.
