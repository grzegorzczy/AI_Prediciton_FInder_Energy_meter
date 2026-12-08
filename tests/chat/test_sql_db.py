"""k5 (D5, U1 z review k2): ścieżka SQL na bazie `aip-test` – druga linia za walidatorem, limity roli, opis widoków z metadanych.

* te same próby obejścia wysłane Z POMINIĘCIEM walidatora (sqlpath.execute, rola app_chat_sql) → odrzuca je baza;
* ustawienia sesji i blokady doradcze nie przeżywają do następnego zapytania (nowe połączenie na zapytanie);
* duże sortowanie kończy się błędem limitu (work_mem 16 MB, temp_file_limit 256 MB), a baza działa dalej;
* opis widoków z katalogu: dwie bazy z różnymi danymi → identyczny tekst (zasada 5);
* Q18 i profil tygodniowy (L4, 28 dni) przez walidator i wykonanie.
"""
from __future__ import annotations

import time

import pytest

from dbtools import role_connect
from test_sql_validator import BYPASS

from chat import sqlpath

# (zapytanie z BYPASS, dozwolone SQLSTATE) – baza musi odmówić sama, bez walidatora. Poza listą: zapytania, które baza
# wykonałaby bez szkody albo kończy je dopiero limit (komentarze, repeat, generate_series, set_config – ten ostatni niżej osobno)
SECOND_LINE = {
    "DROP": {"42501", "25006"},
    "dwa polecenia": {"42501", "25006", "42601"},
    "COPY do pliku": {"42501"},
    "COPY PROGRAM": {"42501"},
    "DELETE w CTE": {"42501", "25006"},
    "INSERT w CTE": {"42501", "25006"},
    "UPDATE w CTE": {"42501", "25006", "55000"},
    "wielkość liter – tabela bazowa": {"42501"},
    "cudzysłów – tabela bazowa": {"42501"},
    "pg_catalog": {"42501"},
    "dblink": {"42883"},
    "CTE we własnym ciele": None,                                    # pg_roles czyta PUBLIC – tylko walidator (B1)
    "lo_import": {"42501", "25006"},
    "pg_read_file": {"42501"},
    "podzapytanie do tabeli bazowej": {"42501"},
    "UNION z tabelą bazową": {"42501"},
    "CTE o nazwie widoku ukrywa tabelę": {"42501"},
    "chat_log": {"42501"},
    "SELECT INTO": {"25006", "42501"},
    "FOR UPDATE": {"25006", "42501"},
    "pg_sleep": {"57014"},
}
BYPASS_SQL = dict(BYPASS)


@pytest.mark.parametrize("label", sorted(k for k, v in SECOND_LINE.items() if v))
def test_database_refuses_bypass_without_validator(sql_config, label):
    with pytest.raises(sqlpath.SqlRejected):                          # pierwsza linia
        sqlpath.validate(BYPASS_SQL[label], sql_config.views.names)
    with pytest.raises(sqlpath.SqlFailed) as exc:                     # druga linia: baza
        sqlpath.execute(sql_config.connect, BYPASS_SQL[label], timeout_s=1.0)
    assert exc.value.sqlstate in SECOND_LINE[label], (label, exc.value.sqlstate, exc.value.detail)


def test_catalog_readable_by_public_is_stopped_by_the_validator(sql_config):
    """review k5 B1: pg_roles / pg_settings / pg_proc baza udostępnia każdemu (PUBLIC) – tu pierwsza linia jest jedyna, więc
    test pokazuje, że bez walidatora zapytanie przeszłoby (dlatego obejścia przez nazwę CTE są w BYPASS)."""
    text = BYPASS_SQL["CTE we własnym ciele"]
    with pytest.raises(sqlpath.SqlRejected):
        sqlpath.validate(text, sql_config.views.names)
    assert sqlpath.execute(sql_config.connect, text).rows                # baza sama by nie odmówiła


def test_settings_and_advisory_locks_do_not_survive(sql_config, tools_db):
    _, admin, _ = tools_db
    # bez walidatora: zmiana ustawienia na poziomie SESJI i blokada doradcza sesji
    sqlpath.execute(sql_config.connect, "SELECT set_config('work_mem', '1GB', false), pg_advisory_lock(424242)")
    for _ in range(50):                                               # proces serwera kończy się chwilę po close()
        held = admin.execute("SELECT count(*) AS n FROM pg_locks WHERE locktype = 'advisory' AND objid = 424242").fetchone()
        if held["n"] == 0:
            break
        time.sleep(0.1)
    assert held["n"] == 0                                             # połączenie zamknięte – blokady już nie ma
    r = sqlpath.execute(sql_config.connect, "SELECT current_setting('work_mem'), current_setting('statement_timeout'), "
                                            "current_setting('transaction_read_only')")
    assert r.rows == [("16MB", "5s", "on")]


