-- 021_chat: czat AI (etap 6, E6-k2) – dziennik chat_log, widoki chat_* dla ścieżki SQL, uprawnienia ról czatu
-- (e6-decyzje.md D5, D6, D11; e6-k0-plan.md k2, L9; decyzja 5.12: chat_log niewidoczny dla app_reader).
-- Role app_chat, app_chat_sql, app_chat_log tworzy i synchronizuje migrate.py (przed migracjami; NOLOGIN bez hasła w .env,
-- statement_timeout 5 s, CONNECTION LIMIT, default_transaction_read_only). Tu tylko obiekty i uprawnienia.
--   app_chat      – narzędzia T1–T11: SELECT na tabelach i funkcjach narzędzi (+ widoki chat_*); bez zapisu.
--   app_chat_sql  – ścieżka SQL: SELECT wyłącznie na widokach chat_* (druga linia obrony za walidatorem, D5).
--   app_chat_log  – jedyny zapis czatu: INSERT na chat_log i SELECT tylko kolumn id, time (RETURNING); treści nie czyta
--                   (historia rozmowy jest w karcie przeglądarki, D10).
-- Widoki chat_*: czas lokalny (Europe/Warsaw) w kolumnach *_local (timestamp bez strefy), energia w kWh, COMMENT po polsku na
-- każdej kolumnie (opis idzie do promptu jako schemat, D5). Widoki działają z prawami właściciela – app_chat_sql nie potrzebuje
-- i nie dostaje dostępu do tabel bazowych.
-- Transakcyjna. Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja (suma kontrolna).

