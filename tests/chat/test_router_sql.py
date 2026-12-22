"""k5 (D5): ścieżka SQL w routerze bez bazy – wykonanie podmienione (sqlpath.execute), model z atrapy.

Jedna poprawka po błędzie, do modelu tylko komunikat walidatora / stały opis SQLSTATE, chat_log (ścieżka sql, pewność średnia,
treści wysłane do chmury), ranking z jednym urządzeniem → SQL (review k4 pkt 4), wspólny prefiks promptu (N4 a).
"""
from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal

import pytest

from chat import chatlog, prompt, render, router, sqlpath
from chat.llm.cloud import GeminiProvider
from chat.llm.fake import FakeProvider
from test_router import NOW, Tools, ask, assert_log_ok, cloud_cfg

Q18 = "Które 3 dni listopada miały najwyższy koszt energii pakowaczki?"
SQL_CALL = {"tool": "sql", "args": {}}
GOOD = ("SELECT local_day AS dzien, round(sum(cost_zl)::numeric, 2) AS koszt_zl FROM chat_energy_minute "
        "WHERE device_id = 'sim_pakowaczka' GROUP BY local_day ORDER BY koszt_zl DESC LIMIT 3")
BAD = "SELECT * FROM energy_state_1m"
VIEWS = sqlpath.Views("View chat_energy_minute: Energia na minutę\n- local_day date: Doba", frozenset({"chat_energy_minute"}))
RESULT = sqlpath.SqlResult(["dzien", "koszt_zl"], [(date(2026, 11, 3), Decimal("41.27")), (date(2026, 11, 4), Decimal("40.5")),
                                                   (date(2026, 11, 5), Decimal("39.99"))])


class Exec:
    """Atrapa sqlpath.execute: zapisuje zapytania, zwraca kolejne wyniki albo zgłasza zadane wyjątki."""

    def __init__(self, *results):
        self.results = list(results)
        self.sql: list[str] = []

    def __call__(self, connect, sql, timeout_s=5.0):
        self.sql.append(sql)
        value = self.results.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value


@pytest.fixture
def run(monkeypatch):
    def install(*results):
        ex = Exec(*results)
        monkeypatch.setattr(sqlpath, "execute", ex)
        return ex
    return install


def make(cfg, script, sql_script, **kw):
    fake = FakeProvider(script, sql_script)
    tools = Tools()
    r = router.Router(cfg, fake, tools, sql=sqlpath.SqlConfig(VIEWS, lambda: None), **kw)
    return r, fake, tools


def test_sql_answer_with_medium_confidence_and_query_shown(cfg, run):
    ex = run(RESULT)
    r, fake, tools = make(cfg, {Q18: SQL_CALL}, {Q18: GOOD})
    seen = []
    out, thread = ask(r, Q18, progress=seen.append)
    assert out.status == "ok" and not tools.calls and seen == [render.SQL_WAIT]
    assert ex.sql == [sqlpath.validate(GOOD, VIEWS.names)]
    text = out.answer.full_text()
    assert "Pewność: średnia" in text and "Zapytanie: SELECT local_day" in text and "41,27" in text and "3 wiersze" in text
    entry = out.log[-1]
    assert entry.path == "sql" and entry.confidence == "medium" and entry.tool_or_sql == ex.sql[0] and entry.result_rows == 3
    assert entry.tool_args == {"turn_id": entry.tool_args["turn_id"], "attempts": [{"sql": GOOD}]}
    sql_call = next(c for c in fake.calls if c["kind"] == "write_sql")
    assert sql_call["schema_text"] == sqlpath.sql_part(VIEWS.text) and sql_call["correction"] is None
    assert thread.exchanges[-1].call == {"tool": "sql", "args": {}}               # wątek: bez wyniku i bez zapytania
    assert_log_ok(out)


