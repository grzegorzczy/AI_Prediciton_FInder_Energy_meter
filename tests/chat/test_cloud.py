"""E6-k7: dostawca chmurowy Gemini (O1, D9) i audyt w chat_log (zasada twarda 5) – bez bazy i bez sieci.

Atrapa Google AI Studio: lokalny serwer http.server na 127.0.0.1 (prawdziwe gniazdo, ale tylko pętla zwrotna). Sprawdzamy:
treść wysłana == cloud_payload == to, co idzie do chat_log; w ładunku nie ma liczb z wyników; HTTP 429 → komunikat po polsku,
jedno żądanie; klucz tylko ze środowiska; adres spoza Google AI Studio odrzucony; błąd lokalnego modelu nie przełącza na chmurę.
"""
from __future__ import annotations

import inspect
import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from chat import chatlog
from chat.llm import select
from chat.llm.base import (CloudDisabled, Exchange, LLMProvider, LLMReply, ProviderError, ProviderNotAvailable, QuotaExceeded,
                           tool_schema_text)
from chat.llm.cloud import GOOGLE_AI_STUDIO, GeminiProvider, check_base_url, cloud_payload, payload_bytes

KEY = "test-key-0d5f-not-real"
NOW = datetime(2026, 12, 7, 10, 15, tzinfo=ZoneInfo("Europe/Warsaw"))
CALL = {"tool": "energy_summary", "args": {"device": "sim_chlodnia", "period": {"kind": "yesterday"}}}


@dataclass(frozen=True)
class Dev:
    id: str
    name: str
    kind: str
    metrics: frozenset


DEVICES = (Dev("sim_chlodnia", "Chłodnia", "energy_meter", frozenset({"active_power", "voltage"})),
           Dev("sim_pump_p101", "Pompa P-101", "pump", frozenset({"vibration", "bearing_temperature"})))
SCHEMA = tool_schema_text(DEVICES)


def gemini_body(obj, prompt_tokens=812, output_tokens=21, thoughts_tokens=None) -> bytes:
    usage = {"promptTokenCount": prompt_tokens, "candidatesTokenCount": output_tokens}
    if thoughts_tokens is not None:
        usage["thoughtsTokenCount"] = thoughts_tokens
    return json.dumps({"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(obj)}]},
                                       "finishReason": "STOP"}],
                       "usageMetadata": usage}).encode()


class FakeGemini:
    """Atrapa generateContent: zapisuje żądania (ścieżka, nagłówki, ciało) i odpowiada kolejną zadaną odpowiedzią."""

    def __init__(self):
        self.requests: list[dict] = []
        self.replies: list[tuple[int, dict, bytes]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):                                       # noqa: N802 (http.server)
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": body})
                status, headers, out = fake.replies.pop(0) if fake.replies else (200, {}, gemini_body(CALL))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST                                         # noqa: N815 – przekierowanie zamienia POST na GET

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1beta"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_gemini():
    fake = FakeGemini()
    yield fake
    fake.close()


def cloud_cfg(enabled=True, models=("gemini-test",), schema_field="responseJsonSchema", thinking="low", case="lower"):
    return {"enabled": enabled, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "response_schema_field": schema_field,
            "thinking_level_case": case, "quota_file": "/var/lib/chat/cloud_quota.json",
            "models": [{"id": m, "name": m, "rpm": 5, "rpd": 20, "thinking": thinking} for m in models]}


def make(fake, model="gemini-test", cfg=None, **kw):
    return GeminiProvider(cfg or cloud_cfg(), SCHEMA, model=model, env={"GEMINI_API_KEY": KEY}, base_url=fake.url,
                          timeout_s=5, **kw)


class RecordingLocal(LLMProvider):
    """Atrapa modelu lokalnego (k4 doda fake.py): zapisuje wywołania, opcjonalnie zgłasza błąd."""
    name = "fake"

    def __init__(self, error: ProviderError | None = None):
        self.calls = 0
        self.error = error

    def choose_tool(self, question, history, now):
        self.calls += 1
        if self.error:
            raise self.error
        return LLMReply({"tool": "device_status", "args": {"device": "sim_chlodnia"}}, "fake", "fake")

    def write_sql(self, question, schema_text, now):
        self.calls += 1
        if self.error:
            raise self.error
        return LLMReply("SELECT 1", "fake", "fake")


