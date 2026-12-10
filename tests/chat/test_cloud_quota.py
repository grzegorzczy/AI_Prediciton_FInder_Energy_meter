"""E6-k7 (decyzja Grzegorza 7.12): wybór modelu w chmurze („Automatycznie” / konkretny) i licznik limitów – bez bazy i bez sieci.

Atrapa Google AI Studio z test_cloud.py (http.server na 127.0.0.1) + zamrożony zegar. Sprawdzamy: odnowienie o północy czasu
pacyficznego (9:00 w Polsce, 8:00 w tygodniach różnej zmiany czasu), powrót na pierwszy model po odnowieniu, pomijanie modelu po
429 (dobowy / minutowy), tryb ręczny bez przełączania, licznik po restarcie z pliku, wpisy chat_log każdej próby.
"""
from __future__ import annotations

import http.client
import json
import logging
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from chat import chatlog
from chat.llm import select
from chat.llm.base import QuotaExceeded
from chat.llm.cloud import GeminiProvider, quota_kind
from chat.llm.cloud_choice import AUTO, CloudChoice, choices, panel_rows
from chat.llm.quota import (AVAILABLE, EXHAUSTED, EXHAUSTED_GOOGLE, MINUTE_LIMIT, NOTE, ModelLimit, QuotaBook, google_day,
                            limits_from_config, next_reset)
from test_cloud import CALL, KEY, SCHEMA, FakeGemini, RecordingLocal, gemini_body

PL = ZoneInfo("Europe/Warsaw")
MODELS = [{"id": "gemini-a", "name": "Gemini A", "rpm": 5, "rpd": 20, "thinking": "low"},
          {"id": "gemini-b", "name": "Gemini B", "rpm": 15, "rpd": 500, "thinking": "minimal"},
          {"id": "gemini-c", "name": "Gemini C", "rpm": 15, "rpd": 500, "thinking": "minimal"}]
CLOUD = {"enabled": True, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "response_schema_field": "responseJsonSchema",
         "thinking_level_case": "lower", "quota_file": "/var/lib/chat/cloud_quota.json", "models": MODELS}


def body_429(quota_id: str | None = None, retry: str | None = None) -> bytes:
    details = []
    if quota_id:
        details.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [{"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                        "quotaId": quota_id}]})
    if retry:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry})
    return json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": details}}).encode()


DAY_429 = (429, {}, body_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "39s"))
MINUTE_429 = (429, {}, body_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "12s"))
UNKNOWN_429 = (429, {}, b'{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}')


class Clock:
    def __init__(self, moment: datetime):
        self.now = moment

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw) -> None:
        self.now += timedelta(**kw)


@pytest.fixture
def fake():
    f = FakeGemini()
    yield f
    f.close()


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 7, 10, 15, tzinfo=PL))


@pytest.fixture
def book(tmp_path, clock):
    return QuotaBook(limits_from_config(CLOUD), tmp_path / "cloud_quota.json", clock=clock)


def chooser(fake, book, choice=AUTO, cloud=CLOUD, opener=None, should_stop=None):
    def make(mid, before_send):
        return GeminiProvider(cloud, SCHEMA, model=mid, env={"GEMINI_API_KEY": KEY}, base_url=fake.url, timeout_s=5,
                              before_send=before_send, opener=opener)
    return CloudChoice(cloud, book, make, choice, PL, should_stop=should_stop)


def ask(c, clock):
    return c.choose_tool("Ile energii zużyła chłodnia wczoraj?", [], clock().astimezone(PL))


def models_called(fake) -> list[str]:
    return [r["path"].split("/models/")[1].split(":")[0] for r in fake.requests]


# --- doba Google: północ czasu pacyficznego -----------------------------------------------------------------------------------

@pytest.mark.parametrize("now_pl, reset_pl", [
    (datetime(2026, 12, 7, 10, 15), datetime(2026, 12, 8, 9, 0)),       # zima: 9:00
    (datetime(2026, 12, 7, 8, 30), datetime(2026, 12, 7, 9, 0)),        # przed 9:00 – odnowienie tego samego dnia
    (datetime(2027, 3, 20, 12, 0), datetime(2027, 3, 21, 8, 0)),        # USA już w czasie letnim (14.3), Polska jeszcze nie (28.3)
    (datetime(2027, 3, 29, 12, 0), datetime(2027, 3, 30, 9, 0)),        # oba w czasie letnim
    (datetime(2027, 11, 3, 12, 0), datetime(2027, 11, 4, 8, 0)),        # Polska już w zimowym (31.10), USA jeszcze nie (7.11)
    (datetime(2027, 11, 8, 12, 0), datetime(2027, 11, 9, 9, 0)),        # oba w czasie zimowym
])
def test_reset_is_midnight_pacific_time(now_pl, reset_pl):
    reset = next_reset(now_pl.replace(tzinfo=PL))
    assert reset.astimezone(PL).replace(tzinfo=None) == reset_pl
    assert reset.astimezone(ZoneInfo("America/Los_Angeles")).time().isoformat() == "00:00:00"