def test_validator_error_gets_one_correction_with_previous_query(cfg, run):
    ex = run(RESULT)
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, [BAD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "ok" and len(ex.sql) == 1                                 # odrzucone zapytanie nie poszło do bazy
    second = [c for c in fake.calls if c["kind"] == "write_sql"][1]
    assert second["correction"].startswith(f"Your previous query: {BAD}\n") and "energy_state_1m" in second["correction"]
    attempts = out.log[-1].tool_args["attempts"]
    assert attempts[0]["sql"] == BAD and attempts[0]["error"].startswith("walidator:") and attempts[1] == {"sql": GOOD}
    assert_log_ok(out)


def test_database_error_text_never_reaches_the_model(cfg, run):
    run(sqlpath.SqlFailed("42703", 'column "tajna_wartosc_123" does not exist'), RESULT)
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "ok"
    correction = [c for c in fake.calls if c["kind"] == "write_sql"][1]["correction"]
    assert "nieznana kolumna (SQLSTATE 42703)" in correction and "tajna" not in correction
    assert "tajna_wartosc_123" in out.log[-1].tool_args["attempts"][0]["error"]   # pełny tekst tylko w chat_log (lokalnie)


def test_second_failure_is_cannot_answer(cfg, run):
    ex = run()
    r, _, _ = make(cfg, {Q18: SQL_CALL}, [BAD, "SELECT pg_sleep(10) FROM chat_energy_minute"])
    out, thread = ask(r, Q18)
    assert out.status == "error" and render.SQL_CANNOT in out.answer.text and not ex.sql
    assert "Możesz zapytać na przykład" in out.answer.full_text() and not thread.exchanges
    entry = out.log[-1]
    assert entry.path == "sql" and len(entry.tool_args["attempts"]) == 2 and "pg_sleep" in entry.error
    assert_log_ok(out)


def test_timeout_twice_is_status_timeout(cfg, run):
    run(sqlpath.SqlFailed("57014", "canceling statement"), sqlpath.SqlFailed("57014", "canceling statement"))
    r, _, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "timeout" and "limit czasu" in out.answer.full_text()
    assert_log_ok(out)


def test_unreadable_model_answer_counts_as_the_one_correction(cfg, run):
    run(RESULT)
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, [{"tool": "energy_summary"}, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "ok" and out.log[-1].tool_args["attempts"][0]["sql"] is None


def test_forbidden_wording_in_alias_is_rejected(cfg, run):
    run(sqlpath.SqlResult(["przewidywanie awarii"], [(1,)]), RESULT)
    r, _, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "ok" and "przewidywanie" not in out.answer.full_text().lower()
    assert out.log[-1].tool_args["attempts"][0]["error"].startswith("odpowiedź odrzucona")


def test_forbidden_wording_with_underscore_is_rejected(cfg, run):
    run(sqlpath.SqlResult(["prognoza_awarii"], [(3,)]), RESULT)
    r, _, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "ok" and "awari" not in out.answer.full_text().lower()
    assert "prognoza" not in out.log[-1].tool_args["attempts"][0]["error"]           # fraza nie wraca też do modelu


def test_connection_error_ends_without_correction(cfg, run):
    run(sqlpath.SqlFailed("53300", "too many connections for role app_chat_sql"))
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "error" and render.SQL_CANNOT in out.answer.text and "za dużo jednoczesnych" in out.answer.full_text()
    assert len([c for c in fake.calls if c["kind"] == "write_sql"]) == 1
    assert_log_ok(out)


def test_unexpected_error_still_gives_answer_and_log(cfg, run):
    run(RuntimeError("nieoczekiwany"))
    r, _, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    assert out.status == "error" and out.log[-1].path == "sql" and "RuntimeError" in out.log[-1].error
    assert_log_ok(out)


def test_sql_disabled_without_config(cfg):
    fake = FakeProvider({Q18: SQL_CALL})
    r = router.Router(cfg, fake, Tools())
    out, _ = ask(r, Q18)
    assert out.status == "error" and router.SQL_NOT_READY in out.answer.text and out.log[-1].path == "sql"
    assert_log_ok(out)


# --- review k4 pkt 4: ranking jednego urządzenia → ścieżka SQL ------------------------------------------------------------------

def test_ranking_with_one_device_goes_to_sql(cfg, run):
    q = "Który dzień listopada był najdroższy dla pakowaczki?"
    ranking = {"tool": "ranking", "args": {"device": "sim_pakowaczka", "measure": "cost", "period": {"kind": "last_month"}}}
    run(RESULT)
    r, fake, tools = make(cfg, {q: ranking}, {q: GOOD})
    out, _ = ask(r, q)
    assert out.status == "ok" and out.call == SQL_CALL and not tools.calls
    assert [c["kind"] for c in fake.calls] == ["choose_tool", "write_sql"]          # bez ponownej próby wyboru narzędzia
    assert out.log[-1].tool_args["routed_from"] == "ranking" and out.log[-1].tool_args["device"] == "sim_pakowaczka"


# --- E6 po powrocie: ranking dni / godzin jednego urządzenia → ścieżka SQL, cokolwiek wybrał model (Q18) ------------------------

Q18 = "Które 3 dni listopada miały najwyższy koszt energii pakowaczki?"
NOV = {"kind": "month", "date": "2026-11"}


@pytest.mark.parametrize("picked", [
    {"tool": "energy_summary", "args": {"device": "sim_pakowaczka", "group_by": "day", "period": NOV}},      # Z8: wybór modelu
    {"tool": "energy_summary", "args": {"device": "all", "period": NOV}},
    {"tool": "csv_report", "args": {"report": "energy_daily", "device": "sim_pakowaczka", "period": NOV}},
    {"tool": "energy_summary", "args": {"device": "sim_pakowaczka", "period": {"kind": "no_such_kind"}}},     # błędne wywołanie
])
def test_time_ranking_of_one_device_goes_to_sql_whatever_tool_the_model_picked(cfg, run, picked):
    run(RESULT)
    r, fake, tools = make(cfg, {Q18: picked}, {Q18: GOOD})
    out, _ = ask(r, Q18)
    assert out.status == "ok" and out.call == SQL_CALL and not tools.calls
    assert [c["kind"] for c in fake.calls] == ["choose_tool", "write_sql"]          # bez ponownej próby wyboru narzędzia
    assert out.log[-1].tool_args["routed_from"] == "time_ranking" and out.log[-1].tool_args["device"] == "sim_pakowaczka"
    assert out.answer.confidence == "średnia"


def test_time_ranking_keeps_the_model_choice_of_sql_without_a_routing_note(cfg, run):
    run(RESULT)
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, {Q18: GOOD})
    out, _ = ask(r, Q18)
    assert out.status == "ok" and "routed_from" not in out.log[-1].tool_args


@pytest.mark.parametrize("q, picked", [
    # żadne urządzenie nazwane i bez słowa zbiorczego – dopytanie jak dotąd, nie SQL
    ("Które 3 dni listopada miały najwyższy koszt energii?",
     {"tool": "energy_summary", "args": {"device": "all", "group_by": "day", "period": NOV}}),
    # dwa urządzenia → dopytanie przez kod, nie SQL
    ("Które 3 dni listopada miały najwyższy koszt energii pakowaczki i chłodni?",
     {"tool": "energy_summary", "args": {"device": "sim_pakowaczka", "group_by": "day", "period": NOV}}),
    # nie ranking dni: zwykłe pytanie o jedno urządzenie, chwila maksimum
    ("Ile energii zużyła pakowaczka w listopadzie, dzień po dniu?",
     {"tool": "energy_summary", "args": {"device": "sim_pakowaczka", "group_by": "day", "period": NOV}}),
    ("O której godzinie wczoraj moc pakowaczki była najwyższa?",
     {"tool": "measurement_stats", "args": {"device": "sim_pakowaczka", "metric": "active_power", "agg": "max",
                                            "period": {"kind": "yesterday"}}}),
])
def test_questions_outside_the_time_ranking_rule_stay_out_of_sql(cfg, run, q, picked):
    r, fake, _ = make(cfg, {q: picked}, {})
    ask(r, q)
    assert "write_sql" not in [c["kind"] for c in fake.calls]


# --- E6 poprawki 1 (review nocy 21.12 pkt 2a): ranking dni / godzin całego zakładu → SQL ------------------------------------------

@pytest.mark.parametrize("q, picked", [
    ("Które 3 dni listopada miały najwyższy koszt energii wszystkich maszyn?",
     {"tool": "energy_summary", "args": {"device": "all", "group_by": "day", "period": NOV}}),
    ("Jaki dzień października był najtańszy dla całego zakładu?",
     {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "month", "date": "2026-10"}, "compare": "previous"}}),
    ("Podaj 4 dni z najwyższym zużyciem wszystkich urządzeń w listopadzie",
     {"tool": "ranking", "args": {"measure": "energy", "period": NOV}}),
    ("W których godzinach wczoraj zakład pobierał najwięcej energii?",
     {"tool": "energy_summary", "args": {"device": "all", "group_by": "hour", "period": {"kind": "yesterday"}}}),
    ("Które dni listopada były najdroższe łącznie dla wszystkich maszyn?",
     {"tool": "csv_report", "args": {"report": "energy_daily", "device": "all", "period": NOV}}),
])
def test_time_ranking_of_the_whole_plant_goes_to_sql(cfg, run, q, picked):
    run(RESULT)
    r, fake, tools = make(cfg, {q: picked}, {q: GOOD})
    out, _ = ask(r, q)
    assert out.status == "ok" and out.call == SQL_CALL and not tools.calls
    assert [c["kind"] for c in fake.calls] == ["choose_tool", "write_sql"]
    assert out.log[-1].tool_args["routed_from"] == "time_ranking" and out.log[-1].tool_args["device"] == "all"


