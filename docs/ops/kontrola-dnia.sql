-- Kontrola dnia (etap 4, kryterium „koszt jednego dnia zgadza się z ręcznym wyliczeniem”, e4-decyzje.md): energia na godzinę lokalną
-- policzona WPROST z surowych measurements – bez agregatów energy_1m i bez usługi analytics (niezależna ścieżka).
-- Energia godziny = Σ mocy czynnej obecnych próbek × okres próbek (devices.meta.poll_interval_s) / 3600 [Wh]; godzina bez próbek
-- = puste pole (brak danych ≠ 0). Godziny lokalne Europe/Warsaw (doba 23/24/25 h); przesunięcie Polski jest pełnogodzinne, więc
-- godzina lokalna = godzina UTC przesunięta o 1 lub 2 h.
-- Użycie (na IPC, wynik CSV dla arkusza – kWh × cena godziny, SUMA.ILOCZYNÓW):
--   docker exec -i aip-timescaledb psql -U postgres -d energy -v day=2026-11-25 --csv < docs/ops/kontrola-dnia.sql > kontrola.csv
-- Okres próbek z bieżącego devices.meta (jak w usłudze) – po zmianie poll_interval_s obie ścieżki trzeba liczyć ze starą wartością.
-- Doba 25 h (październik): dwa wiersze „02:00” lokalnie – rozróżnia je kolumna godzina_utc.
\set QUIET on
SET TIME ZONE 'UTC';
WITH bounds AS (
    SELECT ((:'day')::date::timestamp AT TIME ZONE 'Europe/Warsaw')     AS s,
           (((:'day')::date + 1)::timestamp AT TIME ZONE 'Europe/Warsaw') AS e
), hours AS (
    SELECT generate_series(b.s, b.e - INTERVAL '1 hour', INTERVAL '1 hour') AS h FROM bounds b
), devs AS (
    SELECT device_id, source, (meta ->> 'poll_interval_s')::float8 AS poll
    FROM devices WHERE kind = 'energy_meter' AND enabled
), raw AS (
    SELECT m.device_id, date_trunc('hour', m.time) AS h, sum(m.value) AS power_sum, count(*) AS samples
    FROM measurements m, bounds b
    WHERE m.metric = 'active_power' AND m.time >= b.s AND m.time < b.e
    GROUP BY 1, 2
)
SELECT dv.device_id,
       dv.source,
       to_char(hr.h AT TIME ZONE 'Europe/Warsaw', 'YYYY-MM-DD HH24:MI') AS godzina_lokalna,
       to_char(hr.h, 'YYYY-MM-DD"T"HH24:MI"Z"')                         AS godzina_utc,
       CASE WHEN r.samples > 0 THEN round((r.power_sum * dv.poll / 3600.0)::numeric, 3) END AS energia_wh,
       COALESCE(r.samples, 0)                                           AS probki
FROM devs dv
CROSS JOIN hours hr
LEFT JOIN raw r ON r.device_id = dv.device_id AND r.h = hr.h
ORDER BY dv.device_id, hr.h;