# --- treść wysłana = cloud_payload = chat_log ----------------------------------------------------------------------------------

def test_sent_body_is_exactly_cloud_payload(fake_gemini):
    reply = make(fake_gemini).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    assert len(fake_gemini.requests) == 1
    req = fake_gemini.requests[0]
    assert req["path"] == "/v1beta/models/gemini-test:generateContent"
    assert req["body"] == payload_bytes(reply.cloud_payload)
    assert json.loads(req["body"]) == reply.cloud_payload
    assert reply.value == CALL and reply.provider == "gemini" and reply.model == "gemini-test"
    assert reply.sent_to_cloud and (reply.prompt_tokens, reply.output_tokens) == (812, 21)
    assert set(reply.cloud_payload) == {"systemInstruction", "contents", "generationConfig"}
    assert reply.cloud_payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}


SAMPLING = {"temperature", "topP", "topK", "candidateCount", "seed", "presencePenalty", "frequencyPenalty"}


@pytest.mark.parametrize("thinking, case, level", [("low", "lower", "low"), ("minimal", "lower", "minimal"),
                                                    ("low", "upper", "LOW"), ("minimal", "upper", "MINIMAL")])
def test_no_sampling_parameters_and_lowest_thinking_level(fake_gemini, thinking, case, level):
    """Dokumentacja Gemini (7.12): temperature/topP/topK wycofane (od 3.6 Flash ignorowane, potem HTTP 400), candidateCount
    nieobsługiwane od Gemini 3 – nie wysyłamy. Poziom myślenia z cloud.models[].thinking (3.8 Flash: low; Flash-Lite: minimal)
    idzie jako generationConfig.thinkingConfig.thinkingLevel – w obu ścieżkach (narzędzie i SQL), w bajtach na drucie.
    Decyzja 7.12: małe litery; wielkie tylko z cloud.thinking_level_case: upper."""
    provider = make(fake_gemini, cfg=cloud_cfg(thinking=thinking, case=case))
    fake_gemini.replies = [(200, {}, gemini_body(CALL)), (200, {}, gemini_body({"sql": "SELECT 1"}))]
    provider.choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    provider.write_sql("Ile energii zużyła chłodnia wczoraj?", "chat_energy_daily(day, kwh)", NOW)
    assert len(fake_gemini.requests) == 2
    for req in fake_gemini.requests:
        gen = json.loads(req["body"])["generationConfig"]
        assert not SAMPLING & set(gen), gen
        assert set(gen) == {"responseMimeType", "responseJsonSchema", "thinkingConfig"}
        assert gen["thinkingConfig"] == {"thinkingLevel": level}


def test_each_model_sends_its_own_thinking_level(fake_gemini):
    cfg = cloud_cfg(models=("gemini-a", "gemini-b"))
    cfg["models"][1]["thinking"] = "minimal"
    make(fake_gemini, model="gemini-a", cfg=cfg).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    make(fake_gemini, model="gemini-b", cfg=cfg).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    levels = [json.loads(r["body"])["generationConfig"]["thinkingConfig"]["thinkingLevel"] for r in fake_gemini.requests]
    assert levels == ["low", "minimal"]


