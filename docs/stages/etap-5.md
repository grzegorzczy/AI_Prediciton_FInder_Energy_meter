# Etap 5 – anomalie i alarmy: progi, Isolation Forest, trend do progu, zdarzenia

Stan: **Zakończony 23.12.2026** (decyzja Grzegorza 23.12; k7c cz. 2 – wariant A, plan `docs/handoff/e5-k7c-czesc2-plan.md`,
raport `docs/handoff/e5-k7c-report.md`). Alarm krytyczny na żywo **14.12.2026 06:44**, symulowana wymiana łożyska **23.12.2026
ok. 09:24** (D12 [b]; w dzień zamiast po 22:00 – zmiana K7-U2). Rzeczy niewykonane są w checkliście oznaczone **„niewykonane”**.
Wersja k7b (3.12.2026) – checklista poza punktami na żywo; podział etapu – decyzja Grzegorza 3.12.2026 (`docs/decisions.md`). Plan i przebieg: `docs/handoff/e5-decyzje.md`, `e5-k0-plan.md` … `e5-k7-plan.md`, `e5-k7b-plan.md` (z review).
Decyzje: [`docs/decisions.md`](../decisions.md) (sekcja etapu 5). Eksploatacja: [`docs/ops/jumo-ipc-setup.md`](../ops/jumo-ipc-setup.md),
Grafana: [`docs/grafana.md`](../grafana.md), model danych: [`docs/data-model.md`](../data-model.md).

Zasada 8: wykrywanie anomalii to **„odchylenie od stanu zdrowego”**, a prognoza to **„szacowana liczba dni (kalendarzowych)
do przekroczenia progu”** z przedziałem niepewności – nie „przewidywanie awarii”.

## Cel i „gotowe, gdy” (docs/plan.md)

| Cel | Gotowe, gdy | Stan |
| --- | --- | --- |
| Progi, Isolation Forest, trend do progu, alarmy | **Alarm pojawia się przed czerwonym progiem na danych symulatora** | Pkt 1 (przebieg wsteczny): Alarm z trendu **29.11.2026** – 15,3 dnia (13,8–16,8) → ok. 14.12; drgania wtedy ok. 3,5 mm/s < 4,5. Pkt 2 (na żywo): Alarm przy 3,65 mm/s – [zrzut 03](../images/etap5/03-pompa-7d-kryterium.png); Alarm krytyczny – **14.12.2026 06:44**, zrzuty 12–13c. Pkt 3 (testy syntetyczne) – pełne zestawy 0 failed. Wyprzedzenie 14,3 doby, oba przedziały trafione (K7-U5, checklista pkt 4) |

## Co powstało

- **Config** (`config/devices.yaml`, blok `condition` pompy `sim_pump_p101`; `config/site.yaml`, `data_diagnostics`): progi
  ISO 10816-1 kl. I (1,8 / 4,5 mm/s), temperatura 70 / 85 °C, okna oceny, trend, IF, histereza – walidacja przy starcie (k1).
- **Baza:** migracja 019 (`anomaly_models`, `anomaly_scores` – hypertable z kompresją i retencją, `trend_daily`, `events`,
  `condition_state`, uprawnienia `app_analytics`), 020 (okno wdrożenia) (k2, k5).
- **Silnik oceny** (funkcje czyste, k3): minuty do oceny (bez rozgrzewania 30 min), mediana 15 min, poziomy D6, histereza D7,
  trend (log-liniowy, bootstrap, P5), Isolation Forest (deterministyczny), diagnostyka danych (PLC, błędy licznika, bieg jałowy).
- **Usługa `analytics`** (256 MiB, k4): ocena co 5 min, trend raz na dobę, przebieg wsteczny `replay` (ta sama ścieżka co pętla).
- **Wdrożenie i przebieg wsteczny od 5.09** (k5, 2.12.2026, 6 min, bez powrotu).
- **Grafana** (k6–k7a): pulpit „Alarmy” (kafelki wg poziomu, diagnostyka danych fioletowa, historia przejść, zamknięte, okna danych),
  na „Pompie” – linie progów, „Stan oceny” z datą obecnego poziomu, kafelek i trend dni do progu z pasem, historia dni (oś 90 dni
  niezależna od zakresu), odchylenie od stanu zdrowego; kafelki etapów 2–3 barwione progami (k6c); w panelach stanu wartość spoza
  mapowania czerwona „wartość nieznana” / „kod nieznany” (k7b, K7aV-U1 – kod błędu licznika 166).