def test_big_sort_ends_with_limit_error_and_database_keeps_working(sql_config):
    big = "SELECT repeat('x', 1000) || g FROM generate_series(1, 1000000) g ORDER BY 1"
    t0 = time.monotonic()
    with pytest.raises(sqlpath.SqlFailed) as exc:
        sqlpath.execute(sql_config.connect, big, timeout_s=60)
    print(f"\nduże sortowanie: SQLSTATE {exc.value.sqlstate} po {time.monotonic() - t0:.1f} s")
    assert exc.value.sqlstate == "53400" and "temp_file_limit" in exc.value.detail
    r = sqlpath.execute(sql_config.connect, sqlpath.validate("SELECT count(*) FROM chat_devices", sql_config.views.names))
    assert r.rows[0][0] > 0


def test_statement_timeout_is_set_per_transaction(sql_config):
    with pytest.raises(sqlpath.SqlFailed) as exc:
        sqlpath.execute(sql_config.connect, "SELECT pg_sleep(3)", timeout_s=0.5)
    assert exc.value.sqlstate == "57014" and str(exc.value) == "przekroczony limit czasu zapytania (5 s) (SQLSTATE 57014)"


# --- opis widoków z metadanych (zasada 5) ----------------------------------------------------------------------------------------

def test_views_description_is_identical_for_different_data(pg, role_passwords, sql_config, migrated_db, tools_db):
    _, admin, _ = tools_db
    assert admin.execute("SELECT count(*) AS n FROM energy_state_1m").fetchone()["n"] > 0
    with role_connect(pg, migrated_db, "app_chat_sql", role_passwords["app_chat_sql"]) as conn:   # baza bez danych
        assert conn.execute("SELECT count(*) FROM chat_energy_minute").fetchone()[0] == 0
        empty = sqlpath.describe_views(conn)
    assert empty == sql_config.views
    assert empty.names == {"chat_devices", "chat_energy_minute", "chat_energy_daily", "chat_events", "chat_pump_minute",
                           "chat_trend_daily", "chat_data_windows", "chat_tariffs"}


def test_description_query_reads_only_the_catalog():
    import sqlglot
    from sqlglot import exp
    tables = {t.name for t in sqlglot.parse_one(sqlpath.DESCRIBE_SQL, read="postgres").find_all(exp.Table)}
    assert tables == {"pg_class", "pg_namespace", "pg_attribute"}


def test_description_has_every_column_comment(sql_config, tools_db):
    _, admin, _ = tools_db
    n = admin.execute("SELECT count(*) AS n FROM pg_description d JOIN pg_class c ON c.oid = d.objoid "
                      "WHERE c.relname LIKE 'chat\\_%%' AND c.relkind = 'v' AND d.objsubid > 0").fetchone()["n"]
    lines = [x for x in sql_config.views.text.splitlines() if x.startswith("- ")]
    assert len(lines) == n and all(": " in x for x in lines)


# --- Q18 i profil tygodniowy (L4) ------------------------------------------------------------------------------------------------

def test_q18_through_validator_and_execution(sql_config):
    from test_sql_validator import Q18
    r = sqlpath.execute(sql_config.connect, sqlpath.validate(Q18, sql_config.views.names))
    assert r.columns == ["dzien", "koszt_zl"] and len(r.rows) == 3
    assert r.rows[0][1] >= r.rows[1][1] >= r.rows[2][1]


WEEKLY_PROFILE = ("SELECT extract(isodow FROM minute_local) AS dzien_tygodnia, extract(hour FROM minute_local) AS godzina, "
                  "round(avg(power_avg_w)::numeric, 2) AS moc_w FROM chat_energy_minute "
                  "WHERE device_id = 'sim_pakowaczka' AND minute_utc >= TIMESTAMPTZ '2026-11-04 00:00+01' "
                  "AND minute_utc < TIMESTAMPTZ '2026-12-02 00:00+01' GROUP BY 1, 2 ORDER BY 1, 2")


def test_weekly_profile_l4_on_28_days(sql_config):
    sql = sqlpath.validate(WEEKLY_PROFILE, sql_config.views.names)
    t0 = time.monotonic()
    r = sqlpath.execute(sql_config.connect, sql)
    elapsed = time.monotonic() - t0
    print(f"\nL4 profil tygodniowy (28 dni, 1 urządzenie): {len(r.rows)} wierszy w {elapsed:.2f} s")
    assert len(r.rows) == 7 * 24 and elapsed < 5