def test_day_counter_resets_at_9_not_at_polish_midnight(book, clock):
    for _ in range(20):
        book.record_sent("gemini-a")
    assert book.status("gemini-a").state == EXHAUSTED
    clock.now = datetime(2026, 12, 8, 0, 30, tzinfo=PL)                    # północ w Polsce minęła – limit Google nie
    assert book.status("gemini-a").state == EXHAUSTED and book.status("gemini-a").used_today == 20
    clock.now = datetime(2026, 12, 8, 8, 59, 59, tzinfo=PL)
    assert book.status("gemini-a").state == EXHAUSTED
    clock.now = datetime(2026, 12, 8, 9, 0, tzinfo=PL)
    s = book.status("gemini-a")
    assert s.state == AVAILABLE and s.used_today == 0


def test_day_counter_reset_on_dst_week(tmp_path):
    """Tydzień 14–28.3.2027: odnowienie o 8:00 w Polsce, nie o 9:00."""
    clock = Clock(datetime(2027, 3, 20, 12, 0, tzinfo=PL))
    book = QuotaBook([ModelLimit("gemini-a", "Gemini A", 5, 1)], tmp_path / "q.json", clock=clock)
    book.record_sent("gemini-a")
    clock.now = datetime(2027, 3, 21, 7, 59, tzinfo=PL)
    assert book.status("gemini-a").state == EXHAUSTED
    clock.now = datetime(2027, 3, 21, 8, 0, tzinfo=PL)
    assert book.status("gemini-a").state == AVAILABLE


def test_minute_limit_is_a_rolling_60_s_window(book, clock):
    start = clock.now
    for _ in range(5):
        book.record_sent("gemini-a")
        clock.advance(seconds=10)
    s = book.status("gemini-a")
    assert s.state == MINUTE_LIMIT and s.used_minute == 5
    assert s.available_at == (start + timedelta(seconds=60)).astimezone(timezone.utc)
    clock.now = start + timedelta(seconds=59)
    assert book.status("gemini-a").state == MINUTE_LIMIT
    clock.now = start + timedelta(seconds=60)
    assert book.status("gemini-a").state == AVAILABLE and book.status("gemini-a").used_minute == 4


def test_429_day_is_exhausted_according_to_google_until_reset(book, clock):
    book.record_sent("gemini-a")
    s = book.record_429("gemini-a", "day", 39)
    assert s.state == EXHAUSTED_GOOGLE and s.available_at == next_reset(clock.now)
    assert s.text(PL) == "wyczerpany wg Google (do 9:00)"
    clock.now = datetime(2026, 12, 8, 9, 0, tzinfo=PL)
    assert book.status("gemini-a").state == AVAILABLE


@pytest.mark.parametrize("kind, retry, wait", [("minute", None, 60), (None, None, 60), (None, 12, 60), ("minute", 90, 90)])
def test_429_minute_or_unknown_blocks_60_s(book, clock, kind, retry, wait):
    s = book.record_429("gemini-b", kind, retry)
    assert s.state == MINUTE_LIMIT and s.available_at == (clock.now + timedelta(seconds=wait)).astimezone(timezone.utc)
    clock.advance(seconds=wait)
    assert book.status("gemini-b").state == AVAILABLE


def test_minute_block_never_goes_past_the_daily_reset(book, clock):
    clock.now = datetime(2026, 12, 8, 8, 59, 30, tzinfo=PL)
    s = book.record_429("gemini-b", None, 3600)
    assert s.available_at == next_reset(clock.now)


# --- tryb „Automatycznie” -------------------------------------------------------------------------------------------------------

def test_auto_uses_first_model_in_list_order(fake, book, clock):
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-a" and reply.value == CALL and reply.earlier_attempts == ()
    assert models_called(fake) == ["gemini-a"] and book.status("gemini-a").used_today == 1


def test_auto_skips_model_after_daily_429_and_returns_after_reset(fake, book, clock):
    c = chooser(fake, book)
    fake.replies += [DAY_429, (200, {}, gemini_body(CALL))]
    reply = ask(c, clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-a", "gemini-b"]
    assert len(reply.earlier_attempts) == 1 and reply.earlier_attempts[0].model == "gemini-a"
    assert reply.earlier_attempts[0].cloud_payload == json.loads(fake.requests[0]["body"])      # próba poszła – do chat_log
    assert book.status("gemini-a").state == EXHAUSTED_GOOGLE

    clock.advance(hours=3)
    assert ask(c, clock).model == "gemini-b" and models_called(fake)[-1] == "gemini-b"           # A pomijany, bez żądania
    clock.now = datetime(2026, 12, 8, 9, 0, 5, tzinfo=PL)                                         # odnowienie (północ PT)
    assert ask(c, clock).model == "gemini-a"                                                       # sam wraca na pierwszy
    assert models_called(fake) == ["gemini-a", "gemini-b", "gemini-b", "gemini-a"]


def test_auto_skips_model_for_60_s_after_minute_429(fake, book, clock):
    c = chooser(fake, book)
    fake.replies += [UNKNOWN_429]
    assert ask(c, clock).model == "gemini-b"
    clock.advance(seconds=59)
    assert ask(c, clock).model == "gemini-b"
    clock.advance(seconds=1)
    assert ask(c, clock).model == "gemini-a"
    assert models_called(fake) == ["gemini-a", "gemini-b", "gemini-b", "gemini-a"]


def test_auto_respects_own_counter_without_sending(fake, book, clock):
    for _ in range(20):
        book.record_sent("gemini-a")                                        # 20/20 – nasz licznik
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-b"] and reply.earlier_attempts == ()


def test_auto_minute_limit_from_own_counter(fake, book, clock):
    c = chooser(fake, book)
    got = [ask(c, clock).model for _ in range(6)]
    assert got == ["gemini-a"] * 5 + ["gemini-b"]                            # rpm 5 – szóste pytanie w tej minucie do B
    clock.advance(seconds=61)
    assert ask(c, clock).model == "gemini-a"


def test_auto_all_models_unavailable(fake, book, clock):
    c = chooser(fake, book)
    fake.replies += [DAY_429, MINUTE_429, DAY_429]
    with pytest.raises(QuotaExceeded) as info:
        ask(c, clock)
    msg = str(info.value)
    assert "Żaden model w chmurze nie jest teraz dostępny" in msg and "Gemini B o 10:16" in msg and "model lokalny" in msg
    assert info.value.cloud_payload is None
    assert [a.model for a in info.value.earlier_attempts] == ["gemini-a", "gemini-b", "gemini-c"]
    assert len(fake.requests) == 3
    with pytest.raises(QuotaExceeded):                                       # kolejne pytanie: nic nie wychodzi
        ask(c, clock)
    assert len(fake.requests) == 3


def test_auto_other_errors_end_the_question_without_next_model(fake, book, clock):
    fake.replies += [DAY_429, (400, {}, b"{}")]
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book), clock)
    assert not isinstance(info.value, QuotaExceeded) and "odrzucił" in str(info.value)
    assert models_called(fake) == ["gemini-a", "gemini-b"]
    assert [a.model for a in info.value.earlier_attempts] == ["gemini-a"]                     # próba A też do chat_log


