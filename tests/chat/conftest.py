"""Testy usługi chat (etap 6A, k1): bez bazy i bez modelu. Kod usługi z services/chat/src."""
from __future__ import annotations

import sys

import pytest
import yaml

from dbtools import REPO

sys.path.insert(0, str(REPO / "services" / "chat" / "src"))

CHAT = REPO / "config" / "chat.yaml"
DEVICES = REPO / "config" / "devices.yaml"
SITE = REPO / "config" / "site.yaml"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@pytest.fixture
def raws():
    return read(CHAT), read(DEVICES), read(SITE)


@pytest.fixture(scope="session")
def cfg():
    from chat.config import load_config
    return load_config(CHAT, DEVICES, SITE)


# --- k3: baza z danymi narzędzi (jedna na moduł – migracja i dane trwają kilkanaście sekund) --------------------------------------

@pytest.fixture(scope="module")
def tools_db(pg, role_passwords):
    """Świeża baza po migrate.py z danymi tests/chat/tooldata.py. Zwraca (nazwa bazy, połączenie admina, połączenie app_chat)."""
    import os
    import uuid

    from psycopg import sql
    from psycopg.rows import dict_row

    import tooldata
    from dbtools import MIGRATIONS, admin_connect, role_connect, run_migrate_process

    name = "t_" + uuid.uuid4().hex[:12]
    with admin_connect(pg) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    env = {**os.environ, "DB_HOST": pg["host"], "DB_PORT": str(pg["port"]), "POSTGRES_DB": name, "POSTGRES_USER": pg["user"],
           "POSTGRES_PASSWORD": pg["password"], "APP_WRITER_PASSWORD": role_passwords["app_writer"],
           "APP_READER_PASSWORD": role_passwords["app_reader"], "APP_ANALYTICS_PASSWORD": role_passwords["app_analytics"],
           "APP_CHAT_PASSWORD": role_passwords["app_chat"], "APP_CHAT_SQL_PASSWORD": role_passwords["app_chat_sql"],
           "APP_CHAT_LOG_PASSWORD": role_passwords["app_chat_log"], "MIGRATIONS_DIR": str(MIGRATIONS), "DB_WAIT_S": "5"}
    try:
        result = run_migrate_process(env, timeout=180)
        assert result.returncode == 0, result.stderr
        admin = admin_connect(pg, name)
        admin.row_factory = dict_row
        tooldata.seed(admin)
        chat = role_connect(pg, name, "app_chat", role_passwords["app_chat"])
        chat.row_factory = dict_row
        yield name, admin, chat
        chat.close()
        admin.close()
    finally:
        with admin_connect(pg) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="module")
def sql_config(pg, role_passwords, tools_db):
    """Ścieżka SQL (k5) na bazie tools_db: SqlConfig z opisem widoków z katalogu i nowym połączeniem app_chat_sql na zapytanie."""
    from chat import sqlpath
    from dbtools import role_connect

    name = tools_db[0]
    connect = lambda: role_connect(pg, name, "app_chat_sql", role_passwords["app_chat_sql"])   # noqa: E731
    with connect() as conn:
        views = sqlpath.describe_views(conn)
    return sqlpath.SqlConfig(views, connect)
