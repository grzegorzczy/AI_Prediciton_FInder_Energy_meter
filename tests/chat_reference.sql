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

-- name: measurement_raw
-- T8 / Q14, Q15: min / średnia / maks. z SUROWYCH pomiarów (nie z agregatów) i minuta wystąpienia min / maks.
SELECT min(value) AS min, max(value) AS max, avg(value) AS avg, count(*) AS samples,
       (SELECT date_trunc('minute', m2.time) FROM measurements m2 WHERE m2.device_id = %(device)s AND m2.metric = %(metric)s
          AND m2.time >= %(from)s AND m2.time < %(to)s ORDER BY m2.value ASC, m2.time LIMIT 1) AS at_min,
       (SELECT date_trunc('minute', m2.time) FROM measurements m2 WHERE m2.device_id = %(device)s AND m2.metric = %(metric)s
          AND m2.time >= %(from)s AND m2.time < %(to)s ORDER BY m2.value DESC, m2.time LIMIT 1) AS at_max
FROM measurements
WHERE device_id = %(device)s AND metric = %(metric)s AND time >= %(from)s AND time < %(to)s;

-- name: measurement_by_local_day
-- T8 group_by day: doba lokalna z surowych pomiarów.
SELECT (time AT TIME ZONE %(tz)s)::date AS day, min(value) AS min, max(value) AS max, avg(value) AS avg
FROM measurements
WHERE device_id = %(device)s AND metric = %(metric)s AND time >= %(from)s AND time < %(to)s
GROUP BY 1 ORDER BY 1;

-- name: minutes_outside_band
-- T8 agg outside_band (L7): minuty z danymi i minuty, w których którakolwiek próbka napięcia jest poza [low, high]
-- (jak panel „Poza pasmem U [min]”: min albo maks. minuty poza pasmem); częstotliwość – średnia minuty poza pasmem.
SELECT count(*) AS data_minutes,
       count(*) FILTER (WHERE CASE WHEN %(metric)s = 'voltage' THEN mn < %(low)s OR mx > %(high)s
                                   ELSE av < %(low)s OR av > %(high)s END) AS outside_minutes
FROM (SELECT date_trunc('minute', time) AS minute, min(value) AS mn, max(value) AS mx, avg(value) AS av
      FROM measurements WHERE device_id = %(device)s AND metric = %(metric)s AND time >= %(from)s AND time < %(to)s
      GROUP BY 1) x;

-- name: reactive_integral
-- T8 reactive_energy (L6): całka mocy biernej [varh] = Σ Q × okres próbek / 3600, osobno Q > 0 i |Q < 0|.
SELECT sum(value) FILTER (WHERE value > 0) * %(poll)s / 3600.0 AS pos_varh,
       abs(sum(value) FILTER (WHERE value < 0)) * %(poll)s / 3600.0 AS neg_varh
FROM measurements
WHERE device_id = %(device)s AND metric = 'reactive_power' AND time >= %(from)s AND time < %(to)s;

-- name: pump_condition_now
-- T7 / Q12, Q13: najwyższe otwarte zdarzenie machine, średnia drgań z 60 ostatnich minut pracy (surowe pomiary: minuta pracy =
-- wszystkie próbki obrotów > 0), ostatni wiersz trend_daily.
SELECT (SELECT severity FROM events WHERE device_id = %(device)s AND category = 'machine' AND opened_at <= %(now)s
          AND (closed_at IS NULL OR closed_at > %(now)s)
        ORDER BY array_position(ARRAY['info', 'warning', 'alarm', 'critical'], severity) DESC LIMIT 1) AS level,
       (SELECT avg(v) FROM (
            SELECT avg(m.value) AS v FROM measurements m
            WHERE m.device_id = %(device)s AND m.metric = 'vibration_rms' AND m.time < date_trunc('minute', %(now)s::timestamptz)
              AND m.time > %(now)s::timestamptz - INTERVAL '7 days'
              AND date_trunc('minute', m.time) IN (
                  SELECT date_trunc('minute', s.time) FROM measurements s
                  WHERE s.device_id = %(device)s AND s.metric = 'speed' AND s.time > %(now)s::timestamptz - INTERVAL '7 days'
                  GROUP BY 1 HAVING bool_and(s.value > 0))
            GROUP BY date_trunc('minute', m.time) ORDER BY date_trunc('minute', m.time) DESC LIMIT 60) r) AS vibration,
       (SELECT days_to_target FROM trend_daily WHERE device_id = %(device)s AND metric = 'vibration'
          AND local_day <= (%(now)s::timestamptz AT TIME ZONE %(tz)s)::date ORDER BY local_day DESC LIMIT 1) AS days_to_target;

