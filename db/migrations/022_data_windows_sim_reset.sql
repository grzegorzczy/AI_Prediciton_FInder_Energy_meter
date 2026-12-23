-- 022_data_windows_sim_reset: wymiana łożyska symulowanej pompy (E5-k7c cz. 2, D12 [b], 23.12.2026 ok. 09:24 czasu lokalnego,
-- pompa w pracy). Granice z bazy i logów, UTC.
-- 1. sim_reset: odtworzenie simulator i analytics z nową `bearing_installed_at` = 2026-12-23T08:45:00Z (x = 0, drgania ok.
--    1,1 mm/s); luka sim 08:24:37–08:24:44 (ostatni wiersz vibration_rms pompy przed restartem i pierwszy po; liczniki sim – te
--    same chwile). Wyłączona tylko luka restartu – minuty po niej to dane nowego łożyska (K7-U4). Dane real bez przerwy
--    (największy odstęp 1,0 s w 08:20–08:30).
-- 2. sim_backfill: sim-fill-gaps.sh --from 08:24 --to 08:30 – 20 brakujących minut urządzeń przed, 7 200 wiadomości, po 0; czas
--    pracy narzędzia 08:26:54.427–08:27:00.800. Minuta pompy 08:24 zostaje z 54 z 60 próbek (narzędzie uzupełnia brakujące
--    minuty, nie sekundy – jak 020). Koniec zakresu był po chwili uruchomienia: minuty 08:26–08:29 wysłało narzędzie, a nie tryb
--    na żywo; wartości są te same (próbki liczone deterministycznie z seed, urządzenia i chwili – jedno wejście, samples.py),
--    duplikaty z trybu na żywo pominął ON CONFLICT DO NOTHING.
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES
    ('2026-12-23 08:24:37+00', '2026-12-23 08:24:44+00', 'sim_reset',
     'Wymiana lozyska (symulacja, E5-k7c): nowa bearing_installed_at 2026-12-23T08:45Z; wylaczona tylko luka restartu symulatora', TRUE),
    ('2026-12-23 08:26:54.427+00', '2026-12-23 08:27:00.800+00', 'sim_backfill',
     'Uzupelnienie luki symulatora po wymianie lozyska (E5-k7c, liczniki i pompa)', FALSE);