- **Ops** (k7a): `docs/ops/sim-fill-gaps.sh` (luki symulatora + odświeżenie agregatów jednym poleceniem, K5R-U1 / K7-U1),
  `docs/ops/mem-anon.sh` (pamięć `anon` / `oom_kill`), `tests/grafana/prod_panels.py` z ostrzeżeniem o pustych panelach.
- **Wymiana łożyska** (D12 [b]): kod i testy w k7a (`trend_from`, zdarzenie „uczenie modelu po wymianie łożyska”), wykonanie w k7c.

## Konwencje

Polecenia wykonujesz na IPC: `ssh jumo@jumo-ipc` (Tailscale), potem `cd ~/ai-predykcja`. SQL:
`docker exec aip-timescaledb psql -U postgres -d energy -c "<SQL>"` (bez hasła, bez dotykania `.env`).
Testy: katalog `~/ai-predykcja-dev` (projekt `aip-test`, jeden przebieg naraz). Grafana: `http://jumo-ipc:3000`.

## Checklista akceptacji (wersja ostateczna – k7c, 23.12.2026)

| # | Krok (polecenie) | Oczekiwane | Stan |
| --- | --- | --- | --- |
| 1 | `docker compose ps` | 7 kontenerów Up (healthy), bez restartów | 3.12 15:50 (k7b): OK – 7 × Up (healthy), `RestartCount` 0, `OOMKilled` false. 23.12 ok. 11:57 (k7c, po wymianie): OK – 9 × Up (healthy) (z `chat` i `ollama` etapu 6), `RestartCount` 0; odtworzone 23.12 tylko `simulator`, `analytics`, `chat` |
| 2 | `sh docs/ops/mem-anon.sh` | każdy kontener `anon` ≤ 80 % limitu, `oom_kill` = 0, kod 0 | 2.12 23:41 (k7a): OK – najwyżej analytics 81/256 MiB (31,8 %), Grafana 146/512 (28,5 %); `oom_kill` 0 wszędzie. 3.12 16:33 (k7b, po wdrożeniu Grafany): OK, kod 0 – najwyżej Grafana 185/512 MiB (36,2 %), analytics 82/256 (31,9 %); baza `anon` 29 + `shmem` 405 z 1536 MiB; `oom_kill` 0 wszędzie. 23.12 ok. 11:57 (k7c): OK, kod 0 – najwyżej Ollama 5 724 / 7 168 MiB (**79,9 %**, tuż pod progiem), analytics 63/256 (24,7 %), Grafana 128/512 (25,1 %); `oom_kill` 0 wszędzie |
| 3 | `grep -n "norm:\|warn_mm_s\|crit_mm_s\|warn_c\|crit_c" config/devices.yaml` | ISO 10816-1 kl. I; 1,8 / 4,5 mm/s; 70 / 85 °C | 3.12 (k7b): OK – linie 169–172 |
| 4 | **Kryterium pkt 1:** `SELECT kind, severity, opened_at, closed_at, details->'transitions' FROM events WHERE device_id = 'sim_pump_p101' AND category = 'machine' ORDER BY opened_at` | Ostrzeżenie z drgań 20.10 10:02; trend: Ostrzeżenie (doba 19.11) → Alarm (doba 29.11); Alarm krytyczny 14.12 06:44; wyprzedzenie 14,3 doby | 23.12 (k7c): **OK** – Alarm krytyczny drgań **14.12.2026 06:44** lokalnie (05:44 UTC; mediana 15 min 4,514 mm/s; to samo zdarzenie co Ostrzeżenie 20.10). Wyprzedzenie: Alarm z trendu (doba 29.11) → **14,3 doby**, Ostrzeżenie z trendu (doba 19.11) → 24,3 doby. Przedziały (K7-U5; dni od końca – od początku doby wyniku): doba 29.11 – 15,3 (13,8–16,8), minęło 14,3–15,3 – **w przedziale**; doba 1.12 – 12,9 (11,6–14,1), minęło 12,3–13,3 – **w przedziale** |
| 5 | **Kryterium pkt 2:** zrzuty | 03 – Alarm przy 3,65 mm/s; 12–13 – Alarm krytyczny | 03 OK; Alarm krytyczny – zrzuty 12, 12b, 13, 13b, 13c (Grzegorz, w repo 23.12) – OK |
| 6 | **Kryterium pkt 3:** `cd ~/ai-predykcja-dev && sh tests/run-tests.sh tests/analytics` | 0 failed (brak danych i błąd komunikacji bez anomalii, brak trendu przy płaskich danych, histereza, wymiana łożyska) | k7a: wynik w `e5-k7a-report.md`; 3.12 (k7b): **257 passed, 0 failed** (6 min); 23.12 (k7c, config po wymianie): najpierw 252 passed, 5 failed – testy przypięte do starego configu łożyska, poprawione oczekiwania (kod bez zmian), ponownie **257 passed, 0 failed** |
| 7 | Zasada 8: `sh tests/run-tests.sh tests/grafana/test_grafana_alarms.py -k visible_texts` | passed; na „Pompie” tytuł „Szacowana liczba dni (kalendarzowych) do przekroczenia progu” | 3.12 (k7b): OK – w pełnym zestawie `tests/grafana` (`AIP_SLOW_PANELS=1`): **222 passed, 0 failed** |
| 8 | Grafana → „Alarmy”, 90 dni | diagnostyka danych (np. `plc_offline`, `model_unavailable`) fioletowa, nigdy czerwona; zdarzenia z przebiegu wstecznego oznaczone | zrzuty 01–02 OK; 3.12 (k7b): testy kolorów „Alarmów” w zestawie `tests/grafana` passed; `prod_panels.py` 484 zapytania, 0 błędów |
| 9 | `SELECT device_id, kind, count(*) FROM events WHERE closed_at IS NULL GROUP BY 1, 2 HAVING count(*) > 1` | 0 wierszy (jedno otwarte zdarzenie na urządzenie × rodzaj) | 3.12 (k7b): OK – 0 wierszy; 23.12 (k7c): OK – 0 wierszy |
| 10 | `SELECT privilege_type, count(*) FROM information_schema.role_table_grants WHERE grantee = 'app_reader' GROUP BY 1` | tylko `SELECT` (Grafana i czat tylko czytają) | 3.12 (k7b): OK – `SELECT` 274, nic poza tym |
| 11 | `SELECT model_version, train_from, train_to, train_minutes, expected_minutes, round(threshold::numeric, 4) FROM anomaly_models ORDER BY created_at` | model 5.09–4.10 (k5); po wymianie łożyska (k7c) – nowy dopiero po końcu nowego okna nauki | 23.12 (k7c): jeden model – `44010fd4c56d72c6`, 5.09–5.10 (k5), 20 500 / 20 500 minut, próg −0,6363; nowe okno nauki 24.12.2026–22.01.2027 (zdarzenie `model_unavailable`, `window_open`, od 23.12 09:24). **Nowy model – niewykonane** (powstanie po 23.01.2027, sprawdzenie po zamknięciu) |
| 12 | `sh docs/ops/sim-fill-gaps.sh --from <teraz − 15 min> --to <teraz − 5 min>` (pełne minuty UTC, np. `2026-12-15T09:00:00Z`) | kod 0, „brakujących minut … 0”, „odświeżono w N s” | 23.12 (k7c): **OK na produkcji** – luka restartu: `--from 2026-12-23T08:24:00Z --to 2026-12-23T08:30:00Z`, kod 0, „brakujących minut urządzeń przed 20 … po 0”, odświeżono w 1 s; `pump_1m` i `energy_1m` – 0 brakujących minut. Koniec zakresu był po chwili uruchomienia (08:26:54) – narzędzie wysłało też minuty 08:27–08:29 (wartości te same, liczniki energii monotoniczne, duplikaty pominięte); minuta pompy 08:24 – 54 z 60 próbek |
| 13 | `docker images \| grep pre-e5k5` | pusto | 2.12 (k7a): OK – usunięte 136 + 137 MB |
| 14 | D12 [b]: `SELECT kind, closed_at, details->>'close_reason' FROM events WHERE kind IN ('vibration','temperature')` i okno `sim_reset` w `data_windows` | po wymianie: zdarzenia drgań i temperatury zamknięte (`below_hysteresis`), drgania ok. 1,1 mm/s, okno „wymiana łożyska (symulacja)” na „Alarmach” i „Pompie”, Informacja „uczenie modelu … okno nauki <od>–<do>” | 23.12 (k7c): **OK** – zdarzenia drgań (krytyczne, id 1) i temperatury (Ostrzeżenie, id 6) zamknięte 23.12 09:32 lokalnie, `below_hysteresis`; drgania 1,08 mm/s, łożysko 53,9 °C (mediany 30 min, ok. 2,5 h po wymianie); okno `sim_reset` 08:24:37–08:24:44 UTC (migracja 022); Informacja „uczenie modelu”, okno 24.12.2026–22.01.2027; czat T7 – odpowiedź o uczeniu poprawna (`e5-k7c-report.md`). **Okno na pulpitach „Alarmy” i „Pompa” – niewykonane** (bez zrzutów 15+) |

