-- 015_analytics: tabele i funkcje analityki energii (etap 4, E4-k2; decyzje e4-decyzje.md D2, D8, D13, e4-k0-review K0-D1, K0-D2).
-- Transakcyjna. Bez ręcznego odświeżania agregatów (K1R-U1: wyścig z zadaniem polityki na świeżej bazie).
-- Rola app_analytics tworzy i synchronizuje migrate.py (przed migracjami); tu tylko uprawnienia: odczyt danych źródłowych,
-- zapis wyłącznie do własnych tabel (nigdy do measurements, devices, data_windows). app_reader: SELECT (Grafana, czat).
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja (suma kontrolna).

-- Minuta × urządzenie: jedno źródło prawdy dla KPI (D2). Pełna siatka minut od pierwszej próbki urządzenia (K0-U1): minuta bez
-- wiersza w energy_1m też ma wiersz (no_data, gap_s = 60). Energia i koszt tylko z obecnych próbek – brak próbek = NULL, nie 0.
CREATE TABLE energy_state_1m (
    bucket            TIMESTAMPTZ      NOT NULL,                 -- początek minuty (UTC)
    device_id         TEXT             NOT NULL REFERENCES devices (device_id),
    local_day         DATE             NOT NULL,                 -- doba lokalna (Europe/Warsaw) początku minuty: grupowanie dób 23/25 h
    state             TEXT             NOT NULL CHECK (state IN ('off', 'idle', 'run', 'no_data')),
    time_category     TEXT             NOT NULL CHECK (time_category IN ('work', 'break', 'off_hours')),
    shift             TEXT,                                      -- nazwa zmiany z config/site.yaml (NULL poza zmianą)
    day_type          TEXT             NOT NULL CHECK (day_type IN ('workday', 'saturday', 'sunday_holiday')),
    zone              TEXT             NOT NULL,                 -- strefa taryfy (np. peak / offpeak)
    samples           INTEGER          NOT NULL CHECK (samples >= 0),              -- próbki mocy czynnej w minucie
    coverage          DOUBLE PRECISION NOT NULL CHECK (coverage BETWEEN 0 AND 1),  -- samples × okres próbek / 60 s
    meter_error_s     DOUBLE PRECISION NOT NULL CHECK (meter_error_s >= 0),        -- sekundy z meter_status ≠ 0 (błąd RS485)
    gap_s             DOUBLE PRECISION NOT NULL CHECK (gap_s >= 0),                -- sekundy bez żadnej próbki
    power_avg_w       DOUBLE PRECISION,                          -- średnia mocy z obecnych próbek
    energy_wh         DOUBLE PRECISION,                          -- całka mocy z obecnych próbek (D1)
    idle_waste        BOOLEAN          NOT NULL DEFAULT FALSE,   -- idle w pracy w ciągu dłuższym niż idle_waste_after_min (D7)
    price_zl_kwh      DOUBLE PRECISION NOT NULL CHECK (price_zl_kwh >= 0),         -- suma składników (koszt zmienny netto, D9)
    price_components  JSONB            NOT NULL,                 -- {"energy": …, "distribution": …, …} zł/kWh (K0-D2, K0-U3)
    price_provisional BOOLEAN          NOT NULL,                 -- któryś składnik bez potwierdzonej stawki na ten dzień (D16)
    cost_zl           DOUBLE PRECISION,                          -- energy_wh / 1000 × price_zl_kwh
    config_version    TEXT             NOT NULL,                 -- skrót progów i configu zakładu użytych do obliczenia
    computed_at       TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, bucket),
    CHECK (meter_error_s + gap_s <= 60.000001),
    CHECK ((samples = 0) = (energy_wh IS NULL)),                 -- brak próbek = NULL, nigdy 0 (zasada nadrzędna, reguła 1)
    CHECK ((energy_wh IS NULL) = (cost_zl IS NULL)),
    CHECK ((energy_wh IS NULL) = (power_avg_w IS NULL)),
    CHECK ((state = 'no_data') = (coverage < 0.5)),              -- reguła 2: pokrycie < 50 % = no_data, nigdy off
    CHECK (NOT idle_waste OR (state = 'idle' AND time_category = 'work')),
    CHECK (jsonb_typeof(price_components) = 'object')
);

