"""Usługa okna czatu (k6, D10): sesje, zadania z postępem i „Przerwij”, rozgrzewanie modelu, chat_log, CSV, linki do Grafany.

app.py tłumaczy tylko HTTP na wywołania tej klasy – logikę da się sprawdzić bez sieci i bez bazy (tests/chat/test_app.py).

* Sesja = karta przeglądarki (D10: historia tylko w bieżącej karcie; trwała – w chat_log). Każda sesja ma własny wątek rozmowy
  (router.Thread, D4) i blokadę: dwa pytania jednej karty nie liczą się naraz (drugie czeka na pierwsze).
* Zadanie (Job): pytanie liczy się w osobnym wątku, strona co sekundę pyta o stan – licznik sekund i etap („Wybieram
  narzędzie…”, „Liczę…”, render.SQL_WAIT ze ścieżki SQL). „Przerwij” kończy czekanie w oknie: odpowiedzi nie pokazujemy,
  wymiana nie zostaje w wątku, a wpis chat_log dostaje dopisek. Zapytanie do modelu albo bazy kończy się w tle (Ollama ma
  jedno miejsce – OLLAMA_NUM_PARALLEL=1 – więc i tak trzeba poczekać na jej odpowiedź; baza ma limit 5 s). „Przerwij” pytania
  czekającego w kolejce sesji: model i narzędzia nie są wołane, wpis chat_log ze statusem error „przerwane przed wykonaniem”.
* Rozgrzewanie (review k4b pkt 3, pomiar 7.12): przy starcie jedno pytanie z pełnym prefiksem do modelu lokalnego; do końca
  okno nie przyjmuje pytań i pokazuje render.WARMING_UP. Gdy model nie odpowiada przez WARM_DEADLINE_S – stan „niedostępny”,
  pytania wolno zadawać (odpowiedzi bez modelu: polecenia, katalog odpowiedzi; reszta – komunikat błędu modelu), rozgrzewanie
  ponawiane w tle.
* chat_log: każdy wpis z Outcome.log zapisuje `log_writer` (rola app_chat_log). Każde pytanie ma wiersz – także przerwane
  w kolejce i zakończone wyjątkiem (wpis minimalny: status error, powód). Błąd zapisu nie psuje odpowiedzi – trafia do logu
  usługi.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable

from . import csvtable, links, render
from .chatlog import ChatLogEntry
from .csvstore import CsvStore
from .llm.cloud_choice import AUTO, choices as cloud_choices, panel_rows
from .router import Choice, Outcome, Router, Thread, model_text

log = logging.getLogger(__name__)

SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_QUESTION = 500
MAX_RUNNING_JOBS = 4                 # pytania liczone naraz (wszystkie sesje); więcej → „spróbuj za chwilę”
JOB_KEEP_S = 600                     # zakończone zadanie trzymamy 10 min (strona odbiera wynik)
SESSION_IDLE_S = 3600                # sesja bez pytań przez godzinę znika z pamięci (wątek i tak kończy się po 30 min)
MAX_SESSIONS = 200                   # sesji w pamięci najwyżej tyle; nowa wypiera najdawniej używaną wolną (review k6 U6)
WARM_RETRY_S = 30.0
WARM_DEADLINE_S = 600.0              # 10 min bez odpowiedzi modelu → „niedostępny” (zimny start 87–204 s – pomiar i Z6)
DATA_AGE_CACHE_S = 30.0

STAGE_CHOOSE = "Wybieram narzędzie…"
STAGE_COMPUTE = "Liczę…"
STAGE_QUEUE = "Czekam na zakończenie poprzedniego pytania…"
CANCELLED_NOTE = "przerwane w oknie – odpowiedź niepokazana"
CANCELLED_BEFORE = "przerwane przed wykonaniem"            # „Przerwij” w kolejce: bez modelu i narzędzi, wpis chat_log
INTERNAL_ERROR = "Błąd wewnętrzny usługi czatu – spróbuj ponownie."
MODEL_STATE_TEXT = {"warming": render.WARMING_UP, "ready": "gotowy", "unavailable": "niedostępny – sprawdź usługę Ollama"}


class ServiceError(Exception):
    """Błąd żądania do pokazania w oknie (status HTTP + komunikat po polsku)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Session:
    id: str
    thread: Thread
    lock: threading.Lock = field(default_factory=threading.Lock)
    choices: dict[str, tuple[str, Choice]] = field(default_factory=dict)   # id przycisku → (pytanie, Choice)
    last_seen: float = 0.0
    busy: bool = False                # pytanie tej sesji właśnie się liczy (pod ChatService._lock)
    reset_pending: bool = False       # „Nowa rozmowa” w trakcie pytania – wątek wyczyszczony po jego końcu (review k6 U2)


