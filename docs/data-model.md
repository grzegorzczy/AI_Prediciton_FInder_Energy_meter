# Model danych (projekt wstępny)

**Status: propozycja do zatwierdzenia na początku etapu 2.** Nazwy tabel, kompresja
i retencja pochodzą z ustaleń projektu. Kolumny i typy to propozycja: mogą się
zmienić, gdy powstanie `docs/modbus-map.md` i `docs/decisions.md`.

## Zasady

- Jedna wąska tabela pomiarów: wiersz = jedna wartość jednej metryki w chwili.
  Nowa metryka nie wymaga zmiany schematu.
- Czas zawsze `TIMESTAMPTZ` w UTC; strefa Europe/Warsaw tylko w prezentacji.
- Źródło każdej wartości: `real` (PLC) albo `sim` (symulator).
- Urządzenia definiuje `config/devices.yaml`; tabela `devices` jest jego odbiciem
  synchronizowanym przy starcie, a nie miejscem ręcznej edycji.
- Role w bazie: `app_writer` (ingest), `app_analytics` (usługa analytics, etap 4: odczyt danych źródłowych, zapis
  tylko do tabel analityki), `app_reader` (Grafana; tylko SELECT, `statement_timeout`; **bez `chat_log`**) oraz od etapu 6
  (migracja 021, D6) role czatu: `app_chat` (narzędzia – SELECT na ich tabelach i funkcjach), `app_chat_sql` (ścieżka SQL –
  SELECT tylko na widokach `chat_*`) i `app_chat_log` (INSERT do `chat_log`). Role czatu: 5 s na zapytanie, mały limit
  połączeń, NOLOGIN bez hasła w `.env`.

## Zgodność z MQTT

Temat `zaklad/linia/urzadzenie/metryka` → `device_id` = `urzadzenie`,
`metric` = `metryka`; `zaklad` i `linia` są atrybutami urządzenia w `devices`.
Ładunek `{ts, value, unit, source}` → kolumny `time, value, unit, source`.

## Tabele

### `devices`

| Kolumna | Typ | Opis |
| --- | --- | --- |
| device_id | TEXT PK | np. `meter-01`, `p-101` |
| name | TEXT | nazwa po polsku |
| site | TEXT | zakład |
| line | TEXT | linia |
| kind | TEXT | `energy_meter`, `pump`, … |
| source | TEXT | `real` / `sim` |
| enabled | BOOLEAN | |
| meta | JSONB | dodatkowe atrybuty z configu |

Zakład i linia są **na urządzenie** (E3-k1): prawdziwy sprzęt (PLC `plc-01`, Finder) ma `zaklad1/linia1` z sekcji głównej
`config/devices.yaml`, urządzenia symulatora (`sim_*`, `source = sim`) – `zaklad1/linia2` z sekcji `simulator`. Ingest przyjmuje
wiadomość tylko wtedy, gdy zakład i linia z tematu są zakładem i linią tego urządzenia, a `source` w ładunku jest źródłem
urządzenia; dane sim nie trafią więc pod prawdziwe urządzenie ani odwrotnie.

Klucze `meta` (wpisuje ingest z configu; brak wartości = brak klucza):

| Klucz | Urządzenia | Znaczenie |
| --- | --- | --- |
| `poll_interval_s` | liczniki, pompa | okres próbek [s]; widoki energii liczą z niego energię i pokrycie |
| `energy_resolution_wh`, `reactive_resolution_varh` | liczniki | rozdzielczość stanu licznika energii [Wh], [varh] |
| `phases` | liczniki | **1 – Finder (jednofazowy: U1, I1); 3 – liczniki symulatora (trójfazowe)**. U liczników trójfazowych `voltage` to napięcie fazowe, `current` prąd jednej fazy przy obciążeniu symetrycznym, a moce i energia są sumą trzech faz. Etap 4 nie może tych dwóch rodzajów mieszać (np. liczyć mocy z U × I bez uwzględnienia `phases`). |
| `rated_kw` | urządzenia sim | parametr symulacji: moc znamionowa maszyny (liczniki) albo moc silnika pompy; **dla pompy to nie jest moc pobierana** – pompa nie publikuje `active_power` (K0-D9) |
| `profile`, `block_base`, `serial` | Finder | profil rejestrów i numer seryjny z PLC |
| `map_versions` | PLC | akceptowane wersje mapy Modbus |

### Metryki urządzeń symulatora (E3-k2)

Wartości liczy biblioteka `services/simulator` jako deterministyczną funkcję chwili, ziarna i configu (`config/devices.yaml`,
sekcja `simulator`); to **dane modelu, nie pomiary**. Na żywo co 1 s (k3), historia w k5.

