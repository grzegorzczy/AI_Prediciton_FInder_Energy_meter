"""Interfejs dostawcy modelu (D1, D9) – minimum potrzebne w k7 (dostawca chmurowy, audyt).

Model robi dwie rzeczy i tylko je: wybiera narzędzie z parametrami (`choose_tool`) albo pisze SELECT do widoków chat_* (`write_sql`).
Liczby, okresy i odpowiedź liczy kod. Dostawca zwraca `LLMReply`: surowe wywołanie / tekst SQL od modelu oraz dane do chat_log
(dostawca, model, tokeny, dokładna treść wysłana do chmury – zasada twarda 5). Walidację wywołania robi router (catalog.validate).

Do uzupełnienia w k4 (router, ollama.py, fake.py):
  * wspólny stały prefiks promptu dla Ollamy i chmury (przykłady few-shot, aliasy wykryte w pytaniu) – teraz `tool_schema_text`
    daje tylko katalog i listę urządzeń; po k4 oba dostawcy dostają ten sam prefiks z routera;
  * format „teraz” i historii w prompcie (D1, D4) – teraz `now_text` i `Exchange`; k4 może zmienić, byle w jednym miejscu;
  * w k5: poprawka SQL po błędzie walidatora (D5) – nowy parametr `write_sql`; do chmury wolno wtedy wysłać tylko komunikat
    walidatora, nigdy tekstu błędu bazy (może zawierać wartości z danych).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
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

    def __init__(self, message: str, *, cloud_payload: dict | None = None):
        super().__init__(message)
        self.cloud_payload = cloud_payload


class QuotaExceeded(ProviderError):
    """Przekroczony limit dostawcy (HTTP 429, darmowy limit Google AI Studio – O1). Bez ponawiania w pętli."""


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
class LLMReply:
    """Odpowiedź dostawcy. value: choose_tool → dict {"tool", "args"} (surowy, przed catalog.validate); write_sql → str (SQL).
    cloud_payload: dokładnie ta treść, która poszła do chmury (chat_log.cloud_payload); None – model lokalny."""
    value: Any
    provider: str                    # chat_log.provider: "ollama" albo dostawca chmurowy ("gemini")
    model: str | None
    cloud_payload: dict | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None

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
    def write_sql(self, question: str, schema_text: str, now: datetime) -> LLMReply:
        """Ścieżka SQL (D5): LLMReply.value = tekst jednego SELECT. schema_text – opis widoków chat_* (bez danych)."""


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
