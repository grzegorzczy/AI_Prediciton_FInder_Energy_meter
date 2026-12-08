"""Model lokalny przez Ollamę (D1, D7): /api/chat z odpowiedzią wymuszoną schematem JSON (`format`), temperatura 0, stały seed.

* Prompt: stały prefiks routera jako wiadomość systemowa (prompt.router_prefix – liczony raz, pamięć prefiksu Ollamy) i końcówka
  jako wiadomość użytkownika (prompt.router_suffix: historia, podpowiedź aliasów, „teraz” za historią, pytanie).
* Ustawienia z config/chat.yaml (llm): adres, model z listy dozwolonej (llm.models, *-cloud zablokowane w config.py), num_ctx,
  num_thread, keep_alive, temperature 0, seed. Pola, których nie ma w configu (wartości [po pomiarze] puste), nie idą do Ollamy.
  qwen3*: `think: false` (D7); inne modele bez tego pola.
* Jedno żądanie na wywołanie, bez ponawiania i bez przekierowań. Błąd sieci / HTTP → ProviderError po polsku; treść, której nie
  da się odczytać jako obiektu JSON → InvalidModelOutput (router ponawia raz). Nigdy nie przełączamy na chmurę (select.py).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping

from .. import catalog, prompt
from .base import Exchange, InvalidModelOutput, LLMProvider, LLMReply, ProviderError, now_text

PROVIDER = "ollama"
DEFAULT_TIMEOUT_S = 300.0            # zimny start modelu na CPU 87–135 s (pomiar 7.12), odpowiedź p95 45 s – z zapasem
MAX_RESPONSE_BYTES = 1 << 20
SQL_SCHEMA = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}
SQL_INSTRUCTION = ("You write exactly one PostgreSQL SELECT statement for a question about plant data (Polish questions). "
                   "Use only the views described below. No comments, no semicolon. "
                   'Answer only with JSON {"sql": "<statement>"}.')

Opener = Callable[[urllib.request.Request, float], Any]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D401 – przekierowanie = błąd HTTP 3xx
        return None


def _default_opener(request: urllib.request.Request, timeout: float):
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)


def keep_alive_value(value: Any) -> Any:
    """keep_alive z configu ("-1", "0", "30m") → wartość dla Ollamy: liczba sekund dla "-1"/"0" (Ollama nie przyjmuje
    tekstu bez jednostki), tekst z jednostką bez zmian."""
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


class OllamaProvider(LLMProvider):
    """llm – sekcja llm z config/chat.yaml (po config._llm); prefix – stały prefiks routera; suffix(question, history, now) –
    końcówka promptu (prompt.router_suffix z configiem). opener i timeout_s tylko dla testów."""

    name = PROVIDER
    is_cloud = False

    def __init__(self, llm: Mapping, prefix: str, suffix: Callable[[str, tuple, datetime], str], *, model: str | None = None,
                 opener: Opener | None = None, timeout_s: float = DEFAULT_TIMEOUT_S, strict_schema: bool | None = None):
        allowed = [m["name"] for m in llm.get("models") or ()]
        model = model or llm.get("default_model")
        if not model or model not in allowed:
            raise ProviderError(f"Model {model!r} nie jest na liście dozwolonych modeli (config/chat.yaml: llm.models).")
        if not isinstance(prefix, str) or not prefix.strip():
            raise ValueError("prefix: oczekiwany niepusty tekst")
        self.model = model
        self._url = str(llm["ollama_url"]).rstrip("/") + "/api/chat"
        self._prefix = prefix
        self._suffix = suffix
        self._opener = opener or _default_opener
        self._timeout = float(timeout_s)
        strict = llm.get("strict_schema", False) if strict_schema is None else strict_schema
        self._tool_format = catalog.response_schema(strict=bool(strict))
        opts: dict[str, Any] = {"temperature": llm.get("temperature", 0), "seed": llm.get("seed")}
        for key in ("num_ctx", "num_thread"):
            if llm.get(key) is not None:
                opts[key] = llm[key]
        self._options = {k: v for k, v in opts.items() if v is not None}
        self._keep_alive = keep_alive_value(llm.get("keep_alive"))

    def __repr__(self) -> str:
        return f"OllamaProvider(model={self.model!r}, url={self._url!r})"

    # --- treść żądania (bez sieci – testy kontraktu) ---------------------------------------------------------------------------

    def body(self, system: str, user: str, fmt: dict) -> dict:
        body: dict[str, Any] = {"model": self.model, "stream": False, "options": dict(self._options), "format": fmt,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self._keep_alive is not None:
            body["keep_alive"] = self._keep_alive
        if self.model.startswith("qwen3"):
            body["think"] = False                                        # D7
        return body

    def tool_body(self, question: str, history: Iterable[Exchange], now: datetime) -> dict:
        return self.body(self._prefix, self._suffix(question, tuple(history), now), self._tool_format)

    def sql_body(self, question: str, schema_text: str, now: datetime, correction: str | None = None) -> dict:
        """N4 (a): ten sam stały prefiks routera co przy wyborze narzędzia (bajt w bajt – po pytaniu SQL następne pytanie
        routera zostaje ciepłe); część SQL (reguły + opis widoków, też stała) ZA nim; „teraz” i pytanie na końcu."""
        user = f"{schema_text}\nNow: {now_text(now)}\nQuestion: {question.strip()}"
        if correction:
            user += f"\n{correction}"
        return self.body(self._prefix, user, SQL_SCHEMA)

    # --- LLMProvider ----------------------------------------------------------------------------------------------------------

    def choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
        data, usage = self._post(self.tool_body(question, history, now))
        return LLMReply(data, PROVIDER, self.model, None, *usage)

    def write_sql(self, question: str, schema_text: str, now: datetime, *, correction: str | None = None) -> LLMReply:
        data, usage = self._post(self.sql_body(question, schema_text, now, correction))
        if not isinstance(data.get("sql"), str):
            raise InvalidModelOutput("Model nie zwrócił zapytania SQL.", model=self.model)
        return LLMReply(data["sql"], PROVIDER, self.model, None, *usage)

    # --- HTTP -----------------------------------------------------------------------------------------------------------------

    def _post(self, body: dict) -> tuple[dict, tuple[int | None, int | None]]:
        request = urllib.request.Request(self._url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with self._opener(request, self._timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ProviderError(f"Model lokalny (Ollama) zwrócił błąd HTTP {exc.code}.", model=self.model) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ProviderError("Brak odpowiedzi modelu lokalnego (Ollama) – spróbuj za chwilę.", model=self.model) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("Odpowiedź modelu lokalnego jest zbyt duża.", model=self.model)
        try:
            payload = json.loads(raw.decode("utf-8"))
            content = payload["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise ProviderError("Ollama zwróciła odpowiedź w nieznanej postaci.", model=self.model) from None
        try:
            data = json.loads(content)
        except (ValueError, TypeError):
            raise InvalidModelOutput("Model zwrócił tekst, który nie jest poprawnym JSON.", model=self.model) from None
        if not isinstance(data, dict):
            raise InvalidModelOutput("Model zwrócił JSON, który nie jest obiektem.", model=self.model)
        usage = (_count(payload.get("prompt_eval_count")), _count(payload.get("eval_count")))
        return data, usage


def _count(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def make(cfg, *, model: str | None = None, opener: Opener | None = None, timeout_s: float = DEFAULT_TIMEOUT_S) -> OllamaProvider:
    """Dostawca z ChatConfig: prefiks i końcówka z prompt.py (ten sam prefiks dostaje chmura)."""
    return OllamaProvider(cfg.llm, prompt.router_prefix(cfg),
                          lambda q, h, now: prompt.router_suffix(cfg, q, h, now), model=model, opener=opener,
                          timeout_s=timeout_s)