| Urządzenia | Metryka | Jednostka | Uwagi |
| --- | --- | --- | --- |
| liczniki sim (`energy_meter`, trójfazowe) | `active_power`, `reactive_power`, `voltage`, `current`, `power_factor`, `energy_import_wh` | `W`, `var`, `V`, `A`, –, `Wh` | `voltage` fazowe, `current` jednej fazy (I = S / 3U); Q > 0 (odbiorniki indukcyjne) |
| pompa (`pump`) | `vibration_rms`, `bearing_temperature`, `motor_current`, `flow`, `speed` | `mm/s`, `°C`, `A`, `m³/h`, `rpm` | bez `active_power` (K0-D9) |

- **Licznik `energy_import_wh` to całka modelu** od kotwicy `meter_anchor` i `energy_start_wh`, kwantowana do
  100 Wh: rośnie także wtedy, gdy próbek nie publikowano (jak prawdziwy licznik przy przerwie komunikacji), więc po przerwie
  przyrost licznika może być większy niż całka z zapisanych próbek.
- **Termostat (pasteryzator):** w fazie wyłączonej grzałki w czasie pracy obowiązuje `p_idle_kw` (pompy obiegowe i sterowanie
  pracują, K2-U6); doba robocza ok. 192 kWh.
- **Pompa:** pracuje przez całą zmianę, także w przerwach (cyrkulacja procesowa), stoi poza zmianami: wtedy `speed`, `flow`,
  `motor_current` = 0, a `vibration_rms` to tło ok. 0,1 mm/s – analityka trendu drgań ma brać tylko próbki z `speed > 0`
  (znacznik pracy w `pump_1m`, k4). Prąd silnika rośnie z degradacją o 5 % przy końcu krzywej (K2-U4).
- **Degradacja pompy:** postęp x = (t − `bearing_installed_at`) / 120 dni, czyli x = 0 w chwili montażu łożyska; przy wdrożeniu
  montaż = wdrożenie − 84 dni (x = 0,70 „teraz”). Po końcu krzywej (x > 1) wartości zostają jak dla x = 1 (WARNING raz w logu).
  **Wymiana łożyska** = nowa `bearing_installed_at` (x = 0) i okno `sim_reset` w `data_windows`; liczniki energii mają osobną,
  stałą kotwicę `meter_anchor` i się nie cofają (K2R-D1, K2R-D2).
  `vibration_end_mm_s` to koniec zakresu modelu, **nie próg alarmowy** (progi: etap 5).

### Agregat pompy `pump_1m` i widok `pump_1m_calc` (migracja 012, E3-k4)

Wiaderko 1 min na urządzenie, tylko minuty z metrykami pompy. Kolumny ustalone na stałe (K4-U5; dodatki = osobny agregat):

| Kolumny | Jednostka | Znaczenie |
| --- | --- | --- |
| `vibration_n/_sum/_min/_max` | mm/s | drgania RMS (`vibration_rms`) |
| `bearing_temperature_n/_sum/_min/_max` | °C | temperatura łożyska |
| `motor_current_n/_sum/_min/_max` | A | prąd silnika |
| `flow_n/_sum/_min/_max` | m³/h | przepływ |
| `speed_n/_sum/_min/_max` | rpm | obroty |
| `run_n` | liczba próbek | **znacznik pracy:** próbki obrotów > 0 w minucie |

Widok `pump_1m_calc`: średnie (`*_avg` = sum / n), `vibration_n`, `speed_n`, `run_n`, `run_share = run_n / speed_n` i **`running` = `speed_n > 0 AND run_n = speed_n`** (K4-D2): minuta pracy to minuta, w której wszystkie próbki obrotów są > 0; minuty postoju i częściowe (start i koniec zmiany) nie są minutami pracy. Trend drgań (etap 5) liczy tylko minuty pracy. **Liczność (K4-U4):** na żywo minuta ma ok. 60 próbek, w historii (k5) 1 próbkę; minuta z jedną próbką (np. pierwsza po restarcie symulatora) też ma `running = true` – etap 5 może wymagać minimum `speed_n` (np. ≥ 30 dla danych na żywo).
Polityki: odświeżanie 7 dni / 1 min / co 1 min, `materialized_only = false`, kompresja po 14 dniach (`segmentby = device_id`), **retencja 1 rok**. Historia starsza niż okno odświeżania wymaga ręcznego `CALL refresh_continuous_aggregate('pump_1m', od, do)` (k5). **Historia symulatora (E3-k5):** wgrywana narzędziem `simulator.backfill` przez MQTT (QoS 1) i ingest, jak dane na żywo (`source = sim`); liczniki 1 próbka/s, pompa 1 próbka/min; po wgraniu ręczne odświeżenie `energy_1m`, `energy_ext_1m`, `energy_1h`, `energy_ext_1h`, `pump_1m` dla zakresu historii (procedura w `docs/ops/jumo-ipc-setup.md`).

### `measurements` (hypertable)