def test_auto_429_never_falls_back_to_local(fake, book, clock):
    local = RecordingLocal()
    fake.replies += [DAY_429, DAY_429, DAY_429]
    with pytest.raises(QuotaExceeded):
        select.choose_tool(CLOUD, True, local, lambda choice: chooser(fake, book, choice), "Ile wczoraj?", [],
                           clock().astimezone(PL), AUTO)
    assert local.calls == 0


# --- konkretny model: bez przełączania ------------------------------------------------------------------------------------------

def test_manual_model_is_used_even_when_not_first(fake, book, clock):
    assert ask(chooser(fake, book, "gemini-c"), clock).model == "gemini-c"
    assert models_called(fake) == ["gemini-c"]


def test_manual_429_suggests_another_model_without_switching(fake, book, clock):
    fake.replies += [DAY_429]
    c = chooser(fake, book, "gemini-a")
    with pytest.raises(QuotaExceeded) as info:
        ask(c, clock)
    msg = str(info.value)
    assert "Gemini A jest teraz niedostępny – limit wg Google (HTTP 429): wyczerpany wg Google (do 9:00)" in msg
    assert "Dostępny jest Gemini B – wybierz go w oknie czatu albo tryb „Automatycznie”" in msg
    assert info.value.cloud_payload == json.loads(fake.requests[0]["body"]) and len(fake.requests) == 1
    with pytest.raises(QuotaExceeded, match="Gemini B"):                     # dalej bez wysyłania, dopóki człowiek nie zmieni
        ask(c, clock)
    assert len(fake.requests) == 1


def test_manual_model_exhausted_by_own_counter_sends_nothing(fake, book, clock):
    for _ in range(20):
        book.record_sent("gemini-a")
    with pytest.raises(QuotaExceeded) as info:
        ask(chooser(fake, book, "gemini-a"), clock)
    assert "– limit wg licznika aplikacji: wyczerpany do 9:00 (dziś 20/20 zapytań tej aplikacji)" in str(info.value)
    assert info.value.cloud_payload is None and fake.requests == []


def test_manual_minute_limit_message_names_its_source(fake, book, clock):
    """Review k7 (7.12), pkt 2: komunikat mówi, czy limit jest z licznika aplikacji, czy z odpowiedzi Google."""
    c = chooser(fake, book, "gemini-a")
    for _ in range(5):
        ask(c, clock)
    with pytest.raises(QuotaExceeded, match="limit wg licznika aplikacji: limit minutowy"):
        ask(c, clock)
    clock.advance(seconds=61)
    fake.replies += [MINUTE_429]
    with pytest.raises(QuotaExceeded, match=r"limit wg Google \(HTTP 429\): limit minutowy"):
        ask(c, clock)
    assert len(fake.requests) == 6


def test_manual_unknown_model_is_refused(fake, book):
    with pytest.raises(Exception, match="Nieznany model"):
        chooser(fake, book, "gemini-zzz")


# --- licznik po restarcie i plik ------------------------------------------------------------------------------------------------

def test_counter_survives_restart(tmp_path, clock):
    path = tmp_path / "vol" / "cloud_quota.json"
    first = QuotaBook(limits_from_config(CLOUD), path, clock=clock)
    for _ in range(3):
        first.record_sent("gemini-a")
    first.record_429("gemini-b", "day")
    first.record_429("gemini-c", None)
    again = QuotaBook(limits_from_config(CLOUD), path, clock=clock)           # restart usługi chat
    assert again.status("gemini-a").used_today == 3 and again.status("gemini-a").used_minute == 3
    assert again.status("gemini-b").state == EXHAUSTED_GOOGLE and again.status("gemini-c").state == MINUTE_LIMIT
    assert not (tmp_path / "vol" / "cloud_quota.json.tmp").exists()


