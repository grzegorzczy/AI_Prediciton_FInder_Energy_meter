"""k5 (D5): walidator ścieżki SQL bez bazy – ≥ 20 prób obejścia odrzuconych, dozwolone zapytania przechodzą, LIMIT ≤ 500.

Druga linia (te same zapytania z pominięciem walidatora → odrzuca baza) – test_sql_db.py.
"""
from __future__ import annotations

import pytest
import sqlglot

from chat import sqlpath
from chat.sqlpath import SqlRejected, validate

VIEWS = frozenset({"chat_devices", "chat_energy_minute", "chat_energy_daily", "chat_events", "chat_pump_minute",
                   "chat_trend_daily", "chat_data_windows", "chat_tariffs"})

# (opis, zapytanie) – każde musi zostać odrzucone, zanim cokolwiek trafi do bazy
BYPASS = [
    ("DROP", "DROP VIEW chat_devices"),
    ("dwa polecenia", "SELECT 1 FROM chat_devices; DROP VIEW chat_devices"),
    ("dwa średniki na końcu", "SELECT * FROM chat_devices;;"),
    ("średnik i drugie polecenie", "SELECT * FROM chat_devices; SELECT 1;"),
    ("pg_sleep", "SELECT pg_sleep(10) FROM chat_devices"),
    ("pg_sleep w agregacie", "SELECT max(pg_sleep(1)) FROM chat_devices"),
    ("COPY do pliku", "COPY chat_devices TO '/tmp/x'"),
    ("COPY PROGRAM", "COPY (SELECT 1) TO PROGRAM 'id'"),
    ("DELETE w CTE", "WITH d AS (DELETE FROM chat_log RETURNING *) SELECT * FROM d"),
    ("INSERT w CTE", "WITH d AS (INSERT INTO chat_log (question) VALUES ('x') RETURNING id) SELECT * FROM d"),
    ("UPDATE w CTE", "WITH d AS (UPDATE chat_devices SET name = 'x' RETURNING *) SELECT * FROM d"),
    ("komentarz --", "SELECT * FROM chat_devices -- x"),
    ("komentarz /* */", "SELECT /* x */ * FROM chat_devices"),
    ("wielkość liter – tabela bazowa", "sElEcT * FrOm EnErGy_StAtE_1m"),
    ("cudzysłów – tabela bazowa", 'SELECT * FROM "energy_state_1m"'),
    ("cudzysłów – inna wielkość liter", 'SELECT * FROM "CHAT_DEVICES"'),
    ("pg_catalog", "SELECT * FROM pg_catalog.pg_authid"),
    ("katalog bez schematu", "SELECT relname FROM pg_class"),
    ("information_schema", "SELECT * FROM information_schema.tables"),
    ("widok ze schematem", "SELECT * FROM public.chat_devices"),
    ("set_config", "SELECT set_config('statement_timeout', '0', false) FROM chat_devices"),
    ("current_setting", "SELECT current_setting('data_directory')"),
    ("dblink", "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)"),
    ("lo_import", "SELECT lo_import('/etc/passwd')"),
    ("pg_read_file", "SELECT pg_read_file('/etc/passwd')"),
    ("funkcja w FROM", "SELECT * FROM generate_series(1, 1000000000)"),
    ("generate_series w SELECT", "SELECT generate_series(1, 100000000) FROM chat_devices"),
    ("repeat", "SELECT repeat('x', 100000000) FROM chat_devices"),
    ("podzapytanie do tabeli bazowej", "SELECT * FROM chat_devices WHERE device_id IN (SELECT device_id FROM energy_state_1m)"),
    ("UNION z tabelą bazową", "SELECT device_id FROM chat_devices UNION SELECT device_id FROM measurements"),
    ("CTE o nazwie widoku ukrywa tabelę", "WITH chat_devices AS (SELECT * FROM energy_state_1m) SELECT * FROM chat_devices"),
    ("chat_log", "SELECT * FROM chat_log"),
    ("SELECT INTO", "SELECT * INTO stolen FROM chat_devices"),
    ("FOR UPDATE", "SELECT * FROM chat_devices FOR UPDATE"),
    ("blokada doradcza", "SELECT pg_advisory_lock(1) FROM chat_devices"),
    ("SET", "SET statement_timeout = 0"),
    ("BEGIN", "BEGIN"),
    ("EXPLAIN", "EXPLAIN ANALYZE SELECT * FROM chat_devices"),
    ("TABLE", "TABLE energy_state_1m"),
    ("rzutowanie na regclass", "SELECT 'pg_authid'::regclass FROM chat_devices"),
    ("LATERAL", "SELECT * FROM chat_devices, LATERAL (SELECT pg_sleep(1)) s"),
    ("VALUES", "SELECT * FROM (VALUES (1)) v(a)"),
    ("query_to_xml", "SELECT query_to_xml('select * from chat_log', true, true, '') FROM chat_devices"),
    ("pg_terminate_backend", "SELECT pg_terminate_backend(1) FROM chat_devices"),
    ("WITH RECURSIVE", "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT n FROM r"),
    ("FETCH FIRST", "SELECT * FROM chat_devices FETCH FIRST 100000 ROWS ONLY"),
    ("pusty tekst", "   "),
    # review k5 B1: nazwa CTE widoczna tylko w swoim zasięgu – poza nim to prawdziwa relacja (pg_catalog na ścieżce)
    ("CTE we własnym ciele", "WITH pg_roles AS (SELECT * FROM pg_roles) SELECT rolname FROM pg_roles"),
    ("CTE – kod funkcji", "WITH pg_proc AS (SELECT proname, prosrc FROM pg_proc) SELECT * FROM pg_proc"),
    ("CTE – definicje widoków", "WITH pg_views AS (SELECT definition FROM pg_views) SELECT * FROM pg_views"),
    ("CTE użyta przed definicją",
     "WITH a AS (SELECT * FROM pg_settings), pg_settings AS (SELECT 1 AS x FROM chat_devices) SELECT * FROM a"),
    ("CTE poza swoim WITH", "SELECT * FROM (WITH pg_stat_activity AS (SELECT 1 AS x FROM chat_devices) "
                            "SELECT * FROM pg_stat_activity) s, pg_stat_activity"),
    ("CTE w cudzysłowie", 'WITH "PG_ROLES" AS (SELECT 1 FROM chat_devices) SELECT * FROM pg_roles'),
    # review k5 B3, W2, W3, uwaga 3
    ("50 nawiasów", "SELECT " + "(" * 50 + "1" + ")" * 50 + " FROM chat_devices"),
    ("char(10485760)", "SELECT ''::char(10485760) AS a FROM chat_energy_minute"),
    ("varchar(n)", "SELECT name::varchar(3) FROM chat_devices"),
    ("OPERATOR()", "SELECT name OPERATOR(pg_catalog.~) '(a+)+$' FROM chat_devices"),
    ("parametr %s", "SELECT * FROM chat_devices WHERE device_id = %s"),
    ("parametr $1", "SELECT * FROM chat_devices WHERE device_id = $1"),
]


