"""Dostawca chmurowy: Gemini przez Google AI Studio, REST `generateContent` (O1, decyzja 5.12; D9; zasady twarde 5 i 6).

Granice (testy: tests/chat/test_cloud.py, test_no_egress.py):
  * cloud.enabled: false → obiektu nie da się utworzyć (CloudDisabled), a gdyby jednak istniał – `_post` sprawdza flagę jeszcze raz
    przed otwarciem połączenia. Import modułu nie otwiera żadnego gniazda.
  * Co wychodzi (zasada 5): `cloud_payload` to JEDYNE miejsce, które składa treść żądania – pytanie, schemat (katalog z listą
    urządzeń albo opis widoków chat_*), historia w postaci pytanie/wywołanie, „teraz”. Wyników narzędzi i liczb z bazy nie ma
    w argumentach tej funkcji, więc nie mogą trafić do ładunku. Wysyłane bajty = `payload_bytes(cloud_payload)`; ten sam słownik
    trafia do chat_log.cloud_payload (LLMReply / ProviderError.cloud_payload).
  * Klucz (zasada 6): wyłącznie ze zmiennej środowiska o nazwie z cloud.api_key_env. Idzie w nagłówku `x-goog-api-key` (nie
    w adresie), nie ma go w ładunku, w repr ani w komunikatach błędów. Przekierowania HTTP wyłączone – nagłówek z kluczem
    nie pójdzie pod inny adres.
  * Adres: tylko https://generativelanguage.googleapis.com; dla testów także http na adresie IP pętli zwrotnej (atrapa).
    W config/chat.yaml nie ma pola adresu – produkcja zawsze idzie do Google AI Studio.
  * HTTP 429 (darmowy limit) → QuotaExceeded z rodzajem limitu (dobowy / minutowy / nierozpoznany – z treści błędu Google).
    HTTP 5xx, brak odpowiedzi w limicie czasu i połączenie zerwane po wysłaniu → CloudBusy (tryb „Automatycznie” pyta
    następny model; decyzja 10.12). 4xx (400, 401, 403, 404…) i 3xx → ProviderError bez następnego modelu.
    Nie da się połączyć (URLError, także z przekroczonym czasem łączenia) → „Brak połączenia”, bez następnego modelu.
    Jeden obiekt = jeden model z cloud.models, jedno żądanie na wywołanie, bez ponawiania. Wybór modelu, przejście na następny
    w trybie „Automatycznie” i licznik limitów – cloud_choice.py (decyzja 7.12). Nigdy nie przełączamy na model lokalny.
    Każdy błąd przenosi `cloud_payload` – próba wysłania też trafia do chat_log.
  * Log kontenera (lista „E6 k8 – po powrocie” (4)): każdy błąd żądania, które wyszło – jedna linia: model, status
    (np. „HTTP 503”, „brak odpowiedzi w czasie”) i czas od wysłania. Nigdy treść pytania, odpowiedzi, klucz ani cloud_payload
    – ta jest w chat_log (zasada 5). Statusy to stałe słowa z LOG_STATUS, nie komunikaty wyjątków.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping

from .. import catalog
from .base import (CloudBusy, CloudDisabled, Exchange, InvalidModelOutput, LLMProvider, LLMReply, ProviderError,
                   ProviderNotAvailable, QuotaExceeded, history_calls, now_text)

PROVIDER = "gemini"
GOOGLE_AI_STUDIO = "https://generativelanguage.googleapis.com/v1beta"
GOOGLE_HOST = "generativelanguage.googleapis.com"
MAX_RESPONSE_BYTES = 1 << 20
MAX_ERROR_BYTES = 64 << 10
DEFAULT_TIMEOUT_S = 30.0
_MODEL = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,63}$")             # nazwa modelu idzie do ścieżki adresu
SQL_SCHEMA = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}
SQL_INSTRUCTION = ("You write exactly one PostgreSQL SELECT statement for a question about plant data (Polish questions). "
                   "Use only the views described below. No comments, no semicolon. "
                   'Answer only with JSON {"sql": "<statement>"}.')

Opener = Callable[[urllib.request.Request, float], Any]
log = logging.getLogger("chat.cloud")

# komunikat błędu (stały tekst z tego modułu) → status do logu; HTTP – z kodu (CloudBusy, QuotaExceeded, _http_error)
LOG_STATUS = {
    "Brak połączenia": "brak połączenia",
    "Odpowiedź modelu w chmurze została przerwana": "odpowiedź przerwana",
    "Odpowiedź modelu w chmurze jest zbyt duża": "odpowiedź za duża",
    "Model w chmurze zwrócił odpowiedź, której": "odpowiedź nieczytelna",
    "Model w chmurze odmówił": "odmowa odpowiedzi",
    "Model w chmurze zwrócił odpowiedź w niewłaściwej": "odpowiedź w złej postaci",
    "Model w chmurze nie zwrócił zapytania SQL": "brak SQL w odpowiedzi",
}


def log_status(exc: BaseException) -> str:
    """Krótki status błędu do logu kontenera – bez treści, klucza i komunikatu z zewnątrz."""
    if isinstance(exc, CloudBusy):
        return {"timeout": "brak odpowiedzi w czasie", "dropped": "połączenie zerwane po wysłaniu"}.get(
            exc.reason, f"HTTP {exc.reason}")
    if isinstance(exc, QuotaExceeded):
        return f"HTTP 429 ({ {'day': 'dobowy', 'minute': 'minutowy'}.get(exc.kind, 'nierozpoznany') })"
    code = getattr(exc, "http_status", None)
    if isinstance(code, int):
        return f"HTTP {code}"
    text = str(exc) if isinstance(exc, ProviderError) else ""
    for prefix, status in LOG_STATUS.items():
        if text.startswith(prefix):
            return status
    return f"błąd ({type(exc).__name__})"


def log_failure(model: str, exc: BaseException, started: float, clock: Callable[[], float] = time.monotonic) -> None:
    log.warning("chmura: błąd model=%s status=%s czas=%.1f s", model, log_status(exc), clock() - started)


def check_base_url(url: str) -> str:
    """Dozwolony adres API: Google AI Studio po https albo atrapa na adresie pętli zwrotnej (testy). Inny → ValueError."""
    if not isinstance(url, str):
        raise ValueError("adres API: oczekiwany tekst")
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme == "https" and host == GOOGLE_HOST and parts.port in (None, 443) and not parts.username:
        return url.rstrip("/")
    if parts.scheme in ("http", "https") and not parts.username:
        try:                                                      # tylko adres IP pętli – nazwa (np. localhost) nie
            loopback = ipaddress.ip_address(host).is_loopback     # przejdzie przez DNS ani plik hosts
        except ValueError:
            loopback = False
        if loopback:
            return url.rstrip("/")
    raise ValueError(f"adres API {url!r} niedozwolony – tylko Google AI Studio ({GOOGLE_AI_STUDIO})")


def cloud_payload(question: str, schema_text: str, history: Iterable[Exchange], now: datetime,
                  response_schema: dict, schema_field: str = "responseJsonSchema", thinking: str = "low",
                  thinking_case: str = "lower") -> dict:
    """Jedyne miejsce składające treść żądania do chmury (zasada 5, D9). Wejście: pytanie, schemat (tekst konfiguracji, bez danych),
    historia pytanie/wywołanie (D4), „teraz”, schemat odpowiedzi JSON, poziom myślenia modelu (cloud.models[].thinking).
    Wynik = ciało żądania generateContent, zapisywane w chat_log.cloud_payload. Funkcja czysta: te same dane → ta sama treść
    (podgląd przed wysłaniem = to, co wyjdzie).
    Bez parametrów próbkowania (temperature, topP, topK, candidateCount): dokumentacja Gemini (7.12) – wycofane, od 3.6 Flash
    ignorowane, w kolejnych generacjach HTTP 400. Poziom myślenia – najniższy obsługiwany przez model (krótszy czas, mniej
    tokenów). Decyzja 7.12: małymi literami, jak w przykładach kodu Google dla 3.8 Flash; wielkie (enum z opisu API) tylko
    z cloud.thinking_level_case: upper – ręcznie, bez automatycznego przełączania."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("pytanie: oczekiwany niepusty tekst")
    if not isinstance(schema_text, str) or not schema_text.strip():
        raise ValueError("schemat: oczekiwany niepusty tekst")
    contents = []
    for q, call in history_calls(history):
        contents.append({"role": "user", "parts": [{"text": q}]})
        contents.append({"role": "model", "parts": [{"text": json.dumps(call, ensure_ascii=False, sort_keys=True)}]})
    contents.append({"role": "user", "parts": [{"text": f"Now: {now_text(now)}\nQuestion: {question.strip()}"}]})
    return {"systemInstruction": {"parts": [{"text": schema_text}]},
            "contents": contents,
            "generationConfig": {"responseMimeType": "application/json", schema_field: response_schema,
                                 "thinkingConfig": {"thinkingLevel": thinking.upper() if thinking_case == "upper" else thinking}}}


