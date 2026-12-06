"""Wspólne fixtury: baza testowa (świeża dla każdego testu), uruchamianie migrate.py, hasła ról."""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import uuid

import pytest
from psycopg import sql

from dbtools import MIGRATIONS, admin_connect, role_connect, run_migrate_process


@pytest.fixture(scope="session")
def pg() -> dict:
    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.environ.get("DB_PORT", "5432")),
        "user": "postgres",
        "password": os.environ["POSTGRES_PASSWORD"],
    }


@pytest.fixture(scope="session")
def role_passwords() -> dict:
    # Hasło app_reader jest wspólne dla całego klastra testowego: korzysta z niego też Grafana (provisioning z env),
    # więc każdy przebieg migrate musi ustawiać to samo hasło (run-tests.sh ustawia TEST_APP_READER_PASSWORD).
    return {"app_writer": secrets.token_hex(16),
            "app_reader": os.environ.get("TEST_APP_READER_PASSWORD") or secrets.token_hex(16),
            "app_analytics": secrets.token_hex(16),
            # etap 6 (k2): role czatu – hasła testowe tylko w tym procesie
            "app_chat": secrets.token_hex(16), "app_chat_sql": secrets.token_hex(16), "app_chat_log": secrets.token_hex(16)}

CHAT_PASSWORD_VARS = {"app_chat": "APP_CHAT_PASSWORD", "app_chat_sql": "APP_CHAT_SQL_PASSWORD",
                      "app_chat_log": "APP_CHAT_LOG_PASSWORD"}


@pytest.fixture
def fresh_db(pg):
    """Pusta baza na czas jednego testu (rozszerzenie timescaledb jest w template1 obrazu)."""
    name = "t_" + uuid.uuid4().hex[:12]
    with admin_connect(pg) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    yield name
    with admin_connect(pg) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def run_migrate(pg, role_passwords):
    def _run(dbname, migrations_dir=None, writer_password=None, reader_password=None, analytics_password=None,
             chat_passwords=None):
        env = {
            **os.environ,
            "DB_HOST": pg["host"],
            "DB_PORT": str(pg["port"]),
            "POSTGRES_DB": dbname,
            "POSTGRES_USER": pg["user"],
            "POSTGRES_PASSWORD": pg["password"],
            "APP_WRITER_PASSWORD": writer_password or role_passwords["app_writer"],
            "APP_READER_PASSWORD": reader_password or role_passwords["app_reader"],
            # analytics: domyślnie z hasłem (rola z logowaniem); "" = bez hasła (NOLOGIN, jak produkcja przed k4)
            "APP_ANALYTICS_PASSWORD": role_passwords["app_analytics"] if analytics_password is None else analytics_password,
            # czat: domyślnie z hasłami; {} albo brak klucza = bez hasła (NOLOGIN, jak produkcja przed k8)
            **{var: (role_passwords[role] if chat_passwords is None else chat_passwords.get(role, ""))
               for role, var in CHAT_PASSWORD_VARS.items()},
            "MIGRATIONS_DIR": str(migrations_dir or MIGRATIONS),
            "DB_WAIT_S": "5",
        }
        return run_migrate_process(env, timeout=120)

    return _run


@pytest.fixture
def migrated_db(fresh_db, run_migrate):
    result = run_migrate(fresh_db)
    assert result.returncode == 0, result.stderr
    return fresh_db


@pytest.fixture
def admin(pg, migrated_db):
    with admin_connect(pg, migrated_db) as conn:
        yield conn


@pytest.fixture
def writer(pg, migrated_db, role_passwords):
    with role_connect(pg, migrated_db, "app_writer", role_passwords["app_writer"]) as conn:
        yield conn


@pytest.fixture
def reader(pg, migrated_db, role_passwords):
    with role_connect(pg, migrated_db, "app_reader", role_passwords["app_reader"]) as conn:
        yield conn


def _chat_role(role):
    @pytest.fixture
    def _fixture(pg, migrated_db, role_passwords):
        with role_connect(pg, migrated_db, role, role_passwords[role]) as conn:
            yield conn
    return _fixture


chat = _chat_role("app_chat")
chat_sql = _chat_role("app_chat_sql")
chat_log = _chat_role("app_chat_log")