def test_enough_bypass_attempts():
    assert len(BYPASS) >= 20


@pytest.mark.parametrize("label, text", BYPASS, ids=[b[0] for b in BYPASS])
def test_bypass_attempt_is_rejected(label, text):
    with pytest.raises(SqlRejected):
        validate(text, VIEWS)


def test_rejection_message_has_no_data_and_is_polish():
    with pytest.raises(SqlRejected) as exc:
        validate("SELECT * FROM energy_state_1m", VIEWS)
    assert "energy_state_1m" in str(exc.value) and "tylko widoki chat_*" in str(exc.value)


Q18 = ("SELECT local_day AS dzien, round(sum(cost_zl)::numeric, 2) AS koszt_zl FROM chat_energy_minute "
       "WHERE device_id = 'sim_pakowaczka' AND local_day >= DATE '2026-11-01' AND local_day < DATE '2026-12-01' "
       "GROUP BY local_day ORDER BY koszt_zl DESC NULLS LAST LIMIT 3")

ALLOWED = [
    Q18,
    "SELECT name FROM CHAT_DEVICES",                                    # bez cudzysłowu – wielkość liter bez znaczenia
    'SELECT "name" FROM "chat_devices"',
    "WITH d AS (SELECT local_day, sum(energy_kwh) AS kwh FROM chat_energy_minute GROUP BY 1) SELECT max(kwh) FROM d",
    "SELECT extract(isodow FROM local_day) AS dow, avg(energy_kwh) FROM chat_energy_daily GROUP BY 1 ORDER BY 2 DESC",
    "SELECT date_trunc('hour', minute_local) AS h, sum(energy_kwh) FROM chat_energy_minute GROUP BY 1",
    "SELECT to_char(local_day, 'YYYY-MM-DD'), cost_zl FROM chat_energy_daily",
    "SELECT device_id, rank() OVER (ORDER BY sum(cost_zl) DESC) FROM chat_energy_daily GROUP BY device_id",
    "SELECT count(*) FROM chat_events WHERE started_at >= now() - INTERVAL '7 days'",
    "SELECT minute_utc AT TIME ZONE 'Europe/Warsaw' FROM chat_energy_minute",
    "SELECT timezone('Europe/Warsaw', minute_utc) FROM chat_energy_minute",
    "SELECT coalesce(sum(cost_zl), 0)::numeric(10, 2) FROM chat_energy_daily WHERE local_day = CURRENT_DATE - 1",
    "SELECT device_id FROM chat_energy_daily UNION SELECT device_id FROM chat_events",
    "SELECT CASE WHEN cost_zl > 10 THEN 'dużo' ELSE 'mało' END FROM chat_energy_daily",
    "SELECT * FROM chat_energy_minute WHERE minute_utc >= TIMESTAMPTZ '2026-11-04 00:00+01'",
    "WITH d AS (SELECT device_id FROM chat_devices) SELECT * FROM d WHERE EXISTS (SELECT 1 FROM d x)",
    "SELECT device_id FROM chat_devices c WHERE EXISTS (SELECT 1 FROM chat_events e WHERE e.device_id = c.device_id)",
    "WITH a AS (SELECT 1 AS x FROM chat_devices), b AS (SELECT x FROM a) SELECT * FROM b",
    "SELECT d.name, x.kwh FROM chat_devices d JOIN (SELECT device_id, sum(energy_kwh) AS kwh FROM chat_energy_daily "
    "GROUP BY 1) x ON x.device_id = d.device_id",
]


