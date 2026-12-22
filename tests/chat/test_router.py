"""k4: router na atrapie modelu i atrapie narzędzi (bez bazy) – D1, D4, zasada 5 w historii wątku, katalog odpowiedzi."""
from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import samples
from chat import catalog, chatlog, prompt, router
from chat.errors import PeriodTooLong
from chat.llm.base import Exchange, InvalidModelOutput, ProviderError
from chat.llm.cloud import GeminiProvider
from chat.llm.fake import FakeProvider
from chat.render import NBSP

TZ = ZoneInfo("Europe/Warsaw")
NOW = datetime(2026, 12, 2, 10, 17, 30, tzinfo=TZ)
Q01 = "Ile energii zużył wczoraj pasteryzator?"
CALL_Q01 = {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}


class Tools:
    """Atrapa narzędzi: zapisuje wywołania i zwraca wynik z samples (albo zgłasza zadany wyjątek)."""

    def __init__(self, result=None):
        self.calls: list[dict] = []
        self.result = result

    def __call__(self, call, now):
        self.calls.append(call)
        if isinstance(self.result, BaseException):
            raise self.result
        if callable(self.result):
            return self.result(call)
        return self.result or samples.energy_summary(device=call["args"].get("device") or "sim_pasteryzator")


def make(cfg, script, result=None, **kw):
    tools = Tools(result)
    fake = FakeProvider(script)
    return router.Router(cfg, fake, tools, **kw), fake, tools


def ask(r, question, thread=None, **kw):
    thread = thread if thread is not None else r.new_thread()
    return r.ask(question, thread, kw.pop("now", NOW), session_id="s1", **kw), thread


def assert_log_ok(out):
    for entry in out.log:
        chatlog.check(entry)                                         # te same reguły co CHECK w bazie (021)


# --- prompt ---------------------------------------------------------------------------------------------------------------------

def test_prefix_is_config_only_and_has_catalog_devices_examples_and_c7(cfg):
    p = prompt.router_prefix(cfg)
    assert p == prompt.router_prefix(cfg)
    assert "2026" not in p and "Now:" not in p                         # „teraz” tylko w końcówce (pamięć prefiksu)
    for d in cfg.devices:
        assert d in p
    assert "Pompa P-101" in p and "SIMULATION" in p and cfg.examples[0]["question"] in p
    assert '"w ostatnim miesiącu", "przez ostatni miesiąc" = last_n_days n=30' in p     # C7
    assert '"w zeszłym / poprzednim miesiącu" = last_month' in p


def test_suffix_order_history_hints_now_question(cfg):
    h = (Exchange(Q01, CALL_Q01),)
    s = prompt.router_suffix(cfg, "A dla mieszalnika?", h, NOW)
    lines = s.splitlines()
    assert lines[0] == f"Earlier question: {Q01}" and lines[1].startswith("Earlier call: {")
    assert lines[2] == "Devices named in the question: sim_mieszalnik (Mieszalnik)"
    assert lines[3].startswith("Now: 2026-12-02 10:17 (Wednesday") and lines[4] == "Question: A dla mieszalnika?"


def test_history_entry_has_no_room_for_results(cfg):
    with pytest.raises(ValueError):
        prompt.router_suffix(cfg, "A?", (Exchange(Q01, {**CALL_Q01, "result": {"energy_kwh": 1}}),), NOW)


# --- pytanie → narzędzie → szablon ----------------------------------------------------------------------------------------------

def test_q01_answer_and_chat_log(cfg):
    r, fake, tools = make(cfg, {Q01: CALL_Q01})
    out, thread = ask(r, Q01)
    assert out.status == "ok" and tools.calls[0]["args"]["device"] == "sim_pasteryzator"
    assert "kWh" in out.answer.text and "(SYMULACJA)" in out.answer.full_text()
    (entry,) = out.log
    assert entry.provider == "fake" and entry.path == "tool" and entry.tool_or_sql == "energy_summary"
    assert entry.confidence == "high" and entry.result_rows == 0 and entry.cloud_payload is None
    assert entry.period_from == datetime(2026, 12, 1, tzinfo=TZ) and entry.answer == out.answer.full_text()
    assert_log_ok(out)
    assert thread.exchanges == [Exchange(Q01, {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                                 "period": {"kind": "yesterday"}}})]


