"""E6 k6 (aip-test): baza dla usługi chat z atrapą modelu – migracje (role czatu z hasłami testowymi) i dane tests/chat/tooldata.py.

Uruchamia tests/run-chat-k6.sh w kontenerze pytest projektu aip-test (baza w tmpfs). Hasła ról ze środowiska (TEST_* z run-chat-k6.sh)
– te same dostaje usługa chat. Produkcji nie dotyka.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from dbtools import MIGRATIONS, admin_connect, run_migrate_process  # noqa: E402

import tooldata  # noqa: E402


def main() -> int:
    env = {**os.environ, "POSTGRES_DB": os.environ.get("POSTGRES_DB", "energy"), "POSTGRES_USER": "postgres",
           "MIGRATIONS_DIR": str(MIGRATIONS), "DB_WAIT_S": "30"}
    for var in ("APP_WRITER_PASSWORD", "APP_READER_PASSWORD", "APP_ANALYTICS_PASSWORD", "APP_CHAT_PASSWORD",
                "APP_CHAT_SQL_PASSWORD", "APP_CHAT_LOG_PASSWORD", "POSTGRES_PASSWORD"):
        if not env.get(var):
            print(f"brak {var} – użyj tests/run-chat-k6.sh", file=sys.stderr)
            return 2
    result = run_migrate_process(env, timeout=300)
    if result.returncode != 0:
        print(result.stdout + result.stderr, file=sys.stderr)
        return 1
    pg = {"host": env["DB_HOST"], "port": int(env.get("DB_PORT", "5432")), "user": "postgres", "password": env["POSTGRES_PASSWORD"]}
    with admin_connect(pg, env["POSTGRES_DB"]) as conn:
        from psycopg.rows import dict_row
        conn.row_factory = dict_row
        tooldata.seed(conn)
    print(f"baza {env['POSTGRES_DB']}: migracje i dane tooldata (zegar {tooldata.NOW.isoformat()}) gotowe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