-- Dziennik czatu (D11, data-model.md). Hypertable po czasie: retencja 1 rok (P12) przez politykę TimescaleDB.
-- Zasada twarda 5: każde użycie chmury = sent_to_cloud i dokładna treść wysłana (cloud_payload) – CHECK wiąże jedno z drugim.
CREATE TABLE chat_log (
    id            BIGSERIAL        NOT NULL,
    time          TIMESTAMPTZ      NOT NULL DEFAULT now(),
    session_id    TEXT             NOT NULL CHECK (length(session_id) BETWEEN 1 AND 64),
    question      TEXT             NOT NULL,
    provider      TEXT             NOT NULL CHECK (provider ~ '^[a-z0-9_]+$'),
    model         TEXT,
    path          TEXT             CHECK (path IN ('tool', 'sql')),
    tool_or_sql   TEXT,
    tool_args     JSONB,
    period_from   TIMESTAMPTZ,
    period_to     TIMESTAMPTZ,
    result_rows   INTEGER          CHECK (result_rows >= 0),
    answer        TEXT,
    confidence    TEXT             CHECK (confidence IN ('high', 'medium')),
    status        TEXT             NOT NULL CHECK (status IN ('ok', 'clarify', 'refused', 'error', 'timeout')),
    error         TEXT,
    prompt_tokens INTEGER          CHECK (prompt_tokens >= 0),
    output_tokens INTEGER          CHECK (output_tokens >= 0),
    sent_to_cloud BOOLEAN          NOT NULL DEFAULT FALSE,
    cloud_payload JSONB,
    latency_ms    INTEGER          CHECK (latency_ms >= 0),
    app_version   TEXT             NOT NULL,
    PRIMARY KEY (time, id),
    CONSTRAINT chat_log_cloud CHECK (sent_to_cloud = (cloud_payload IS NOT NULL)
                                     AND (cloud_payload IS NULL OR (jsonb_typeof(cloud_payload) = 'object'
                                                                    AND cloud_payload <> '{}'::jsonb))),
    CONSTRAINT chat_log_period CHECK (period_to IS NULL OR period_from IS NULL OR period_to >= period_from),
    CONSTRAINT chat_log_path CHECK (status <> 'ok' OR path IS NOT NULL)   -- odpowiedź z danych zawsze z drogą; błąd też może ją mieć
);
SELECT create_hypertable('chat_log', 'time', chunk_time_interval => INTERVAL '30 days');
SELECT add_retention_policy('chat_log', INTERVAL '365 days');
COMMENT ON TABLE chat_log IS 'Etap 6: dziennik czatu AI – pytanie, wybrane narzędzie lub SQL, odpowiedź, użycie chmury (zasada 5).';
COMMENT ON COLUMN chat_log.id IS 'Numer wpisu.';
COMMENT ON COLUMN chat_log.time IS 'Chwila pytania (UTC).';
COMMENT ON COLUMN chat_log.session_id IS 'Identyfikator rozmowy (karta przeglądarki).';
COMMENT ON COLUMN chat_log.question IS 'Pytanie użytkownika.';
COMMENT ON COLUMN chat_log.provider IS 'Dostawca modelu: ollama (lokalny) albo dostawca chmurowy (np. gemini).';
COMMENT ON COLUMN chat_log.model IS 'Nazwa modelu.';
COMMENT ON COLUMN chat_log.path IS 'Ścieżka: tool (narzędzie) albo sql (SELECT od modelu – także odrzucony przez walidator); NULL – bez próby odpowiedzi z danych (dopytanie, odmowa).';
COMMENT ON COLUMN chat_log.tool_or_sql IS 'Użyte narzędzie albo tekst zapytania SQL.';
COMMENT ON COLUMN chat_log.tool_args IS 'Parametry narzędzia (JSON).';
COMMENT ON COLUMN chat_log.period_from IS 'Początek zakresu danych odpowiedzi (UTC).';
COMMENT ON COLUMN chat_log.period_to IS 'Koniec zakresu danych odpowiedzi (UTC, wyłącznie).';
COMMENT ON COLUMN chat_log.result_rows IS 'Liczba wierszy wyniku.';
COMMENT ON COLUMN chat_log.answer IS 'Odpowiedź pokazana użytkownikowi.';
COMMENT ON COLUMN chat_log.confidence IS 'Pewność: high (narzędzie) albo medium (zwalidowany SQL).';
COMMENT ON COLUMN chat_log.status IS 'Wynik: ok, clarify (dopytanie), refused (odmowa), error (błąd), timeout (przekroczony czas).';
COMMENT ON COLUMN chat_log.error IS 'Treść błędu (bez danych wrażliwych).';
COMMENT ON COLUMN chat_log.prompt_tokens IS 'Liczba tokenów wejścia modelu.';
COMMENT ON COLUMN chat_log.output_tokens IS 'Liczba tokenów wyjścia modelu.';
COMMENT ON COLUMN chat_log.sent_to_cloud IS 'Czy pytanie poszło do modelu w chmurze (zasada 5).';
COMMENT ON COLUMN chat_log.cloud_payload IS 'Dokładna treść wysłana do chmury (JSON); NULL – bez chmury.';
COMMENT ON COLUMN chat_log.latency_ms IS 'Czas odpowiedzi [ms].';
COMMENT ON COLUMN chat_log.app_version IS 'Wersja usługi czatu.';

-- Urządzenia (zasada 3: z config/devices.yaml przez ingest).
CREATE VIEW chat_devices AS
SELECT device_id, name, kind, source, site, line, enabled
FROM devices;
COMMENT ON VIEW chat_devices IS 'Urządzenia: liczniki energii (prawdziwy i symulowane), PLC i pompa.';
COMMENT ON COLUMN chat_devices.device_id IS 'Identyfikator urządzenia (klucz w innych widokach chat_*).';
COMMENT ON COLUMN chat_devices.name IS 'Nazwa urządzenia po polsku.';
COMMENT ON COLUMN chat_devices.kind IS 'Rodzaj: energy_meter (licznik energii), pump (pompa), plc (sterownik).';
COMMENT ON COLUMN chat_devices.source IS 'Źródło danych: real (prawdziwe z PLC) albo sim (symulacja).';
COMMENT ON COLUMN chat_devices.site IS 'Zakład.';
COMMENT ON COLUMN chat_devices.line IS 'Linia produkcyjna.';
COMMENT ON COLUMN chat_devices.enabled IS 'Czy urządzenie jest włączone w konfiguracji.';

