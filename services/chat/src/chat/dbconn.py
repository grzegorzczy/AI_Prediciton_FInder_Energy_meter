"""Połączenia usługi okna czatu z bazą (k6, zasada 4): jedno połączenie na rolę, używane po kolei, odnawiane po zerwaniu.

* app_chat (narzędzia T1–T11, wiek danych w nagłówku) i app_chat_log (chat_log) – po jednym połączeniu z blokadą: narzędzie
  trwa najwyżej 5 s (statement_timeout), rola ma CONNECTION LIMIT 3, więc pula nie jest potrzebna. Każde wywołanie narzędzia
  i tak idzie w osobnej transakcji READ ONLY z SET LOCAL statement_timeout (tools.run → db.read_only).
* Zerwane połączenie (restart bazy) → nowe połączenie i jedna ponowna próba (odczyt i INSERT do chat_log nie zostawiają
  nic w połowie; limit czasu zapytania – QueryCanceled – NIE jest ponawiany, połączenie jest wtedy zdrowe).
* Ścieżka SQL (app_chat_sql) – nowe połączenie na każde zapytanie (sqlpath.execute); opis widoków chat_* czytamy raz, w tle
  po starcie (baza może startować później niż czat) – do tego czasu router odpowiada SQL_NOT_READY.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping

log = logging.getLogger(__name__)

DATA_AGE_SQL = "SELECT max(time) AS time FROM measurements WHERE time > %(since)s AND time <= %(now)s"
DATA_AGE_WINDOW = timedelta(hours=1)
SQL_INIT_RETRY_S = 60.0


class LockedConnection:
    def __init__(self, role: str, env: Mapping[str, str], connect: Callable[[], Any] | None = None):
        self.role = role
        self._env = dict(env)
        self._connect = connect
        self._conn = None
        self._lock = threading.Lock()

    def _open(self):
        if self._connect is not None:
            return self._connect()
        from . import db
        return db.connect(self.role, self._env)

    def run(self, fn: Callable[[Any], Any]) -> Any:
        with self._lock:
            for attempt in (1, 2):
                if self._conn is None or getattr(self._conn, "closed", False):
                    self._conn = self._open()
                try:
                    return fn(self._conn)
                except Exception:
                    if attempt == 1 and (getattr(self._conn, "broken", False) or getattr(self._conn, "closed", False)):
                        log.warning("połączenie %s zerwane – łączę ponownie", self.role)
                        self._drop()
                        continue
                    raise
            raise RuntimeError("nieosiągalne")

    def _drop(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:                             # noqa: BLE001 – zamykamy zerwane połączenie
            pass
        self._conn = None


def data_age_query(conn, now: datetime) -> datetime | None:
    """Najnowszy odczyt z ostatniej godziny (nagłówek okna: wiek danych). Okno 1 h – zapytanie czyta tylko świeży chunk."""
    row = conn.execute(DATA_AGE_SQL, {"since": now - DATA_AGE_WINDOW, "now": now}).fetchone()
    if row is None:
        return None
    return row["time"] if isinstance(row, dict) else row[0]


def start_sql_path(router, env: Mapping[str, str], timeout_s: float, *, retry_s: float = SQL_INIT_RETRY_S) -> threading.Thread:
    """W tle: opis widoków chat_* (rola app_chat_sql) → router.sql. Bez tego router odpowiada SQL_NOT_READY (k5)."""
    from . import sqlpath

    def work():
        while router.sql is None:
            try:
                router.sql = sqlpath.config(dict(env), timeout_s)
                log.info("ścieżka SQL gotowa: %d widoków chat_*", len(router.sql.views.names))
            except Exception as exc:                  # noqa: BLE001 – baza jeszcze nie działa albo rola bez hasła
                log.warning("ścieżka SQL jeszcze niegotowa: %s", exc)
                threading.Event().wait(retry_s)

    t = threading.Thread(target=work, name="chat-sql-init", daemon=True)
    t.start()
    return t