def test_counter_from_yesterday_file_starts_at_zero(tmp_path, clock):
    path = tmp_path / "cloud_quota.json"
    old = QuotaBook(limits_from_config(CLOUD), path, clock=clock)
    old.record_sent("gemini-a")
    old.record_429("gemini-a", "day")
    clock.now = datetime(2026, 12, 8, 9, 30, tzinfo=PL)
    s = QuotaBook(limits_from_config(CLOUD), path, clock=clock).status("gemini-a")
    assert s.state == AVAILABLE and s.used_today == 0


@pytest.mark.parametrize("content", ["{not json", "[]", '{"version": 99}', '{"version": 1, "day": "x", "models": 5}'])
def test_unreadable_file_starts_from_zero_with_warning(tmp_path, clock, caplog, content):
    path = tmp_path / "cloud_quota.json"
    path.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        b = QuotaBook(limits_from_config(CLOUD), path, clock=clock)
    assert b.status("gemini-a").used_today == 0 and "nieczytelny" in caplog.text
    b.record_sent("gemini-a")
    assert json.loads(path.read_text(encoding="utf-8"))["models"]["gemini-a"]["count"] == 1


def test_model_removed_from_config_is_ignored(tmp_path, clock):
    path = tmp_path / "cloud_quota.json"
    QuotaBook(limits_from_config(CLOUD), path, clock=clock).record_sent("gemini-c")
    b = QuotaBook(limits_from_config({"models": MODELS[:2]}), path, clock=clock)
    assert [s.id for s in b.snapshot()] == ["gemini-a", "gemini-b"]


def test_google_day_needs_timezone():
    with pytest.raises(ValueError):
        google_day(datetime(2026, 12, 7, 10, 0))


# --- 429: rodzaj limitu z odpowiedzi Google -----------------------------------------------------------------------------------

@pytest.mark.parametrize("body, expected", [
    (body_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "39s"), ("day", 39.0)),
    (body_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier"), ("minute", None)),
    (body_429(None, "7.5s"), (None, 7.5)),
    (b'{"error": {"code": 429}}', (None, None)),
    (b"not json", (None, None)),
    (b"", (None, None)),
])
def test_quota_kind(body, expected):
    assert quota_kind(body) == expected


def test_quota_exceeded_carries_kind(fake):
    fake.replies += [DAY_429]
    with pytest.raises(QuotaExceeded) as info:
        GeminiProvider(CLOUD, SCHEMA, model="gemini-a", env={"GEMINI_API_KEY": KEY}, base_url=fake.url).choose_tool(
            "Ile?", [], datetime(2026, 12, 7, 10, 15, tzinfo=PL))
    assert info.value.kind == "day" and info.value.retry_after_s == 39 and "dobowy" in str(info.value)
    assert KEY not in str(info.value)


# --- chat_log, panel, pole schematu ---------------------------------------------------------------------------------------------

def test_every_attempt_goes_to_chat_log(fake, book, clock):
    fake.replies += [DAY_429, (200, {}, gemini_body(CALL))]
    reply = ask(chooser(fake, book), clock)
    base = chatlog.ChatLogEntry("s1", "Ile energii zużyła chłodnia wczoraj?", "gemini", "ok", "test", path="tool")
    entries = chatlog.attempt_entries(base, reply.earlier_attempts) + [base.with_reply(reply)]
    for e in entries:
        chatlog.check(e)
    assert [(e.model, e.status, e.sent_to_cloud) for e in entries] == [("gemini-a", "error", True), ("gemini-b", "ok", True)]
    assert [e.cloud_payload for e in entries] == [json.loads(r["body"]) for r in fake.requests]


def test_panel_rows(fake, book, clock):
    c = chooser(fake, book)
    for _ in range(3):
        ask(c, clock)
    book.record_429("gemini-b", "day")
    panel = panel_rows(book, PL)
    assert panel["note"] == NOTE == "Liczone z zapytań tej aplikacji; dokładne dane w AI Studio"
    a, b, cc = panel["rows"]
    assert (a["name"], a["today"], a["minute"], a["reset"], a["state_text"]) == ("Gemini A", "3 / 20", "3 / 5", "9:00",
                                                                                 "dostępny")
    assert b["state"] == EXHAUSTED_GOOGLE and b["state_text"] == "wyczerpany wg Google (do 9:00)"
    assert cc["state"] == AVAILABLE and cc["today"] == "0 / 500"


def test_choices_for_chat_window():
    assert choices(CLOUD) == [("auto", "Automatycznie"), ("gemini-a", "Gemini A"), ("gemini-b", "Gemini B"),
                              ("gemini-c", "Gemini C")]


@pytest.mark.parametrize("field", ["responseJsonSchema", "responseSchema"])
def test_response_schema_field_from_config(fake, field):
    """Review k7 (7.12), pyt. 2: pole schematu odpowiedzi wybierane w configu, oba warianty na atrapie."""
    cloud = {**CLOUD, "response_schema_field": field}
    p = GeminiProvider(cloud, SCHEMA, model="gemini-a", env={"GEMINI_API_KEY": KEY}, base_url=fake.url)
    p.choose_tool("Ile?", [], datetime(2026, 12, 7, 10, 15, tzinfo=PL))
    sent = json.loads(fake.requests[0]["body"])["generationConfig"]
    other = {"responseJsonSchema", "responseSchema"} - {field}
    assert field in sent and not other & set(sent) and sent[field]["required"] == ["tool", "args"]


