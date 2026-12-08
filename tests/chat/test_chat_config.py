"""E6-k1: config/chat.yaml – walidator, wartości [po pomiarze], zgodność z devices.yaml i site.yaml."""
from __future__ import annotations

import copy
import os
import subprocess
import sys

import pytest
import yaml

from chat.config import MEASUREMENT_KEYS, SIM_METER_METRICS, load_config_dicts, main
from chat.errors import ConfigError
from dbtools import REPO


def load(chat, devices, site, **kw):
    return load_config_dicts(chat, devices, site, **kw)


def test_repo_config_loads(cfg):
    assert cfg.timezone.key == "Europe/Warsaw"
    assert {d.kind for d in cfg.devices.values()} == {"energy_meter", "pump"}
    assert cfg.cloud["enabled"] is False and cfg.cloud["provider"] == "gemini"              # D9, O1
    assert cfg.limits["minute_data_days"] == 92 and cfg.limits["daily_data_days"] == 366
    assert cfg.limits["hourly_csv_days"] == 31 and cfg.limits["raw_measurements_days"] == 31  # U2
    assert cfg.quality["voltage"] == {"nominal": 230, "band_pct": 10}                         # = zmienne pulpitu „Jakość”
    assert cfg.llm["temperature"] == 0 and cfg.llm["strict_schema"] is False


def test_measurement_values_filled_from_the_report(raws):
    """Po raporcie e6-pomiary-wstepne.md (7.12) repo ma komplet wartości [po pomiarze] – start --strict możliwy."""
    cfg = load(*raws, require_complete=True)
    assert cfg.pending == ()
    llm = cfg.llm
    assert [m["name"] for m in llm["models"]] == ["gemma3:4b", "qwen2.5:3b", "llama3.2:3b"]      # qwen3.5:4b poza Z8
    assert llm["default_model"] == "gemma3:4b" and llm["num_ctx"] == 8192 and llm["num_thread"] == 3
    assert llm["keep_alive"] == "-1"
    assert cfg.thread["max_exchanges"] == 6
    assert cfg.response_time_target == {"p50_s": 20, "p95_s": 45, "sql_p95_s": 150}     # SQL: review k5b


def test_sql_target_not_shorter_than_tool_path_target(raws):
    chat, devices, site = raws
    chat = copy.deepcopy(chat)
    chat["response_time_target"]["sql_p95_s"] = 30
    with pytest.raises(ConfigError, match="ścieżki SQL"):
        load(chat, devices, site)


def blank(chat):
    chat = copy.deepcopy(chat)
    chat["llm"].update(models=None, default_model=None, num_ctx=None, num_thread=None, keep_alive=None)
    chat["thread"]["max_exchanges"] = None
    chat["response_time_target"].update(p50_s=None, p95_s=None)
    return chat


def test_cloud_models_with_limits_from_ai_studio(raws):
    """Decyzja Grzegorza 7.12: kolejność trybu „Automatycznie” i limity przepisane z AI Studio; chmura domyślnie wyłączona."""
    cloud = load(*raws).cloud
    assert cloud["enabled"] is False and cloud["response_schema_field"] == "responseJsonSchema"
    assert cloud["thinking_level_case"] == "lower"                       # decyzja 7.12
    assert [(m["id"], m["rpm"], m["rpd"], m["thinking"]) for m in cloud["models"]] == [
        ("gemini-3.8-flash", 5, 20, "low"), ("gemini-3.5-flash-lite", 15, 500, "minimal"),
        ("gemini-3.1-flash-lite", 15, 500, "minimal")]          # najniższy poziom myślenia wg dokumentacji Gemini (7.12)
    assert cloud["quota_file"].startswith("/var/lib/chat/")


def test_strict_load_refuses_missing_measurement_values(raws):
    chat, devices, site = raws
    assert load(blank(chat), devices, site).pending == MEASUREMENT_KEYS
    with pytest.raises(ConfigError, match=r"\[po pomiarze\].*llm\.models"):
        load(blank(chat), devices, site, require_complete=True)


