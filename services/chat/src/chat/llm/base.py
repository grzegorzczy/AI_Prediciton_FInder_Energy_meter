"""Interfejs dostawcy modelu (D1, D9) – minimum potrzebne w k7 (dostawca chmurowy, audyt).

Model robi dwie rzeczy i tylko je: wybiera narzędzie z parametrami (`choose_tool`) albo pisze SELECT do widoków chat_* (`write_sql`).
Liczby, okresy i odpowiedź liczy kod. Dostawca zwraca `LLMReply`: surowe wywołanie / tekst SQL od modelu oraz dane do chat_log
(dostawca, model, tokeny, dokładna treść wysłana do chmury – zasada twarda 5). Walidację wywołania robi router (catalog.validate).

k4: wspólny prefiks i końcówka promptu – chat/prompt.py (router_prefix: ten sam tekst dla Ollamy i jako systemInstruction
chmury); `tool_schema_text` zostaje dla zgodności testów k7. Odpowiedź modelu, której nie da się odczytać jako obiektu JSON
→ InvalidModelOutput (router: jedna ponowna próba przy modelu lokalnym).
k5: poprawka SQL po błędzie (D5) – parametr `correction` w `write_sql` (dopisek do pytania). Do chmury idzie w nim tylko
komunikat walidatora albo stały opis SQLSTATE, nigdy tekst błędu bazy (może zawierać wartości z danych) – sqlpath.correction_text.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Protocol

from .. import catalog
from ..errors import CallError

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# --- błędy dostawcy ------------------------------------------------------------------------------------------------------------

class ProviderError(Exception):
    """Błąd dostawcy modelu. Komunikat (str) jest po polsku i może trafić do użytkownika – nigdy nie zawiera klucza API.
    `cloud_payload` – treść, którą próbowano wysłać do chmury (do chat_log, zasada 5); None, gdy nic nie wyszło z komputera.
    Router (k4) pokazuje komunikat i kończy pytanie: błąd nie przełącza na inny tryb ani innego dostawcę (D4, D9)."""

    def __init__(self, message: str, *, cloud_payload: dict | None = None, model: str | None = None):
        super().__init__(message)
        self.cloud_payload = cloud_payload
        self.model = model
        # tryb „Automatycznie” (decyzja 7.12): wcześniejsze próby tego samego kroku (429, 503, brak odpowiedzi) – każda
        # poszła do chmury, więc każda trafia do chat_log osobnym wpisem (zasada 5); chatlog.attempt_entries
        self.earlier_attempts: tuple["FailedAttempt", ...] = ()


class InvalidModelOutput(ProviderError):
    """Model odpowiedział, ale treści nie da się odczytać jako obiektu JSON (k4). Router ponawia raz – tylko model lokalny."""


class QuotaExceeded(ProviderError):
    """Przekroczony limit dostawcy (HTTP 429, darmowy limit Google AI Studio – O1) albo limit z naszego licznika (wtedy
    cloud_payload = None – nic nie wyszło). kind: "day" / "minute" / None (nie da się rozpoznać z odpowiedzi Google);
    retry_after_s – czas ponowienia podany przez Google (nagłówek Retry-After albo RetryInfo), jeśli był."""

    def __init__(self, message: str, *, cloud_payload: dict | None = None, model: str | None = None,
                 kind: str | None = None, retry_after_s: float | None = None):
        super().__init__(message, cloud_payload=cloud_payload, model=model)
        self.kind = kind
        self.retry_after_s = retry_after_s


class CloudBusy(ProviderError):
    """Model w chmurze nie odpowiedział z przyczyn po stronie serwera, a żądanie już wyszło (cloud_payload ustawiony):
    HTTP 5xx (`reason`: kod, np. "503"), brak odpowiedzi w limicie czasu klienta ("timeout") albo połączenie zerwane po wysłaniu
    ("dropped"). Tryb „Automatycznie” wysyła wtedy to samo pytanie do następnego modelu z listy (lista „E6 k8 – po powrocie” (3),
    decyzja 10.12 z review nocy); limitu modelu to nie zmienia (to nie 429). Błąd naszego żądania albo klucza (400, 401, 403,
    404) i brak połączenia przed wysłaniem (sieć) to zwykły ProviderError – inny model tego nie naprawi."""

    def __init__(self, message: str, *, cloud_payload: dict | None = None, model: str | None = None, reason: str = "503"):
        super().__init__(message, cloud_payload=cloud_payload, model=model)
        self.reason = reason


class ProviderNotAvailable(ProviderError):
    """Dostawcy nie da się użyć: chmura wyłączona w config/chat.yaml albo brak klucza w środowisku. Nic nie zostało wysłane."""


class CloudDisabled(ProviderNotAvailable):
    """cloud.enabled: false – dostawcy chmurowego nie da się utworzyć ani wywołać (D9)."""


# --- dane wejściowe i odpowiedź ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Exchange:
    """Jedna wymiana wątku (D4) w postaci, w jakiej idzie do modelu: pytanie + wywołanie narzędzia. Bez wyników i tabel –
    nie ma tu na nie miejsca, a `history_calls` odrzuca wywołanie z innymi polami niż tool/args."""
    question: str
    call: dict


@dataclass(frozen=True)
class FailedAttempt:
    """Próba wysłania do modelu w chmurze zakończona błędem (429, 503, brak odpowiedzi), po której tryb „Automatycznie” spróbował następnego
    modelu. Do chat_log jako osobny wpis ze statusem error (zasada 5: każde użycie chmury)."""
    model: str
    error: str
    cloud_payload: dict | None = field(default=None, repr=False)


@dataclass(frozen=True)
class LLMReply:
    """Odpowiedź dostawcy. value: choose_tool → dict {"tool", "args"} (surowy, przed catalog.validate); write_sql → str (SQL).
    cloud_payload: dokładnie ta treść, która poszła do chmury (chat_log.cloud_payload); None – model lokalny."""
    value: Any
    provider: str                    # chat_log.provider: "ollama" albo dostawca chmurowy ("gemini")
    model: str | None
    cloud_payload: dict | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    earlier_attempts: tuple[FailedAttempt, ...] = ()       # tryb „Automatycznie”: nieudane próby przed tą odpowiedzią

    @property
    def sent_to_cloud(self) -> bool:
        return self.cloud_payload is not None


class LLMProvider(ABC):
    """Wspólny interfejs dostawców: OllamaProvider (k4), FakeProvider (k4, atrapa), GeminiProvider (k7)."""

    name: str = ""                   # chat_log.provider
    is_cloud: bool = False

    @abstractmethod
    def choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
        """Wybór narzędzia: LLMReply.value = {"tool": …, "args": {…}}. history – do N ostatnich wymian (D4), now – „teraz”
        w strefie zakładu (okres liczy kod, D2)."""

    @abstractmethod
    def write_sql(self, question: str, schema_text: str, now: datetime, *, correction: str | None = None) -> LLMReply:
        """Ścieżka SQL (D5): LLMReply.value = tekst jednego SELECT. schema_text – reguły i opis widoków chat_* (bez danych);
        correction – dopisek przy jedynej poprawce (komunikat walidatora / opis SQLSTATE)."""


# --- wspólne kawałki promptu (k4 przeniesie je do routera) --------------------------------------------------------------------

class DeviceLike(Protocol):
    id: str
    name: str
    kind: str
    metrics: frozenset[str]


def tool_schema_text(devices: Iterable[DeviceLike]) -> str:
    """Schemat dla wyboru narzędzia (D9: „katalog z listą urządzeń”): instrukcja, katalog T1–T11 + sql/clarify/out_of_scope,
    urządzenia z config/devices.yaml (id, nazwa, rodzaj, mierzone wielkości). Tylko konfiguracja – żadnych wartości z bazy."""
    lines = ["You choose exactly one tool for a question about plant energy and machine data (Polish questions).",
             'Answer only with JSON {"tool": "<name>", "args": {...}}. Use only device ids from the list below.',
             "If the device, the period or the meaning is unclear, use clarify - never guess.",
             "Tools:", catalog.prompt_text(), "Devices:"]
    for d in sorted(devices, key=lambda d: d.id):
        lines.append(f"- {d.id}: {d.name} ({d.kind}; metrics: {', '.join(sorted(d.metrics))})")
    return "\n".join(lines)


def now_text(now: datetime) -> str:
    """„Teraz” do końcówki promptu (D1). Wymaga strefy czasu – bez niej model i kod liczyłyby różne doby."""
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now: wymagana chwila ze strefą czasu (strefa zakładu)")
    return f"{now.strftime('%Y-%m-%d %H:%M')} ({_WEEKDAYS[now.weekday()]}, UTC{now.strftime('%z')})"


def history_calls(history: Iterable[Exchange]) -> list[tuple[str, dict]]:
    """Sprawdza historię przed wysłaniem: każda wymiana to Exchange z pytaniem i wywołaniem zgodnym z katalogiem (tylko tool/args).
    Wywołanie z dodatkowymi polami (np. wynik) albo spoza katalogu → ValueError – wynik nie ma jak trafić do modelu."""
    out = []
    for i, ex in enumerate(history):
        if not isinstance(ex, Exchange) or not isinstance(ex.question, str) or not ex.question.strip():
            raise ValueError(f"historia[{i}]: oczekiwana wymiana (pytanie + wywołanie)")
        call = ex.call
        if not isinstance(call, dict) or set(call) != {"tool", "args"} or not isinstance(call["args"], dict):
            raise ValueError(f"historia[{i}]: wywołanie musi mieć dokładnie pola tool i args")
        try:
            catalog.validate(call)
        except CallError as exc:
            raise ValueError(f"historia[{i}]: wywołanie niezgodne z katalogiem ({exc})") from None
        out.append((ex.question, call))
    return out