## Wyniki kroków

| Krok | Co | Wynik (review) |
| --- | --- | --- |
| k0 | Plan etapu, decyzje D1–D12 | OK z uwagami K0-U1…U5 (eskalacja w zdarzeniu, histereza trendu, dni kalendarzowe, pokrycie nauki IF) |
| k1 | Config oceny stanu, `data_diagnostics` | OK; wersja wyników energii bez zmian |
| k2 | Migracja 019 | OK; pełny zestaw 1060 passed / 0 failed |
| k3 | Silnik oceny (funkcje czyste) | OK; K3R-U3 – IF potwierdza dryf, nie wyprzedza |
| k4 | Usługa `analytics`, `replay` | OK; 256 MiB (D9) |
| k5 | Wdrożenie i przebieg wsteczny od 5.09 | wdrożone 2.12 (6 min, bez powrotu); Ostrzeżenie z drgań 20.10, z trendu 19.11, Alarm z trendu 29.11 |
| k6, k6b, k6c | Grafana: „Alarmy”, „Pompa”, poprawki wizualne V1–V4, kolory z progów | przyjęte; zrzuty 01–08, 21 |
| k7a | S1–S4, `sim-fill-gaps.sh`, `mem-anon.sh`, porządki, dokumentacja, kod wymiany łożyska | `e5-k7a-report.md` |
| k7a – zrzuty | 09–11 | przyjęte (`e5-k7a-visual-review.md`, `-2.md`); K7aR-U3 – zdanie w `grafana.md` |
| k7b | Zamknięcie bez wyniku na żywo: K7aR-U1 (restarty bazy testowej), K7aV-U1 (kod 166, „wartość nieznana” w panelach stanu), decyzje, checklista | `e5-k7b-report.md` |
| k7c | Alarm krytyczny na żywo (14.12), liczby kryterium, wymiana łożyska 23.12 (wariant A), migracja 022, zrzuty 12–13c, dokumentacja v6.1 (architekt), checklista ostateczna | `e5-k7c-report.md`; zakończony 23.12.2026 |

