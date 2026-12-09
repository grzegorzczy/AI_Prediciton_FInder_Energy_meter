"""E6 k6 (D10, O2, U4) i k8: pulpit „Czat AI” (ramka ze stroną czatu) i link w nagłówku – bez Grafany i bez bazy.

Od k8 (9.12) jeden zestaw pulpitów: grafana/dashboards/ z pulpitem „Czat AI” i linkami do czatu (adresy produkcji z
config/chat.yaml web.*); katalog grafana/dashboards-chat/ usunięty, Grafana na aip-test czyta ten sam zestaw (review k6 U10).
"""
from __future__ import annotations

import json
import re

import yaml

from grafana_support import CHAT_STEM, DASH_DIR, REPO, load_generator

COMPOSE_TEST = REPO / "docker-compose.test.yml"
FORBIDDEN = re.compile(r"przewidywani\w* awari|predykcj\w* awari|predict", re.IGNORECASE)


def _repo_set() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(DASH_DIR.glob("*.json"))}


def _web() -> dict:
    return yaml.safe_load((REPO / "config" / "chat.yaml").read_text(encoding="utf-8"))["web"]


def _service_names() -> set[str]:
    names = set()
    for path in (REPO / "docker-compose.yml", COMPOSE_TEST):
        services = yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
        names |= set(services)
        names |= {s.get("container_name") for s in services.values() if s.get("container_name")}
    return names


def test_k8_one_set_with_chat_in_production():
    generator = load_generator()
    assert generator.CHAT_IN_PRODUCTION is True
    assert not (REPO / "grafana" / "dashboards-chat").exists()
    assert set(generator.outputs()) == {generator.OUT}
    assert (DASH_DIR / f"{CHAT_STEM}.json").exists()


def test_production_set_is_data_set_plus_chat_links_and_dashboard():
    generator = load_generator()
    plain = {name: json.loads(text) for name, text in generator.render_set(False).items()}
    repo = _repo_set()
    assert set(repo) == set(plain) | {CHAT_STEM}
    for name, dash in plain.items():
        extra = repo[name]["links"][len(dash["links"]):]
        assert repo[name]["links"][:len(dash["links"])] == dash["links"], name
        assert [link["title"] for link in extra] == ["Czat AI", "Czat AI (osobne okno)"], name
        assert {k: v for k, v in repo[name].items() if k != "links"} == {k: v for k, v in dash.items() if k != "links"}, name


def test_chat_dashboard_frame_points_to_production_browser_address():
    generator = load_generator()
    chat_url = _web()["chat_url"]
    assert chat_url == "http://jumo-ipc:8080"
    dash = _repo_set()[CHAT_STEM]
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
    for d in _repo_set().values():
        links = {link["title"]: link for link in d["links"]}
        assert links["Czat AI"]["url"] == "/d/aip-czat" and not links["Czat AI"]["targetBlank"]
        assert links["Czat AI (osobne okno)"]["url"] == chat_url + "/" and links["Czat AI (osobne okno)"]["targetBlank"]
    assert not FORBIDDEN.search(json.dumps(dash, ensure_ascii=False))


def test_grafanas_with_the_chat_dashboard_allow_html_panels():
    """O2: GF_PANELS_DISABLE_SANITIZE_HTML=true w produkcyjnej Grafanie (od k8) i w grafana-chat na aip-test."""
    prod = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert prod["grafana"]["environment"]["GF_PANELS_DISABLE_SANITIZE_HTML"] == "true"
    assert "./grafana/dashboards:/etc/grafana/dashboards:ro" in prod["grafana"]["volumes"]
    services = yaml.safe_load(COMPOSE_TEST.read_text(encoding="utf-8"))["services"]
    with_flag = {n for n, s in services.items() if str((s.get("environment") or {}).get("GF_PANELS_DISABLE_SANITIZE_HTML")) == "true"}
    assert with_flag == {"grafana-chat"}
    gc = services["grafana-chat"]
    assert "./grafana/dashboards:/etc/grafana/dashboards:ro" in gc["volumes"] and gc["profiles"] == ["chat"]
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
