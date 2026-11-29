-- 014_data_windows_k7: okna E3-k7 z 28.11.2026 (K7-U4: jedna migracja na restart, wdrożenie i wgrywanie historii). Granice z bazy i logów, UTC.
-- 1. Restart IPC (raport e3-k7b-pilot): ostatni wiersz real przed luką 12:13:31.156, pierwszy po starcie stosu 12:14:13.195 (luka 42 s).
-- 2. Wdrożenie R-1 (f767048, migracje 012-013, odtworzenie collectora): luka real 12:41:00.159-12:41:16.358 (16 s).
-- 3. sim_backfill pilotażu: start narzędzia 12:43:32.234 (liczniki, 1 doba) do końca --fill-gaps 13:06:42.886.
-- 4. sim_backfill nocy: start liczników 17:11:15.805, koniec pompy 22:30:38.144 (logi narzędzia, strażnik K7-U1 bez zatrzymania).
--    Dane real 17:11:00-22:31:00: 19 200/19 200 sekund z wierszami, żadnej luki > 3 s; 112 sekund z samą diagnostyką Findera (COMM_ERROR RS485
--    PLC-licznik, seria od 17:05:24, czyli przed startem wgrywania) to stan licznika zapisany w meter_status, nie luka – bez osobnego okna.
-- sim_backfill = tylko adnotacja obciążenia komputera (K4-U3), więc exclude_from_analytics = FALSE. Stare migracje bez zmian (sumy kontrolne).

INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES
    ('2026-11-28 12:13:31.156+00', '2026-11-28 12:14:13.195+00', 'ipc_reboot',
     'Restart komputera przemyslowego (E3-k7b, po dopisaniu konta symulatora), luka w danych real 42 s', TRUE),
    ('2026-11-28 12:41:00.159+00', '2026-11-28 12:41:16.358+00', 'deploy',
     'Wdrozenie R-1 (migracje 012-013, odtworzenie collectora i symulatora), luka w danych real 16 s', TRUE),
    ('2026-11-28 12:43:32.234+00', '2026-11-28 13:06:42.886+00', 'sim_backfill',
     'Pilotaz wgrywania historii symulatora (liczniki, 1 doba) i --fill-gaps (obciazenie komputera)', FALSE),
    ('2026-11-28 17:11:15.805+00', '2026-11-28 22:30:38.144+00', 'sim_backfill',
     'Nocne wgrywanie historii symulatora: liczniki od 13.11, pompa od 04.09 (obciazenie komputera)', FALSE);