def test_thinking_level_case_is_never_switched_automatically(fake_gemini):
    """Decyzja 7.12: po HTTP 400 nie próbujemy sami wielkich liter – jedno żądanie, błąd do użytkownika (i do chat_log)."""
    fake_gemini.replies = [(400, {}, b'{"error": {"code": 400, "message": "Invalid value at thinking_level"}}')]
    with pytest.raises(ProviderError) as err:
        make(fake_gemini).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    assert len(fake_gemini.requests) == 1
    assert json.loads(fake_gemini.requests[0]["body"])["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert err.value.cloud_payload == json.loads(fake_gemini.requests[0]["body"])


def test_model_without_thinking_level_is_refused(fake_gemini):
    cfg = cloud_cfg()
    cfg["models"][0].pop("thinking")
    with pytest.raises(ProviderNotAvailable, match="poziomu myślenia"):
        make(fake_gemini, cfg=cfg)
    assert fake_gemini.requests == []


def test_thought_tokens_count_as_output_tokens(fake_gemini):
    """Myślenie to tokeny wyjścia (płatne, w limicie) – chat_log.output_tokens = candidates + thoughts."""
    fake_gemini.replies = [(200, {}, gemini_body(CALL, prompt_tokens=800, output_tokens=21, thoughts_tokens=40))]
    reply = make(fake_gemini).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    assert (reply.prompt_tokens, reply.output_tokens) == (800, 61)


def test_preview_is_what_is_sent(fake_gemini):
    """D9: podgląd treści przed wysłaniem – ta sama funkcja, te same dane → identyczna treść."""
    provider = make(fake_gemini)
    history = [Exchange("Ile energii zużyła chłodnia wczoraj?", CALL)]
    preview = provider.preview_choose_tool("A przedwczoraj?", history, NOW)
    assert fake_gemini.requests == []                                    # podgląd bez sieci
    reply = provider.choose_tool("A przedwczoraj?", history, NOW)
    assert preview == reply.cloud_payload
    assert fake_gemini.requests[0]["body"] == payload_bytes(preview)


def test_chat_log_gets_exactly_the_sent_payload(fake_gemini):
    reply = make(fake_gemini).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    entry = chatlog.ChatLogEntry("s1", "Ile energii zużyła chłodnia wczoraj?", "gemini", "ok", "test",
                                 path="tool", tool_or_sql="energy_summary", confidence="high").with_reply(reply)
    conn = FakeConn()
    chatlog.write(conn, entry)
    values = dict(zip(chatlog.COLUMNS, conn.params))
    assert values["sent_to_cloud"] is True and values["provider"] == "gemini"
    assert json.loads(values["cloud_payload"]) == json.loads(fake_gemini.requests[0]["body"])
    assert "INSERT INTO chat_log" in conn.sql and "RETURNING id, time" in conn.sql


def test_history_goes_as_question_and_call_only(fake_gemini):
    history = [Exchange("Ile energii zużyła chłodnia wczoraj?", CALL),
               Exchange("A ile to kosztowało?", {"tool": "energy_summary",
                                                 "args": {"device": "sim_chlodnia", "period": {"kind": "days_ago", "n": 2}}})]
    payload = make(fake_gemini).choose_tool("A dla pompy?", history, NOW).cloud_payload
    roles = [c["role"] for c in payload["contents"]]
    assert roles == ["user", "model", "user", "model", "user"]
    assert json.loads(payload["contents"][1]["parts"][0]["text"]) == CALL
    assert payload["contents"][-1]["parts"][0]["text"].endswith("Question: A dla pompy?")
    assert "2026-12-07 10:15" in payload["contents"][-1]["parts"][0]["text"]       # „teraz” na końcu (D1)


# --- w ładunku nigdy wyników (zasada 5) ----------------------------------------------------------------------------------------

TOOL_RESULT = {"rows": [{"day": "2026-12-06", "energy_kwh": 4187.36, "cost_zl": 912.45, "idle_min": 173}],
               "total_kwh": 4187.36, "total_zl": 912.45}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def test_payload_carries_no_numbers_from_tool_results(fake_gemini):
    """Wynik narzędzia z poprzedniej wymiany nie ma jak trafić do ładunku: każda liczba w ładunku pochodzi z wejść
    (schemat, pytanie, wywołania, „teraz”), a żadna liczba charakterystyczna dla wyniku się w nim nie pojawia."""
    history = [Exchange("Ile energii zużyła chłodnia wczoraj?", CALL)]
    reply = make(fake_gemini).choose_tool("A ile to kosztowało?", history, NOW)
    sent = fake_gemini.requests[0]["body"].decode("utf-8")
    for n in ("4187", "4187.36", "912.45", "912,45", "173"):
        assert n not in sent
    inputs = SCHEMA + "A ile to kosztowało?" + json.dumps(CALL) + "2026-12-07 10:15 +0100" + "Ile energii zużyła chłodnia wczoraj?"
    allowed = _numbers(inputs) | _numbers(json.dumps(reply.cloud_payload["generationConfig"]))
    assert _numbers(sent) <= allowed


@pytest.mark.parametrize("bad_call", [
    {"tool": "energy_summary", "args": {"device": "sim_chlodnia"}, "result": TOOL_RESULT},          # pole spoza tool/args
    {"tool": "energy_summary", "args": {"device": "sim_chlodnia", "total_kwh": 4187.36}},           # parametr spoza katalogu
    {"tool": "energy_summary", "args": TOOL_RESULT},
])
def test_history_with_results_is_refused_before_sending(fake_gemini, bad_call):
    with pytest.raises(ValueError, match="historia"):
        make(fake_gemini).choose_tool("A ile to kosztowało?", [Exchange("Ile wczoraj?", bad_call)], NOW)
    assert fake_gemini.requests == []


def test_history_must_be_exchanges(fake_gemini):
    with pytest.raises(ValueError, match="historia"):
        make(fake_gemini).choose_tool("A wczoraj?", [{"question": "Ile?", "call": CALL, "answer": "4187,36 kWh"}], NOW)
    assert fake_gemini.requests == []


def test_payload_builder_takes_no_result_argument():
    """Zasada 5 na poziomie interfejsu: funkcja składająca ładunek nie przyjmuje wyników ani odpowiedzi."""
    assert list(inspect.signature(cloud_payload).parameters) == ["question", "schema_text", "history", "now",
                                                                  "response_schema", "schema_field", "thinking",
                                                                  "thinking_case"]


def test_write_sql_sends_question_and_view_description_only(fake_gemini):
    fake_gemini.replies.append((200, {}, gemini_body({"sql": "SELECT day_local, energy_kwh FROM chat_energy_daily"})))
    schema = "chat_energy_daily(day_local date – doba lokalna, device_id text – urządzenie, energy_kwh numeric – energia [kWh])"
    reply = make(fake_gemini).write_sql("Która doba w listopadzie miała największe zużycie?", schema, NOW)
    assert reply.value == "SELECT day_local, energy_kwh FROM chat_energy_daily"
    sent = json.loads(fake_gemini.requests[0]["body"])
    assert sent == reply.cloud_payload and schema in sent["systemInstruction"]["parts"][0]["text"]
    assert sent["generationConfig"]["responseJsonSchema"]["required"] == ["sql"]


# --- HTTP 429 i inne błędy: komunikat po polsku, jedno żądanie, bez zastępstwa ------------------------------------------------

def test_429_polish_message_single_request(fake_gemini):
    fake_gemini.replies.append((429, {"Retry-After": "30"}, b'{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}'))
    fake_gemini.replies.append((200, {}, gemini_body(CALL)))           # gdyby kod ponawiał – dostałby tę odpowiedź
    with pytest.raises(QuotaExceeded) as info:
        make(fake_gemini).choose_tool("Ile energii zużyła chłodnia wczoraj?", [], NOW)
    msg = str(info.value)
    assert "limit" in msg and "429" in msg and "gemini-test" in msg
    assert info.value.kind is None and info.value.retry_after_s == 30 and info.value.model == "gemini-test"
    assert len(fake_gemini.requests) == 1
    assert info.value.cloud_payload == json.loads(fake_gemini.requests[0]["body"])   # próba też do chat_log (zasada 5)
    assert KEY not in msg


def test_429_does_not_fall_back_to_local(fake_gemini):
    fake_gemini.replies.append((429, {}, b"{}"))
    local = RecordingLocal()
    with pytest.raises(QuotaExceeded):
        select.choose_tool(cloud_cfg(), True, local, lambda choice: make(fake_gemini), "Ile wczoraj?", [], NOW)
    assert local.calls == 0 and len(fake_gemini.requests) == 1


def test_429_is_logged_with_payload(fake_gemini):
    fake_gemini.replies.append((429, {}, b"{}"))
    with pytest.raises(QuotaExceeded) as info:
        make(fake_gemini).choose_tool("Ile wczoraj?", [], NOW)
    entry = chatlog.ChatLogEntry("s1", "Ile wczoraj?", "gemini", "ok", "test").with_provider_error(info.value, "gemini",
                                                                                                    "gemini-test")
    assert entry.status == "error" and entry.sent_to_cloud and entry.cloud_payload == info.value.cloud_payload
    chatlog.check(entry)


@pytest.mark.parametrize("status, fragment, busy", [(400, "odrzucił", False), (401, "Klucz API", False),
                                                    (403, "Klucz API", False), (404, "odrzucił", False),
                                                    (500, "błąd serwera (HTTP 500)", True), (503, "przeciążony", True),
                                                    (504, "błąd serwera (HTTP 504)", True)])
def test_other_http_errors(fake_gemini, status, fragment, busy):
    from chat.llm.base import CloudBusy

    fake_gemini.replies.append((status, {}, json.dumps({"error": {"message": f"echo {KEY}"}}).encode()))
    with pytest.raises(ProviderError) as info:
        make(fake_gemini).choose_tool("Ile wczoraj?", [], NOW)
    assert fragment in str(info.value) and KEY not in str(info.value)
    assert isinstance(info.value, CloudBusy) is busy and info.value.model == "gemini-test"   # decyzja 10.12: 5xx → następny
    assert not isinstance(info.value, QuotaExceeded) and len(fake_gemini.requests) == 1


def test_redirect_is_not_followed(fake_gemini):
    """Nagłówek z kluczem nie idzie pod adres z przekierowania."""
    fake_gemini.replies.append((302, {"Location": fake_gemini.url + "/elsewhere"}, b""))
    with pytest.raises(ProviderError, match="przekierowanie"):
        make(fake_gemini).choose_tool("Ile wczoraj?", [], NOW)
    assert len(fake_gemini.requests) == 1


@pytest.mark.parametrize("body", [b"not json", b'{"candidates": []}', gemini_body("just text"),
                                  json.dumps({"candidates": [{"content": {"parts": [{"text": "{broken"}]}}]}).encode()])
def test_unreadable_answer(fake_gemini, body):
    fake_gemini.replies.append((200, {}, body))
    with pytest.raises(ProviderError) as info:
        make(fake_gemini).choose_tool("Ile wczoraj?", [], NOW)
    assert info.value.cloud_payload is not None and len(fake_gemini.requests) == 1


def test_connection_error_is_one_attempt():
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        raise OSError("connection refused")

    provider = GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY},
                              base_url="http://127.0.0.1:9/v1beta", opener=opener)
    with pytest.raises(ProviderError, match="Brak połączenia") as info:
        provider.choose_tool("Ile wczoraj?", [], NOW)
    assert len(calls) == 1 and info.value.cloud_payload is not None


