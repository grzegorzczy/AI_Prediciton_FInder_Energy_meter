"""k6 (D10, O2, U4): okno czatu bez bazy i bez modelu – FastAPI TestClient, atrapa modelu, atrapa narzędzi (samples).

Logowanie HTTP Basic, nagłówki (CSP z frame-ancestors tylko dla Grafany z configu), zadanie z postępem i „Przerwij”, dopytanie
przyciskami, CSV (T10 i pełna tabela) z terminem ważności, rozgrzewanie modelu, jeden proces (--workers 1), linki do Grafany,
scenariusz atrapy dla aip-test, „druga linia” (obraz bez pymodbus, kod czatu bez połączeń poza bazą, Ollamą i Google).
Test z bazą (chat_log z usługi, prawdziwe narzędzia) – tests/chat/test_app_db.py, na aip-test.
"""
from __future__ import annotations

import ast
import base64
import json
import re
import sys
import threading
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import samples
from chat import app as chat_app
from chat import catalog, chatlog, links, render, router, sqlpath
from chat.config import load_config_dicts
from chat.csvstore import CsvStore
from chat.errors import ConfigError
from chat.llm.base import ProviderError
from chat.llm.fake import FakeProvider
from chat.llm.fake_script import UNKNOWN, load_fake
from chat import service as service_mod
from chat.service import CANCELLED_NOTE, STAGE_COMPUTE, ChatService
from chat.tools import reports
from chat.tools.reports import to_csv
from dbtools import REPO
from test_no_egress import egress  # noqa: F401 – fixture: przechwycenie gniazd i DNS
from test_router import NOW, Tools

GRAFANA = "http://jumo-ipc:13000"
USER, PASSWORD = "czat", "haslo-testowe-k6"
SID = "sesja-test-0001"
SRC = REPO / "services" / "chat" / "src" / "chat"
STATIC = SRC / "static"
Q01 = "Ile energii zużył wczoraj pasteryzator?"
CALL_Q01 = {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}


def basic(user=USER, password=PASSWORD) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


class Clock:
    """Zegar CSV (UTC) do przesuwania w teście ważności plików."""

    def __init__(self):
        self.t = datetime(2026, 12, 2, 9, 17, 30, tzinfo=timezone.utc)

    def __call__(self):
        return self.t


class Built:
    def __init__(self, client, service, fake, tools, log, csv_clock):
        self.client, self.service, self.fake, self.tools, self.log, self.csv_clock = client, service, fake, tools, log, csv_clock

    def ask(self, question, **body):
        r = self.client.post("/api/ask", json={"session_id": SID, "question": question, **body})
        assert r.status_code == 202, r.text
        return r.json()["job_id"]

    def job(self, job_id, sid=SID):
        return self.client.get(f"/api/jobs/{job_id}", params={"session_id": sid})

    def card(self, question, **body):
        j = self.job(self.ask(question, **body)).json()
        assert j["state"] == "done", j
        return j["card"]


@pytest.fixture
def build(cfg, tmp_path, monkeypatch):
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)

    def make(script, result=None, *, sql_script=None, sql=None, warm_up=None, data_age=None, run_inline=True, cfg_=None):
        c = cfg_ or cfg
        tools = Tools(result)
        fake = FakeProvider(script, sql_script)
        r = router.Router(c, fake, tools, sql=sql)
        clock = Clock()
        log: list = []
        svc = ChatService(c, r, grafana_url=GRAFANA, csv_store=CsvStore(tmp_path / "csv", c.limits["csv_valid_days"], clock=clock),
                          log_writer=log.append, now=lambda: NOW, run_inline=run_inline, warm_up=warm_up, data_age=data_age)
        client = TestClient(chat_app.create_app(svc, auth=(USER, PASSWORD), grafana_url=GRAFANA), headers=basic())
        return Built(client, svc, fake, tools, log, clock)

    return make


# --- logowanie i nagłówki (D10, U4) -----------------------------------------------------------------------------------------

def test_basic_auth_required_everywhere_except_health(build):
    b = build({})
    anon = TestClient(b.client.app)
    for path in ("/", "/static/app.js", "/api/status", "/api/csv/" + "a" * 24):
        r = anon.get(path)
        assert r.status_code == 401 and r.headers["WWW-Authenticate"].startswith("Basic realm="), path
    assert anon.post("/api/ask", json={"session_id": SID, "question": Q01}).status_code == 401
    assert anon.get("/", headers=basic(password="zle")).status_code == 401
    assert anon.get("/", headers={"Authorization": "Basic !!!"}).status_code == 401
    assert anon.get("/", headers=basic(user="inny")).status_code == 401
    health = anon.get("/api/health")
    assert health.status_code == 200 and health.json() == {"status": "ok", "model": "ready"}
    page = b.client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html") and "Czat AI" in page.text


def test_unauthorized_browser_page_links_to_chat_in_a_new_window(build, cfg):
    """Lista „po powrocie” (1): w ramce Grafany okno logowania się nie pokazuje – zamiast surowego JSON krótka strona
    z linkiem do web.chat_url w osobnym oknie. Wywołania API (fetch z app.js, POST) dalej dostają JSON."""
    import base64
    import hashlib
    import re

    b = build({})
    anon = TestClient(b.client.app)
    page = anon.get("/", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    assert page.status_code == 401 and page.headers["WWW-Authenticate"].startswith("Basic realm=")
    assert page.headers["content-type"].startswith("text/html")
    text = page.text
    assert "Zaloguj się w osobnym oknie" in text and '{"detail"' not in text
    href = cfg.web["chat_url"].rstrip("/") + "/"
    assert f'href="{href}" target="_blank" rel="noopener noreferrer"' in text
    assert "<script" not in text.lower() and "javascript:" not in text.lower()
    assert re.findall(r'href="([^"]+)"', text) == [href]                          # jedyny link – adres z configu
    policy = dict(d.strip().split(" ", 1) for d in page.headers["Content-Security-Policy"].split(";"))
    assert policy["frame-ancestors"] == GRAFANA and policy["default-src"] == "'self'" and policy["script-src"] == "'self'"
    style = re.search(r"<style>(.*?)</style>", text, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(style.encode("utf-8")).digest()).decode("ascii")
    assert policy["style-src"] == f"'self' 'sha256-{digest}'"                     # tylko ten jeden styl, bez 'unsafe-inline'
    assert page.headers["Cache-Control"] == "no-store" and page.headers["X-Content-Type-Options"] == "nosniff"
    # zła para logowania z przeglądarki – ta sama strona
    assert "Zaloguj się w osobnym oknie" in anon.get("/", headers={"Accept": "text/html", **basic(password="zle")}).text
    # API: JSON jak dotąd (fetch wysyła Accept */* albo application/json; POST nigdy nie dostaje strony)
    for r in (anon.get("/api/status"), anon.get("/api/status", headers={"Accept": "application/json"}),
              anon.post("/api/ask", json={"session_id": SID, "question": Q01}, headers={"Accept": "text/html"})):
        assert r.status_code == 401 and r.json() == {"detail": "Wymagane logowanie."}
        assert "sha256" not in r.headers["Content-Security-Policy"]
    # adres czatu z profilu (aip-test) – link prowadzi tam, nie do produkcji
    other = TestClient(chat_app.create_app(b.service, auth=(USER, PASSWORD), grafana_url=GRAFANA,
                                           chat_url="http://jumo-ipc:18080"))
    assert 'href="http://jumo-ipc:18080/"' in other.get("/", headers={"Accept": "text/html"}).text
    # zalogowany – zwykła strona czatu
    ok = b.client.get("/", headers={"Accept": "text/html"})
    assert ok.status_code == 200 and "Zaloguj się w osobnym oknie" not in ok.text


def test_csp_allows_framing_only_by_grafana_and_nothing_external(build):
    b = build({})
    for r in (b.client.get("/"), b.client.get("/api/status"), TestClient(b.client.app).get("/"),
              b.client.get("/static/app.js")):
        policy = dict(d.strip().split(" ", 1) for d in r.headers["Content-Security-Policy"].split(";"))
        assert policy["frame-ancestors"] == GRAFANA                          # tylko Grafana z web.*.grafana_url
        others = " ".join(v for k, v in policy.items() if k != "frame-ancestors")
        assert "http" not in others and "*" not in others and "unsafe" not in others
        assert policy["default-src"] == "'self'" and policy["script-src"] == "'self'" and policy["object-src"] == "'none'"
        assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Referrer-Policy"] == "no-referrer"
        assert r.headers["Cache-Control"] == "no-store"
    assert chat_app.csp("http://jumo-ipc:3000").endswith("frame-ancestors http://jumo-ipc:3000")


def test_no_api_docs_exposed(build):
    b = build({})
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert b.client.get(path).status_code == 404


def test_static_page_has_no_external_references_and_no_inline_code():
    files = sorted(p for p in STATIC.rglob("*") if p.is_file())
    assert {p.name for p in files} >= {"index.html", "app.js", "style.css"}
    for p in files:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"(?i)\b(https?|wss?|ftp):", text), f"{p.name}: adres zewnętrzny"
        assert "//cdn" not in text and "@import" not in text and "url(" not in text, p.name
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script\b[^>]*>", html)
    assert scripts and all("src=" in s and "http" not in s for s in scripts)            # CSP script-src 'self': bez inline
    assert "style=" not in html and "<style" not in html and not re.search(r"\son[a-z]+=", html)
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "eval(" not in js and "new Function" not in js   # tekst odpowiedzi tylko przez textContent
    for text in ("Przerwij", "Pobierz CSV", "Otwórz w Grafanie", "Nowa rozmowa", "Zapytaj", "Limity chmury dziś"):
        assert text in html + js, text