def test_thread_follow_ups_use_history(cfg):
    r3 = {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "days_ago", "n": 2}}}
    mix = {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": {"kind": "days_ago", "n": 2}}}
    r, fake, tools = make(cfg, {Q01: CALL_Q01, "A przedwczoraj?": r3, "a dla mieszalnika?": mix})
    _, thread = ask(r, Q01)
    out, _ = ask(r, "A przedwczoraj?", thread)
    assert out.status == "ok" and fake.calls[1]["history"][0].question == Q01      # urządzenie z poprzedniego wywołania
    out, _ = ask(r, "a dla mieszalnika?", thread)
    assert out.status == "ok" and tools.calls[-1]["args"]["device"] == "sim_mieszalnik"
    assert len(fake.calls[2]["history"]) == 2


def test_thread_keeps_n_exchanges_and_expires_after_idle(cfg):
    r, fake, _ = make(cfg, lambda q, h, now: CALL_Q01)
    thread = r.new_thread()
    for _ in range(cfg.thread["max_exchanges"] + 2):
        ask(r, Q01, thread)
    assert len(thread.exchanges) == cfg.thread["max_exchanges"]
    ask(r, Q01, thread, now=NOW + timedelta(minutes=cfg.thread["idle_timeout_min"] + 1))
    assert fake.calls[-1]["history"] == ()


# --- ponowna próba ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [{"tool": "nieznane", "args": {}}, "to nie jest obiekt",
                                 {"tool": "energy_summary", "args": {"device": "sim_nie_ma"}},
                                 InvalidModelOutput("Model zwrócił tekst, który nie jest poprawnym JSON.")])
def test_one_retry_then_answer(cfg, bad):
    r, fake, _ = make(cfg, [bad, CALL_Q01])
    out, _ = ask(r, Q01)
    assert out.status == "ok" and len(fake.calls) == 2
    assert "Your previous answer was rejected" in fake.calls[1]["question"]


def assert_rephrase(cfg, out):
    """E6 poprawki 1 (review nocy 21.12 pkt 2b): dopytanie z przykładami, nie komunikat o błędzie."""
    assert out.status == "clarify" and out.answer.text == router.REPHRASE
    assert [c.label for c in out.choices] == list(cfg.suggestions[:3])
    assert all(c.question == c.label and c.call is None for c in out.choices)    # przycisk = zwykłe pytanie (ask)
    assert out.log[-1].status == "clarify" and out.log[-1].error
    assert "błąd" not in out.answer.full_text().lower()


def test_two_bad_answers_give_a_rephrase_question_with_examples(cfg):
    r, fake, tools = make(cfg, [{"tool": "nieznane"}, {"tool": "nieznane"}])
    out, _ = ask(r, Q01)
    assert len(fake.calls) == 2 and not tools.calls
    assert_rephrase(cfg, out)
    assert out.log[-1].error.startswith("wywołanie odrzucone:")
    assert_log_ok(out)


def test_value_outside_the_catalog_twice_gives_a_rephrase_question(cfg):
    """Diagnoza N27: model dwa razy podał stan spoza listy (run / idle / off) – dopytanie, w chat_log powód odrzucenia."""
    q = "Jak długo pompa była w stanie alarmu drgań w tym tygodniu?"
    bad = {"tool": "state_periods", "args": {"device": "sim_pump_p101", "state": "vibration_alarm",
                                             "period": {"kind": "this_week"}}}
    r, fake, tools = make(cfg, [bad, bad])
    out, _ = ask(r, q)
    assert len(fake.calls) == 2 and not tools.calls
    assert_rephrase(cfg, out)
    assert "vibration_alarm" in out.log[-1].error
    assert_log_ok(out)


def test_two_unreadable_answers_give_a_rephrase_question(cfg):
    bad = InvalidModelOutput("nieczytelne")
    r, fake, _ = make(cfg, [bad, InvalidModelOutput("nieczytelne")])
    out, _ = ask(r, Q01)
    assert len(fake.calls) == 2
    assert_rephrase(cfg, out)
    assert_log_ok(out)


def test_unreadable_cloud_answer_gives_a_rephrase_question(cfg):
    """Review e6-poprawki-1, 2: nieczytelny JSON z chmury – dopytanie jak u modelu lokalnego, treść wysłana w chat_log."""
    class RawStub(GeminiStub):
        def __call__(self, request, timeout):
            self.bodies.append(json.loads(request.data))
            body = {"candidates": [{"content": {"parts": [{"text": "to nie jest JSON {"}]}}]}
            return io.BytesIO(json.dumps(body).encode())

    c = cloud_cfg(cfg)
    stub = RawStub(None)
    r, _, tools = make(c, [], cloud_factory=gemini_factory(c, stub))
    out, _ = ask(r, Q01, use_cloud=True)
    assert out.status == "clarify" and out.answer.text == router.REPHRASE and not tools.calls
    assert out.log[-1].cloud_payload == stub.bodies[0] and "nie da się odczytać" in out.log[-1].error
    assert_log_ok(out)


def test_provider_failure_is_still_an_error(cfg):
    r, fake, _ = make(cfg, [ProviderError("Model lokalny nie odpowiada.")])
    out, _ = ask(r, Q01)
    assert out.status == "error" and out.log[-1].status == "error" and not out.choices


# --- E6 poprawki 1, pkt 2c: prognoza z okresem w przeszłości → podsumowanie zużycia ---------------------------------------------

FORECAST = {"tool": "energy_forecast", "args": {"device": "all", "month": "current"}}