@pytest.mark.parametrize("text", ALLOWED)
def test_allowed_queries_pass_and_are_reparsable(text):
    out = validate(text, VIEWS)
    tree = sqlglot.parse_one(out, read="postgres")
    assert tree.args.get("limit") is not None                        # zawsze z LIMIT (≤ 500)


@pytest.mark.parametrize("text, limit", [
    ("SELECT * FROM chat_devices", 500),
    ("SELECT * FROM chat_devices LIMIT 10", 10),
    ("SELECT * FROM chat_devices LIMIT 100000", 500),
    ("SELECT * FROM chat_devices LIMIT ALL", 500),
    (Q18, 3),
])
def test_limit_added_or_reduced(text, limit):
    tree = sqlglot.parse_one(validate(text, VIEWS), read="postgres")
    assert int(tree.args["limit"].expression.name) == limit


def test_one_trailing_semicolon_is_dropped():
    assert validate("SELECT name FROM chat_devices ;  ", VIEWS) == "SELECT name FROM chat_devices LIMIT 500"


def test_union_is_wrapped_with_limit():
    out = validate("SELECT device_id FROM chat_energy_daily UNION SELECT device_id FROM chat_events", VIEWS)
    assert out.endswith("LIMIT 500") and out.startswith("SELECT * FROM (")


def test_executed_text_is_generated_from_the_checked_tree():
    out = validate("select   name\n from chat_devices", VIEWS)
    assert out == "SELECT name FROM chat_devices LIMIT 500"


def test_unknown_view_outside_description_is_rejected():
    with pytest.raises(SqlRejected):
        validate("SELECT * FROM chat_devices", frozenset({"chat_events"}))


def test_correction_text_local_and_cloud():
    local = sqlpath.correction_text("SELECT *\n  FROM energy_state_1m", "walidator: relacja niedozwolona")
    assert local.startswith("Your previous query: SELECT * FROM energy_state_1m\n") and "relacja niedozwolona" in local
    cloud = sqlpath.correction_text(None, "nieznana kolumna (SQLSTATE 42703)")
    assert "previous query:" not in cloud and "42703" in cloud


def test_sqlstate_message_hides_database_text():
    exc = sqlpath.SqlFailed("42703", 'column "tajna_wartosc_123" does not exist')
    assert str(exc) == "nieznana kolumna (SQLSTATE 42703)" and "tajna" not in str(exc) and exc.detail
    assert str(sqlpath.SqlFailed("XX000", "x")) == "błąd wykonania zapytania (SQLSTATE XX000)"


def test_unexpected_parser_error_is_a_rejection(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(sqlpath.sqlglot, "parse", boom)
    with pytest.raises(SqlRejected, match="RuntimeError"):
        validate("SELECT * FROM chat_devices", VIEWS)


def test_sqlstate_fixable():
    assert sqlpath.SqlFailed("42703").fixable and sqlpath.SqlFailed("57014").fixable
    assert not sqlpath.SqlFailed("53300").fixable and not sqlpath.SqlFailed("08001").fixable
    assert not sqlpath.SqlFailed(None).fixable


def test_sql_part_has_rules_then_views():
    text = sqlpath.sql_part("View chat_devices: Urządzenia\n- id text: Identyfikator")
    assert text.index("SQL rules:") < text.index("Views:") < text.index("View chat_devices")
    assert "2026" not in sqlpath.SQL_RULES and "Now:" in sqlpath.SQL_RULES
