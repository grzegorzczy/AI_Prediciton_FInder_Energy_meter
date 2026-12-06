-- Zapytania referencyjne czatu (D13 c, k3): liczby, z którymi porównujemy wyniki narzędzi T1–T11 i odpowiedzi czatu.
-- Pisane NIEZALEŻNIE od kodu narzędzi (services/chat/src/chat/tools): wprost z tabel bazowych, bez widoków chat_* i bez
-- energy_daily (doby liczymy tu z minut). Wykonywane w tej samej chwili co pytanie; „teraz” zawsze jako parametr %(now)s.
-- Format: blok zaczyna się linią `-- name: <nazwa>`, parametry psycopg %(nazwa)s. Wspólne parametry:
--   %(devices)s – tablica id urządzeń (text[]), %(from)s / %(to)s – rozwiązany zakres [od, do) (timestamptz, dowolne sekundy),
--   %(tz)s – strefa zakładu. Minuty liczone: pełne minuty wewnątrz [od, do) – początek zaokrąglony w górę, koniec w dół.
-- Pokrycie = suma (próbki × okres / 60 s) po minutach / (liczba pełnych minut × liczba urządzeń).

-- name: energy_device_period
-- T1 / Q01, Q02: zużycie [kWh] i koszt [zł] urządzeń w zakresie, pokrycie, znacznik stawek tymczasowych.
WITH b AS (
    SELECT CASE WHEN date_trunc('minute', %(from)s::timestamptz) = %(from)s::timestamptz THEN %(from)s::timestamptz
                ELSE date_trunc('minute', %(from)s::timestamptz) + INTERVAL '1 minute' END AS lo,
           date_trunc('minute', %(to)s::timestamptz) AS hi
)
SELECT sum(s.energy_wh) / 1000.0 AS energy_kwh,
       sum(s.cost_zl) AS cost_zl,
       sum(s.coverage) / (extract(epoch FROM (b.hi - b.lo)) / 60.0 * cardinality(%(devices)s::text[])) AS coverage,
       bool_or(s.price_provisional) FILTER (WHERE s.energy_wh IS NOT NULL) AS price_provisional
FROM b LEFT JOIN energy_state_1m s
  ON s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= b.lo AND s.bucket < b.hi
GROUP BY b.lo, b.hi;

-- name: energy_by_local_day
-- T1 group_by day: doba lokalna (23/25 h) z minut.
SELECT (s.bucket AT TIME ZONE %(tz)s)::date AS day, sum(s.energy_wh) / 1000.0 AS energy_kwh, sum(s.cost_zl) AS cost_zl
FROM energy_state_1m s
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s
GROUP BY 1 ORDER BY 1;

-- name: energy_by_local_hour
-- T1 group_by hour: godzina lokalna początku minuty (w dobie 25 h dwie godziny o tej samej etykiecie – osobno, po UTC).
SELECT date_trunc('hour', s.bucket) AS hour_utc, sum(s.energy_wh) / 1000.0 AS energy_kwh, sum(s.cost_zl) AS cost_zl
FROM energy_state_1m s
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s
GROUP BY 1 ORDER BY 1;

-- name: energy_by_column
-- T1 group_by state / zone / shift: {column} podstawiany w teście z listy {state, zone, shift} (nie od użytkownika).
SELECT coalesce({column}, '') AS key, sum(s.energy_wh) / 1000.0 AS energy_kwh, sum(s.cost_zl) AS cost_zl, count(*) AS minutes
FROM energy_state_1m s
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s
GROUP BY 1 ORDER BY 1;

-- name: cost_by_component
-- T1 group_by component: koszt składnika = Σ energia [kWh] × stawka składnika minuty.
SELECT k AS key, sum(s.energy_wh / 1000.0 * (s.price_components ->> k)::float8) AS cost_zl
FROM energy_state_1m s, LATERAL jsonb_object_keys(s.price_components) k
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s AND s.energy_wh IS NOT NULL
GROUP BY 1 ORDER BY 2 DESC;

-- name: ranking_by_device
-- T2 / Q04, Q05: miary na urządzenie (bieg jałowy = minuty idle_waste – „Strata biegu jałowego”).
SELECT s.device_id,
       sum(s.energy_wh) / 1000.0 AS energy,
       sum(s.cost_zl) AS cost,
       sum(CASE WHEN s.idle_waste THEN 1 ELSE 0 END) AS idle_minutes,
       sum(CASE WHEN s.idle_waste THEN s.cost_zl END) AS idle_cost,
       sum(CASE WHEN s.time_category = 'off_hours' THEN s.energy_wh END) / 1000.0 AS off_hours_energy
FROM energy_state_1m s
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s
GROUP BY s.device_id;