SELECT create_hypertable('energy_state_1m', 'bucket', chunk_time_interval => INTERVAL '7 days');
ALTER TABLE energy_state_1m SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'device_id',
    timescaledb.compress_orderby = 'bucket'
);
SELECT add_compression_policy('energy_state_1m', INTERVAL '14 days');   -- D13
SELECT add_retention_policy('energy_state_1m', INTERVAL '365 days');    -- D13: rok; doby zostają w energy_daily

COMMENT ON TABLE energy_state_1m IS
    'Etap 4: stan, kategoria czasu, strefa, cena i koszt zmienny netto na minutę i urządzenie (usługa analytics).';

-- Doba lokalna × urządzenie, bez retencji (K0-D1). Liczona przez usługę dla dób, których minuty się zmieniły, i przy recompute.
-- Pokrycie doby = sekundy z próbką / długość doby lokalnej 23/24/25 h (K0-U8). Szacunek z uzupełnieniem tylko przy pokryciu ≥ 0,5,
-- obok kosztu zmierzonego – dwie liczby, nigdy jedna (reguła 3).
CREATE TABLE energy_daily (
    local_day              DATE             NOT NULL,
    device_id              TEXT             NOT NULL REFERENCES devices (device_id),
    day_seconds            INTEGER          NOT NULL CHECK (day_seconds IN (82800, 86400, 90000)),
    minutes                INTEGER          NOT NULL CHECK (minutes >= 0),             -- minuty w energy_state_1m tej doby
    coverage               DOUBLE PRECISION NOT NULL CHECK (coverage BETWEEN 0 AND 1),
    meter_error_s          DOUBLE PRECISION NOT NULL CHECK (meter_error_s >= 0),
    gap_s                  DOUBLE PRECISION NOT NULL CHECK (gap_s >= 0),
    energy_wh              DOUBLE PRECISION,                     -- zmierzona (z obecnych próbek)
    cost_zl                DOUBLE PRECISION,                     -- koszt zmierzony
    energy_estimate_wh     DOUBLE PRECISION,                     -- energia / pokrycie, tylko przy pokryciu ≥ 0,5
    cost_estimate_zl       DOUBLE PRECISION,                     -- koszt / pokrycie, tylko przy pokryciu ≥ 0,5
    state_minutes          JSONB            NOT NULL,            -- {"off": n, "idle": n, "run": n, "no_data": n}
    energy_by_state_wh     JSONB            NOT NULL,
    cost_by_state_zl       JSONB            NOT NULL,
    cost_by_component_zl   JSONB            NOT NULL,            -- {"energy": zł, "distribution": zł, …}
    idle_waste_min         INTEGER          NOT NULL CHECK (idle_waste_min >= 0),
    idle_waste_wh          DOUBLE PRECISION,
    idle_waste_zl          DOUBLE PRECISION,
    off_hours_standby_wh   DOUBLE PRECISION,                     -- poza pracą w stanie off (czuwanie)
    off_hours_standby_zl   DOUBLE PRECISION,
    off_hours_left_on_wh   DOUBLE PRECISION,                     -- poza pracą w idle / run („zostawione po zmianie”, D7)
    off_hours_left_on_zl   DOUBLE PRECISION,
    base_power_w           DOUBLE PRECISION,                     -- mediana mocy minut off_hours; tylko urządzenia shifts (K0-U6)
    price_provisional      BOOLEAN          NOT NULL,
    config_version         TEXT             NOT NULL,
    computed_at            TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, local_day),
    CHECK (coverage >= 0.5 OR (energy_estimate_wh IS NULL AND cost_estimate_zl IS NULL)),
    CHECK (minutes <= day_seconds / 60),
    CHECK ((energy_wh IS NULL) = (cost_zl IS NULL)),
    CHECK ((energy_estimate_wh IS NULL) = (cost_estimate_zl IS NULL)),
    CHECK ((idle_waste_wh IS NULL) = (idle_waste_zl IS NULL)),
    CHECK ((off_hours_standby_wh IS NULL) = (off_hours_standby_zl IS NULL)),
    CHECK ((off_hours_left_on_wh IS NULL) = (off_hours_left_on_zl IS NULL))
);