-- Minuta × urządzenie (energy_state_1m, etap 4). minute_utc zostaje do filtrowania po indeksie (szybko); minute_local do opisu.
CREATE VIEW chat_energy_minute AS
SELECT s.device_id,
       s.bucket                                        AS minute_utc,
       s.bucket AT TIME ZONE 'Europe/Warsaw'           AS minute_local,
       s.local_day,
       s.state,
       s.time_category,
       s.shift,
       s.day_type,
       s.zone,
       s.power_avg_w,
       s.energy_wh / 1000.0                            AS energy_kwh,
       s.cost_zl,
       s.price_zl_kwh,
       s.price_provisional,
       s.idle_waste,
       s.coverage,
       s.meter_error_s,
       s.gap_s
FROM energy_state_1m s;
COMMENT ON VIEW chat_energy_minute IS 'Energia, koszt i stan maszyny na minutę i urządzenie (liczniki energii; retencja 1 rok).';
COMMENT ON COLUMN chat_energy_minute.device_id IS 'Identyfikator urządzenia (chat_devices).';
COMMENT ON COLUMN chat_energy_minute.minute_utc IS 'Początek minuty w UTC – filtruj zakres po tej kolumnie (szybko).';
COMMENT ON COLUMN chat_energy_minute.minute_local IS 'Początek minuty w czasie polskim (Europe/Warsaw).';
COMMENT ON COLUMN chat_energy_minute.local_day IS 'Doba w czasie polskim (doba ma 23, 24 albo 25 h przy zmianie czasu).';
COMMENT ON COLUMN chat_energy_minute.state IS 'Stan: run (praca), idle (bieg jałowy), off (wyłączona), no_data (brak danych).';
COMMENT ON COLUMN chat_energy_minute.time_category IS 'Czas: work (zmiana), break (przerwa), off_hours (poza godzinami pracy).';
COMMENT ON COLUMN chat_energy_minute.shift IS 'Nazwa zmiany (NULL poza zmianą).';
COMMENT ON COLUMN chat_energy_minute.day_type IS 'Typ dnia: workday (roboczy), saturday (sobota), sunday_holiday (niedziela lub święto).';
COMMENT ON COLUMN chat_energy_minute.zone IS 'Strefa taryfy (np. peak – szczyt, offpeak – poza szczytem).';
COMMENT ON COLUMN chat_energy_minute.power_avg_w IS 'Średnia moc czynna w minucie [W] (NULL – brak próbek).';
COMMENT ON COLUMN chat_energy_minute.energy_kwh IS 'Energia czynna w minucie [kWh] (NULL – brak próbek, nie zero).';
COMMENT ON COLUMN chat_energy_minute.cost_zl IS 'Koszt zmienny netto energii w minucie [zł] (NULL – brak próbek).';
COMMENT ON COLUMN chat_energy_minute.price_zl_kwh IS 'Cena energii w tej minucie – suma składników [zł/kWh].';
COMMENT ON COLUMN chat_energy_minute.price_provisional IS 'Czy cena zawiera stawkę tymczasową (niepotwierdzoną).';
COMMENT ON COLUMN chat_energy_minute.idle_waste IS 'Czy minuta to strata biegu jałowego w czasie pracy (dłuższy postój na biegu jałowym).';
COMMENT ON COLUMN chat_energy_minute.coverage IS 'Pokrycie minuty danymi 0–1 (poniżej 0,5 stan no_data).';
COMMENT ON COLUMN chat_energy_minute.meter_error_s IS 'Sekundy z błędem komunikacji z licznikiem w minucie.';
COMMENT ON COLUMN chat_energy_minute.gap_s IS 'Sekundy bez żadnej próbki w minucie.';

