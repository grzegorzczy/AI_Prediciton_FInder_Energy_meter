-- 016_data_windows_e4_k4: okna wdrożenia analityki (E4-k4, 30.11.2026). Granice z bazy i logów, UTC.
-- 1. deploy: restart ingest (bez luki – sesja trwała brokera), collector (luka real 17:14:26.354–17:14:29.555, 3,2 s) i symulatora
--    z nowym kodem (E3-O1, święta od 24.12.2026). Okno = luka danych real.
-- 2. sim_backfill: --fill-gaps luki symulatora (start z przeliczeniem pamięci sum dobowych 54 s; luka sim 17:15:11–17:16:07, wysłano
--    4 320 wiadomości liczników, po 0 brakujących minut) – czas pracy narzędzia 17:17:51.628–17:18:03.748 (tylko adnotacja, K4-U3).
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES
    ('2026-11-30 17:14:26.354+00', '2026-11-30 17:14:29.555+00', 'deploy',
     'Wdrozenie analityki E4-k4: restart ingest, collector, symulator (nowy kod i config), luka w danych real 3,2 s', TRUE),
    ('2026-11-30 17:17:51.628+00', '2026-11-30 17:18:03.748+00', 'sim_backfill',
     'Uzupelnienie luki symulatora po restarcie (start 54 s z przeliczeniem sum dobowych)', FALSE);
