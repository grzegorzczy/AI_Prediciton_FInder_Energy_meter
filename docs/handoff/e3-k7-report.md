# E3-k7 – raport: nocne wgrywanie historii, zrzuty końcowe, okna k7

Data: 2026-11-29. Produkcja `~/ai-predykcja` na `e7b36f4` (strażnik K7-U1), migracja 014 w tym kroku.
Bez `sudo` po mojej stronie, `.env` nieczytany, smartWARE nietknięty, do PLC nic nie pisane. Czasy w UTC (lokalnie +1 h).
Wcześniej: część A `e3-k7a-report.md`, restart IPC + R-1 + pilotaż `e3-k7b-pilot.md`, przegląd wizualny `e3-k7-visual-review.md` (OK).

## Noc 28/29.11 – przebieg

Kolejność: `git pull` (→ `e7b36f4`), wstrzymanie kompresji (`alter_job(1000, scheduled => false)`, zadanie 18:53 nie
przeszło), pomiar „przed”, potem łańcuch `~/aip-k7/night-chain.sh`: liczniki → pompa, każde pod `backfill-guard.sh`.

| Krok | Zakres (czas modelu) | Czas | Wynik |
| --- | --- | --- | --- |
| Liczniki | 13.11 23:00 – 27.11 12:42 (pilotaż dał 27.11–28.11) | 17:11:15 – 22:23:33 (5 h 12 min) | 28 140 480 wiad., 1 502/s, 0 pominiętych minut, `EXIT=0` |
| Pompa | 04.09 22:00 – 28.11 12:42 | 22:23:46 – 22:30:38 (7 min) | 609 210 wiad., 1 480/s, `EXIT=0` |
| Odświeżenie agregatów | 04.09 22:00 – 28.11 13:00, hierarchia 1m → 1h → `pump_1m` | 22:36:12 – 22:46:03 | `energy_1m` 3:38, `energy_ext_1m` 3:09, `energy_1h` „already up-to-date”*, `energy_ext_1h` 0,5 s, `pump_1m` 3:03 |
| `--fill-gaps` liczniki / pompa | jak wyżej, do 12:43 | 22:46 – 22:50 | brakujących minut urządzeń **0 / 0**, wysłano 0 |
| Wznowienie kompresji | `scheduled => true`, sprawdzone `t` | 22:50:44 – 22:53:5x | `Success`, 84/86 chunków |

\* Polityka `energy_1h` (okno 30 dni) ruszyła sama o 22:40:09, tuż po `energy_1m`, i zebrała unieważnienia; kontrola:
`energy_1h` 96 kubełków/dobę (4 liczniki × 24), `energy_1m` 5 760/dobę od 14.11; `pump_1m` 1 440/dobę przez 84 doby.

**Strażnik K7-U1:** 1 860 próbek, **bez zatrzymania**, `guard.err` pusty. Najgorsze wartości: real 17,0/s (jedna próbka,
próg wymaga > 60 s), opóźnienie real 4,5 s, szacowana kolejka 6 979 (próg 20 000), `aip-ingest` 27 % limitu,
potrzeba dysku 16 G → 0 G przy 867 G wolnych. Kompresja po obu krokach zostawiona wstrzymana (kod 0), wznowiona ręcznie po odświeżeniu.

## Dane w czasie wgrywania

- **Real** (okno pomiaru 17:11:00–22:31:00, 19 200 s): 19 200/19 200 sekund z wierszami, **żadnej luki > 3 s**; 382 320 wierszy (pełne 384 000 − 1 680).
  Brakujące 1 680 = 112 sekund z 5 zamiast 20 wierszy: to stany **COMM_ERROR licznika Finder** (RS485 PLC–licznik,
  kody 0xA1 RESPONSE_TIMEOUT → 0xA2 RESPONSE_CRC_FAIL, po 1–2 s) – collector publikuje wtedy tylko diagnostykę
  i `link_status`, zgodnie z mapą. Seria zaczęła się **17:05:24, przed startem wgrywania** (17:11), 96 s w 17:xx,
  po 8 s w 18:xx i 19:xx, potem żadnej. Tło: 96–463 s/dobę takich stanów od 23.11 (28.11: 458 s). Wniosek: zjawisko
  łącza RS485, nie obciążenia IPC – bez okna w `data_windows` (stan jest w `meter_status`). Przyczyny sprzętowej nie
  zgaduję (zasada 7) – do decyzji, czy badamy w k8.
- **Sim na żywo** (to samo okno): 556 800 wierszy = 29/s × 19 200 s – **0 odrzuconych** (K5R-D2, jak w pilotażu).

## Baza i dysk

| | Przed (28.11 17:0x) | Po wgraniu i odświeżeniu | Po kompresji | Teraz (29.11 02:2x) |
| --- | --- | --- | --- | --- |
| Rozmiar bazy | 1 074 MB | 6 715 MB | 1 659 MB | 1 752 MB |
| Chunki `measurements` skompresowane | 4/6 | 4/86 | 84/86 | 84/87 |
| Wolne miejsce `/` | 868 G | – | 866 G | 867 G |

Historia w `measurements`: ok. 5,6 GB nieskompresowana → ok. 0,59 GB po kompresji (ok. 10×, z rozmiarów bazy w tabeli); 80 chunków w ok. 3 min.

## Pamięć (cgroup v2, od startu kontenerów 28.11 12:41)