## Zrzuty ekranu (docs/images/etap5)

- k6: „Alarmy” 90 dni – otwarte [01](../images/etap5/01-alarmy-90d-otwarte.png) i historia [02](../images/etap5/02-alarmy-90d-historia.png);
  „Pompa” 7 dni – kryterium pkt 2 [03](../images/etap5/03-pompa-7d-kryterium.png), trend do progu [04](../images/etap5/04-pompa-trend-do-progu.png),
  90 dni – odchylenie [05](../images/etap5/05-pompa-90d-odchylenie.png), temperatura i drgania [06](../images/etap5/06-pompa-7d-temperatura-drgania.png).
- k6c: kafelki Przeglądu [07](../images/etap5/07-przeglad-kafelki-po-poprawce.png), jakość – poza pasmem [08](../images/etap5/08-jakosc-poza-pasmem-po-poprawce.png).
- Przegląd wizualny 2 (S3): [21](../images/etap5/21-diagnostyka-wiersze-na-minute-brak-danych.png).
- k7a: „Stan oceny” z datą poziomu [09](../images/etap5/09-pompa-stan-oceny-od-doby.png), trend 90 dni przy zakresie zaznaczonym myszą
  [10](../images/etap5/10-pompa-trend-90d-zakres-bezwzgledny.png), „Wiersze na minutę” przy 7 dniach [11](../images/etap5/11-diagnostyka-wiersze-7d.png).
