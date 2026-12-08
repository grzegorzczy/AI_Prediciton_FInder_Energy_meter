#!/usr/bin/env python3
"""Idempotent database bootstrap: roles, migrations, grants.

Runs at every `docker compose up` as the one-shot `migrate` container (decision D4, note U5).
Order, all under one advisory lock:

1. roles: create/refresh app_writer and app_reader (passwords from the environment), app_analytics
   (stage 4: LOGIN only when APP_ANALYTICS_PASSWORD is set, otherwise NOLOGIN - the role must exist for the grants
   in migration 015 before the password is added to .env) and the chat roles app_chat, app_chat_sql, app_chat_log
   (stage 6, D6: same rule - NOLOGIN until APP_CHAT_*_PASSWORD is in .env, k8), per-database privileges,
   default privileges;
2. migrations: db/migrations/NNN_name.sql, each recorded in schema_migrations with a checksum;
   an already applied file whose content changed is an error (history is not rewritten);
3. grants: re-apply SELECT for app_reader on everything that exists now, except chat_log (decision 5.12: question
   texts and cloud payloads are not for dashboards).

Migration files run in one transaction. A file containing the line
``-- migrate: no-transaction`` runs outside a transaction and must be split into statements by
lines equal to ``-- migrate: next`` (needed e.g. for continuous aggregates in step k6).

Exit code 0 on success, 1 on any error. Secrets are never logged.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

LOG = logging.getLogger("migrate")

LOCK_KEY = 4_270_001
NO_TX_MARKER = "-- migrate: no-transaction"
SPLIT_MARKER = "-- migrate: next"
NAME_RE = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")

ROLES = ("app_writer", "app_reader")
ANALYTICS = "app_analytics"         # stage 4 (E4-k2): reads source data, writes only its own tables (migration 015)
# stage 6 (D6): chat roles; privileges in migration 021. Name -> (password variable, read only, connection limit)
CHAT_ROLES = {
    "app_chat": ("APP_CHAT_PASSWORD", True, 3),           # tools T1-T11: SELECT on their tables and functions
    "app_chat_sql": ("APP_CHAT_SQL_PASSWORD", True, 3),   # SQL path: SELECT on chat_* views only
    "app_chat_log": ("APP_CHAT_LOG_PASSWORD", False, 2),  # the only write of the chat: INSERT into chat_log
}
CHAT_STATEMENT_TIMEOUT = "5s"
# E6-k3 (T9 perf, measured 7.12 on a year of data): reading chat roles never JIT-compile. The plan of energy_daily_check over
# 31 days touches 111 chunks; JIT compiled 413 functions in 10.3 s of a 10.4 s execution (47 ms with jit = off), and
# statement_timeout does not interrupt the compilation. Generic plans were measured too and are not slower (38 ms), so
# plan_cache_mode stays at its default.
CHAT_PLANNER_SETTINGS = {"jit": "off"}
# E6-k5 (U1 c from the k2 review): the SQL path runs model-written queries. A big sort or hash must end with an error, not eat
# the shared 16 GB: work_mem per sort/hash node and a cap on temporary files per session (temp_file_limit is superuser-only,
# so the role cannot raise it; SET and set_config are also rejected by the validator).
CHAT_SQL_SETTINGS = {"work_mem": "16MB", "temp_file_limit": "256MB"}
NOT_FOR_READER = ("chat_log",)


class MigrationError(Exception):
    pass


def getenv(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise MigrationError(f"missing required environment variable {name}")
    return value


def connect() -> psycopg.Connection:
    params = dict(
        host=getenv("DB_HOST"),
        port=int(getenv("DB_PORT", "5432")),
        dbname=getenv("POSTGRES_DB"),
        user=getenv("POSTGRES_USER"),
        password=getenv("POSTGRES_PASSWORD"),
        autocommit=True,
        connect_timeout=5,
    )
    deadline = time.monotonic() + float(getenv("DB_WAIT_S", "60"))
    delay = 1.0
    while True:
        try:
            return psycopg.connect(**params)
        except psycopg.OperationalError as exc:
            reason = str(exc).strip().splitlines()[-1] if str(exc).strip() else "unknown error"
            if "password authentication failed" in reason:
                raise MigrationError(
                    "superuser login failed: POSTGRES_PASSWORD in .env does not match the existing "
                    "database volume (the password is only applied when the volume is created; see "
                    "docs/ops/jumo-ipc-setup.md, section .env)"
                ) from None
            if time.monotonic() + delay > deadline:
                raise MigrationError(f"cannot connect to database: {reason}") from None
            LOG.warning("database not ready (%s); retry in %.0fs", reason, delay)
            time.sleep(delay)
            delay = min(delay * 2, 10.0)


def sync_analytics_role(conn: psycopg.Connection, password: str | None) -> None:
    """app_analytics (D13, K0-U4): bounded queries and connections like app_reader; NOLOGIN until the password exists."""
    ident = sql.Identifier(ANALYTICS)
    conn.execute(
        sql.SQL(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {name}) "
            "THEN CREATE ROLE {ident} NOLOGIN; END IF; END $$"
        ).format(name=sql.Literal(ANALYTICS), ident=ident)
    )
    if password:
        conn.execute(
            sql.SQL(
                "ALTER ROLE {ident} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 5 PASSWORD {pw}"
            ).format(ident=ident, pw=sql.Literal(password))
        )
    else:
        conn.execute(sql.SQL("ALTER ROLE {} WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD NULL").format(ident))
        LOG.warning("APP_ANALYTICS_PASSWORD not set: role %s exists without login (needed before the analytics service)", ANALYTICS)
    # recompute porcjami (doba × urządzenie) mieści się w minucie; dłuższe zapytanie = błąd, nie blokada bazy
    conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '120s'").format(ident))
    conn.execute(sql.SQL("ALTER ROLE {} SET idle_in_transaction_session_timeout = '60s'").format(ident))
    conn.execute(sql.SQL("ALTER ROLE {} SET lock_timeout = '10s'").format(ident))


def sync_chat_roles(conn: psycopg.Connection, passwords: dict[str, str | None]) -> None:
    """Chat roles (D6, zasada twarda 4): 5 s per statement, small connection limit, read only by default for the two reading
    roles (the privileges in 021 are the real boundary). NOLOGIN until the password exists - like app_analytics."""
    for role, (variable, read_only, limit) in CHAT_ROLES.items():
        ident = sql.Identifier(role)
        conn.execute(
            sql.SQL(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {name}) "
                "THEN CREATE ROLE {ident} NOLOGIN; END IF; END $$"
            ).format(name=sql.Literal(role), ident=ident)
        )
        password = passwords.get(role)
        if password:
            conn.execute(
                sql.SQL(
                    "ALTER ROLE {ident} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT {limit} "
                    "PASSWORD {pw}"
                ).format(ident=ident, limit=sql.Literal(limit), pw=sql.Literal(password))
            )
        else:
            conn.execute(
                sql.SQL("ALTER ROLE {ident} WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT {limit} "
                        "PASSWORD NULL").format(ident=ident, limit=sql.Literal(limit))
            )
            LOG.warning("%s not set: role %s exists without login (needed before the chat service)", variable, role)
        conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(ident, sql.Literal(CHAT_STATEMENT_TIMEOUT)))
        conn.execute(sql.SQL("ALTER ROLE {} SET idle_in_transaction_session_timeout = '30s'").format(ident))
        conn.execute(sql.SQL("ALTER ROLE {} SET lock_timeout = '2s'").format(ident))
        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = {}").format(
            ident, sql.Literal("on" if read_only else "off")))
        if read_only:
            for name, value in CHAT_PLANNER_SETTINGS.items():
                conn.execute(sql.SQL("ALTER ROLE {} SET {} = {}").format(ident, sql.Identifier(name), sql.Literal(value)))
        if role == "app_chat_sql":
            for name, value in CHAT_SQL_SETTINGS.items():
                conn.execute(sql.SQL("ALTER ROLE {} SET {} = {}").format(ident, sql.Identifier(name), sql.Literal(value)))


def sync_roles(conn: psycopg.Connection, dbname: str, passwords: dict[str, str]) -> None:
    # A failed statement must not be echoed to the server log: it would contain a password.
    conn.execute("SET log_min_error_statement = 'panic'")
    owner = sql.Identifier(getenv("POSTGRES_USER"))
    db = sql.Identifier(dbname)

    for role in ROLES:
        conn.execute(
            sql.SQL(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {name}) "
                "THEN CREATE ROLE {ident} LOGIN; END IF; END $$"
            ).format(name=sql.Literal(role), ident=sql.Identifier(role))
        )
        conn.execute(
            sql.SQL(
                "ALTER ROLE {ident} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                "CONNECTION LIMIT 10 PASSWORD {pw}"
            ).format(ident=sql.Identifier(role), pw=sql.Literal(passwords[role]))
        )

    # app_reader (Grafana, chat): read only, bounded queries (decision K2-e).
    reader = sql.Identifier("app_reader")
    conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '10s'").format(reader))
    conn.execute(sql.SQL("ALTER ROLE {} SET idle_in_transaction_session_timeout = '30s'").format(reader))
    conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(reader))

    conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db))
    sync_analytics_role(conn, passwords.get(ANALYTICS))
    sync_chat_roles(conn, passwords)
    roles = sql.SQL(", ").join(sql.Identifier(r) for r in ("app_writer", "app_reader", ANALYTICS, *CHAT_ROLES))
    conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, roles))
    conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(roles))
    conn.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public GRANT SELECT ON TABLES TO app_reader"
        ).format(owner=owner)
    )
    LOG.info("roles synchronized: %s", ", ".join((*ROLES, ANALYTICS, *CHAT_ROLES)))


def list_migrations(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise MigrationError(f"migrations directory not found: {directory}")
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix == ".sql")
    seen: set[int] = set()
    for path in files:
        match = NAME_RE.match(path.name)
        if not match:
            raise MigrationError(f"bad migration file name: {path.name} (expected NNN_name.sql)")
        version = int(match.group(1))
        if version in seen:
            raise MigrationError(f"duplicate migration number {version:03d}")
        seen.add(version)
    return files


def apply_migrations(conn: psycopg.Connection, directory: Path) -> tuple[int, int]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL, "
        "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    applied = skipped = 0
    for path in list_migrations(directory):
        version = int(NAME_RE.match(path.name).group(1))
        raw = path.read_bytes()
        checksum = hashlib.sha256(raw).hexdigest()
        row = conn.execute("SELECT checksum FROM schema_migrations WHERE version = %s", (version,)).fetchone()
        if row:
            if row[0] != checksum:
                raise MigrationError(
                    f"checksum mismatch for already applied migration {path.name}: "
                    "the file was modified after it was applied; add a new migration instead"
                )
            skipped += 1
            continue

        text = raw.decode("utf-8")
        record = ("INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                  (version, path.name, checksum))
        if NO_TX_MARKER in text:
            for statement in re.split(rf"^{re.escape(SPLIT_MARKER)}\s*$", text, flags=re.MULTILINE):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(*record)
        else:
            with conn.transaction():
                conn.execute(text)
                conn.execute(*record)
        LOG.info("applied %s", path.name)
        applied += 1
    return applied, skipped


def final_grants(conn: psycopg.Connection) -> None:
    # one transaction: app_reader never holds SELECT on chat_log between the blanket grant and the revoke (review k2 C1)
    with conn.transaction():
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_reader")
        # the blanket grant above would undo REVOKE from migration 021 at every start: take it back here (decision 5.12);
        # REVOKE on a hypertable is propagated by TimescaleDB to its chunks (test: chunk ACL after the next migrate)
        for table in NOT_FOR_READER:
            if conn.execute("SELECT to_regclass(%s)", (f"public.{table}",)).fetchone()[0] is not None:
                conn.execute(sql.SQL("REVOKE ALL ON {} FROM app_reader").format(sql.Identifier(table)))


def run() -> int:
    dbname = getenv("POSTGRES_DB")
    passwords = {"app_writer": getenv("APP_WRITER_PASSWORD"), "app_reader": getenv("APP_READER_PASSWORD"),
                 ANALYTICS: os.environ.get("APP_ANALYTICS_PASSWORD") or None,
                 **{role: os.environ.get(variable) or None for role, (variable, _, _) in CHAT_ROLES.items()}}
    directory = Path(getenv("MIGRATIONS_DIR", "/migrations"))

    conn = connect()
    try:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        sync_roles(conn, dbname, passwords)
        applied, skipped = apply_migrations(conn, directory)
        final_grants(conn)
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    finally:
        conn.close()
    LOG.info("done: %d applied, %d already applied", applied, skipped)
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        return run()
    except MigrationError as exc:
        LOG.error("%s", exc)
    except psycopg.Error as exc:
        # Never log the failing statement text: it may contain a password.
        LOG.error("database error: %s", str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
