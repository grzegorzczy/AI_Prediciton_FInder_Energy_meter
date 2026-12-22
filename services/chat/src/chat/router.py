"""Router pytania (D1, D4): model wybiera narzędzie, kod sprawdza, dopytuje, liczy i składa odpowiedź z szablonu.

Przebieg `ask`:
  0. polecenie (tryb rozkazujący z listy, „proszę / możesz + czasownik” – intents.is_command) → odmowa z szablonu, bez modelu;
  1. katalog odpowiedzi (config: link_answers – L7, L8, L9) – pytanie o wykres / kalendarz → odesłanie do pulpitu, bez modelu;
  2. dostawca dla pytania (select.provider_for: chmura tylko na wyraźne żądanie, nigdy jako zastępstwo – D9);
  3. wybór narzędzia: wywołanie → catalog.validate (urządzenie istnieje i mierzy wielkość). Błędny JSON albo wywołanie spoza
     katalogu → JEDNA ponowna próba z komunikatem walidatora, potem komunikat dla użytkownika. Dotyczy tylko modelu lokalnego:
     w chmurze każde wywołanie to osobne użycie (zasada 5, limit zapytań, czwartkowy test – najwyżej 3), więc bez ponawiania;
  4. out_of_scope → odmowa z 3 przykładami; clarify → pytanie modelu z przyciskami; sql → ścieżka SQL (k5);
  5. okres z kodu (D1, k4b): jednoznaczne wyrażenie okresu w pytaniu (period_words), a model podał inny zakres albo żaden →
     rozstrzyga kod; w chat_log tool_args.period_source = "code" i okres modelu;
     dopytanie przez kod (D4): brak urządzenia / wielkości / okresu, kilka pasujących urządzeń, urządzenie, którego pytanie nie
     wymienia (model zgadł), albo `all` bez słowa zbiorczego (intents.is_collective) – przyciski z wywołaniem dokończonym przez
     kod (`choose`, bez ponownego pytania modelu);
  6. narzędzie (runner: rola app_chat, tylko odczyt, limit czasu) → szablon (render.py) → wymiana w wątku → wpis chat_log.
Wątek (D4): do N wymian w postaci pytanie + wywołanie (Exchange) – wyniku nie ma gdzie zapisać, więc nie trafi do modelu ani
do chmury (zasada 5). Koniec wątku: „Nowa rozmowa” (reset) albo 30 min bezczynności.
Router nie zapisuje chat_log sam – zwraca wpisy (Outcome.log); zapis robi usługa (k6) rolą app_chat_log.
"""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Callable

from . import catalog, intents, period_words, periods, render, sqlpath
from .aliases import normalize
from .chatlog import ChatLogEntry, attempt_entries
from .errors import CallError, PeriodError, PeriodTooLong
from .llm import select
from .llm.base import Exchange, InvalidModelOutput, LLMProvider, LLMReply, ProviderError
from .llm.cloud_choice import AUTO
from .prompt import compact_call

Runner = Callable[[dict, datetime], object]          # (wywołanie po validate, „teraz”) → ToolResult
RETRY_NOTE = "(Your previous answer was rejected: {error}. Answer again with one valid call from the catalog.)"
ENERGY_TOOLS = ("energy_summary", "idle_off_hours")
PERIOD_CHOICES = (("dziś", {"kind": "today"}), ("wczoraj", {"kind": "yesterday"}), ("ten tydzień", {"kind": "this_week"}),
                  ("zeszły tydzień", {"kind": "last_week"}), ("ten miesiąc", {"kind": "this_month"}),
                  ("zeszły miesiąc", {"kind": "last_month"}))
THIS_YEAR_CHOICE = ("w tym roku (od 1 stycznia)", {"kind": "this_year"})
LAST_365_CHOICE = ("ostatnie 365 dni", {"kind": "last_n_days", "n": 365})
YEAR_QUESTIONS = {     # period_words.year_question → (pytanie, przyciski) – decyzja 11.12, odp. 3
    "whole_year": ("„Cały rok” – o który okres chodzi?",
                   (THIS_YEAR_CHOICE, ("w zeszłym roku", {"kind": "last_year"}), LAST_365_CHOICE)),
    "per_year": ("Czat nie przelicza wyniku na cały rok – podaje to, co jest w danych. Za jaki okres policzyć?",
                 (THIS_YEAR_CHOICE, LAST_365_CHOICE)),
}
SHORT_PERIOD_CHOICES = (("ostatnie 7 dni", {"kind": "last_n_days", "n": 7}), ("ten miesiąc", {"kind": "this_month"}),
                        ("zeszły miesiąc", {"kind": "last_month"}))
NOT_UNDERSTOOD = "Nie udało się dopasować pytania do żadnego narzędzia. Spróbuj zapytać inaczej."
# E6 poprawki 1 (review nocy 21.12, pkt 2b): model dwa razy dał wywołanie, które nie przechodzi walidacji (albo nieczytelny
# JSON) – dopytanie z przykładami zamiast komunikatu o błędzie; powód odrzucenia zostaje w chat_log.error
REPHRASE = ("Nie umiem odpowiedzieć na to pytanie w tej postaci. Wybierz jedno z pytań poniżej albo zapytaj inaczej – "
            "o zużycie, koszty, stany maszyn, zdarzenia, pompę albo jakość danych.")
# słowa prognozy i czasu przyszłego (po normalize): pytanie o prognozę zostaje przy energy_forecast (pkt 2c)
FORECAST_WORDS = re.compile(r"\b(?:prognoz\w*|szacow\w*|szacun\w*|przewid\w*|spodziew\w*|oczekiw\w*|planow\w*|"
                            r"bedzie|beda|bedziemy|wyniesie|wyniosa|wyjdzie|wyjda|zuzyje|zuzyjemy|zuzyjecie|zuzyja|"
                            r"zaplacimy|zaplaci|zaplaca|przekroczy\w*|moze|moga|mozna sie|kosztowac|do konca)\b")