-- name: data_quality_minutes
-- T9 / Q16: sekundy błędu licznika i braku próbki, pokrycie (do 31 dni – z minut).
SELECT sum(meter_error_s) AS meter_error_s, sum(gap_s) AS gap_s, count(*) FILTER (WHERE state = 'no_data') AS no_data_minutes
FROM energy_state_1m
WHERE device_id = %(device)s AND bucket >= %(from)s AND bucket < %(to)s;

-- name: meter_error_codes
-- T9 (L8): próbki wg kodu błędu licznika i sekundy PLC offline (link_status ≠ 0) z surowych pomiarów.
SELECT (SELECT count(*) FROM measurements WHERE device_id = %(device)s AND metric = 'meter_error_code' AND value = 5
          AND time >= %(from)s AND time < %(to)s) AS code5_samples,
       (SELECT count(*) FROM measurements WHERE device_id = 'plc-01' AND metric = 'link_status' AND value <> 0
          AND time >= %(from)s AND time < %(to)s) AS link_bad_samples;

-- name: data_windows_in_period
-- T9: okna data_windows przecinające zakres; zdarzenia diagnostyki danych w zakresie.
SELECT (SELECT array_agg(id ORDER BY id) FROM data_windows WHERE start_time < %(to)s AND end_time > %(from)s) AS windows,
       (SELECT array_agg(id ORDER BY id) FROM events WHERE category = 'data' AND opened_at < %(to)s AND opened_at <= %(now)s
          AND coalesce(closed_at, 'infinity') > %(from)s) AS data_events;

-- name: daily_estimate_kwh
-- T11 (D15): doba lokalna × urządzenie z minut – energia z uzupełnieniem = energia / pokrycie doby (pokrycie ≥ 50 %),
-- suma urządzeń na dobę; tylko doby, w których każde urządzenie ma szacunek.
SELECT local_day, sum(wh / 1000.0 / cov) AS kwh, sum(zl / cov) AS zl FROM (
    SELECT local_day, device_id, wh, zl,
           cov_min * 60.0 / extract(epoch FROM ((local_day + 1)::timestamp AT TIME ZONE %(tz)s)
                                              - (local_day::timestamp AT TIME ZONE %(tz)s)) AS cov
    FROM (SELECT (s.bucket AT TIME ZONE %(tz)s)::date AS local_day, s.device_id, sum(s.energy_wh) AS wh, sum(s.cost_zl) AS zl,
                 sum(s.coverage) AS cov_min
          FROM energy_state_1m s
          WHERE s.device_id = ANY(%(devices)s::text[]) AND s.bucket >= %(from)s AND s.bucket < %(to)s
          GROUP BY 1, 2) g
) x
WHERE cov >= 0.5
GROUP BY local_day HAVING count(*) = cardinality(%(devices)s::text[])
ORDER BY local_day;

-- name: sql_cost_by_day
-- k5 Q18: koszt każdej doby (czas polski) urządzenia w zakresie dób [from, to) – harness bierze największe.
SELECT s.local_day AS day, sum(s.cost_zl) AS cost_zl
FROM energy_state_1m s
WHERE s.device_id = %(device)s AND s.local_day >= %(from)s AND s.local_day < %(to)s
GROUP BY 1 ORDER BY 1;

-- name: sql_weekday_avg_energy
-- k5 Q18a: średnia dobowa energia na dzień tygodnia (ISO) – suma doby, potem średnia dób tego samego dnia tygodnia.
SELECT extract(isodow FROM d.day) AS isodow, avg(d.energy_kwh) AS avg_kwh
FROM (SELECT s.local_day AS day, sum(s.energy_wh) / 1000.0 AS energy_kwh FROM energy_state_1m s
      WHERE s.device_id = %(device)s AND s.local_day >= %(from)s AND s.local_day < %(to)s GROUP BY 1) d
GROUP BY 1 ORDER BY 1;

-- name: sql_workday_avg_cost
-- k5 Q18b: średni koszt doby roboczej (day_type workday – bez sobót, niedziel i świąt).
SELECT avg(d.cost_zl) AS avg_cost_zl
FROM (SELECT s.local_day, sum(s.cost_zl) AS cost_zl FROM energy_state_1m s
      WHERE s.device_id = %(device)s AND s.local_day >= %(from)s AND s.local_day < %(to)s AND s.day_type = 'workday'
      GROUP BY 1) d;