@pytest.mark.parametrize("q, picked", [
    # T2: która maszyna – porównanie urządzeń, nie ranking dni
    ("Która maszyna zużyła najwięcej energii w listopadzie?", {"tool": "ranking", "args": {"measure": "energy", "period": NOV}}),
    ("Które maszyny miały najdroższy dzień w listopadzie?",                                     # review e6-poprawki-1, 3
     {"tool": "ranking", "args": {"device": "all", "measure": "cost", "period": NOV}}),
    ("Które maszyny kosztowały najwięcej w zeszłym tygodniu?",
     {"tool": "ranking", "args": {"device": "all", "measure": "cost", "period": {"kind": "last_week"}}}),
    # T5 / T8: chwila maksimum
    ("Kiedy wczoraj zakład pobierał najwięcej mocy?",
     {"tool": "measurement_stats", "args": {"device": "sim_pakowaczka", "metric": "active_power", "agg": "max",
                                            "period": {"kind": "yesterday"}}}),
    ("O której godzinie wczoraj pobór wszystkich maszyn był najwyższy?",
     {"tool": "energy_summary", "args": {"device": "all", "group_by": "hour", "period": {"kind": "yesterday"}}}),
    # nazwane urządzenie obok „wszystkie” – bez zgadywania
    ("Który dzień listopada był najdroższy dla pakowaczki i dla wszystkich maszyn?",
     {"tool": "energy_summary", "args": {"device": "all", "group_by": "day", "period": NOV}}),
    # okres, nie ranking: „ostatnie 7 dni”
    ("Ile zużyły wszystkie maszyny w ostatnich 7 dniach?",
     {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "last_n_days", "n": 7}}}),
])
def test_whole_plant_questions_outside_the_time_ranking_rule_stay_out_of_sql(cfg, run, q, picked):
    r, fake, _ = make(cfg, {q: picked}, {})
    ask(r, q)
    assert "write_sql" not in [c["kind"] for c in fake.calls]