-- Doba lokalna × urządzenie (energy_daily, etap 4) – JSONB rozpisane na kolumny (prostszy SQL dla małego modelu).
CREATE VIEW chat_energy_daily AS
SELECT d.device_id,
       d.local_day,
       d.day_seconds / 3600                                        AS day_hours,
       d.coverage,
       d.energy_wh / 1000.0                                        AS energy_kwh,
       d.cost_zl,
       d.energy_estimate_wh / 1000.0                               AS energy_estimate_kwh,
       d.cost_estimate_zl,
       (d.state_minutes ->> 'run')::int                            AS run_min,
       (d.state_minutes ->> 'idle')::int                           AS idle_min,
       (d.state_minutes ->> 'off')::int                            AS off_min,
       (d.state_minutes ->> 'no_data')::int                        AS no_data_min,
       d.idle_waste_min,
       d.idle_waste_wh / 1000.0                                    AS idle_waste_kwh,
       d.idle_waste_zl,
       d.off_hours_standby_wh / 1000.0                             AS off_hours_standby_kwh,
       d.off_hours_standby_zl,
       d.off_hours_left_on_wh / 1000.0                             AS off_hours_left_on_kwh,
       d.off_hours_left_on_zl,
       d.base_power_w,
       d.meter_error_s,
       d.gap_s,
       d.price_provisional
FROM energy_daily d;
COMMENT ON VIEW chat_energy_daily IS 'Podsumowanie doby (czas polski) na urządzenie: energia, koszt, minuty stanów, straty; bez retencji.';
COMMENT ON COLUMN chat_energy_daily.device_id IS 'Identyfikator urządzenia (chat_devices).';
COMMENT ON COLUMN chat_energy_daily.local_day IS 'Doba w czasie polskim.';
COMMENT ON COLUMN chat_energy_daily.day_hours IS 'Długość doby w godzinach: 23, 24 albo 25 (zmiana czasu).';
COMMENT ON COLUMN chat_energy_daily.coverage IS 'Pokrycie doby danymi 0–1.';
COMMENT ON COLUMN chat_energy_daily.energy_kwh IS 'Energia czynna zmierzona w dobie [kWh] (z obecnych próbek).';
COMMENT ON COLUMN chat_energy_daily.cost_zl IS 'Koszt zmienny netto zmierzony w dobie [zł].';
COMMENT ON COLUMN chat_energy_daily.energy_estimate_kwh IS 'Szacunek energii z uzupełnieniem braków [kWh] (tylko przy pokryciu ≥ 0,5).';
COMMENT ON COLUMN chat_energy_daily.cost_estimate_zl IS 'Szacunek kosztu z uzupełnieniem braków [zł] (tylko przy pokryciu ≥ 0,5).';
COMMENT ON COLUMN chat_energy_daily.run_min IS 'Minuty pracy w dobie.';
COMMENT ON COLUMN chat_energy_daily.idle_min IS 'Minuty biegu jałowego w dobie.';
COMMENT ON COLUMN chat_energy_daily.off_min IS 'Minuty wyłączenia w dobie.';
COMMENT ON COLUMN chat_energy_daily.no_data_min IS 'Minuty bez danych w dobie.';
COMMENT ON COLUMN chat_energy_daily.idle_waste_min IS 'Minuty straty biegu jałowego w czasie pracy.';
COMMENT ON COLUMN chat_energy_daily.idle_waste_kwh IS 'Energia straty biegu jałowego [kWh].';
COMMENT ON COLUMN chat_energy_daily.idle_waste_zl IS 'Koszt straty biegu jałowego [zł].';
COMMENT ON COLUMN chat_energy_daily.off_hours_standby_kwh IS 'Energia poza godzinami pracy w stanie wyłączenia – czuwanie [kWh].';
COMMENT ON COLUMN chat_energy_daily.off_hours_standby_zl IS 'Koszt czuwania poza godzinami pracy [zł].';
COMMENT ON COLUMN chat_energy_daily.off_hours_left_on_kwh IS 'Energia poza godzinami pracy przy maszynie zostawionej w pracy lub biegu jałowym [kWh].';
COMMENT ON COLUMN chat_energy_daily.off_hours_left_on_zl IS 'Koszt maszyny zostawionej poza godzinami pracy [zł].';
COMMENT ON COLUMN chat_energy_daily.base_power_w IS 'Moc bazowa – mediana mocy poza godzinami pracy [W].';
COMMENT ON COLUMN chat_energy_daily.meter_error_s IS 'Sekundy z błędem komunikacji z licznikiem w dobie.';
COMMENT ON COLUMN chat_energy_daily.gap_s IS 'Sekundy bez żadnej próbki w dobie.';
COMMENT ON COLUMN chat_energy_daily.price_provisional IS 'Czy koszt liczony ze stawką tymczasową (niepotwierdzoną).';

