-- 017_data_windows_e4_k4b: wdrożenie postojów pakowaczki w symulatorze (E4-k4b, 1.12.2026 ok. 00:28 czasu lokalnego). UTC.
-- Restart tylko symulatora: start 56 s (przeliczenie pamięci sum dobowych – nowe parametry modelu), luka sim 23:27:47–23:28:45;
-- dane real bez przerwy (20 wierszy/s). --fill-gaps: liczniki 16 -> 0 brakujących minut urządzeń (5 760 wiadomości), pompa 1 -> 0.
-- Okno = czas pracy narzędzia (tylko adnotacja obciążenia, K4-U3); bez okna deploy – brak luki danych real.
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES
    ('2026-11-30 23:29:09.403+00', '2026-11-30 23:29:22.617+00', 'sim_backfill',
     'Uzupelnienie luki symulatora po restarcie z postojami pakowaczki (E4-k4b, start 56 s)', FALSE);
