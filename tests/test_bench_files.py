"""E6 pomiar wstępny: pliki tests/bench i docker-compose.bench*.yml bez modelu i bez Ollamy (e6-pomiary-wstepne-plan.md rozdz. 2).

Granice A1–A3: osobny projekt aip-bench (bez sieci produkcji, bez haseł), tylko SELECT kontem app_reader, bez sudo;
zasada 3: w tests/bench nie ma id urządzeń (id z config/devices.yaml przy starcie).
"""
from __future__ import annotations

import csv
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml

REPO = Path(os.environ.get("REPO_DIR", "/repo"))
BENCH = REPO / "tests" / "bench"
sys.path.insert(0, str(BENCH))

import llm_bench  # noqa: E402
import summarize  # noqa: E402

DEVICES_YAML = REPO / "config" / "devices.yaml"
SCRIPTS = sorted(BENCH.glob("*.sh"))


@pytest.fixture(scope="module")
def cfg():
    return llm_bench.load_devices(DEVICES_YAML)


@pytest.fixture(scope="module")
def catalog():
    return llm_bench.load_catalog()


@pytest.fixture(scope="module")
def questions(cfg):
    return llm_bench.load_questions(cfg["devices"])


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((REPO / "docker-compose.bench.yml").read_text(encoding="utf-8"))


# --- katalog i pytania --------------------------------------------------------------------------------------------------------

def test_catalog_tools_are_unique_and_include_control_options(catalog):
    names = [t["name"] for t in catalog["tools"]]
    assert len(names) == len(set(names))
    assert {"sql", "clarify", "out_of_scope"} <= set(names)
    assert len(names) == 14                                   # T1–T11 + 3 opcje sterujące (D3)
    for tool in catalog["tools"]:
        assert tool["description"] and isinstance(tool["args"], dict), tool["name"]


def test_router_questions_cover_q01_q20_and_r1_r5(questions):
    ids = [q["id"] for q in questions["router"]]
    assert ids == [f"Q{i:02d}" for i in range(1, 21)] + [f"R{i}" for i in range(1, 6)]
    all_ids = ids + [q["id"] for section in ("sql", "thread", "docs") for q in questions[section]]
    assert len(all_ids) == len(set(all_ids))


def test_expected_tools_and_period_kinds_are_in_the_catalog(questions, catalog):
    names = {t["name"] for t in catalog["tools"]}
    kinds = set(catalog["period_kinds"])
    for q in questions["router"]:
        assert set(q["tools"]) <= names, q["id"]
        assert q.get("period") is None or q["period"] in kinds, q["id"]
        assert q.get("previous") is None or q["previous"] in {x["id"] for x in questions["router"]}, q["id"]


def test_device_fragments_resolve_to_exactly_one_device(questions, cfg):
    ids = {d["id"] for d in cfg["devices"]}
    for q in questions["router"]:
        assert q["device_id"] in ids | {"all", None}, q["id"]


def test_ambiguous_fragment_is_rejected(cfg):
    with pytest.raises(ValueError):
        llm_bench.resolve_device("a", cfg["devices"])            # pasuje do wielu nazw