| Kolumna | Typ | Opis |
| --- | --- | --- |
| time | TIMESTAMPTZ | znacznik czasu z ładunku |
| device_id | TEXT FK → devices | |
| metric | TEXT | np. `voltage`, `active_power`, `energy_import` |
| value | DOUBLE PRECISION | |
| unit | TEXT | `V`, `W`, `Wh`, `mm/s`, … |
| source | TEXT | `real` / `sim` |

- Klucz unikalny: `(device_id, metric, time)` – chroni przed duplikatami po ponowieniu.
- Hypertable po `time`, kawałki 1 dzień.
- Kompresja po 1 dniu, `segmentby = device_id, metric`.
- Retencja 90 dni (surowe dane). Agregaty trzymane dłużej: `energy_1m` 1 rok, `energy_1h` bez limitu (tabela wyżej).

### Agregaty ciągłe energii (migracja `002_energy_aggregates.sql`, krok k6)

Agregaty przechowują **wyłącznie wartości addytywne lub odtwarzalne** (liczności, sumy, minima, maksima, pierwsza i ostatnia
wartość), bo tylko takie można poprawnie złożyć w agregat godzinny. Wartości pochodne liczą widoki (niżej).

| Agregat | Okno | Źródło | Zawartość |
| --- | --- | --- | --- |
| `energy_1m` | 1 min | `measurements` | dla każdej metryki: liczność `*_n` (sekundy z pomiarem) i suma `*_sum`; dla mocy czynnej, napięcia i prądu także `*_min`, `*_max`; stan liczników energii `import_first/last/min/max` i `export_first/last/min/max` (Wh); `meter_error_seconds` (sekundy z `meter_status` ≠ 0) i `meter_status_n` |
| `energy_1h` | 1 h | `energy_1m` (agregat hierarchiczny) | te same kolumny, złożone z minutowych (sumy sum, minima z minimów, `first`/`last` z wiaderek) |
| `pump_1m` | 1 min | `measurements` | migracja `012_pump_aggregates.sql` (E3-k4): pompy, opis niżej |

- `plc-01` (tylko `link_status`) nie tworzy wierszy; agregaty obejmują metryki licznika wymienione w migracji.
- **Luki są normalnym stanem danych** (epizody, awarie, zaniki zasilania): nie ma interpolacji, a brak próbek widać w `*_n` i `coverage`.
- Tryb czasu rzeczywistego (`materialized_only = false`): zapytania widzą też bieżące, jeszcze niezmaterializowane wiaderko.
- Wiaderka są w UTC; tylko widok dobowy używa doby lokalnej `Europe/Warsaw` (stała do etapu 4).

| Obiekt | Odświeżanie (okno / opóźnienie końca / okres) | Kompresja | Retencja |
| --- | --- | --- | --- |
| `measurements` | n/d | po 1 dobie | 90 dni |
| `energy_1m` | 7 dni / 1 min / 1 min | po 14 dniach (`segmentby = device_id`) | 1 rok |
| `energy_1h` | 30 dni / 1 h / 15 min | po 60 dniach (`segmentby = device_id`) | bez limitu |

Okna odświeżania są krótsze niż retencja surowych danych (90 dni), więc usunięcie starych surowych kawałków nie kasuje
zmaterializowanych wiaderek; kompresja następuje po oknie odświeżania. Dane wpisane z odległej przeszłości (starsze niż okno)
polityka nie odświeży: po wypełnieniu historii (etap 3) trzeba ręcznie wywołać `CALL refresh_continuous_aggregate('energy_1m', NULL, NULL)`,
a potem to samo dla `energy_1h` (opis w `docs/ops/jumo-ipc-setup.md`).

### Agregaty jakości i energii biernej (migracja `007_energy_ext_aggregates.sql`, E2-PLC2)

Osobne agregaty obok `energy_1m` i `energy_1h` (te bez zmian), żeby nie usuwać i nie odtwarzać istniejących: agregatu ciągłego nie da się rozszerzyć o kolumny.

| Agregat | Okno | Zawartość |
| --- | --- | --- |
| `energy_ext_1m` | 1 min | z `measurements`: dla `thd_voltage`, `thd_current`, `phase_angle`, `meter_temperature` liczność `*_n`, suma `*_sum`, `*_min`, `*_max`; `phase_cos_sum` (suma cos kąta, daje dokładną średnią cos φ); `run_time_first/_last/_min/_max`; stany liczników energii biernej `counter_pos_*` (n2, Q > 0) i `counter_neg_*` (n4, Q < 0); **całka mocy biernej** `reactive_power_n`, `reactive_pos_sum`, `reactive_neg_sum` (suma Q z podziałem na znak, od początku zapisu `reactive_power`, także sprzed mapy v2) |
| `energy_ext_1h` | 1 h | te same kolumny, złożone z minutowych (hierarchia); `first`/`last` z `FILTER` po kolumnie nie-NULL, bo `first()` bierze najwcześniejszy wiersz także wtedy, gdy ma NULL |