def test_repo_config_auto_starts_with_first_listed_model(cfg, fake, tmp_path, clock):
    cloud = {**cfg.cloud, "enabled": True}                                  # repo: wyłączona – tu tylko kolejność
    b = QuotaBook(limits_from_config(cloud), tmp_path / "q.json", clock=clock)
    assert ask(chooser(fake, b, AUTO, cloud), clock).model == "gemini-3.8-flash"


# --- poprawki po reviewer k7 (7.12) -------------------------------------------------------------------------------------------

def test_broken_response_after_sending_still_carries_payload(fake, book, clock):
    """Pkt 1: zerwana odpowiedź (IncompleteRead nie jest OSError) – żądanie wyszło, więc próba niesie cloud_payload. Od decyzji
    10.12 (review nocy) to „połączenie zerwane po wysłaniu” → następny model; obie wcześniejsze próby w earlier_attempts."""
    def opener(request, timeout):
        if request.full_url.endswith("gemini-b:generateContent"):
            raise http.client.IncompleteRead(b"")
        return urllib.request.build_opener().open(request, timeout=timeout)

    fake.replies += [DAY_429]
    reply = ask(chooser(fake, book, opener=opener), clock)
    assert reply.model == "gemini-c" and [a.model for a in reply.earlier_attempts] == ["gemini-a", "gemini-b"]
    assert "zerwane po wysłaniu" in reply.earlier_attempts[1].error and reply.earlier_attempts[1].cloud_payload is not None
    assert book.status("gemini-b").used_today == 1                            # wyszło – policzone


def test_unexpected_error_after_sending_ends_the_question_with_payload(fake, book, clock):
    """Inny wyjątek przy odpowiedzi (nie sieć, nie HTTP) – „przerwana albo nieczytelna”, bez następnego modelu, z treścią."""
    def opener(request, timeout):
        if request.full_url.endswith("gemini-b:generateContent"):
            raise ValueError("coś innego")
        return urllib.request.build_opener().open(request, timeout=timeout)

    fake.replies += [DAY_429]
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book, opener=opener), clock)
    exc = info.value
    assert type(exc).__name__ == "ProviderError" and "przerwana" in str(exc)
    assert exc.cloud_payload is not None and [a.model for a in exc.earlier_attempts] == ["gemini-a"]


def test_malformed_429_body_is_unknown_kind(fake, book, clock):
    fake.replies += [(429, {}, b'{"error": {"details": [{"@type": "x.QuotaFailure", "violations": 5}]}}')]
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-b" and book.status("gemini-a").state == MINUTE_LIMIT