EXPLICIT_YEAR = re.compile(r"\b20\d{2}\b")
# rok w wyrażeniu okresu: „od 2025 roku”, „w 2025”, „za rok 2025”, „2025 r.” – nie „limit 2024 kWh”, „2025 pomiarów”
YEAR_IN_TEXT = re.compile(r"(?:\b(?:od|w|we|za|z|dla|do|po|przed|rok|roku)(?: roku)? (20\d{2})(?= (?:rok\w*|r)\b| (?:i|a|oraz|"
                          r"lub|albo|czy|do|w|we|vs|niz|jak\w*|ile)\b|$))|(?:\b(20\d{2}) (?:rok\w*|r)\b)")
SQL_NOT_READY = ("Na to pytanie nie ma gotowego narzędzia, a ścieżka zapytań SQL nie jest jeszcze włączona. "
                 "Spróbuj zapytać o zużycie, koszty, stany, zdarzenia albo pompę.")


@dataclass(frozen=True)
class Choice:
    """Przycisk dopytania. call – wywołanie dokończone przez kod (Router.choose, bez modelu); question – nowe pytanie
    (dopytanie od modelu: pytanie użytkownika z dopowiedzeniem, wysyłane zwykłym ask)."""
    label: str
    call: dict | None = None
    question: str | None = None


@dataclass
class Outcome:
    status: str                                       # chat_log.status: ok | clarify | refused | error | timeout
    question: str
    answer: render.Answer
    call: dict | None = None                          # wywołanie po validate (ok i dopytanie przez kod)
    result: object | None = None                      # ToolResult
    choices: tuple[Choice, ...] = ()
    log: list[ChatLogEntry] = field(default_factory=list)
    period_from_code: dict | None = None              # {"model_period": …} – okres rozstrzygnął kod (D1, k4b)


class Thread:
    """Wątek rozmowy (D4): ostatnie wymiany pytanie + wywołanie (skrócone), bez wyników."""

    def __init__(self, max_exchanges: int, idle_timeout_min: int):
        self.max_exchanges = int(max_exchanges)
        self.idle_timeout = timedelta(minutes=int(idle_timeout_min))
        self.exchanges: list[Exchange] = []
        self.last_at: datetime | None = None

    def reset(self) -> None:
        self.exchanges.clear()
        self.last_at = None

    def history(self, now: datetime) -> tuple[Exchange, ...]:
        if self.last_at is not None and now - self.last_at > self.idle_timeout:
            self.reset()                              # 30 min bezczynności = nowa rozmowa
        return tuple(self.exchanges[-self.max_exchanges:])

    def add(self, question: str, call: dict, now: datetime) -> None:
        self.exchanges.append(Exchange(question, compact_call(call)))
        del self.exchanges[:-self.max_exchanges]
        self.last_at = now

    def last_call(self, now: datetime) -> dict | None:
        h = self.history(now)
        return h[-1].call if h else None


def model_text(reply_or_provider) -> str:
    provider = getattr(reply_or_provider, "provider", None) or getattr(reply_or_provider, "name", "")
    model = getattr(reply_or_provider, "model", None)
    if provider == "fake":
        return "atrapa modelu (test)"
    if provider == "ollama":
        return f"model lokalny {model}"
    if provider == "template":
        return "bez modelu (szablon)"
    return f"model w chmurze: {provider} ({model})"