# --- błąd lokalnego modelu nie przełącza na chmurę (reguła dla routera k4) ----------------------------------------------------

def test_local_error_never_switches_to_cloud(fake_gemini):
    local = RecordingLocal(error=ProviderError("Model lokalny nie odpowiedział w czasie."))
    created = []

    def factory(choice):
        created.append(1)
        return make(fake_gemini)

    # pytanie lokalne przy WŁĄCZONEJ chmurze: błąd modelu lokalnego idzie do routera, chmura nie powstaje i nic nie dostaje
    with pytest.raises(ProviderError, match="lokalny"):
        select.choose_tool(cloud_cfg(), False, local, factory, "Ile wczoraj?", [], NOW)
    with pytest.raises(ProviderError, match="lokalny"):
        select.write_sql(cloud_cfg(), False, local, factory, "Ile wczoraj?", "chat_devices(id)", NOW)
    assert local.calls == 2 and created == [] and fake_gemini.requests == []


def test_cloud_only_on_explicit_true(fake_gemini):
    local = RecordingLocal()
    for value in (1, "true", "tak", None):
        with pytest.raises(TypeError):
            select.provider_for(cloud_cfg(), value, local, lambda choice: make(fake_gemini))
    assert select.provider_for(cloud_cfg(), False, local, lambda choice: make(fake_gemini)) is local
    assert select.provider_for(cloud_cfg(), True, local, lambda choice: make(fake_gemini)).is_cloud
    assert fake_gemini.requests == []


