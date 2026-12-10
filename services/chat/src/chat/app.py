"""Okno czatu (k6, D10): FastAPI + statyczny HTML/JS bez frameworka i bez CDN (działa bez internetu).

Uruchomienie (Dockerfile): python -m chat.app --host 0.0.0.0 --port 8080 --workers 1
  * JEDEN proces (decyzja Grzegorza 7.12, reviewer k7): licznik limitów chmury i sesje żyją w pamięci procesu. `main` odmawia
    startu przy --workers innym niż 1 (zanim ruszy uvicorn); start innym poleceniem z kilkoma workerami zatrzymuje sprawdzenie
    przy starcie aplikacji (argumenty procesu, WEB_CONCURRENCY) i blokada pliku chat.lock w wolumenie usługi (drugi proces
    na tym samym wolumenie nie wystartuje).
  * Logowanie: HTTP Basic, jedno konto z .env (CHAT_BASIC_USER, CHAT_BASIC_PASSWORD – zasada 6); bez nich usługa nie startuje.
    Bez logowania tylko /api/health (healthcheck kontenera; zwraca sam stan modelu). Odpowiedź 401 dla przeglądarki (GET,
    Accept: text/html) to krótka strona „Zaloguj się w osobnym oknie” z linkiem do web.chat_url – w ramce Grafany okno
    logowania się nie pokazuje, a surowy JSON nic nie mówił (lista „E6 k8 – po powrocie” (1)). Wywołania API dostają JSON.
  * Nagłówki (U4): Content-Security-Policy z `frame-ancestors <web.grafana_url>` – stronę wolno osadzić tylko w tej Grafanie;
    poza tym tylko własny host (`'self'`) – żadnych zewnętrznych skryptów, stylów ani połączeń.
  * Model: OllamaProvider (config llm) albo atrapa (CHAT_LLM=fake + CHAT_FAKE_SCRIPT – tylko aip-test, A3). Chmura – tylko przy
    cloud.enabled: true (przełącznik w oknie, podgląd treści przed wysłaniem, D9).
API: GET /api/status, POST /api/ask, POST /api/clarify, GET /api/jobs/{id}, POST /api/jobs/{id}/cancel, POST /api/new,
POST /api/cloud/preview, GET /api/csv/{token}, GET /api/health.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import html
import logging
import os
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Mapping

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .csvstore import CsvExpired
from .service import ChatService, ServiceError

log = logging.getLogger("chat.app")

STATIC = Path(__file__).resolve().parent / "static"
REALM = 'Basic realm="Czat AI", charset="UTF-8"'
PUBLIC_PATHS = frozenset({"/api/health"})
WORKERS_MESSAGE = ("Usługa chat działa w jednym procesie (licznik limitów chmury i rozmowy w pamięci procesu – decyzja "
                   "7.12): uruchom z --workers 1.")


# --- jeden proces ------------------------------------------------------------------------------------------------------------

def worker_count(argv: list[str], env: Mapping[str, str]) -> int:
    """Liczba workerów z argumentów procesu (--workers N / --workers=N) albo WEB_CONCURRENCY (domyślna wartość uvicorna)."""
    for i, arg in enumerate(argv):
        value = None
        if arg == "--workers" and i + 1 < len(argv):
            value = argv[i + 1]
        elif arg.startswith("--workers="):
            value = arg.split("=", 1)[1]
        if value is not None:
            try:
                return int(value)
            except ValueError:
                return -1
    try:
        return int(env.get("WEB_CONCURRENCY") or 1)
    except ValueError:
        return -1


def check_single_worker(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> None:
    if worker_count(sys.argv if argv is None else argv, os.environ if env is None else env) != 1:
        raise RuntimeError(WORKERS_MESSAGE)


class ProcessLock:
    """Blokada pliku (flock) w wolumenie usługi: drugi proces czatu na tym samym wolumenie nie wystartuje. Tylko Linux
    (obraz usługi); bez fcntl (Windows – testy na laptopie) blokada jest pomijana."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self._fh = None

    def acquire(self) -> None:
        try:
            import fcntl
        except ImportError:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            raise RuntimeError(f"Inny proces usługi chat już działa (blokada {self.path}). {WORKERS_MESSAGE}") from None
        self._fh = fh

    def release(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


# --- nagłówki i logowanie ----------------------------------------------------------------------------------------------------

def csp(grafana_url: str) -> str:
    """CSP strony (U4): wszystko tylko z własnego hosta; osadzenie w ramce – wyłącznie Grafana z web.grafana_url."""
    return ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
            f"frame-ancestors {grafana_url}")


