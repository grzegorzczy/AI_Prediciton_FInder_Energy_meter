-- Cofnięcie migracji 021_chat (E6-k8, droga powrotu). NIE jest migracją (katalog db/rollback, migrate.py go nie czyta).
-- Uruchamiane wyłącznie po decyzji Grzegorza; 021 tylko dodaje obiekty, więc zwykle może zostać (plan k8, pkt 6).
-- Przed użyciem: `docker compose stop chat`. Kasuje dziennik chat_log (pytania i odpowiedzi czatu) – nieodwracalnie.
-- Po cofnięciu NIE uruchamiaj usługi migrate z kodu etapu 6 (odtworzy role i 021); powrót kodu do 8a38304 albo ponowne 021.
-- Uruchomienie (konto właściciela bazy, w kontenerze bazy – bez haseł w poleceniu):
--   docker exec -i aip-timescaledb sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < db/rollback/021_chat_down.sql
BEGIN;
DROP VIEW IF EXISTS chat_devices, chat_energy_minute, chat_energy_daily, chat_events, chat_pump_minute, chat_trend_daily,
                    chat_data_windows, chat_tariffs;
SELECT remove_retention_policy('chat_log', if_exists => true)
WHERE to_regclass('chat_log') IS NOT NULL;
DROP TABLE IF EXISTS chat_log;
DELETE FROM schema_migrations WHERE version = 21;
-- Role czatu (tworzy migrate.py, nie 021): uprawnienia w tej bazie i na bazie, potem same role.
DO $$
DECLARE r TEXT;
BEGIN
    FOREACH r IN ARRAY ARRAY['app_chat', 'app_chat_sql', 'app_chat_log'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('DROP OWNED BY %I', r);
            EXECUTE format('DROP ROLE %I', r);
        END IF;
    END LOOP;
END $$;
COMMIT;