@dataclass
class Job:
    id: str
    session: str
    started: float
    stage: str
    question: str = ""
    done: threading.Event = field(default_factory=threading.Event)
    card: dict | None = None
    cancelled: bool = False           # „Przerwij” – ustawiane i czytane pod ChatService._lock (review k6 U3)
    committed: bool = False           # odpowiedź przyjęta do wątku – od tej chwili „Przerwij” nic nie zmienia
    finished: float | None = None


class WarmUp:
    """Stan modelu lokalnego: warming → ready (albo unavailable po WARM_DEADLINE_S; ponawianie w tle)."""

    def __init__(self, fn: Callable[[], None] | None, *, clock: Callable[[], float] = time.monotonic,
                 retry_s: float = WARM_RETRY_S, deadline_s: float = WARM_DEADLINE_S):
        self._fn, self._clock, self._retry, self._deadline = fn, clock, retry_s, deadline_s
        self.state = "ready" if fn is None else "warming"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._fn is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="chat-warm-up", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        t0 = self._clock()
        while not self._stop.is_set():
            try:
                self._fn()
            except Exception as exc:                  # noqa: BLE001 – model jeszcze się ładuje albo Ollama nie działa
                log.warning("rozgrzewanie modelu nieudane: %s", exc)
                if self.state == "warming" and self._clock() - t0 > self._deadline:
                    self.state = "unavailable"
                self._stop.wait(self._retry if self.state == "warming" else self._retry * 2)
                continue
            self.state = "ready"
            log.info("model gotowy (rozgrzewanie zakończone po %.0f s)", self._clock() - t0)
            return


class CloudSide:
    """Chmura w oknie (D9, decyzja 7.12): wybór „Automatycznie” / model, panel „Limity chmury dziś”, podgląd treści przed
    wysłaniem. Istnieje tylko przy cloud.enabled: true – przy wyłączonej chmurze okno nie ma przełącznika."""

    def __init__(self, cfg, book, make: Callable[[str, Callable[[], None] | None], Any]):
        from .llm.cloud_choice import CloudChoice

        self.cfg, self.book, self._make, self._choice_cls = cfg, book, make, CloudChoice

    def factory(self, choice: str):
        return self._choice_cls(self.cfg.cloud, self.book, self._make, choice, self.cfg.timezone)

    def choices(self) -> list[dict]:
        return [{"id": cid, "label": label} for cid, label in cloud_choices(self.cfg.cloud)]

    def panel(self) -> dict:
        return panel_rows(self.book, self.cfg.timezone)

    def preview(self, question: str, history, now: datetime, choice: str) -> dict:
        """Dokładna treść, którą wyśle pierwsze wywołanie (wybór narzędzia) – bez sieci. Model: wybrany albo pierwszy dostępny."""
        model = choice if choice != AUTO else self.book.first_available()
        if model is None:
            raise ServiceError(409, "Żaden model w chmurze nie jest teraz dostępny (limity darmowe).")
        try:
            self.book.limit(model)
        except ValueError:
            raise ServiceError(400, "Nieznany model w chmurze.") from None
        provider = self._make(model, None)
        return {"model": model, "payload": provider.preview_choose_tool(question, history, now)}