-- Zdarzenia (events, etap 5). Zasada 8: komunikaty mówią o odchyleniu od stanu zdrowego i szacowanej liczbie dni do progu.
CREATE VIEW chat_events AS
SELECT e.id,
       e.device_id,
       e.category,
       e.kind,
       e.severity,
       e.opened_at AT TIME ZONE 'Europe/Warsaw'        AS opened_local,
       e.updated_at AT TIME ZONE 'Europe/Warsaw'       AS updated_local,
       e.closed_at AT TIME ZONE 'Europe/Warsaw'        AS closed_local,
       (e.closed_at IS NULL)                           AS is_open,
       e.value_worst,
       e.threshold,
       e.unit,
       e.message,
       e.acknowledged_at AT TIME ZONE 'Europe/Warsaw'  AS acknowledged_local
FROM events e;
COMMENT ON VIEW chat_events IS 'Zdarzenia i alarmy: stan maszyn (machine) i toru danych (data), otwarte i zamknięte.';
COMMENT ON COLUMN chat_events.id IS 'Numer zdarzenia.';
COMMENT ON COLUMN chat_events.device_id IS 'Identyfikator urządzenia (chat_devices).';
COMMENT ON COLUMN chat_events.category IS 'Kategoria: machine (stan maszyny) albo data (stan toru danych, nie maszyny).';
COMMENT ON COLUMN chat_events.kind IS 'Rodzaj: vibration (drgania), temperature (temperatura łożyska), trend (szacowana liczba dni do przekroczenia progu), anomaly (odchylenie od stanu zdrowego) – maszyna; model_unavailable, plc_offline, meter_errors, idle_waste – tor danych.';
COMMENT ON COLUMN chat_events.severity IS 'Ważność (najwyższa osiągnięta): info, warning (ostrzeżenie), alarm, critical (krytyczny).';
COMMENT ON COLUMN chat_events.opened_local IS 'Otwarcie zdarzenia, czas polski.';
COMMENT ON COLUMN chat_events.updated_local IS 'Ostatnia zmiana zdarzenia, czas polski.';
COMMENT ON COLUMN chat_events.closed_local IS 'Zamknięcie zdarzenia, czas polski (NULL – nadal otwarte).';
COMMENT ON COLUMN chat_events.is_open IS 'Czy zdarzenie jest otwarte.';
COMMENT ON COLUMN chat_events.value_worst IS 'Najgorsza wartość w trakcie zdarzenia.';
COMMENT ON COLUMN chat_events.threshold IS 'Próg najwyższego osiągniętego poziomu.';
COMMENT ON COLUMN chat_events.unit IS 'Jednostka wartości i progu.';
COMMENT ON COLUMN chat_events.message IS 'Opis po polsku.';
COMMENT ON COLUMN chat_events.acknowledged_local IS 'Potwierdzenie przez użytkownika, czas polski (NULL – niepotwierdzone).';

-- Minuta pompy (pump_1m_calc, etap 3) – drgania, temperatura łożyska, prąd, przepływ, obroty, praca.
CREATE VIEW chat_pump_minute AS
SELECT p.device_id,
       p.bucket                                        AS minute_utc,
       p.bucket AT TIME ZONE 'Europe/Warsaw'           AS minute_local,
       p.vibration_avg,
       p.vibration_max,
       p.bearing_temperature_avg,
       p.bearing_temperature_max,
       p.motor_current_avg,
       p.flow_avg,
       p.speed_avg,
       p.running
