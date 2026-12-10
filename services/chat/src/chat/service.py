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
  ponawiane w tle. Drugi etap (lista „E6 k8 – po powrocie” (2), warm_up_sql): po „gotowy” – w tym samym wątku tła, już bez
  blokowania okna – jedno pytanie ścieżką SQL (prompt SQL = prefiks routera + reguły + opis widoków), żeby pierwsze prawdziwe
  pytanie SQL nie liczyło całego promptu od zera (k8: 255 s wobec 187 s w Z8). Czeka na opis widoków (start_sql_path), idzie
  przez LocalModelQueue (pytanie z okna w tym czasie czeka z etapem „Kończę poprzednie liczenie…”), wynik odrzuca – bez bazy
  i bez chat_log. Błąd tego etapu tylko w logu usługi: pierwsze pytanie SQL potrwa wtedy dłużej.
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
from contextlib import contextmanager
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
SQL_WARM_WAIT_S = 600.0              # najdłużej tyle czekamy na opis widoków chat_* (baza po restarcie) przed rozgrzaniem SQL
SQL_WARM_POLL_S = 5.0
SQL_WARM_QUESTION = "Które 3 dni miały najwyższy koszt energii?"   # treść bez znaczenia – liczy się wspólny początek promptu
DATA_AGE_CACHE_S = 30.0
PREVIEW_TTL_S = 300.0                # podgląd chmury ważny 5 min – potem „Wyślij” wymaga nowego podglądu (U5)
MAX_PREVIEWS = 5                     # podglądów na sesję w pamięci (najstarszy wypada)

STAGE_CHOOSE = "Wybieram narzędzie…"
STAGE_COMPUTE = "Liczę…"
STAGE_QUEUE = "Kończę poprzednie liczenie – pytanie czeka w kolejce…"   # review k5b/k6: model zajęty innym pytaniem
CANCELLED_NOTE = "przerwane w oknie – odpowiedź niepokazana"
CANCELLED_BEFORE = "przerwane przed wykonaniem"            # „Przerwij” w kolejce: bez modelu i narzędzi, wpis chat_log
INTERNAL_ERROR = "Błąd wewnętrzny usługi czatu – spróbuj ponownie."
PREVIEW_REQUIRED = ("Pytanie do chmury wysyłam tylko po podglądzie treści – otwórz podgląd jeszcze raz (mógł wygasnąć po "
                    "5 minutach albo rozmowa zmieniła się od podglądu). Nic nie wysłano.")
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
    previews: dict[str, "Preview"] = field(default_factory=dict)          # podglądy chmury (U5), pod ChatService._lock


