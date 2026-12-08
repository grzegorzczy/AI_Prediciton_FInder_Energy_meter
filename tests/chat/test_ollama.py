"""k4: OllamaProvider na atrapie HTTP (bez Ollamy, A3) + kontrakt LLMReply dla atrapy, Ollamy i Gemini (review k7, pyt. 3)."""
from __future__ import annotations

import http.server
import io
import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from chat import catalog, prompt
from chat.llm import ollama
from chat.llm.base import Exchange, InvalidModelOutput, LLMReply, ProviderError
from chat.llm.cloud import GeminiProvider
from chat.llm.fake import FakeProvider

NOW = datetime(2026, 12, 2, 10, 17, 30, tzinfo=ZoneInfo("Europe/Warsaw"))
CALL = {"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}
HISTORY = (Exchange("Ile energii zużył wczoraj pasteryzator?", CALL),)


class FakeOllama(http.server.BaseHTTPRequestHandler):
    bodies: list[dict] = []
    reply: dict | None = None
    status = 200

    def do_POST(self):                                               # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.bodies.append({"path": self.path, "body": body})
        data = FakeOllama.reply or {"message": {"role": "assistant", "content": json.dumps(CALL)},
                                    "prompt_eval_count": 2092, "eval_count": 31}
        raw = json.dumps(data).encode()
        self.send_response(FakeOllama.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    FakeOllama.bodies, FakeOllama.reply, FakeOllama.status = [], None, 200
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def provider(cfg, url, **kw):
    llm = {**cfg.llm, "ollama_url": url, **kw.pop("llm", {})}
    return ollama.OllamaProvider(llm, prompt.router_prefix(cfg), lambda q, h, now: prompt.router_suffix(cfg, q, h, now),
                                 timeout_s=10, **kw)


def test_end_to_end_against_fake_ollama(cfg, server):
    p = provider(cfg, server)
    reply = p.choose_tool("A przedwczoraj?", HISTORY, NOW)
    assert reply == LLMReply(CALL, "ollama", cfg.llm["default_model"], None, 2092, 31)
    (req,) = FakeOllama.bodies
    body = req["body"]
    assert req["path"] == "/api/chat" and body["model"] == cfg.llm["default_model"] and body["stream"] is False
    assert body["format"] == catalog.response_schema(strict=cfg.llm["strict_schema"])
    assert body["options"] == {"temperature": 0, "seed": cfg.llm["seed"], "num_ctx": cfg.llm["num_ctx"],
                               "num_thread": cfg.llm["num_thread"]}
    assert body["keep_alive"] == -1                                   # "-1" z configu → liczba (Ollama: tekst wymaga jednostki)
    assert "think" not in body
    system, user = body["messages"]
    assert system == {"role": "system", "content": prompt.router_prefix(cfg)}
    assert user["role"] == "user" and user["content"] == prompt.router_suffix(cfg, "A przedwczoraj?", HISTORY, NOW)


def test_make_uses_shared_prefix(cfg, server):
    p = ollama.make(_cfg_with_url(cfg, server))
    p.choose_tool("Jaki jest teraz stan maszyn?", (), NOW)
    assert FakeOllama.bodies[0]["body"]["messages"][0]["content"] == prompt.router_prefix(cfg)


def _cfg_with_url(cfg, url):
    from dataclasses import replace
    return replace(cfg, llm={**cfg.llm, "ollama_url": url})


def test_qwen3_gets_think_false_and_only_allowed_models(cfg, server):
    models = cfg.llm["models"] + [{"name": "qwen3.5:4b", "digest": "0" * 64}]
    p = provider(cfg, server, llm={"models": models}, model="qwen3.5:4b")
    p.choose_tool("Jaki jest teraz stan maszyn?", (), NOW)
    assert FakeOllama.bodies[0]["body"]["think"] is False
    with pytest.raises(ProviderError, match="dozwolonych"):
        provider(cfg, server, model="llama3.1:8b")


@pytest.mark.parametrize("value, sent", [("-1", -1), ("0", 0), ("30m", "30m"), (None, None)])
def test_keep_alive_values(value, sent):
    assert ollama.keep_alive_value(value) == sent


@pytest.mark.parametrize("content", ["nie JSON", "[1, 2]", ""])
def test_unreadable_content_is_invalid_model_output(cfg, server, content):
    FakeOllama.reply = {"message": {"content": content}}
    with pytest.raises(InvalidModelOutput):
        provider(cfg, server).choose_tool("Ile?", (), NOW)


def test_http_and_connection_errors_are_polish_provider_errors(cfg, server):
    FakeOllama.status = 500
    with pytest.raises(ProviderError, match="HTTP 500") as info:
        provider(cfg, server).choose_tool("Ile?", (), NOW)
    assert not isinstance(info.value, InvalidModelOutput) and info.value.cloud_payload is None
    with pytest.raises(ProviderError, match="Brak odpowiedzi"):
        provider(cfg, "http://127.0.0.1:9").choose_tool("Ile?", (), NOW)


def test_write_sql_body_and_reply(cfg, server):
    FakeOllama.reply = {"message": {"content": json.dumps({"sql": "SELECT 1"})}, "prompt_eval_count": 10, "eval_count": 3}
    reply = provider(cfg, server).write_sql("Ile?", "chat_energy_daily(...)", NOW)
    assert reply.value == "SELECT 1" and reply.provider == "ollama"
    body = FakeOllama.bodies[0]["body"]
    assert body["format"] == ollama.SQL_SCHEMA and "chat_energy_daily" in body["messages"][1]["content"]
    assert body["messages"][0]["content"] == prompt.router_prefix(cfg)              # N4 (a): wspólny prefiks z routerem


# --- kontrakt LLMReply: ta sama postać od każdego dostawcy -----------------------------------------------------------------

def _gemini(cfg):
    def opener(request, timeout):
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(CALL)}]}}],
                "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 20, "thoughtsTokenCount": 5}}
        return io.BytesIO(json.dumps(body).encode())
    cloud = {**cfg.cloud, "enabled": True}
    return GeminiProvider(cloud, prompt.router_prefix(cfg), model=cloud["models"][0]["id"], env={cloud["api_key_env"]: "k"},
                          base_url="http://127.0.0.1:9/v1beta", opener=opener)