def test_parallel_questions_never_exceed_the_limit(fake, tmp_path, clock):
    """Pkt 2: rezerwacja pod jedną blokadą – 5 pytań naraz przy rpd 1 → jedno żądanie, reszta bez wysyłania."""
    cloud = {**CLOUD, "models": [{"id": "gemini-a", "name": "Gemini A", "rpm": 5, "rpd": 1, "thinking": "low"}]}
    b = QuotaBook(limits_from_config(cloud), tmp_path / "q.json", clock=clock)

    def make(mid, before_send):
        time.sleep(0.01)                                                     # okno wyścigu z raportu reviewera
        return GeminiProvider(cloud, SCHEMA, model=mid, env={"GEMINI_API_KEY": KEY}, base_url=fake.url, timeout_s=5,
                              before_send=before_send)

    results = []

    def one():
        try:
            results.append(ask(CloudChoice(cloud, b, make, "gemini-a", PL), clock).model)
        except QuotaExceeded as exc:
            results.append(exc.cloud_payload)

    threads = [threading.Thread(target=one) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(fake.requests) == 1 and b.status("gemini-a").used_today == 1
    assert sorted(map(str, results)) == sorted(["gemini-a"] + ["None"] * 4)


def test_error_before_sending_is_not_counted(fake, book):
    """Pkt 7: ładunek składany przed rezerwacją – „teraz” bez strefy nie wysyła i nie liczy."""
    with pytest.raises(ValueError):
        chooser(fake, book).choose_tool("Ile?", [], datetime(2026, 12, 7, 10, 15))
    assert book.status("gemini-a").used_today == 0 and fake.requests == []


def test_factory_error_after_429_keeps_earlier_attempts(fake, book, clock):
    """Pkt 6: błąd fabryki dostawcy po wcześniejszym 429 nie gubi wpisu tamtej próby."""
    def make(mid, before_send):
        if mid == "gemini-b":
            raise RuntimeError("brak klucza")
        return GeminiProvider(CLOUD, SCHEMA, model=mid, env={"GEMINI_API_KEY": KEY}, base_url=fake.url, timeout_s=5,
                              before_send=before_send)

    fake.replies += [DAY_429]
    with pytest.raises(RuntimeError) as info:
        ask(CloudChoice(CLOUD, book, make, AUTO, PL), clock)
    assert [a.model for a in info.value.earlier_attempts] == ["gemini-a"]


@pytest.mark.parametrize("content", [
    '{"version": 1, "day": "2026-12-07", "models": {"gemini-a": {"count": 1, "sent": [], "blocked": [Infinity, "minute"]}}}',
    '{"version": 1, "day": "2026-12-07", "models": {"gemini-a": {"count": 1, "sent": [NaN], "blocked": [1e300, "day"]}}}',
])
def test_non_finite_or_absurd_values_in_file_do_not_break_the_counter(tmp_path, clock, content):
    """Pkt 3: Infinity / NaN / blokada daleko w przyszłości – licznik działa, chmura nie jest wyłączona."""
    path = tmp_path / "cloud_quota.json"
    path.write_text(content, encoding="utf-8")
    b = QuotaBook(limits_from_config(CLOUD), path, clock=clock)
    assert [s.state for s in b.snapshot()] == [AVAILABLE] * 3 and b.first_available() == "gemini-a"


def test_timestamps_from_the_future_are_dropped(book, clock):
    """Pkt 3: cofnięty zegar – znaczniki z przyszłości nie trzymają limitu minutowego."""
    for _ in range(5):
        book.record_sent("gemini-a")
    clock.advance(minutes=-30)
    s = book.status("gemini-a")
    assert s.state == AVAILABLE and s.used_minute == 0


def test_attempt_entries_do_not_inherit_the_final_answer():
    """Pkt 8: wpis próby po 429 nie dostaje narzędzia, okresu ani czasu z odpowiedzi innego modelu."""
    from chat.llm.base import FailedAttempt
    final = chatlog.ChatLogEntry("s1", "Ile?", "gemini", "ok", "test", model="gemini-b", path="tool",
                                 tool_or_sql="energy_summary", tool_args={"device": "all"},
                                 period_from=datetime(2026, 12, 6, tzinfo=PL), period_to=datetime(2026, 12, 7, tzinfo=PL),
                                 latency_ms=1200, cloud_payload={"x": 1})
    (e,) = chatlog.attempt_entries(final, [FailedAttempt("gemini-a", "429", {"x": 0})])
    assert (e.model, e.status, e.tool_or_sql, e.tool_args, e.period_from, e.period_to, e.latency_ms) == \
        ("gemini-a", "error", None, None, None, None, None)
    chatlog.check(e)


# --- „Automatycznie” po 503 i po braku odpowiedzi (lista „E6 k8 – po powrocie” (3)) ---------------------------------------------

BUSY_503 = (503, {}, b'{"error": {"code": 503, "status": "UNAVAILABLE", "message": "The model is overloaded."}}')


def timeout_for(*models):
    """Opener: dla wskazanych modeli żądanie wychodzi do atrapy (licznik, ciało), a odpowiedź nie przychodzi w czasie – goły
    TimeoutError jak z http.client.getresponse (urllib owija w URLError tylko łączenie i wysyłanie)."""
    def opener(request, timeout):
        resp = urllib.request.build_opener().open(request, timeout=timeout)
        if any(request.full_url.endswith(f"{m}:generateContent") for m in models):
            resp.close()
            raise TimeoutError("timed out")
        return resp
    return opener


def test_auto_503_goes_to_next_model_without_marking_the_first(fake, book, clock):
    fake.replies += [BUSY_503]
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-a", "gemini-b"]
    (attempt,) = reply.earlier_attempts
    assert attempt.model == "gemini-a" and "HTTP 503" in attempt.error
    assert attempt.cloud_payload == json.loads(fake.requests[0]["body"])          # próba A wyszła – do chat_log (zasada 5)
    a = book.status("gemini-a")
    assert a.state == AVAILABLE and a.used_today == 1                             # policzona, ale nie zablokowana (to nie 429)
    assert ask(chooser(fake, book), clock).model == "gemini-a"                     # następne pytanie znów od pierwszego


def test_auto_timeout_goes_to_next_model(fake, book, clock):
    reply = ask(chooser(fake, book, opener=timeout_for("gemini-a")), clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-a", "gemini-b"]
    (attempt,) = reply.earlier_attempts
    assert attempt.model == "gemini-a" and "nie odpowiedział w 5 s" in attempt.error and attempt.cloud_payload is not None
    assert book.status("gemini-a").state == AVAILABLE and book.status("gemini-a").used_today == 1


def test_auto_429_then_503_then_answer(fake, book, clock):
    fake.replies += [DAY_429, BUSY_503]
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-c" and [a.model for a in reply.earlier_attempts] == ["gemini-a", "gemini-b"]
    assert book.status("gemini-a").state == EXHAUSTED_GOOGLE and book.status("gemini-b").state == AVAILABLE


def test_auto_none_answered_lists_reasons_and_logs_every_attempt(fake, book, clock):
    fake.replies += [BUSY_503, DAY_429]
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book, opener=timeout_for("gemini-c")), clock)
    exc = info.value
    assert not isinstance(exc, QuotaExceeded) and exc.cloud_payload is None
    msg = str(exc)
    assert msg.startswith("Żaden model w chmurze nie odpowiedział (")
    assert ("Gemini A – przeciążony (HTTP 503); Gemini B – limit zapytań (HTTP 429); Gemini C – brak odpowiedzi w czasie"
            in msg) and "model lokalny" in msg and KEY not in msg
    assert [a.model for a in exc.earlier_attempts] == ["gemini-a", "gemini-b", "gemini-c"]
    base = chatlog.ChatLogEntry("s1", "Ile energii zużyła chłodnia wczoraj?", "gemini", "ok", "test", path="tool")
    entries = chatlog.attempt_entries(base, exc.earlier_attempts) + [base.with_provider_error(exc, "gemini", None)]
    for e in entries:
        chatlog.check(e)
    assert [(e.model, e.status, e.sent_to_cloud) for e in entries[:3]] == [
        ("gemini-a", "error", True), ("gemini-b", "error", True), ("gemini-c", "error", True)]
    assert [e.cloud_payload for e in entries[:3]] == [json.loads(r["body"]) for r in fake.requests]
    assert entries[3].status == "error" and not entries[3].sent_to_cloud      # wiersz odpowiedzi – nic osobno nie wysłał