# --- pytanie → zadanie → karta ----------------------------------------------------------------------------------------------

def test_tool_answer_card_with_period_confidence_query_and_grafana_link(build, cfg):
    b = build({Q01: CALL_Q01})
    card = b.card(Q01)
    assert card["status"] == "ok" and card["question"] == Q01 and "kWh" in card["text"]
    assert card["query_kind"] == "tool" and card["query"] and card["confidence"] and card["source"] and card["model"] == "atrapa modelu (test)"
    assert card["period"] == "od 1.12.2026 00:00 do 2.12.2026 00:00"
    [link] = card["links"]
    ms_from = int(datetime.fromisoformat(samples.DAY["from"]).timestamp() * 1000)
    assert link["title"] == "Energia i profil"
    assert link["url"] == (f"{GRAFANA}/d/aip-energia?from={ms_from}&to={ms_from + 86_400_000}&var-device=sim_pasteryzator")
    assert b.tools.calls[0]["args"]["device"] == "sim_pasteryzator"
    assert b.log and all(chatlog.check(e) is None for e in b.log)                      # wpis chat_log z każdej odpowiedzi
    assert b.service.session(SID).thread.exchanges[-1].question == Q01


def test_job_progress_states_and_session_isolation(build):
    b = build({Q01: CALL_Q01})
    jid = b.ask(Q01)
    assert b.job(jid).json()["elapsed_s"] >= 0
    assert b.job(jid, sid="inna-sesja-0002").status_code == 404                     # cudze zadanie – nie ma takiego
    assert b.job("nieznane", sid=SID).status_code == 404
    assert b.client.get(f"/api/jobs/{jid}", params={"session_id": "x"}).status_code == 400
    assert b.client.post("/api/ask", json={"session_id": SID, "question": "  "}).status_code == 400
    assert b.client.post("/api/ask", json={"session_id": SID, "question": "x" * 501}).status_code == 400
    r = b.client.post("/api/ask", json={"session_id": SID, "question": Q01, "use_cloud": True})
    assert r.status_code == 409 and "wyłączony" in r.json()["detail"]                   # chmura wyłączona → bez przełącznika
    assert b.client.post("/api/cloud/preview", json={"session_id": SID, "question": Q01}).status_code == 409


def test_clarify_buttons_complete_the_call_without_model(build):
    q = "Ile energii zużyto wczoraj?"
    b = build({q: {"tool": "energy_summary", "args": {"period": {"kind": "yesterday"}}}})
    card = b.card(q)
    assert card["status"] == "clarify" and card["choices"] and not b.tools.calls and card["links"] == [] and card["csv"] is None
    pick = next(c for c in card["choices"] if c["label"] == "Pasteryzator")
    r = b.client.post("/api/clarify", json={"session_id": SID, "choice_id": pick["id"]})
    assert r.status_code == 202
    done = b.job(r.json()["job_id"]).json()["card"]
    assert done["status"] == "ok" and b.tools.calls[-1]["args"]["device"] == "sim_pasteryzator"
    assert len(b.fake.calls) == 1                                                       # dokończenie przez kod, bez modelu
    again = b.client.post("/api/clarify", json={"session_id": SID, "choice_id": pick["id"]})
    assert again.status_code == 410 and "nieaktualny" in again.json()["detail"]


def test_new_conversation_clears_thread(build):
    b = build({Q01: CALL_Q01})
    b.card(Q01)
    assert b.service.session(SID).thread.exchanges
    assert b.client.post("/api/new", json={"session_id": SID}).json() == {"ok": True}
    assert not b.service.session(SID).thread.exchanges


def test_unknown_question_of_fake_model_gives_polish_message(build, tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump({"questions": {Q01: CALL_Q01}}, allow_unicode=True), encoding="utf-8")
    fake = load_fake(p)
    assert fake.choose_tool(Q01, (), NOW).value == CALL_Q01
    with pytest.raises(ProviderError) as exc:
        fake.choose_tool("Coś innego?", (), NOW)
    assert str(exc.value) == UNKNOWN
    b = build(lambda q, h, n: (_ for _ in ()).throw(ProviderError(UNKNOWN)))
    card = b.card("Coś innego?")
    assert card["status"] != "ok" and UNKNOWN in card["text"] + " ".join(card["notes"]) and card["links"] == []


# --- CSV: T10 i pełna tabela (D8) -------------------------------------------------------------------------------------------

def _t10_result():
    r = samples.csv_report()
    r.meta["csv"] = to_csv(["Dzień", "Urządzenie", "Energia [kWh]", "Koszt [zł]"],
                           [[date(2026, 11, d), "sim_pasteryzator", 1.5, 0.75] for d in range(1, 21)])
    return r