| Kontener | `memory.peak` | Limit | Teraz (anon) | OOM |
| --- | --- | --- | --- | --- |
| `aip-timescaledb` | 1 536 MiB | 1 536 MiB | 51 MiB (plik 1 385 MiB) | 0 |
| `aip-grafana` | **367 MiB (72 %)** | 512 MiB | 152 MiB | 0 |
| `aip-ingest` | 37 MiB | 128 MiB | 26 MiB | 0 |
| `aip-collector` | 34 MiB | 128 MiB | 23 MiB | 0 |
| `aip-simulator` | 33 MiB | 128 MiB | 22 MiB | 0 |
| `aip-mosquitto` | 7 MiB | 64 MiB | 1 MiB | 0 |

- **K7B-D3 (Grafana):** szczyt 367 MiB = 72 % < 80 % – **bez decyzji o limicie w k8**. Szczyt nie wzrósł przy otwarciu
  „Floty” 14 d i „Pompy” 90 d o ok. 03:00 lokalnie (był już 367 MiB o 22:36 UTC) – oba pulpity czytają agregaty.
- **K7B-D2 (TimescaleDB):** przy limicie przez pamięć podręczną plików; anon 14–51 MiB, 0 OOM.
- Host: używane 1,6 GB z 15,7 GB, dostępne 13,2 GB (w tym `aip-test` w czasie testów).

## Monitor sieci – doba 28.11 00:53 → 29.11 00:53 lokalnie (K7-D1)

| Pomiar | Wynik |
| --- | --- |
| Próbki | 1 439/1 440; brak jednej minuty 13:14 lokalnie = restart IPC (zaplanowany) |
| Łącze `enp2s0` | `carrier=1` i `speed=100` we wszystkich próbkach; zdarzenia „Link is” tylko 13:15:01 (3, start po restarcie) |
| Adres / brama | 192.168.0.215/24 i MAC bramy `b0:b3:69:78:e3:62` bez zmian |
| Ping brama / PLC | **0 utraconych** z 4 317 / 4 317; RTT śr. 0,97 / 1,39 ms, maks. 1,46 / 2,03 ms |

Doba bez strat i bez zdarzeń łącza poza restartem – kryterium A spełnione także w części B (noc wgrywania w środku doby).
Monitor (cron) działa dalej; pliki starsze niż 14 dni usuwa sam.

## Migracja 014 (`data_windows`) – `612a71e` + poprawka testów

| `kind` | Od – do (UTC, 28.11) | `exclude_from_analytics` | Źródło granic |
| --- | --- | --- | --- |
| `ipc_reboot` | 12:13:31.156 – 12:14:13.195 (42 s) | TRUE | baza, raport e3-k7b |
| `deploy` | 12:41:00.159 – 12:41:16.358 (16 s) | TRUE | baza, raport e3-k7b |
| `sim_backfill` | 12:43:32.234 – 13:06:42.886 (pilotaż + `--fill-gaps`) | FALSE | log narzędzia |
| `sim_backfill` | 17:11:15.805 – 22:30:38.144 (noc) | FALSE | log narzędzia |

`sim_backfill` = adnotacja obciążenia komputera w czasie ściennym (szablon w `jumo-ipc-setup.md`, K4-U3). Krótki
`--fill-gaps` 22:46–22:50 nie wysłał nic – bez okna. Test: liczba okien 15 → 19, nowy test granic 014, test restartu
z 011 bierze teraz najstarsze okno `ipc_reboot` (dwa wiersze tego rodzaju). **Na produkcji 014 jeszcze niewdrożona**
– wejdzie przy następnym `docker compose up` (migrator), polecenie w checkliście k8 albo na „ok”.

## Testy i przegląd

- `tests/db tests/grafana` na `aip-test` (worktree `~/ai-predykcja-dev`, treść `612a71e` przez `git am`):
  **239 passed, 23 skipped, 1 failed** (10 min 8 s) – `test_seed_windows_are_present_and_consistent` z listą 15 okien
  (wyłapał też reviewer). Poprawka `741e373`; ponownie `test_data_windows.py` + `test_migrations.py`: **20 passed**.
- Reviewer: 1 blokujące (powyższy test), 1 ważne (hash commitu w raporcie – na IPC `git am` daje inny hash, tu podane
  lokalne `612a71e`/`741e373`), 4 drobne (asercja `sim_backfill` na własny wiersz testu, okno pomiaru 19 200 s,
  jednolite 96–463 s/dobę, współczynnik kompresji ok. 10×) – wszystkie poprawione. Bez uwag: granice i `exclude` w 014,
  stare migracje nietknięte, testy migracji liczą pliki, zgodność z CLAUDE.md.

## Do decyzji / k8

1. Wdrożenie 014 na produkcji (`git pull --ff-only && docker compose up -d migrate`, potem kontrola `schema_migrations` = 14) – kiedy?
2. Stany COMM_ERROR Findera (RS485, 96–463 s/dobę) – czy badać (okablowanie, terminacja, parametry RTU w PLC), czy
   tylko obserwować w panelu świeżości? Sprzętu nie zgaduję.
3. W1, W2 z przeglądu wizualnego – generator w k8; brakujące zrzuty (`$device`, telefon) po W1/W2.

Pliki na IPC: `~/aip-k7/night-chain.log`, `guard.log` (1 860 próbek), `night-meters.log`, `night-pump.log`,
`refresh.log`, `fill-night.log`, `pilot-mon.log` (zatrzymany 22:54 UTC).