Polityki jak dla `energy_1m`/`energy_1h` (odświeżanie 7 dni/1 min i 30 dni/15 min, kompresja po 14 i 60 dniach, retencja 1 rok i bez limitu, czas rzeczywisty).
**`energy_1h` odtworzony migracją 009 (25.11.2026):** `first(import_first, bucket)` i `last(...)` (oraz dla `export_*`) mają teraz `FILTER (WHERE kolumna IS NOT NULL)`; w migracji 002 godzina, w której pierwsza lub ostatnia minuta nie miała energii (np. cała minuta błędu licznika), dostawała `import_first/last` = NULL. Widoki `energy_1h_calc` i `energy_daily_check` odtworzone z identycznymi definicjami.
Dla okresu sprzed mapy v2 kolumny metryk v2 to NULL (liczności 0): **brak danych, nie zero**. Widok `reactive_1h_calc` (migracja `008`, **usunięty migracją 018 w E4-k6** – dziś funkcja `reactive_1h_calc_range`, te same kolumny): przyrost liczników n2 i n4 względem poprzedniego
wiaderka z odczytem (`LAG`, reset, `pos_gap_before` i `neg_gap_before`), całka mocy biernej w varh (`reactive_pos_integral_varh`, `reactive_neg_integral_varh` jako moduł),
`coverage`, `bucket_complete`, rozdzielczość `resolution_varh` (100 varh) i okres próbkowania z `devices.meta`. Nazwy n2 i n4 wg znaku mocy biernej, nie kierunku przepływu (`docs/modbus-map.md`).
**Ostrzeżenie:** na roku danych `reactive_1h_calc` trwa ok. 20 s (limit `app_reader` 10 s; przyczyny nie ustalono), dlatego został zastąpiony funkcją z zakresem czasu (K6-U4) i usunięty (018); panele Grafany czytają `energy_ext_1h` wprost i liczą przyrost z zapasem 3 dni.

### Widoki pochodne energii (migracja `003_energy_views.sql`)

`energy_1m_calc` i `energy_1h_calc` (urządzenie x wiaderko), `energy_daily_check` (urządzenie x doba lokalna). `energy_1m_calc` usunięty
migracją 018 (E4-k6) – zastępuje go funkcja `energy_1m_calc_range` (te same kolumny i wzory, opis niżej).
Okres próbkowania i rozdzielczość licznika **nie są stałymi w SQL**: pochodzą z `devices.meta` (`poll_interval_s`, `energy_resolution_wh`;
ingest synchronizuje je z `config/devices.yaml`). Brak wartości daje NULL, a nie domysł.

| Kolumna | Znaczenie |
| --- | --- |
| `*_avg` | suma / liczność (NULL przy zerowej liczności) |
| `energy_integral_wh` | `active_power_sum x poll_interval_s / 3600`: energia z obecnych próbek, bez interpolacji przez luki |
| `coverage` | `LEAST(1, active_power_n x poll_interval_s / długość_okna_s)`: jaka część okna ma pomiar mocy |
| `bucket_complete` | okno już się zakończyło (`bucket + okno <= now()`); **bieżące wiaderko ma `coverage` < 1 z natury**, więc ta kolumna odróżnia „trwa” od „brak danych” |
| `energy_import_delta_wh`, `energy_export_delta_wh` | przyrost licznika względem poprzedniego wiaderka **z odczytem licznika** (`LAG`, bez toolkitu); przy resecie (`*_last` mniejsze od poprzedniego) przyrost = `*_last` i flaga `import_reset` / `export_reset`; pierwsze wiaderko: `last - first` |
| `gap_before` | odstęp od poprzedniego wiaderka z odczytem licznika większy niż okno: przyrost obejmuje czas, którego całka nie widzi |
| `meter_error_seconds`, `meter_error_share` | sekundy ze `meter_status` ≠ 0 i ich udział w sekundach ze statusem |

**Brak pokrycia nie jest błędem licznika.** `meter_error_seconds` liczy tylko sekundy, w których licznik **opublikował** status ≠ 0.
Gdy PLC jest niedostępny (`link_status` ≠ 0), licznik nie publikuje statusu, więc te sekundy nie są błędem licznika, tylko spadkiem `coverage`.
Awarię łącza z PLC widać w metryce `link_status` urządzenia `plc-01`.

