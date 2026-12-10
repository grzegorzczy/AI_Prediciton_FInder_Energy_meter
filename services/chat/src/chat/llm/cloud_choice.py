"""Wybór modelu w chmurze dla jednego pytania (decyzja Grzegorza 7.12) – tryb „Automatycznie” albo konkretny model.

* „Automatycznie” (domyślny): zawsze pierwszy DOSTĘPNY model wg kolejności cloud.models. Model po HTTP 429 jest pomijany
  (dobowy – do północy czasu pacyficznego, minutowy – 60 s; licznik: quota.py), a to samo pytanie idzie do następnego
  dostępnego modelu. Po odnowieniu limitu pierwszy model znów jest dostępny, więc wybór sam na niego wraca (bez stanu
  „ostatnio używany”). Po HTTP 5xx, braku odpowiedzi w limicie czasu i zerwaniu połączenia po wysłaniu (CloudBusy, lista
  „E6 k8 – po powrocie” (3), decyzja 10.12) to samo pytanie też idzie do następnego modelu. Próba jest policzona w liczniku (żądanie wyszło), ale model nie jest blokowany:
  pomijają go tylko dalsze kroki TEGO pytania (np. pisanie SQL po wyborze narzędzia), następne pytanie znów zaczyna od
  pierwszego. „Przerwij” zatrzymuje przejście na następny model. Gdy żaden model nie odpowie – komunikat z listą prób.
* Konkretny model: bez przełączania. Gdy model jest niedostępny (nasz licznik) albo zwróci 429 – komunikat po polsku
  z propozycją innego dostępnego modelu; wybiera użytkownik.

Granice: przy cloud.enabled: false obiektu nie da się utworzyć (CloudDisabled) i nic nie powstaje. Błąd chmury nigdy nie
przełącza na model lokalny (select.py, D9). Inne błędy niż 429 i CloudBusy (brak połączenia przed wysłaniem, 4xx, 3xx,
klucz, zła odpowiedź) kończą pytanie bez próby następnego modelu. Podgląd treści (U5) obejmuje w trybie „Automatycznie”
wszystkie modele listy, więc przejście na następny model wysyła treść, którą użytkownik już widział. Każda próba, która
wyszła z komputera, trafia do chat_log (LLMReply/ProviderError.earlier_attempts).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, tzinfo
from typing import Callable, Iterable, Mapping

from .base import (CloudBusy, CloudDisabled, Exchange, FailedAttempt, LLMProvider, LLMReply, ProviderError, ProviderNotAvailable,
                   QuotaExceeded)
from .quota import AVAILABLE, NOTE, ModelStatus, QuotaBook

AUTO = "auto"
AUTO_LABEL = "Automatycznie"
Maker = Callable[[str, Callable[[], None]], LLMProvider]     # (id modelu, rezerwacja przed wysłaniem) → dostawca jednego modelu


class _CounterBlocked(QuotaExceeded):
    """Licznik aplikacji nie dał rezerwacji tuż przed wysłaniem (inne pytanie zajęło limit). Nic nie wyszło z komputera."""

    def __init__(self, status: ModelStatus):
        super().__init__(f"{status.name}: {status.source_text}", cloud_payload=None, model=status.id)
        self.status = status


def _hm(moment: datetime, tz: tzinfo) -> str:
    local = moment.astimezone(tz)
    return f"{local.hour}:{local.minute:02d}"


class CloudChoice(LLMProvider):
    """Dostawca chmurowy z wyborem modelu. make(model_id, before_send) tworzy dostawcę jednego modelu (GeminiProvider
    z before_send = rezerwacja w liczniku); choice – AUTO albo
    id modelu z cloud.models (z okna czatu); tz – strefa zakładu (godziny w komunikatach)."""

    name = "gemini"
    is_cloud = True

    def __init__(self, cloud: Mapping, quota: QuotaBook, make: Maker, choice: str, tz: tzinfo, *,
                 should_stop: Callable[[], bool] | None = None):
        if not isinstance(cloud, Mapping) or cloud.get("enabled") is not True:
            raise CloudDisabled("Model w chmurze jest wyłączony (config/chat.yaml: cloud.enabled: false).")
        if choice != AUTO:
            try:
                quota.limit(choice)
            except ValueError:
                raise ProviderNotAvailable(f"Nieznany model w chmurze: {choice!r} – wybierz model z listy albo "
                                           f"„{AUTO_LABEL}”.") from None
        self.quota, self._make, self.choice, self._tz = quota, make, choice, tz
        self._should_stop = should_stop
        self._busy: dict[str, str] = {}      # model → powód (5xx / timeout / dropped) w tym pytaniu – obiekt żyje jedno pytanie

    @property
    def model(self) -> str | None:
        return None if self.choice == AUTO else self.choice

    def choose_tool(self, question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
        history = tuple(history)
        return self._ask(lambda p: p.choose_tool(question, history, now))

    def write_sql(self, question: str, schema_text: str, now: datetime, *, correction: str | None = None) -> LLMReply:
        return self._ask(lambda p: p.write_sql(question, schema_text, now, correction=correction))

    # --- wnętrze --------------------------------------------------------------------------------------------------------------

    def _ask(self, call: Callable[[LLMProvider], LLMReply]) -> LLMReply:
        return self._auto(call) if self.choice == AUTO else self._manual(call)

    def _send(self, model_id: str, call: Callable[[LLMProvider], LLMReply], failed: list[FailedAttempt]) -> LLMReply:
        """Jedno wywołanie modelu. Rezerwacja w liczniku dzieje się w dostawcy tuż przed otwarciem połączenia (po złożeniu
        ładunku), pod jedną blokadą – żądanie odrzucone wcześniej się nie liczy, a równoległe pytania nie przejdą ponad limit.
        Każdy wyjątek po wcześniejszej nieudanej próbie niesie earlier_attempts – te próby wyszły do chmury i idą do chat_log
        (zasada 5)."""
        def reserve() -> None:
            status = self.quota.reserve(model_id)
            if status is not None:
                raise _CounterBlocked(status)

        try:
            provider = self._make(model_id, reserve)
            return replace(call(provider), earlier_attempts=tuple(failed))
        except QuotaExceeded:
            raise                                              # 429 albo licznik – obsługa w _auto / _manual
        except Exception as exc:                               # noqa: BLE001 – dowolny błąd: dopinamy wcześniejsze próby
            try:
                exc.earlier_attempts = tuple(failed)
            except AttributeError:                             # wyjątek bez __dict__ – opakowanie, żeby próby nie zginęły
                err = ProviderError("Nieoczekiwany błąd przy pytaniu do modelu w chmurze.")
                err.earlier_attempts = tuple(failed)
                raise err from exc
            raise

    def _auto(self, call: Callable[[LLMProvider], LLMReply]) -> LLMReply:
        failed: list[FailedAttempt] = []
        reasons: list[tuple[str, str]] = list(self._busy.items())   # (model, powód) – do komunikatu, gdy żaden nie odpowie
        tried: set[str] = set(self._busy)                      # zajęte we wcześniejszym kroku tego pytania – pomijamy
        while True:
            model_id = self.quota.first_available(skip=tried)
            if model_id is not None and failed and self._should_stop is not None and self._should_stop():
                exc = ProviderError("Przerwane w oknie – pytanie nie poszło do następnego modelu w chmurze.", cloud_payload=None)
                exc.earlier_attempts = tuple(failed)
                raise exc
            if model_id is None:
                if any(r not in ("429", "counter") for _, r in reasons):   # CloudBusy – to nie „limity darmowe”
                    exc = ProviderError(self._none_answered_text(reasons), cloud_payload=None)
                else:
                    exc = QuotaExceeded(self._none_available_text(), cloud_payload=None)
                exc.earlier_attempts = tuple(failed)
                raise exc
            tried.add(model_id)
            try:
                return self._send(model_id, call, failed)
            except _CounterBlocked:                            # inne pytanie zajęło limit w międzyczasie – nic nie wyszło
                reasons.append((model_id, "counter"))
                continue
            except QuotaExceeded as exc:                        # 429 → licznik pomija model, próbujemy następny
                self.quota.record_429(model_id, exc.kind, exc.retry_after_s)
                failed.append(FailedAttempt(model_id, str(exc), exc.cloud_payload))
                reasons.append((model_id, "429"))
            except CloudBusy as exc:                            # 5xx / brak odpowiedzi / zerwanie → następny, bez blokady
                failed.append(FailedAttempt(model_id, str(exc), exc.cloud_payload))
                reasons.append((model_id, exc.reason))
                self._busy[model_id] = exc.reason

    def _manual(self, call: Callable[[LLMProvider], LLMReply]) -> LLMReply:
        status = self.quota.status(self.choice)
        if status.state != AVAILABLE:                          # nasz licznik – nic nie wysyłamy
            raise QuotaExceeded(self._manual_text(status), cloud_payload=None, model=self.choice)
        try:
            return self._send(self.choice, call, [])
        except _CounterBlocked as exc:
            raise QuotaExceeded(self._manual_text(exc.status), cloud_payload=None, model=self.choice) from None
        except QuotaExceeded as exc:
            status = self.quota.record_429(self.choice, exc.kind, exc.retry_after_s)
            raise QuotaExceeded(self._manual_text(status), cloud_payload=exc.cloud_payload, model=self.choice,
                                kind=exc.kind, retry_after_s=exc.retry_after_s) from None

    def _manual_text(self, s: ModelStatus) -> str:
        text = (f"Model {s.name} jest teraz niedostępny – {s.source_text}: {s.text(self._tz)} (dziś {s.used_today}/{s.rpd} "
                "zapytań tej aplikacji). Pytanie nie zostało przetworzone. ")
        other = self.quota.first_available(skip={s.id})
        if other is not None:
            return text + (f"Dostępny jest {self.quota.limit(other).name} – wybierz go w oknie czatu albo tryb "
                           f"„{AUTO_LABEL}”.")
        return text + self._earliest_text()

    def _none_answered_text(self, reasons: list[tuple[str, str]]) -> str:
        what = {"429": "limit zapytań (HTTP 429)", "503": "przeciążony (HTTP 503)", "timeout": "brak odpowiedzi w czasie",
                "dropped": "połączenie zerwane po wysłaniu", "counter": "limit wg licznika aplikacji"}

        def reason(r: str) -> str:
            return what.get(r) or (f"błąd serwera (HTTP {r})" if r.isdigit() else r)

        tried = "; ".join(f"{self.quota.limit(m).name} – {reason(r)}" for m, r in reasons)
        return (f"Żaden model w chmurze nie odpowiedział ({tried}). Pytanie nie zostało przetworzone. Spróbuj za chwilę "
                "albo wyłącz przełącznik chmury i zapytaj model lokalny.")

    def _none_available_text(self) -> str:
        return ("Żaden model w chmurze nie jest teraz dostępny (limity darmowe). Pytanie nie zostało przetworzone. "
                + self._earliest_text())

    def _earliest_text(self) -> str:
        snap = self.quota.snapshot()
        soonest = min(snap, key=lambda s: s.available_at or s.reset_at)
        when = _hm(soonest.available_at or soonest.reset_at, self._tz)
        return (f"Najwcześniej dostępny: {soonest.name} o {when}. Możesz wyłączyć przełącznik chmury i zapytać "
                "model lokalny.")


def choices(cloud: Mapping) -> list[tuple[str, str]]:
    """Lista wyboru w oknie czatu (k6): („auto”, „Automatycznie”) i modele z cloud.models w kolejności listy."""
    return [(AUTO, AUTO_LABEL)] + [(m["id"], m["name"]) for m in cloud.get("models") or ()]


def panel_rows(quota: QuotaBook, tz: tzinfo) -> dict:
    """Panel „Limity chmury dziś” (k6): wiersz na model + dopisek. Teksty gotowe do wyświetlenia (strefa zakładu)."""
    rows = []
    for s in quota.snapshot():
        rows.append({"model": s.id, "name": s.name, "today": f"{s.used_today} / {s.rpd}",
                     "minute": f"{s.used_minute} / {s.rpm}", "reset": _hm(s.reset_at, tz), "state": s.state,
                     "state_text": s.text(tz)})
    return {"rows": rows, "note": NOTE}