def test_time_ranking_without_sql_path_keeps_the_model_choice(cfg):
    """Review 11.12: gdy ścieżka SQL jest wyłączona, reguła nie odbiera odpowiedzi narzędzia (tabela dobowa)."""
    picked = {"tool": "energy_summary", "args": {"device": "sim_pakowaczka", "group_by": "day", "period": NOV}}
    fake, tools = FakeProvider({Q18: picked}, {}), Tools()
    r = router.Router(cfg, fake, tools)
    out, _ = ask(r, Q18)
    assert out.status == "ok" and tools.calls and tools.calls[0]["tool"] == "energy_summary"
    assert [c["kind"] for c in fake.calls] == ["choose_tool"]


@pytest.mark.parametrize("picked", [
    {"tool": "clarify", "args": {"question": "O który okres chodzi?", "options": ["listopad", "grudzień"]}},
    {"tool": "out_of_scope", "args": {"reason": "off_topic"}},
])
def test_time_ranking_does_not_override_clarify_or_refusal(cfg, run, picked):
    r, fake, _ = make(cfg, {Q18: picked}, {})
    out, _ = ask(r, Q18)
    assert out.status in ("clarify", "refused") and "write_sql" not in [c["kind"] for c in fake.calls]


@pytest.mark.parametrize("device", ["all", None, "nie_ma_takiego"])
def test_ranking_without_one_known_device_stays_out_of_sql(cfg, run, device):
    q = "Które maszyny kosztowały najwięcej w listopadzie?"
    args = {"measure": "cost", "period": {"kind": "last_month"}}
    if device is not None:
        args["device"] = device
    r, fake, _ = make(cfg, {q: {"tool": "ranking", "args": args}}, {})
    ask(r, q)
    assert "write_sql" not in [c["kind"] for c in fake.calls]