def _credentials(header: str | None) -> tuple[bytes, bytes] | None:
    if not header or not header.startswith("Basic "):
        return None
    try:
        raw = base64.b64decode(header[6:].strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    user, sep, password = raw.partition(b":")
    return (user, password) if sep else None


def auth_ok(header: str | None, user: str, password: str) -> bool:
    got = _credentials(header)
    if got is None:
        return False
    ok_user = secrets.compare_digest(got[0], user.encode("utf-8"))
    ok_pass = secrets.compare_digest(got[1], password.encode("utf-8"))
    return ok_user and ok_pass


LOGIN_STYLE = ("body{margin:0;padding:24px;background:#111217;color:#ccccdc;font:14px/1.5 sans-serif}"
               "h1{font-size:18px;margin:0 0 8px}p{margin:0 0 12px}"
               "a{display:inline-block;padding:8px 14px;border-radius:2px;background:#3d71d9;color:#fff;text-decoration:none}")
LOGIN_STYLE_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(LOGIN_STYLE.encode("utf-8")).digest()).decode("ascii") + "'"


def wants_page(request: Request) -> bool:
    """Przeglądarka otwiera stronę (GET z Accept: text/html) – wtedy 401 jako strona, nie JSON."""
    return request.method == "GET" and "text/html" in (request.headers.get("accept") or "")


def login_page(chat_url: str) -> str:
    """Strona 401: link do czatu w osobnym oknie (target _blank – w ramce Grafany przeglądarka nie pokaże okna logowania).
    Bez skryptów; jedyny styl to LOGIN_STYLE (dopuszczony w CSP skrótem). Adres tylko z configu (web.chat_url, U4)."""
    url = html.escape(chat_url.rstrip("/") + "/", quote=True)
    return ("<!DOCTYPE html><html lang=\"pl\"><head><meta charset=\"utf-8\"><title>Czat AI – logowanie</title>"
            f"<style>{LOGIN_STYLE}</style></head><body><h1>Czat AI – wymagane logowanie</h1>"
            "<p>W tym oknie nie da się zalogować. Otwórz czat w osobnym oknie przeglądarki i zaloguj się tam; "
            "potem odśwież ten pulpit.</p>"
            f"<p><a href=\"{url}\" target=\"_blank\" rel=\"noopener noreferrer\">Zaloguj się w osobnym oknie</a></p>"
            "</body></html>")


# --- żądania -----------------------------------------------------------------------------------------------------------------

class AskBody(BaseModel):
    session_id: str = Field(max_length=64)
    question: str = Field(max_length=2000)
    use_cloud: bool = False
    cloud_choice: str = Field(default="auto", max_length=64)
    preview_id: str | None = Field(default=None, max_length=64)       # U5: use_cloud tylko po podglądzie treści


class ChoiceBody(BaseModel):
    session_id: str = Field(max_length=64)
    choice_id: str = Field(max_length=64)


class SessionBody(BaseModel):
    session_id: str = Field(max_length=64)


class PreviewBody(BaseModel):
    session_id: str = Field(max_length=64)
    question: str = Field(max_length=2000)
    cloud_choice: str = Field(default="auto", max_length=64)