def complete(chat):
    chat = copy.deepcopy(chat)
    chat["llm"].update(models=[{"name": "qwen2.5:3b", "digest": "cd232a7a8d590449a99eb8fe29b614ef9bf3624d2d17faa496e1135ba4188be0"}],
                       default_model="qwen2.5:3b", num_ctx=8192,
                       num_thread=3, keep_alive="-1")
    chat["thread"]["max_exchanges"] = 6
    chat["response_time_target"].update(p50_s=20, p95_s=45)
    return chat


def test_complete_config_passes_strict(raws):
    chat, devices, site = raws
    cfg = load(complete(chat), devices, site, require_complete=True)
    assert cfg.pending == ()


@pytest.mark.parametrize("change, msg", [
    (lambda c: c["llm"].update(models=[{"name": "gpt-oss:120b-cloud", "digest": "abcdef123456"}]), "chmurze Ollamy"),
    (lambda c: c["llm"].update(default_model="llama3.2:3b"), "nie jest na liście"),
    (lambda c: c["llm"].update(models=[{"name": "qwen2.5:3b", "digest": "latest"}]), "sha256"),
    (lambda c: c["llm"].update(models=[{"name": "qwen2.5:3b", "digest": "357c53fb659c"}]), "sha256"),        # C6: pełny skrót
    (lambda c: c["llm"].update(ollama_url="https://ollama.com/api"), "lokalna Ollama"),                     # C6
    (lambda c: c["llm"].update(keep_alive="forever"), "keep_alive"),
    (lambda c: c["llm"].update(temperature=0.7), "temperature"),
    (lambda c: c["llm"].update(provider="openai"), "tylko ollama"),
    (lambda c: c["llm"].update(colour="red"), "nieznane pola"),
    (lambda c: c.update(extra={}), "nieznane pola"),
    (lambda c: c["limits"].update(minute_data_days=0), "dodatnia"),
    (lambda c: c["limits"].pop("table_rows"), "table_rows"),
    (lambda c: c["response_time_target"].update(p50_s=50, p95_s=45), "p50 większe"),
    (lambda c: c["cloud"].update(enabled=True, models=[]), "co najmniej jeden model"),
    (lambda c: c["cloud"].update(model="gemini-3.8-flash"), "nieznane pola"),
    (lambda c: c["cloud"]["models"].append(dict(c["cloud"]["models"][0])), "powtórzony"),
    (lambda c: c["cloud"]["models"][0].update(id="gemini-3.9-flash-preview"), "tylko modele stabilne"),
    (lambda c: c["cloud"]["models"][0].update(id="gemini-flash-latest"), "tylko modele stabilne"),
    (lambda c: c["cloud"]["models"][0].update(id="../../evil"), "niepoprawna nazwa"),
    (lambda c: c["cloud"]["models"][0].update(rpd=0), "dodatnia"),
    (lambda c: c["cloud"]["models"][0].update(rpm=True), "dodatnia"),
    (lambda c: c["cloud"]["models"][0].update(rpm=30, rpd=20), "rpd mniejsze"),
    (lambda c: c["cloud"]["models"][0].pop("thinking"), "thinking"),
    (lambda c: c["cloud"]["models"][0].update(thinking="off"), "thinking"),
    (lambda c: c["cloud"]["models"][0].update(thinking="LOW"), "thinking"),
    (lambda c: c["cloud"]["models"][0].update(temperature=0), "nieznane pola"),
    (lambda c: c["cloud"]["models"][0].pop("name"), "name"),
    (lambda c: c["cloud"].update(response_schema_field="schema"), "response_schema_field"),
    (lambda c: c["cloud"].update(thinking_level_case="auto"), "thinking_level_case"),
    (lambda c: c["cloud"].pop("thinking_level_case"), "thinking_level_case"),
    (lambda c: c["cloud"].update(quota_file="cloud_quota.json"), "quota_file"),
    (lambda c: c["cloud"].update(provider="claude"), "gemini"),
    (lambda c: c["cloud"].update(api_key_env="AIza-secret-key"), "nazwa zmiennej"),
    (lambda c: c["quality"]["voltage"].update(band_pct=150), "0–100"),
    (lambda c: c["aliases"].update(sim_nowa=["nowa*"]), "nie ma takiego urządzenia"),
    (lambda c: c["aliases"].pop("sim_mieszalnik"), "bez aliasu"),
    (lambda c: c["aliases"]["sim_chlodnia"].append("pasteryzator*"), "to samo"),
    (lambda c: c["examples"].append({"question": "?", "call": {"tool": "measurement_stats",
                                     "args": {"device": "sim_pump_p101", "metric": "voltage", "period": {"kind": "today"}}}}),
     "nie mierzy"),
    (lambda c: c["examples"].append({"question": "?", "call": {"tool": "energy_summary", "args": {}}}), "bez wymaganych"),
    (lambda c: c["examples"].append({"question": "?", "call": {"tool": "nope", "args": {}}}), "nieznane narzędzie"),
    # review k1 U1: przykład nie może uczyć zgadywania urządzenia
    (lambda c: c["examples"].append({"question": "Jakie jest teraz napięcie?", "call": {"tool": "measurement_stats",
                                     "args": {"device": "finder_7m24_1", "metric": "voltage", "period": {"kind": "now"}}}}),
     "uczyłby zgadywania"),
    (lambda c: c["examples"].append({"question": "Ile zużył mieszalnik wczoraj?", "call": {"tool": "energy_summary",
                                     "args": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}}}}),
     "uczyłby zgadywania"),
    (lambda c: c["examples"].append({"question": "Ile zużył mieszalnik wczoraj?", "call": {"tool": "energy_summary",
                                     "args": {"period": {"kind": "yesterday"}}}}), "nie podaje device"),
    (lambda c: c["examples"].append({"question": "Pokaż otwarte alarmy wszystkich maszyn.", "call": {"tool": "events",
                                     "args": {"open_only": True}}}), "device: all"),
    (lambda c: c["examples"].append({"question": "Ile zużyła hala wczoraj?", "call": {"tool": "energy_summary",
                                     "args": {"device": "all", "period": {"kind": "yesterday"}}}}), "wszystkich urządzeniach"),
    (lambda c: c["examples"].append({"question": "Ile energii wczoraj?", "call": {"tool": "energy_summary",
                                     "args": {"device": "sim_mieszalnik"}}}), r"bez wymaganych parametrów \['period'\]"),
])
def test_bad_config_is_rejected_with_location(raws, change, msg):
    chat, devices, site = raws
    chat = complete(chat)
    change(chat)
    with pytest.raises(ConfigError, match=msg):
        load(chat, devices, site)


