-- 020_data_windows_e5_k5: wdrożenie oceny stanu (E5-k5, 2.12.2026 ok. 10:04 czasu lokalnego, pompa w pracy). Granice z bazy
-- i logów, UTC.
-- 1. deploy: restart tylko symulatora (nowy kod i config z blokiem `condition`), start ok. 6 s; luka sim 09:04:30–09:04:37
--    (ostatnia próbka starego procesu i pierwsza nowego). Dane real bez przerwy (19,7 wiersza/s przed i po). Analityka zatrzymana
--    09:06:11–09:07:02 (przebieg wsteczny oceny stanu) – bez luki w danych, energia doliczyła minuty po starcie.
-- 2. sim_backfill: --fill-gaps 08:59–09:10 – liczniki: 24 brakujące minuty urządzeń przed, 8 640 wiadomości, po 0; pompa: 3 przed,
--    15 wiadomości, po 0. Czas pracy narzędzia 09:05:54.213–09:06:10.065 (tylko adnotacja obciążenia, K4-U3). Minuta pompy 09:04
--    zostaje z 54 z 60 próbek (narzędzie uzupełnia brakujące minuty, nie sekundy) – stan „run”, cechy obecne, ocena bez zmian.
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES
    ('2026-12-02 09:04:30+00', '2026-12-02 09:04:37+00', 'deploy',
     'Wdrozenie oceny stanu E5-k5: restart symulatora (nowy kod i config), luka sim 7 s; dane real bez przerwy', TRUE),
    ('2026-12-02 09:05:54.213+00', '2026-12-02 09:06:10.065+00', 'sim_backfill',
     'Uzupelnienie luki symulatora po restarcie (E5-k5, liczniki i pompa)', FALSE);