class ChatService:
    def __init__(self, cfg, router: Router, *, grafana_url: str, csv_store: CsvStore,
                 log_writer: Callable[[ChatLogEntry], None] | None = None, cloud: CloudSide | None = None,
                 data_age: Callable[[datetime], datetime | None] | None = None, warm_up: Callable[[], None] | None = None,
                 now: Callable[[], datetime] | None = None, clock: Callable[[], float] = time.monotonic,
                 run_inline: bool = False, max_running: int = MAX_RUNNING_JOBS):
        self.cfg = cfg
        self.router = router
        self.grafana_url = grafana_url
        self.csv = csv_store
        self.cloud = cloud
        self._log_writer = log_writer
        self._data_age = data_age
        self._now = now or (lambda: datetime.now(cfg.timezone))
        self._clock = clock
        self._inline = run_inline                     # testy: zadanie liczone od razu w wątku żądania
        self.warm = WarmUp(warm_up)
        self._sessions: dict[str, Session] = {}
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._running = threading.BoundedSemaphore(max_running)
        self._local = threading.local()
        self._age_cache: tuple[float, datetime | None] | None = None
        inner = router.runner

        def runner(call, now):                        # etap „Liczę…” w oknie, gdy narzędzie rusza
            self._set_stage(STAGE_COMPUTE)
            return inner(call, now)

        router.runner = runner

    # --- start / stop ---------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        self.warm.start()
        try:
            self.csv.cleanup()
        except OSError as exc:
            log.warning("CSV: sprzątanie nieudane: %s", exc)

    def stop(self) -> None:
        self.warm.stop()

    # --- stan okna ------------------------------------------------------------------------------------------------------------

    def status(self) -> dict:
        state = self.warm.state
        cloud = None
        if self.cloud is not None:
            cloud = {"enabled": True, "choices": self.cloud.choices(), "panel": self.cloud.panel()}
        return {"plant": self.cfg.web["plant_name"],
                "model": {"state": state, "text": MODEL_STATE_TEXT[state], "name": model_text(self.router.local)},
                "cloud": cloud or {"enabled": False},
                "data_age": self.data_age_text(),
                "suggestions": list(self.cfg.suggestions),
                "csv_valid_days": self.csv.valid_days,
                "warming_text": render.WARMING_UP,
                "max_question": MAX_QUESTION}

    def data_age_text(self) -> dict:
        """Wiek najnowszego odczytu w bazie (nagłówek okna, D10). Pamięć podręczna 30 s – nie pytamy bazy przy każdym odświeżeniu."""
        if self._data_age is None:
            return {"seconds": None, "text": "wiek danych nieznany"}
        t = self._clock()
        if self._age_cache is None or t - self._age_cache[0] > DATA_AGE_CACHE_S:
            try:
                newest = self._data_age(self._now())
            except Exception as exc:                  # noqa: BLE001 – baza niedostępna: okno działa dalej
                log.warning("wiek danych: %s", exc)
                return {"seconds": None, "text": "wiek danych nieznany (baza niedostępna)"}
            self._age_cache = (t, newest)
        newest = self._age_cache[1]
        if newest is None:
            return {"seconds": None, "text": "brak odczytów od ponad 1 h"}
        sec = max(0, int((self._now() - newest).total_seconds()))
        if sec < 120:
            text = f"dane sprzed {sec} s"
        elif sec < 7200:
            text = f"dane sprzed {sec // 60} min"
        else:
            text = f"dane sprzed {sec // 3600} h"
        return {"seconds": sec, "text": text}

    # --- sesje ----------------------------------------------------------------------------------------------------------------

    def session(self, session_id: Any) -> Session:
        if not isinstance(session_id, str) or not SESSION_ID.match(session_id):
            raise ServiceError(400, "Niepoprawny identyfikator rozmowy – odśwież stronę.")
        now = self._clock()
        with self._lock:
            for sid in [s for s, v in self._sessions.items() if now - v.last_seen > SESSION_IDLE_S and not v.lock.locked()]:
                del self._sessions[sid]
            for jid in [j for j, v in self._jobs.items() if v.finished is not None and now - v.finished > JOB_KEEP_S]:
                del self._jobs[jid]
            s = self._sessions.get(session_id)
            if s is None:
                if len(self._sessions) >= MAX_SESSIONS:
                    free = [v for v in self._sessions.values() if not v.busy and not v.lock.locked()]
                    if not free:
                        raise ServiceError(503, "Za dużo otwartych rozmów – spróbuj za chwilę.")
                    del self._sessions[min(free, key=lambda v: v.last_seen).id]
                s = self._sessions[session_id] = Session(session_id, self.router.new_thread())
            s.last_seen = now
            return s

    def new_conversation(self, session_id: str) -> None:
        """„Nowa rozmowa” (D4): koniec wątku – następne pytanie bez historii. Nie czeka na liczone pytanie (review k6 U2):
        wtedy wątek czyści koniec tego pytania (_finish), a następne pytanie z kolejki zaczyna już bez historii."""
        s = self.session(session_id)
        with self._lock:
            if s.busy:
                s.reset_pending = True
                return
            s.thread.reset()
            s.choices.clear()

    # --- pytania --------------------------------------------------------------------------------------------------------------

    def ask(self, session_id: str, question: Any, *, use_cloud: bool = False, cloud_choice: str = AUTO) -> Job:
        if self.warm.state == "warming":
            raise ServiceError(503, render.WARMING_UP)
        if not isinstance(question, str) or not question.strip():
            raise ServiceError(400, "Wpisz pytanie.")
        if len(question) > MAX_QUESTION:
            raise ServiceError(400, f"Pytanie jest za długie (najwyżej {MAX_QUESTION} znaków).")
        if use_cloud is not True and use_cloud is not False:
            raise ServiceError(400, "use_cloud: true albo false")
        if use_cloud and self.cloud is None:
            raise ServiceError(409, "Model w chmurze jest wyłączony – pytanie można zadać tylko lokalnie.")
        if not isinstance(cloud_choice, str) or not cloud_choice:
            raise ServiceError(400, "Niepoprawny wybór modelu w chmurze.")
        s = self.session(session_id)
        q = question.strip()

        def work(job: Job) -> Outcome:
            return self.router.ask(q, s.thread, self._now(), session_id=s.id, use_cloud=use_cloud, cloud_choice=cloud_choice,
                                   progress=self._set_stage)

        return self._submit(s, STAGE_CHOOSE, work, q)

    def choose(self, session_id: str, choice_id: Any) -> Job:
        """Przycisk dopytania (D4): wywołanie dokończone przez kod (bez modelu) albo nowe pytanie od dopytania modelu."""
        s = self.session(session_id)
        if not isinstance(choice_id, str) or choice_id not in s.choices:
            raise ServiceError(410, "Ten przycisk jest już nieaktualny – zadaj pytanie jeszcze raz.")
        question, choice = s.choices[choice_id]
        if choice.call is None:
            return self.ask(session_id, choice.question or question)
        if self.warm.state == "warming":
            raise ServiceError(503, render.WARMING_UP)

        def work(job: Job) -> Outcome:
            return self.router.choose(choice, question, s.thread, self._now(), session_id=s.id)

        return self._submit(s, STAGE_COMPUTE, work, question)

    def preview_cloud(self, session_id: str, question: Any, cloud_choice: str = AUTO) -> dict:
        if self.cloud is None:
            raise ServiceError(409, "Model w chmurze jest wyłączony.")
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
            raise ServiceError(400, "Wpisz pytanie.")
        s = self.session(session_id)
        from .llm.base import ProviderError

        try:
            out = self.cloud.preview(question.strip(), s.thread.history(self._now()), self._now(), cloud_choice)
        except ProviderError as exc:
            raise ServiceError(409, str(exc)) from None
        out["note"] = ("Tak wygląda treść, która pójdzie do Google (Gemini) przy wyborze narzędzia: pytanie, opis narzędzi i "
                       "urządzeń, wcześniejsze pytania tej rozmowy – bez wyników z bazy (zasada 5). Jeśli pytanie trafi do "
                       "ścieżki SQL, pójdzie jeszcze opis widoków chat_* (też bez danych). Każde wysłanie trafia do chat_log.")
        return out

    def job(self, session_id: str, job_id: Any) -> dict:
        s = self.session(session_id)
        j = self._jobs.get(job_id) if isinstance(job_id, str) else None
        if j is None or j.session != s.id:
            raise ServiceError(404, "Nie ma takiego pytania (może minęło ponad 10 minut).")
        elapsed = round((j.finished or self._clock()) - j.started, 1)
        if j.cancelled:
            return {"state": "cancelled", "elapsed_s": elapsed}
        if not j.done.is_set():
            return {"state": "running", "stage": j.stage, "elapsed_s": elapsed}
        return {"state": "done", "elapsed_s": elapsed, "card": j.card}

    def cancel(self, session_id: str, job_id: Any) -> dict:
        s = self.session(session_id)
        j = self._jobs.get(job_id) if isinstance(job_id, str) else None
        if j is None or j.session != s.id:
            raise ServiceError(404, "Nie ma takiego pytania.")
        with self._lock:                              # razem z _run: przerwane albo przyjęte – nigdy oba (review k6 U3)
            if not j.committed and not j.done.is_set():
                j.cancelled = True
            return {"state": "cancelled" if j.cancelled else "done"}

    # --- wykonanie ------------------------------------------------------------------------------------------------------------

    def _submit(self, s: Session, stage: str, work: Callable[[Job], Outcome], question: str) -> Job:
        if not self._running.acquire(blocking=False):
            raise ServiceError(503, "Za dużo pytań naraz – spróbuj za chwilę.")
        job = Job(secrets.token_urlsafe(12), s.id, self._clock(), stage if not s.lock.locked() else STAGE_QUEUE,
                  question=question)
        with self._lock:
            self._jobs[job.id] = job
        if self._inline:
            self._run(job, s, stage, work)
        else:
            threading.Thread(target=self._run, args=(job, s, stage, work), name=f"chat-job-{job.id}", daemon=True).start()
        return job

    def _run(self, job: Job, s: Session, stage: str, work: Callable[[Job], Outcome]) -> None:
        """Jedno pytanie pod blokadą sesji. „Przerwij” (job.cancelled) i przyjęcie odpowiedzi (job.committed) – pod self._lock:
        * przerwane w kolejce (przed blokadą sesji) → bez modelu i narzędzi, wpis chat_log „przerwane przed wykonaniem”;
        * przerwane w trakcie → wymiana nie zostaje w wątku (D4), wynik niepokazany, wpisy chat_log z dopiskiem;
        * wyjątek → karta „Błąd wewnętrzny”, minimalny wpis chat_log ze statusem error (review k6 U4)."""
        try:
            with s.lock:
                with self._lock:
                    if job.cancelled:                 # W2: przerwane, zanim przyszła kolej
                        before = True
                    else:
                        before = False
                        s.busy = True
                if before:
                    self._write_log([self._minimal_entry(job, CANCELLED_BEFORE)])
                    return
                try:
                    job.stage = stage
                    self._local.job = job
                    saved = (list(s.thread.exchanges), s.thread.last_at)
                    try:
                        out = work(job)
                    except Exception as exc:          # noqa: BLE001 – router zawsze zwraca Outcome; to zabezpieczenie
                        log.exception("pytanie zakończone wyjątkiem")
                        s.thread.exchanges[:] = saved[0]
                        s.thread.last_at = saved[1]
                        job.card = {"status": "error", "question": job.question, "text": INTERNAL_ERROR, "notes": [],
                                    "headers": [], "rows": [], "more_rows": 0, "choices": [], "links": [], "csv": None}
                        self._write_log([self._minimal_entry(job, f"błąd wewnętrzny usługi: {type(exc).__name__}")])
                        return
                    finally:
                        self._local.job = None
                    with self._lock:
                        aborted = job.cancelled
                        job.committed = not aborted
                    if aborted:                       # „Przerwij” w trakcie
                        s.thread.exchanges[:] = saved[0]
                        s.thread.last_at = saved[1]
                        self._write_log(out.log, cancelled=True)
                        return
                    job.card = self.card(out, s)
                    self._write_log(out.log)
                finally:
                    with self._lock:
                        s.busy = False
                        if s.reset_pending:           # U2: „Nowa rozmowa” kliknięta w trakcie pytania
                            s.reset_pending = False
                            s.thread.reset()
                            s.choices.clear()
        finally:
            job.finished = self._clock()
            job.done.set()
            self._running.release()

    def _minimal_entry(self, job: Job, error: str) -> ChatLogEntry:
        """Wpis chat_log bez odpowiedzi (każde pytanie ma wiersz): status error i powód. Dostawca „template” – model nie był
        pytany (przerwane w kolejce) albo jego wpisy przepadły z wyjątkiem (router zawsze zwraca Outcome – to zabezpieczenie)."""
        return ChatLogEntry(job.session, job.question, "template", "error", self.router.app_version, error=error)

    def _set_stage(self, text: str) -> None:
        job = getattr(self._local, "job", None)
        if job is not None and isinstance(text, str) and text:
            job.stage = text

    def _write_log(self, entries: list[ChatLogEntry], cancelled: bool = False) -> None:
        if self._log_writer is None:
            return
        for i, e in enumerate(entries):
            if cancelled and i == len(entries) - 1:
                e = replace(e, error=f"{e.error}; {CANCELLED_NOTE}" if e.error else CANCELLED_NOTE)
            try:
                self._log_writer(e)
            except Exception as exc:                  # noqa: BLE001 – odpowiedź pokazujemy mimo błędu dziennika
                log.error("chat_log: zapis nieudany (%s: %s)", type(exc).__name__, exc)

    # --- karta odpowiedzi -----------------------------------------------------------------------------------------------------

    def card(self, out: Outcome, s: Session) -> dict:
        """Karta odpowiedzi dla strony (D8, D10): tekst, tabela, zakres, narzędzie albo SQL, pewność, źródło, model i czas,
        przyciski dopytania, „Pobierz CSV”, „Otwórz w Grafanie”."""
        a = out.answer
        notes = list(a.notes)
        query = a.call
        is_sql = bool(out.call and out.call.get("tool") == "sql")
        if is_sql:
            sql_notes = [n for n in notes if n.startswith("Zapytanie: ")]
            if sql_notes:
                query = sql_notes[-1][len("Zapytanie: "):]
                notes = [n for n in notes if n not in sql_notes]
        s.choices.clear()
        choices = []
        for c in out.choices:
            cid = secrets.token_urlsafe(8)
            s.choices[cid] = (out.question, c)
            choices.append({"id": cid, "label": c.label})
        period = getattr(out.result, "period", None) if out.result is not None and not is_sql else None
        card = {"status": out.status, "question": out.question, "text": a.text, "notes": notes, "headers": list(a.headers),
                "rows": [list(r) for r in a.rows], "more_rows": a.more_rows, "period": a.period,
                "query": query, "query_kind": "sql" if is_sql else ("tool" if a.call else None),
                "confidence": a.confidence, "source": a.source, "model": a.model,
                "latency_s": None if a.latency_s is None else round(a.latency_s, 1), "choices": choices,
                "links": links.for_answer(self.grafana_url, out.call if out.status == "ok" else None, period, list(a.links),
                                          self.cfg.devices),
                "csv": None}
        try:
            card["csv"] = self._csv_for(out, is_sql)
        except Exception as exc:                      # noqa: BLE001 – brak pliku nie psuje odpowiedzi
            log.error("CSV: zapis nieudany (%s: %s)", type(exc).__name__, exc)
            card["notes"].append("Nie udało się przygotować pliku CSV.")
        return card

    def _csv_for(self, out: Outcome, is_sql: bool) -> dict | None:
        a = out.answer
        if out.status != "ok":
            return None
        if a.csv and a.csv.get("content"):           # T10 – plik z narzędzia
            f = self.csv.save(a.csv["content"], a.csv.get("filename") or "raport.csv")
            return {"url": f"api/csv/{f.token}", "filename": f.filename, "valid_days": self.csv.valid_days, "kind": "report"}
        if not a.headers or not a.rows:
            return None
        # W3: z surowych wierszy wyniku (liczby i daty jak w T10), nie z komórek szablonu z jednostkami
        table = csvtable.sql_table(out.result) if is_sql else csvtable.tool_table(out.result, out.call)
        if table is None:
            return None
        day = self._now().strftime("%Y-%m-%d")
        name = f"odpowiedz_{'sql' if is_sql else (out.call or {}).get('tool', 'tabela')}_{day}.csv"
        f = self.csv.save(csvtable.to_text(*table), name)
        return {"url": f"api/csv/{f.token}", "filename": f.filename, "valid_days": self.csv.valid_days, "kind": "table"}