def test_t10_csv_download_semicolon_decimal_comma_and_expiry(build, cfg):
    q = "Przygotuj raport CSV zużycia dzień po dniu za listopad."
    call = {"tool": "csv_report", "args": {"report": "energy_daily", "device": "all", "period": {"kind": "month", "date": "2026-11"}}}
    b = build({q: call}, result=lambda c: _t10_result())
    card = b.card(q)
    assert card["status"] == "ok" and card["csv"]["kind"] == "report" and card["csv"]["valid_days"] == 7
    assert card["csv"]["filename"] == "energy_daily_2026-11-01.csv" and card["csv"]["url"].startswith("api/csv/")
    r = b.client.get("/" + card["csv"]["url"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="energy_daily_2026-11-01.csv"' in r.headers["content-disposition"]
    body = r.content.decode("utf-8")
    assert body.startswith("﻿Dzień;Urządzenie;Energia [kWh];Koszt [zł]\r\n") and "01.11.2026;sim_pasteryzator;1,5;0,75" in body
    token = card["csv"]["url"].rsplit("/", 1)[1]
    assert (b.service.csv.dir / f"{token}.csv").exists()
    b.csv_clock.t += timedelta(days=7, seconds=1)                                       # po terminie: 410, nawet przed sprzątaniem
    gone = b.client.get("/" + card["csv"]["url"])
    assert gone.status_code == 410 and "wygasł" in gone.json()["detail"]
    b.service.csv.cleanup()
    assert not (b.service.csv.dir / f"{token}.csv").exists()
    assert b.client.get("/api/csv/" + "b" * 24).status_code == 404
    assert b.client.get("/api/csv/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_long_table_has_full_table_csv(build, cfg):
    q = "Ile energii zużył pasteryzator w listopadzie dzień po dniu?"
    call = {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "group_by": "day",
                                               "period": {"kind": "month", "date": "2026-11"}}}
    def result(c):
        r = samples.energy_summary(group_by="day")
        r.rows[0].update(energy_kwh=1234.5, cost_zl=6.25)
        return r

    b = build({q: call}, result=result)
    card = b.card(q)
    limit = cfg.limits["table_rows"]
    assert len(card["rows"]) == limit and card["more_rows"] == 25 - limit
    assert "kWh" in " ".join(map(str, card["rows"][0])) or "kWh" in " ".join(card["headers"])   # ekran: szablon z jednostką
    assert card["csv"]["kind"] == "table" and card["csv"]["filename"].startswith("odpowiedz_energy_summary_2026-12-02")
    body = b.client.get("/" + card["csv"]["url"]).content.decode("utf-8")
    lines = body.lstrip("﻿").rstrip("\r\n").split("\r\n")
    # W3: surowe wiersze wyniku – data dd.mm.rrrr, liczba z przecinkiem bez jednostki i bez separatora tysięcy, jednostka w nagłówku
    assert lines[0] == "Doba;Typ dnia;Energia [kWh];Koszt [zł];Pokrycie (0–1);Pełny okres;Stawki tymczasowe"
    assert lines[1] == "01.11.2026;dzień roboczy;1234,5;6,25;1;nie;nie"           # słownik po polsku (po powrocie)
    assert lines[2] == "02.11.2026;dzień roboczy;12;7;1;tak;nie"
    assert len(lines) == 1 + 25 and " " not in body and "kWh;" not in body.split("\r\n", 1)[1]


def test_answer_without_table_has_no_csv(build):
    b = build({Q01: CALL_Q01}, result=lambda c: samples.no_energy())
    card = b.card(Q01)
    assert card["csv"] is None and not card["rows"]
    b2 = build({Q01: CALL_Q01}, result=lambda c: samples.energy_summary(status="no_data"))
    card = b2.card(Q01)
    assert card["csv"] is None


# --- ścieżka SQL: zapytanie w karcie, pewność średnia, bez linku ------------------------------------------------------------

def test_sql_card_shows_query_and_has_no_grafana_link(build, monkeypatch):
    q = "Które 3 dni listopada miały najwyższy koszt energii pakowaczki?"
    good = ("SELECT local_day AS dzien, round(sum(cost_zl)::numeric, 2) AS koszt_zl FROM chat_energy_minute "
            "WHERE device_id = 'sim_pakowaczka' GROUP BY local_day ORDER BY koszt_zl DESC LIMIT 3")
    views = sqlpath.Views("View chat_energy_minute: Energia na minutę\n- local_day date: Doba", frozenset({"chat_energy_minute"}))
    result = sqlpath.SqlResult(["dzien", "koszt_zl", "uwaga"],
                               [(date(2026, 11, 3), Decimal("41.27"), '=HYPERLINK("http://example.invalid","x")'),
                                (date(2026, 11, 4), -1.5, "@SUM(1)"), (date(2026, 11, 5), Decimal("-0.50"), "+cmd")])
    monkeypatch.setattr(sqlpath, "execute", lambda connect, sql, timeout_s=5.0: result)
    b = build({q: {"tool": "sql", "args": {}}}, sql_script={q: good}, sql=sqlpath.SqlConfig(views, lambda: None))
    card = b.card(q)
    assert card["status"] == "ok" and card["query_kind"] == "sql" and card["query"].startswith("SELECT local_day")
    assert not any(n.startswith("Zapytanie: ") for n in card["notes"]) and card["links"] == []
    assert card["csv"]["kind"] == "table" and card["csv"]["filename"].startswith("odpowiedz_sql_")
    assert b.log[-1].path == "sql"
    lines = b.client.get("/" + card["csv"]["url"]).content.decode("utf-8").lstrip("﻿").split("\r\n")
    assert lines[:4] == ["dzien;koszt_zl;uwaga", "03.11.2026;41,27;'=HYPERLINK(\"http://example.invalid\",\"x\")",
                         "04.11.2026;-1,5;'@SUM(1)", "05.11.2026;-0,50;'+cmd"]          # W1: formuła jako tekst, liczby bez zmian


@pytest.mark.parametrize("value,expected", [
    ('=HYPERLINK("http://example.invalid","x")', '\'=HYPERLINK("http://example.invalid","x")'),
    ("@SUM(1)", "'@SUM(1)"), ("+cmd", "'+cmd"), ("-cmd", "'-cmd"), ("\tx", "'\tx"), ("\rx", "' x"),
    ("zwykły tekst; z separatorem", "zwykły tekst, z separatorem"),
    (-1.5, "-1,5"), (-3, "-3"), (Decimal("-1.50"), "-1,50"), (0.25, "0,25"), (1234.5, "1234,5"),
    (date(2026, 11, 1), "01.11.2026"), ("2026-11-01", "01.11.2026"), (True, "tak"), (None, ""),
])
def test_csv_cells_neutralize_formulas_but_keep_numbers(value, expected):
    assert reports.fmt(value) == expected


def test_csv_header_with_formula_is_text():
    assert reports.to_csv(["=a", "b"], [[-1.5, "@x"]]) == "﻿'=a;b\r\n-1,5;'@x\r\n"


# --- „Przerwij” i etapy postępu -----------------------------------------------------------------------------------------------

def test_cancel_hides_answer_restores_thread_and_marks_chat_log(build):
    gate, entered = threading.Event(), threading.Event()

    def slow(call):
        entered.set()
        assert gate.wait(10)
        return samples.energy_summary()

    b = build({Q01: CALL_Q01}, result=slow, run_inline=False)
    jid = b.ask(Q01)
    assert entered.wait(10)
    running = b.job(jid).json()
    assert running["state"] == "running" and running["stage"] == STAGE_COMPUTE and running["elapsed_s"] >= 0
    assert b.client.post(f"/api/jobs/{jid}/cancel", json={"session_id": SID}).json() == {"state": "cancelled"}
    gate.set()
    assert b.service._jobs[jid].done.wait(10)
    assert b.job(jid).json()["state"] == "cancelled"
    assert b.service.session(SID).thread.exchanges == []                               # wymiana nie została w wątku
    assert b.log and CANCELLED_NOTE in (b.log[-1].error or "")
    jid2 = b.ask(Q01)                                                                  # następne pytanie działa normalnie
    deadline = time.monotonic() + 10
    while b.job(jid2).json()["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert b.job(jid2).json()["state"] == "done"


def _wait_done(b, jid):
    assert b.service._jobs[jid].done.wait(10)


def test_cancel_of_queued_question_calls_neither_model_nor_tools(build):
    """W2: „Przerwij” pytania czekającego w kolejce sesji – zero wywołań modelu i narzędzi, wiersz chat_log, wolne miejsce."""
    gate, entered = threading.Event(), threading.Event()
    q2 = "Ile energii zużył wczoraj mieszalnik?"
    call2 = {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": {"kind": "yesterday"}}}

    def slow(call):
        entered.set()
        assert gate.wait(10)
        return samples.energy_summary()

    b = build({Q01: CALL_Q01, q2: call2}, result=slow, run_inline=False)
    first = b.ask(Q01)
    assert entered.wait(10)
    queued = b.ask(q2)
    assert b.job(queued).json()["stage"] == service_mod.STAGE_QUEUE
    assert b.client.post(f"/api/jobs/{queued}/cancel", json={"session_id": SID}).json() == {"state": "cancelled"}
    gate.set()
    _wait_done(b, first)
    _wait_done(b, queued)
    assert b.job(first).json()["state"] == "done" and b.job(queued).json()["state"] == "cancelled"
    assert [c["question"] for c in b.fake.calls] == [Q01] and len(b.tools.calls) == 1     # q2 nie poszło do modelu ani bazy
    entry = next(e for e in b.log if e.question == q2)
    assert entry.status == "error" and entry.error == service_mod.CANCELLED_BEFORE and entry.provider == "template"
    chatlog.check(entry)
    assert [e.question for e in b.service.session(SID).thread.exchanges] == [Q01]
    assert b.service._running._value == service_mod.MAX_RUNNING_JOBS                  # miejsca zwolnione


def test_question_of_another_tab_waits_for_local_model_and_cancel_skips_the_model(build):
    """Review k5b/k6: model lokalny liczy jedno pytanie naraz – pytanie innej karty pokazuje „Kończę poprzednie liczenie…”;
    „Przerwij” w tym czasie: model nie jest wołany, wpis chat_log z powodem i dopiskiem."""
    gate, entered = threading.Event(), threading.Event()
    q2 = "Ile energii zużył wczoraj mieszalnik?"
    call2 = {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": {"kind": "yesterday"}}}
    other = "inna-sesja-0002"
    b = build({Q01: CALL_Q01, q2: call2}, run_inline=False)
    original = b.fake.choose_tool

    def slow(question, history, now):
        if question == Q01:
            entered.set()
            assert gate.wait(10)
        return original(question, history, now)

    b.fake.choose_tool = slow
    first = b.ask(Q01)
    assert entered.wait(10)
    r = b.client.post("/api/ask", json={"session_id": other, "question": q2})
    assert r.status_code == 202
    waiting = r.json()["job_id"]
    deadline = time.monotonic() + 10
    while b.job(waiting, sid=other).json().get("stage") != service_mod.STAGE_QUEUE and time.monotonic() < deadline:
        time.sleep(0.02)
    assert b.job(waiting, sid=other).json()["stage"] == service_mod.STAGE_QUEUE == \
        "Kończę poprzednie liczenie – pytanie czeka w kolejce…"
    assert b.client.post(f"/api/jobs/{waiting}/cancel", json={"session_id": other}).json() == {"state": "cancelled"}
    gate.set()
    _wait_done(b, first)
    _wait_done(b, waiting)
    assert b.job(first).json()["state"] == "done"
    assert [c["question"] for c in b.fake.calls] == [Q01] and len(b.tools.calls) == 1   # q2 nie poszło do modelu
    entry = next(e for e in b.log if e.question == q2)
    assert entry.status == "error" and service_mod.CANCELLED_BEFORE in entry.error and CANCELLED_NOTE in entry.error
    assert chatlog.check(entry) is None
    assert b.service.session(other).thread.exchanges == []


# --- U5 (review k6): do chmury tylko treść z podglądu --------------------------------------------------------------------------

class Tick:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class CloudBuilt:
    pass


def cloud_window(cfg, tmp_path, script):
    """Okno z włączoną chmurą: prawdziwy GeminiProvider i CloudSide, transport – atrapa (zapisuje wysłane ciała, bez sieci)."""
    from chat import prompt
    from chat.llm.cloud import GeminiProvider
    from chat.llm.quota import QuotaBook, limits_from_config
    from chat.service import CloudSide
    from test_router import GeminiStub, cloud_cfg

    k = CloudBuilt()
    c = cloud_cfg(cfg)
    k.stub = GeminiStub(CALL_Q01)
    k.book = QuotaBook(limits_from_config(c.cloud), tmp_path / "cloud_quota.json")
    k.models = [m["id"] for m in c.cloud["models"]]

    def make(mid, before, check):
        return GeminiProvider(c.cloud, prompt.router_prefix(c), model=mid, env={c.cloud["api_key_env"]: "test-key"},
                              base_url="http://127.0.0.1:9/v1beta", opener=k.stub, before_send=before, check_payload=check)

    k.side = CloudSide(c, k.book, make)
    k.fake, k.tools, k.log, k.tick = FakeProvider(script), Tools(), [], Tick()
    r = router.Router(c, k.fake, k.tools, cloud_factory=k.side.factory)
    k.service = ChatService(c, r, grafana_url=GRAFANA, csv_store=CsvStore(tmp_path / "csv", c.limits["csv_valid_days"],
                                                                          clock=Clock()),
                            log_writer=k.log.append, cloud=k.side, now=lambda: NOW, clock=k.tick, run_inline=True)
    k.client = TestClient(chat_app.create_app(k.service, auth=(USER, PASSWORD), grafana_url=GRAFANA), headers=basic())
    return k


def test_u5_cloud_send_only_with_preview_matching_the_payload(cfg, tmp_path):
    q2 = "Ile energii zużył wczoraj mieszalnik?"
    k = cloud_window(cfg, tmp_path, {Q01: CALL_Q01})

    def preview(question, choice="auto"):
        r = k.client.post("/api/cloud/preview", json={"session_id": SID, "question": question, "cloud_choice": choice})
        assert r.status_code == 200, r.text
        return r.json()

    def send(**body):
        return k.client.post("/api/ask", json={"session_id": SID, "question": Q01, "use_cloud": True, **body})

    def refused(r):
        return r.status_code == 409 and r.json()["detail"] == service_mod.PREVIEW_REQUIRED

    assert refused(send())                                                     # bez podglądu
    assert refused(send(preview_id="nieznany-podglad"))
    assert refused(send(preview_id=preview(q2)["preview_id"]))                 # podgląd innego pytania
    stale = preview(Q01)["preview_id"]
    k.client.post("/api/ask", json={"session_id": SID, "question": Q01})        # rozmowa zmieniła się po podglądzie (lokalnie)
    assert refused(send(preview_id=stale))
    old = preview(Q01)["preview_id"]
    k.tick.t += service_mod.PREVIEW_TTL_S + 1                                  # podgląd wygasł
    assert refused(send(preview_id=old))
    assert k.stub.bodies == [] and all(k.book.status(m).used_today == 0 for m in k.models)   # nic nie wyszło, nic nie liczone

    p = preview(Q01)
    assert p["model"] == k.models[0] and "hashes" not in p and "Automatycznie" in p["note"]
    r = send(preview_id=p["preview_id"], cloud_choice=k.models[2])            # wybór z żądania nie zmienia podglądu
    assert r.status_code == 202
    card = k.client.get(f"/api/jobs/{r.json()['job_id']}", params={"session_id": SID}).json()["card"]
    assert card["status"] == "ok"
    assert k.stub.bodies == [p["payload"]]                                     # wyszła dokładnie treść z podglądu
    cloud_rows = [e for e in k.log if e.cloud_payload is not None]
    assert [e.cloud_payload for e in cloud_rows] == [p["payload"]] and cloud_rows[0].model == k.models[0]
    assert refused(send(preview_id=p["preview_id"]))                           # podgląd jednorazowy
    assert len(k.stub.bodies) == 1


@pytest.mark.parametrize("first, second, texts", [
    ("503", "timeout", ("HTTP 503", "nie odpowiedział")),
    ("500", "dropped", ("HTTP 500", "zerwane po wysłaniu")),                     # decyzja 10.12 (review nocy)
    ("504", "503", ("HTTP 504", "HTTP 503")),
])
def test_auto_after_server_errors_sends_the_previewed_payload_of_the_next_model(cfg, tmp_path, first, second, texts):
    """Lista „po powrocie” (3) przez okno: po błędzie serwera pierwszego i drugiego modelu pytanie idzie do trzeciego.
    Każda wysłana treść = treść z podglądu dla tego modelu (U5), każda próba ma własny wiersz chat_log (zasada 5)."""
    import http.client
    import io
    import urllib.error

    def fail(kind, request):
        if kind == "timeout":
            raise TimeoutError("timed out")
        if kind == "dropped":
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        raise urllib.error.HTTPError(request.full_url, int(kind), "Server Error", {}, io.BytesIO(b""))

    k = cloud_window(cfg, tmp_path, {Q01: CALL_Q01})
    assert len(k.models) >= 3
    real = k.stub
    seen: list[str] = []

    def opener(request, timeout):
        model = request.full_url.split("/models/")[1].split(":")[0]
        seen.append(model)
        if model in k.models[:2]:
            real.bodies.append(json.loads(request.data))
            fail(first if model == k.models[0] else second, request)
        return real(request, timeout)

    from chat.llm.cloud import GeminiProvider
    from chat import prompt as prompt_mod
    c = k.service.cfg
    k.side._make = lambda mid, before, check: GeminiProvider(
        c.cloud, prompt_mod.router_prefix(c), model=mid, env={c.cloud["api_key_env"]: "test-key"},
        base_url="http://127.0.0.1:9/v1beta", opener=opener, before_send=before, check_payload=check)
    p = k.client.post("/api/cloud/preview", json={"session_id": SID, "question": Q01}).json()
    shown = k.service._sessions[SID].previews[p["preview_id"]].hashes               # skróty zapisane przy podglądzie
    r = k.client.post("/api/ask", json={"session_id": SID, "question": Q01, "use_cloud": True, "preview_id": p["preview_id"]})
    assert r.status_code == 202
    card = k.client.get(f"/api/jobs/{r.json()['job_id']}", params={"session_id": SID}).json()["card"]
    assert card["status"] == "ok" and seen == k.models[:3]
    from chat.llm.cloud import payload_digest
    assert [payload_digest(b) for b in real.bodies] == [shown[m] for m in k.models[:3]]   # każda treść – z podglądu
    rows = [e for e in k.log if e.cloud_payload is not None]
    assert [(e.model, e.status) for e in rows] == [(k.models[0], "error"), (k.models[1], "error"), (k.models[2], "ok")]
    assert texts[0] in rows[0].error and texts[1] in rows[1].error
    for e in k.log:
        chatlog.check(e)
    for m in k.models[:2]:                                                       # policzone, ale nie zablokowane (to nie 429)
        assert k.book.status(m).state == "available" and k.book.status(m).used_today == 1


def test_u5_manual_model_preview_binds_that_model(cfg, tmp_path):
    k = cloud_window(cfg, tmp_path, {Q01: CALL_Q01})
    p = k.client.post("/api/cloud/preview", json={"session_id": SID, "question": Q01, "cloud_choice": k.models[1]}).json()
    assert p["model"] == k.models[1] and "Automatycznie" not in p["note"]
    r = k.client.post("/api/ask", json={"session_id": SID, "question": Q01, "use_cloud": True, "preview_id": p["preview_id"]})
    assert r.status_code == 202
    assert k.stub.bodies == [p["payload"]] and k.book.status(k.models[1]).used_today == 1
    assert p["payload"]["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "minimal"   # poziom myślenia modelu 2


def test_u5_send_time_guard_blocks_payload_other_than_preview(cfg, tmp_path):
    """Druga linia: dostawca z okna sprawdza skrót tuż przed wysłaniem – bez podglądu albo przy innej treści (np. historia
    zmieniła się, gdy pytanie czekało w kolejce) PreviewMismatch: nic nie wychodzi, limit nietknięty."""
    from chat.llm.cloud import PreviewMismatch, payload_digest

    k = cloud_window(cfg, tmp_path, {})
    with pytest.raises(PreviewMismatch):
        k.side.factory("auto").choose_tool(Q01, (), NOW)
    shown = k.side.preview(Q01, (), NOW, "auto")
    with k.side.expecting(shown["hashes"]):
        with pytest.raises(PreviewMismatch) as exc:
            k.side.factory("auto").choose_tool("Ile energii zużył wczoraj mieszalnik?", (), NOW)
    assert exc.value.cloud_payload is None
    assert k.stub.bodies == [] and all(k.book.status(m).used_today == 0 for m in k.models)
    with k.side.expecting(shown["hashes"]):
        reply = k.side.factory("auto").choose_tool(Q01, (), NOW)
    assert payload_digest(reply.cloud_payload) == shown["hashes"][k.models[0]] and len(k.stub.bodies) == 1
    with pytest.raises(PreviewMismatch):                                       # poza pytaniem – znów nic
        k.side.factory("auto").choose_tool(Q01, (), NOW)


def test_cancel_after_answer_was_accepted_changes_nothing(build):
    """U3: odpowiedź przyjęta do wątku → „Przerwij” zwraca done, karta zostaje, chat_log bez dopisku."""
    b = build({Q01: CALL_Q01})
    jid = b.ask(Q01)
    assert b.client.post(f"/api/jobs/{jid}/cancel", json={"session_id": SID}).json() == {"state": "done"}
    assert b.job(jid).json()["state"] == "done" and b.service.session(SID).thread.exchanges
    assert all(CANCELLED_NOTE not in (e.error or "") for e in b.log)


def test_cancel_at_the_last_moment_never_lands_in_thread(build):
    """U3: „Przerwij” w chwili kończenia pracy (tuż przed przyjęciem odpowiedzi) – wynik nie trafia do wątku, wpis ma dopisek."""
    holder = {}

    def tool(call):
        holder["svc"].cancel(SID, holder["jid"]())
        return samples.energy_summary()

    b = build({Q01: CALL_Q01}, result=tool, run_inline=False)
    holder["svc"] = b.service
    started = threading.Event()
    real_submit = b.service._submit

    def submit(s, stage, work, question):                     # id zadania znany narzędziu przed startem pracy
        def delayed(job):
            started.wait(5)
            return work(job)
        job = real_submit(s, stage, delayed, question)
        holder["jid"] = lambda: job.id
        started.set()
        return job

    b.service._submit = submit
    jid = b.ask(Q01)
    _wait_done(b, jid)
    assert b.job(jid).json()["state"] == "cancelled" and b.service.session(SID).thread.exchanges == []
    assert CANCELLED_NOTE in (b.log[-1].error or "")


def test_new_conversation_does_not_wait_for_running_question(build):
    """U2: „Nowa rozmowa” w trakcie pytania wraca od razu; wątek czyści koniec pytania."""
    gate, entered = threading.Event(), threading.Event()

    def slow(call):
        entered.set()
        assert gate.wait(10)
        return samples.energy_summary()

    b = build({Q01: CALL_Q01}, result=slow, run_inline=False)
    jid = b.ask(Q01)
    assert entered.wait(10)
    t = threading.Thread(target=lambda: b.client.post("/api/new", json={"session_id": SID}))
    t.start()
    t.join(3)
    assert not t.is_alive(), "/api/new czeka na liczone pytanie"
    gate.set()
    _wait_done(b, jid)
    assert b.job(jid).json()["state"] == "done"
    assert b.service.session(SID).thread.exchanges == [] and not b.service.session(SID).reset_pending


def test_internal_error_still_writes_chat_log_row(build, monkeypatch):
    """U4: wyjątek poza routerem → karta „Błąd wewnętrzny”, minimalny wiersz chat_log ze statusem error."""
    b = build({Q01: CALL_Q01})
    monkeypatch.setattr(b.service.router, "ask", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    card = b.card(Q01)
    assert card["status"] == "error" and card["text"] == service_mod.INTERNAL_ERROR and card["csv"] is None
    [entry] = b.log
    assert entry.status == "error" and entry.question == Q01 and "błąd wewnętrzny" in entry.error
    chatlog.check(entry)
    assert b.service.session(SID).thread.exchanges == []
    assert b.service._running._value == service_mod.MAX_RUNNING_JOBS


def test_sessions_in_memory_are_capped(build, monkeypatch):
    """U6: najwyżej MAX_SESSIONS rozmów; nowa wypiera najdawniej używaną wolną."""
    monkeypatch.setattr(service_mod, "MAX_SESSIONS", 3)
    b = build({})
    ticks = iter(range(1000))
    b.service._clock = lambda: float(next(ticks))
    for sid in ("sesja-aaaa-1", "sesja-bbbb-2", "sesja-cccc-3"):
        b.service.session(sid)
    b.service.session("sesja-aaaa-1")                                                  # używana ostatnio
    b.service.session("sesja-dddd-4")
    assert set(b.service._sessions) == {"sesja-aaaa-1", "sesja-cccc-3", "sesja-dddd-4"}
    for s in b.service._sessions.values():
        s.busy = True
    with pytest.raises(service_mod.ServiceError) as exc:
        b.service.session("sesja-eeee-5")
    assert exc.value.status == 503


def test_too_many_running_jobs_is_refused(build, cfg):
    gate = threading.Event()
    b = build({Q01: CALL_Q01}, result=lambda c: gate.wait(10) and samples.energy_summary(), run_inline=False)
    b.service._running = threading.BoundedSemaphore(1)
    b.ask(Q01)
    r = b.client.post("/api/ask", json={"session_id": "inna-sesja-0002", "question": Q01})
    assert r.status_code == 503 and "Za dużo" in r.json()["detail"]
    gate.set()


# --- rozgrzewanie modelu i stan okna ------------------------------------------------------------------------------------------

def test_warming_refuses_questions_with_the_render_text(build):
    calls = []
    b = build({Q01: CALL_Q01}, warm_up=lambda: calls.append(1))
    st = b.client.get("/api/status").json()
    assert st["model"]["state"] == "warming" and st["model"]["text"] == render.WARMING_UP == st["warming_text"]
    r = b.client.post("/api/ask", json={"session_id": SID, "question": Q01})
    assert r.status_code == 503 and r.json()["detail"] == render.WARMING_UP
    with TestClient(b.client.app, headers=basic()) as live:                            # lifespan: start rozgrzewania
        b.service.warm._thread.join(5)
        assert calls == [1] and live.get("/api/status").json()["model"]["state"] == "ready"
        assert live.post("/api/ask", json={"session_id": SID, "question": Q01}).status_code == 202


def _sql_warm_service(cfg, tmp_path, *, sql, sql_script, warm_up=lambda: None, **kw):
    fake = FakeProvider({}, sql_script)
    r = router.Router(cfg, fake, Tools(None), sql=sql)
    log: list = []
    svc = ChatService(cfg, r, grafana_url=GRAFANA, csv_store=CsvStore(tmp_path / "csv", cfg.limits["csv_valid_days"]),
                      log_writer=log.append, now=lambda: NOW, warm_up=warm_up, warm_up_sql=True, **kw)
    return svc, fake, log


SQL_VIEWS = sqlpath.Views("View chat_energy_minute: Energia na minutę\n- local_day date: Doba", frozenset({"chat_energy_minute"}))


def test_sql_prompt_warm_up_runs_after_ready_and_is_discarded(cfg, tmp_path):
    """Lista „po powrocie” (2): po rozgrzaniu routera – w tle – jedno write_sql z pełnym promptem SQL (ta sama stała część co
    prawdziwe pytanie: sqlpath.sql_part); stan „gotowy” (i /api/health) już po routerze, nie czeka na SQL; wynik odrzucony –
    bez bazy i bez chat_log."""
    gate, started = threading.Event(), threading.Event()

    def sql_answer(question, schema, now):
        started.set()
        assert gate.wait(5)
        return "SELECT 1"

    svc, fake, log = _sql_warm_service(cfg, tmp_path, sql=sqlpath.SqlConfig(SQL_VIEWS, lambda: None), sql_script=sql_answer)
    client = TestClient(chat_app.create_app(svc, auth=(USER, PASSWORD), grafana_url=GRAFANA), headers=basic())
    with client as live:                                                               # lifespan: start rozgrzewania
        assert started.wait(5)
        assert svc.warm.state == "ready" and svc.warm.sql_state == "waiting"          # SQL jeszcze liczy – okno już gotowe
        assert TestClient(live.app).get("/api/health").json() == {"status": "ok", "model": "ready"}
        assert live.get("/api/status").json()["model"]["state"] == "ready"
        gate.set()
        svc.warm._thread.join(5)
    assert svc.warm.sql_state == "done"
    (call,) = [c for c in fake.calls if c["kind"] == "write_sql"]
    assert call["question"] == service_mod.SQL_WARM_QUESTION and call["correction"] is None
    assert call["schema_text"] == sqlpath.sql_part(SQL_VIEWS.text) and call["now"] == NOW
    assert log == [] and not any(c["kind"] == "choose_tool" for c in fake.calls)    # router rozgrzewa warm_up, nie atrapa


def test_sql_warm_up_waits_for_view_description_then_runs(cfg, tmp_path):
    """Opis widoków chat_* przychodzi z bazy w tle (start_sql_path) – rozgrzewanie SQL czeka na niego."""
    svc, fake, _ = _sql_warm_service(cfg, tmp_path, sql=None, sql_script={service_mod.SQL_WARM_QUESTION: "SELECT 1"},
                                     sql_warm_poll_s=0.01)
    svc.start()
    try:
        deadline = time.monotonic() + 5
        while svc.warm.state != "ready" and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)
        assert svc.warm.sql_state == "waiting" and not [c for c in fake.calls if c["kind"] == "write_sql"]
        svc.router.sql = sqlpath.SqlConfig(SQL_VIEWS, lambda: None)
        svc.warm._thread.join(5)
    finally:
        svc.stop()
    assert svc.warm.sql_state == "done" and len([c for c in fake.calls if c["kind"] == "write_sql"]) == 1


def test_sql_warm_up_skipped_without_views_and_failure_only_logged(cfg, tmp_path, caplog):
    # brak opisu widoków przez cały czas oczekiwania → pominięte, model nie wołany
    svc, fake, _ = _sql_warm_service(cfg, tmp_path, sql=None, sql_script={}, sql_warm_wait_s=0.05, sql_warm_poll_s=0.01)
    svc.start()
    svc.warm._thread.join(5)
    assert svc.warm.state == "ready" and svc.warm.sql_state == "skipped" and fake.calls == []
    # błąd modelu przy SQL → tylko log; okno dalej „gotowe”
    svc2, _, log = _sql_warm_service(cfg, tmp_path, sql=sqlpath.SqlConfig(SQL_VIEWS, lambda: None),
                                     sql_script={service_mod.SQL_WARM_QUESTION: ProviderError("Ollama nie odpowiada")})
    with caplog.at_level("WARNING", logger="chat.service"):
        svc2.start()
        svc2.warm._thread.join(5)
    assert svc2.warm.state == "ready" and svc2.warm.sql_state == "failed" and log == []
    assert "rozgrzewanie promptu SQL nieudane" in caplog.text
    # bez warm_up (atrapa na aip-test) – nic się nie rozgrzewa
    svc3, fake3, _ = _sql_warm_service(cfg, tmp_path, sql=sqlpath.SqlConfig(SQL_VIEWS, lambda: None), sql_script={},
                                       warm_up=None)
    svc3.start()
    assert svc3.warm.state == "ready" and svc3.warm.sql_state == "none" and svc3.warm._thread is None and fake3.calls == []


def test_build_service_warms_sql_only_with_the_real_model():
    """app.build_service: rozgrzewanie (router i SQL) tylko dla Ollamy – atrapa na aip-test bez rozgrzewania."""
    src = (SRC / "app.py").read_text(encoding="utf-8")
    assert "warm_up=warm," in src and "warm_up_sql=warm is not None" in src
    assert 'if local.name == "ollama":' in src


def test_status_header_plant_model_cloud_data_age_and_suggestions(build, cfg):
    b = build({}, data_age=lambda now: now - timedelta(seconds=30))
    st = b.client.get("/api/status").json()
    assert st["plant"] == cfg.web["plant_name"] and st["model"]["state"] == "ready" and st["model"]["name"] == "atrapa modelu (test)"
    assert st["cloud"] == {"enabled": False} and st["suggestions"] == list(cfg.suggestions)
    assert st["data_age"] == {"seconds": 30, "text": "dane sprzed 30 s"} and st["csv_valid_days"] == 7
    b2 = build({}, data_age=lambda now: (_ for _ in ()).throw(OSError("baza")))
    assert "nieznany" in b2.client.get("/api/status").json()["data_age"]["text"]
    b3 = build({}, data_age=lambda now: None)
    assert b3.client.get("/api/status").json()["data_age"]["text"] == "brak odczytów od ponad 1 h"


# --- jeden proces (decyzja 7.12) --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argv,env,n", [
    ([], {}, 1), (["--workers", "1"], {}, 1), (["--workers", "2"], {}, 2), (["--workers=3"], {}, 3),
    ([], {"WEB_CONCURRENCY": "4"}, 4), (["--workers", "x"], {}, -1), (["--workers", "1"], {"WEB_CONCURRENCY": "4"}, 1)])
def test_worker_count(argv, env, n):
    assert chat_app.worker_count(argv, env) == n


def test_more_than_one_worker_is_refused(monkeypatch, capsys):
    started = []
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: started.append((a, kw)))
    assert chat_app.main(["--workers", "2"]) == 2 and started == []
    assert "--workers 1" in capsys.readouterr().err
    assert chat_app.main(["--port", "8080"]) == 0
    (args, kw), = started
    assert args == ("chat.app:create_app",) and kw["factory"] is True and kw["workers"] == 1 and kw["port"] == 8080
    with pytest.raises(RuntimeError, match="--workers 1"):
        chat_app.check_single_worker(["uvicorn", "--workers", "4"], {})
    with pytest.raises(RuntimeError):
        chat_app.check_single_worker([], {"WEB_CONCURRENCY": "2"})
    chat_app.check_single_worker(["python", "-m", "chat.app", "--workers", "1"], {})


def test_app_start_refuses_several_workers(build, monkeypatch):
    b = build({})
    monkeypatch.setattr(sys, "argv", ["uvicorn", "chat.app:create_app", "--factory", "--workers", "2"])
    with pytest.raises(RuntimeError, match="jednym procesie"):
        with TestClient(b.client.app):
            pass


@pytest.mark.skipif(sys.platform == "win32", reason="flock tylko w Linuksie (obraz usługi)")
def test_second_process_on_the_same_volume_is_refused(tmp_path):
    first, second = chat_app.ProcessLock(tmp_path / "chat.lock"), chat_app.ProcessLock(tmp_path / "chat.lock")
    first.acquire()
    try:
        with pytest.raises(RuntimeError, match="Inny proces"):
            second.acquire()
    finally:
        first.release()
    second.acquire()
    second.release()


def test_dockerfile_starts_one_worker_of_chat_app_as_non_root():
    text = (REPO / "services" / "chat" / "Dockerfile").read_text(encoding="utf-8")
    cmd = json.loads(re.search(r"^CMD (\[.*\])$", text, re.MULTILINE).group(1))
    assert cmd[:3] == ["python", "-m", "chat.app"] and cmd[cmd.index("--workers") + 1] == "1"
    assert cmd[cmd.index("--port") + 1] == "8080" and "EXPOSE 8080" in text
    assert re.search(r"^USER chat$", text, re.MULTILINE) and "/api/health" in text
    assert chat_app.worker_count(cmd, {}) == 1                                         # to samo sprawdzenie co przy starcie


def test_web_port_matches_dockerfile_and_chat_url(cfg):
    """U7: web.port = port w CMD Dockerfile = port w produkcyjnym chat_url = port kontenera w docker-compose.test.yml."""
    text = (REPO / "services" / "chat" / "Dockerfile").read_text(encoding="utf-8")
    cmd = json.loads(re.search(r"^CMD (\[.*\])$", text, re.MULTILINE).group(1))
    port = cfg.web["port"]
    assert int(cmd[cmd.index("--port") + 1]) == port and f"127.0.0.1:{port}/api/health" in text
    assert int(cfg.web_urls()[1].rsplit(":", 1)[1]) == port
    services = yaml.safe_load((REPO / "docker-compose.test.yml").read_text(encoding="utf-8"))["services"]
    assert all(str(p).rsplit(":", 1)[1] == str(port) for p in services["chat"]["ports"])


def test_grafana_generator_uses_the_same_url_rule_as_config():
    """U8: grafana/generate.py sprawdza adresy tą samą regułą co chat.config (adres trafia do <iframe>)."""
    import importlib.util

    from chat import config as chat_config

    spec = importlib.util.spec_from_file_location("aip_grafana_generate_k6", REPO / "grafana" / "generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    assert generator.WEB_URL.pattern == chat_config._WEB_URL.pattern


def test_app_needs_basic_credentials_from_env(build):
    b = build({})
    with pytest.raises(RuntimeError, match="CHAT_BASIC_USER"):
        chat_app.create_app(b.service, env={"CHAT_BASIC_USER": "czat"})
    app = chat_app.create_app(b.service, env={"CHAT_BASIC_USER": "u", "CHAT_BASIC_PASSWORD": "p"})
    assert TestClient(app).get("/", headers=basic("u", "p")).status_code == 200


# --- config web (U4) ----------------------------------------------------------------------------------------------------------

def _load(raws, web):
    chat, devices, site = raws
    return load_config_dicts({**chat, "web": web}, devices, site)


def test_web_config_from_repo(cfg):
    assert cfg.web_urls() == ("http://jumo-ipc:3000", "http://jumo-ipc:8080")
    assert cfg.web_urls("aip_test") == ("http://jumo-ipc:13000", "http://jumo-ipc:18080")
    assert cfg.web["port"] == 8080 and cfg.web["state_dir"] == "/var/lib/chat"
    with pytest.raises(ConfigError, match="brak profilu"):
        cfg.web_urls("nieznany")
    for url in (*cfg.web_urls(), *cfg.web_urls("aip_test")):
        host = url.split("://", 1)[1].split(":")[0]
        assert host not in ("chat", "grafana", "grafana-chat", "localhost", "127.0.0.1"), url     # adres z przeglądarki (U4)


@pytest.mark.parametrize("change,match", [
    ({"grafana_url": "http://jumo-ipc:3000/d/x"}, "bez ścieżki"),
    ({"chat_url": "jumo-ipc:8080"}, "bez ścieżki"),
    ({"chat_url": "http://user:pw@jumo-ipc:8080"}, "bez ścieżki"),
    ({"chat_url": "http://jumo-ipc:99999"}, "port"),
    ({"chat_url": "http://jumo-ipc:3000"}, "tym samym adresem"),
    ({"state_dir": "var/lib/chat"}, "state_dir"),
    ({"state_dir": "/"}, "state_dir"),
    ({"plant_name": ""}, "plant_name"),
    ({"port": 70000}, "port"),
    ({"profiles": {"AIP": {"grafana_url": "http://a:1", "chat_url": "http://a:2"}}}, "profilu"),
    ({"profiles": {"t": {"grafana_url": "http://a:1", "chat_url": "http://a:1"}}}, "tym samym"),
    ({"profiles": {"t": {"grafana_url": "http://a:1", "chat_url": "http://a:2", "x": 1}}}, "x"),
    ({"extra": 1}, "extra"),
])
def test_web_config_is_validated(raws, change, match):
    web = {**raws[0]["web"], **change}
    with pytest.raises(ConfigError, match=match):
        _load(raws, web)


def test_web_section_is_required(raws):
    chat, devices, site = raws
    with pytest.raises(ConfigError):
        load_config_dicts({k: v for k, v in chat.items() if k != "web"}, devices, site)


# --- „Otwórz w Grafanie” (rozdz. 4 planu k0) --------------------------------------------------------------------------------

@pytest.mark.parametrize("call,uid", [
    (CALL_Q01, "aip-energia"),
    ({"tool": "energy_summary", "args": {"device": "all"}}, "aip-flota"),
    ({"tool": "energy_summary", "args": {"device": "all", "group_by": "shift"}}, "aip-koszty"),
    ({"tool": "ranking", "args": {"measure": "energy"}}, "aip-flota"),
    ({"tool": "ranking", "args": {"measure": "cost"}}, "aip-koszty"),
    ({"tool": "idle_off_hours", "args": {"device": "all"}}, "aip-koszty"),
    ({"tool": "energy_forecast", "args": {"device": "all"}}, "aip-koszty"),
    ({"tool": "device_status", "args": {"device": "all"}}, "aip-flota"),
    ({"tool": "device_status", "args": {"device": "sim_pump_p101"}}, "aip-pompa"),
    ({"tool": "device_status", "args": {"device": "sim_mieszalnik"}}, "aip-przeglad"),
    ({"tool": "events", "args": {"open_only": True}}, "aip-alarmy"),
    ({"tool": "pump_condition", "args": {"device": "sim_pump_p101"}}, "aip-pompa"),
    ({"tool": "data_quality", "args": {"device": "finder_7m24_1"}}, "aip-diagnostyka"),
    ({"tool": "measurement_stats", "args": {"device": "finder_7m24_1", "metric": "voltage"}}, "aip-jakosc"),
    ({"tool": "measurement_stats", "args": {"device": "finder_7m24_1", "metric": "current"}}, "aip-na-zywo"),
    ({"tool": "measurement_stats", "args": {"device": "finder_7m24_1", "metric": "active_power",
                                            "period": {"kind": "now"}}}, "aip-na-zywo"),
    ({"tool": "csv_report", "args": {"report": "events"}}, "aip-alarmy"),
    ({"tool": "sql", "args": {}}, None),
    ({"tool": "clarify", "args": {}}, None),
    (None, None),
])
def test_dashboard_for_tool(cfg, call, uid):
    assert links.dashboard_for(call, cfg.devices) == uid


def test_link_url_range_and_device_variable(cfg):
    day = samples.DAY
    ms = int(datetime.fromisoformat(day["from"]).timestamp() * 1000)
    assert links.url(GRAFANA, "aip-flota", day) == f"{GRAFANA}/d/aip-flota?from={ms}&to={ms + 86_400_000}"
    assert links.url(GRAFANA + "/", "aip-alarmy") == f"{GRAFANA}/d/aip-alarmy"
    assert links.url(GRAFANA, "aip-na-zywo", samples.NOW_P, "finder_7m24_1", cfg.devices).endswith(
        "?from=now-1h&to=now&var-device=finder_7m24_1")
    assert "var-device" not in links.url(GRAFANA, "aip-jakosc", day, "sim_pasteryzator", cfg.devices)   # tylko liczniki real
    assert "var-device" not in links.url(GRAFANA, "aip-energia", day, "sim_pump_p101", cfg.devices)     # pompa nie jest licznikiem
    assert links.url(GRAFANA, "aip-pompa", day, "sim_pump_p101", cfg.devices).endswith("&var-pump=sim_pump_p101")
    assert links.for_answer(GRAFANA, None, None, [{"uid": "aip-koszty", "title": "Koszty"}], cfg.devices) == [
        {"title": "Koszty", "url": f"{GRAFANA}/d/aip-koszty"}]


def test_link_map_matches_dashboards_in_repo():
    """Uid i nazwy zmiennych z links.DASHBOARDS istnieją w grafana/dashboards/*.json (inaczej link otworzy pusty pulpit)."""
    dashes = {}
    for p in (REPO / "grafana" / "dashboards").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        dashes[d["uid"]] = d
    for uid, meta in links.DASHBOARDS.items():
        assert uid in dashes, uid
        names = [v["name"] for v in dashes[uid]["templating"]["list"]]
        if meta.var:
            assert meta.var in names, (uid, meta.var, names)
    # Od k8 (commit B, 9.12) pulpit „Czat AI” (aip-czat) leży w tym samym katalogu – czat nie linkuje do samego siebie.
    assert set(links.DASHBOARDS) == set(dashes) - {"aip-czat"}


# --- scenariusz atrapy dla aip-test ---------------------------------------------------------------------------------------------

def test_fake_script_for_aip_test_is_valid(cfg):
    path = REPO / "tests" / "chat" / "fake_script.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    refs = cfg.device_refs()
    for q, call in raw["questions"].items():
        catalog.validate(call, refs)                                                   # to samo sprawdzenie co odpowiedź modelu
    assert set(cfg.suggestions) <= set(raw["questions"]), "każdy przycisk z przykładem ma odpowiedź atrapy"
    for q, sql in raw["sql"].items():
        assert raw["questions"][q] == {"tool": "sql", "args": {}}
        sqlpath.validate(sql, frozenset({"chat_devices"}))
    fake = load_fake(path)
    assert fake.name == "fake" and fake.choose_tool(cfg.suggestions[0], (), NOW).value == raw["questions"][cfg.suggestions[0]]


def test_fake_script_answers_suggestions_through_the_service(build, cfg):
    raw = yaml.safe_load((REPO / "tests" / "chat" / "fake_script.yaml").read_text(encoding="utf-8"))
    by_tool = {"energy_summary": samples.energy_summary(device="all"), "device_status": samples.status_all(),
               "pump_condition": samples.pump(), "events": samples.events(), "ranking": samples.ranking("cost", "zł"),
               "data_quality": samples.data_quality()}
    b = build(raw["questions"], result=lambda c: by_tool[c["tool"]])
    for q in cfg.suggestions:
        card = b.card(q)
        assert card["status"] in ("ok", "clarify"), (q, card)
        if card["status"] == "ok":
            assert card["links"] and card["links"][0]["url"].startswith(GRAFANA + "/d/aip-"), q


# --- druga linia: tylko baza, Ollama i Google ---------------------------------------------------------------------------------

NETWORK_MODULES = {"socket", "ssl", "http", "requests", "httpx", "urllib3", "aiohttp", "websocket", "websockets", "smtplib",
                   "ftplib", "telnetlib", "paramiko", "pymodbus", "paho", "asyncssh", "grpc"}
ALLOWED = {"urllib.request": {"llm/ollama.py", "llm/cloud.py"},                         # Ollama i Google (Gemini)
           "psycopg": {"db.py", "tools/base.py", "sqlpath.py"}}                        # baza (role tylko do odczytu + chat_log)


def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return out


def test_chat_code_opens_no_connections_except_db_ollama_google():
    seen: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        for mod in _imports(path):
            top = mod.split(".")[0]
            assert top not in NETWORK_MODULES, f"{rel}: import {mod}"
            for allowed, files in ALLOWED.items():
                if mod == allowed or mod.startswith(allowed + "."):
                    assert rel in files, f"{rel}: {mod} poza {sorted(files)}"
                    seen.setdefault(allowed, set()).add(rel)
    assert seen == ALLOWED                                                              # kontrola samego testu


def test_chat_image_has_no_modbus_or_mqtt():
    reqs = (REPO / "services" / "chat" / "requirements.txt").read_text(encoding="utf-8").lower()
    for name in ("pymodbus", "paho", "requests", "httpx", "aiohttp"):
        assert name not in reqs, name
    docker = (REPO / "services" / "chat" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY src /app/src" in docker and "collector" not in docker and "pymodbus" not in docker


def test_service_flow_makes_no_connection(build, egress):  # noqa: F811
    """Pytanie, dopytanie, CSV, stan okna – bez jednej próby połączenia (atrapa modelu i narzędzi; baza i Ollama poza testem)."""
    q = "Ile energii zużyto wczoraj?"
    b = build({Q01: CALL_Q01, q: {"tool": "energy_summary", "args": {"period": {"kind": "yesterday"}}}},
              result=lambda c: samples.energy_summary(group_by="day"))
    svc = b.service
    svc.status()
    job = svc.ask(SID, Q01)
    assert svc.job(SID, job.id)["card"]["csv"]["kind"] == "table"
    job = svc.ask(SID, q)
    choice = svc.job(SID, job.id)["card"]["choices"][0]["id"]
    assert svc.job(SID, svc.choose(SID, choice).id)["state"] == "done"
    svc.new_conversation(SID)
    assert egress == []


def test_chat_log_write_failure_logs_no_row_content(build, caplog):
    """Log kontenera (po powrocie (4)): błąd zapisu chat_log bez komunikatu bazy – CHECK cytuje cały wiersz (pytanie, treść)."""
    class CheckViolation(Exception):
        sqlstate = "23514"

    b = build({Q01: CALL_Q01})

    def failing(entry):
        raise CheckViolation(f"Failing row contains ({entry.question}, {entry.cloud_payload})")

    b.service._log_writer = failing
    caplog.set_level("DEBUG")
    assert b.card(Q01)["status"] == "ok"
    lines = [r.getMessage() for r in caplog.records if "chat_log" in r.getMessage()]
    assert lines and all(line == "chat_log: zapis nieudany (CheckViolation, SQLSTATE 23514)" for line in lines)
    assert Q01 not in caplog.text and "Failing row" not in caplog.text