@pytest.mark.parametrize("q, period", [
    ("Ile energii zużył cały zakład w 2025 roku?", {"kind": "year", "date": "2025"}),
    ("Ile kosztowała energia wszystkich maszyn w październiku?", {"kind": "month", "date": "2026-10"}),
    ("Ile energii zużyły wczoraj wszystkie maszyny?", {"kind": "yesterday"}),
    ("Jaki był koszt energii zakładu 5 listopada?", {"kind": "day", "date": "2026-11-05"}),
    ("Ile energii zużył zakład w ostatnich 30 dniach?", {"kind": "last_n_days", "n": 30}),
])
def test_forecast_for_a_past_period_becomes_energy_summary(cfg, q, period):
    r, fake, tools = make(cfg, [FORECAST])
    out, _ = ask(r, q)
    assert out.status == "ok" and len(tools.calls) == 1
    assert tools.calls[0]["tool"] == "energy_summary" and tools.calls[0]["args"]["period"] == period
    assert tools.calls[0]["args"]["device"] == "all"
    assert out.log[-1].tool_args["replaced_from"] == "energy_forecast" and out.log[-1].tool_or_sql == "energy_summary"
    assert_log_ok(out)


@pytest.mark.parametrize("q", [
    "Ile energii zużyjemy do końca miesiąca?",
    "Jaki będzie koszt energii w grudniu?",
    "Ile kosztuje energia w grudniu?",                         # bieżący miesiąc (NOW = 2.12.2026)
    "Ile wyniesie koszt energii w przyszłym miesiącu?",
    "Ile energii zużył zakład w tym miesiącu?",
    "Ile zakład zapłaci za energię w tym roku?",
    "Jaka jest prognoza zużycia na styczeń?",
    # review e6-poprawki-1, 1: nazwa następnego miesiąca bez roku (NOW = grudzień) i słowa oczekiwania
    "Spodziewane zużycie zakładu w styczniu?",
    "Ile wyjdzie za prąd w styczniu?",
    "Ile energii zużył zakład w styczniu?",
    "Czy w styczniu przekroczymy budżet energii?",
    "Ile energii zużył zakład w 2026 roku?",                   # bieżący rok – jak „w tym roku”
])
def test_forecast_questions_keep_the_forecast(cfg, q):
    r, fake, tools = make(cfg, [FORECAST], result=samples.forecast())
    ask(r, q)
    assert tools.calls and tools.calls[0]["tool"] == "energy_forecast"


def test_forecast_follow_up_in_a_thread_keeps_the_forecast(cfg):
    first = {"tool": "energy_forecast", "args": {"device": "all", "month": "current"}}
    r, fake, tools = make(cfg, [first, {"tool": "energy_forecast", "args": {"device": "all", "month": "next"}}],
                          result=samples.forecast())
    _, thread = ask(r, "Ile energii zużyjemy do końca miesiąca?")
    ask(r, "A w październiku?", thread)                         # pytanie w wątku prognozy – bez zamiany
    assert [c["tool"] for c in tools.calls] == ["energy_forecast", "energy_forecast"]


def test_named_month_with_a_year_is_a_past_period(cfg):
    r, fake, tools = make(cfg, [FORECAST])
    ask(r, "Ile energii zużył zakład w styczniu 2026?")
    assert tools.calls[0]["tool"] == "energy_summary" and tools.calls[0]["args"]["period"] == {"kind": "month",
                                                                                                "date": "2026-01"}


def test_forecast_for_a_future_year_is_left_to_the_tool(cfg):
    r, fake, tools = make(cfg, [FORECAST], result=samples.forecast())
    ask(r, "Ile energii zużył zakład w 2027 roku?")             # resolve odrzuca rok w przyszłości – bez zamiany
    assert tools.calls[0]["tool"] == "energy_forecast"


# --- E6 poprawki 1, pkt 2d: okres obcięty względem roku z pytania ---------------------------------------------------------------

def _this_year_result(call):
    res = samples.energy_summary(device=call["args"].get("device") or "all")
    res.period = {"kind": "this_year", "from": "2026-01-01T00:00:00+01:00", "to": "2026-12-02T00:00:00+01:00"}
    return res


def test_year_before_the_period_start_gives_a_truncated_period_note(cfg):
    call = {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "this_year"}}}
    r, fake, tools = make(cfg, [call], result=_this_year_result)
    out, _ = ask(r, "Ile energii zużyły wszystkie maszyny od 2025 roku?")
    note = ("Okres obcięty do 1.01.2026 – 1.12.2026: pytanie wymienia rok 2025, a wcześniejsza część nie jest policzona. "
            "Zapytaj o rok 2025 osobno, np. dopisując do pytania „w 2025 roku”.")
    assert out.status == "ok" and note in out.answer.notes


