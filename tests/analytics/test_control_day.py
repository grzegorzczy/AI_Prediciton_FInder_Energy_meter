"""E4-k4 (A4): zapytanie kontroli dnia z surowych measurements (docs/ops/kontrola-dnia.sql) = suma godzinowa z usługi analytics."""
from __future__ import annotations

from datetime import date

import pytest

from analytics.config import load_config
from analytics.engine import compute_range
from analytics.store import Store
from dbtools import METER, REPO, seed_devices
from test_engine_db import fill_day


def control_sql(day: date) -> str:
    text = (REPO / "docs" / "ops" / "kontrola-dnia.sql").read_text(encoding="utf-8")
    return text.replace(":'day'", f"'{day.isoformat()}'")


@pytest.mark.parametrize("day, hours", [(date(2026, 11, 25), 24), (date(2026, 10, 25), 25)])
def test_control_query_matches_the_service_hour_by_hour(pg, migrated_db, role_passwords, admin, day, hours):
    seed_devices(admin)
    start, end = fill_day(admin, day)                                    # przerwa 30 min i epizody RS485
    cfg = load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    store = Store({"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
                   "password": role_passwords["app_analytics"]})
    compute_range(store, cfg, start, end, [METER])
    store.close()
    query = control_sql(day).split("SET TIME ZONE 'UTC';", 1)[1].strip().rstrip(";")
    admin.execute("SET TIME ZONE 'UTC'")
    rows = admin.execute(query).fetchall()
    rows = [r for r in rows if r[0] == METER]
    assert len(rows) == hours
    service = dict(admin.execute(
        "SELECT date_trunc('hour', bucket), sum(energy_wh) FROM energy_state_1m WHERE device_id = %s GROUP BY 1", (METER,)).fetchall())
    for device, source, local_hour, utc_hour, wh, samples in rows:
        key = [k for k in service if k.strftime("%Y-%m-%dT%H:%MZ") == utc_hour]
        if wh is None:                                                    # godzina bez próbek: puste pole, usługa – NULL
            assert samples == 0 and (not key or service[key[0]] is None)
        else:
            assert float(wh) == pytest.approx(service[key[0]], abs=0.0006)   # zaokrąglenie CSV do 0,001 Wh
    total_csv = sum(float(r[4]) for r in rows if r[4] is not None)
    total_app = admin.execute("SELECT energy_wh FROM energy_daily WHERE device_id = %s", (METER,)).fetchone()[0]
    assert total_csv == pytest.approx(total_app, abs=0.0005 * hours)                 # suma zaokrągleń godzin do 0,001 Wh