def payload_bytes(payload: dict) -> bytes:
    """Ciało żądania HTTP – dokładnie ten słownik, który trafia do chat_log.cloud_payload."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def payload_digest(payload: dict) -> str:
    """Skrót SHA-256 wysyłanych bajtów – wiąże podgląd w oknie z tym, co naprawdę wyjdzie (review k6 U5)."""
    return hashlib.sha256(payload_bytes(payload)).hexdigest()


class PreviewMismatch(ProviderError):
    """Treść wyboru narzędzia różni się od pokazanej w podglądzie (albo podglądu nie było) – nic nie wyszło (review k6 U5)."""

    def __init__(self):
        super().__init__("Treść do wysłania różni się od podglądu – nic nie wysłano do chmury. Otwórz podgląd jeszcze raz.",
                         cloud_payload=None)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D401 – przekierowanie = błąd HTTP 3xx
        return None


def _default_opener(request: urllib.request.Request, timeout: float):
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)


class GeminiProvider(LLMProvider):
    """Gemini (Google AI Studio). cloud – sekcja cloud z config/chat.yaml (po config._cloud); tool_schema – stały prefiks
    wyboru narzędzia (base.tool_schema_text, od k4 – prefiks routera). env – środowisko procesu (domyślnie os.environ);
    model – id jednego modelu z cloud.models. before_send – wołane tuż przed otwarciem połączenia, po złożeniu ładunku
    (rezerwacja w liczniku limitów, cloud_choice.py); może zgłosić QuotaExceeded – wtedy nic nie wychodzi.
    check_payload – wołane z ładunkiem wyboru narzędzia przed rezerwacją i wysłaniem (okno czatu: zgodność z podglądem, review
    k6 U5); zgłasza PreviewMismatch – wtedy nic nie wychodzi i nic nie jest liczone w limicie.
    base_url i opener tylko dla testów (atrapa HTTP)."""

    name = PROVIDER
    is_cloud = True

    def __init__(self, cloud: Mapping, tool_schema: str, *, model: str, env: Mapping[str, str] | None = None,
                 base_url: str = GOOGLE_AI_STUDIO, opener: Opener | None = None, timeout_s: float = DEFAULT_TIMEOUT_S,
                 strict_schema: bool = False, before_send: Callable[[], None] | None = None,
                 check_payload: Callable[[dict], None] | None = None):
        if not isinstance(cloud, Mapping) or cloud.get("enabled") is not True:
            raise CloudDisabled("Model w chmurze jest wyłączony (config/chat.yaml: cloud.enabled: false).")
        if cloud.get("provider") != PROVIDER:
            raise ProviderNotAvailable(f"cloud.provider: obsługiwany tylko {PROVIDER} (O1).")
        if not isinstance(model, str) or not _MODEL.match(model):
            raise ProviderNotAvailable("cloud.models: niepoprawna nazwa modelu Gemini.")
        entry = next((m for m in cloud.get("models") or () if isinstance(m, Mapping) and m.get("id") == model), None)
        if entry is None:
            raise ProviderNotAvailable(f"cloud.models: modelu {model} nie ma na liście w config/chat.yaml.")
        thinking = entry.get("thinking")
        if thinking not in ("minimal", "low", "medium", "high"):
            raise ProviderNotAvailable(f"cloud.models: model {model} bez poziomu myślenia (thinking) w config/chat.yaml.")
        schema_field = cloud.get("response_schema_field", "responseJsonSchema")
        if schema_field not in ("responseJsonSchema", "responseSchema"):
            raise ProviderNotAvailable("cloud.response_schema_field: responseJsonSchema albo responseSchema.")
        thinking_case = cloud.get("thinking_level_case", "lower")
        if thinking_case not in ("lower", "upper"):
            raise ProviderNotAvailable("cloud.thinking_level_case: lower albo upper.")
        env_name = cloud.get("api_key_env")
        if not isinstance(env_name, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", env_name):
            raise ProviderNotAvailable("cloud.api_key_env: oczekiwana nazwa zmiennej środowiska.")
        key = (os.environ if env is None else env).get(env_name) or ""
        if not key.strip():
            raise ProviderNotAvailable(f"Brak klucza API modelu w chmurze: zmienna {env_name} nie jest ustawiona w .env.")
        if not isinstance(tool_schema, str) or not tool_schema.strip():
            raise ValueError("tool_schema: oczekiwany niepusty tekst")
        self.model = model
        self._schema_field = schema_field
        self._thinking = thinking
        self._thinking_case = thinking_case
        self._cloud = cloud                                              # _post sprawdza cloud.enabled przed każdym wysłaniem
        self._before_send = before_send
        self._check_payload = check_payload
        self._key = key.strip()
        self._url = f"{check_base_url(base_url)}/models/{model}:generateContent"
        self._opener = opener or _default_opener
        self._timeout = float(timeout_s)
        self._tool_schema = tool_schema
        self._tool_response = catalog.response_schema(strict=strict_schema)

    def __repr__(self) -> str:                                           # bez klucza
        return f"GeminiProvider(model={self.model!r}, url={self._url!r})"

    # --- podgląd treści (D9: przed wysłaniem) – bez sieci --------------------------------------------------------------------

    def preview_choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> dict:
        return cloud_payload(question, self._tool_schema, history, now, self._tool_response, self._schema_field,
                             self._thinking, self._thinking_case)

    def preview_write_sql(self, question: str, schema_text: str, now: datetime, correction: str | None = None) -> dict:
        text = question if not correction else f"{question.strip()}\n{correction}"   # poprawka: tylko komunikat (k5)
        return cloud_payload(text, f"{SQL_INSTRUCTION}\n{schema_text}", (), now, SQL_SCHEMA, self._schema_field,
                             self._thinking, self._thinking_case)

    # --- LLMProvider ----------------------------------------------------------------------------------------------------------

    def choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
        payload = self.preview_choose_tool(question, history, now)
        if self._check_payload is not None:
            self._check_payload(payload)                                 # U5: tylko treść z podglądu, inaczej nic nie wychodzi
        started = time.monotonic()
        data, usage = self._post(payload)
        if not isinstance(data, dict):
            exc = ProviderError("Model w chmurze zwrócił odpowiedź w niewłaściwej postaci.", cloud_payload=payload,
                                model=self.model)
            log_failure(self.model, exc, started)
            raise exc
        return LLMReply(data, PROVIDER, self.model, payload, *usage)

    def write_sql(self, question: str, schema_text: str, now: datetime, *, correction: str | None = None) -> LLMReply:
        payload = self.preview_write_sql(question, schema_text, now, correction)
        started = time.monotonic()
        data, usage = self._post(payload)
        if not isinstance(data, dict) or not isinstance(data.get("sql"), str):
            exc = ProviderError("Model w chmurze nie zwrócił zapytania SQL.", cloud_payload=payload, model=self.model)
            log_failure(self.model, exc, started)
            raise exc
        return LLMReply(data["sql"], PROVIDER, self.model, payload, *usage)

    # --- HTTP: jedno żądanie, bez ponawiania ----------------------------------------------------------------------------------

    def _post(self, payload: dict) -> tuple[Any, tuple[int | None, int | None]]:
        if self._cloud.get("enabled") is not True:                       # druga linia: nic nie wychodzi bez włączonej chmury
            raise CloudDisabled("Model w chmurze jest wyłączony.")
        request = urllib.request.Request(self._url, data=payload_bytes(payload), method="POST",
                                         headers={"Content-Type": "application/json; charset=utf-8",
                                                  "x-goog-api-key": self._key})
        if self._before_send is not None:
            self._before_send()                                          # licznik limitów: rezerwacja albo QuotaExceeded
        sent_at = time.monotonic()
        try:
            return self._exchange(request, payload)
        except ProviderError as exc:
            if exc.model is None:
                exc.model = self.model                                   # chat_log: który model dostał treść
            log_failure(self.model, exc, sent_at)                        # log kontenera: model, status, czas – bez treści
            raise
        except Exception:                                                # noqa: BLE001 – zasada 5: żądanie mogło wyjść,
            err = ProviderError("Odpowiedź modelu w chmurze została przerwana albo jest nieczytelna. Pytanie nie zostało "
                                "przetworzone.", cloud_payload=payload, model=self.model)   # więc niesie treść
            log_failure(self.model, err, sent_at)
            raise err from None

    def _exchange(self, request: urllib.request.Request, payload: dict) -> tuple[Any, tuple[int | None, int | None]]:
        try:
            with self._opener(request, self._timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(MAX_ERROR_BYTES) if exc.code == 429 else b""
            except OSError:
                body = b""
            finally:
                exc.close()
            raise _http_error(exc.code, exc.headers, payload, body, self.model) from None
        except TimeoutError:
            # urllib owija błędy łączenia i wysyłania w URLError; goły TimeoutError = żądanie wyszło, a odpowiedzi nie było
            # w limicie czasu (oczekiwanie na nagłówki albo czytanie odpowiedzi) – k8: 30 s przy przeciążonym modelu
            seconds = f"{self._timeout:g}".replace(".", ",")
            raise CloudBusy(f"Model {self.model} w chmurze nie odpowiedział w {seconds} s. Pytanie nie zostało "
                            "przetworzone.", cloud_payload=payload, model=self.model, reason="timeout") from None
        except Exception as exc:                                         # noqa: BLE001 – rozróżnienie niżej, reszta dalej
            # urllib owija w URLError wszystko do wysłania żądania włącznie; zerwanie (RemoteDisconnected, reset, niepełna
            # odpowiedź) przy czekaniu na odpowiedź albo jej czytaniu = żądanie wyszło (decyzja 10.12: następny model).
            # Wyjątki http.client rozpoznajemy po module klasy – bez importu http (strażnik połączeń w test_app.py).
            if not isinstance(exc, urllib.error.URLError) and (
                    isinstance(exc, ConnectionError) or type(exc).__module__ == "http.client"):
                raise CloudBusy(f"Połączenie z modelem {self.model} w chmurze zostało zerwane po wysłaniu pytania. Pytanie "
                                "nie zostało przetworzone.", cloud_payload=payload, model=self.model,
                                reason="dropped") from None
            if isinstance(exc, OSError):                                 # URLError i inne błędy sieci przed wysłaniem
                raise ProviderError("Brak połączenia z modelem w chmurze (Gemini). Pytanie nie zostało przetworzone.",
                                    cloud_payload=payload, model=self.model) from None
            raise
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("Odpowiedź modelu w chmurze jest zbyt duża.", cloud_payload=payload, model=self.model)
        return _parse(raw, payload)


def quota_kind(body: bytes) -> tuple[str | None, float | None]:
    """Rodzaj limitu z treści błędu 429 Google (google.rpc.QuotaFailure → quotaId z „PerDay” / „PerMinute”; RetryInfo →
    retryDelay „39s”). Format nieopisany na stronach limitów Gemini (sprawdzone 7.12) – stąd ostrożnie: czego nie da się
    odczytać, to None (licznik traktuje to jak limit minutowy)."""
    try:
        details = json.loads(body.decode("utf-8"))["error"]["details"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, None
    kind, retry = None, None
    for d in details if isinstance(details, list) else ():
        if not isinstance(d, dict):
            continue
        violations = d.get("violations") if str(d.get("@type", "")).endswith("QuotaFailure") else None
        for v in violations if isinstance(violations, list) else ():
            qid = str(v.get("quotaId", "")) if isinstance(v, dict) else ""
            if "PerDay" in qid:
                kind = "day"
            elif "PerMinute" in qid and kind is None:
                kind = "minute"
        if str(d.get("@type", "")).endswith("RetryInfo"):
            m = re.fullmatch(r"(\d{1,6}(?:\.\d+)?)s", str(d.get("retryDelay", "")))
            retry = float(m.group(1)) if m else None
    return kind, retry


def _http_error(code: int, headers: Any, payload: dict, body: bytes = b"", model: str | None = None) -> ProviderError:
    err = _http_error_text(code, headers, payload, body, model)
    err.http_status = code                                               # log kontenera: sam kod (log_status)
    return err


def _http_error_text(code: int, headers: Any, payload: dict, body: bytes, model: str | None) -> ProviderError:
    if code == 429:
        kind, retry = quota_kind(body)
        header = (headers.get("Retry-After") if headers is not None else None) or ""
        if retry is None and header.strip().isdigit():
            retry = float(header.strip())
        what = {"day": "dobowy", "minute": "minutowy"}.get(kind, "")
        return QuotaExceeded(f"Model {model} w chmurze przekroczył {what + ' ' if what else ''}darmowy limit zapytań (HTTP 429).",
                             cloud_payload=payload, model=model, kind=kind, retry_after_s=retry)
    if code in (401, 403):
        return ProviderError(f"Klucz API modelu w chmurze został odrzucony (HTTP {code}) – sprawdź klucz w .env.",
                             cloud_payload=payload, model=model)
    if 300 <= code < 400:
        return ProviderError(f"Usługa chmurowa zwróciła przekierowanie (HTTP {code}) – nie wysyłam pod inny adres.",
                             cloud_payload=payload, model=model)
    if code == 503:
        return CloudBusy(f"Model {model} w chmurze jest chwilowo przeciążony (HTTP {code}).", cloud_payload=payload,
                         model=model, reason="503")
    if code >= 500:                     # 500, 504 i inne 5xx: błąd serwera Google → następny model (decyzja 10.12)
        return CloudBusy(f"Model {model} w chmurze zwrócił błąd serwera (HTTP {code}).", cloud_payload=payload, model=model,
                         reason=str(code))
    return ProviderError(f"Model w chmurze odrzucił zapytanie (HTTP {code}).", cloud_payload=payload, model=model)


def _int_or_none(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _parse(raw: bytes, payload: dict) -> tuple[Any, tuple[int | None, int | None]]:
    """Odpowiedź generateContent: candidates[0].content.parts[].text = JSON wg schematu; usageMetadata – tokeny."""
    # InvalidModelOutput (podklasa ProviderError): router zamienia ją na dopytanie, jak u modelu lokalnego (E6 poprawki 1, 2b)
    bad = InvalidModelOutput("Model w chmurze zwrócił odpowiedź, której nie da się odczytać.", cloud_payload=payload)
    try:
        body = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise bad from None
    if not isinstance(body, dict):
        raise bad
    feedback = body.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise ProviderError("Model w chmurze odmówił odpowiedzi na to pytanie.", cloud_payload=payload)
    try:
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        data = json.loads(text)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise bad from None
    usage = body.get("usageMetadata") if isinstance(body.get("usageMetadata"), dict) else {}
    out = _int_or_none(usage.get("candidatesTokenCount"))
    thoughts = _int_or_none(usage.get("thoughtsTokenCount"))            # myślenie to też tokeny wyjścia (płatne, liczone
    if out is not None and thoughts is not None:                         # do limitu) – chat_log ma pokazać pełny koszt
        out += thoughts
    return data, (_int_or_none(usage.get("promptTokenCount")), out)