# --- klucz tylko ze środowiska (zasada 6) --------------------------------------------------------------------------------------

def test_key_only_in_header(fake_gemini):
    provider = make(fake_gemini)
    reply = provider.choose_tool("Ile wczoraj?", [], NOW)
    req = fake_gemini.requests[0]
    assert req["headers"]["x-goog-api-key"] == KEY
    assert KEY not in req["path"] and KEY.encode() not in req["body"]
    assert KEY not in json.dumps(reply.cloud_payload) and KEY not in repr(provider) and KEY not in repr(reply)


def test_key_read_from_process_environment(fake_gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    provider = GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", base_url=fake_gemini.url)
    provider.choose_tool("Ile wczoraj?", [], NOW)
    assert fake_gemini.requests[0]["headers"]["x-goog-api-key"] == KEY


@pytest.mark.parametrize("env", [{}, {"GEMINI_API_KEY": ""}, {"GEMINI_API_KEY": "   "}, {"OTHER_KEY": KEY}])
def test_missing_key_clear_error(fake_gemini, env):
    with pytest.raises(ProviderNotAvailable, match="GEMINI_API_KEY") as info:
        GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", env=env, base_url=fake_gemini.url)
    assert info.value.cloud_payload is None and fake_gemini.requests == []


def test_no_way_to_pass_the_key_directly():
    params = set(inspect.signature(GeminiProvider).parameters)
    assert not {p for p in params if "key" in p.lower()}
    cfg = {**cloud_cfg(), "api_key_env": "AIza-real-key-pasted-here"}                 # klucz zamiast nazwy zmiennej
    with pytest.raises(ProviderNotAvailable, match="nazwa zmiennej"):
        GeminiProvider(cfg, SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY})


