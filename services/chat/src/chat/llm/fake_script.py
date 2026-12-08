"""Atrapa modelu dla usługi na aip-test (k6, A3: bez prawdziwego modelu na IPC do końca k7c): scenariusz z pliku YAML.

Plik (tests/chat/fake_script.yaml – dane urządzeń tylko w plikach, zasada 3):
  questions: {"<pytanie>": {tool: …, args: {…}}}     – wybór narzędzia
  sql:       {"<pytanie>": "SELECT …"}                – ścieżka SQL (opcjonalnie)
Pytanie spoza scenariusza → komunikat po polsku (ProviderError), żadnego zgadywania.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .base import ProviderError
from .fake import FakeProvider

UNKNOWN = ("Atrapa modelu (test na aip-test) zna tylko pytania ze scenariusza – wybierz jeden z przykładów pod polem "
           "pytania.")


def load_fake(path: str | Path) -> FakeProvider:
    with open(path, encoding="utf-8") as fh:
        raw: Any = yaml.safe_load(fh) or {}
    questions = {str(k).strip(): v for k, v in (raw.get("questions") or {}).items()}
    sql = {str(k).strip(): v for k, v in (raw.get("sql") or {}).items()}

    def choose(question: str, history, now):
        q = question.strip().split("\n")[0].strip()
        if q not in questions:
            raise ProviderError(UNKNOWN, model="fake")
        return questions[q]

    def write(question: str, schema_text: str, now):
        q = question.strip().split("\n")[0].strip()
        if q not in sql:
            raise ProviderError(UNKNOWN, model="fake")
        return sql[q]

    return FakeProvider(choose, sql=write, model="fake")