`energy_daily_check`: porównanie całki mocy z przyrostem licznika wzorcowego w dobie lokalnej `Europe/Warsaw`
(`integral_wh`, `coverage` z uwzględnieniem długości doby przy zmianie czasu: 23 lub 25 godzin, `counter_delta_wh`,
`integral_extrapolated_wh` = całka / pokrycie, NULL przy pokryciu poniżej 0,5, `diff_wh`, `day_complete`, `gap_before_count`).
Licznik zmienia stan co `resolution_wh` (100 Wh), a obciążenie ok. 7 W to ok. 170 Wh na dobę, więc przyrost dobowy to 1-2 kroki:
pierwszą miarą zgodności jest **`within_resolution`** (|`diff_wh`| nie większa niż jeden krok licznika), a **`deviation_pct`**
jest podawana tylko gdy przyrost ma co najmniej 5 kroków licznika (inaczej NULL). Rejestry o większej rozdzielczości (30462-30485)
zostają na etap 4, przed wyborem źródła kosztów.

Wydajność widoków (`LAG` nad całym agregatem): wynik `EXPLAIN ANALYZE` na prawdziwych danych jest w raporcie `docs/handoff/e2-k6-report.md`.

### `data_windows` (migracja `004_data_windows.sql`, k7)

Okna testów i przerw w danych: adnotacje na wykresach Grafany i wykluczenia w analityce.

| Kolumna | Typ | Opis |
| --- | --- | --- |
| id | BIGSERIAL PK | |
| start_time, end_time | TIMESTAMPTZ | granice okna (`end_time >= start_time`) |
| kind | TEXT | rodzaj, małe litery, cyfry i `_` (np. `power_outage`, `rs485_break`, `deploy`, `calm_window`) |
| description | TEXT | opis po polsku |
| exclude_from_analytics | BOOLEAN | `TRUE` dla przerw i zakłóceń; `FALSE` tylko dla okna referencyjnego (`calm_window`), które nie jest przerwą |

Tabela jest tylko do odczytu dla aplikacji (`app_reader` ma `SELECT`, `app_writer` nic); wpisy dodaje wyłącznie `migrate`: każde nowe okno to nowa migracja z `INSERT`.

### Analityka energii (migracja `015_analytics.sql`, E4-k2)

Liczy i zapisuje usługa `analytics` (rola `app_analytics`: odczyt `measurements`, `devices`, `data_windows`, agregatów energii;
zapis **tylko** do trzech tabel niżej; `statement_timeout` 120 s, `CONNECTION LIMIT` 5; bez `APP_ANALYTICS_PASSWORD` rola istnieje
bez logowania). `app_reader` (Grafana, czat) – `SELECT`. Zasada: brak danych ≠ zero ≠ postój (e4-decyzje.md).

**`energy_state_1m`** (hypertable, chunk 7 dni, kompresja po 14 dniach, retencja 1 rok) – minuta × urządzenie, pełna siatka minut
od pierwszej próbki urządzenia (minuta bez próbek też ma wiersz). Klucz `(device_id, bucket)`, zapis idempotentny (upsert).

| Kolumna | Typ | Opis |
| --- | --- | --- |
| bucket | TIMESTAMPTZ | początek minuty (UTC) |
| device_id | TEXT FK | |
| local_day | DATE | doba lokalna (Europe/Warsaw) początku minuty – doby 23/25 h |
| state | TEXT | `off` / `idle` / `run` / `no_data` (pokrycie < 0,5 ⇔ `no_data` – wymuszone `CHECK`) |
| time_category, shift | TEXT | `work` / `break` / `off_hours` i nazwa zmiany z `config/site.yaml` |
| day_type | TEXT | `workday` / `saturday` / `sunday_holiday` |
| zone | TEXT | strefa taryfy (`peak` / `offpeak`) |
| samples, coverage | INTEGER, DOUBLE | próbki mocy czynnej i pokrycie minuty |
| meter_error_s, gap_s | DOUBLE | sekundy braku: błąd RS485 (`meter_status ≠ 0`) / brak próbki (PLC offline, collector, symulator) |
| power_avg_w, energy_wh | DOUBLE NULL | średnia i całka mocy z obecnych próbek; brak próbek = NULL (`CHECK`) |
| idle_waste | BOOLEAN | bieg jałowy w czasie pracy dłuższy niż `idle_waste_after_min` |
| price_zl_kwh, price_components, price_provisional | DOUBLE, JSONB, BOOLEAN | cena = suma składników (klucze `energy`, `distribution`, `quality`, `res`, `chp`, `capacity`); tymczasowa przy braku stawki |
| cost_zl | DOUBLE NULL | koszt zmienny energii netto |
| config_version, computed_at | TEXT, TIMESTAMPTZ | skrót progów i configu zakładu; czas obliczenia |

**`energy_daily`** (bez retencji) – doba lokalna × urządzenie: długość doby (82 800 / 86 400 / 90 000 s), pokrycie = sekundy z próbką /
długość doby, `meter_error_s`, `gap_s`, energia i koszt **zmierzone** oraz **szacunek z uzupełnieniem** (tylko przy pokryciu ≥ 0,5,
`CHECK`), minuty / energia / koszt wg stanu, koszt wg składnika (JSONB), bieg jałowy (min, Wh, zł), poza pracą: czuwanie (`off`)
i „zostawione” (`idle`/`run`), moc bazowa (mediana `off_hours`, tylko urządzenia `shifts`), `price_provisional`, `config_version`.

