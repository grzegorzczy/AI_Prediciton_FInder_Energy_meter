"""k6 – WYMAGA BAZY (aip-test, tests/run-tests.sh): okno czatu z prawdziwymi narzędziami (rola app_chat), wpisami chat_log
(rola app_chat_log), ścieżką SQL (app_chat_sql) i wiekiem danych – na danych tests/chat/tooldata.py, zegar zamrożony (NOW).

Model – atrapa ze scenariusza tests/chat/fake_script.yaml (ta sama co usługa na aip-test, A3). Bez bazy: tests/chat/test_app.py.
"""
from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from chat import app as chat_app
from chat import chatlog, router
from chat.csvstore import CsvStore
from chat.dbconn import LockedConnection, data_age_query
from chat.llm.fake_script import load_fake
from chat.service import ChatService
from chat.tools import ToolContext, run
from dbtools import REPO, role_connect
from tooldata import NOW

GRAFANA = "http://jumo-ipc:13000"
SID = "sesja-db-0001"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"czat:haslo-db").decode()}


@pytest.fixture
def service(cfg, pg, role_passwords, tools_db, sql_config, tmp_path):
    name = tools_db[0]
    tools = LockedConnection("app_chat", {}, connect=lambda: _dict(role_connect(pg, name, "app_chat",
                                                                                role_passwords["app_chat"])))
    log_db = LockedConnection("app_chat_log", {}, connect=lambda: role_connect(pg, name, "app_chat_log",
                                                                                  role_passwords["app_chat_log"]))
    r = router.Router(cfg, load_fake(REPO / "tests" / "chat" / "fake_script.yaml"),
                      lambda call, now: tools.run(lambda conn: run(ToolContext(conn, cfg, now), call)), sql=sql_config)
    svc = ChatService(cfg, r, grafana_url=GRAFANA, csv_store=CsvStore(tmp_path / "csv", 7),
                      log_writer=lambda e: log_db.run(lambda conn: chatlog.write(conn, e)),
                      data_age=lambda now: tools.run(lambda conn: data_age_query(conn, now)), now=lambda: NOW, run_inline=True)
    return svc, tools_db[1]


def _dict(conn):
    from psycopg.rows import dict_row
    conn.row_factory = dict_row
    return conn


def _card(client, question):
    r = client.post("/api/ask", json={"session_id": SID, "question": question})
    assert r.status_code == 202, r.text
    j = client.get(f"/api/jobs/{r.json()['job_id']}", params={"session_id": SID}).json()
    assert j["state"] == "done", j
    return j["card"]


def test_suggestions_answer_from_db_and_are_logged(cfg, service):
    svc, admin = service
    client = TestClient(chat_app.create_app(svc, auth=("czat", "haslo-db"), grafana_url=GRAFANA), headers=AUTH)
    before = admin.execute("SELECT count(*) AS n FROM chat_log").fetchone()["n"]
    for q in cfg.suggestions:
        card = _card(client, q)
        assert card["status"] in ("ok", "clarify"), (q, card)
    after = admin.execute("SELECT count(*) AS n FROM chat_log").fetchone()["n"]
    assert after - before >= len(cfg.suggestions)                                     # każde pytanie ma wpis w chat_log
    assert client.get("/api/status").json()["data_age"]["seconds"] is not None


def test_long_table_csv_and_t10_report_from_db(service):
    svc, _ = service
    client = TestClient(chat_app.create_app(svc, auth=("czat", "haslo-db"), grafana_url=GRAFANA), headers=AUTH)
    card = _card(client, "Ile energii zużyła chłodnia w zeszłym miesiącu dzień po dniu?")
    assert card["status"] == "ok" and card["more_rows"] > 0 and card["csv"]["kind"] == "table"
    body = client.get("/" + card["csv"]["url"]).content.decode("utf-8")
    assert body.startswith("﻿") and len(body.strip().splitlines()) > 1 + len(card["rows"])      # reszta tabeli w CSV
    card = _card(client, "Przygotuj raport CSV zużycia dzień po dniu za zeszły miesiąc.")
    if card["status"] == "clarify":                                                   # urządzenie – przycisk „Wszystkie”
        pick = next(c for c in card["choices"] if c["label"] == "Wszystkie urządzenia")
        r = client.post("/api/clarify", json={"session_id": SID, "choice_id": pick["id"]})
        card = client.get(f"/api/jobs/{r.json()['job_id']}", params={"session_id": SID}).json()["card"]
    assert card["status"] == "ok" and card["csv"]["kind"] == "report"
    assert ";" in client.get("/" + card["csv"]["url"]).content.decode("utf-8").splitlines()[0]


def test_sql_question_from_fake_script_runs_read_only(service):
    svc, _ = service
    client = TestClient(chat_app.create_app(svc, auth=("czat", "haslo-db"), grafana_url=GRAFANA), headers=AUTH)
    card = _card(client, "Jakie urządzenia są zapisane w bazie?")
    assert card["status"] == "ok" and card["query_kind"] == "sql" and "chat_devices" in card["query"]
    assert card["confidence"] == "średnia" and card["rows"] and card["links"] == []
