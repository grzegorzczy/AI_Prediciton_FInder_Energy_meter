# Etap 3 – symulator: flota liczników real/sim i pompa P-101 z degradacją łożyska

Stan: **ZAKOŃCZONY 29.11.2026** – checklista zaakceptowana przez Grzegorza. Punkty 1–12 sprawdził Claude Code na produkcji (29.11), widoki Grafany potwierdzone zrzutami Grzegorza; punkt 13 – pełny zestaw testów na `aip-test`. Dokumentacja: `AI_Predykcja_dokumentacja_v3.docx`.
Plan i przebieg: `docs/handoff/e3-k0-plan.md` … `e3-k8b-report-review.md`. Eksploatacja: [`docs/ops/jumo-ipc-setup.md`](../ops/jumo-ipc-setup.md),
Grafana: [`docs/grafana.md`](../grafana.md), model danych: [`docs/data-model.md`](../data-model.md).

## Cel i „gotowe, gdy” (docs/plan.md)

| Cel | Gotowe, gdy | Stan |
| --- | --- | --- |
| 4 wirtualne liczniki i pompa P-101 z degradacją łożyska, w tym samym torze co dane prawdziwe | **Flota 5 urządzeń ze źródłem real/sim; rosnące wibracje pompy** | **Spełnione** – „Flota”: Finder (real) + 4 liczniki „(SYMULACJA)” (zrzuty 10–12, 35); drgania pompy 1,10 → 3,18 mm/s w 13 tygodniach (punkt 7, zrzuty 14, 16) |

## Co powstało

Symulator (`services/simulator`) publikuje do tego samego Mosquitto co collector, w osobnej linii `zaklad1/linia2`
(konto MQTT `simulator`, ACL: tylko `zaklad1/linia2/+/+`; collector tylko `linia1`), ładunek `source: "sim"`.
Model czysto funkcyjny f(czas, ziarno, config): powtarzalny, idempotentny; parametry w `config/devices.yaml` (sekcja `simulator`).

- **Liczniki** (Pasteryzator, Chłodnia, Mieszalnik, Pakowaczka): trójfazowe, kalendarz zmian (pn–pt 06–22, sob. 06–14),
  6 metryk (P, Q, U, I, PF, energia; S3), kotwica liczników 13.11 23:00 UTC, rozdzielczość 100 Wh jak Finder.
- **Pompa P-101**: obroty, prąd, przepływ, drgania RMS, temperatura łożyska; krzywa zużycia łożyska od montażu
  04.09 22:00 UTC (dziś x ≈ 0,70), nagrzewanie i stygnięcie, minuty pracy tylko w zmianach.
- **Historia** (`simulator-tools`, `python -m simulator.backfill`): liczniki 14 dni co 1 s, pompa 84 doby co 1 min, przez
  MQTT z kontrolą przepływu; `--fill-gaps` uzupełnia brakujące minuty. Wgrana 28.11 w nocy pod strażnikiem K7-U1.
- **Baza:** migracje 012 (`pump_1m`, `pump_1m_calc`), 013–014 (okna `data_windows`); ingest przyjmuje sim tylko z linii symulatora.
- **Grafana:** „Flota” i „Pompa” (nowe), dashboardy etapu 2 rozpoznają liczniki sim (W3). Generator czyta `config/devices.yaml`.
- **Ops:** strażnik nocnego wgrywania (`docs/ops/backfill-guard.sh`), monitor sieci IPC (`~/aip-net`, cron co minutę).

## Konwencje

Polecenia wykonujesz na IPC (`ssh jumo@192.168.0.215`, potem `cd ~/ai-predykcja`). SQL: `docker exec aip-timescaledb psql -U postgres -d energy -c "<SQL>"`
(bez hasła, przez gniazdo w kontenerze; bez dotykania `.env`). Grafana: `http://192.168.0.215:3000`.

## Checklista akceptacji