def test_auto_only_429s_keeps_the_quota_message(fake, book, clock):
    fake.replies += [DAY_429, DAY_429, DAY_429]
    with pytest.raises(QuotaExceeded, match="Żaden model w chmurze nie jest teraz dostępny"):
        ask(chooser(fake, book), clock)


def test_auto_connection_failure_does_not_try_next_model(fake, book, clock):
    """Nie da się połączyć (także przekroczony czas łączenia – URLError) → „Brak połączenia”, bez następnego modelu."""
    import urllib.error

    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError(TimeoutError("timed out"))

    with pytest.raises(Exception, match="Brak połączenia") as info:
        ask(chooser(fake, book, opener=opener), clock)
    assert len(calls) == 1 and info.value.earlier_attempts == ()


def test_manual_503_and_timeout_do_not_switch(fake, book, clock):
    fake.replies += [BUSY_503]
    with pytest.raises(Exception, match="HTTP 503"):
        ask(chooser(fake, book, choice="gemini-b"), clock)
    with pytest.raises(Exception, match="nie odpowiedział w 5 s"):
        ask(chooser(fake, book, choice="gemini-b", opener=timeout_for("gemini-b")), clock)
    assert models_called(fake) == ["gemini-b", "gemini-b"]


def test_real_socket_timeout_is_classified_as_no_answer(book, clock):
    """Prawdziwy urllib: serwer przyjmuje żądanie i milczy → CloudBusy(timeout) z ładunkiem, nie „Brak połączenia”."""
    import socket

    from chat.llm.base import CloudBusy

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    held = []
    t = threading.Thread(target=lambda: held.append(srv.accept()), daemon=True)
    t.start()
    try:
        p = GeminiProvider(CLOUD, SCHEMA, model="gemini-a", env={"GEMINI_API_KEY": KEY},
                           base_url=f"http://127.0.0.1:{srv.getsockname()[1]}/v1beta", timeout_s=0.3)
        with pytest.raises(CloudBusy) as info:
            p.choose_tool("Ile wczoraj?", [], clock().astimezone(PL))
        assert info.value.reason == "timeout" and info.value.cloud_payload is not None
        assert "Model gemini-a w chmurze nie odpowiedział w 0,3 s." in str(info.value)
    finally:
        for conn, _ in held:
            conn.close()
        srv.close()


# --- poprawki z przeglądu nocnego (W1–W4, C3) -----------------------------------------------------------------------------------

@pytest.mark.parametrize("code", [500, 502, 504])
def test_auto_5xx_goes_to_next_model(fake, book, clock, code):
    """Decyzja 10.12 (review nocy): każdy błąd serwera Google → to samo pytanie do następnego modelu, osobny wiersz próby."""
    fake.replies += [(code, {}, b"{}")]
    reply = ask(chooser(fake, book), clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-a", "gemini-b"]
    (attempt,) = reply.earlier_attempts
    assert attempt.model == "gemini-a" and f"HTTP {code}" in attempt.error
    assert attempt.cloud_payload == json.loads(fake.requests[0]["body"])
    assert book.status("gemini-a").state == AVAILABLE


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_auto_request_or_key_errors_do_not_try_next_model_and_name_the_model(fake, book, clock, code):
    fake.replies += [(code, {}, b"{}")]
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book), clock)
    assert f"HTTP {code}" in str(info.value) and info.value.model == "gemini-a"           # W3: wiersz chat_log z modelem
    assert models_called(fake) == ["gemini-a"] and info.value.cloud_payload is not None


def dropped_for(*models, exc=None):
    """Opener: żądanie wychodzi do atrapy, a połączenie zrywa się przed odpowiedzią (jak http.client przy RemoteDisconnected)."""
    import http.client

    def opener(request, timeout):
        resp = urllib.request.build_opener().open(request, timeout=timeout)
        if any(request.full_url.endswith(f"{m}:generateContent") for m in models):
            resp.close()
            raise exc or http.client.RemoteDisconnected("Remote end closed connection without response")
        return resp
    return opener


@pytest.mark.parametrize("kind", ["remote_disconnected", "reset", "incomplete"])
def test_auto_dropped_connection_after_send_goes_to_next_model(fake, book, clock, kind):
    import http.client

    exc = {"remote_disconnected": None, "reset": ConnectionResetError(104, "Connection reset by peer"),
           "incomplete": http.client.IncompleteRead(b"{")}[kind]
    reply = ask(chooser(fake, book, opener=dropped_for("gemini-a", exc=exc)), clock)
    assert reply.model == "gemini-b" and models_called(fake) == ["gemini-a", "gemini-b"]
    (attempt,) = reply.earlier_attempts
    assert "zerwane po wysłaniu" in attempt.error and attempt.cloud_payload is not None


def test_manual_5xx_and_dropped_do_not_switch(fake, book, clock):
    fake.replies += [(500, {}, b"{}")]
    with pytest.raises(Exception, match="HTTP 500"):
        ask(chooser(fake, book, choice="gemini-b"), clock)
    with pytest.raises(Exception, match="zerwane po wysłaniu"):
        ask(chooser(fake, book, choice="gemini-b", opener=dropped_for("gemini-b")), clock)
    assert models_called(fake) == ["gemini-b", "gemini-b"]