-- name: idle_off_hours
-- T3 / Q06, Q07: bieg jałowy w pracy (strata), czuwanie poza pracą (off), „zostawione” poza pracą (idle / run), moc bazowa.
SELECT sum(CASE WHEN s.idle_waste THEN 1 ELSE 0 END) AS idle_waste_min,
       sum(CASE WHEN s.idle_waste THEN s.energy_wh END) / 1000.0 AS idle_waste_kwh,
       sum(CASE WHEN s.idle_waste THEN s.cost_zl END) AS idle_waste_zl,
       sum(CASE WHEN s.state = 'idle' AND s.time_category = 'work' THEN 1 ELSE 0 END) AS idle_work_min,
       sum(CASE WHEN s.time_category = 'off_hours' AND s.state = 'off' THEN s.energy_wh END) / 1000.0 AS standby_kwh,
       sum(CASE WHEN s.time_category = 'off_hours' AND s.state = 'off' THEN s.cost_zl END) AS standby_zl,
       sum(CASE WHEN s.time_category = 'off_hours' AND s.state IN ('idle', 'run') THEN 1 ELSE 0 END) AS left_on_min,
       sum(CASE WHEN s.time_category = 'off_hours' AND s.state IN ('idle', 'run') THEN s.energy_wh END) / 1000.0 AS left_on_kwh,
       sum(CASE WHEN s.time_category = 'off_hours' AND s.state IN ('idle', 'run') THEN s.cost_zl END) AS left_on_zl
FROM energy_state_1m s
WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s;

-- name: base_power
-- T3: moc bazowa = mediana średniej mocy minut poza pracą z danymi (jak „Moc bazowa” – 5. percentyl na pulpicie to inna miara).
SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY s.power_avg_w) AS base_power_w
FROM energy_state_1m s
WHERE s.device_id = %(device)s AND s.bucket >= %(from)s AND s.bucket < %(to)s AND s.time_category = 'off_hours'
  AND s.state <> 'no_data';

-- name: run_start_stop
-- T5 / Q09: pierwsza minuta pracy i koniec ostatniej minuty pracy w zakresie; minuty w stanach.
SELECT min(s.bucket) FILTER (WHERE s.state = 'run') AS first_run_start,
       max(s.bucket) FILTER (WHERE s.state = 'run') + INTERVAL '1 minute' AS last_run_end,
       count(*) FILTER (WHERE s.state = 'run') AS run_min, count(*) FILTER (WHERE s.state = 'idle') AS idle_min,
       count(*) FILTER (WHERE s.state = 'off') AS off_min, count(*) FILTER (WHERE s.state = 'no_data') AS no_data_min
FROM energy_state_1m s
WHERE s.device_id = %(device)s AND s.bucket >= %(from)s AND s.bucket < %(to)s;

-- name: pump_run_minutes
-- T5 dla pompy (L10): minuty pracy = wszystkie próbki obrotów w minucie > 0 (K4-D2), z surowych pomiarów.
SELECT count(*) FILTER (WHERE n_pos = n AND n > 0) AS run_min, count(*) FILTER (WHERE NOT (n_pos = n AND n > 0)) AS off_min,
       min(minute) FILTER (WHERE n_pos = n AND n > 0) AS first_run_start
FROM (SELECT date_trunc('minute', m.time) AS minute, count(*) AS n, count(*) FILTER (WHERE m.value > 0) AS n_pos
      FROM measurements m
      WHERE m.device_id = %(device)s AND m.metric = 'speed' AND m.time >= %(from)s AND m.time < %(to)s
      GROUP BY 1) x;

-- name: device_state_now
-- T4 / Q08: stan z ostatniej zakończonej minuty przed „teraz”; wiek ostatniego odczytu mocy.
SELECT (SELECT s.state FROM energy_state_1m s WHERE s.device_id = %(device)s AND s.bucket + INTERVAL '1 minute' <= %(now)s
        ORDER BY s.bucket DESC LIMIT 1) AS state,
       extract(epoch FROM %(now)s::timestamptz - (SELECT max(m.time) FROM measurements m
                                                  WHERE m.device_id = %(device)s AND m.metric = 'active_power'
                                                    AND m.time <= %(now)s)) AS reading_age_s;

-- name: events_open
-- T6 / Q10: otwarte w chwili „teraz”: otwarte przed nią i niezamknięte do niej.
SELECT id, category FROM events
WHERE opened_at <= %(now)s AND (closed_at IS NULL OR closed_at > %(now)s)
ORDER BY id;

-- name: events_in_period
-- T6 / Q11: zdarzenia trwające w zakresie (przecięcie czasu trwania z [od, do)), otwarte nie później niż „teraz”.
SELECT id FROM events
WHERE (%(device)s::text IS NULL OR device_id = %(device)s)
  AND opened_at < %(to)s AND coalesce(closed_at, 'infinity') > %(from)s AND opened_at <= %(now)s
ORDER BY id;