class Router:
    def __init__(self, cfg, local: LLMProvider, runner: Runner, *, cloud_factory: select.CloudFactory | None = None,
                 app_version: str = "dev", clock: Callable[[], float] = time.monotonic,
                 sql: sqlpath.SqlConfig | None = None):
        self.cfg = cfg
        self.local = local
        self.runner = runner
        self.cloud_factory = cloud_factory or _no_cloud
        self.app_version = app_version
        self.clock = clock
        self.sql = sql                                # None – ścieżka SQL wyłączona (SQL_NOT_READY)
        self.refs = cfg.device_refs()

    def new_thread(self) -> Thread:
        return Thread(self.cfg.thread.get("max_exchanges") or 6, self.cfg.thread["idle_timeout_min"])

    # --- pytanie --------------------------------------------------------------------------------------------------------------

    def ask(self, question: str, thread: Thread, now: datetime, *, session_id: str, use_cloud: bool = False,
            cloud_choice: str = AUTO, progress: Callable[[str], None] | None = None) -> Outcome:
        """progress – opcjonalny komunikat dla strony w trakcie (ścieżka SQL: render.SQL_WAIT przed pisaniem zapytania)."""
        t0 = self.clock()
        q = question.strip() if isinstance(question, str) else ""
        entry = ChatLogEntry(session_id, q, self.local.name, "error", self.app_version)
        if not q:
            return self._finish(Outcome("error", q, render.message("Wpisz pytanie.")), entry, t0, error="puste pytanie")
        if intents.is_command(q):                     # czat tylko czyta (zasada 1) – polecenie nie trafia do modelu
            call = catalog.validate({"tool": "out_of_scope", "args": {"reason": "command"}}, self.refs)
            answer = render.refusal("command", list(self.cfg.suggestions))
            return self._finish(Outcome("refused", q, answer, call=call),
                                replace(entry, provider="template", tool_or_sql="out_of_scope",
                                        tool_args={"reason": "command", "source": "code"}), t0)
        link = self.link_answer(q)
        if link is not None:
            answer = render.link_answer(link)
            out = Outcome("ok", q, answer)
            return self._finish(out, replace(entry, provider="template", path="tool", tool_or_sql=f"link_answer:{link['id']}",
                                             confidence="high"), t0)
        history = thread.history(now)
        try:
            provider = select.provider_for(self.cfg.cloud, use_cloud, self.local, self.cloud_factory, cloud_choice)
        except ProviderError as exc:
            return self._finish(Outcome("error", q, render.message(str(exc))), entry, t0, error=str(exc))
        entry = replace(entry, provider=provider.name, model=getattr(provider, "model", None))
        try:
            reply, call, error = self._choose(provider, q, history, now)
        except InvalidModelOutput as exc:             # dwa razy nieczytelny JSON – dopytanie, nie błąd (pkt 2b)
            out = self._rephrase(q)
            out.log = attempt_entries(entry, exc.earlier_attempts)
            return self._finish(out, entry.with_provider_error(exc, provider.name, exc.model or entry.model), t0)
        except ProviderError as exc:
            out = Outcome("error", q, render.message(str(exc)))
            out.log = attempt_entries(entry, exc.earlier_attempts)
            return self._finish(out, entry.with_provider_error(exc, provider.name, exc.model or entry.model), t0)
        entry = entry.with_reply(reply)
        earlier = attempt_entries(entry, reply.earlier_attempts)
        if call is None:                              # dwa razy wywołanie spoza katalogu – dopytanie, nie błąd (pkt 2b)
            out = self._rephrase(q)
            out.log = earlier
            return self._finish(out, entry, t0, error=f"wywołanie odrzucone: {error}")
        out = self._dispatch(provider, q, call, thread, history, now, entry, reply, t0, progress)
        out.log = _same_turn(earlier, out.log) + out.log
        return out

    def choose(self, choice: Choice, question: str, thread: Thread, now: datetime, *, session_id: str) -> Outcome:
        """Przycisk dopytania z wywołaniem dokończonym przez kod (D4): bez ponownego pytania modelu."""
        if choice.call is None:
            raise ValueError("ten przycisk wysyła nowe pytanie (Router.ask), nie dokończone wywołanie")
        t0 = self.clock()
        q = question.strip()
        entry = ChatLogEntry(session_id, q, "template", "error", self.app_version)
        try:
            call = catalog.validate(choice.call, self.refs)
        except CallError as exc:
            return self._finish(Outcome("error", q, render.message(NOT_UNDERSTOOD)), entry, t0, error=str(exc))
        reply = LLMReply(choice.call, "template", None)
        return self._complete(q, call, thread, thread.history(now), now, entry, reply, t0, chosen=True)

    def _rephrase(self, q: str) -> Outcome:
        """Dopytanie po dwóch odrzuconych odpowiedziach modelu: przyciski z przykładowymi pytaniami (zwykłe `ask`)."""
        examples = list(self.cfg.suggestions[:3])
        return Outcome("clarify", q, render.message(REPHRASE), choices=tuple(Choice(e, question=e) for e in examples))

    # --- wybór narzędzia ------------------------------------------------------------------------------------------------------

    def _choose(self, provider: LLMProvider, q: str, history, now: datetime):
        """Wywołanie modelu i walidacja. Zwraca (reply, call | None, błąd). Model lokalny – najwyżej 2 próby."""
        attempts = 1 if provider.is_cloud else 2
        note: str | None = None
        reply: LLMReply | None = None
        prompt_tokens = output_tokens = None
        for _ in range(attempts):
            text = q if note is None else f"{q}\n{RETRY_NOTE.format(error=note)}"
            try:
                reply = provider.choose_tool(text, history, now)
            except InvalidModelOutput as exc:
                if provider.is_cloud or reply is not None or note is not None:
                    raise
                note = str(exc)
                continue
            prompt_tokens = _add(prompt_tokens, reply.prompt_tokens)
            output_tokens = _add(output_tokens, reply.output_tokens)
            reply = replace(reply, prompt_tokens=prompt_tokens, output_tokens=output_tokens)
            if self._routed_to_sql(q, reply.value) is not None:
                # review k4 pkt 4: ranking jednego urządzenia to pytanie spoza narzędzi – ścieżka SQL, bez cichej zamiany;
                # E6 po powrocie: tak samo ranking dni / godzin jednego urządzenia (Q18), cokolwiek wybrał model
                return reply, catalog.validate({"tool": "sql", "args": {}}), None
            try:
                return reply, catalog.validate(reply.value, self.refs), None
            except CallError as exc:
                note = str(exc)
        if reply is None:                             # dwa razy nieczytelny JSON
            raise InvalidModelOutput("Model dwa razy zwrócił odpowiedź, której nie da się odczytać. Spróbuj zapytać inaczej.",
                                     model=getattr(provider, "model", None))
        return reply, None, note

    def _dispatch(self, provider, q, call, thread, history, now, entry, reply, t0, progress=None) -> Outcome:
        tool = call["tool"]
        if tool == "out_of_scope":
            answer = render.refusal(call["args"]["reason"], list(self.cfg.suggestions))
            return self._finish(Outcome("refused", q, answer, call=call), replace(entry, tool_or_sql=tool,
                                tool_args=compact_call(call)["args"]), t0, reply=reply)
        if tool == "clarify":
            options = call["args"]["options"] or ()
            choices = tuple(Choice(str(o), question=f"{q} – {o}") for o in options)
            out = Outcome("clarify", q, render.message(call["args"]["question"]), call=call, choices=choices)
            return self._finish(out, replace(entry, tool_or_sql=tool), t0, reply=reply)
        if tool == "sql":
            if self.sql is None:
                return self._finish(Outcome("error", q, render.message(SQL_NOT_READY), call=call),
                                    replace(entry, path="sql"), t0, error="ścieżka SQL wyłączona", reply=reply)
            return self._sql(provider, q, call, thread, now, entry, reply, t0, progress)
        call, replaced = self._past_forecast(q, call, now, history)
        call, override = self._code_period(q, call, now)
        call = self._collective_device(q, self._named_device(q, call))
        logged = {**(override or {}), **(replaced or {})} or None
        out = self._complete(q, call, thread, history, now, entry, reply, t0, override=logged)
        out.period_from_code = override
        return out

    @staticmethod
    def _forecast_thread(history) -> bool:
        """Poprzednie pytanie w wątku było prognozą („Ile zużyjemy do końca miesiąca?” → „A w styczniu?”) – bez zamiany."""
        return bool(history) and history[-1].call.get("tool") == "energy_forecast"

    def _past_forecast(self, q: str, call: dict, now: datetime, history=()) -> tuple[dict, dict | None]:
        """Prognoza (T11) liczy tylko bieżący i następny miesiąc. Model wybrał `energy_forecast`, a pytanie nazywa jednoznaczny
        okres (period_words) w przeszłości – rok przed bieżącym, miesiąc z rokiem albo inny niż bieżący i następny, dzień,
        „wczoraj”, „ostatnie N dni” – i nie ma słów prognozy ani czasu przyszłego, a poprzednie pytanie w wątku nie było
        prognozą → podsumowanie zużycia (T1) za ten okres (E6 poprawki 1, review nocy 21.12 pkt 2c: N03). Okres w przyszłości
        (resolve odrzuca), bieżący rok i miesiąc, nazwa następnego miesiąca bez roku – bez zmiany. chat_log: replaced_from."""
        text = period_words.normalize(q)
        if call["tool"] != "energy_forecast" or FORECAST_WORDS.search(text) or self._forecast_thread(history):
            return call, None
        local = now.astimezone(self.cfg.timezone)
        code = period_words.find(q, local).decisive
        if code is None or code["kind"] in ("now", "this_month", "this_year"):
            return call, None
        if code["kind"] == "year" and code.get("date") == str(local.year):           # „w 2026 roku” = jak „w tym roku”
            return call, None
        if code["kind"] == "month" and not EXPLICIT_YEAR.search(text):
            # nazwa miesiąca bez roku: bieżący albo następny miesiąc kalendarzowy („w styczniu” w grudniu) – to może być
            # pytanie o prognozę; period_words wybrałby styczeń sprzed roku, więc kod nie zgaduje (review e6-poprawki-1, 1)
            month = int(code["date"][5:7])
            if month in (local.month, local.month % 12 + 1):
                return call, None
        try:
            periods.resolve(code, now, self.cfg.timezone)
            summary = catalog.validate({"tool": "energy_summary",
                                        "args": {"device": call["args"].get("device", "all"), "period": code}}, self.refs)
        except (PeriodError, CallError, ValueError):
            return call, None
        return summary, {"replaced_from": "energy_forecast"}

    def _ranking_one_device(self, value) -> str | None:
        """Ranking z jednym konkretnym urządzeniem (review k4 pkt 4) → id urządzenia, inaczej None."""
        if not isinstance(value, dict) or value.get("tool") != "ranking" or not isinstance(value.get("args"), dict):
            return None
        dev = value["args"].get("device")
        return dev if isinstance(dev, str) and dev != "all" and dev in self.refs else None

    def _time_ranking_device(self, q: str, value) -> str | None:
        """Ranking dni / godzin (intents.time_ranking), gdy model wybrał narzędzie (nie SQL, dopytanie ani odmowę):
        dokładnie jedno urządzenie nazwane w pytaniu → jego id; żadne nazwane, a pytanie mówi o całym zakładzie / wszystkich
        maszynach (alias „wszystkie” albo słowo zbiorcze – intents.is_collective) → "all" (E6 poprawki 1, review nocy 21.12
        pkt 2a: N24, N25). Inaczej None: kilka nazwanych urządzeń, „wszystkie” obok nazwanego, pytanie bez urządzenia i bez
        słowa zbiorczego (dopytanie jak dotąd). „Która maszyna…” (T2) i „kiedy / o której” (T5 / T8) nie są rankingiem dni
        (intents.time_ranking). Nie dotyczy sytuacji, gdy ścieżka SQL jest wyłączona."""
        if not isinstance(value, dict) or value.get("tool") not in catalog.TOOL_BY_NAME \
                or value.get("tool") in catalog.CONTROL_TOOLS:
            return None
        if self.sql is None:                          # bez ścieżki SQL zostaje wybór modelu (tabela dobowa zamiast odmowy)
            return None
        if intents.time_ranking(q) is None:
            return None
        named = [d for d in self.cfg.aliases.devices(q) if d in self.refs]
        if named:
            return None if self.cfg.aliases.mentions_all(q) or len(named) != 1 else named[0]
        if intents.which_device(q):                   # „Które maszyny miały najdroższy dzień?” – pytanie o urządzenia (T2)
            return None
        return "all" if self.cfg.aliases.mentions_all(q) or intents.is_collective(q) else None

    def _routed_to_sql(self, q: str, value) -> tuple[str, str] | None:
        """(powód, urządzenie), gdy kod kieruje wybór modelu na ścieżkę SQL; powód trafia do chat_log (tool_args.routed_from)."""
        dev = self._ranking_one_device(value)
        if dev is not None:
            return "ranking", dev
        dev = self._time_ranking_device(q, value)
        return ("time_ranking", dev) if dev is not None else None

    # --- ścieżka SQL (D5, k5) -------------------------------------------------------------------------------------------------

    def _sql(self, provider: LLMProvider, q, call, thread, now, entry, reply, t0, progress=None) -> Outcome:
        """Model pisze SELECT → walidator → wykonanie rolą app_chat_sql. Błąd → jedna poprawka (model lokalny dostaje swoje
        zapytanie i komunikat, chmura – sam komunikat) → druga porażka: „nie umiem odpowiedzieć”. Do modelu nigdy nie trafia
        tekst błędu bazy – tylko komunikat walidatora albo stały opis SQLSTATE (sqlpath.SqlFailed).
        chat_log (review k5 p. 2): każde wysłanie do chmury to osobny wiersz (własny cloud_payload, model, status) z
        tool_args {turn_id, attempt}; wiersz odpowiedzi ma ten sam turn_id i treść wysłaną przez router."""
        cfg = self.sql
        schema = sqlpath.sql_part(cfg.views.text)
        routed = self._routed_to_sql(q, reply.value)
        if progress is not None:
            progress(render.SQL_WAIT)
        prompt_tokens, output_tokens = entry.prompt_tokens, entry.output_tokens
        turn_id = uuid.uuid4().hex[:16]
        sends: list[ChatLogEntry] = []                # wysłania write_sql do chmury – wiersz na każde (zasada 5)
        earlier: list[ChatLogEntry] = []
        attempts: list[dict] = []                     # do chat_log.tool_args: zapytanie modelu i powód odrzucenia
        correction: str | None = None
        failure: sqlpath.SqlFailed | None = None
        last: LLMReply | None = None
        asked = q + (f"\n{hint}" if (hint := self._sql_period_hint(q, now)) else "")
        for n in (1, 2):
            model = getattr(provider, "model", None)
            try:
                r = provider.write_sql(asked, schema, now, correction=correction)
            except InvalidModelOutput as exc:
                earlier += _turn(attempt_entries(entry, exc.earlier_attempts), turn_id, n)
                error, text, failure = "odpowiedź modelu nie była obiektem JSON z polem sql", None, None
                if exc.cloud_payload:
                    sends.append(_send(entry, turn_id, n, provider.name, exc.model or model, exc.cloud_payload, None, error))
            except ProviderError as exc:
                earlier += _turn(attempt_entries(entry, exc.earlier_attempts), turn_id, n)
                if exc.cloud_payload:
                    sends.append(_send(entry, turn_id, n, provider.name, exc.model or model, exc.cloud_payload, None,
                                       str(exc)))
                out = Outcome("error", q, render.message(str(exc)), call=call)
                out.log = earlier + sends
                entry = self._sql_entry(entry, attempts, turn_id, prompt_tokens, output_tokens, routed)
                return self._finish(out, replace(entry, path="sql"), t0, error=str(exc), reply=reply)
            except Exception as exc:                  # noqa: BLE001 – zawsze odpowiedź i wpis chat_log (review k5 B2)
                out = Outcome("error", q, render.message(render.SQL_CANNOT), call=call)
                out.log = earlier + sends
                entry = self._sql_entry(entry, attempts, turn_id, prompt_tokens, output_tokens, routed)
                return self._finish(out, replace(entry, path="sql"), t0, error=f"{type(exc).__name__}: {exc}", reply=reply)
            else:
                last = r
                model = r.model
                earlier += _turn(attempt_entries(entry, r.earlier_attempts), turn_id, n)
                if r.cloud_payload is None:           # model lokalny: tokeny obu wywołań w wierszu odpowiedzi
                    prompt_tokens = _add(prompt_tokens, r.prompt_tokens)
                    output_tokens = _add(output_tokens, r.output_tokens)
                text = r.value if isinstance(r.value, str) else None
                try:
                    sql = sqlpath.validate(text, cfg.views.names)
                    result = sqlpath.execute(cfg.connect, sql, cfg.timeout_s)
                    answer = render.sql_answer(result.columns, result.rows, sql)
                    render.check_wording(answer.full_text())      # zasada 8 także w aliasach kolumn od modelu
                except sqlpath.SqlRejected as exc:
                    error, failure = f"walidator: {exc}", None
                except sqlpath.SqlFailed as exc:
                    error, failure = str(exc), exc
                except ValueError:                    # render.check_wording – tekstu frazy nie powtarzamy (zasada 8)
                    error, failure = "odpowiedź odrzucona: zakazane sformułowanie w nazwach kolumn (zasada 8)", None
                except Exception as exc:              # noqa: BLE001 – błąd poza walidatorem i bazą: bez poprawki
                    error, failure = f"błąd wewnętrzny ({type(exc).__name__})", sqlpath.SqlFailed(None, repr(exc))
                else:
                    attempts.append(_attempt(text, None, model, provider))
                    if r.cloud_payload is not None:
                        sends.append(_send(entry, turn_id, n, r.provider, model, r.cloud_payload, text, None, r))
                    answer.model = model_text(r)
                    thread.add(q, {"tool": "sql", "args": {}}, now)
                    entry = self._sql_entry(entry, attempts, turn_id, prompt_tokens, output_tokens, routed)
                    entry = replace(entry, path="sql", tool_or_sql=sql, result_rows=len(result.rows), confidence="medium")
                    out = Outcome("ok", q, answer, call=call, result=result)
                    out.log = earlier + sends
                    return self._finish(out, entry, t0, reply=reply)
                logged = error if failure is None else f"{error}: {failure.detail}"
                if r.cloud_payload is not None:
                    sends.append(_send(entry, turn_id, n, r.provider, model, r.cloud_payload, text, logged, r))
            attempts.append(_attempt(text, error if failure is None else f"{error}: {failure.detail}", model, provider))
            if failure is not None and not failure.fixable:
                break                                 # połączenie / limit połączeń: poprawka zapytania nic nie zmieni
            prev = text if not provider.is_cloud else None
            correction = sqlpath.correction_text(prev, error)
        timeout = failure is not None and failure.sqlstate == "57014"
        examples = "Możesz zapytać na przykład: " + "; ".join(f"„{e}”" for e in self.cfg.suggestions[:3]) + "."
        try:
            answer = render.message(render.SQL_CANNOT, [f"Powód: {error}.", examples])
        except ValueError:                            # komunikat walidatora z nazwą od modelu z zakazaną frazą
            answer = render.message(render.SQL_CANNOT, [examples])
        out = Outcome("timeout" if timeout else "error", q, answer, call=call)
        out.log = earlier + sends
        entry = self._sql_entry(entry, attempts, turn_id, prompt_tokens, output_tokens, routed)
        entry = replace(entry, path="sql", tool_or_sql=attempts[-1]["sql"])
        return self._finish(out, entry, t0, error=attempts[-1]["error"], reply=last or reply)

    def _sql_period_hint(self, q: str, now: datetime) -> str | None:
        """Daty okresu nazwanego w pytaniu (słownik D2, jak podpowiedź routera – k4b). Pomiar k5: gemma3:4b pisała rok 2023
        mimo linii „Now:”. Linia idzie za pytaniem – stała część promptu i pamięć prefiksu bez zmian."""
        local = now.astimezone(self.cfg.timezone)
        found = period_words.find(q, local)
        code = found.decisive if found.hits else period_words.month_named(q, local)
        if code is None or code["kind"] == "now":
            return None
        try:
            rng = periods.resolve(code, now, self.cfg.timezone)
        except Exception:                             # noqa: BLE001 – okres nie do policzenia = bez podpowiedzi
            return None
        last = (rng.end - timedelta(microseconds=1)).date()
        return (f"Period named in the question (Polish time): local_day from {rng.start.date().isoformat()} to "
                f"{last.isoformat()} inclusive; minute_local >= '{rng.start:%Y-%m-%d %H:%M}' AND "
                f"minute_local < '{rng.end:%Y-%m-%d %H:%M}'.")

    @staticmethod
    def _sql_entry(entry: ChatLogEntry, attempts, turn_id: str, prompt_tokens, output_tokens, routed) -> ChatLogEntry:
        """Wiersz odpowiedzi ścieżki SQL: turn_id, próby (zapytanie modelu i powód odrzucenia), tokeny (model lokalny – obu
        wywołań; chmura – samego routera, wysłania SQL mają własne wiersze). cloud_payload = treść wysłana przez router."""
        args: dict = {"turn_id": turn_id, "attempts": attempts}
        if routed is not None:
            args = {"routed_from": routed[0], "device": routed[1], **args}
        return replace(entry, tool_args=args, prompt_tokens=prompt_tokens, output_tokens=output_tokens)

    def _code_period(self, q: str, call: dict, now: datetime) -> tuple[dict, dict | None]:
        """Okres z kodu (D1): jednoznaczny okres w pytaniu wygrywa z okresem modelu o innym zakresie (albo z jego brakiem).
        „Teraz” zostaje podpowiedzią; zdarzenia „otwarte teraz” nie mają okresu."""
        tool = catalog.TOOL_BY_NAME[call["tool"]]
        if tool.param("period") is None or (call["tool"] == "events" and call["args"].get("open_only")):
            return call, None
        code = period_words.find(q, now.astimezone(self.cfg.timezone)).decisive
        if code is None or code["kind"] == "now":
            return call, None
        mine = call["args"].get("period")
        if mine is not None and _same_range(mine, code, now, self.cfg.timezone):
            return call, None
        try:
            return catalog.validate(_with(call, period=code), self.refs), {"model_period": mine}
        except CallError:
            return call, None

    def _named_device(self, q: str, call: dict) -> dict:
        """Nazwane urządzenie ma pierwszeństwo przed `all` (review k4b pkt 1): „W sumie ile zużył pasteryzator wczoraj?” →
        pasteryzator. Tylko jedno nazwane urządzenie i bez aliasu „wszystkie”; kilka nazwanych → dopytanie (_device_question)."""
        if call["args"].get("device") != "all" or self.cfg.aliases.mentions_all(q):
            return call
        named = [d for d in self.cfg.aliases.devices(q) if d in self._devices_for(call)]
        if len(named) != 1:
            return call
        try:
            return catalog.validate(_with(call, device=named[0]), self.refs)
        except CallError:
            return call

    def _collective_device(self, q: str, call: dict) -> dict:
        """Pytanie o wszystkie urządzenia, a model nie podał urządzenia albo zgadł jedno niewymienione (test Gemini 11.12:
        „Ile energii zużyły wczoraj wszystkie maszyny…” → dopytanie o urządzenie) → `all`. Tylko gdy pytanie nie wymienia żadnego
        urządzenia, a ma alias „wszystkie” albo słowo zbiorcze (te same reguły co przy `all` od modelu, review k4)."""
        dev = call["args"].get("device")
        tool = catalog.TOOL_BY_NAME[call["tool"]]
        if dev == "all" or tool.param("device") is None or self.cfg.aliases.devices(q):
            return call
        if not (self.cfg.aliases.mentions_all(q) or intents.is_collective(q)):
            return call
        try:
            return catalog.validate(_with(call, device="all"), self.refs)
        except CallError:
            return call

    # --- dopytanie przez kod i wykonanie --------------------------------------------------------------------------------------

    def _complete(self, q, call, thread, history, now, entry, reply, t0, chosen: bool = False,
                  override: dict | None = None) -> Outcome:
        # chosen: wywołanie z przycisku – urządzenie wybrał człowiek, więc bez kontroli „czy pytanie je wymienia”
        year = self._year_question(q, call, now)
        device = None if chosen else self._device_question(q, call, history)
        if device and year:                           # najpierw urządzenie; po wyborze – przyciski roku (okres usunięty)
            device = (device[0], tuple(replace(c, call=_without_period(c.call)) if c.call else c for c in device[1]))
        ask = device or (None if chosen else year) or self._missing_question(call, year)
        if ask is not None:
            text, choices = ask
            return self._finish(Outcome("clarify", q, render.message(text), call=call, choices=choices),
                                replace(entry, tool_or_sql=call["tool"], tool_args=_log_args(call, override)), t0, reply=reply)
        try:
            result = self.runner(call, now)
        except PeriodTooLong as exc:
            choices = tuple(Choice(label, call=_with(call, period=p)) for label, p in SHORT_PERIOD_CHOICES
                            if catalog.TOOL_BY_NAME[call["tool"]].param("period"))
            return self._finish(Outcome("clarify", q, render.message(f"Okres jest za długi: {exc}."), call=call,
                                        choices=choices), replace(entry, tool_or_sql=call["tool"]), t0, reply=reply)
        except PeriodError as exc:
            return self._finish(Outcome("error", q, render.message(f"Nie da się policzyć okresu: {exc}."), call=call),
                                replace(entry, tool_or_sql=call["tool"]), t0, error=str(exc), reply=reply)
        except Exception as exc:                      # noqa: BLE001 – ToolError, limit czasu bazy, inne błędy narzędzia
            timeout = type(exc).__name__ == "QueryCanceled"
            text = ("Zapytanie trwało zbyt długo (limit czasu) – spróbuj krótszego okresu." if timeout
                    else f"Nie udało się policzyć odpowiedzi: {exc}" if type(exc).__name__ == "ToolError"
                    else "Nie udało się policzyć odpowiedzi (błąd narzędzia).")
            return self._finish(Outcome("timeout" if timeout else "error", q, render.message(text), call=call),
                                replace(entry, path="tool", tool_or_sql=call["tool"]), t0,
                                error=f"{type(exc).__name__}: {exc}", reply=reply)
        answer = render.render(self.cfg, result, call, model=model_text(reply))
        truncated = self._truncated_note(q, result, now)
        if truncated:
            answer.notes.append(truncated)
        thread.add(q, call, now)
        period = result.period or {}
        frm, to = period.get("from"), period.get("to")
        entry = replace(entry, path="tool", tool_or_sql=call["tool"], tool_args=_log_args(call, override),
                        period_from=datetime.fromisoformat(frm) if frm else None,
                        period_to=datetime.fromisoformat(to) if to else None, result_rows=len(result.rows),
                        confidence="high")
        return self._finish(Outcome("ok", q, answer, call=call, result=result), entry, t0, reply=reply)

    def _truncated_note(self, q: str, result, now: datetime) -> str | None:
        """Pytanie wymienia rok (20xx, od bieżący − 10 do bieżącego), a okres wyniku – i okres porównania, jeśli jest –
        zaczyna się później (np. „od 2025 roku” → model podał „ten rok”) → uwaga „okres obcięty do …” (E6 poprawki 1,
        review nocy 21.12 pkt 2d). Okres wyniku się nie zmienia – kod nie zgaduje, o jaki zakres chodziło."""
        this_year = now.astimezone(self.cfg.timezone).year
        years = [int(a or b) for a, b in YEAR_IN_TEXT.findall(period_words.normalize(q))
                 if this_year - period_words.BARE_YEAR_BACK <= int(a or b) <= this_year]
        period = result.period or {}
        if not years or not period.get("from") or not period.get("to"):
            return None
        starts = [period["from"]] + [p["from"] for p in [((result.meta or {}).get("previous") or {}).get("period") or {}]
                                     if p.get("from")]
        year = min(years)
        if min(datetime.fromisoformat(s).year for s in starts) <= year:
            return None
        start = datetime.fromisoformat(period["from"]).astimezone(self.cfg.timezone)
        end = datetime.fromisoformat(period["to"]).astimezone(self.cfg.timezone)
        last = (end - timedelta(microseconds=1)) if (end.hour, end.minute, end.second) == (0, 0, 0) else end
        return render.TRUNCATED_NOTE.format(start=render.date_text(start.date()), end=render.date_text(last.date()), year=year)

    def _device_question(self, q: str, call: dict, history) -> tuple[str, tuple[Choice, ...]] | None:
        """Urządzenie wymagane (D4): brak, kilka pasujących albo inne niż wymienione w pytaniu → przyciski. Wątek: pytanie
        bez urządzenia („A przedwczoraj?”) może zostać przy urządzeniu poprzedniego wywołania."""
        tool = catalog.TOOL_BY_NAME[call["tool"]]
        p = tool.param("device")
        if p is None or not p.needed:
            return None
        dev = call["args"].get("device")
        named = self.cfg.aliases.devices(q)
        all_named = self.cfg.aliases.mentions_all(q)
        prev = history[-1].call["args"].get("device") if history else None
        candidates = self._devices_for(call)
        if dev is None:
            first = [d for d in named if d in candidates]
            return ("Którego urządzenia dotyczy pytanie?", self._device_choices(call, first + [d for d in candidates
                                                                                                    if d not in first]))
        if dev == "all":
            if named and not all_named:
                return ("Pytanie wymienia konkretne urządzenie – którego dotyczy?", self._device_choices(call, named + ["all"]))
            # „wszystkie” tylko przy słowie zbiorczym (review k4 pkt 2) albo w dalszym ciągu wątku o wszystkich
            if all_named or intents.is_collective(q) or (not named and prev == "all"):
                return None
            return ("Których urządzeń dotyczy pytanie?", self._device_choices(call, candidates))
        if dev in named and len([d for d in named if d in candidates]) > 1:
            return ("Pytanie pasuje do kilku urządzeń – którego dotyczy?",
                    self._device_choices(call, [d for d in named if d in candidates]))
        if dev in named or (not named and not all_named and dev == prev):
            return None
        options = [d for d in named if d in candidates] or candidates
        return ("Którego urządzenia dotyczy pytanie?", self._device_choices(call, options))

    def _devices_for(self, call: dict) -> list[str]:
        tool = call["tool"]
        devs = sorted(self.cfg.devices.values(), key=lambda d: (d.kind != "energy_meter", d.source != "real", d.name))
        if tool in ENERGY_TOOLS:
            ids = [d.id for d in devs if d.has_energy]
        elif tool == "pump_condition":
            ids = [d.id for d in devs if d.kind == "pump"]
        elif tool == "measurement_stats" and call["args"].get("metric"):
            ids = [d.id for d in devs if call["args"]["metric"] in d.metrics]
        else:
            ids = [d.id for d in devs]
        if tool != "pump_condition" and not (tool == "measurement_stats" and call["args"].get("group_by", "none") != "none"):
            ids.append("all")
        return ids

    def _device_choices(self, call: dict, ids: list[str]) -> tuple[Choice, ...]:
        out = []
        for d in dict.fromkeys(ids):
            label = "Wszystkie urządzenia" if d == "all" else self.cfg.devices[d].name
            out.append(Choice(label, call=_with(call, device=d)))
        return tuple(out)

    def _year_question(self, q: str, call: dict, now: datetime) -> tuple[str, tuple[Choice, ...]] | None:
        """„Cały rok” / „w skali roku” bez innego okresu w pytaniu: nie zgadujemy (i nie bierzemy okresu od modelu) – przyciski.
        Tylko narzędzia, które liczą rok (dane dobowe: T1 bez podziału na godziny, T6, T9, CSV dobowy); pozostałe mają limit
        92 dni i dopytają o krótszy okres jak dotąd (review 11.12)."""
        a = call["args"]
        yearly = (call["tool"] == "energy_summary" and a.get("group_by", "none") in ("none", "day", "state", "component")
                  or call["tool"] == "data_quality" or (call["tool"] == "events" and not a.get("open_only"))
                  or (call["tool"] == "csv_report" and a.get("report") == "energy_daily"))
        if not yearly:
            return None
        kind = period_words.year_question(q, now.astimezone(self.cfg.timezone))
        if kind is None:
            return None
        text, options = YEAR_QUESTIONS[kind]
        return text, tuple(Choice(label, call=_with(call, period=p)) for label, p in options)

    def _missing_question(self, call: dict, year=None) -> tuple[str, tuple[Choice, ...]] | None:
        gaps = catalog.missing(call)
        if "metric" in gaps:
            dev = self.cfg.devices.get(call["args"].get("device") or "")
            names = sorted(dev.metrics) if dev else list(catalog.METRICS)
            return ("O którą wielkość chodzi?", tuple(Choice(catalog.METRICS[m].label, call=_with(call, metric=m))
                                                     for m in names))
        if "period" in gaps and year:
            return year
        if "period" in gaps:
            return ("Za jaki okres?", tuple(Choice(label, call=_with(call, period=p)) for label, p in PERIOD_CHOICES))
        if gaps:
            return (f"Brakuje informacji: {', '.join(gaps)}.", ())
        return None

    # --- katalog odpowiedzi ----------------------------------------------------------------------------------------------------

    def link_answer(self, question: str) -> dict | None:
        tokens = normalize(question).replace("*", " ").split()
        for entry in self.cfg.link_answers:
            for pattern in entry["compiled"]:
                if any(pattern.match_at(tokens, i) for i in range(len(tokens))):
                    return entry
        return None

    # --- zakończenie ----------------------------------------------------------------------------------------------------------

    def _finish(self, out: Outcome, entry: ChatLogEntry, t0: float, *, error: str | None = None,
                reply: LLMReply | None = None) -> Outcome:
        latency = max(0.0, self.clock() - t0)
        out.answer.latency_s = latency
        if out.answer.model is None and reply is not None:
            out.answer.model = model_text(reply)
        entry = replace(entry, status=out.status if out.status != "ok" or entry.path else "error",
                        answer=out.answer.full_text(), latency_ms=int(round(latency * 1000)),
                        error=error if error is not None else entry.error)
        out.log = list(out.log) + [entry]
        return out


