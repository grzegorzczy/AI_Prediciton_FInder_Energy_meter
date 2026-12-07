"""E6-k7: „zero ruchu przy wyłączonej chmurze” (D9) – przechwycenie gniazd w teście.

Każda próba połączenia albo zapytania DNS w trakcie testu jest zapisywana i przerywana. Przy cloud.enabled: false pełny przebieg
wyboru dostawcy (pytanie lokalne, pytanie z przełącznikiem chmury, próba utworzenia dostawcy, ponowny import modułów) nie może
zrobić ani jednej próby. Druga część („kontener chat w sieci bez wyjścia”) – na aip-test w k7 (śr 9.12), poza pytestem.
"""
from __future__ import annotations

import socket
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from chat.llm import base, cloud, cloud_choice, quota, select
from chat.llm.base import CloudDisabled, LLMProvider, LLMReply, tool_schema_text

NOW = datetime(2026, 12, 7, 10, 15, tzinfo=ZoneInfo("Europe/Warsaw"))
DISABLED = {"enabled": False, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "response_schema_field": "responseJsonSchema",
            "thinking_level_case": "lower",
            "quota_file": "/var/lib/chat/cloud_quota.json", "models": [{"id": "gemini-test", "name": "Gemini test", "rpm": 5,
                                                                         "rpd": 20, "thinking": "low"}]}


@dataclass(frozen=True)
class Dev:
    id: str
    name: str
    kind: str
    metrics: frozenset


SCHEMA = tool_schema_text([Dev("sim_chlodnia", "Chłodnia", "energy_meter", frozenset({"active_power"}))])


class Local(LLMProvider):
    name = "fake"

    def __init__(self):
        self.calls = 0

    def choose_tool(self, question, history, now):
        self.calls += 1
        return LLMReply({"tool": "device_status", "args": {"device": "sim_chlodnia"}}, "fake", "fake")

    def write_sql(self, question, schema_text, now):
        self.calls += 1
        return LLMReply("SELECT 1", "fake", "fake")