| # | Krok (polecenie) | Oczekiwane | Stan (sprawdzone 29.11) |
| --- | --- | --- | --- |
| 1 | `docker compose ps` | `aip-mosquitto`, `aip-timescaledb`, `aip-ingest`, `aip-collector`, `aip-simulator`, `aip-grafana` = Up (healthy) | OK: 6 × Up (healthy) |
| 2 | `SELECT device_id, kind, source, enabled FROM devices ORDER BY source, device_id` | 2 real (`finder_7m24_1`, `plc-01`), 5 sim (4 liczniki + `sim_pump_p101`), wszystkie `enabled` | OK: 7 wierszy |
| 3 | `SELECT source, round(count(*) / 600.0, 1) FROM measurements WHERE time > now() - interval '10 minutes' GROUP BY 1` | real **20**, sim **29** wierszy/s (real 5/s w sekundach błędu RS485, E2-PLC1) | OK: 20,0 / 29,0 |
| 4 | `SELECT count(*), max(version) FROM schema_migrations` | 14, 14 | OK |
| 5 | `SELECT kind, start_time, end_time FROM data_windows ORDER BY start_time` | 19 okien, w tym z 28.11: `ipc_reboot`, `deploy`, 2 × `sim_backfill` | OK: 19 |
| 6 | `SELECT min(n), max(n), count(*) FROM (SELECT count(*) n FROM pump_1m WHERE bucket >= '2026-09-05' AND bucket < '2026-11-29' GROUP BY date_trunc('day', bucket)) d` | 1440, 1440, 85 – pełne doby historii pompy | OK |
| 7 | `SELECT date_trunc('week', bucket)::date, round(avg(vibration_avg)::numeric, 2) FROM pump_1m_calc WHERE running GROUP BY 1 ORDER BY 1` | drgania z minut pracy rosną tydzień do tygodnia | OK: 1,10 → 1,14 → … → 2,80 → 3,18 mm/s |
| 8 | `SELECT job_id, scheduled FROM timescaledb_information.jobs WHERE hypertable_name = 'measurements' AND proc_name = 'policy_compression'` | `1000`, `t` (wznowiona po nocy wgrywania) | OK |
| 9 | `docker stats --no-stream` | każdy kontener poniżej limitu; Grafana szczyt ≤ 80 % | OK (k7): Grafana 367/512 MiB (72 %), TimescaleDB 0 OOM, ingest 37/128 MiB |
| 10 | Grafana → „Flota”, 24 h i 14 dni | 5 liczników, Finder „pomiar”, 4 „SYMULACJA”; tabela bez przewijania; energia z rytmem tygodniowym | OK: zrzuty 10–13, 35 |
| 11 | Grafana → „Pompa”, 90 dni, 24 h, 6 h postoju | trend drgań 90 dni rośnie; postój bez drgań, osie w skali roboczej, „Brak minut pracy w zakresie” | OK: zrzuty 14–19, 36–37 |
| 12 | Grafana → „Przegląd” i „Licznik na żywo” dla Findera i licznika sim; „Jakość energii” – lista | Finder bez zmian; sim „Aktualne (SYMULACJA)”, PLC „nie dotyczy”, „Nie symulowane”; Jakość tylko Finder | OK: zrzuty 24–33 |
| 13 | Pełny zestaw testów (wynik w raporcie k8c, uruchamiam ja na `aip-test`) | 0 failed, w tym `tests/collector/test_no_write.py` i testy ACL | OK (29.11, `485a30e`, z `AIP_SLOW_PANELS=1`): **770 passed, 6 skipped, 0 failed** w 37 min 35 s; pominięte = 6 pomiarów wydajności (`tests/run-perf.sh`, wykonane w k5/k7b) |

## Wyniki kroków