# --- chmura: zasada 5 – wszystkie treści w chat_log, poprawka bez poprzedniego zapytania --------------------------------------

class SeqStub:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.bodies: list[dict] = []

    def __call__(self, request, timeout):
        self.bodies.append(json.loads(request.data))
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(self.replies.pop(0))}]}}],
                "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 20}}
        return io.BytesIO(json.dumps(body).encode())


def test_cloud_sql_path_logs_every_payload_and_sends_no_previous_query(cfg, run):
    c = cloud_cfg(cfg)
    stub = SeqStub(SQL_CALL, {"sql": BAD}, {"sql": GOOD})

    def factory(choice):
        return GeminiProvider(c.cloud, prompt.router_prefix(c), model=c.cloud["models"][0]["id"],
                              env={c.cloud["api_key_env"]: "k"}, base_url="http://127.0.0.1:9/v1beta", opener=stub)
    run(RESULT)
    r = router.Router(c, FakeProvider({}), Tools(), cloud_factory=factory, sql=sqlpath.SqlConfig(VIEWS, lambda: None))
    out, _ = ask(r, Q18, use_cloud=True, cloud_choice="auto")
    assert out.status == "ok" and len(stub.bodies) == 3
    entry = out.log[-1]
    # review k5 p. 2: jeden wiersz chat_log = jedno wysłanie (router w wierszu odpowiedzi, każda próba SQL osobno)
    assert [e.cloud_payload for e in out.log] == [stub.bodies[1], stub.bodies[2], stub.bodies[0]]
    first, second = out.log[:2]
    tid = entry.tool_args["turn_id"]
    assert first.tool_args == {"turn_id": tid, "attempt": 1} and second.tool_args == {"turn_id": tid, "attempt": 2}
    assert first.status == "error" and first.error.startswith("walidator:") and first.tool_or_sql == BAD
    assert second.status == "ok" and second.error is None and second.tool_or_sql == GOOD
    assert all(e.provider == "gemini" and e.model == c.cloud["models"][0]["id"] and e.path == "sql" for e in out.log)
    assert all((e.prompt_tokens, e.output_tokens) == (900, 20) for e in out.log)      # tokeny tego jednego wysłania
    assert first.answer is None and entry.answer
    correction = json.dumps(stub.bodies[2], ensure_ascii=False)
    assert "Your previous query: " not in correction and BAD not in correction          # bez poprzedniego zapytania,
    assert "energy_state_1m" in correction                                              # sam komunikat walidatora
    for needle in ("41,27", "41.27", "2026-11-03"):                                       # wynik nie wraca do chmury
        assert needle not in json.dumps(stub.bodies, ensure_ascii=False)
    assert [a["model"] for a in entry.tool_args["attempts"]] == [c.cloud["models"][0]["id"]] * 2   # model każdej próby
    for e in out.log:
        chatlog.check(e)