@pytest.mark.parametrize("kind", ["fake", "ollama", "gemini"])
def test_llm_reply_contract(cfg, server, kind):
    p = {"fake": lambda: FakeProvider([CALL]), "ollama": lambda: provider(cfg, server), "gemini": lambda: _gemini(cfg)}[kind]()
    reply = p.choose_tool("A przedwczoraj?", HISTORY, NOW)
    assert isinstance(reply, LLMReply) and reply.provider == p.name
    assert isinstance(reply.value, dict) and set(reply.value) == {"tool", "args"}
    catalog.validate(reply.value)
    assert reply.sent_to_cloud is p.is_cloud
    assert isinstance(reply.cloud_payload, dict) if p.is_cloud else reply.cloud_payload is None
    for tokens in (reply.prompt_tokens, reply.output_tokens):
        assert tokens is None or (isinstance(tokens, int) and tokens >= 0)
    assert reply.earlier_attempts == ()


@pytest.mark.parametrize("kind", ["fake", "ollama", "gemini"])
def test_history_with_result_is_refused_by_every_provider(cfg, server, kind):
    p = {"fake": lambda: FakeProvider([CALL]), "ollama": lambda: provider(cfg, server), "gemini": lambda: _gemini(cfg)}[kind]()
    bad = (Exchange("Ile?", {**CALL, "result": {"energy_kwh": 1234.5}}),)
    with pytest.raises(ValueError):
        p.choose_tool("A przedwczoraj?", bad, NOW)
    assert not FakeOllama.bodies