def test_bad_timezone_and_unknown_device_kind(raws):
    chat, devices, site = raws
    with pytest.raises(ConfigError, match="strefa"):
        load(chat, devices, {**site, "timezone": "Mars/Olympus"})
    devices = copy.deepcopy(devices)
    devices["devices"][0]["kind"] = "boiler"
    with pytest.raises(ConfigError, match="nieobsługiwany"):
        load(chat, devices, site)


@pytest.mark.parametrize("change, msg", [
    (lambda d: d["devices"][0].pop("source"), "source"),                                    # C6: bez zgadywania źródła
    (lambda d: d["devices"][0].update(profile="nieznany"), "bez znanego profilu"),
    (lambda d: d["devices"][0].update(source="test"), "real albo sim"),
])
def test_devices_yaml_is_not_guessed(raws, change, msg):
    chat, devices, site = raws
    devices = copy.deepcopy(devices)
    change(devices)
    with pytest.raises(ConfigError, match=msg):
        load(chat, devices, site)


def test_device_metrics_follow_devices_yaml(cfg, raws):
    _, devices, _ = raws
    finder = next(d for d in devices["devices"] if d["source"] == "real")
    real = cfg.devices[finder["id"]]
    assert {"voltage", "frequency", "thd_voltage", "meter_temperature", "reactive_energy", "reactive_ratio"} <= real.metrics
    pump = next(d for d in cfg.devices.values() if d.kind == "pump")
    assert pump.metrics == {"vibration", "bearing_temperature", "motor_current", "flow", "speed"} and not pump.has_energy
    sim = [d for d in cfg.devices.values() if d.kind == "energy_meter" and d.source == "sim"]
    assert sim and all("frequency" not in d.metrics and "reactive_energy" in d.metrics for d in sim)