def test_cloud_connection_error_still_logs_every_payload(cfg, monkeypatch):
    """review k5 B2: błąd połączenia z bazą po wysłaniu do chmury – odpowiedź i wpis chat_log z treścią (zasada 5)."""
    c = cloud_cfg(cfg)
    stub = SeqStub(SQL_CALL, {"sql": GOOD})

    def factory(choice):
        return GeminiProvider(c.cloud, prompt.router_prefix(c), model=c.cloud["models"][0]["id"],
                              env={c.cloud["api_key_env"]: "k"}, base_url="http://127.0.0.1:9/v1beta", opener=stub)

    class OperationalError(Exception):            # jak psycopg.OperationalError przy braku połączenia (bez SQLSTATE)
        __module__ = "psycopg"

    def connect():
        raise OperationalError("connection refused")
    r = router.Router(c, FakeProvider({}), Tools(), cloud_factory=factory, sql=sqlpath.SqlConfig(VIEWS, connect))
    out, _ = ask(r, Q18, use_cloud=True, cloud_choice="auto")
    assert out.status == "error" and "brak połączenia z bazą" in out.answer.full_text() and len(stub.bodies) == 2
    assert [e.cloud_payload for e in out.log] == [stub.bodies[1], stub.bodies[0]]
    send = out.log[0]
    assert send.status == "error" and "brak połączenia z bazą" in send.error and "connection refused" in send.error
    assert send.tool_args == {"turn_id": out.log[-1].tool_args["turn_id"], "attempt": 1}
    for e in out.log:
        chatlog.check(e)


def test_cloud_quota_attempts_on_router_and_sql_steps_share_the_turn(cfg, run):
    """Tryb „Automatycznie”: próby 429 przed odpowiedzią (krok routera i krok SQL) to też wysłania – własne wiersze z tym
    samym turn_id; próba 429 w kroku SQL ma numer próby."""
    from chat.llm.base import FailedAttempt, LLMProvider, LLMReply

    class Cloud(LLMProvider):
        name, is_cloud, model = "gemini", True, "gemini-b"

        def choose_tool(self, question, history, now):
            return LLMReply(SQL_CALL, "gemini", "gemini-b", {"r": 1}, 900, 20,
                            (FailedAttempt("gemini-a", "429 a", {"r": 0}),))

        def write_sql(self, question, schema_text, now, *, correction=None):
            return LLMReply(GOOD, "gemini", "gemini-b", {"s": 1}, 950, 30, (FailedAttempt("gemini-a", "429 a", {"s": 0}),))

    run(RESULT)
    r = router.Router(cloud_cfg(cfg), FakeProvider({}), Tools(), cloud_factory=lambda choice: Cloud(),
                      sql=sqlpath.SqlConfig(VIEWS, lambda: None))
    out, _ = ask(r, Q18, use_cloud=True, cloud_choice="auto")
    assert out.status == "ok"
    assert [e.cloud_payload for e in out.log] == [{"r": 0}, {"s": 0}, {"s": 1}, {"r": 1}]
    tid = out.log[-1].tool_args["turn_id"]
    assert [e.tool_args for e in out.log[:3]] == [{"turn_id": tid}, {"turn_id": tid, "attempt": 1},
                                                  {"turn_id": tid, "attempt": 1}]
    assert [e.status for e in out.log] == ["error", "error", "ok", "ok"]
    assert [e.model for e in out.log] == ["gemini-a", "gemini-a", "gemini-b", "gemini-b"]
    for e in out.log:
        chatlog.check(e)


def test_local_sql_path_is_one_row_with_turn_id_and_both_calls_tokens(cfg, run):
    run(RESULT)
    r, _, _ = make(cfg, {Q18: SQL_CALL}, {Q18: GOOD})
    out, _ = ask(r, Q18)
    assert out.status == "ok" and len(out.log) == 1
    entry = out.log[0]
    assert entry.cloud_payload is None and len(entry.tool_args["turn_id"]) == 16


def test_database_error_text_in_chat_log_is_cut_to_500_chars(cfg, run):
    """review k5 p. 3: pełny tekst błędu bazy zostaje lokalnie w chat_log, przycięty do 500 znaków; do modelu nie idzie."""
    long = "column \"x\" does not exist " + "y" * 900
    assert len(sqlpath.SqlFailed("42703", long).detail) == sqlpath.DETAIL_MAX == 500
    run(sqlpath.SqlFailed("42703", long), RESULT)
    r, fake, _ = make(cfg, {Q18: SQL_CALL}, [GOOD, GOOD])
    out, _ = ask(r, Q18)
    err = out.log[-1].tool_args["attempts"][0]["error"]
    assert err.endswith(long[:500]) and long[:501] not in err
    assert "does not exist" not in json.dumps(fake.calls, ensure_ascii=False, default=str)