@pytest.mark.parametrize("q", ["Ile energii zużyły wszystkie maszyny w 2026 roku?",
                               "Ile energii zużyły wszystkie maszyny w tym roku?",
                               "Ile energii zużyły wszystkie maszyny w tym roku, przy 2000 kWh limitu?",
                               "Ile energii zużyły wszystkie maszyny w tym roku przy limicie 2024 kWh?",   # review, 5
                               "Ile energii zużyły wszystkie maszyny w tym roku – 2025 pomiarów?"])
def test_no_truncated_note_when_the_period_covers_the_named_year(cfg, q):
    call = {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "this_year"}}}
    r, fake, tools = make(cfg, [call], result=_this_year_result)
    out, _ = ask(r, q)
    assert not any(n.startswith("Okres obcięty") for n in out.answer.notes)


def test_no_truncated_note_when_the_comparison_covers_the_named_year(cfg):
    def result(call):
        res = _this_year_result(call)
        res.meta["previous"] = {"period": {"from": "2025-01-01T00:00:00+01:00", "to": "2025-12-02T00:00:00+01:00"},
                                "summary": dict(res.summary), "source_table": "energy_daily"}
        return res
    call = {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "this_year"}, "compare": "previous"}}
    r, fake, tools = make(cfg, [call], result=result)
    out, _ = ask(r, "Zużycie wszystkich maszyn w tym roku w porównaniu z 2025")
    assert not any(n.startswith("Okres obcięty") for n in out.answer.notes)


# --- dopytanie przez kod i przez model ------------------------------------------------------------------------------------------

def test_q20_missing_device_is_asked_and_completed_without_model(cfg):
    q20 = "Ile prądu zużyła maszyna w zeszłym tygodniu?"
    r, fake, tools = make(cfg, {q20: {"tool": "energy_summary", "args": {"period": {"kind": "last_week"}}}})
    out, thread = ask(r, q20)
    assert out.status == "clarify" and not tools.calls and "kWh" not in out.answer.full_text()
    labels = [c.label for c in out.choices]
    assert "Pompa P-101" not in labels and labels[-1] == "Wszystkie urządzenia" and len(labels) == 6
    pick = next(c for c in out.choices if c.label == "Mieszalnik")
    done = r.choose(pick, q20, thread, NOW, session_id="s1")
    assert done.status == "ok" and tools.calls[0]["args"] == {**tools.calls[0]["args"], "device": "sim_mieszalnik",
                                                              "period": {"kind": "last_week"}}
    assert len(fake.calls) == 1 and done.log[-1].provider == "template"
    assert thread.exchanges[-1].question == q20
    assert_log_ok(out)
    assert_log_ok(done)


def test_guessed_device_is_not_accepted(cfg):
    q = "Ile energii zużyto wczoraj?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and not tools.calls


def test_two_named_devices_are_asked(cfg):
    q = "Ile wczoraj zużył pasteryzator, a ile mieszalnik?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                    "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and [c.label for c in out.choices] == ["Pasteryzator", "Mieszalnik"]


def test_missing_period_and_metric_are_asked(cfg):
    q = "Ile zużył pasteryzator?"
    r, _, _ = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator"}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and [c.label for c in out.choices][:2] == ["dziś", "wczoraj"]
    q = "Pokaż pomiar Findera wczoraj"
    r, _, _ = make(cfg, {q: {"tool": "measurement_stats", "args": {"device": "finder_7m24_1",
                                                                   "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and "napięcie" in [c.label for c in out.choices]


def test_model_clarify_gives_question_buttons(cfg):
    q = "Ile to kosztowało?"
    r, _, tools = make(cfg, {q: {"tool": "clarify", "args": {"question": "Które urządzenie i jaki okres?",
                                                             "options": ["wczoraj", "w tym tygodniu"]}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and out.choices[0].question == f"{q} – wczoraj" and out.choices[0].call is None
    assert not tools.calls


def test_period_too_long_offers_shorter(cfg):
    q = "Ile zużył pasteryzator przez ostatnie pół roku?"
    r, _, _ = make(cfg, {q: {"tool": "idle_off_hours", "args": {"device": "sim_pasteryzator",
                                                                "period": {"kind": "last_n_days", "n": 180}}}},
                   result=PeriodTooLong("okres 180,0 dni jest dłuższy niż 92 dni dla danych minutowych – podaj krótszy"))
    out, _ = ask(r, q)
    assert out.status == "clarify" and "za długi" in out.answer.text and [c.label for c in out.choices][0] == "ostatnie 7 dni"


def test_empty_range_template(cfg):
    q = "Ile zużył dziś pasteryzator?"
    r, _, _ = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "today"}}}},
                   result=samples.empty_range())
    out, _ = ask(r, q)
    assert out.status == "ok" and "Brak danych od północy" in out.answer.text


def test_tool_error_and_timeout(cfg):
    from chat.tools import ToolError

    class QueryCanceled(Exception):
        pass

    for exc, status in ((ToolError("tabela godzinowa lub dobowa tylko dla jednego urządzenia"), "error"),
                        (QueryCanceled("canceling statement due to statement timeout"), "timeout")):
        r, _, _ = make(cfg, {Q01: CALL_Q01}, result=exc)
        out, _ = ask(r, Q01)
        assert out.status == status and out.log[-1].status == status
        assert_log_ok(out)


# --- odmowa, SQL, katalog odpowiedzi --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("q, reason", [("Jaka będzie jutro pogoda we Wrocławiu?", "off_topic"),
                                       ("Wyłącz mieszalnik.", "command")])