| Krok | Co | Wynik (review) |
| --- | --- | --- |
| k0 | Plan etapu, decyzje K0-D1…D9 | OK z uwagami: historia 14 dni liczników / 84 doby pompy, linia `linia2`, `pump_1m`, sim bez `meter_status` |
| k1 | Config symulatora, ingest: zakład/linia na urządzenie | OK; sekcja główna tylko `real` (K1-D1), ACL w k3 (K1-D2), walidacja sekcji głównej odłożona (E3-O1) |
| k2 | Modele liczników i pompy | OK; osobne kotwice liczników i montażu łożyska (K2R-D1/D2), pamięć sum dobowych (K2R-D3) |
| k3 | Usługa na żywo, konto MQTT i ACL | OK z uwagami |
| k4 | Ingest dla sim (osobne limity kolejki), `pump_1m` | OK; dane real nie czekają na sim (K4R-D1) |
| k5 | Wgrywanie historii, `--fill-gaps` | OK; porcje 7 200 wiadomości z czekaniem na bazę (zaległość ≤ 3 888 wobec kolejki 80 000) |
| k6, k6b | Dashboardy „Flota” i „Pompa”, poprawki V1–V6 | OK; testy 756/0, panele ≤ 0,25 s, Grafana `slow` 140/140 |
| k7a | Przerwa sieci 27.11 (E3-NET) | OK: IPC nie stracił sieci (luka real 13 s przy przełożeniu kabla), przerwała się droga dostępu laptopa |
| k7b | Restart IPC, wdrożenie R-1, pilotaż 1 doby | OK: produkcja 17 s po starcie, 0 odrzuconych sim na żywo, ok. 400 MB/dobę liczników |
| k7 | Noc wgrywania pod strażnikiem, agregaty, kompresja | OK: 28,1 mln + 0,6 mln wiadomości, strażnik bez stopu, `--fill-gaps` 0, baza 6 715 → 1 659 MB, monitor sieci 24 h bez strat |
| k8a | Migracja 014, W1, W2 | OK: tabela floty bez przewijania, skale pompy z configu (drgania 7,5 mm/s, K8A-D1) |
| k8b | W3 – dashboardy etapu 2 dla sim | OK: Finder bez zmian (odcisk zapytań i test wyników), sim z czytelnymi stanami |
| k8c | Pełny zestaw testów, ta checklista | 770 passed, 6 skipped (wydajność), 0 failed; reviewer niepotrzebny – bez zmian kodu (review k8b) |

## Najważniejsze decyzje

| Id | Decyzja |
| --- | --- |
| K0-D1, K0-D2 | Historia: liczniki 1 s × 14 dni, pompa 1 min × 84 doby (mieści się w retencji 90 dni) |
| K0-D3, K1-D2 | Symulator w `zaklad1/linia2`, ACL rozdziela zapis collectora i symulatora |
| K0-D6, K0-D7 | Sim bez `meter_status`; „Flota” = 5 liczników, stan = świeżość danych |
| K0-D9 | Pompa bez `active_power` w etapie 3 |
| K2R-D1, K2R-D2 | Osobne kotwice: liczniki `meter_anchor` (nigdy nie zmieniać), łożysko `bearing_installed_at`; wymiana łożyska = nowa data + okno `sim_reset` |
| K4R-D1 | Osobne limity sim w kolejce i paczce ingestu – dane real nigdy nie czekają |
| K5R-D1 | `simulator-tools` tylko na czas wgrywania (jednorazowa zgoda na sumę limitów) |
| K7-U1, K7-U2 | Nocne wgrywanie pod strażnikiem; kompresja wstrzymana tylko na tę noc, wznawiana przy każdym przerwaniu |
| K7B-D2, K7B-D3 | TimescaleDB przy limicie przez pamięć podręczną plików – akceptowane; Grafana obserwowana (72 %, bez zmiany limitu) |
| K7R-D2 | Błędy RS485 Findera to E2-PLC1 – bez okien `data_windows`, diagnoza przed etapem 4 |
| K8A-D1 | Skala drgań 7,5 mm/s (reguła: parametr modelu zaokrąglony w górę) |
| 29.11 (Grzegorz) | Widoku na telefonie nie testujemy w etapie 3 – testy mobilne, gdy aplikacja będzie gotowa |

## Zrzuty ekranu (docs/images/etap3)

