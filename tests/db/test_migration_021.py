"""E6-k2: migracja 021 – role czatu (D6), widoki chat_* (D5, L9), chat_log (D11), decyzja 5.12 (app_reader bez chat_log)."""
from __future__ import annotations

import json
import time

import psycopg
import pytest

from dbtools import METER, admin_connect, role_connect, seed_devices

CHAT_VIEWS = {"chat_devices", "chat_energy_minute", "chat_energy_daily", "chat_events", "chat_pump_minute", "chat_trend_daily",
              "chat_data_windows", "chat_tariffs"}
TOOL_RELATIONS = {"devices", "measurements", "energy_1m", "energy_1h", "energy_ext_1m", "energy_ext_1h", "energy_daily_check",
                  "pump_1m", "pump_1m_calc", "energy_state_1m", "energy_daily", "tariffs", "data_windows", "events",
                  "trend_daily", "anomaly_scores", "anomaly_models"}
CHAT_ROLES = ("app_chat", "app_chat_sql", "app_chat_log")
PRIVS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
TOOL_FUNCTIONS = ("machine_states(timestamptz, timestamptz, text)", "energy_1m_calc_range(timestamptz, timestamptz, text)",
                  "reactive_1h_calc_range(timestamptz, timestamptz, text)")


def _relations(conn, schema="public") -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relkind IN ('r', 'v', 'm', 'p', 'f') ORDER BY 1", (schema,)).fetchall()]


def _expected(role: str, rel: str) -> set[str]:
    if role == "app_chat":
        return {"SELECT"} if rel in TOOL_RELATIONS | CHAT_VIEWS else set()
    if role == "app_chat_sql":
        return {"SELECT"} if rel in CHAT_VIEWS else set()
    if role == "app_chat_log":
        return {"INSERT"} if rel == "chat_log" else set()                    # SELECT tylko kolumn id, time (test niżej)
    raise AssertionError(role)


def test_privilege_matrix_of_chat_roles(admin):
    """Rola × każda relacja schematu public × SELECT/INSERT/UPDATE/DELETE – dokładnie uprawnienia z D6."""
    rels = _relations(admin)
    assert CHAT_VIEWS | {"chat_log"} <= set(rels)
    assert {r for r in rels if r.startswith("chat_")} == CHAT_VIEWS | {"chat_log"}      # nic ponad plan k2
    wrong = []
    for role in CHAT_ROLES:
        for rel in rels:
            got = {p for p in PRIVS if admin.execute("SELECT has_table_privilege(%s, %s, %s)",
                                                     (role, f"public.{rel}", p)).fetchone()[0]}
            if got != _expected(role, rel):
                wrong.append((role, rel, sorted(got), sorted(_expected(role, rel))))
    assert wrong == []


def test_chat_log_is_not_readable_by_other_roles(admin):
    # decyzja 5.12: app_reader (Grafana) nie czyta chat_log; ingest i analityka też nie
    for role in ("app_reader", "app_writer", "app_analytics", "app_chat", "app_chat_sql"):
        for priv in PRIVS:
            assert not admin.execute("SELECT has_table_privilege(%s, 'chat_log', %s)", (role, priv)).fetchone()[0], (role, priv)


def test_reader_still_blocked_from_chat_log_after_next_migrate(pg, migrated_db, run_migrate, role_passwords):
    # migrate.py co start robi GRANT SELECT ON ALL TABLES TO app_reader – bez wyjątku cofnąłby REVOKE z 021
    assert run_migrate(migrated_db).returncode == 0
    with role_connect(pg, migrated_db, "app_reader", role_passwords["app_reader"]) as reader:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute("SELECT count(*) FROM chat_log")
        assert reader.execute("SELECT count(*) FROM chat_devices").fetchone()[0] == 0      # widoki chat_* – nieszkodliwe