@dataclass(frozen=True)
class Preview:
    """Podgląd treści do chmury (D9, review k6 U5): „Wyślij” przyjmuje tylko to pytanie, z tym „teraz” i tym wyborem modelu;
    hashes – skrót treści na każdy model, do którego pytanie może pójść. Jednorazowy, ważny PREVIEW_TTL_S."""
    question: str
    choice: str
    now: datetime
    hashes: dict
    created: float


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
    """Stan modelu lokalnego: warming → ready (albo unavailable po WARM_DEADLINE_S; ponawianie w tle). `then(stop)` – drugi
    etap po „ready” (rozgrzanie promptu SQL), w tym samym wątku; stan okna już „ready”. `sql_state`: none / waiting / done /
    failed / skipped – tylko do logu i testów."""

    def __init__(self, fn: Callable[[], None] | None, *, then: Callable[[threading.Event], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, retry_s: float = WARM_RETRY_S,
                 deadline_s: float = WARM_DEADLINE_S):
        self._fn, self._clock, self._retry, self._deadline = fn, clock, retry_s, deadline_s
        self._then = then if fn is not None else None
        self.state = "ready" if fn is None else "warming"
        self.sql_state = "none" if self._then is None else "waiting"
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
            self._run_then()
            return

    def _run_then(self) -> None:
        if self._then is None or self._stop.is_set():
            return
        t1 = self._clock()
        try:
            done = self._then(self._stop)
        except Exception as exc:                      # noqa: BLE001 – tylko log: pierwsze pytanie SQL potrwa dłużej
            self.sql_state = "failed"
            log.warning("rozgrzewanie promptu SQL nieudane (pierwsze pytanie SQL potrwa dłużej): %s", exc)
            return
        self.sql_state = "done" if done is not False else "skipped"
        if done is not False:
            log.info("prompt SQL rozgrzany po %.0f s", self._clock() - t1)


class LocalModelQueue:
    """Model lokalny liczy jedno pytanie naraz (OLLAMA_NUM_PARALLEL=1, review k5b). Pytanie innej karty i tak czeka w kolejce
    Ollamy – ta blokada pokazuje to w oknie (etap STAGE_QUEUE: „Kończę poprzednie liczenie…”) i pozwala „Przerwij”
    w czasie czekania w ogóle nie wołać modelu. Reszta atrybutów (name, model, is_cloud) – z modelu lokalnego."""

    def __init__(self, inner, service: "ChatService"):
        self._inner, self._service = inner, service
        self._lock = threading.Lock()

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def choose_tool(self, *args, **kwargs):
        return self._call("choose_tool", args, kwargs)

    def write_sql(self, *args, **kwargs):
        return self._call("write_sql", args, kwargs)

    def _call(self, method: str, args, kwargs):
        if not self._lock.acquire(blocking=False):
            before = self._service._stage()
            self._service._set_stage(STAGE_QUEUE)
            self._lock.acquire()
            self._service._set_stage(before)
        try:
            if self._service._job_cancelled():
                from .llm.base import ProviderError

                raise ProviderError(CANCELLED_BEFORE)
            return getattr(self._inner, method)(*args, **kwargs)
        finally:
            self._lock.release()


class CloudSide:
    """Chmura w oknie (D9, decyzja 7.12): wybór „Automatycznie” / model, panel „Limity chmury dziś”, podgląd treści przed
    wysłaniem. Istnieje tylko przy cloud.enabled: true – przy wyłączonej chmurze okno nie ma przełącznika."""

    def __init__(self, cfg, book, make: Callable[..., Any]):
        """make(id modelu, before_send, check_payload) → GeminiProvider jednego modelu."""
        from .llm.cloud_choice import CloudChoice

        self.cfg, self.book, self._make, self._choice_cls = cfg, book, make, CloudChoice
        self.should_stop: Callable[[], bool] | None = None   # ChatService._job_cancelled – „Przerwij” bieżącego pytania
        self._expect = threading.local()              # skróty z podglądu dla pytania liczonego w tym wątku (U5)

    @contextmanager
    def expecting(self, hashes: dict[str, str]):
        """Na czas jednego pytania: do chmury wolno wysłać tylko treść o skrócie z podglądu (model → skrót)."""
        self._expect.hashes = dict(hashes)
        try:
            yield
        finally:
            self._expect.hashes = None

    def factory(self, choice: str):
        """Dostawca dla routera. Każde wysłanie wyboru narzędzia sprawdza skrót treści z podglądem (review k6 U5): bez podglądu
        albo przy innej treści – PreviewMismatch, nic nie wychodzi i nic nie jest liczone w limicie."""
        from .llm.cloud import PreviewMismatch, payload_digest

        allowed = getattr(self._expect, "hashes", None)

        def make(model: str, before):
            def check(payload: dict) -> None:
                if not allowed or allowed.get(model) != payload_digest(payload):
                    raise PreviewMismatch()

            return self._make(model, before, check)

        return self._choice_cls(self.cfg.cloud, self.book, make, choice, self.cfg.timezone, should_stop=self.should_stop)

    def choices(self) -> list[dict]:
        return [{"id": cid, "label": label} for cid, label in cloud_choices(self.cfg.cloud)]

    def panel(self) -> dict:
        return panel_rows(self.book, self.cfg.timezone)

    def preview(self, question: str, history, now: datetime, choice: str) -> dict:
        """Dokładna treść, którą wyśle pierwsze wywołanie (wybór narzędzia) – bez sieci. Model: wybrany albo pierwszy dostępny.
        hashes – skrót treści dla każdego modelu, do którego to pytanie może pójść: wybrany model albo (tryb „Automatycznie”)
        każdy z cloud.models – treść różni się między modelami tylko poziomem myślenia (cloud.models[].thinking)."""
        model = choice if choice != AUTO else self.book.first_available()
        if model is None:
            raise ServiceError(409, "Żaden model w chmurze nie jest teraz dostępny (limity darmowe).")
        try:
            self.book.limit(model)
        except ValueError:
            raise ServiceError(400, "Nieznany model w chmurze.") from None
        from .llm.cloud import payload_digest

        targets = [model] if choice != AUTO else [m["id"] for m in self.cfg.cloud.get("models") or ()]
        payloads = {m: self._make(m, None, None).preview_choose_tool(question, history, now) for m in targets}
        return {"model": model, "payload": payloads[model],
                "hashes": {m: payload_digest(p) for m, p in payloads.items()}}


class ChatService:
    def __init__(self, cfg, router: Router, *, grafana_url: str, csv_store: CsvStore,
                 log_writer: Callable[[ChatLogEntry], None] | None = None, cloud: CloudSide | None = None,
                 data_age: Callable[[datetime], datetime | None] | None = None, warm_up: Callable[[], None] | None = None,
                 now: Callable[[], datetime] | None = None, clock: Callable[[], float] = time.monotonic,
                 run_inline: bool = False, max_running: int = MAX_RUNNING_JOBS, warm_up_sql: bool = False,
                 sql_warm_wait_s: float = SQL_WARM_WAIT_S, sql_warm_poll_s: float = SQL_WARM_POLL_S):
        self.cfg = cfg
        self.router = router
        self.grafana_url = grafana_url
        self.csv = csv_store
        self.cloud = cloud
        if cloud is not None:
            cloud.should_stop = self._job_cancelled    # „Przerwij” zatrzymuje przejście na następny model (review nocny W1)
        self._log_writer = log_writer
        self._data_age = data_age
        self._now = now or (lambda: datetime.now(cfg.timezone))
        self._clock = clock
        self._inline = run_inline                     # testy: zadanie liczone od razu w wątku żądania
        self._sql_warm_wait, self._sql_warm_poll = sql_warm_wait_s, sql_warm_poll_s
        self.warm = WarmUp(warm_up, then=self._warm_sql if warm_up_sql else None)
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
        router.local = LocalModelQueue(router.local, self)

    # --- start / stop ---------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        self.warm.start()
        try:
            self.csv.cleanup()
        except OSError as exc:
            log.warning("CSV: sprzątanie nieudane: %s", exc)

    def stop(self) -> None:
        self.warm.stop()

    def _warm_sql(self, stop: threading.Event) -> bool:
        """Drugi etap rozgrzewania: czeka na opis widoków (router.sql), potem jedno write_sql modelu lokalnego przez kolejkę
        modelu; odpowiedź odrzucona (bez walidatora, bazy i chat_log). False = pominięte (brak ścieżki SQL albo stop)."""
        from . import sqlpath

        t0 = self._clock()
        while self.router.sql is None:
            if self._clock() - t0 > self._sql_warm_wait:
                log.warning("rozgrzewanie promptu SQL pominięte: opis widoków chat_* niegotowy po %.0f s", self._sql_warm_wait)
                return False
            if stop.wait(self._sql_warm_poll):
                return False
        if stop.is_set():
            return False
        self.router.local.write_sql(SQL_WARM_QUESTION, sqlpath.sql_part(self.router.sql.views.text), self._now())
        return True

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

    def ask(self, session_id: str, question: Any, *, use_cloud: bool = False, cloud_choice: str = AUTO,
            preview_id: Any = None) -> Job:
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
        if not use_cloud:
            def work(job: Job) -> Outcome:
                return self.router.ask(q, s.thread, self._now(), session_id=s.id, progress=self._set_stage)

            return self._submit(s, STAGE_CHOOSE, work, q)

        p = self._checked_preview(s, q, preview_id)

        def cloud_work(job: Job) -> Outcome:
            # „teraz” i wybór modelu z podglądu – treść ma być ta sama; każde wysłanie sprawdza skrót jeszcze raz (historia
            # mogła się zmienić, gdy pytanie czekało w kolejce) – inaczej PreviewMismatch i nic nie wychodzi
            with self.cloud.expecting(p.hashes):
                return self.router.ask(q, s.thread, p.now, session_id=s.id, use_cloud=True, cloud_choice=p.choice,
                                       progress=self._set_stage)

        return self._submit(s, STAGE_CHOOSE, cloud_work, q)

    def _checked_preview(self, s: Session, q: str, preview_id: Any) -> Preview:
        """U5 (review k6): use_cloud tylko z identyfikatorem podglądu, dla tego samego pytania, w terminie i z treścią zgodną
        z podglądem (liczoną od nowa z bieżącej historii). Inaczej 409 – nic nie wychodzi. Podgląd jest jednorazowy."""
        with self._lock:
            p = s.previews.pop(preview_id, None) if isinstance(preview_id, str) else None
        if p is None or p.question != q or self._clock() - p.created > PREVIEW_TTL_S:
            raise ServiceError(409, PREVIEW_REQUIRED)
        try:
            again = self.cloud.preview(q, s.thread.history(p.now), p.now, p.choice)
        except ServiceError:
            raise ServiceError(409, PREVIEW_REQUIRED) from None
        if again["hashes"] != p.hashes:
            raise ServiceError(409, PREVIEW_REQUIRED)
        return p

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
        if not isinstance(cloud_choice, str) or not cloud_choice:
            raise ServiceError(400, "Niepoprawny wybór modelu w chmurze.")
        s = self.session(session_id)
        from .llm.base import ProviderError

        q, now = question.strip(), self._now()
        try:
            out = self.cloud.preview(q, s.thread.history(now), now, cloud_choice)
        except ProviderError as exc:
            raise ServiceError(409, str(exc)) from None
        pid = secrets.token_urlsafe(12)
        t = self._clock()
        with self._lock:                              # U5: „Wyślij” przyjmie tylko tę treść
            for old in [k for k, v in s.previews.items() if t - v.created > PREVIEW_TTL_S]:
                del s.previews[old]
            while len(s.previews) >= MAX_PREVIEWS:
                del s.previews[next(iter(s.previews))]
            s.previews[pid] = Preview(q, cloud_choice, now, out.pop("hashes"), t)
        out["preview_id"] = pid
        out["note"] = ("Tak wygląda treść, która pójdzie do Google (Gemini) przy wyborze narzędzia: pytanie, opis narzędzi i "
                       "urządzeń, wcześniejsze pytania tej rozmowy – bez wyników z bazy (zasada 5). Jeśli pytanie trafi do "
                       "ścieżki SQL, pójdzie jeszcze opis widoków chat_* (też bez danych). Każde wysłanie trafia do chat_log. "
                       "Wysłać można tylko tę treść, w ciągu 5 minut.")
        if cloud_choice == AUTO:
            out["note"] += (" Tryb „Automatycznie”: gdy model wyczerpie limit, ta sama treść pójdzie do następnego modelu "
                            "z listy – różni się tylko poziom myślenia (thinkingLevel).")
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

    def _stage(self) -> str:
        job = getattr(self._local, "job", None)
        return job.stage if job is not None else STAGE_CHOOSE

    def _job_cancelled(self) -> bool:
        job = getattr(self._local, "job", None)
        with self._lock:
            return job is not None and job.cancelled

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
                # bez komunikatu wyjątku: błąd CHECK bazy cytuje cały wiersz (pytanie, cloud_payload) – log kontenera bez treści
                log.error("chat_log: zapis nieudany (%s, SQLSTATE %s)", type(exc).__name__, getattr(exc, "sqlstate", None))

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