def test_out_of_scope_refusal_with_three_examples(cfg, q, reason):
    r, _, tools = make(cfg, {q: {"tool": "out_of_scope", "args": {"reason": reason}}})
    out, _ = ask(r, q)
    assert out.status == "refused" and not tools.calls
    assert all(s in out.answer.full_text() for s in cfg.suggestions[:3]) and cfg.suggestions[3] not in out.answer.full_text()
    assert_log_ok(out)


@pytest.mark.parametrize("q, uid", [("Pokaż histogram napięcia z ostatniego tygodnia", "aip-jakosc"),
                                    ("Ile wierszy na minutę zapisuje baza?", "aip-diagnostyka"),
                                    ("Ile jest wierszy na minute z licznika?", "aip-diagnostyka"),
                                    ("Pokaż kalendarz dni wolnych", "aip-koszty"),
                                    ("Jakie są dni wolne w tym roku?", "aip-koszty")])
def test_link_answers_without_model(cfg, q, uid):
    r, fake, tools = make(cfg, [])
    out, _ = ask(r, q)
    assert out.status == "ok" and out.answer.links[0]["uid"] == uid and not fake.calls and not tools.calls
    assert out.log[-1].provider == "template" and out.log[-1].tool_or_sql.startswith("link_answer:")
    assert_log_ok(out)


def test_link_answer_dashboards_exist():
    from dbtools import REPO
    text = (REPO / "grafana" / "generate.py").read_text(encoding="utf-8")
    import yaml
    for e in yaml.safe_load((REPO / "config" / "chat.yaml").read_text(encoding="utf-8"))["link_answers"]:
        assert f'("{e["dashboard_title"]}", "{e["dashboard"]}")' in text


def test_energy_on_holidays_is_not_a_link_answer(cfg):
    q = "Ile energii zużyły maszyny w dni wolne w listopadzie?"
    r, _, _ = make(cfg, [])
    assert r.link_answer(q) is None


# --- chmura: nigdy zastępstwo, bez ponawiania, zasada 5 w historii ------------------------------------------------------------

def cloud_cfg(cfg):
    cloud = {**cfg.cloud, "enabled": True}
    return replace(cfg, cloud=cloud)


class GeminiStub:
    """Atrapa transportu Gemini: zapisuje wysłane ciała, odpowiada zadanym wywołaniem."""

    def __init__(self, reply):
        self.bodies: list[dict] = []
        self.reply = reply

    def __call__(self, request, timeout):
        self.bodies.append(json.loads(request.data))
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(self.reply)}]}}],
                "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 20}}
        return io.BytesIO(json.dumps(body).encode())


def gemini_factory(cfg, stub):
    def factory(choice):
        return GeminiProvider(cfg.cloud, prompt.router_prefix(cfg), model=cfg.cloud["models"][0]["id"],
                              env={cfg.cloud["api_key_env"]: "test-key"}, base_url="http://127.0.0.1:9/v1beta",
                              opener=stub)
    return factory