COMMENT ON TABLE energy_daily IS 'Etap 4: podsumowanie doby lokalnej na urządzenie (bez retencji; usługa analytics).';

-- Odbicie taryfy z config/site.yaml (D8): składnik × wersja × strefa. Synchronizuje usługa analytics przy starcie; Grafana bierze
-- stąd etykiety i status cennika. Źródłem prawdy jest config – tabelę można w całości odtworzyć.
-- Zastępuje szkic `tariffs` z etapu 0 (name, valid_from, valid_to, schedule JSONB) – tabela dotąd nie istniała.
CREATE TABLE tariffs (
    component      TEXT             NOT NULL CHECK (component ~ '^[a-z][a-z0-9_]*$'),
    label          TEXT             NOT NULL,                    -- polska etykieta składnika (Grafana)
    valid_from     DATE             NOT NULL,
    valid_to       DATE,                                         -- NULL = bez końca
    zone           TEXT             NOT NULL,                    -- strefa harmonogramu składnika (peak / offpeak / all)
    zone_label     TEXT,                                         -- polska etykieta strefy taryfy (np. „szczyt”)
    rate_zl_kwh    DOUBLE PRECISION NOT NULL CHECK (rate_zl_kwh >= 0),
    provisional    BOOLEAN          NOT NULL,
    source         TEXT             NOT NULL,
    config_version TEXT             NOT NULL,
    synced_at      TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (component, valid_from, zone),
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

COMMENT ON TABLE tariffs IS 'Etap 4: odbicie taryfy z config/site.yaml (synchronizuje usługa analytics).';

-- Przedziały stanów (D2): funkcja nad energy_state_1m zamiast osobnej tabeli `machine_states`. Wyspy kolejnych minut tego samego
-- stanu w zakresie [p_from, p_to); przedział jest przycięty do zakresu. Działa na pełnej siatce minut (K0-U1).
CREATE FUNCTION machine_states(p_from TIMESTAMPTZ, p_to TIMESTAMPTZ, p_device TEXT DEFAULT NULL)
RETURNS TABLE (device_id TEXT, state TEXT, start_time TIMESTAMPTZ, end_time TIMESTAMPTZ, minutes INTEGER)
LANGUAGE sql STABLE AS $$
    WITH m AS (
        SELECT s.device_id, s.state, s.bucket,
               s.bucket - (row_number() OVER (PARTITION BY s.device_id, s.state ORDER BY s.bucket)) * INTERVAL '1 minute' AS grp
        FROM energy_state_1m s
        WHERE s.bucket >= p_from AND s.bucket < p_to AND (p_device IS NULL OR s.device_id = p_device)
    )
    SELECT m.device_id, m.state, min(m.bucket), max(m.bucket) + INTERVAL '1 minute', count(*)::INTEGER
    FROM m
    GROUP BY m.device_id, m.state, m.grp
    ORDER BY 1, 3
$$;

-- K6-U4: zamienniki wolnych widoków energy_1m_calc i reactive_1h_calc – te same kolumny i wzory, ale LAG liczony tylko w zakresie
-- z zapasem do ostatniego wiaderka z odczytem licznika przed p_from (przyrost pierwszego wiaderka jak w widoku). Różnica wobec
-- widoku tylko po przerwie w odczytach licznika dłuższej niż 31 dni: wtedy pierwsze wiaderko liczone jak pierwsze w historii.
-- Stare widoki zostają do zamknięcia etapu (k6), potem usuwane, jeśli nic ich nie używa.
CREATE FUNCTION energy_1m_calc_range(p_from TIMESTAMPTZ, p_to TIMESTAMPTZ, p_device TEXT DEFAULT NULL)
RETURNS TABLE (
    bucket TIMESTAMPTZ, device_id TEXT,
    active_power_n BIGINT, active_power_sum DOUBLE PRECISION, active_power_min DOUBLE PRECISION,
    active_power_max DOUBLE PRECISION, active_power_avg DOUBLE PRECISION,
    voltage_n BIGINT, voltage_min DOUBLE PRECISION, voltage_max DOUBLE PRECISION, voltage_avg DOUBLE PRECISION,
    current_n BIGINT, current_min DOUBLE PRECISION, current_max DOUBLE PRECISION, current_avg DOUBLE PRECISION,
    reactive_power_avg DOUBLE PRECISION, apparent_power_avg DOUBLE PRECISION, power_factor_avg DOUBLE PRECISION,
    frequency_avg DOUBLE PRECISION,
    import_first DOUBLE PRECISION, import_last DOUBLE PRECISION, export_first DOUBLE PRECISION, export_last DOUBLE PRECISION,
    poll_interval_s DOUBLE PRECISION, resolution_wh DOUBLE PRECISION,
    energy_integral_wh DOUBLE PRECISION, coverage DOUBLE PRECISION, bucket_complete BOOLEAN,
    energy_import_delta_wh DOUBLE PRECISION, energy_export_delta_wh DOUBLE PRECISION,
    import_reset BOOLEAN, export_reset BOOLEAN, gap_before BOOLEAN,
    meter_error_seconds BIGINT, meter_status_n BIGINT, meter_error_share DOUBLE PRECISION
)
LANGUAGE plpgsql STABLE AS $f$
#variable_conflict use_column
DECLARE
    v_start TIMESTAMPTZ;
BEGIN
    -- Jedna stała granica odczytu: najwcześniejsze z ostatnich wiaderek z odczytem licznika przed p_from (szukane najwyżej 31 dni
    -- wstecz). Zapytanie dostaje granice jako stałe (EXECUTE), więc TimescaleDB wyklucza chunki już przy planowaniu.
    SELECT COALESCE(min(LEAST(x.a, x.b)), p_from) INTO v_start
    FROM (
        SELECT (SELECT max(e.bucket) FROM energy_1m e WHERE e.device_id = d.device_id AND e.bucket < p_from
                  AND e.bucket >= p_from - INTERVAL '31 days' AND e.import_last IS NOT NULL) AS a,
               (SELECT max(e.bucket) FROM energy_1m e WHERE e.device_id = d.device_id AND e.bucket < p_from
                  AND e.bucket >= p_from - INTERVAL '31 days' AND e.export_last IS NOT NULL) AS b
        FROM devices d
        WHERE p_device IS NULL OR d.device_id = p_device
    ) x;
    RETURN QUERY EXECUTE format($q$
    WITH src AS (
        SELECT e.* FROM energy_1m e
        WHERE e.bucket >= %L::timestamptz AND e.bucket < %L::timestamptz AND (%L::text IS NULL OR e.device_id = %L::text)
    ), base AS (
        SELECT s.*,
               (d.meta ->> 'poll_interval_s')::float8      AS poll_s,
               (d.meta ->> 'energy_resolution_wh')::float8 AS res_wh
        FROM src s JOIN devices d ON d.device_id = s.device_id
    ), imp AS (
        SELECT s.device_id, s.bucket,
               lag(s.import_last) OVER w AS prev_import_last,
               lag(s.bucket)      OVER w AS prev_import_bucket
        FROM src s WHERE s.import_last IS NOT NULL
        WINDOW w AS (PARTITION BY s.device_id ORDER BY s.bucket)
    ), expo AS (
        SELECT s.device_id, s.bucket, lag(s.export_last) OVER w AS prev_export_last
        FROM src s WHERE s.export_last IS NOT NULL
        WINDOW w AS (PARTITION BY s.device_id ORDER BY s.bucket)
    )
    SELECT
        b.bucket, b.device_id,
        b.active_power_n, b.active_power_sum, b.active_power_min, b.active_power_max,
        b.active_power_sum / NULLIF(b.active_power_n, 0),
        b.voltage_n, b.voltage_min, b.voltage_max, b.voltage_sum / NULLIF(b.voltage_n, 0),
        b.current_n, b.current_min, b.current_max, b.current_sum / NULLIF(b.current_n, 0),
        b.reactive_power_sum / NULLIF(b.reactive_power_n, 0),
        b.apparent_power_sum / NULLIF(b.apparent_power_n, 0),
        b.power_factor_sum / NULLIF(b.power_factor_n, 0),
        b.frequency_sum / NULLIF(b.frequency_n, 0),
        b.import_first, b.import_last, b.export_first, b.export_last,
        b.poll_s, b.res_wh,
        b.active_power_sum * b.poll_s / 3600.0,
        CASE WHEN b.poll_s IS NOT NULL THEN LEAST(1.0, b.active_power_n * b.poll_s / 60.0) END,
        (b.bucket + INTERVAL '1 minute' <= now()),
        CASE
            WHEN b.import_last IS NULL THEN NULL
            WHEN i.prev_import_last IS NULL THEN b.import_last - b.import_first
            WHEN b.import_last < i.prev_import_last THEN b.import_last
            ELSE b.import_last - i.prev_import_last
        END,
        CASE
            WHEN b.export_last IS NULL THEN NULL
            WHEN x.prev_export_last IS NULL THEN b.export_last - b.export_first
            WHEN b.export_last < x.prev_export_last THEN b.export_last
            ELSE b.export_last - x.prev_export_last
        END,
        COALESCE(b.import_last < i.prev_import_last, FALSE),
        COALESCE(b.export_last < x.prev_export_last, FALSE),
        COALESCE(b.bucket - i.prev_import_bucket > INTERVAL '1 minute', FALSE),
        b.meter_error_seconds, b.meter_status_n,
        b.meter_error_seconds::float8 / NULLIF(b.meter_status_n, 0)
    FROM base b
    LEFT JOIN imp i ON i.device_id = b.device_id AND i.bucket = b.bucket
    LEFT JOIN expo x ON x.device_id = b.device_id AND x.bucket = b.bucket
    WHERE b.bucket >= %L::timestamptz
    ORDER BY b.device_id, b.bucket
$q$, v_start, p_to, p_device, p_device, p_from);
END
$f$;

CREATE FUNCTION reactive_1h_calc_range(p_from TIMESTAMPTZ, p_to TIMESTAMPTZ, p_device TEXT DEFAULT NULL)
RETURNS TABLE (
    bucket TIMESTAMPTZ, device_id TEXT,
    counter_pos_first DOUBLE PRECISION, counter_pos_last DOUBLE PRECISION,
    counter_neg_first DOUBLE PRECISION, counter_neg_last DOUBLE PRECISION,
    poll_interval_s DOUBLE PRECISION, resolution_varh DOUBLE PRECISION,
    reactive_pos_delta_varh DOUBLE PRECISION, reactive_neg_delta_varh DOUBLE PRECISION,
    pos_reset BOOLEAN, neg_reset BOOLEAN, pos_gap_before BOOLEAN, neg_gap_before BOOLEAN,
    reactive_pos_integral_varh DOUBLE PRECISION, reactive_neg_integral_varh DOUBLE PRECISION,
    coverage DOUBLE PRECISION, bucket_complete BOOLEAN
)
LANGUAGE plpgsql STABLE AS $f$
#variable_conflict use_column
DECLARE
    v_start TIMESTAMPTZ;
BEGIN
    -- Jedna stała granica odczytu: najwcześniejsze z ostatnich wiaderek z odczytem licznika przed p_from (szukane najwyżej 31 dni
    -- wstecz). Zapytanie dostaje granice jako stałe (EXECUTE), więc TimescaleDB wyklucza chunki już przy planowaniu.
    SELECT COALESCE(min(LEAST(x.a, x.b)), p_from) INTO v_start
    FROM (
        SELECT (SELECT max(e.bucket) FROM energy_ext_1h e WHERE e.device_id = d.device_id AND e.bucket < p_from
                  AND e.bucket >= p_from - INTERVAL '31 days' AND e.counter_pos_last IS NOT NULL) AS a,
               (SELECT max(e.bucket) FROM energy_ext_1h e WHERE e.device_id = d.device_id AND e.bucket < p_from
                  AND e.bucket >= p_from - INTERVAL '31 days' AND e.counter_neg_last IS NOT NULL) AS b
        FROM devices d
        WHERE p_device IS NULL OR d.device_id = p_device
    ) x;
    RETURN QUERY EXECUTE format($q$
    WITH src AS (
        SELECT e.* FROM energy_ext_1h e
        WHERE e.bucket >= %L::timestamptz AND e.bucket < %L::timestamptz AND (%L::text IS NULL OR e.device_id = %L::text)
    ), base AS (
        SELECT s.*,
               (d.meta ->> 'poll_interval_s')::float8          AS poll_s,
               (d.meta ->> 'reactive_resolution_varh')::float8 AS res_varh
        FROM src s JOIN devices d ON d.device_id = s.device_id
    ), pos AS (
        SELECT s.device_id, s.bucket, lag(s.counter_pos_last) OVER w AS prev_last, lag(s.bucket) OVER w AS prev_bucket
        FROM src s WHERE s.counter_pos_last IS NOT NULL
        WINDOW w AS (PARTITION BY s.device_id ORDER BY s.bucket)
    ), neg AS (
        SELECT s.device_id, s.bucket, lag(s.counter_neg_last) OVER w AS prev_last, lag(s.bucket) OVER w AS prev_bucket
        FROM src s WHERE s.counter_neg_last IS NOT NULL
        WINDOW w AS (PARTITION BY s.device_id ORDER BY s.bucket)
    )
    SELECT
        b.bucket, b.device_id,
        b.counter_pos_first, b.counter_pos_last, b.counter_neg_first, b.counter_neg_last,
        b.poll_s, b.res_varh,
        CASE
            WHEN b.counter_pos_last IS NULL THEN NULL
            WHEN p.prev_last IS NULL THEN b.counter_pos_last - b.counter_pos_first
            WHEN b.counter_pos_last < p.prev_last THEN b.counter_pos_last
            ELSE b.counter_pos_last - p.prev_last
        END,
        CASE
            WHEN b.counter_neg_last IS NULL THEN NULL
            WHEN n.prev_last IS NULL THEN b.counter_neg_last - b.counter_neg_first
            WHEN b.counter_neg_last < n.prev_last THEN b.counter_neg_last
            ELSE b.counter_neg_last - n.prev_last
        END,
        COALESCE(b.counter_pos_last < p.prev_last, FALSE),
        COALESCE(b.counter_neg_last < n.prev_last, FALSE),
        COALESCE(b.bucket - p.prev_bucket > INTERVAL '1 hour', FALSE),
        COALESCE(b.bucket - n.prev_bucket > INTERVAL '1 hour', FALSE),
        b.reactive_pos_sum * b.poll_s / 3600.0,
        -b.reactive_neg_sum * b.poll_s / 3600.0,
        CASE WHEN b.poll_s IS NOT NULL THEN LEAST(1.0, b.reactive_power_n * b.poll_s / 3600.0) END,
        (b.bucket + INTERVAL '1 hour' <= now())
    FROM base b
    LEFT JOIN pos p ON p.device_id = b.device_id AND p.bucket = b.bucket
    LEFT JOIN neg n ON n.device_id = b.device_id AND n.bucket = b.bucket
    WHERE b.bucket >= %L::timestamptz
    ORDER BY b.device_id, b.bucket
$q$, v_start, p_to, p_device, p_device, p_from);
END
$f$;

-- Uprawnienia (D13). Funkcje: bez PUBLIC; wywołujący i tak potrzebuje SELECT na tabelach źródłowych (SECURITY INVOKER).
REVOKE EXECUTE ON FUNCTION machine_states(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                           energy_1m_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                           reactive_1h_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION machine_states(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                          energy_1m_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT),
                          reactive_1h_calc_range(TIMESTAMPTZ, TIMESTAMPTZ, TEXT) TO app_reader, app_analytics;

GRANT SELECT ON measurements, devices, data_windows, energy_1m, energy_1h, energy_ext_1m, energy_ext_1h, energy_daily_check TO app_analytics;
GRANT SELECT, INSERT, UPDATE, DELETE ON energy_state_1m, energy_daily, tariffs TO app_analytics;
GRANT SELECT ON energy_state_1m, energy_daily, tariffs TO app_reader;