FROM pump_1m_calc p;
COMMENT ON VIEW chat_pump_minute IS 'Pomiary pompy na minutę (dane symulowane; retencja 1 rok).';
COMMENT ON COLUMN chat_pump_minute.device_id IS 'Identyfikator pompy (chat_devices).';
COMMENT ON COLUMN chat_pump_minute.minute_utc IS 'Początek minuty w UTC – filtruj zakres po tej kolumnie (szybko).';
COMMENT ON COLUMN chat_pump_minute.minute_local IS 'Początek minuty w czasie polskim (Europe/Warsaw).';
COMMENT ON COLUMN chat_pump_minute.vibration_avg IS 'Średnie drgania (RMS prędkości) w minucie [mm/s].';
COMMENT ON COLUMN chat_pump_minute.vibration_max IS 'Największe drgania w minucie [mm/s].';
COMMENT ON COLUMN chat_pump_minute.bearing_temperature_avg IS 'Średnia temperatura łożyska w minucie [°C].';
COMMENT ON COLUMN chat_pump_minute.bearing_temperature_max IS 'Najwyższa temperatura łożyska w minucie [°C].';
COMMENT ON COLUMN chat_pump_minute.motor_current_avg IS 'Średni prąd silnika w minucie [A].';
COMMENT ON COLUMN chat_pump_minute.flow_avg IS 'Średni przepływ w minucie [m³/h].';
COMMENT ON COLUMN chat_pump_minute.speed_avg IS 'Średnie obroty w minucie [obr/min].';
COMMENT ON COLUMN chat_pump_minute.running IS 'Czy pompa pracowała przez całą minutę.';

-- Trend drgań na dobę (trend_daily, etap 5). Zasada 8: „szacowana liczba dni (kalendarzowych) do przekroczenia progu”.
CREATE VIEW chat_trend_daily AS
SELECT t.device_id,
       t.local_day,
       t.metric,
       t.target,
       t.day_median,
       t.status,
       t.reason,
       t.days_to_target,
       t.days_lower,
       t.days_upper,
       t.r2
FROM trend_daily t;
COMMENT ON VIEW chat_trend_daily IS 'Trend drgań pompy na dobę: szacowana liczba dni (kalendarzowych) do przekroczenia progu z przedziałem niepewności.';
COMMENT ON COLUMN chat_trend_daily.device_id IS 'Identyfikator pompy (chat_devices).';
COMMENT ON COLUMN chat_trend_daily.local_day IS 'Doba w czasie polskim.';
COMMENT ON COLUMN chat_trend_daily.metric IS 'Wielkość: vibration (drgania).';
COMMENT ON COLUMN chat_trend_daily.target IS 'Próg, do którego liczony jest trend [mm/s].';
COMMENT ON COLUMN chat_trend_daily.day_median IS 'Mediana drgań doby z minut pracy [mm/s] (NULL – doba bez pracy).';
COMMENT ON COLUMN chat_trend_daily.status IS 'Wynik: ok (jest szacunek), no_trend (brak trendu wzrostowego), target_reached (próg już osiągnięty).';
COMMENT ON COLUMN chat_trend_daily.reason IS 'Powód braku szacunku: slope (brak wzrostu), too_few_days (za mało dób), weak_fit (słabe dopasowanie).';
COMMENT ON COLUMN chat_trend_daily.days_to_target IS 'Szacowana liczba dni (kalendarzowych) do przekroczenia progu.';
COMMENT ON COLUMN chat_trend_daily.days_lower IS 'Dolna granica przedziału niepewności [dni].';
COMMENT ON COLUMN chat_trend_daily.days_upper IS 'Górna granica przedziału niepewności [dni] (Infinity – przedział otwarty z góry).';
COMMENT ON COLUMN chat_trend_daily.r2 IS 'Jakość dopasowania trendu 0–1.';

