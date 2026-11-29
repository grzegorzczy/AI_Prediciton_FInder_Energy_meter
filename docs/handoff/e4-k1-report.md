# E4-k1 – raport: config (E3-O1, site.yaml, progi, święta symulatora)

Data: 2026-11-30. Plan: `e4-k0-plan.md` (`bb26079`), review `e4-k0-review.md` (`323b53c`). Produkcja nietknięta (bez wdrożenia –
k4). Bez `sudo`, `.env` nieczytany, do PLC nic nie pisane. Czasy UTC, chyba że „lokalnie”.

## Co powstało

| Część | Pliki | Opis |
| --- | --- | --- |
| **E3-O1** | `services/collector/src/collector/config.py`, `services/ingest/src/ingest/config.py` | sekcja główna: zły typ lub zakres = `ConfigError` z miejscem (port 1–65535, `unit_id` 0–255, `read.count` 1–125 – FC04, czasy > 0 i skończone, `reconnect.max_s ≥ initial_s`, offsety/rejestry całkowite ≥ 0, `map_versions`, `block_base`, `resolution_wh`, `poll_interval_s` także w sekcji `simulator`); tekst „1” to nie liczba; zła struktura (lista zamiast słownika) też `ConfigError`. Poprawny plik daje te same wartości i typy co przed zmianą (test) |
| **`config/site.yaml`** | nowy | strefa `Europe/Warsaw`; zmiany I 06–14 (pn–sob), II 14–22 (pn–pt); przerwy 10:00/15, 13:30/30, 18:00/15; dni wolne 2026–2027 (z 24.12), `holidays_until: 2027-12-31`; taryfa C22a: 6 składników `energy`, `distribution`, `quality`, `res`, `chp`, `capacity` (K0-U3) z polskimi etykietami, harmonogramami i wersjami stawek ze źródłem |
| **Progi (D5)** | `config/devices.yaml` | blok `analytics` przy 5 licznikach – wartości z tabeli planu (Finder `always` 3/3 W; pasteryzator 1300/7500; chłodnia `always` 200/5000; mieszalnik 180/3000; pakowaczka 500/1800; strata idle po 5 min) |
| **Święta symulatora (D6)** | `config/devices.yaml`, `services/simulator/src/simulator/config.py` | dni wolne zakładu **od 24.12.2026** (11.11 jest w historii pompy – historia bez zmian); symulator dopuszcza klucz `analytics` (ignoruje go) |
| **`services/analytics`** | `src/analytics/{errors,calendar,tariff,config}.py`, `requirements.txt` | kalendarz (kategoria minuty `work`/`break`/`off_hours` + zmiana, typ dnia), taryfa (cena minuty = suma składników obowiązujących w jej lokalnym początku, D16: brak stawki → ostatnia znana z `provisional`), ostrzeżenia 30 dni przed końcem stawek i listy świąt (K0-U5), walidator, `python -m analytics.config --check` |
| **Sieć** | `CLAUDE.md`, `docs/ops/jumo-ipc-setup.md` („Sieć”, „Uruchamianie z laptopa”) | dostęp podstawowy `ssh jumo@jumo-ipc` (Tailscale, odcisk ED25519 `SHA256:m0b891WX…+ec` sprawdzony przed pierwszym połączeniem), 192.168.0.215 tylko w sieci stanowiska; zasada „Use Tailscale subnets” wyłączone na laptopie; skutki: Grafana 3000 widoczna w tailnecie (ACL), IPC łączy się z internetem tylko dla koordynacji Tailscale |

## Taryfa – potwierdzenie w źródłach (zasada 7)

| Pozycja | Wynik | Źródło |
| --- | --- | --- |
| C22a składnik zmienny | **0,2758 szczyt / 0,1968 pozaszczyt** – kolumny „Dzienny / Szczytowy” i „Nocny / Pozaszczytowy”; składnik stały 17,52 (jak C21/C22b/C23); C12a 0,2333/0,1762 w tym samym układzie | Taryfa TAURON Dystrybucja 2026 (DRE.WRE.4211.54.8.2025.ASa1), str. 43 |
| Strefy C22a | 12 miesięcy **identycznie jak w `e4-decyzje.md`**, każdy dzień tygodnia | j.w., str. 12 |
| Jakościowa C22a | **0,0331** (styczeń, grupy C21…C22a…O12) → **0,0332 zł/kWh od 1.02.2026** (nN) | j.w., str. 44 (pkt 4 tabeli); komunikat TAURON „Nowa stawka opłaty jakościowej od 1 lutego 2026 r.” (decyzja URE DRE.WPR.4211.1.4.2026.BTS z 16.01.2026) |