# --- konfiguracja i adres ------------------------------------------------------------------------------------------------------

def test_disabled_cloud_cannot_be_created():
    with pytest.raises(CloudDisabled):
        GeminiProvider(cloud_cfg(enabled=False), SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY})


@pytest.mark.parametrize("model", [None, "", "../../evil", "gemini test", "gemini?key=x", "Gemini-UPPER", "gemini-other"])
def test_bad_model_name(model):
    with pytest.raises(ProviderNotAvailable, match="cloud.models"):
        GeminiProvider(cloud_cfg(models=("gemini-test", "../../evil")), SCHEMA, model=model, env={"GEMINI_API_KEY": KEY})


@pytest.mark.parametrize("url", [
    "https://evil.example.com/v1beta",
    "http://generativelanguage.googleapis.com/v1beta",                     # bez TLS
    "https://generativelanguage.googleapis.com.evil.example/v1beta",
    "https://user@generativelanguage.googleapis.com/v1beta",
    "https://generativelanguage.googleapis.com:8443/v1beta",
    "http://localhost:8080/v1beta",                                        # nazwa, nie adres IP pętli
    "http://192.168.0.215/v1beta",
    "ftp://127.0.0.1/v1beta",
])
def test_url_outside_google_ai_studio_is_refused(url):
    with pytest.raises(ValueError, match="niedozwolony"):
        check_base_url(url)
    with pytest.raises(ValueError):
        GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY}, base_url=url)


def test_allowed_urls():
    assert check_base_url(GOOGLE_AI_STUDIO) == GOOGLE_AI_STUDIO
    assert check_base_url("http://127.0.0.1:8099/v1beta/") == "http://127.0.0.1:8099/v1beta"
    assert check_base_url("http://[::1]:8099/v1beta") == "http://[::1]:8099/v1beta"


def test_schema_text_lists_devices_and_catalog():
    assert "sim_chlodnia: Chłodnia (energy_meter" in SCHEMA and "sim_pump_p101" in SCHEMA
    assert "energy_summary" in SCHEMA and "clarify" in SCHEMA