def _send(entry: ChatLogEntry, turn_id: str, n: int, provider: str, model: str | None, payload: dict, sql: str | None,
          error: str | None, reply: LLMReply | None = None) -> ChatLogEntry:
    """Wiersz chat_log jednego wysłania write_sql do chmury (review k5 p. 2: jeden wiersz = jedno wysłanie): treść, model,
    status próby (ok – zapytanie wykonane, error – odrzucone / błąd), zapytanie od modelu i tokeny tego wysłania."""
    return replace(entry, provider=provider, model=model, status="ok" if error is None else "error", error=error,
                   cloud_payload=payload, path="sql", tool_or_sql=sql, tool_args={"turn_id": turn_id, "attempt": n},
                   period_from=None, period_to=None, result_rows=None, answer=None, confidence=None, latency_ms=None,
                   prompt_tokens=reply.prompt_tokens if reply else None, output_tokens=reply.output_tokens if reply else None)


def _turn(rows: list[ChatLogEntry], turn_id: str, n: int) -> list[ChatLogEntry]:
    """Wcześniejsze próby trybu „Automatycznie” (429, 503, brak odpowiedzi) w kroku SQL – ten sam turn_id i numer próby."""
    return [replace(e, tool_args={"turn_id": turn_id, "attempt": n}) for e in rows]