def test_auto_none_answered_lists_server_errors_and_dropped(fake, book, clock):
    fake.replies += [(500, {}, b"{}"), (504, {}, b"{}")]
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book, opener=dropped_for("gemini-c")), clock)
    msg = str(info.value)
    assert not isinstance(info.value, QuotaExceeded)
    assert ("Gemini A – błąd serwera (HTTP 500); Gemini B – błąd serwera (HTTP 504); Gemini C – połączenie zerwane po "
            "wysłaniu") in msg
    assert [a.model for a in info.value.earlier_attempts] == ["gemini-a", "gemini-b", "gemini-c"]
    assert all(a.cloud_payload is not None for a in info.value.earlier_attempts)


def test_real_socket_closed_after_request_is_a_dropped_connection(book, clock):
    """Prawdziwy urllib: serwer czyta żądanie i zamyka połączenie bez odpowiedzi → CloudBusy(dropped), nie „Brak połączenia”."""
    import socket

    from chat.llm.base import CloudBusy

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        conn.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data:
            data += conn.recv(65536)
        head, _, body = data.partition(b"\r\n\r\n")
        length = int([h.split(b":")[1] for h in head.split(b"\r\n") if h.lower().startswith(b"content-length")][0])
        while len(body) < length:
            body += conn.recv(65536)
        conn.close()                                                  # żądanie odebrane w całości – bez odpowiedzi

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        p = GeminiProvider(CLOUD, SCHEMA, model="gemini-a", env={"GEMINI_API_KEY": KEY},
                           base_url=f"http://127.0.0.1:{srv.getsockname()[1]}/v1beta", timeout_s=5)
        with pytest.raises(CloudBusy) as info:
            p.choose_tool("Ile wczoraj?", [], clock().astimezone(PL))
        assert info.value.reason == "dropped" and info.value.cloud_payload is not None
    finally:
        t.join(5)
        srv.close()


def test_connection_failure_names_the_model(book, clock):
    import urllib.error

    def opener(request, timeout):
        raise urllib.error.URLError(ConnectionRefusedError())

    with pytest.raises(Exception, match="Brak połączenia") as info:
        ask(_chooser_with(book, opener), clock)
    assert info.value.model == "gemini-a"


def _chooser_with(book, opener):
    def make(mid, before_send):
        return GeminiProvider(CLOUD, SCHEMA, model=mid, env={"GEMINI_API_KEY": KEY}, base_url="http://127.0.0.1:9/v1beta",
                              timeout_s=5, before_send=before_send, opener=opener)
    return CloudChoice(CLOUD, book, make, AUTO, PL)


def test_busy_model_is_skipped_in_later_steps_of_the_same_question(fake, book, clock):
    """W2: A nie odpowiedział przy wyborze narzędzia → pisanie SQL tego samego pytania od razu do B (bez drugiego czekania)."""
    c = chooser(fake, book, opener=timeout_for("gemini-a"))
    assert ask(c, clock).model == "gemini-b"
    fake.replies += [(200, {}, gemini_body({"sql": "SELECT 1"}))]
    sql = c.write_sql("Ile energii zużyła chłodnia wczoraj?", "widoki", clock().astimezone(PL))
    assert sql.model == "gemini-b" and sql.earlier_attempts == ()
    assert models_called(fake) == ["gemini-a", "gemini-b", "gemini-b"]
    assert ask(chooser(fake, book), clock).model == "gemini-a"                      # następne pytanie – znów od pierwszego


def test_all_busy_in_earlier_step_gives_the_none_answered_message_without_sending(fake, book, clock):
    fake.replies += [BUSY_503, BUSY_503, BUSY_503]
    c = chooser(fake, book)
    with pytest.raises(Exception, match="Żaden model w chmurze nie odpowiedział"):
        ask(c, clock)
    with pytest.raises(Exception, match="Żaden model w chmurze nie odpowiedział") as info:
        c.write_sql("Ile?", "widoki", clock().astimezone(PL))
    assert len(fake.requests) == 3 and info.value.earlier_attempts == ()


def test_cancel_stops_before_the_next_model(fake, book, clock):
    """W1: „Przerwij” w czasie czekania na A → B już nie dostaje pytania; próba A zostaje w earlier_attempts (chat_log)."""
    fake.replies += [BUSY_503]
    with pytest.raises(Exception, match="Przerwane w oknie") as info:
        ask(chooser(fake, book, should_stop=lambda: True), clock)
    assert models_called(fake) == ["gemini-a"] and [a.model for a in info.value.earlier_attempts] == ["gemini-a"]
    assert info.value.cloud_payload is None


def test_cancel_check_does_not_block_the_first_model(fake, book, clock):
    assert ask(chooser(fake, book, should_stop=lambda: True), clock).model == "gemini-a"


def test_counter_blocked_model_is_named_in_the_none_answered_message(fake, book, clock, monkeypatch):
    """C3: model pominięty przez licznik tuż przed wysłaniem też jest na liście powodów."""
    fake.replies += [BUSY_503, BUSY_503]
    real = book.reserve

    def reserve(model_id):
        return book.status(model_id) if model_id == "gemini-c" else real(model_id)

    monkeypatch.setattr(book, "reserve", reserve)
    with pytest.raises(Exception) as info:
        ask(chooser(fake, book), clock)
    assert "Gemini C – limit wg licznika aplikacji" in str(info.value)
    assert models_called(fake) == ["gemini-a", "gemini-b"]
