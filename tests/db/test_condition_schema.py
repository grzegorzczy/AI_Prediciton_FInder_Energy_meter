"""Migracja 019 (E5-k2): anomaly_models, anomaly_scores, trend_daily, events – kolumny, CHECK, jedno otwarte zdarzenie na
urządzenie × rodzaj (D7, eskalacja w jednym wierszu – K0-U1), kompresja i retencja, uprawnienia (analytics pisze tylko swoje tabele,
modele tylko dopisuje; reader tylko czyta – sprawdzone za barierą read-only)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

from dbtools import METER, role_connect, seed_devices

PUMP = "sim_pump_p101"
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
TABLES = ("anomaly_scores", "anomaly_models", "trend_daily", "events", "condition_state")


def seed(conn):
    seed_devices(conn)
    conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) "
                 "VALUES (%s, 'Pompa', 'zaklad1', 'linia2', 'pump', 'sim', '{}')", (PUMP,))


def event(**over):
    base = dict(device_id=PUMP, category="machine", kind="vibration", severity="warning", opened_at=T0, updated_at=T0,
                closed_at=None, value_worst=1.9, threshold=1.8, unit="mm/s", message="Drgania powyżej progu ostrzeżenia",
                details=json.dumps({"transitions": []}), config_version="test")
    base.update(over)
    return base


def score(**over):
    base = dict(bucket=T0, device_id=PUMP, model_version="m1", score=-0.7, threshold=-0.63, is_outside=True,
                features=json.dumps({"vibration": 3.5}))
    base.update(over)
    return base


def trend(**over):
    base = dict(local_day=date(2026, 12, 1), device_id=PUMP, metric="vibration", target=4.5, day_median=3.54, eval_minutes=414,
                window_from=date(2026, 11, 16), window_days=14, slope_per_day=0.0183, r2=0.9994, fitted=3.539,
                days_to_target=13.1, days_lower=12.1, days_upper=14.1, interval_floor_applied=True, interval_clamped=False,
                status="ok", reason=None, config_version="test")
    base.update(over)
    return base


NO_TREND = dict(status="no_trend", reason="too_few_days", days_to_target=None, days_lower=None, days_upper=None)


def model(**over):
    base = dict(model_version="m1", device_id=PUMP, train_from=date(2026, 9, 5), train_to=date(2026, 10, 5), train_minutes=20850,
                expected_minutes=20850, features=["vibration", "bearing_temperature"], quantile=0.995, threshold=-0.63,
                n_estimators=100, random_state=0, sklearn_version="1.5.2", config_version="test")
    base.update(over)
    return base


def insert(conn, table: str, values: dict):
    cols = ", ".join(values)
    marks = ", ".join(f"%({c})s" for c in values)
    return conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks}) RETURNING *", values).fetchone()


def test_one_open_event_per_device_and_kind_escalation_in_the_same_row(admin):
    """D7, K0-U1: drugie otwarte zdarzenie tego samego rodzaju – błąd (także z innego pochodzenia); eskalacja = UPDATE wiersza;
    po zamknięciu nowe wolno."""
    seed(admin)
    first = insert(admin, "events", event())
    for duplicate in (event(severity="critical"), event(source="replay")):
        with pytest.raises(psycopg.errors.UniqueViolation):
            insert(admin, "events", duplicate)
    admin.execute("UPDATE events SET severity = 'critical', value_worst = 4.6, threshold = 4.5, updated_at = %s, "
                  "details = jsonb_set(details, '{transitions}', details->'transitions' || %s::jsonb) WHERE id = %s",
                  (T0 + timedelta(days=12), json.dumps([{"at": "2026-12-13T09:00:00Z", "severity": "critical", "value": 4.6}]),
                   first[0]))
    insert(admin, "events", event(kind="temperature", value_worst=71, threshold=70, unit="°C"))          # inny rodzaj – osobno
    admin.execute("UPDATE events SET closed_at = %s WHERE id = %s", (T0 + timedelta(days=13), first[0]))
    insert(admin, "events", event(opened_at=T0 + timedelta(days=14), updated_at=T0 + timedelta(days=14)))   # po zamknięciu – nowe
    rows = admin.execute("SELECT kind, severity, closed_at IS NULL, details->'transitions'->0->>'severity' FROM events ORDER BY id"
                         ).fetchall()
    assert rows == [("vibration", "critical", False, "critical"), ("temperature", "warning", True, None),
                    ("vibration", "warning", True, None)]


@pytest.mark.parametrize("table, values, constraint", [
    ("events", event(category="data"), "events_category_kind"),                     # drgania to stan maszyny, nie danych
    ("events", event(category="machine", kind="plc_offline"), "events_category_kind"),   # brak danych PLC ≠ anomalia maszyny
    ("events", event(severity="fatal"), "events_severity_check"),
    ("events", event(kind="failure"), "events_kind_check"),
    ("events", event(source="guess"), "events_source_check"),
    ("events", event(closed_at=T0 - timedelta(minutes=1)), "events_closed"),
    ("events", event(updated_at=T0 - timedelta(minutes=1)), "events_updated"),
    ("trend_daily", trend(days_to_target=None), "trend_daily_result"),               # ok bez liczby dni
    ("trend_daily", trend(**{**NO_TREND, "days_to_target": 13.1}), "trend_daily_result"),   # brak trendu z liczbą dni
    ("trend_daily", trend(**{**NO_TREND, "reason": None}), "trend_daily_reason"),    # brak trendu bez powodu
    ("trend_daily", trend(reason="slope"), "trend_daily_reason"),                    # ok z powodem
    ("trend_daily", trend(**{**NO_TREND, "days_lower": 10.0}), "trend_daily_interval"),     # brak trendu z granicą (W2)
    ("trend_daily", trend(days_lower=13.5), "trend_daily_interval"),                 # dolna granica > liczba dni
    ("trend_daily", trend(days_upper=12.0), "trend_daily_interval"),                 # górna granica < liczba dni
    ("trend_daily", trend(days_lower=float("inf"), days_to_target=float("inf"), days_upper=float("inf")), "trend_daily_interval"),
    ("trend_daily", trend(status="target_reached", days_to_target=None), "trend_daily_interval"),   # osiągnięty – bez granic
    ("trend_daily", trend(days_lower=-0.5, days_to_target=0.3, days_upper=1.3), "trend_daily_lower"),   # K2R-U2: < 0 dni
    ("trend_daily", trend(days_lower=-1.5, days_to_target=-0.5, days_upper=0.5), "trend_daily_lower"),
    ("trend_daily", trend(metric="noise"), "trend_daily_metric_check"),
    ("trend_daily", trend(r2=1.5), "trend_daily_r2_check"),
    ("anomaly_models", model(train_to=date(2026, 9, 5)), "anomaly_models_window"),
    ("condition_state", dict(device_id=PUMP, tracker="noise", streak=0), "condition_state_tracker_check"),
    ("condition_state", dict(device_id=PUMP, tracker="anomaly", streak=-1), "condition_state_streak_check"),
    ("anomaly_models", model(features=[]), "anomaly_models_features_check"),
    ("anomaly_models", model(quantile=1.0), "anomaly_models_quantile_check"),
])
def test_checks_reject_inconsistent_rows(admin, table, values, constraint):
    seed(admin)
    with pytest.raises(psycopg.errors.CheckViolation) as error:
        insert(admin, table, values)
    assert error.value.diag.constraint_name == constraint


def test_score_needs_its_model_and_is_outside_follows_the_threshold(admin):
    seed(admin)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert(admin, "anomaly_scores", score())                                     # brak modelu m1
    insert(admin, "anomaly_models", model())
    with pytest.raises(psycopg.errors.CheckViolation) as error:
        insert(admin, "anomaly_scores", score(is_outside=False))                    # score < threshold, a „w normie”
    assert error.value.diag.constraint_name == "anomaly_scores_outside"
    insert(admin, "anomaly_scores", score())
    insert(admin, "anomaly_models", model(device_id=METER))                         # ta sama wersja, inne urządzenie – osobny model


def test_trend_rows_for_every_status(admin):
    """D4 / W2 review k2: wynik z przedziałem otwartym z góry; brak trendu z powodem i bez liczb; próg już osiągnięty."""
    seed(admin)
    insert(admin, "trend_daily", trend(days_upper=float("inf")))
    insert(admin, "trend_daily", trend(local_day=date(2026, 11, 20), **NO_TREND, slope_per_day=None, r2=None, window_days=6))
    insert(admin, "trend_daily", trend(local_day=date(2026, 12, 13), days_to_target=0.4, days_lower=0.0, days_upper=1.4,
                                       interval_clamped=True))                 # K2R-U2 (dolna 0) i K2R-U4 (domknięty)
    insert(admin, "trend_daily", trend(local_day=date(2026, 12, 14), status="target_reached", day_median=4.52,
                                       days_to_target=None, days_lower=None, days_upper=None))
    rows = admin.execute("SELECT local_day, status, reason, days_to_target, days_upper FROM trend_daily ORDER BY local_day").fetchall()
    assert rows == [(date(2026, 11, 20), "no_trend", "too_few_days", None, None),
                    (date(2026, 12, 1), "ok", None, 13.1, float("inf")),
                    (date(2026, 12, 13), "ok", None, 0.4, 1.4),
                    (date(2026, 12, 14), "target_reached", None, None, None)]


def test_anomaly_scores_is_a_compressed_hypertable_with_one_year_retention(admin):
    hyper = admin.execute("SELECT hypertable_name FROM timescaledb_information.hypertables "
                          "WHERE hypertable_name = 'anomaly_scores'").fetchall()
    compress = admin.execute("SELECT config->>'compress_after' FROM timescaledb_information.jobs "
                             "WHERE hypertable_name = 'anomaly_scores' AND proc_name = 'policy_compression'").fetchone()[0]
    drop = admin.execute("SELECT config->>'drop_after' FROM timescaledb_information.jobs WHERE hypertable_name = 'anomaly_scores' "
                         "AND proc_name = 'policy_retention'").fetchone()[0]
    settings = dict(admin.execute("SELECT attname, coalesce(segmentby_column_index, 0) > 0 FROM "
                                  "timescaledb_information.compression_settings WHERE hypertable_name = 'anomaly_scores' "
                                  "AND (segmentby_column_index IS NOT NULL OR orderby_column_index IS NOT NULL)").fetchall())
    assert hyper == [("anomaly_scores",)] and compress == "14 days" and drop in ("365 days", "1 year")
    assert settings == {"device_id": True, "bucket": False}                          # segmentby device_id, orderby bucket


def test_analytics_writes_condition_tables_reads_the_pump_and_only_appends_models(pg, migrated_db, role_passwords, admin):
    seed(admin)
    with role_connect(pg, migrated_db, "app_analytics", role_passwords["app_analytics"]) as an:
        an.execute("SELECT count(*) FROM pump_1m").fetchone()
        an.execute("SELECT count(*) FROM pump_1m_calc").fetchone()
        insert(an, "anomaly_models", model())
        insert(an, "anomaly_scores", score())
        insert(an, "trend_daily", trend())
        ev = insert(an, "events", event())
        an.execute("UPDATE events SET closed_at = %s WHERE id = %s", (T0 + timedelta(hours=1), ev[0]))
        an.execute("INSERT INTO condition_state (device_id, tracker, last, streak) VALUES (%s, 'pump_minutes', %s, 0) "
                   "ON CONFLICT (device_id, tracker) DO UPDATE SET last = EXCLUDED.last", (PUMP, T0.isoformat()))
        for table in ("anomaly_scores", "trend_daily", "events", "condition_state"):  # przebieg wsteczny: zakres od nowa
            an.execute(f"DELETE FROM {table}")
        for statement in ("UPDATE anomaly_models SET threshold = 0", "DELETE FROM anomaly_models",
                          "INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                          f"VALUES (now(), '{PUMP}', 'vibration_rms', 1, 'mm/s', 'sim')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                an.execute(statement)


def test_reader_reads_condition_tables_but_cannot_write_even_without_the_read_only_barrier(pg, migrated_db, role_passwords, admin):
    """B1 review k2: app_reader ma default_transaction_read_only – granicą uprawnień sprawdzamy po wyłączeniu tej bariery."""
    seed(admin)
    insert(admin, "events", event())
    with role_connect(pg, migrated_db, "app_reader", role_passwords["app_reader"]) as reader:
        for table in TABLES:
            reader.execute(f"SELECT count(*) FROM {table}").fetchone()
        reader.execute("SET default_transaction_read_only = off")
        for statement in ("UPDATE events SET acknowledged_at = now()", "DELETE FROM events", "DELETE FROM anomaly_scores",
                          "DELETE FROM trend_daily", "DELETE FROM anomaly_models", "DELETE FROM condition_state",
                          f"INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, message, config_version) "
                          f"VALUES ('{PUMP}', 'machine', 'anomaly', 'info', now(), now(), 'x', 'x')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader.execute(statement)
    with role_connect(pg, migrated_db, "app_writer", role_passwords["app_writer"]) as writer:         # ingest: bez dostępu
        for table in TABLES:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                writer.execute(f"SELECT count(*) FROM {table}")


def test_device_must_exist_and_data_events_fit_meters_and_plc(admin):
    seed(admin)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert(admin, "events", event(device_id="nieznane"))
    insert(admin, "events", event(device_id=METER, category="data", kind="meter_errors", severity="warning",
                                  value_worst=1.2, threshold=1.0, unit="%", message="Błędy komunikacji licznika > 1 % doby"))
    insert(admin, "events", event(device_id="plc-01", category="data", kind="plc_offline", severity="warning", unit="min",
                                  message="Brak danych z PLC > 5 min", details=json.dumps({"cause": "no_rows"})))