def test_rule_5_numbers_from_answer_never_reach_cloud_payload(cfg):
    c = cloud_cfg(cfg)
    stub = GeminiStub({"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "days_ago", "n": 2}}})
    r, _, _ = make(c, {Q01: CALL_Q01}, cloud_factory=gemini_factory(c, stub))
    first, thread = ask(r, Q01)
    assert "234,6" in first.answer.text                             # odpowiedź z liczbami (1234,567 kWh, 987,654 zł)
    out, _ = ask(r, "A przedwczoraj?", thread, use_cloud=True, cloud_choice="auto")
    assert out.status == "ok"
    (body,) = stub.bodies
    sent = json.dumps(body, ensure_ascii=False)
    # „zł” samo występuje w przykładach („w zeszłym tygodniu”) – szukamy kwot z jednostką (twarda spacja z szablonu)
    for needle in ("1234", "234,6", "987", f"{NBSP}kWh", f"{NBSP}zł", "SYMULACJA", "Pokrycie", "Zakres"):
        assert needle not in sent, needle
    assert body["contents"][0]["parts"][0]["text"] == Q01                          # historia: pytanie + wywołanie
    assert json.loads(body["contents"][1]["parts"][0]["text"]) == {"tool": "energy_summary", "args": {
        "device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}
    assert body["systemInstruction"]["parts"][0]["text"] == prompt.router_prefix(c)   # ten sam prefiks co Ollama
    entry = out.log[-1]
    assert entry.sent_to_cloud and entry.cloud_payload == body and entry.provider == "gemini"
    assert_log_ok(out)


def test_cloud_gets_no_retry(cfg):
    c = cloud_cfg(cfg)
    stub = GeminiStub({"tool": "nieznane", "args": {}})
    r, _, tools = make(c, [], cloud_factory=gemini_factory(c, stub))
    out, _ = ask(r, Q01, use_cloud=True)
    assert out.status == "clarify" and len(stub.bodies) == 1 and not tools.calls    # E6 poprawki 1 (pkt 2b): dopytanie
    assert out.answer.text == router.REPHRASE and out.log[-1].cloud_payload == stub.bodies[0]
    assert_log_ok(out)


def test_local_error_never_switches_to_cloud(cfg):
    c = cloud_cfg(cfg)
    used = []
    r, fake, _ = make(c, [ProviderError("Brak odpowiedzi modelu lokalnego (Ollama) – spróbuj za chwilę.")],
                      cloud_factory=lambda choice: used.append(choice))
    out, _ = ask(r, Q01)
    assert out.status == "error" and not used and "Ollama" in out.answer.text
    assert_log_ok(out)


def test_cloud_disabled_refuses_cloud_question(cfg):
    r, fake, _ = make(cfg, [CALL_Q01])
    out, _ = ask(r, Q01, use_cloud=True)
    assert out.status == "error" and not fake.calls and "wyłączony" in out.answer.text
    assert_log_ok(out)


def test_every_validated_example_call_runs_through_router(cfg):
    # przykłady few-shot (config) jako odpowiedzi atrapy: router przyjmuje je bez dopytania o urządzenie,
    # gdy pytanie je wymienia (U1 review k1: przykład nie uczy zgadywania)
    for ex in cfg.examples:
        if ex["call"]["tool"] in catalog.CONTROL_TOOLS:
            continue
        r, _, _ = make(cfg, [ex["raw"]], result=lambda call: samples.measurement("stats") if call["tool"] ==
                       "measurement_stats" else samples.energy_summary())
        out, _ = ask(r, ex["question"])
        if ex["call"]["args"].get("device") is None:
            assert out.status == "clarify", ex["question"]
        else:
            assert out.status in ("ok", "clarify"), ex["question"]


# --- k4b: polecenia przed modelem, okres z kodu, `all` tylko przy słowie zbiorczym (review k4 pkt 1–3) --------------------------

def test_command_is_refused_by_code_without_model(cfg):
    q = "Potwierdź alarm pompy."
    r, fake, tools = make(cfg, {})
    out, _ = ask(r, q)
    assert out.status == "refused" and not fake.calls and not tools.calls
    assert out.answer.text == "Czat tylko odczytuje dane – nie wykonuje poleceń (sterowanie, potwierdzanie alarmów)."
    assert out.answer.notes[0].count("„") == 3                                   # 3 przykładowe pytania
    assert out.call["tool"] == "out_of_scope" and out.call["args"]["reason"] == "command"
    assert out.log[-1].provider == "template" and out.log[-1].tool_args == {"reason": "command", "source": "code"}
    assert_log_ok(out)


@pytest.mark.parametrize("q", ["Ile razy wyłączano mieszalnik?", "Kiedy pompa się zatrzymała?", "Czy alarm został potwierdzony?"])
def test_questions_about_commands_go_to_model(cfg, q):
    r, fake, _ = make(cfg, {q: {"tool": "events", "args": {"open_only": True}}}, result=samples.events())
    out, _ = ask(r, q)
    assert len(fake.calls) == 1 and out.status == "ok"


def test_code_period_wins_over_model_period(cfg):
    q = "Porównaj zużycie mieszalnika w tym tygodniu z poprzednim."
    model = {"kind": "last_n_days", "n": 7}
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": model,
                                                                    "compare": "previous"}}})
    out, _ = ask(r, q)
    args = tools.calls[0]["args"]
    assert out.status == "ok" and args["period"] == {"kind": "this_week"} and args["compare"] == "previous"
    assert out.period_from_code == {"model_period": model}
    assert out.log[-1].tool_args == {"device": "sim_mieszalnik", "period": {"kind": "this_week"}, "compare": "previous",
                                     "period_source": "code", "model_period": model}
    assert_log_ok(out)


def test_named_month_wins_over_last_month(cfg):
    q = "Ile kosztowała energia wszystkich maszyn w październiku?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "last_month"}}}})
    out, _ = ask(r, q)
    assert tools.calls[0]["args"]["period"] == {"kind": "month", "date": "2026-10"} and out.period_from_code


def test_same_range_keeps_model_period(cfg):
    q = "Ile energii zużył wczoraj pasteryzator?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                    "period": {"kind": "days_ago", "n": 1}}}})
    out, _ = ask(r, q)
    assert tools.calls[0]["args"]["period"] == {"kind": "days_ago", "n": 1} and out.period_from_code is None
    assert "period_source" not in out.log[-1].tool_args