def test_schema_text_from_repo_config(cfg):
    text = tool_schema_text(cfg.devices.values())
    assert all(f"- {d}:" in text for d in cfg.devices)


def test_now_must_have_timezone(fake_gemini):
    with pytest.raises(ValueError, match="strefą"):
        make(fake_gemini).preview_choose_tool("Ile wczoraj?", [], datetime(2026, 12, 7, 10, 15))


# --- chat_log: zasada 5 po stronie kodu ----------------------------------------------------------------------------------------

class FakeConn:
    def __init__(self):
        self.sql = None
        self.params = None

    def execute(self, sql, params):
        self.sql, self.params = sql, params
        return self

    def fetchone(self):
        return {"id": 1, "time": NOW}


def test_chatlog_local_entry():
    entry = chatlog.ChatLogEntry("s1", "Stan chłodni?", "ollama", "ok", "test", model="gemma3:4b", path="tool",
                                 tool_or_sql="device_status", tool_args={"device": "sim_chlodnia"}, confidence="high")
    conn = FakeConn()
    assert chatlog.write(conn, entry) == (1, NOW)
    values = dict(zip(chatlog.COLUMNS, conn.params))
    assert values["sent_to_cloud"] is False and values["cloud_payload"] is None
    assert json.loads(values["tool_args"]) == {"device": "sim_chlodnia"}
    assert conn.sql.count("%s") == len(chatlog.COLUMNS)


def test_chatlog_refuses_inconsistent_cloud_entries():
    payload = {"contents": [{"role": "user", "parts": [{"text": "x"}]}]}
    with pytest.raises(ValueError, match="lokalny"):
        chatlog.check(chatlog.ChatLogEntry("s1", "q", "ollama", "ok", "t", path="tool", cloud_payload=payload))
    with pytest.raises(ValueError, match="zasada 5"):
        chatlog.check(chatlog.ChatLogEntry("s1", "q", "gemini", "ok", "t", path="tool"))
    with pytest.raises(ValueError, match="niepustym"):
        chatlog.check(chatlog.ChatLogEntry("s1", "q", "gemini", "ok", "t", path="tool", cloud_payload={}))
    # błąd sprzed wysłania (chmura wyłączona, brak klucza) – nic nie wyszło, wpis bez treści jest prawdziwy
    chatlog.check(chatlog.ChatLogEntry("s1", "q", "gemini", "error", "t", error="Brak klucza"))


@pytest.mark.parametrize("change, fragment", [({"session_id": ""}, "session_id"), ({"session_id": "x" * 65}, "session_id"),
                                              ({"status": "done"}, "status"), ({"path": "web"}, "path"),
                                              ({"confidence": "low"}, "pewność"), ({"provider": "Gemini-2"}, "dostawcy"),
                                              ({"app_version": ""}, "app_version")])
def test_chatlog_checks_match_migration_021(change, fragment):
    from dataclasses import replace
    base = chatlog.ChatLogEntry("s1", "q", "ollama", "ok", "t", path="tool")
    with pytest.raises(ValueError, match=fragment):
        chatlog.check(replace(base, **change))


# --- log kontenera: błąd chmury = model, status, czas (lista „E6 k8 – po powrocie” (4)) ---------------------------------------

QUESTION = "Ile energii zużyła chłodnia wczoraj? TAJNE-PYTANIE"
LOG_LINE = re.compile(r"chmura: błąd model=gemini-test status=(.+) czas=\d+\.\d s")


def _cloud_logs(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "chat.cloud"]


def _assert_clean(caplog, payload_texts=()):
    text = caplog.text
    assert KEY not in text and "TAJNE-PYTANIE" not in text and "echo" not in text and "SECRET-ANSWER" not in text
    for t in payload_texts:
        assert t not in text