def test_chat_sql_reads_only_chat_views(chat_sql):
    for view in sorted(CHAT_VIEWS):
        chat_sql.execute(f"SELECT * FROM {view} LIMIT 1")
    for rel in sorted(TOOL_RELATIONS | {"chat_log", "schema_migrations", "condition_state"}):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            chat_sql.execute(f"SELECT 1 FROM {rel} LIMIT 1")
    for fn in ("machine_states(now() - interval '1 hour', now())", "energy_1m_calc_range(now() - interval '1 hour', now())"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            chat_sql.execute(f"SELECT * FROM {fn}")


DATA_PREFIXES = ("_hyper_", "_materialized_hypertable_", "compress_hyper_", "_compressed_hypertable_", "_partial_view_",
                 "_direct_view_")


def test_chat_sql_reads_nothing_with_data_in_timescale_internal_schema(admin):
    # druga linia obrony (D5): chunki hypertabel, tabele materializacji i widoki częściowe agregatów. Co rola może czytać w tym
    # schemacie, to wyłącznie tabele katalogu TimescaleDB z SELECT dla PUBLIC (np. bgw_job_stat – statystyki zadań, bez danych).
    admin.execute("INSERT INTO chat_log (session_id, question, provider, status, app_version) "
                  "VALUES ('s', 'q', 'ollama', 'refused', 't')")                  # chunk chat_log też istnieje
    internal = _relations(admin, "_timescaledb_internal")
    assert [r for r in internal if r.startswith("_materialized_hypertable_")] and [r for r in internal if r.startswith("_hyper_")]
    readable = {rel for rel in internal for priv in PRIVS
                if admin.execute("SELECT has_table_privilege('app_chat_sql', %s, %s)",
                                 (f"_timescaledb_internal.{rel}", priv)).fetchone()[0]}
    assert not [r for r in readable if r.startswith(DATA_PREFIXES)], readable
    for rel in readable:                                                  # tylko odczyt katalogu, nic więcej
        assert {p for p in PRIVS if admin.execute("SELECT has_table_privilege('app_chat_sql', %s, %s)",
                                                  (f"_timescaledb_internal.{rel}", p)).fetchone()[0]} == {"SELECT"}, rel


def test_chat_log_chunks_stay_closed_after_next_migrate(pg, migrated_db, run_migrate, role_passwords):
    """Review k2 W1: GRANT SELECT ON ALL TABLES (migrate.py) schodzi na chunki – REVOKE w final_grants też musi."""
    with admin_connect(pg, migrated_db) as conn:
        conn.execute("INSERT INTO chat_log (session_id, question, provider, status, app_version) "
                     "VALUES ('s', 'pytanie', 'ollama', 'refused', 't')")
    assert run_migrate(migrated_db).returncode == 0
    with admin_connect(pg, migrated_db) as conn:
        chunks = [f"{s}.{n}" for s, n in conn.execute(
            "SELECT chunk_schema, chunk_name FROM timescaledb_information.chunks WHERE hypertable_name = 'chat_log'").fetchall()]
        assert chunks
        for chunk in chunks:
            for role in ("app_reader", "app_chat", "app_chat_sql", "app_writer", "app_analytics"):
                assert not conn.execute("SELECT has_table_privilege(%s, %s, 'SELECT')", (role, chunk)).fetchone()[0], (role, chunk)
            assert not conn.execute("SELECT has_column_privilege('app_chat_log', %s, 'question', 'SELECT')",
                                    (chunk,)).fetchone()[0]
    with role_connect(pg, migrated_db, "app_reader", role_passwords["app_reader"]) as reader:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute(f"SELECT question FROM {chunks[0]}")


def test_chat_log_sequence_and_temp_tables(admin, chat, chat_sql):
    for role in ("app_reader", "app_chat", "app_chat_sql", "app_writer", "app_analytics"):
        for priv in ("USAGE", "SELECT", "UPDATE"):
            assert not admin.execute("SELECT has_sequence_privilege(%s, 'chat_log_id_seq', %s)", (role, priv)).fetchone()[0]
    assert admin.execute("SELECT has_sequence_privilege('app_chat_log', 'chat_log_id_seq', 'USAGE')").fetchone()[0]
    for conn in (chat, chat_sql):                                          # REVOKE ALL ON DATABASE FROM PUBLIC: bez TEMP
        conn.execute("SET default_transaction_read_only = off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TEMP TABLE zly (a int)")


def test_chat_tools_role_reads_tool_tables_and_functions(chat):
    for rel in sorted(TOOL_RELATIONS | CHAT_VIEWS):
        chat.execute(f"SELECT 1 FROM {rel} LIMIT 1")
    chat.execute("SELECT * FROM machine_states(now() - interval '1 hour', now())")
    chat.execute("SELECT * FROM energy_1m_calc_range(now() - interval '1 hour', now())")
    chat.execute("SELECT * FROM reactive_1h_calc_range(now() - interval '2 hours', now())")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        chat.execute("SELECT 1 FROM chat_log")


def test_tool_functions_execute_only_for_chat_tools_among_chat_roles(admin):
    for fn in TOOL_FUNCTIONS:
        got = {r: admin.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE')", (r, fn)).fetchone()[0] for r in CHAT_ROLES}
        assert got == {"app_chat": True, "app_chat_sql": False, "app_chat_log": False}, fn


@pytest.mark.parametrize("fixture", ["chat", "chat_sql"])
def test_reading_chat_roles_cannot_write(request, fixture):
    conn = request.getfixturevalue(fixture)
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):            # pierwsza bariera: tylko odczyt domyślnie
        conn.execute("INSERT INTO chat_log (session_id, question, provider, status, app_version) "
                     "VALUES ('s', 'q', 'ollama', 'refused', 't')")
    conn.execute("SET default_transaction_read_only = off")                # granica to uprawnienia, nie ustawienie sesji
    for statement in (
        "INSERT INTO chat_log (session_id, question, provider, status, app_version) VALUES ('s', 'q', 'ollama', 'refused', 't')",
        "INSERT INTO devices (device_id, name, site, line, kind, source) VALUES ('x', 'x', 'x', 'x', 'plc', 'real')",
        "UPDATE events SET message = 'x'",
        "DELETE FROM data_windows",
        "CREATE TABLE chat_zly (a int)",
        "CREATE VIEW chat_zly AS SELECT 1",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_chat_log_role_inserts_and_reads_back_only(chat_log):
    row = chat_log.execute(
        "INSERT INTO chat_log (session_id, question, provider, model, path, tool_or_sql, tool_args, status, confidence, "
        "app_version) VALUES ('s1', 'Ile energii?', 'ollama', 'qwen', 'tool', 'energy_summary', %s, 'ok', 'high', 'k2') "
        "RETURNING id, time", (json.dumps({"device": "sim_mieszalnik"}),)).fetchone()
    assert row[0] >= 1
    assert chat_log.execute("SELECT id, time FROM chat_log").fetchall()[0][0] == row[0]   # tylko id i czas (RETURNING)
    for statement in ("UPDATE chat_log SET answer = 'x'", "DELETE FROM chat_log", "TRUNCATE chat_log",
                      "SELECT question FROM chat_log", "SELECT * FROM chat_log", "SELECT cloud_payload FROM chat_log",
                      "SELECT 1 FROM devices", "SELECT 1 FROM chat_devices"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            chat_log.execute(statement)


def test_chat_log_cloud_use_always_has_payload(admin):
    base = "INSERT INTO chat_log (session_id, question, provider, status, app_version, sent_to_cloud, cloud_payload) "
    with pytest.raises(psycopg.errors.CheckViolation):                     # zasada 5: użycie chmury bez treści wysłanej
        admin.execute(base + "VALUES ('s', 'q', 'gemini', 'refused', 't', true, NULL)")
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute(base + "VALUES ('s', 'q', 'ollama', 'refused', 't', false, '{}')")
    for empty in ("'{}'", "'null'", "'[]'", "'\"x\"'"):                     # review k2 C2: treść wysłana nie może być pusta
        with pytest.raises(psycopg.errors.CheckViolation):
            admin.execute(base + f"VALUES ('s', 'q', 'gemini', 'error', 't', true, {empty})")
    with pytest.raises(psycopg.errors.CheckViolation):                     # odpowiedź „ok” zawsze z drogą (tool / sql)
        admin.execute("INSERT INTO chat_log (session_id, question, provider, status, app_version) "
                      "VALUES ('s', 'q', 'ollama', 'ok', 't')")
    admin.execute(base + "VALUES ('s', 'q', 'gemini', 'refused', 't', true, '{\"question\": \"q\"}')")
    # review k2 W3: odrzucony SQL zostaje policzalny jako ścieżka sql (audyt prób obejścia, D5)
    admin.execute("INSERT INTO chat_log (session_id, question, provider, path, tool_or_sql, status, error, app_version) "
                  "VALUES ('s', 'q', 'ollama', 'sql', 'SELECT pg_sleep(9)', 'error', 'walidator', 't')")


def test_chat_log_retention_one_year(admin):
    assert admin.execute("SELECT count(*) FROM timescaledb_information.hypertables "
                         "WHERE hypertable_name = 'chat_log'").fetchone()[0] == 1
    cfg = admin.execute("SELECT config FROM timescaledb_information.jobs WHERE proc_name = 'policy_retention' "
                        "AND hypertable_name = 'chat_log'").fetchone()[0]
    assert cfg["drop_after"] in ("365 days", "1 year")


def test_chat_role_settings(admin):
    rows = {r[0]: (r[1], r[2], set(r[3] or [])) for r in admin.execute(
        "SELECT r.rolname, r.rolcanlogin, r.rolconnlimit, s.setconfig FROM pg_roles r "
        "LEFT JOIN pg_db_role_setting s ON s.setrole = r.oid AND s.setdatabase = 0 WHERE r.rolname LIKE 'app_chat%'").fetchall()}
    assert set(rows) == set(CHAT_ROLES)
    common = {"statement_timeout=5s", "idle_in_transaction_session_timeout=30s", "lock_timeout=2s"}
    planner = {"jit=off"}                                                      # k3 (T9 perf): bez kompilacji JIT
    assert rows["app_chat"] == (True, 3, common | planner | {"default_transaction_read_only=on"})
    sql_limits = {"work_mem=16MB", "temp_file_limit=256MB"}                  # k5 (U1 c): duże sortowanie kończy się błędem
    assert rows["app_chat_sql"] == (True, 3, common | planner | sql_limits | {"default_transaction_read_only=on"})
    assert rows["app_chat_log"] == (True, 2, common | {"default_transaction_read_only=off"})
    for role in CHAT_ROLES:
        attrs = admin.execute("SELECT rolsuper, rolcreatedb, rolcreaterole, rolinherit FROM pg_roles WHERE rolname = %s",
                              (role,)).fetchone()
        assert attrs == (False, False, False, False), role


@pytest.mark.parametrize("fixture", ["chat", "chat_sql", "chat_log"])
def test_statement_timeout_five_seconds(request, fixture):
    conn = request.getfixturevalue(fixture)
    assert conn.execute("SHOW statement_timeout").fetchone()[0] == "5s"
    started = time.monotonic()
    with pytest.raises(psycopg.errors.QueryCanceled):
        conn.execute("SELECT pg_sleep(8)")
    assert 4.5 < time.monotonic() - started < 7


@pytest.mark.parametrize("fixture", ["chat", "chat_sql"])
def test_reading_chat_roles_never_jit_compile(request, admin, fixture):
    """k3 (T9 perf, pomiar 7.12): JIT na planie ze 111 chunkami kompilował 413 funkcji przez 10,3 s i nie przerywał go
    statement_timeout (z jit = off – 47 ms). Rola ma jit = off, więc plan nie ma sekcji JIT nawet przy jit_above_cost = 0."""
    assert admin.execute("SELECT pg_jit_available()").fetchone()[0] is True       # inaczej test nic by nie sprawdzał
    conn = request.getfixturevalue(fixture)
    assert conn.execute("SHOW jit").fetchone()[0] == "off"
    view = "energy_daily_check" if fixture == "chat" else "chat_energy_daily"
    with conn.transaction():
        conn.execute("SET LOCAL jit_above_cost = 0")
        plan = conn.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM {view}").fetchone()[0][0]
    assert "JIT" not in plan


def test_roles_without_password_exist_without_login(pg, fresh_db, run_migrate, role_passwords):
    """Produkcja przed k8: .env bez APP_CHAT_*_PASSWORD – migracja przechodzi, role NOLOGIN (granty 021 działają)."""
    result = run_migrate(fresh_db, chat_passwords={})
    assert result.returncode == 0, result.stderr
    for var in ("APP_CHAT_PASSWORD", "APP_CHAT_SQL_PASSWORD", "APP_CHAT_LOG_PASSWORD"):
        assert f"{var} not set" in result.stderr
    with admin_connect(pg, fresh_db) as conn:
        assert conn.execute("SELECT bool_or(rolcanlogin) FROM pg_roles WHERE rolname LIKE 'app_chat%'").fetchone()[0] is False
        assert conn.execute("SELECT has_table_privilege('app_chat_sql', 'chat_devices', 'SELECT')").fetchone()[0]
    with pytest.raises(psycopg.OperationalError):
        role_connect(pg, fresh_db, "app_chat", role_passwords["app_chat"])
    assert run_migrate(fresh_db).returncode == 0                           # hasło w .env (k8) → logowanie
    with role_connect(pg, fresh_db, "app_chat", role_passwords["app_chat"]) as conn:
        assert conn.execute("SELECT 1").fetchone()[0] == 1


def _snapshot(conn) -> list:
    acl = conn.execute(
        "SELECT c.relname, c.relacl::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' ORDER BY 1").fetchall()
    roles = conn.execute(
        "SELECT r.rolname, r.rolcanlogin, r.rolconnlimit, s.setconfig FROM pg_roles r LEFT JOIN pg_db_role_setting s "
        "ON s.setrole = r.oid AND s.setdatabase = 0 WHERE r.rolname LIKE 'app_%' ORDER BY 1").fetchall()
    fns = conn.execute("SELECT p.proname, p.proacl::text FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                       "WHERE n.nspname = 'public' ORDER BY 1, p.oid").fetchall()
    chunks = conn.execute("SELECT c.relname, c.relacl::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                          "WHERE n.nspname = '_timescaledb_internal' ORDER BY 1").fetchall()
    return [acl, roles, fns, chunks]


def test_second_migrate_changes_no_privileges(pg, migrated_db, run_migrate):
    with admin_connect(pg, migrated_db) as conn:
        conn.execute("INSERT INTO chat_log (session_id, question, provider, status, app_version) "
                     "VALUES ('s', 'q', 'ollama', 'refused', 't')")             # chunk chat_log w migawce (W1)
        before = _snapshot(conn)
    assert run_migrate(migrated_db).returncode == 0
    with admin_connect(pg, migrated_db) as conn:
        assert _snapshot(conn) == before


def test_every_chat_column_has_a_polish_comment_without_failure_prediction(admin):
    rels = [r for r in _relations(admin) if r.startswith("chat_")]
    missing, texts = [], []
    for rel in rels:
        table_comment = admin.execute("SELECT obj_description(%s::regclass, 'pg_class')", (rel,)).fetchone()[0]
        if not table_comment:
            missing.append(rel)
        texts.append(table_comment or "")
        for col, comment in admin.execute(
                "SELECT a.attname, col_description(a.attrelid, a.attnum) FROM pg_attribute a "
                "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped", (rel,)).fetchall():
            if not comment or not comment.strip():
                missing.append(f"{rel}.{col}")
            texts.append(comment or "")
    assert missing == []
    assert not [t for t in texts if "awari" in t.lower()]                 # zasada 8


def _minute(conn, bucket: str, local_day: str, energy_wh: float = 10.0) -> None:
    conn.execute(
        "INSERT INTO energy_state_1m (bucket, device_id, local_day, state, time_category, day_type, zone, samples, coverage, "
        "meter_error_s, gap_s, power_avg_w, energy_wh, price_zl_kwh, price_components, price_provisional, cost_zl, "
        "config_version) VALUES (%s, %s, %s, 'run', 'work', 'sunday_holiday', 'offpeak', 60, 1, 0, 0, 600, %s, 1.0, "
        "'{\"energy\": 1.0}', false, %s, 't')", (bucket, METER, local_day, energy_wh, energy_wh / 1000))


def test_views_show_local_time_on_the_25_hour_day(admin, chat_sql):
    """Zmiana czasu 25.10.2026: 00:30 i 01:30 UTC to ta sama godzina 02:30 czasu polskiego (CEST, potem CET)."""
    seed_devices(admin)
    _minute(admin, "2026-10-25 00:30:00+00", "2026-10-25")
    _minute(admin, "2026-10-25 01:30:00+00", "2026-10-25")
    _minute(admin, "2026-10-25 22:59:00+00", "2026-10-25")                 # ostatnia minuta doby 25 h (23:59 CET)
    admin.execute(
        "INSERT INTO energy_daily (local_day, device_id, day_seconds, minutes, coverage, meter_error_s, gap_s, energy_wh, cost_zl, "
        "state_minutes, energy_by_state_wh, cost_by_state_zl, cost_by_component_zl, idle_waste_min, price_provisional, "
        "config_version) VALUES ('2026-10-25', %s, 90000, 3, 0.002, 0, 89820, 30, 0.03, "
        "'{\"run\": 3, \"idle\": 0, \"off\": 0, \"no_data\": 1497}', '{}', '{}', '{}', 0, false, 't')", (METER,))
    admin.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, message, config_version) "
                  "VALUES (%s, 'data', 'plc_offline', 'warning', '2026-10-25 01:30:00+00', '2026-10-25 01:30:00+00', 'x', 't')",
                  (METER,))
    rows = chat_sql.execute("SELECT minute_utc, minute_local::text, energy_kwh FROM chat_energy_minute "
                            "WHERE device_id = %s ORDER BY minute_utc", (METER,)).fetchall()
    assert [r[1] for r in rows] == ["2026-10-25 02:30:00", "2026-10-25 02:30:00", "2026-10-25 23:59:00"]
    assert rows[0][2] == pytest.approx(0.01)                                # Wh → kWh
    daily = chat_sql.execute("SELECT day_hours, run_min, no_data_min, energy_kwh FROM chat_energy_daily").fetchone()
    assert daily == (25, 3, 1497, pytest.approx(0.03))
    assert chat_sql.execute("SELECT opened_local::text, is_open FROM chat_events").fetchone() == ("2026-10-25 02:30:00", True)
    assert chat_sql.execute("SELECT name, kind, source FROM chat_devices WHERE device_id = %s", (METER,)).fetchone() == \
        ("Licznik", "energy_meter", "real")


def test_data_windows_and_tariffs_views(admin, chat_sql):
    # okna z migracji – w czasie polskim (pierwsze: 23.11.2026 22:38:25 UTC = 23:38:25 CET)
    first = chat_sql.execute("SELECT start_local::text, kind FROM chat_data_windows ORDER BY start_local LIMIT 1").fetchone()
    assert first == ("2026-11-23 23:38:25", "collector_start")
    admin.execute("INSERT INTO tariffs (component, label, valid_from, zone, zone_label, rate_zl_kwh, provisional, source, "
                  "config_version) VALUES ('energy', 'Energia', '2026-01-01', 'all', 'całą dobę', 0.5, true, 'test', 't')")
    assert chat_sql.execute("SELECT label, rate_zl_kwh, provisional FROM chat_tariffs").fetchone() == ("Energia", 0.5, True)