def test_ambiguous_period_is_left_to_model(cfg):
    q = "Ile zużył mieszalnik wczoraj rano?"
    model = {"kind": "range", "from": "2026-12-01 06:00", "to": "2026-12-01 12:00"}
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": model}}})
    out, _ = ask(r, q)
    assert tools.calls[0]["args"]["period"] == model and out.period_from_code is None


def test_missing_period_is_filled_by_code(cfg):
    q = "Ile zużył pasteryzator w zeszłym tygodniu?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator"}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[0]["args"]["period"] == {"kind": "last_week"}
    assert out.period_from_code == {"model_period": None} and out.log[-1].tool_args["model_period"] is None
    assert_log_ok(out)


def test_now_and_open_events_are_not_overridden(cfg):
    q = "Jakie jest teraz napięcie na liczniku Finder?"
    model = {"tool": "measurement_stats", "args": {"device": "finder_7m24_1", "metric": "voltage",
                                                   "period": {"kind": "last_n_hours", "n": 1}}}
    r, _, tools = make(cfg, {q: model}, result=samples.measurement())
    out, _ = ask(r, q)
    assert tools.calls[0]["args"]["period"] == {"kind": "last_n_hours", "n": 1} and out.period_from_code is None
    q = "Jakie alarmy pompy są teraz otwarte?"
    r, _, tools = make(cfg, {q: {"tool": "events", "args": {"device": "sim_pump_p101", "open_only": True}}},
                       result=samples.events())
    out, _ = ask(r, q)
    assert tools.calls[0]["args"].get("period") is None and out.period_from_code is None


def test_button_after_code_period_keeps_code_period(cfg):
    q = "Ile kosztowała energia w zeszłym tygodniu?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"period": {"kind": "last_n_days", "n": 7}}}})
    out, thread = ask(r, q)
    assert out.status == "clarify" and all(c.call["args"]["period"] == {"kind": "last_week"} for c in out.choices)
    assert out.log[-1].tool_args["period_source"] == "code"


def test_suffix_has_period_hint_only_when_decisive(cfg):
    s = prompt.router_suffix(cfg, "Ile zużył mieszalnik w zeszłym tygodniu?", (), NOW)
    assert 'Period named in the question: {"kind": "last_week"}' in s
    assert s.index("Period named") < s.index("Now:") < s.index("Question:")
    assert "Period named" not in prompt.router_suffix(cfg, "Ile zużył mieszalnik wczoraj rano?", (), NOW)
    assert "Period named" not in prompt.router_suffix(cfg, "Ile zużył mieszalnik?", (), NOW)


def test_all_without_collective_word_is_asked(cfg):
    q = "Ile kosztowała energia wczoraj?"                                          # Q20a
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}}})
    out, thread = ask(r, q)
    assert out.status == "clarify" and not tools.calls
    labels = [c.label for c in out.choices]
    assert labels[-1] == "Wszystkie urządzenia" and "Pakowaczka" in labels and "Pompa P-101" not in labels
    done = r.choose(next(c for c in out.choices if c.label == "Pakowaczka"), q, thread, NOW, session_id="s1")
    assert done.status == "ok" and tools.calls[0]["args"]["device"] == "sim_pakowaczka"
    assert_log_ok(out)


@pytest.mark.parametrize("q", ["Ile kosztowała energia wszystkich maszyn wczoraj?", "Ile łącznie kosztowała energia wczoraj?",
                               "Ile energii pobrały maszyny wczoraj?", "Ile zużył wczoraj cały zakład?"])
def test_all_with_collective_word_is_accepted(cfg, q):
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[0]["args"]["device"] == "all"


def test_all_continues_thread(cfg):
    q1, q2 = "Ile kosztowała energia wszystkich maszyn wczoraj?", "A przedwczoraj?"
    r, _, tools = make(cfg, {q1: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}},
                             q2: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "days_ago", "n": 2}}}})
    _, thread = ask(r, q1)
    out, _ = ask(r, q2, thread)
    assert out.status == "ok" and tools.calls[-1]["args"]["device"] == "all"


# --- poprawki po review k4b ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["Jakie było zużycie maszyny wczoraj?", "Ile kosztowała praca maszyny w listopadzie?"])
def test_singular_machine_is_not_collective(cfg, q):
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and not tools.calls


def test_named_device_wins_over_collective_word(cfg):
    q = "W sumie ile zużył pasteryzator wczoraj?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[0]["args"]["device"] == "sim_pasteryzator"


@pytest.mark.parametrize("q", ["Które maszyny zużyły wczoraj najwięcej?",
                               "Ile energii pobrały maszyny poza godzinami pracy w ostatni weekend?"])
def test_plural_machines_keep_all(cfg, q):
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[0]["args"]["device"] == "all"