@pytest.mark.parametrize("status, body, expected", [
    (503, b'{"error": {"message": "echo SECRET-ANSWER"}}', "HTTP 503"),
    (500, b'{"error": {"message": "echo SECRET-ANSWER"}}', "HTTP 500"),
    (403, b'{"error": {"message": "echo SECRET-ANSWER"}}', "HTTP 403"),
    (429, json.dumps({"error": {"message": "echo SECRET-ANSWER", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}).encode(), "HTTP 429 (dobowy)"),
    (200, b'{"candidates": [{"content": {"parts": [{"text": "SECRET-ANSWER nie-json"}]}}]}', "odpowiedź nieczytelna"),
    (200, b'{"promptFeedback": {"blockReason": "SAFETY"}}', "odmowa odpowiedzi"),
])
def test_cloud_error_log_has_only_model_status_and_time(fake_gemini, caplog, status, body, expected):
    fake_gemini.replies.append((status, {}, body))
    caplog.set_level("DEBUG")
    with pytest.raises(ProviderError) as info:
        make(fake_gemini).choose_tool(QUESTION, [Exchange("Poprzednie TAJNE-PYTANIE", CALL)], NOW)
    lines = _cloud_logs(caplog)
    assert len(lines) == 1 and LOG_LINE.fullmatch(lines[0]).group(1) == expected
    assert info.value.model == "gemini-test" and info.value.cloud_payload is not None
    _assert_clean(caplog, [json.dumps(info.value.cloud_payload, ensure_ascii=False)[:40], "sim_chlodnia"])


def test_timeout_and_connection_failure_logs(caplog):
    import urllib.error

    caplog.set_level("DEBUG")

    def timeout(request, t):
        raise TimeoutError("timed out")

    def refused(request, t):
        raise urllib.error.URLError(ConnectionRefusedError("SECRET-ANSWER"))

    for opener, expected in ((timeout, "brak odpowiedzi w czasie"), (refused, "brak połączenia")):
        p = GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY},
                           base_url="http://127.0.0.1:9/v1beta", timeout_s=5, opener=opener)
        with pytest.raises(ProviderError):
            p.choose_tool(QUESTION, [], NOW)
        assert LOG_LINE.fullmatch(_cloud_logs(caplog)[-1]).group(1) == expected
    _assert_clean(caplog)


def test_no_sql_in_answer_is_logged_without_content(fake_gemini, caplog):
    fake_gemini.replies.append((200, {}, gemini_body({"not_sql": "SECRET-ANSWER"})))
    caplog.set_level("DEBUG")
    with pytest.raises(ProviderError):
        make(fake_gemini).write_sql(QUESTION, "widoki", NOW)
    assert LOG_LINE.fullmatch(_cloud_logs(caplog)[0]).group(1) == "brak SQL w odpowiedzi"
    _assert_clean(caplog)


def test_successful_call_and_nothing_sent_are_not_logged(fake_gemini, caplog):
    caplog.set_level("DEBUG")
    make(fake_gemini).choose_tool(QUESTION, [], NOW)
    with pytest.raises(QuotaExceeded):
        make(fake_gemini, before_send=lambda: (_ for _ in ()).throw(QuotaExceeded("licznik"))).choose_tool(QUESTION, [], NOW)
    assert _cloud_logs(caplog) == []
    _assert_clean(caplog)


def test_log_status_never_uses_the_exception_text():
    from chat.llm.cloud import log_status

    assert log_status(ProviderError("SECRET-ANSWER z zewnątrz")) == "błąd (ProviderError)"
    assert log_status(ValueError(KEY)) == "błąd (ValueError)"


def test_dropped_connection_log_status(caplog):
    import http.client

    def dropped(request, t):
        raise http.client.RemoteDisconnected("SECRET-ANSWER")

    caplog.set_level("DEBUG")
    p = GeminiProvider(cloud_cfg(), SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": KEY},
                       base_url="http://127.0.0.1:9/v1beta", timeout_s=5, opener=dropped)
    with pytest.raises(ProviderError, match="zerwane po wysłaniu"):
        p.choose_tool(QUESTION, [], NOW)
    assert LOG_LINE.fullmatch(_cloud_logs(caplog)[-1]).group(1) == "połączenie zerwane po wysłaniu"
    _assert_clean(caplog)