# --- N4 (a): wspólny prefiks promptu routera i SQL (model lokalny) ------------------------------------------------------------

def _ollama(cfg):
    from chat.llm.ollama import OllamaProvider
    return OllamaProvider({**cfg.llm, "ollama_url": "http://127.0.0.1:9"}, prompt.router_prefix(cfg),
                          lambda q, h, now: prompt.router_suffix(cfg, q, h, now), timeout_s=1)


NOW_LINE = "\nNow: "


def _rendered(body: dict) -> str:
    return "".join(m["content"] for m in body["messages"])


def test_sql_prompt_starts_with_router_prefix_byte_for_byte(cfg):
    p = _ollama(cfg)
    tool = p.tool_body(Q18, (), NOW)
    sql = p.sql_body(Q18, sqlpath.sql_part(VIEWS.text), NOW)
    assert sql["messages"][0] == tool["messages"][0] == {"role": "system", "content": prompt.router_prefix(cfg)}
    user = sql["messages"][1]["content"]
    assert user.index("SQL rules:") < user.index("Views:") < user.index(NOW_LINE) < user.index(f"Question: {Q18}")
    assert _rendered(sql).startswith(prompt.router_prefix(cfg))


def test_sql_prompt_in_different_minutes_shares_everything_before_now(cfg):
    from datetime import timedelta
    p = _ollama(cfg)
    schema = sqlpath.sql_part(VIEWS.text)
    a = _rendered(p.sql_body(Q18, schema, NOW))
    b = _rendered(p.sql_body("Inne pytanie?", schema, NOW + timedelta(minutes=7)))
    cut = a.index(NOW_LINE)                       # linia „teraz” (reguły SQL też wspominają „Now:”)
    assert a[:cut] == b[:cut] and b.index(NOW_LINE) == cut and a[cut:] != b[cut:]


def test_router_prompt_has_now_after_history(cfg):
    from chat.llm.base import Exchange
    p = _ollama(cfg)
    hist = (Exchange("Ile energii zużył wczoraj pasteryzator?",
                     {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}),)
    user = p.tool_body("A przedwczoraj?", hist, NOW)["messages"][1]["content"]
    assert user.index("Ile energii zużył wczoraj pasteryzator?") < user.index("Now: ") < user.index("A przedwczoraj?")


def test_correction_is_after_the_question(cfg):
    p = _ollama(cfg)
    user = p.sql_body(Q18, "S", NOW, "Your previous query was rejected: x.")["messages"][1]["content"]
    assert user.endswith(f"Question: {Q18}\nYour previous query was rejected: x.")



@pytest.mark.parametrize("q, first, last", [
    (Q18, "2026-11-01", "2026-11-30"),
    ("W które dni tygodnia w listopadzie mieszalnik zużywał średnio najwięcej energii?", "2026-11-01", "2026-11-30"),
    ("Ile kosztowała energia pakowaczki wczoraj w porównaniu z najdroższym dniem?", "2026-12-01", "2026-12-01"),
])
def test_sql_question_gets_dates_of_the_period_named(cfg, run, q, first, last):
    """Pomiar k5: gemma3:4b pisała rok 2023 mimo „Now:” – kod podaje daty okresu z pytania (za pytaniem, poza prefiksem)."""
    run(RESULT)
    r, fake, _ = make(cfg, {q: SQL_CALL}, {q: GOOD})
    out, _ = ask(r, q)
    asked = next(c for c in fake.calls if c["kind"] == "write_sql")["question"]
    assert asked.startswith(q + "\n") and f"local_day from {first} to {last} inclusive" in asked
    assert out.status == "ok"


def test_sql_question_without_period_has_no_hint(cfg, run):
    q = "Która maszyna ma najwięcej zdarzeń w historii?"
    run(RESULT)
    r, fake, _ = make(cfg, {q: SQL_CALL}, {q: GOOD})
    ask(r, q)
    assert next(c for c in fake.calls if c["kind"] == "write_sql")["question"] == q