def _same_turn(rows: list[ChatLogEntry], log: list[ChatLogEntry]) -> list[ChatLogEntry]:
    """Wiersze kroku routera (próby 429, 503, brak odpowiedzi) dostają turn_id ścieżki SQL, jeśli pytanie nią poszło."""
    tid = next((e.tool_args["turn_id"] for e in log if isinstance(e.tool_args, dict) and e.tool_args.get("turn_id")), None)
    if tid is None:
        return rows
    return [replace(e, tool_args={**(e.tool_args or {}), "turn_id": tid}) for e in rows]


def _attempt(sql: str | None, error: str | None, model: str | None, provider) -> dict:
    """Próba ścieżki SQL do chat_log.tool_args; przy chmurze także model (tryb „Automatycznie” może zmienić model)."""
    out: dict = {"sql": sql}
    if error is not None:
        out["error"] = error
    if provider.is_cloud:
        out["model"] = model
    return out


def _with(call: dict, **args) -> dict:
    """Wywołanie z podmienionymi argumentami – w postaci skróconej (przycisk dopytania, D4)."""
    c = compact_call(call)
    c["args"].update(args)
    return c


def _without_period(call: dict) -> dict:
    c = compact_call(call)
    c["args"].pop("period", None)
    return c


def _log_args(call: dict, override: dict | None) -> dict:
    """tool_args do chat_log; przy okresie z kodu – źródło i okres, który podał model (D1)."""
    args = compact_call(call)["args"]
    if override is not None and "model_period" in override:
        args = {**args, "period_source": "code", "model_period": override["model_period"]}
    if override is not None and "replaced_from" in override:
        args = {**args, "replaced_from": override["replaced_from"]}
    return args


def _same_range(a: dict, b: dict, now: datetime, tz) -> bool:
    try:
        ra, rb = periods.resolve(a, now, tz), periods.resolve(b, now, tz)
    except Exception:                                 # noqa: BLE001 – okres modelu nie do policzenia = inny
        return False
    return (ra.start, ra.end) == (rb.start, rb.end)


def _add(a, b):
    if a is None:
        return b
    return a if b is None else a + b


def _no_cloud(choice: str) -> LLMProvider:
    raise ProviderError("Model w chmurze nie jest skonfigurowany w tej usłudze.")
