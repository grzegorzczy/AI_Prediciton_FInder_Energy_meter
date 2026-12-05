-- E6 pomiar wstępny: wpływ na produkcję po fakcie, jedna faza na wywołanie (e6-pomiary-wstepne-plan.md rozdz. 2, uwaga U1).
-- Tylko SELECT, konto app_reader, limit 60 s. Bez id urządzeń w pliku (zasada 3) – parametry psql -v:
--   phase (etykieta), from, to (ISO z phases.csv), plc (plc.id), link (plc.link_metric), meters (id liczników real, po przecinku).
-- Wywołuje run_bench.sh na końcu nocy dla każdej fazy:
--   docker exec -i aip-timescaledb psql -U app_reader -d energy -X -q -At -F ';' -v phase=A -v from=... -v to=... \
--     -v plc=... -v link=... -v meters=... < tests/bench/impact_report.sql
-- Wynik: wiersze "faza;miara;wartość".
-- S1 (U1) liczony z `link_status` (publikowany co 1 s zawsze, także przy błędzie licznika i niedostępnym PLC);
-- sekundy z meter_status ≠ 0 osobno; odstępy odczytów `voltage` liczników – tylko informacyjnie.
SET statement_timeout = '60s';

-- 1. link_status: odstępy (z minutą przed fazą, żeby złapać lukę na granicy), wartości ≠ 0, ogon do końca fazy
WITH s AS (
    SELECT time, value, time - lag(time) OVER (ORDER BY time) AS gap
    FROM measurements
    WHERE device_id = :'plc' AND metric = :'link'
      AND time >= :'from'::timestamptz - interval '1 minute' AND time < :'to'::timestamptz
), a AS (
    SELECT count(*) AS n,
           max(extract(epoch FROM gap)) AS gmax,
           percentile_cont(0.99) WITHIN GROUP (ORDER BY extract(epoch FROM gap)) AS gp99,
           count(*) FILTER (WHERE gap > interval '2 seconds') AS g2,
           count(*) FILTER (WHERE gap > interval '5 seconds') AS g5,
           count(*) FILTER (WHERE value <> 0) AS nonzero,
           extract(epoch FROM (:'to'::timestamptz - max(time))) AS tail
    FROM s
    WHERE time >= :'from'::timestamptz
)
SELECT :'phase', x.k, x.v
FROM a, LATERAL (VALUES
    ('link_samples', n::text),
    ('link_gap_max_s', coalesce(round(gmax::numeric, 2)::text, '')),
    ('link_gap_p99_s', coalesce(round(gp99::numeric, 2)::text, '')),
    ('link_gaps_over_2s', g2::text),
    ('link_gaps_over_5s', g5::text),
    ('link_nonzero_samples', nonzero::text),
    ('link_tail_s', coalesce(round(tail::numeric, 2)::text, ''))
) AS x(k, v);

-- 2. meter_status ≠ 0: liczba próbek (1 próbka/s ≈ sekundy) dla każdego licznika real
SELECT :'phase', 'meter_status_nonzero_s:' || device_id, (count(*) FILTER (WHERE value <> 0))::text
FROM measurements
WHERE device_id = ANY (string_to_array(:'meters', ',')) AND metric = 'meter_status'
  AND time >= :'from'::timestamptz AND time < :'to'::timestamptz
GROUP BY device_id
ORDER BY device_id;

-- 3. Odstępy odczytów napięcia liczników real (informacyjnie)
WITH s AS (
    SELECT device_id, time, time - lag(time) OVER (PARTITION BY device_id ORDER BY time) AS gap
    FROM measurements
    WHERE device_id = ANY (string_to_array(:'meters', ',')) AND metric = 'voltage'
      AND time >= :'from'::timestamptz - interval '1 minute' AND time < :'to'::timestamptz
), a AS (
    SELECT device_id,
           max(extract(epoch FROM gap)) AS gmax,
           percentile_cont(0.99) WITHIN GROUP (ORDER BY extract(epoch FROM gap)) AS gp99,
           count(*) FILTER (WHERE gap > interval '2 seconds') AS g2
    FROM s
    WHERE time >= :'from'::timestamptz
    GROUP BY device_id
)
SELECT :'phase', x.k || ':' || device_id, x.v
FROM a, LATERAL (VALUES
    ('voltage_gap_max_s', coalesce(round(gmax::numeric, 2)::text, '')),
    ('voltage_gap_p99_s', coalesce(round(gp99::numeric, 2)::text, '')),
    ('voltage_gaps_over_2s', g2::text)
) AS x(k, v)
ORDER BY device_id, x.k;

-- 4. Wiersze na sekundę osobno real / sim w pełnych oknach 10 s (odniesienie ok. 20 i 29 wiadomości/s)
WITH b AS (
    SELECT time_bucket('10 seconds', time) AS t, source, count(*) / 10.0 AS rps
    FROM measurements
    WHERE time >= :'from'::timestamptz AND time < :'to'::timestamptz
    GROUP BY 1, 2
), a AS (
    SELECT source, count(*) AS windows, min(rps) AS rmin, avg(rps) AS ravg, max(rps) AS rmax
    FROM b
    WHERE t >= :'from'::timestamptz AND t + interval '10 seconds' <= :'to'::timestamptz
    GROUP BY source
)
SELECT :'phase', x.k || ':' || source, x.v
FROM a, LATERAL (VALUES
    ('rows_per_s_windows', windows::text),
    ('rows_per_s_min', round(rmin, 1)::text),
    ('rows_per_s_avg', round(ravg, 1)::text),
    ('rows_per_s_max', round(rmax, 1)::text)
) AS x(k, v)
ORDER BY source, x.k;