**`tariffs`** – odbicie taryfy z `config/site.yaml` (składnik × wersja × strefa: `component`, `label`, `valid_from`, `valid_to`,
`zone`, `zone_label`, `rate_zl_kwh`, `provisional`, `source`, `config_version`). Synchronizuje usługa przy starcie; źródłem prawdy jest
config. Zastępuje szkic z etapu 0 (`name`, `schedule` JSONB) – taryfa ma składniki z własnymi harmonogramami i wersjami (D8).

**`machine_states(p_from, p_to, p_device DEFAULT NULL)`** – funkcja (nie tabela, D2): przedziały kolejnych minut tego samego stanu
z `energy_state_1m` (`device_id`, `state`, `start_time`, `end_time`, `minutes`), przycięte do zakresu. Progi stanu są w
`config/devices.yaml` (blok `analytics`), wersję configu niesie `config_version` minut.

**K6-U4 – `energy_1m_calc_range(p_from, p_to, p_device DEFAULT NULL)`, `reactive_1h_calc_range(…)`** – te same kolumny i wzory co
widoki `energy_1m_calc` i `reactive_1h_calc`, ale `LAG` liczony tylko w zakresie (z zapasem do ostatniego wiaderka z odczytem
licznika przed `p_from`). Widoki usunięte migracją **018** (E4-k6, 1.12.2026) po sprawdzeniu, że nic od nich nie zależy; zgodność
funkcji z dawną definicją widoków sprawdza test (widoki tymczasowe z definicji 003 i 008).

### `anomaly_scores` (migracja 019, etap 5)

Odchylenie od stanu zdrowego (Isolation Forest) **na minutę oceny** × urządzenie (odpowiedź 2 review E5-k0; wcześniej planowane
okno 10 min). Tylko minuty do oceny (D3: praca, bez 30 min od startu, bez braków danych) – brak wiersza = minuta nie oceniana,
nigdy „zdrowa”. Hypertable, kompresja po 14 dniach, retencja 1 rok.

**Reguły minut do oceny** (E5-k3, review k3): start pracy = przejście z postoju albo z minuty częściowej do pracy; od startu
pomijamy `warmup_skip_min` (30 min). Luka w danych (brak wiersza albo brak próbek obrotów) nie jest startem, **ale luka dłuższa
niż rozgrzewanie (> 31 min) liczy się jak nowy start** – ukryty postój ≥ 30 min schładza łożysko (τ nagrzewania 25 min); koszt:
do 30 min mniej oceny po długiej awarii toru danych. Wynik IF tylko przy pełnym oknie mediany (15 minut oceny tej samej pracy).

| Kolumna | Typ | Opis |
| --- | --- | --- |
| bucket | TIMESTAMPTZ | początek minuty (UTC); PK z `device_id` |
| device_id | TEXT | FK `devices` |
| model_version | TEXT | `anomaly_models.model_version` |
| score | DOUBLE PRECISION | `score_samples` – niżej = dalej od stanu zdrowego |
| threshold | DOUBLE PRECISION | próg modelu: kwantyl **0,005** `score_samples` okresu nauki (99,5 % minut nauki ma wynik wyższy; w configu `quantile: 0.995`) |
| is_outside | BOOLEAN | `score < threshold` (CHECK) |
| features | JSONB | cechy minuty (mediana krocząca 15 min pracy – odpowiedź 4) |
| source | TEXT | `live` / `replay` (przebieg wsteczny) |

### `anomaly_models` (019)

Metadane modelu IF; **modelu nie zapisujemy w pliku** – nauka deterministyczna przy starcie z okna nauki (odpowiedź 3).
`model_version` = skrót cech, okna nauki (ze strefą czasu), parametrów lasu i progu, bloku `evaluation` oraz wersji
scikit-learn i numpy (K1R-U4, W2 review k3); PK `(device_id, model_version)`, FK z
`anomaly_scores`; usługa tylko dopisuje (nowa wersja = nowy wiersz). Kolumny: zakres nauki `[train_from, train_to)`,
`train_minutes`, `expected_minutes` (K0-U4: pokrycie < 90 % – IF wyłączony), `features`, `quantile`, `threshold`, `n_estimators`,
`random_state`, `sklearn_version`, `config_version`.
Gdy okno nauki jeszcze trwa (np. po wymianie łożyska nowe `train_from`, D12 [b]) – usługa nie uczy modelu (także przy
wystarczającym pokryciu), w `events` jedno zdarzenie `model_unavailable` z poziomem Informacja i `details.reason = window_open`,
`train_from`, `train_to` (K7-U3); zaraz po końcu okna uczy model sama i zamyka zdarzenie (`model_trained`). Zmiana przyczyny
albo okna – stare zdarzenie zamknięte (`reason_changed`), nowe otwarte.