-- Okna danych (data_windows): testy, przerwy, wdrożenia – adnotacje i wykluczenia z analityki.
CREATE VIEW chat_data_windows AS
SELECT w.start_time AT TIME ZONE 'Europe/Warsaw'       AS start_local,
       w.end_time AT TIME ZONE 'Europe/Warsaw'         AS end_local,
       w.kind,
       w.description,
       w.exclude_from_analytics
FROM data_windows w;
COMMENT ON VIEW chat_data_windows IS 'Okna danych: testy, przerwy w zasilaniu i sieci, wdrożenia, uzupełnienia symulacji.';
COMMENT ON COLUMN chat_data_windows.start_local IS 'Początek okna, czas polski.';
COMMENT ON COLUMN chat_data_windows.end_local IS 'Koniec okna, czas polski.';
COMMENT ON COLUMN chat_data_windows.kind IS 'Rodzaj okna (np. deploy – wdrożenie, power_outage – zanik zasilania, sim_backfill – uzupełnienie symulacji).';
COMMENT ON COLUMN chat_data_windows.description IS 'Opis okna.';
COMMENT ON COLUMN chat_data_windows.exclude_from_analytics IS 'Czy dane z okna są wyłączone z analityki.';

-- Stawki taryfy (tariffs, etap 4; L9): składnik × okres obowiązywania × strefa, znacznik „tymczasowe”.
CREATE VIEW chat_tariffs AS
SELECT t.component,
       t.label,
       t.valid_from,
       t.valid_to,
       t.zone,
       t.zone_label,
       t.rate_zl_kwh,
       t.provisional
FROM tariffs t;
COMMENT ON VIEW chat_tariffs IS 'Stawki cennika energii: składnik, okres obowiązywania, strefa, stawka, czy tymczasowa. Bez harmonogramu stref – stawek nie sumuj; faktyczna cena danej minuty to chat_energy_minute.price_zl_kwh.';
COMMENT ON COLUMN chat_tariffs.component IS 'Składnik ceny (np. energy – energia, distribution – dystrybucja).';
COMMENT ON COLUMN chat_tariffs.label IS 'Nazwa składnika po polsku.';
COMMENT ON COLUMN chat_tariffs.valid_from IS 'Pierwszy dzień obowiązywania stawki.';
COMMENT ON COLUMN chat_tariffs.valid_to IS 'Ostatni dzień obowiązywania stawki (NULL – bez końca).';
COMMENT ON COLUMN chat_tariffs.zone IS 'Strefa harmonogramu składnika: peak (szczyt), offpeak (poza szczytem) albo all (cały harmonogram składnika – nie zawsze cała doba, np. opłata mocowa tylko w wybranych godzinach).';
COMMENT ON COLUMN chat_tariffs.zone_label IS 'Nazwa strefy po polsku.';
COMMENT ON COLUMN chat_tariffs.rate_zl_kwh IS 'Stawka netto [zł/kWh].';
COMMENT ON COLUMN chat_tariffs.provisional IS 'Czy stawka jest tymczasowa (niepotwierdzona).';

-- Uprawnienia (D6). Widoki chat_* dostaje też app_reader (domyślne uprawnienia migrate.py) – nieszkodliwe; chat_log nie.
REVOKE ALL ON chat_log FROM app_reader;
GRANT SELECT ON chat_devices, chat_energy_minute, chat_energy_daily, chat_events, chat_pump_minute, chat_trend_daily,
                chat_data_windows, chat_tariffs TO app_chat, app_chat_sql;
GRANT SELECT ON devices, measurements, energy_1m, energy_1h, energy_ext_1m, energy_ext_1h, energy_daily_check, pump_1m,
                pump_1m_calc, energy_state_1m, energy_daily, tariffs, data_windows, events, trend_daily, anomaly_scores,
                anomaly_models TO app_chat;
GRANT EXECUTE ON FUNCTION machine_states(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                          energy_1m_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                          reactive_1h_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT) TO app_chat;
GRANT INSERT, SELECT (id, time) ON chat_log TO app_chat_log;
GRANT USAGE ON SEQUENCE chat_log_id_seq TO app_chat_log;