- Demo k6 (dane testowe): [01](../images/etap3/01-demo-k6-pompa-90d.png), [20](../images/etap3/20-demo-k6-flota-24h.png), [21](../images/etap3/21-demo-k6-flota-7d.png), [22](../images/etap3/22-demo-k6-pompa-24h.png), [23](../images/etap3/23-demo-k6-pompa-6h.png).
- Produkcja po wgraniu historii (29.11 ok. 03:00): Flota [10](../images/etap3/10-prod-flota-24h-tabela.png), [11](../images/etap3/11-prod-flota-24h-energia.png), [12](../images/etap3/12-prod-flota-14d.png), [13](../images/etap3/13-prod-flota-24h-opis-panelu.png); Pompa [14](../images/etap3/14-prod-pompa-90d.png), [15](../images/etap3/15-prod-pompa-90d-parametry.png), [16](../images/etap3/16-prod-pompa-24h-trend90d.png), [17](../images/etap3/17-prod-pompa-24h-parametry.png), [18](../images/etap3/18-prod-pompa-6h-postoj.png), [19](../images/etap3/19-prod-pompa-6h-postoj-parametry.png).
- Produkcja po W1–W3 (29.11 ok. 13:05): lista `$device` [24](../images/etap3/24-prod-przeglad-lista-device.png); Finder [25](../images/etap3/25-prod-przeglad-finder.png), [27](../images/etap3/27-prod-na-zywo-finder.png), [28](../images/etap3/28-prod-na-zywo-finder-wykresy-1.png), [29](../images/etap3/29-prod-na-zywo-finder-wykresy-2.png); sim [26](../images/etap3/26-prod-przeglad-sim-mieszalnik.png), [30](../images/etap3/30-prod-przeglad-sim-pasteryzator.png), [31](../images/etap3/31-prod-na-zywo-sim-nie-symulowane.png), [32](../images/etap3/32-prod-na-zywo-sim-wykresy.png); Jakość [33](../images/etap3/33-prod-jakosc-lista-tylko-real.png), [34](../images/etap3/34-prod-jakosc-zakres-8s.png) (zakres 8 s – „Brak danych” poprawnie); Flota [35](../images/etap3/35-prod-flota-tabela-5-wierszy.png); Pompa [36](../images/etap3/36-prod-pompa-6h-postoj.png), [37](../images/etap3/37-prod-pompa-6h-postoj-skale.png).

## Otwarte kwestie (nie blokują zamknięcia etapu 3)

- **E2-PLC1 – błędy RS485 Findera** (0xA1 timeout → 0xA2 CRC, seriami; 96–463 s/dobę od 23.11): diagnoza (przewód,
  terminacja, ustawienia RTU w PLC) jako osobny krok **przed etapem 4**, na sprzęcie z Grzegorzem (K7R-D2).
- **E3-O1 – walidacja sekcji głównej configu** (typy i zakresy, `ConfigError` zamiast `ValueError`): początek etapu 4.
- **Monitor sieci** (`~/aip-net`, cron, log 14 dni) zostaje na stałe (K7-D1); docelowo metryka w bazie (etap 7).
  Tymczasowy `~/aip-monitor` (etap 3) wyłączony 29.11.
- **Aktualizacje automatyczne:** `unattended-upgrades` włączone, bez restartu komputera; 26.11 restart NetworkManagera
  bez skutku dla danych. Pakiety Dockera trzymane (`apt-mark hold`). Decyzja o ewentualnym wyłączeniu – Grzegorz.
- **Testy widoku na telefonie** – gdy aplikacja będzie gotowa (decyzja 29.11).
- Pusty wykres „Licznika na żywo” ma wspólny tekst „Brak danych (mapa v1) albo wielkość nie symulowana” (W3; `noValue`
  nie zależy od urządzenia).

## Warunek zamknięcia

Spełniony 29.11.2026: punkty 1–12 sprawdzone na produkcji (Claude Code; Grafana – zrzuty Grzegorza), punkt 13 – 770 passed,
0 failed; akceptacja Grzegorza. `docs/plan.md` – etap 3 „Zakończony”; dokumentacja Word v3 (architekt). Tymczasowy monitor
`~/aip-monitor` wyłączony 29.11 (cron usunięty, logi zostają); monitor sieci `~/aip-net` działa dalej.