### `trend_daily` (019)

**Szacowana liczba dni (kalendarzowych) do przekroczenia progu** z przedziałem, na dobę lokalną × urządzenie × wielkość (D4,
odpowiedź 1). PK `(device_id, metric, local_day)`.

| Kolumna | Opis |
| --- | --- |
| metric, target | wielkość (`vibration`) i próg (np. 4,5 mm/s) |
| day_median, eval_minutes | mediana doby z minut do oceny, ich liczba (NULL / 0: doba bez pracy) |
| window_from, window_days | okno: ostatnie 14 dób pracy, **nie wcześniej niż `trend_from`** – pierwsza pełna doba lokalna po `bearing_installed_at` (D12 [b], E5-k7a: po wymianie łożyska doby starego łożyska nie wchodzą do dopasowania; przez pierwsze 7 dób pracy `no_trend` / `too_few_days`) |
| slope_per_day, r2, fitted | dopasowanie `ln(mediana)` liniowo |
| days_to_target, days_lower, days_upper | wynik i przedział 80 % (bootstrap reszt); `days_lower` – pesymistycznie (Alarm D6), zawsze skończona i ≥ 0 (CHECK `trend_daily_lower`, K2R-U2); `days_upper` = `Infinity`, gdy część losowań nie ma wzrostu (przedział otwarty z góry) |
| interval_floor_applied | przedział poszerzony do ± max(10 % liczby dni, 1 doba) (P5) |
| interval_clamped | przedział domknięty do wyniku dopasowania – percentyle bootstrapu go nie zawierały (K2R-U4) |
| status, reason | `ok` (liczba dni z przedziałem); `no_trend` z powodem `slope` / `too_few_days` / `weak_fit` – bez liczb; `target_reached` – mediana doby już ≥ progu (prognoza straciła sens) – bez liczb (CHECK) |
| source | `live` / `replay` |

### `events` (019)

Zdarzenia z cyklem życia (D6, D7). **Jedno otwarte zdarzenie na urządzenie × rodzaj** (indeks unikalny częściowy); eskalacja
(np. drgania 1,8 → 4,5 mm/s) w tym samym wierszu – `severity` = najwyższy osiągnięty poziom, przejścia w `details.transitions`
(K0-U1). Zamknięcie z histerezą (D7; trend – K0-U2), powód w `details.close_reason`. Pochodzenie w kolumnie `source`
(`live` / `replay`, odpowiedź 7). **Przebieg wsteczny liczy zakres od nowa** (W1 review k2, wariant a): usuwa wiersze zakresu
w `anomaly_scores`, `trend_daily`, `events` (obu pochodzeń) i wstawia wyliczone – indeks „jedno otwarte” obejmuje oba pochodzenia.
Warunki (K2R-U1, E5-k4): odmowa, gdy w zakresie są wiersze `live` (nadpisanie tylko z `--overwrite-live`, liczba w logu); zawsze
odmowa przy zdarzeniu z `acknowledged_at` i przy zdarzeniu trwającym w chwili `--from`. Zdarzenie otwarte przez przebieg wsteczny
„do dziś” pętla aktualizuje i zamyka w tym samym wierszu (`source` zostaje `replay` = pochodzenie otwarcia). Pierwszy start
usługi bez stanu nadrabia historię sam: minuty starsze niż godzina mają `source = replay`.
Progi diagnostyki danych (D10): **od 5 min** bez danych z PLC, **od 30 min** biegu jałowego w pracy, błędy licznika > 1 % pełnej
doby (86 400 s, także w dobie trwającej – K3R-U1).

| Kolumna | Typ | Opis |
| --- | --- | --- |
| id | BIGSERIAL PK | |
| device_id | TEXT | FK `devices` |
| category | TEXT | `machine` (stan maszyny) / `data` (stan toru danych, D10) – błąd komunikacji nigdy nie jest `machine` (CHECK) |
| kind | TEXT | `vibration`, `temperature`, `trend`, `anomaly` (machine); `model_unavailable`, `plc_offline`, `meter_errors`, `idle_waste` (data) |
| severity | TEXT | `info` / `warning` / `alarm` / `critical` |
| opened_at, updated_at, closed_at | TIMESTAMPTZ | `closed_at` NULL = otwarte |
| value_worst, threshold, unit | | najgorsza wartość i próg najwyższego poziomu |
| message | TEXT | po polsku („szacowana liczba dni (kalendarzowych) do przekroczenia progu”, „odchylenie od stanu zdrowego”) |
| details | JSONB | np. dni do progu z przedziałem, `transitions`, `close_reason`, `cause` (`link_status` / `no_rows` – K1R-U3) |
| acknowledged_at | TIMESTAMPTZ NULL | potwierdzenie – etap 6/7 |
| source | TEXT | `live` / `replay` |
| config_version | TEXT | wersja configu oceny stanu |

