"""Połączenia z bazą dla usługi czatu (D6, zasada 4).

Każda rola ma własne hasło w środowisku (zasada 6) i własne ustawienia w bazie (`migrate.py`: statement_timeout 5 s,
CONNECTION LIMIT, default_transaction_read_only). Kod dokłada drugą linię: każde wywołanie narzędzia idzie w osobnej transakcji
READ ONLY z `SET LOCAL statement_timeout` (U1 z review k2 – ścieżka SQL w k5 użyje tego samego mechanizmu).
Pula połączeń i ponawianie po zerwaniu – k6 (usługa HTTP); tu tylko pojedyncze połączenie.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

ROLE_PASSWORD_VARS = {"app_chat": "APP_CHAT_PASSWORD", "app_chat_sql": "APP_CHAT_SQL_PASSWORD",
                      "app_chat_log": "APP_CHAT_LOG_PASSWORD"}


def conninfo(role: str, env: dict | None = None) -> dict:
    """Parametry połączenia roli czatu ze środowiska (DB_HOST, DB_PORT, POSTGRES_DB, hasło roli)."""
    env = os.environ if env is None else env
    if role not in ROLE_PASSWORD_VARS:
        raise ValueError(f"nieznana rola czatu {role!r}")
    password = env.get(ROLE_PASSWORD_VARS[role])
    if not password:
        raise RuntimeError(f"{ROLE_PASSWORD_VARS[role]} nie ustawione – rola {role} nie ma logowania")
    return {"host": env.get("DB_HOST", "timescaledb"), "port": int(env.get("DB_PORT", "5432")),
            "dbname": env.get("POSTGRES_DB", "aip"), "user": role, "password": password}


def connect(role: str = "app_chat", env: dict | None = None, **overrides) -> psycopg.Connection:
    info = {**conninfo(role, env), **overrides}
    return psycopg.connect(**info, autocommit=True, connect_timeout=5, row_factory=dict_row,
                           application_name=f"aip-chat-{role}")


@contextmanager
def read_only(conn: psycopg.Connection, timeout_s: float = 5) -> Iterator[psycopg.Connection]:
    """Transakcja tylko do odczytu z limitem czasu zapytań (zasada 4). Limit lokalny dla transakcji – nie zostaje
    na połączeniu po wyjściu."""
    ms = max(1, int(timeout_s * 1000))
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute(f"SET LOCAL statement_timeout = {ms}")
        yield conn