def test_sim_meter_metrics_match_the_simulator():
    sys.path.insert(0, str(REPO / "services" / "simulator" / "src"))
    from simulator.samples import METER_METRICS
    published = {m for m, _ in METER_METRICS} - {"energy_import_wh"}
    assert published == set(SIM_METER_METRICS)


def test_no_secrets_and_no_device_ids_in_chat_code():
    src = REPO / "services" / "chat" / "src" / "chat"
    text = "".join(p.read_text(encoding="utf-8") for p in src.rglob("*.py"))                # także przyszłe tools/, llm/
    for word in ("finder_7m24", "sim_pasteryzator", "sim_pump", "192.168.", "AIza", "password="):
        assert word not in text, word                                       # zasady 3 i 6


def test_cli_check_and_strict(capsys, raws, tmp_path):
    args = ["--devices", str(REPO / "config" / "devices.yaml"), "--site", str(REPO / "config" / "site.yaml")]
    repo_chat = ["--chat", str(REPO / "config" / "chat.yaml")]
    assert main(["--check", *repo_chat, *args]) == 0
    out = capsys.readouterr().out
    assert out.startswith("OK:") and "do uzupełnienia po pomiarze" not in out
    assert main(["--check", "--strict", *repo_chat, *args]) == 0
    capsys.readouterr()
    empty = tmp_path / "chat.yaml"
    empty.write_text(yaml.safe_dump(blank(raws[0]), allow_unicode=True), encoding="utf-8")
    assert main(["--check", "--chat", str(empty), *args]) == 0
    assert "do uzupełnienia po pomiarze: llm.models" in capsys.readouterr().out
    assert main(["--check", "--strict", "--chat", str(empty), *args]) == 2
    assert "[po pomiarze]" in capsys.readouterr().err


def test_module_entry_point_runs():
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(REPO / "services" / "chat" / "src"),
                                                                      os.environ.get("PYTHONPATH")]))}
    res = subprocess.run([sys.executable, "-m", "chat.config", "--check"], cwd=REPO, env=env, capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert "chmura wyłączona" in res.stdout


@pytest.mark.parametrize("question, call", [
    ("Jakie alarmy są otwarte?", {"tool": "events", "args": {"open_only": True}}),                      # T6: device niewymagany
    ("Pokaż zdarzenia mieszalnika z wczoraj.", {"tool": "events", "args": {"device": "sim_mieszalnik",
                                                                           "period": {"kind": "yesterday"}}}),
    ("Raport CSV za wczoraj.", {"tool": "csv_report", "args": {"report": "energy_daily", "period": {"kind": "yesterday"}}}),
    ("Prognoza zużycia na ten miesiąc.", {"tool": "energy_forecast", "args": {}}),                     # T11: domyślnie all
    ("Stan techniczny P-101.", {"tool": "pump_condition", "args": {"device": "sim_pump_p101"}}),        # T7: pump_device
    ("Ile zużyły wszystkie maszyny wczoraj?", {"tool": "energy_summary", "args": {"device": "all",
                                                                                 "period": {"kind": "yesterday"}}}),
])
def test_example_device_rule_accepts_correct_examples_c4(raws, question, call):
    # review k1 U1 (reviewer C4): reguła „urządzenie z pytania” nie odrzuca poprawnych przykładów
    chat, devices, site = raws
    chat = complete(chat)
    chat["examples"].append({"question": question, "call": call})
    assert load(chat, devices, site).examples[-1]["question"] == question