def test_no_device_ids_in_bench_files(cfg):
    ids = {d["id"] for d in cfg["devices"]} | {cfg["plc_id"]}
    files = [p for p in BENCH.iterdir() if p.is_file()] + list(REPO.glob("docker-compose.bench*.yml"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        for device_id in ids:
            assert device_id not in text, f"{device_id} w {path.name} (zasada 3)"


def test_ids_mode_reads_plc_link_metric_and_real_meters(cfg):
    raw = yaml.safe_load(DEVICES_YAML.read_text(encoding="utf-8"))
    assert cfg["plc_id"] == raw["plc"]["id"] and cfg["link_metric"] == raw["plc"]["link_metric"]
    meters = [d for d in cfg["devices"] if d["kind"] == "energy_meter" and d["source"] == "real"]
    assert meters, "brak licznika real – S1/impact_report bez licznika"


# --- prompty i odpowiedź -------------------------------------------------------------------------------------------------------

def test_router_prompt_has_no_placeholders_and_lists_every_device(catalog, cfg):
    prefix = llm_bench.router_prefix(catalog, cfg["devices"])
    assert not re.search(r"\{\{[A-Z_]+\}\}", prefix)                  # samo `}}` to zagnieżdżony JSON przykładów
    for d in cfg["devices"]:
        assert d["id"] in prefix and d["name"] in prefix
    for t in catalog["tools"]:
        assert f"- {t['name']}:" in prefix


def test_router_suffix_carries_previous_call_and_history():
    prev = {"question": "Ile?", "call": {"tool": "energy_summary", "args": {"device": "x"}}}
    text = llm_bench.router_suffix("A przedwczoraj?", previous=prev, history=[("Q", {"tool": "events", "args": {}})])
    assert text.startswith("Now: ") and text.endswith("Question: A przedwczoraj?")
    assert "Previous call:" in text and "Earlier call:" in text


def test_response_schema_enum_is_the_catalog(catalog):
    schema = llm_bench.response_schema(catalog)
    assert schema["properties"]["tool"]["enum"] == [t["name"] for t in catalog["tools"]]
    assert schema["required"] == ["tool", "args"]


def test_judge_marks_json_tool_device_and_period(questions, catalog):
    q = questions["router"][0]
    good = json.dumps({"tool": q["tools"][0], "args": {"device": q["device_id"], "period": {"kind": q["period"]}}})
    row = {}
    llm_bench.judge(row, good, q, catalog)
    assert (row["json_ok"], row["tool_hit"], row["device_hit"], row["period_hit"]) == (1, 1, 1, 1)
    for bad in ("not json", json.dumps({"tool": "nope", "args": {}}), json.dumps(["x"])):
        row = {}
        llm_bench.judge(row, bad, q, catalog)
        assert row["json_ok"] == 0


def test_options_and_think_flag(monkeypatch):
    args = llm_bench.parse_args(["--mode", "router", "--model", "qwen3.5:4b", "--num-ctx", "4096", "--num-thread", "3"])
    assert llm_bench.options(args) == {"temperature": 0, "seed": llm_bench.SEED, "num_ctx": 4096, "num_thread": 3}
    sent = []
    monkeypatch.setattr(llm_bench, "post", lambda path, body: sent.append(body) or {"message": {"content": "{}"}})
    llm_bench.chat(args, "s", "u")
    args.model = "gemma3:4b"
    llm_bench.chat(args, "s", "u")
    assert sent[0]["think"] is False and "think" not in sent[1]


def test_docs_chunks_and_context(monkeypatch):
    monkeypatch.setattr(llm_bench, "DOCS", REPO / "docs")
    chunks = llm_bench.doc_chunks()
    assert len(chunks) >= 200                                 # tryb embed: 200 fragmentów
    assert all(0 < len(text) <= 800 for _, text in chunks)
    ctx = llm_bench.docs_context("Co oznacza kod błędu 161 licznika?")
    assert 1000 < len(ctx) <= 5500 + 300


def test_control_files_stop_and_pause(tmp_path):
    args = llm_bench.parse_args(["--mode", "router", "--control-dir", str(tmp_path)])
    assert llm_bench.control(args) is True
    (tmp_path / "STOP").touch()
    (tmp_path / "PAUSE").touch()                              # STOP wygrywa z PAUSE (bez zawieszenia)
    assert llm_bench.control(args) is False


class FakeOllama(http.server.BaseHTTPRequestHandler):
    """Atrapa /api/chat, /api/embed i /api/generate: zawsze poprawne wywołanie energy_summary."""
    bodies: list[dict] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.bodies.append(body)
        if self.path == "/api/embed":
            data = {"embeddings": [[0.0]] * len(body["input"]), "total_duration": 10**9, "prompt_eval_count": 5}
        else:
            content = json.dumps({"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}})
            data = {"message": {"content": content}, "load_duration": 10**8, "prompt_eval_count": 2000,
                    "prompt_eval_duration": 4 * 10**9, "eval_count": 30, "eval_duration": 3 * 10**9,
                    "total_duration": 7 * 10**9}
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def test_client_end_to_end_against_a_fake_ollama(tmp_path, monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm_bench, "OLLAMA_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setattr(llm_bench, "CONFIG", DEVICES_YAML)
    monkeypatch.setattr(llm_bench, "DOCS", REPO / "docs")
    out = tmp_path / "results.csv"
    common = ["--model", "qwen2.5:3b", "--out", str(out), "--control-dir", str(tmp_path), "--phase", "A"]
    try:
        assert llm_bench.main(["--mode", "router", "--cold", "--repeat", "1", "--limit", "3", *common]) == 0
        assert llm_bench.main(["--mode", "concurrent", *common]) == 0
        assert llm_bench.main(["--mode", "embed", *common]) == 0
    finally:
        server.shutdown()
    with out.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    modes = [r["mode"] for r in rows]
    assert modes[:4] == ["cold", "router", "router", "router"] and modes.count("concurrent") == 2
    assert modes.count("embed") == 25                         # 200 fragmentów po 8
    router = [r for r in rows if r["mode"] in ("cold", "router")]
    assert all(r["http_ok"] == "1" and r["json_ok"] == "1" and r["prompt_s"] == "4.000" for r in router)
    assert router[1]["qid"] == "Q01" and router[1]["tool_hit"] == "1" and router[1]["device_hit"] == "0"
    chat = [b for b in FakeOllama.bodies if "messages" in b]
    assert all(b["format"]["properties"]["tool"]["enum"] and b["options"]["temperature"] == 0 for b in chat)
    assert {"model", "keep_alive"} <= set(FakeOllama.bodies[0]) and FakeOllama.bodies[0]["keep_alive"] == 0   # --cold


# --- compose ------------------------------------------------------------------------------------------------------------------

def test_compose_is_a_separate_project_without_production_links(compose):
    raw = json.dumps(compose)                                  # bez komentarzy (opisują granice słowami)
    assert compose["name"] == "aip-bench"
    assert "aip_backend" not in raw and "backend" not in raw and "env_file" not in raw and ".env" not in raw
    assert "networks" not in compose                          # tylko domyślna sieć projektu aip-bench_default
    for name, svc in compose["services"].items():
        assert "depends_on" not in svc and "networks" not in svc and "env_file" not in svc, name
        assert svc["mem_limit"] and svc["memswap_limit"] == svc["mem_limit"], name
        assert svc.get("restart") == "no", name
        for port in svc.get("ports", []):
            assert port.startswith("127.0.0.1:"), name


def test_ollama_service_limits_and_volume(compose):
    svc = compose["services"]["ollama"]
    assert re.fullmatch(r"ollama/ollama:[^@ ]+@sha256:[0-9a-f]{64}", svc["image"])   # przypięty w B0 (5.12)
    assert svc["mem_limit"] == "7g" and svc["cpu_shares"] == 128 and "BENCH_CPUS" in str(svc["cpus"])
    env = svc["environment"]
    # k5b: jeden slot domyślnie; dwa tylko na czas pomiaru (BENCH_NUM_PARALLEL=2, tests/k5b-measure.sh)
    assert env["OLLAMA_NUM_PARALLEL"] == "${BENCH_NUM_PARALLEL:-1}" and env["OLLAMA_CONTEXT_LENGTH"] == "8192"
    assert env["LLAMA_ARG_CACHE_RAM"] == "${BENCH_CACHE_RAM:-8192}"                 # review k5b: pomiar 1536 MiB przed k8
    assert compose["volumes"]["ollama"]["name"] == "aip_ollama"


def test_bench_client_mounts_inputs_read_only(compose):
    svc = compose["services"]["bench"]
    assert svc["profiles"] == ["client"] and svc["image"] == "aip-pytest:local"
    mounts = {v.split(":")[-2] if v.count(":") >= 2 else v: v for v in svc["volumes"]}
    for target in ("/bench", "/config/devices.yaml", "/docs"):
        assert mounts[target].endswith(":ro"), target
    assert "PASSWORD" not in json.dumps(svc)


def test_cpuset_override_only_sets_cpuset():
    data = yaml.safe_load((REPO / "docker-compose.bench-cpuset.yml").read_text(encoding="utf-8"))
    assert data == {"services": {"ollama": {"cpuset": data["services"]["ollama"]["cpuset"]}}}
    assert "BENCH_CPUSET:?" in data["services"]["ollama"]["cpuset"]


# --- SQL i skrypty ------------------------------------------------------------------------------------------------------------

FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|call|do|merge|vacuum)\b", re.I)


def statements(sql: str) -> list[str]:
    body = "\n".join(line.split("--")[0] for line in sql.splitlines())
    return [s.strip() for s in body.split(";") if s.strip()]


def test_impact_report_is_select_only():
    stmts = statements((BENCH / "impact_report.sql").read_text(encoding="utf-8"))
    assert stmts[0].lower() == "set statement_timeout = '60s'"
    for stmt in stmts[1:]:
        assert stmt.lower().startswith(("select", "with")), stmt[:60]
        assert not FORBIDDEN.search(stmt), stmt[:60]


def test_probe_query_is_select_only_with_short_window():
    text = (BENCH / "impact_probe.sh").read_text(encoding="utf-8")
    sql = re.search(r'LINK_SQL="(.*?)"', text, re.S).group(1)
    stmts = statements(sql)
    assert stmts[0].lower().startswith("set statement_timeout") and stmts[1].lower().startswith("select")
    assert not FORBIDDEN.search(stmts[1])
    assert "interval '2 minutes'" in sql                       # U3


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_parse_and_respect_the_boundaries(script):
    subprocess.run(["sh", "-n", str(script)], check=True)
    text = script.read_text(encoding="utf-8")
    code = "\n".join(re.sub(r"\s#\s.*$", "", line) for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "sudo" not in code and ".env" not in code
    assert "down -v" not in code and "docker volume rm" not in code
    for line in code.splitlines():
        if "docker compose" in line or "COMPOSE=" in line or "BASE=" in line:
            assert "-p aip-bench" in line, line
        if "psql" in line:
            assert "-U app_reader" in line, line


def test_run_bench_refuses_unpinned_image_and_skips_in_order():
    text = (BENCH / "run_bench.sh").read_text(encoding="utf-8")
    assert "@sha256:[0-9a-f]" in text and "nieprzypięty" in text
    order = [text.index(m) for m in ("--mode router --cold", "--mode sql", "--mode thread", "--mode docs", "--mode soak")]
    assert order == sorted(order)


# --- zachowanie skryptów (atrapa docker w PATH, sysfs w katalogu tymczasowym) -----------------------------------------------------

FAKE_DOCKER = """#!/bin/sh
d="$FAKE_DIR"
case "$1" in
  exec) cat >/dev/null; cat "$d/link" ;;
  ps) echo aip-collector ;;
  inspect) for last; do :; done; [ "$last" = aip-collector ] && cat "$d/inspect" ;;
  compose) echo "$*" >> "$d/compose.log" ;;
esac
exit 0
"""


@pytest.fixture
def probe_env(tmp_path):
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    docker = fake / "bin" / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    (fake / "link").write_text("0.9;1.0\n")
    (fake / "inspect").write_text("0 running healthy false abc\n")
    (fake / "meminfo").write_text("MemAvailable:    8000000 kB\n")
    zone = fake / "thermal" / "thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "type").write_text("x86_pkg_temp\n")
    (zone / "temp").write_text("50000\n")
    (zone / "trip_point_0_type").write_text("passive\n")
    (zone / "trip_point_0_temp").write_text("0\n")              # niezaprogramowany punkt – ma być odrzucony (B1)
    hw = fake / "hwmon" / "hwmon0"
    hw.mkdir(parents=True)
    (hw / "name").write_text("coretemp\n")
    (hw / "temp1_crit").write_text("100000\n")
    (hw / "temp1_input").write_text("50000\n")
    out = tmp_path / "out"
    env = dict(os.environ, PATH=f"{fake / 'bin'}:{os.environ['PATH']}", FAKE_DIR=str(fake), BENCH_OUT=str(out),
               PROBE_TICK_S="1", PROBE_S1_S="3", THERMAL_DIR=str(fake / "thermal"), HWMON_DIR=str(fake / "hwmon"),
               MEMINFO=str(fake / "meminfo"), MEM_ANON_CGROUP=str(fake / "cgroup"))
    return fake, out, env


def run_probe(env, out, seconds, during=None):
    proc = subprocess.Popen(["sh", str(BENCH / "impact_probe.sh"), "--run", "t", "--plc", "p", "--link", "l"], env=env)
    try:
        for i in range(seconds * 4):
            if during:
                during(i / 4)
            if (out / "STOP").exists():
                break
            time.sleep(0.25)
    finally:
        out.mkdir(exist_ok=True)
        (out / "PROBE_END").touch()
        proc.wait(timeout=20)
    return (out / "STOP").read_text() if (out / "STOP").exists() else ""


def test_probe_quiet_link_and_single_failed_query_do_not_stop(probe_env):
    fake, out, env = probe_env
    def blip(t):
        (fake / "link").write_text("err\n" if 1 <= t < 2 else "0.9;1.0\n")
    assert run_probe(env, out, 6, blip) == ""
    log = (out / "probe-t.log").read_text(encoding="utf-8")
    assert "passive 0 °C poza 60–105" in log and "próg temperatury 90 °C" in log    # B1: 0 °C odrzucone → crit − 10
    assert not (out / "PAUSE").exists()
    rows = list(csv.DictReader((out / "probe-t.csv").open(encoding="utf-8"), delimiter=";"))
    assert len(rows) >= 4 and rows[0]["link_age_s"] == "0.9" and rows[0]["query_ms"].isdigit()


@pytest.mark.parametrize("link, reason", [("9.0;1.0", "S1: wiek link_status"), ("1.0;6.0", "S1: odstęp"),
                                          ("garbage", "S1: brak wiedzy")])
def test_probe_s1_stops_bench(probe_env, link, reason):
    fake, out, env = probe_env
    (fake / "link").write_text(link + "\n")
    assert reason in run_probe(env, out, 10)
    assert "-p aip-bench -f docker-compose.bench.yml stop" in (fake / "compose.log").read_text()


def test_probe_s2_restart_and_s3_memory(probe_env):
    fake, out, env = probe_env
    def restart(t):
        if t >= 1.5:
            (fake / "inspect").write_text("1 running healthy false abc\n")
    assert "S2: aip-collector restart 0→1" in run_probe(env, out, 10, restart)
    (out / "STOP").unlink()
    (fake / "inspect").write_text("1 running healthy false abc\n")
    (fake / "meminfo").write_text("MemAvailable:    1000000 kB\n")
    assert "S3: MemAvailable" in run_probe(env, out, 10)


def test_probe_s4_pause_and_release(probe_env):
    fake, out, env = probe_env
    temp = fake / "thermal" / "thermal_zone0" / "temp"
    seen = []
    def heat(t):
        temp.write_text("95000\n" if t < 2.5 else "80000\n")
        seen.append((out / "PAUSE").exists())
    assert run_probe(env, out, 6, heat) == ""
    assert any(seen) and not seen[-1] and (out / "S4_SEEN").exists()


def test_probe_rejects_out_of_range_temp_limit(probe_env):
    _, out, env = probe_env
    res = subprocess.run(["sh", str(BENCH / "impact_probe.sh"), "--plc", "p", "--link", "l", "--temp-limit", "0"], env=env,
                         capture_output=True, text=True, timeout=20)
    assert res.returncode == 2 and "poza 60–105" in res.stderr


def test_run_bench_logs_bad_arguments_and_refuses_unpinned_image(tmp_path):
    # kopia repo z obrazem bez digestu (w repo obraz jest już przypięty po B0)
    repo = tmp_path / "repo"
    (repo / "tests" / "bench").mkdir(parents=True)
    (repo / "tests" / "bench" / "run_bench.sh").write_bytes((BENCH / "run_bench.sh").read_bytes())
    (repo / "docker-compose.bench.yml").write_text("services:\n  ollama:\n    image: ollama/ollama:pin-in-b0\n",
                                                  encoding="utf-8")
    out = tmp_path / "out"
    env = dict(os.environ, BENCH_OUT=str(out), PATH=f"/nonexistent:{os.environ['PATH']}")
    for args, msg in ((["--device", "x"], "nieznany argument: --device"),
                      (["--temp-limit", "90"], "nieprzypięty digestem")):
        res = subprocess.run(["sh", str(repo / "tests" / "bench" / "run_bench.sh"), *args], env=env,
                             capture_output=True, timeout=20)
        assert res.returncode == 1
        logs = "".join(p.read_text(encoding="utf-8") for p in out.glob("run-*.log"))
        assert msg in logs                                     # W7: błąd w logu, nie w /dev/null


def test_pull_models_requires_live_probe_and_reference(tmp_path):
    env = dict(os.environ, BENCH_OUT=str(tmp_path))
    res = subprocess.run(["sh", str(BENCH / "pull_models.sh")], env=env, capture_output=True, text=True, timeout=20)
    assert res.returncode == 3 and "sonda nie działa" in res.stderr
    (tmp_path / "probe.pid").write_text(str(os.getpid()))
    (tmp_path / "probe.start").write_text(str(int(time.time())))
    res = subprocess.run(["sh", str(BENCH / "pull_models.sh")], env=env, capture_output=True, text=True, timeout=20)
    assert res.returncode == 2 and "odniesienie" in res.stderr


def test_pull_models_stops_ollama_when_probe_dies(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text('#!/bin/sh\ncase "$1" in\n  exec) [ "$4" = list ] && exit 0; sleep 30 ;;\n'
                                 f'  compose) echo "$*" >> {tmp_path}/compose.log ;;\nesac\nexit 0\n', encoding="utf-8")
    (fake / "docker").chmod(0o755)
    probe = subprocess.Popen(["sleep", "60"])
    out = tmp_path / "out"
    out.mkdir()
    (out / "probe.pid").write_text(str(probe.pid))
    (out / "probe.start").write_text(str(int(time.time()) - 700))
    env = dict(os.environ, BENCH_OUT=str(out), PATH=f"{fake}:{os.environ['PATH']}")
    pull = subprocess.Popen(["sh", str(BENCH / "pull_models.sh"), "m1"], env=env, stdout=subprocess.PIPE, text=True)
    time.sleep(3)
    probe.kill()
    probe.wait()
    assert pull.wait(timeout=20) == 3
    assert "m1;przerwane" in (out / "pulls.csv").read_text(encoding="utf-8")
    assert "-p aip-bench -f docker-compose.bench.yml stop ollama" in (tmp_path / "compose.log").read_text()


# --- summarize ----------------------------------------------------------------------------------------------------------------

def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter=";")
        w.writeheader()
        w.writerows(rows)


def test_summarize_pick_ctx_and_tables(tmp_path, capsys):
    rows = []
    for model, base in (("fast", 5.0), ("slow", 12.0)):
        rows.append({"ts_utc": "2026-12-08T21:31:00+00:00", "phase": "A", "model": model, "mode": "cold", "qid": "Q01",
                     "rep": "0", "http_ok": "1", "load_s": "30", "prompt_tokens": "2400", "prompt_s": "60",
                     "eval_tokens": "40", "eval_s": "4", "client_s": "95", "json_ok": "1", "tool_hit": "1"})
        for rep in ("1", "2"):
            for i in range(25):
                rows.append({"ts_utc": "2026-12-08T21:40:00+00:00", "phase": "A", "model": model, "mode": "router",
                             "qid": f"Q{i:02d}", "rep": rep, "http_ok": "1", "prompt_tokens": "60", "prompt_s": "1",
                             "eval_tokens": "40", "eval_s": "4", "client_s": str(base + i / 10), "json_ok": "1",
                             "tool_hit": "1", "resp_sha": f"h{i}"})
    write_csv(tmp_path / "results-r1.csv", llm_bench.FIELDS, rows)
    write_csv(tmp_path / "phases-r1.csv", ["run", "phase", "label", "start_utc", "end_utc", "temp_start_c", "note"],
              [{"run": "r1", "phase": "baseline", "label": "ollama-stopped", "start_utc": "2026-12-08T21:00:00Z",
                "end_utc": "2026-12-08T21:30:00Z", "temp_start_c": "45.0"},
               {"run": "r1", "phase": "A", "label": "fast", "start_utc": "2026-12-08T21:30:00Z",
                "end_utc": "2026-12-08T21:50:00Z", "temp_start_c": "46.0", "note": "W1"}])
    write_csv(tmp_path / "probe-r1.csv", ["ts_utc", "temp_c", "mem_avail_mib", "link_age_s", "link_gap30_s", "query_ms",
                                          "ollama_anon_mib", "event"],
              [{"ts_utc": "2026-12-08T21:35:00Z", "temp_c": "60", "mem_avail_mib": "9000", "link_age_s": "1.2",
                "link_gap30_s": "1.0", "query_ms": "40", "ollama_anon_mib": "2500", "event": ""}])
    assert summarize.main(["--run", "r1", "--out-dir", str(tmp_path), "--pick", "1"]) == 0
    assert capsys.readouterr().out.strip() == "fast"
    summarize.main(["--run", "r1", "--out-dir", str(tmp_path), "--ctx-fits", "fast"])
    assert capsys.readouterr().out.strip() == "yes"
    assert summarize.main(["--run", "r1", "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "### T1" in out and "| fast | W1 | 30.0 | 2400 |" in out and "50/50" not in out and "25/25" in out
    assert "### T3" in out and "baseline ollama-stopped" in out


def test_pick_counts_failed_requests_as_slowest(tmp_path, capsys):
    rows = [{"phase": "A", "model": m, "mode": "router", "qid": f"Q{i}", "rep": "1", "http_ok": ok, "client_s": t,
             "json_ok": "1"} for m, t, bad in (("flaky", "3", 5), ("steady", "6", 0))
            for i, ok in enumerate(["0"] * bad + ["1"] * (25 - bad))]
    write_csv(tmp_path / "results-r2.csv", llm_bench.FIELDS, rows)
    summarize.main(["--run", "r2", "--out-dir", str(tmp_path), "--pick", "2"])
    assert capsys.readouterr().out.split() == ["steady"]          # 5/25 błędów → p95 = ∞ → nie idzie do B i C


def test_percentile_is_nearest_rank():
    assert summarize.pct([float(i) for i in range(1, 26)], 95) == 24.0
    assert summarize.pct([], 50) is None