def create_app(service: ChatService | None = None, *, auth: tuple[str, str] | None = None, grafana_url: str | None = None,
               lock_path: str | os.PathLike | None = None, env: Mapping[str, str] | None = None,
               chat_url: str | None = None) -> FastAPI:
    """Aplikacja. Bez argumentów – usługa z configu i środowiska (produkcja, aip-test); testy podają usługę i konto."""
    env = os.environ if env is None else env
    if service is None:
        service, grafana_url, chat_url, lock_path = build_service(env)
    if auth is None:
        user, password = env.get("CHAT_BASIC_USER") or "", env.get("CHAT_BASIC_PASSWORD") or ""
        if not user or not password:
            raise RuntimeError("CHAT_BASIC_USER i CHAT_BASIC_PASSWORD muszą być ustawione w .env (HTTP Basic, D10).")
        auth = (user, password)
    grafana_url = grafana_url or service.grafana_url
    chat_url = chat_url or service.cfg.web["chat_url"]
    policy = csp(grafana_url)
    login_policy = policy.replace("style-src 'self'", f"style-src 'self' {LOGIN_STYLE_HASH}")
    login_html = login_page(chat_url)
    lock = ProcessLock(lock_path) if lock_path else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        check_single_worker()
        if lock is not None:
            lock.acquire()
        service.start()
        try:
            yield
        finally:
            service.stop()
            if lock is not None:
                lock.release()

    app = FastAPI(title="Czat AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.service = service

    @app.middleware("http")
    async def guard(request: Request, call_next):
        page_policy = policy
        if request.url.path not in PUBLIC_PATHS and not auth_ok(request.headers.get("authorization"), *auth):
            if wants_page(request):
                response: Response = HTMLResponse(login_html, status_code=401, headers={"WWW-Authenticate": REALM})
                page_policy = login_policy
            else:
                response = JSONResponse({"detail": "Wymagane logowanie."}, status_code=401,
                                        headers={"WWW-Authenticate": REALM})
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = page_policy
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "model": service.warm.state}

    @app.get("/api/status")
    def status():
        return service.status()

    @app.post("/api/ask", status_code=202)
    def ask(body: AskBody):
        job = service.ask(body.session_id, body.question, use_cloud=body.use_cloud, cloud_choice=body.cloud_choice,
                          preview_id=body.preview_id)
        return {"job_id": job.id}

    @app.post("/api/clarify", status_code=202)
    def clarify(body: ChoiceBody):
        job = service.choose(body.session_id, body.choice_id)
        return {"job_id": job.id}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str, session_id: str):
        return service.job(session_id, job_id)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str, body: SessionBody):
        return service.cancel(body.session_id, job_id)

    @app.post("/api/new")
    def new(body: SessionBody):
        service.new_conversation(body.session_id)
        return {"ok": True}

    @app.post("/api/cloud/preview")
    def preview(body: PreviewBody):
        return service.preview_cloud(body.session_id, body.question, body.cloud_choice)

    @app.get("/api/csv/{token}")
    def csv(token: str):
        try:
            f = service.csv.get(token)
        except KeyError:
            return JSONResponse({"detail": "Nie ma takiego pliku."}, status_code=404)
        except CsvExpired:
            return JSONResponse({"detail": f"Plik wygasł (ważny {service.csv.valid_days} dni) – zadaj pytanie ponownie."},
                                status_code=410)
        return FileResponse(f.path, media_type="text/csv; charset=utf-8", filename=f.filename)

    return app


# --- usługa z configu i środowiska (produkcja / aip-test) --------------------------------------------------------------------