Tekst taryfy z pliku PDF (warstwa OCR) odczytany przez dekompresję strumieni – bez narzędzi zewnętrznych.

## Testy (`aip-test`, `tests/analytics tests/config tests/simulator tests/collector tests/ingest`)

- 1. przebieg: **5 failed**, 598 passed – 2 × B1 reviewera (ingest przyjmował „1” jako liczbę), mój błąd w teście skrótu configu
  (próg off > run), **2 testy DST symulatora**: 29.03.2027 to Poniedziałek Wielkanocny – od teraz wolny w kalendarzu symulatora;
  testy przeniesione na wtorek 30.03.2027 (to samo przesunięcie czasu), dla 29.03 sprawdzane „brak zmiany”.
- 2. przebieg: **605 passed, 3 skipped, 0 failed, 1 error** – `test_ingest_e2e` w przygotowaniu bazy: migracja 007 na świeżej bazie
  „could not refresh continuous aggregate energy_ext_1h due to a concurrent refresh” (wyścig ręcznego `refresh` w migracji
  z zadaniem polityki uruchomionym w tle). Ponownie ten plik: **8 passed**. Usterka sprzed k1 (migracji nie ruszałem), na produkcji
  bez skutku (migracje tam już zastosowane); **w k2 (migracja 015) bez ręcznego `refresh` po dodaniu polityki** albo z ponowieniem.
- Nowe testy: ceny godzinowe 25.11.2026 (0,8671 / 1,0865 / 1,2322) i dni wolne (1,0128 / 0,8671, bez opłaty mocowej), suma
  składników = cena, zmiany stawek na granicy (31.01→1.02.2026, 31.12.2026→1.01.2027, 31.03→1.04.2027), D16 (2027 dystrybucja
  tymczasowa), doby 23/25 h (powtórzona 2:00 – pozaszczyt, poza pracą), 17 przypadków kategorii minut (przerwy, sobota, 11.11),
  święta = niezależne wyliczenie (algorytm Wielkanocy), ostrzeżenia 30 dni, 10 błędów bloków `analytics`, 19 błędów `site.yaml`,
  CLI (kod 0 / 2), E3-O1 – 24 przypadki dla collectora i ingestu, symulator: próbki do 23.12.2026 bez zmian, 24.12 wolne.

## Reviewer (K0-U2: collector i ingest)

1 blokująca – B1: `_positive` w ingeście przyjmował tekst („1”, „100”) → poprawione (tylko `int`/`float`), plus przypadki sekcji
`simulator`. Drobne, poprawione: martwy parametr i walidacja `default` w harmonogramie, `labels` tylko w strefach taryfy, data
z godziną odrzucana, testy zmian stawek dokładnie na granicach i powtórzonej godzinie 2:00, test siatki bezpieczeństwa (metryki
jako lista), opis Tailscale (Grafana w tailnecie, internet). Wyjaśnione bez zmiany: siatka bezpieczeństwa może ukryć błąd w kodzie
parsera jako błąd configu (komunikat zawiera `repr` wyjątku); `known_until` liczy też wersje `provisional` (minuty i tak mają
flagę); brak kontroli `read.start + count ≤ 65536` (bez znaczenia dla mapy). **Do k4:** nowa lista świąt zmienia klucz pamięci sum
dobowych symulatora – pierwszy start po wdrożeniu przelicza sumy od kotwicy (dłuższy start, WARNING/INFO w logu).

## Produkcja (odczyty, 30.11 ok. 00:0x lokalnie)

| Pomiar | Wynik |
| --- | --- |
| `uptime` | 1 dzień 10:47 (od restartu k7b 28.11) |
| Dane real od 29.11 22:00 lokalnie (21:00 UTC) | **121/121 minut, każda sekunda z wierszami, brak przerwy > 3 s** (`link_status`); 3 minuty po 1 140 wierszy = 12 s błędu RS485 (12 × 15) – nie luka. **Bez nowego okna `data_windows`** – IPC działał cały czas, przerwała się droga dostępu laptopa |
| `tailscaled` | `MemoryCurrent` 20 942 848 B = **20 MiB** (Tailscale 1.104.7, `--accept-routes=false --accept-dns=false`, trasa domyślna `enp2s0`) |
| E2-PLC1 (K0-D3) | 29.11 lokalnie: **360 s błędów = 0,417 % doby** (< 1 %) |

## Dalej

k2 – migracja 015 (rola `app_analytics`, `energy_state_1m`, `energy_daily`, `tariffs`, `machine_states`, funkcje K6-U4). Czekam na
review i „ok”.