@pytest.fixture
def egress(monkeypatch):
    """Lista prób połączeń (adres, sposób). Każda próba kończy się OSError – nic nie wychodzi nawet przy błędzie w kodzie."""
    attempts: list[tuple] = []

    def blocked(kind):
        def _blocked(*args, **kwargs):
            attempts.append((kind, args[1:] if kind.startswith("socket.") else args))
            raise OSError(f"test: połączenie zablokowane ({kind})")
        return _blocked

    monkeypatch.setattr(socket.socket, "connect", blocked("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", blocked("socket.connect_ex"))
    monkeypatch.setattr(socket.socket, "sendto", blocked("socket.sendto"))
    monkeypatch.setattr(socket, "create_connection", blocked("create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", blocked("getaddrinfo"))
    return attempts


def test_detector_sees_connections(egress):
    """Kontrola samego testu: przechwycenie widzi połączenie z urllib i bezpośrednie gniazdo."""
    with pytest.raises(OSError):
        urllib.request.urlopen("http://127.0.0.1:9/", timeout=1)
    with pytest.raises(OSError):
        socket.create_connection(("192.0.2.1", 443), timeout=1)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(OSError):
            s.connect(("127.0.0.1", 9))
    finally:
        s.close()
    assert len(egress) >= 3


def test_local_question_with_cloud_disabled_makes_no_connection(egress):
    local, created = Local(), []
    factory = lambda c: created.append(1) or cloud.GeminiProvider(DISABLED, SCHEMA, model=c, env={"GEMINI_API_KEY": "k"})  # noqa: E731,E501
    reply = select.choose_tool(DISABLED, False, local, factory, "Jaki jest stan chłodni?", [], NOW)
    assert reply.value["tool"] == "device_status" and not reply.sent_to_cloud
    select.write_sql(DISABLED, False, local, factory, "Która doba miała największe zużycie?", "chat_devices(id)", NOW)
    assert local.calls == 2 and created == [] and egress == []


def test_cloud_switch_with_cloud_disabled_makes_no_connection(egress):
    local, created = Local(), []
    factory = lambda c: created.append(1) or cloud.GeminiProvider(DISABLED, SCHEMA, model=c, env={"GEMINI_API_KEY": "k"})  # noqa: E731,E501
    with pytest.raises(CloudDisabled):
        select.choose_tool(DISABLED, True, local, factory, "Jaki jest stan chłodni?", [], NOW)
    with pytest.raises(CloudDisabled):
        select.write_sql(DISABLED, True, local, factory, "Ile?", "chat_devices(id)", NOW)
    assert created == [] and local.calls == 0 and egress == []            # bez zastępstwa lokalnego i bez dostawcy chmury


@pytest.mark.parametrize("cfg", [DISABLED, {**DISABLED, "enabled": None}, {**DISABLED, "enabled": "true"}, {}, None])
def test_disabled_cloud_provider_cannot_be_created(egress, cfg):
    with pytest.raises(CloudDisabled):
        cloud.GeminiProvider(cfg, SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": "k"})
    with pytest.raises(CloudDisabled):
        select.provider_for(cfg, True, Local(), lambda c: pytest.fail("fabryka nie może być wołana"))
    assert egress == []


def test_provider_switched_off_after_creation_sends_nothing(egress):
    """Druga linia w `_post`: obiekt sprawdza cloud.enabled przed każdym wysłaniem – po wyłączeniu w konfiguracji nie otwiera
    gniazda."""
    enabled = {**DISABLED, "enabled": True}
    provider = cloud.GeminiProvider(enabled, SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": "k"})       # tworzenie bez sieci
    assert egress == []
    enabled["enabled"] = False
    with pytest.raises(CloudDisabled):
        provider.choose_tool("Jaki jest stan chłodni?", [], NOW)
    with pytest.raises(CloudDisabled):
        provider.write_sql("Ile?", "chat_devices(id)", NOW)
    assert egress == []


def test_preview_makes_no_connection(egress):
    enabled = {**DISABLED, "enabled": True}
    provider = cloud.GeminiProvider(enabled, SCHEMA, model="gemini-test", env={"GEMINI_API_KEY": "k"})
    provider.preview_choose_tool("Jaki jest stan chłodni?", [], NOW)
    provider.preview_write_sql("Ile?", "chat_devices(id)", NOW)
    assert egress == []


IMPORT_CHECK = """
import socket, sys
sys.path.insert(0, sys.argv[1])
attempts = []
def blocked(*a, **k):
    attempts.append(a)
    raise OSError("blocked")
socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = blocked
socket.create_connection = socket.getaddrinfo = blocked
import chat.llm.base, chat.llm.cloud, chat.llm.cloud_choice, chat.llm.quota, chat.llm.select, chat.chatlog
print(len(attempts))
"""


def test_importing_llm_modules_makes_no_connection():
    """Świeży proces (bez modułów załadowanych przez inne testy): import dostawców i dziennika nie otwiera gniazda."""
    src = Path(base.__file__).resolve().parents[2]
    out = subprocess.run([sys.executable, "-I", "-c", IMPORT_CHECK, str(src)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "0"


def test_repo_config_cloud_disabled_full_run(egress, cfg):
    """Config z repo (cloud.enabled: false): pytanie lokalne i z przełącznikiem chmury – zero prób połączeń."""
    assert cfg.cloud["enabled"] is False
    local = Local()
    schema = tool_schema_text(cfg.devices.values())
    factory = lambda choice: cloud.GeminiProvider(cfg.cloud, schema, model=choice)              # noqa: E731
    select.choose_tool(cfg.cloud, False, local, factory, "Jaki jest stan chłodni?", [], NOW)
    with pytest.raises(CloudDisabled):
        select.choose_tool(cfg.cloud, True, local, factory, "Jaki jest stan chłodni?", [], NOW)
    with pytest.raises(CloudDisabled):
        cloud.GeminiProvider(cfg.cloud, schema, model=cfg.cloud["models"][0]["id"], env={"GEMINI_API_KEY": "k"})
    assert local.calls == 1 and egress == []


def test_cloud_choice_with_cloud_disabled_makes_no_connection(egress, tmp_path):
    """Decyzja 7.12: wybór modelu (Automatycznie / konkretny) przy wyłączonej chmurze – obiekt nie powstaje, licznik nic nie liczy."""
    book = quota.QuotaBook(quota.limits_from_config(DISABLED), tmp_path / "q.json")
    for choice in (cloud_choice.AUTO, "gemini-test"):
        with pytest.raises(CloudDisabled):
            cloud_choice.CloudChoice(DISABLED, book, lambda m, b: pytest.fail("fabryka nie może być wołana"), choice,
                                     ZoneInfo("Europe/Warsaw"))
    assert book.status("gemini-test").used_today == 0 and egress == []