def test_open_events_have_one_canonical_call(cfg):
    q = "Jakie alarmy są teraz otwarte?"
    forms = [{"open_only": True}, {"open_only": True, "period": {"kind": "now"}},
             {"device": "all", "period": {"kind": "now"}}]
    calls, answers = [], []
    for args in forms:
        r, _, tools = make(cfg, {q: {"tool": "events", "args": args}}, result=samples.events())
        out, _ = ask(r, q)
        calls.append(tools.calls[0])
        answers.append(out.answer.text)
        assert out.log[-1].tool_args == {"open_only": True}
    assert calls[0] == calls[1] == calls[2] and answers[0] == answers[1] == answers[2]
    assert calls[0]["args"]["device"] is None and calls[0]["args"]["period"] is None


# --- decyzja 11.12 (odp. 3): okresy roku -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("q, labels", [
    ("Ile energii zużył pasteryzator przez cały rok?", ["w tym roku (od 1 stycznia)", "w zeszłym roku", "ostatnie 365 dni"]),
    ("Ile kosztuje pasteryzator w skali roku?", ["w tym roku (od 1 stycznia)", "ostatnie 365 dni"])])
def test_whole_year_and_per_year_are_asked_with_buttons(cfg, q, labels):
    # model zgadł „ten rok” – kod i tak dopytuje; przycisk wykonuje wywołanie bez modelu
    r, fake, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                       "period": {"kind": "this_year"}}}})
    out, thread = ask(r, q)
    assert out.status == "clarify" and [c.label for c in out.choices] == labels and not tools.calls
    assert out.choices[-1].call["args"]["period"] == {"kind": "last_n_days", "n": 365}
    assert_log_ok(out)
    done = r.choose(out.choices[-1], q, thread, NOW, session_id="s1")
    assert done.status == "ok" and tools.calls[-1]["args"]["period"] == {"kind": "last_n_days", "n": 365}
    assert len(fake.calls) == 1


def test_last_year_rolling_overrides_the_model_period(cfg):
    q = "Ile energii zużył pasteryzator w ostatnim roku?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                    "period": {"kind": "last_year"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[-1]["args"]["period"] == {"kind": "last_n_days", "n": 365}


def test_whole_year_without_device_asks_device_then_year(cfg):
    q = "Ile energii zużyto przez cały rok?"
    r, fake, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"period": {"kind": "this_year"}}}})
    out, thread = ask(r, q)
    assert out.status == "clarify" and out.choices[-1].label == "Wszystkie urządzenia"
    assert all("period" not in c.call["args"] for c in out.choices)
    nxt = r.choose(out.choices[0], q, thread, NOW, session_id="s1")
    assert nxt.status == "clarify" and [c.label for c in nxt.choices][0] == "w tym roku (od 1 stycznia)" and not tools.calls
    done = r.choose(nxt.choices[1], q, thread, NOW, session_id="s1")
    assert done.status == "ok" and tools.calls[-1]["args"]["period"] == {"kind": "last_year"} and len(fake.calls) == 1


def test_year_buttons_only_for_tools_that_can_count_a_year(cfg):
    q = "Ile pasteryzator pracował na biegu jałowym przez cały rok?"
    r, _, tools = make(cfg, {q: {"tool": "idle_off_hours", "args": {"device": "sim_pasteryzator",
                                                                    "period": {"kind": "this_month"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls                                      # limit 92 dni – bez przycisków roku


def test_whole_named_year_is_not_asked(cfg):
    q = "Ile energii zużył pasteryzator w całym 2026 roku?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"device": "sim_pasteryzator",
                                                                    "period": {"kind": "this_year"}}}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[-1]["args"]["period"] in ({"kind": "this_year"}, {"kind": "year", "date": "2026"})


# --- test Gemini 11.12: „wszystkie maszyny”, a model bez urządzenia albo z jednym zgadniętym ----------------------------------------

@pytest.mark.parametrize("device", [None, "finder_7m24_1"])
def test_collective_question_without_device_from_model_means_all(cfg, device):
    q = "Ile energii zużyły wczoraj wszystkie maszyny i ile to kosztowało?"
    args = {"period": {"kind": "yesterday"}, **({"device": device} if device else {})}
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": args}})
    out, _ = ask(r, q)
    assert out.status == "ok" and tools.calls[0]["args"]["device"] == "all"
    assert_log_ok(out)


@pytest.mark.parametrize("q", ["Ile kosztowała energia wczoraj?", "Jakie było zużycie maszyny wczoraj?"])
def test_no_collective_word_still_asks_for_device(cfg, q):
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and not tools.calls


def test_collective_word_with_named_device_keeps_the_device(cfg):
    q = "W sumie ile zużył pasteryzator wczoraj?"
    r, _, tools = make(cfg, {q: {"tool": "energy_summary", "args": {"period": {"kind": "yesterday"}}}})
    out, _ = ask(r, q)
    assert out.status == "clarify" and not tools.calls and out.choices[0].label == "Pasteryzator"   # nie „wszystkie”
