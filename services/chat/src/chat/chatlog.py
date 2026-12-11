"""Dziennik czatu chat_log (D11, migracja 021) – zapis rolą app_chat_log (D6: jedyny zapis czatu, INSERT + RETURNING id, time).

Zasada twarda 5: każde użycie chmury trafia do chat_log z `sent_to_cloud = true` i `cloud_payload` = dokładnie ten słownik, który
poszedł do chmury (LLMReply.cloud_payload albo ProviderError.cloud_payload – także przy błędzie, np. HTTP 429). `sent_to_cloud`
nie jest osobnym polem do ustawienia: wynika z obecności `cloud_payload`, więc nie da się ich rozjechać (w bazie pilnuje tego
też CHECK chat_log_cloud). Wpis od dostawcy lokalnego z treścią albo od chmurowego bez treści (poza błędem sprzed wysłania)
→ ValueError przed zapisem.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from .llm.base import LLMReply, ProviderError

LOCAL_PROVIDERS = frozenset({"ollama", "fake", "template"})   # fake – atrapa modelu (k4); template – odpowiedź bez modelu
#                                                              (katalog odpowiedzi, dokończenie dopytania przyciskiem – k4)
STATUSES = ("ok", "clarify", "refused", "error", "timeout")
PATHS = (None, "tool", "sql")
CONFIDENCES = (None, "high", "medium")
_PROVIDER = re.compile(r"^[a-z0-9_]+$")

COLUMNS = ("session_id", "question", "provider", "model", "path", "tool_or_sql", "tool_args", "period_from", "period_to",
           "result_rows", "answer", "confidence", "status", "error", "prompt_tokens", "output_tokens", "sent_to_cloud",
           "cloud_payload", "latency_ms", "app_version")
JSON_COLUMNS = ("tool_args", "cloud_payload")
INSERT_SQL = (f"INSERT INTO chat_log ({', '.join(COLUMNS)}) VALUES "
              f"({', '.join('%s::jsonb' if c in JSON_COLUMNS else '%s' for c in COLUMNS)}) RETURNING id, time")


@dataclass(frozen=True)
class ChatLogEntry:
    session_id: str
    question: str
    provider: str
    status: str
    app_version: str
    model: str | None = None
    path: str | None = None
    tool_or_sql: str | None = None
    tool_args: dict | None = None
    period_from: datetime | None = None
    period_to: datetime | None = None
    result_rows: int | None = None
    answer: str | None = None
    confidence: str | None = None
    error: str | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    cloud_payload: dict | None = field(default=None, repr=False)
    latency_ms: int | None = None

    @property
    def sent_to_cloud(self) -> bool:
        return self.cloud_payload is not None

    def with_reply(self, reply: LLMReply) -> "ChatLogEntry":
        """Dostawca, model, tokeny i treść wysłana do chmury z odpowiedzi dostawcy."""
        return replace(self, provider=reply.provider, model=reply.model, prompt_tokens=reply.prompt_tokens,
                       output_tokens=reply.output_tokens, cloud_payload=reply.cloud_payload)

    def with_provider_error(self, exc: ProviderError, provider: str, model: str | None) -> "ChatLogEntry":
        """Błąd dostawcy: status error, komunikat i – jeśli żądanie poszło do chmury – jego treść (zasada 5)."""
        return replace(self, provider=provider, model=model, status="error", error=str(exc), cloud_payload=exc.cloud_payload)


def attempt_entries(entry: ChatLogEntry, attempts) -> list[ChatLogEntry]:
    """Tryb „Automatycznie” (decyzja 7.12): każda wcześniejsza próba zakończona 429, 503 albo brakiem odpowiedzi poszła
    do chmury, więc ma własny wpis (status error, model tej próby, jej cloud_payload) – zasada 5. attempts: LLMReply/ProviderError.earlier_attempts."""
    return [replace(entry, provider="gemini", model=a.model, status="error", error=a.error, cloud_payload=a.cloud_payload,
                    path=None, tool_or_sql=None, tool_args=None, period_from=None, period_to=None, answer=None,
                    result_rows=None, confidence=None, prompt_tokens=None, output_tokens=None, latency_ms=None)
            for a in attempts]


def check(entry: ChatLogEntry) -> None:
    """Sprawdzenie przed zapisem (te same reguły co CHECK w 021 + zasada 5 po stronie kodu)."""
    if not isinstance(entry.session_id, str) or not 1 <= len(entry.session_id) <= 64:
        raise ValueError("chat_log: session_id 1–64 znaki")
    if not isinstance(entry.question, str):
        raise ValueError("chat_log: pytanie musi być tekstem")
    if not isinstance(entry.provider, str) or not _PROVIDER.match(entry.provider):
        raise ValueError("chat_log: niepoprawna nazwa dostawcy")
    if entry.status not in STATUSES:
        raise ValueError(f"chat_log: status {entry.status!r} spoza {STATUSES}")
    if entry.path not in PATHS:
        raise ValueError(f"chat_log: path {entry.path!r} spoza {PATHS}")
    if entry.status == "ok" and entry.path is None:
        raise ValueError("chat_log: odpowiedź ok wymaga path")
    if entry.confidence not in CONFIDENCES:
        raise ValueError(f"chat_log: pewność {entry.confidence!r} spoza {CONFIDENCES}")
    if not entry.app_version:
        raise ValueError("chat_log: brak app_version")
    payload = entry.cloud_payload
    if payload is not None and (not isinstance(payload, dict) or not payload):
        raise ValueError("chat_log: cloud_payload musi być niepustym obiektem JSON")
    if entry.provider in LOCAL_PROVIDERS and payload is not None:
        raise ValueError(f"chat_log: dostawca lokalny {entry.provider} z treścią wysłaną do chmury")
    if entry.provider not in LOCAL_PROVIDERS and payload is None and entry.status != "error":
        # bez treści tylko błąd sprzed wysłania (chmura wyłączona, brak klucza) – wtedy nic nie wyszło z komputera
        raise ValueError(f"chat_log: użycie chmury ({entry.provider}) bez cloud_payload – zasada 5")
    if entry.period_from and entry.period_to and entry.period_to < entry.period_from:
        raise ValueError("chat_log: period_to przed period_from")


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False, default=_json_default)


def _json_default(value: Any) -> Any:
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"chat_log: wartości {type(value).__name__} nie da się zapisać w JSON")


def params(entry: ChatLogEntry) -> tuple:
    """Parametry INSERT w kolejności COLUMNS (JSON jako tekst rzutowany na jsonb – bez zależności od adapterów psycopg)."""
    values = {c: getattr(entry, c) for c in COLUMNS}
    for c in JSON_COLUMNS:
        values[c] = _json(values[c])
    return tuple(values[c] for c in COLUMNS)


def write(conn: Any, entry: ChatLogEntry) -> tuple[int, datetime]:
    """INSERT jednego wpisu połączeniem roli app_chat_log (`connect()`); zwraca (id, time). Połączenie w autocommit (db.connect)."""
    check(entry)
    row = conn.execute(INSERT_SQL, params(entry)).fetchone()
    if isinstance(row, dict):
        return row["id"], row["time"]
    return row[0], row[1]


def connect(env: dict | None = None):
    """Połączenie roli app_chat_log (hasło APP_CHAT_LOG_PASSWORD z .env – zasada 6). Rola nie jest tylko do odczytu, ale może
    wyłącznie dopisywać do chat_log (migracja 021, D6)."""
    from . import db                                          # psycopg dopiero przy łączeniu (testy bez bazy go nie potrzebują)
    return db.connect("app_chat_log", env)