- k7b: kod 166 przed poprawką [22](../images/etap5/22-diagnostyka-kod-166-zielony-przed.png) (zielony), po poprawce – 14 (Grzegorz).
- k7c: „Alarmy” – Alarm krytyczny [12](../images/etap5/12-alarmy-alarm-krytyczny.png), historia przejść
  [12b](../images/etap5/12b-alarmy-historia-przejsc.png); „Pompa” – Alarm krytyczny [13](../images/etap5/13-pompa-alarm-krytyczny.png),
  prognoza i historia [13b](../images/etap5/13b-pompa-prognoza-i-historia.png), 7 dni z przerwą w danych 16–20.12
  [13c](../images/etap5/13c-pompa-7d-przerwa-w-danych.png) (panele Obroty, Temperatura łożyska, Prąd silnika i Przepływ łączą
  przerwę linią – ulepszenie w `docs/plan.md`).
- Zrzuty 15 i dalej (stan po wymianie łożyska, K7-U4) – **niewykonane**.

## Typowe problemy

- **Zakres bezwzględny wyłącza „czas względny” panelu** (S2/S4, wcześniej K7C-V1 w etapie 3): po zaznaczeniu fragmentu wykresu
  myszą albo z linku z datami Grafana pomija `timeFrom` panelu. Panele „ostatnie 90 dni” mają więc własną oś z danych.
- **Pole X panelu „trend”** bierze `min` / `max` / `axisSoft*` z ustawień domyślnych – granice wartości tylko w nadpisaniach serii (k6b V1).
- **Kafelek zielony mimo wartości** – `color.mode = palette-classic` pomija progi (k6b V2, k6c).
- **„Brak danych” na „Wierszach na minutę”** przy zakresie > 24 h – zamierzone (zapytanie po surowych pomiarach), teraz z opisem.
- **Po wdrożeniu Grafany** – przeładuj kartę **Ctrl+F5**.
- **Miara pamięci:** `docker stats` i `memory.peak` liczą pamięć podręczną plików (Grafana „512/512 MiB” to cache), stąd kryterium `anon`.

## Otwarte kwestie (szkic)

- **K6c-U2:** „Epizody błędu licznika dziś” dla Findera stale pomarańczowe przy chronicznym E2-PLC1 – do rozważenia w etapie 7 (diagnoza RS485).
- **Norma pomp ISO 10816-7** i progi z DTR – dla prawdziwej pompy w etapie 7.
- **Potwierdzanie zdarzeń (`ack`)** – etap 6/7 (wymaga zapisu, Grafana tylko czyta).
- **Nazwa kodu 166 (0xA6)** – do potwierdzenia przez Grzegorza z dokumentacji CODESYS `MB_ErrorCodes`; wpis w tabeli
  `docs/status-codes.md` i w collectorze razem, przy najbliższym restarcie collectora po k7c (K7b-U3).
- **Restarty bazy testowej** (K7aR-U1): segfault rozszerzenia TimescaleDB 2.32.1 w procesie PostgreSQL (dziennik jądra 1.12,
  2.12 ×2), dwa razy w migracji 019 na świeżej bazie testowej; produkcja bez restartu. Decyzja Grzegorza 3.12 – [a] + [b]: log bazy
  testowej z datą przy każdym przebiegu (`2dfd605`), migracje etapu 6 na produkcję po ≥ 3 przebiegach bez segfaultu (`docs/decisions.md`).
- **IF po wymianie łożyska:** 30 dób bez oceny odchylenia (progi i trend działają) – świadomy koszt D12 [b].
- **Po zamknięciu (k7c, `docs/plan.md` – „Ulepszenia po zamknięciu etapów 5 i 6”):** przerwa w danych na „Pompie” łączona linią;
  zdarzenie IF (Informacja z 23.11) otwarte po wymianie łożyska; `sim-fill-gaps.sh` przyjmuje koniec zakresu w przyszłości.

## Warunek zamknięcia

Punkty checklisty sprawdzone przez Claude Code na produkcji i `aip-test` (k7b, k7c), zrzuty 09–13c Grzegorza, liczby kryterium pkt 1
(K7-U5), wymiana łożyska wykonana i sprawdzona (D12 [b]); akceptacja Grzegorza → `docs/plan.md` – etap 5 „Zakończony”.

**Zakończony 23.12.2026** (decyzja Grzegorza 23.12). Niewykonane: zrzuty 15+ po wymianie łożyska, okno wymiany na pulpitach
(pkt 14 – oglądanie), nowy model IF (pkt 11 – po 23.01.2027).