### `condition_state` (019, E5-k4)

Tabela techniczna usługi (jak `data_windows` – poza listą tabel w CLAUDE.md): stan śledzenia na urządzenie × `tracker`
(rodzaj zdarzenia albo `pump_minutes` – znacznik przetworzonych minut pompy). Kolumny: `last` (ISO: ostatnia przetworzona minuta
albo doba), `streak` i `streak_since` (ciąg w toku – np. 40 z 60 minut poza progiem IF), `note` (np. przyczyna braku danych z PLC),
`updated_at`. Po restarcie usługa odtwarza stan z tej tabeli i z otwartych zdarzeń – ponowne przetworzenie zapasu minut nie
dubluje zdarzeń i nie podwaja liczników (W4, W5 review k3). Przebieg wsteczny kasuje stan i liczy od nowa.

### `chat_log` (migracja 021, E6-k2)

Dziennik czatu (D11). Hypertable po `time` (porcje 30 dni), **retencja 1 rok** (P12). Zapis wyłącznie rolą `app_chat_log` (czyta tylko kolumny `id`, `time` – RETURNING);
`app_reader` (Grafana) go nie czyta (decyzja 5.12 – `migrate.py` cofa ogólny GRANT przy każdym starcie). Klucz `(time, id)`.

| Kolumna | Typ | Opis |
| --- | --- | --- |
| id | BIGSERIAL | numer wpisu |
| time | TIMESTAMPTZ | chwila pytania |
| session_id | TEXT | rozmowa (karta przeglądarki) |
| question | TEXT | pytanie |
| provider | TEXT | `ollama` / dostawca chmurowy (`gemini`) |
| model | TEXT | |
| path | TEXT | `tool` / `sql` (także SQL odrzucony przez walidator); NULL – dopytanie, odmowa (CHECK: `status = ok` ⇒ jest `path`) |
| tool_or_sql | TEXT | narzędzie albo SQL |
| tool_args | JSONB | parametry narzędzia |
| period_from, period_to | TIMESTAMPTZ | zakres danych odpowiedzi |
| result_rows | INTEGER | |
| answer | TEXT | |
| confidence | TEXT | `high` (narzędzie) / `medium` (SQL) |
| status | TEXT | `ok` / `clarify` / `refused` / `error` / `timeout` |
| error | TEXT | |
| prompt_tokens, output_tokens | INTEGER | |
| sent_to_cloud | BOOLEAN | zasada twarda 5 |
| cloud_payload | JSONB | dokładna treść wysłana do chmury; CHECK: `sent_to_cloud` ⇔ `cloud_payload` to niepusty obiekt JSON |
| latency_ms | INTEGER | |
| app_version | TEXT | |

### Widoki `chat_*` (migracja 021, E6-k2)

Jedyne relacje widoczne dla ścieżki SQL (`app_chat_sql`, D5). Działają z prawami właściciela – rola nie ma dostępu do tabel
bazowych. Czas lokalny (Europe/Warsaw) w kolumnach `*_local` (timestamp bez strefy), energia w kWh, każda kolumna ma `COMMENT`
po polsku (opis idzie do promptu jako schemat).

| Widok | Źródło | Uwagi |
| --- | --- | --- |
| `chat_devices` | `devices` | bez `meta` |
| `chat_energy_minute` | `energy_state_1m` | `minute_utc` (filtr po indeksie) i `minute_local`; retencja 1 rok |
| `chat_energy_daily` | `energy_daily` | `day_hours` 23/24/25; minuty stanów z JSONB rozpisane na `run_min`, `idle_min`, `off_min`, `no_data_min` |
| `chat_events` | `events` | `opened_local`, `closed_local`, `is_open` |
| `chat_pump_minute` | `pump_1m_calc` | średnie i maksima minuty, `running` |
| `chat_trend_daily` | `trend_daily` | szacowana liczba dni (kalendarzowych) do przekroczenia progu z przedziałem (zasada 8) |
| `chat_data_windows` | `data_windows` | czas lokalny |
| `chat_tariffs` | `tariffs` | stawki z datami obowiązywania i znacznikiem „tymczasowe” (L9) |

## Ustalenia z etapu 2

- Energia jest zapisywana jako stan licznika (Wh, mantysa x 10^wykładnik); przyrosty liczą widoki (`LAG`), a nie collector.
- Retencja agregatów: `energy_1h` bez limitu, `energy_1m` 1 rok (migracja 002).
- Zmierzony rozmiar po dobie pracy i rozmiary agregatów: raport `docs/handoff/e2-k6-report.md`.
