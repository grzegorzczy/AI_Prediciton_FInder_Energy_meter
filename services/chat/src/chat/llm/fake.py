"""Atrapa modelu (k4, A3): zwraca zadane wywołania bez Ollamy – testy routera, harness na atrapie, usługa na aip-test (k6).

`script` mówi, co zwrócić:
  * słownik pytanie → odpowiedź (pytanie po strip(); brak klucza = ProviderError, żeby test nie przeszedł po cichu),
  * lista odpowiedzi zwracanych po kolei (każde wywołanie bierze następną),
  * funkcja (question, history, now) → odpowiedź.
Odpowiedź: dowolna wartość dla LLMReply.value (także błędna – test ponownej próby) albo wyjątek (zostanie zgłoszony).
Atrapa zapisuje każde wywołanie w `calls` (pytanie, historia, „teraz”) – testy sprawdzają, co dostałby model.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Iterable, Mapping

from .base import Exchange, LLMProvider, LLMReply, ProviderError, history_calls

PROVIDER = "fake"


class FakeProvider(LLMProvider):
    name = PROVIDER
    is_cloud = False

    def __init__(self, script: Mapping[str, Any] | list | Callable[[str, tuple, datetime], Any],
                 sql: Mapping[str, Any] | Callable[[str, str, datetime], Any] | None = None, model: str = "fake"):
        self._script = list(script) if isinstance(script, list) else script
        self._sql = sql
        self.model = model
        self.calls: list[dict] = []

    def _answer(self, source, key: str, *args) -> Any:
        if callable(source):
            value = source(*args)
        elif isinstance(source, list):
            if not source:
                raise ProviderError("Atrapa modelu: brak kolejnej odpowiedzi w scenariuszu.")
            value = source.pop(0)
        elif isinstance(source, Mapping):
            if key not in source:
                raise ProviderError(f"Atrapa modelu: brak odpowiedzi na pytanie {key!r}.")
            value = source[key]
        else:
            raise ProviderError("Atrapa modelu: brak scenariusza.")
        if isinstance(value, BaseException):
            raise value
        return value

    def choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
        history = tuple(history)
        history_calls(history)                       # ta sama kontrola historii co u prawdziwych dostawców (zasada 5)
        self.calls.append({"kind": "choose_tool", "question": question, "history": history, "now": now})
        value = self._answer(self._script, question.strip(), question, history, now)
        return LLMReply(value, PROVIDER, self.model)

    def write_sql(self, question: str, schema_text: str, now: datetime, *, correction: str | None = None) -> LLMReply:
        self.calls.append({"kind": "write_sql", "question": question, "schema_text": schema_text, "now": now,
                           "correction": correction})
        first = question.strip().split("\n")[0]       # pytanie bez podpowiedzi dat od kodu (k5)
        key = first if correction is None else f"{first}\n{correction}"
        value = self._answer(self._sql, key, question, schema_text, now)
        return LLMReply(value, PROVIDER, self.model)