def build_service(env: Mapping[str, str]) -> tuple[ChatService, str, str, Path]:
    """Usługa: config (/config/*.yaml), model (Ollama albo atrapa), narzędzia rolą app_chat, ścieżka SQL rolą app_chat_sql,
    chat_log rolą app_chat_log, chmura (tylko cloud.enabled), CSV i blokada w web.state_dir."""
    from . import prompt
    from .config import load_config
    from .csvstore import CsvStore
    from .dbconn import LockedConnection, data_age_query, start_sql_path
    from .router import Router
    from .tools import ToolContext, run

    cdir = Path(env.get("CHAT_CONFIG_DIR", "/config"))
    strict = env.get("CHAT_CONFIG_STRICT", "1") != "0"
    cfg = load_config(cdir / "chat.yaml", cdir / "devices.yaml", cdir / "site.yaml", require_complete=strict)
    grafana_url, chat_url = cfg.web_urls(env.get("CHAT_WEB_PROFILE") or None)
    state = Path(cfg.web["state_dir"])
    local = _local_provider(cfg, env)
    tools_db = LockedConnection("app_chat", env)
    log_db = LockedConnection("app_chat_log", env)

    def runner(call, now):
        return tools_db.run(lambda conn: run(ToolContext(conn, cfg, now), call))

    cloud = None
    cloud_factory = None
    if cfg.cloud["enabled"]:
        from .llm.cloud import GeminiProvider
        from .llm.quota import QuotaBook, limits_from_config
        from .service import CloudSide

        book = QuotaBook(limits_from_config(cfg.cloud), cfg.cloud["quota_file"])
        schema = prompt.router_prefix(cfg)
        cloud = CloudSide(cfg, book, lambda mid, before, check: GeminiProvider(
            cfg.cloud, schema, model=mid, before_send=before, check_payload=check, strict_schema=cfg.llm["strict_schema"]))
        cloud_factory = cloud.factory
    router = Router(cfg, local, runner, cloud_factory=cloud_factory, app_version=env.get("CHAT_APP_VERSION") or "e6-k6",
                    sql=None)
    start_sql_path(router, env, float(cfg.limits["statement_timeout_s"]))      # w tle: opis widoków chat_* po starcie bazy
    from .chatlog import write as write_log

    from datetime import datetime

    warm = None
    if local.name == "ollama":
        def warm():                                   # jedno pytanie z pełnym prefiksem (pamięć prefiksu Ollamy)
            local.choose_tool(cfg.suggestions[0], (), datetime.now(cfg.timezone))

    now_fn = None
    if local.name == "fake" and env.get("CHAT_FROZEN_NOW"):
        # tylko atrapa na aip-test: zegar danych testowych (tests/chat/tooldata.py) – „wczoraj” ma wtedy dane
        frozen = datetime.fromisoformat(env["CHAT_FROZEN_NOW"])
        if frozen.tzinfo is None:
            raise RuntimeError("CHAT_FROZEN_NOW: chwila ze strefą czasu")
        now_fn = lambda: frozen.astimezone(cfg.timezone)            # noqa: E731
    service = ChatService(cfg, router, grafana_url=grafana_url, csv_store=CsvStore(state / "csv", cfg.limits["csv_valid_days"]),
                          log_writer=lambda e: log_db.run(lambda conn: write_log(conn, e)), cloud=cloud,
                          data_age=lambda now: tools_db.run(lambda conn: data_age_query(conn, now)), warm_up=warm,
                          now=now_fn, warm_up_sql=warm is not None)
    return service, grafana_url, chat_url, state / "chat.lock"


def _local_provider(cfg, env: Mapping[str, str]):
    if env.get("CHAT_LLM", "ollama") == "fake":
        from .llm.fake_script import load_fake

        return load_fake(env.get("CHAT_FAKE_SCRIPT") or "/config-test/fake_script.yaml")
    from .llm import ollama

    return ollama.make(cfg, model=env.get("CHAT_MODEL") or None)


# --- start procesu -----------------------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat.app", description="Okno czatu AI (jeden proces).")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)
    if args.workers != 1:
        print(f"BŁĄD: --workers {args.workers}. {WORKERS_MESSAGE}", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import uvicorn

    uvicorn.run("chat.app:create_app", factory=True, host=args.host, port=args.port, workers=1, proxy_headers=False,
                server_header=False, access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
