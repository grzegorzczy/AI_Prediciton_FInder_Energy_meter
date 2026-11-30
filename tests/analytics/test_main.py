"""E4-k3: start usługi i CLI (bez bazy): błędny config lub brak hasła = kod 2 (usługa nie startuje), walidacja recompute, health."""
from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from analytics import health
from dbtools import REPO

CONFIG = {"DEVICES_CONFIG": str(REPO / "config" / "devices.yaml"), "SITE_CONFIG": str(REPO / "config" / "site.yaml"),
          "DB_HOST": "127.0.0.1", "DB_PORT": "1", "DB_NAME": "nie_ma", "DB_PASSWORD": "x"}


def run(*args, **env):
    full = {**os.environ, **CONFIG, **env}
    full = {k: v for k, v in full.items() if v is not None}
    return subprocess.run([sys.executable, "-m", "analytics.main", *args], env=full, capture_output=True, text=True, timeout=60)


def test_bad_config_stops_the_service_with_code_2(tmp_path):
    bad = tmp_path / "site.yaml"
    bad.write_text((REPO / "config" / "site.yaml").read_text(encoding="utf-8").replace("Europe/Warsaw", "Mars/Olympus"),
                   encoding="utf-8")
    result = run("loop", SITE_CONFIG=str(bad))
    assert result.returncode == 2 and "błąd configu – usługa nie startuje" in result.stderr


def test_missing_password_stops_the_service_with_code_2():
    result = run("loop", DB_PASSWORD="")
    assert result.returncode == 2 and "brak hasła bazy" in result.stderr


@pytest.mark.parametrize("args, message", [
    (["recompute", "--from", "2026-11-25T00:00:00+01:00", "--to", "2026-11-26T00:00:00+01:00", "--device", "nie_ma"], "nieznane"),
    (["recompute", "--from", "2026-11-26T00:00:00Z", "--to", "2026-11-25T00:00:00Z"], "pusty zakres"),
])
def test_recompute_validates_devices_and_range(args, message):
    result = run(*args)
    assert result.returncode == 2 and message in result.stderr


def test_recompute_requires_a_time_zone():
    result = run("recompute", "--from", "2026-11-25T00:00:00", "--to", "2026-11-26T00:00:00Z")
    assert result.returncode == 2 and "podaj strefę" in result.stderr


def test_recompute_without_database_ends_with_code_1():
    result = run("recompute", "--from", "2026-11-25T00:00:00Z", "--to", "2026-11-25T01:00:00Z")
    assert result.returncode == 1 and "baza niedostępna" in result.stderr


def test_health_marker(tmp_path):
    marker = tmp_path / "h"
    assert not health.is_fresh(marker)
    health.touch(marker)
    assert health.is_fresh(marker)
    old = time.time() - health.MAX_AGE_S - 1
    os.utime(marker, (old, old))
    assert not health.is_fresh(marker)
