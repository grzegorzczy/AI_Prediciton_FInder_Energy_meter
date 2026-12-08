"""E6 k6 (D10, O2, U4): pulpit „Czat AI” (ramka ze stroną czatu) i link w nagłówku – bez Grafany i bez bazy.

Do k8 zestaw z czatem jest tylko w grafana/dashboards-chat/ (Grafana na aip-test, profil aip_test); grafana/dashboards/
(produkcja, wczytuje zmiany sama po git pull) bez zmian, dopóki CHAT_IN_PRODUCTION = False. Zrzut osadzenia w Grafanie 13.0.2 –
ręcznie na aip-test (tests/run-chat-k6.sh).
"""
from __future__ import annotations

import json
import re

import yaml

from grafana_support import DASH_DIR, REPO, load_generator

CHAT_DIR = REPO / "grafana" / "dashboards-chat"
COMPOSE_TEST = REPO / "docker-compose.test.yml"
FORBIDDEN = re.compile(r"przewidywani\w* awari|predykcj\w* awari|predict", re.IGNORECASE)


def _chat_set() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(CHAT_DIR.glob("*.json"))}


def _service_names() -> set[str]:
    names = set()
    for path in (REPO / "docker-compose.yml", COMPOSE_TEST):
        services = yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
        names |= set(services)
        names |= {s.get("container_name") for s in services.values() if s.get("container_name")}
    return names


def test_chat_set_in_repo_equals_generator_output():
    generator = load_generator()
    rendered = generator.render_chat()
    assert {p.stem for p in CHAT_DIR.glob("*.json")} == set(rendered)
    for name, text in rendered.items():
        assert (CHAT_DIR / f"{name}.json").read_text(encoding="utf-8") == text, f"dashboards-chat/{name}.json"


def test_production_set_has_no_chat_until_k8():
    generator = load_generator()
    assert generator.CHAT_IN_PRODUCTION is False
    assert not (DASH_DIR / "czat.json").exists()
    for p in DASH_DIR.glob("*.json"):
        text = p.read_text(encoding="utf-8")
        assert "aip-czat" not in text and "Czat AI" not in text and "<iframe" not in text, p.name


def test_chat_set_is_production_set_plus_chat_links_and_dashboard():
    prod = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in DASH_DIR.glob("*.json")}
    chat = _chat_set()
    assert set(chat) == set(prod) | {"czat"}
    for name, dash in prod.items():
        extra = chat[name]["links"][len(dash["links"]):]
        assert chat[name]["links"][:len(dash["links"])] == dash["links"], name
        assert [link["title"] for link in extra] == ["Czat AI", "Czat AI (osobne okno)"], name
        assert {k: v for k, v in chat[name].items() if k != "links"} == {k: v for k, v in dash.items() if k != "links"}, name


def test_chat_dashboard_frame_points_to_browser_address_from_config():
    generator = load_generator()
    web = yaml.safe_load((REPO / "config" / "chat.yaml").read_text(encoding="utf-8"))["web"]
    chat_url = web["profiles"]["aip_test"]["chat_url"]
    dash = _chat_set()["czat"]
    assert dash["uid"] == generator.CHAT_UID == "aip-czat" and dash["title"] == "Czat AI"
    assert dash["timepicker"] == {"hidden": True} and dash["templating"]["list"] == []
    html = [p for p in dash["panels"] if p["type"] == "text" and p["options"]["mode"] == "html"]
    assert len(html) == 1
    src = re.findall(r'<iframe src="([^"]+)"', html[0]["options"]["content"])
    assert src == [chat_url + "/"]
    host = re.match(r"https?://([^:/]+)", src[0]).group(1)
    assert host not in _service_names() and host not in ("localhost", "127.0.0.1"), host    # U4: adres z przeglądarki
    assert all(p["gridPos"]["w"] == 24 for p in dash["panels"])
    assert html[0]["gridPos"]["h"] >= 20
    for d in _chat_set().values():
        links = {link["title"]: link for link in d["links"]}
        assert links["Czat AI"]["url"] == "/d/aip-czat" and not links["Czat AI"]["targetBlank"]
        assert links["Czat AI (osobne okno)"]["url"] == chat_url + "/" and links["Czat AI (osobne okno)"]["targetBlank"]
    assert not FORBIDDEN.search(json.dumps(dash, ensure_ascii=False))


def test_only_the_test_grafana_disables_html_sanitizing():
    """O2: GF_PANELS_DISABLE_SANITIZE_HTML=true tylko w Grafanie z pulpitem czatu na aip-test; produkcja bez zmian do k8."""
    prod = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "GF_PANELS_DISABLE_SANITIZE_HTML" not in prod
    services = yaml.safe_load(COMPOSE_TEST.read_text(encoding="utf-8"))["services"]
    with_flag = {n for n, s in services.items() if str((s.get("environment") or {}).get("GF_PANELS_DISABLE_SANITIZE_HTML")) == "true"}
    assert with_flag == {"grafana-chat"}
    gc = services["grafana-chat"]
    assert "./grafana/dashboards-chat:/etc/grafana/dashboards:ro" in gc["volumes"] and gc["profiles"] == ["chat"]
    assert services["chat"]["profiles"] == ["chat"] and services["chat"]["environment"]["CHAT_LLM"] == "fake"
    assert services["chat"]["environment"]["CHAT_WEB_PROFILE"] == "aip_test"


def test_ports_of_test_profile_match_config():
    """Adresy profilu aip_test (config) = porty opublikowane przez usługi chat i grafana-chat w docker-compose.test.yml."""
    web = yaml.safe_load((REPO / "config" / "chat.yaml").read_text(encoding="utf-8"))["web"]
    services = yaml.safe_load(COMPOSE_TEST.read_text(encoding="utf-8"))["services"]
    prof = web["profiles"]["aip_test"]
    for service, url, inner in (("chat", prof["chat_url"], str(web["port"])), ("grafana-chat", prof["grafana_url"], "3000")):
        [spec] = services[service]["ports"]
        bind, published, target = str(spec).rsplit(":", 2)
        assert bind == "${AIP_TEST_BIND:-100.102.169.119}", spec            # U1: tylko adres Tailscale (jumo-ipc)
        assert published == url.rsplit(":", 1)[1] and target == inner, spec


def test_generator_refuses_urls_outside_the_rule(tmp_path):
    """U8: adres z configu trafia do <iframe> i markdown – generator sprawdza go tą samą regułą co chat.config."""
    import pytest

    generator = load_generator()
    for bad in ('http://jumo-ipc:8080/"><script>', "javascript:alert(1)", "http://jumo-ipc:8080/x", "http://a:99999",
                "http://u:p@jumo-ipc:8080"):
        cfg = tmp_path / "chat.yaml"
        cfg.write_text(yaml.safe_dump({"web": {"grafana_url": "http://jumo-ipc:3000", "chat_url": bad}}), encoding="utf-8")
        with pytest.raises(ValueError):
            generator.chat_urls(None, cfg)
    assert generator.chat_urls("aip_test") == ("http://jumo-ipc:13000", "http://jumo-ipc:18080")
