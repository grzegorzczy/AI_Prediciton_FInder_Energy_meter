"""E6 pomiar wstępny: klient Ollamy mierzący czas odpowiedzi modeli z realnym promptem routera (e6-decyzje.md D1, D3, D13, M).

Tylko biblioteka standardowa + PyYAML (obraz aip-pytest:local). Bez bazy i bez haseł: router nie wykonuje narzędzi.
Zasada 3: id urządzeń wyłącznie z config/devices.yaml (montowany tylko do odczytu), nie z tego pliku ani z tests/bench.
Sterowanie z hosta: plik STOP w katalogu kontrolnym przerywa pomiar, PAUSE wstrzymuje (sonda impact_probe.sh, S1–S4).

Tryby: ids, router, concurrent, sql, thread, docs, embed, soak, unload.
Wynik: jeden wiersz CSV na zapytanie (czasy Ollamy w sekundach, czas klienta, poprawność JSON, narzędzie – informacyjnie).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import re
import sys
import http.client
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import yaml

# Błędy jednego zapytania → wiersz http_ok=0 (OSError obejmuje URLError, TimeoutError, ConnectionResetError; zatrzymany
# kontener w trakcie odpowiedzi daje RemoteDisconnected = HTTPException, którego urllib nie opakowuje).
REQUEST_ERRORS = (OSError, http.client.HTTPException, json.JSONDecodeError)
MAX_PAUSE_S = 30 * 60                                      # S4: dłuższa pauza kończy bieżący tryb (dyrygent decyduje dalej)
HERE = pathlib.Path(__file__).resolve().parent
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")
CONFIG = pathlib.Path(os.environ.get("BENCH_DEVICES_YAML", "/config/devices.yaml"))
DOCS = pathlib.Path(os.environ.get("BENCH_DOCS_DIR", "/docs"))
SEED = 20261208
REQUEST_TIMEOUT_S = 600
# Co mierzy dany rodzaj urządzenia (opis do promptu; nie dane urządzeń – te są w devices.yaml)
MEASURES = {
    "energy_meter": "energy, cost, power, voltage, current, power factor, frequency, THD",
    "pump": "vibration, bearing temperature, flow, speed, motor current; NO energy measurement",
}
FIELDS = ["ts_utc", "run", "phase", "variant", "model", "mode", "qid", "rep", "slot", "num_ctx", "num_thread",
          "http_ok", "error", "load_s", "prompt_tokens", "prompt_s", "eval_tokens", "eval_s", "total_s", "client_s",
          "json_ok", "tool", "tool_expected", "tool_hit", "period_kind", "period_hit", "device", "device_expected",
          "device_hit", "resp_sha", "resp_chars", "items"]


# --- konfiguracja i dane wejściowe ----------------------------------------------------------------------------------------------

def load_devices(path: pathlib.Path | None = None) -> dict:
    cfg = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    devices = []
    for d in list(cfg.get("devices") or []) + list((cfg.get("simulator") or {}).get("devices") or []):
        devices.append({"id": d["id"], "name": d["name"], "kind": d["kind"], "source": d.get("source", "real")})
    plc = cfg.get("plc") or {}
    return {"devices": devices, "plc_id": plc.get("id"), "link_metric": plc.get("link_metric")}


def resolve_device(fragment, devices: list[dict]):
    """Fragment nazwy z questions.yaml → id (dokładnie jedno pasujące urządzenie); "all" i None bez zmian."""
    if fragment in (None, "all"):
        return fragment
    hits = [d["id"] for d in devices if str(fragment).lower() in d["name"].lower()]
    if len(hits) != 1:
        raise ValueError(f"fragment nazwy {fragment!r} pasuje do {len(hits)} urządzeń: {hits}")
    return hits[0]


def load_questions(devices: list[dict]) -> dict:
    data = yaml.safe_load((HERE / "questions.yaml").read_text(encoding="utf-8"))
    for q in data["router"]:
        q["device_id"] = resolve_device(q.get("device"), devices)
        q["tools"] = q["tool"] if isinstance(q["tool"], list) else [q["tool"]]
    return data


def load_catalog() -> dict:
    return json.loads((HERE / "tools_catalog.json").read_text(encoding="utf-8"))


def response_schema(catalog: dict) -> dict:
    """JSON Schema odpowiedzi routera (Ollama `format`): nazwa narzędzia z katalogu + obiekt argumentów."""
    return {"type": "object", "properties": {"tool": {"type": "string", "enum": [t["name"] for t in catalog["tools"]]},
                                             "args": {"type": "object"}},
            "required": ["tool", "args"]}


def devices_text(devices: list[dict]) -> str:
    return "\n".join(f"- {d['id']}: {d['name']}; {d['kind']}; {MEASURES.get(d['kind'], '')}"
                     + ("; SIMULATION" if d["source"] == "sim" else "") for d in devices)


def router_prefix(catalog: dict, devices: list[dict]) -> str:
    tools = "\n".join(f"- {t['name']}: {t['description']} Args: {json.dumps(t['args'], ensure_ascii=False)}"
                      for t in catalog["tools"])
    example = next(d for d in devices if d["kind"] == "energy_meter" and d["source"] == "sim")
    text = (HERE / "router_prompt.md").read_text(encoding="utf-8")
    return (text.replace("{{TOOLS}}", tools).replace("{{DEVICES}}", devices_text(devices))
            .replace("{{PERIOD_KINDS}}", ", ".join(catalog["period_kinds"]))
            .replace("{{EXAMPLE_METER}}", example["id"]).replace("{{EXAMPLE_NAME}}", example["name"]))


def now_text() -> str:
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Europe/Warsaw"))
    except Exception:                                      # brak bazy stref – czas UTC, opisany
        now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%d %H:%M (%A), Europe/Warsaw")


def expected_call(q: dict) -> dict:
    args = {"device": q["device_id"]}
    if q.get("period"):
        args["period"] = {"kind": q["period"]}
    return {"tool": q["tools"][0], "args": args}


def router_suffix(question: str, previous: dict | None = None, history: list[tuple[str, dict]] | None = None) -> str:
    lines = [f"Now: {now_text()}"]
    for past_q, past_call in history or []:
        lines.append(f"Earlier question: {past_q}\nEarlier call: {json.dumps(past_call, ensure_ascii=False)}")
    if previous:
        lines.append(f"Previous question: {previous['question']}\nPrevious call: {json.dumps(previous['call'], ensure_ascii=False)}")
    lines.append(f"Question: {question}")
    return "\n".join(lines)


def doc_chunks(size: int = 800, min_size: int = 300) -> list[tuple[str, str]]:
    """Fragmenty z docs/*.md (kolejność stała): sąsiednie akapity jednego pliku łączone do ≥ min_size znaków, cięte na size.
    Treść zależy od stanu docs w chwili kopiowania – run_embed zapisuje zestaw i jego SHA-256 (porównywalność przebiegów)."""
    chunks = []
    for path in sorted(DOCS.glob("*.md")) + sorted(DOCS.glob("ops/*.md")):
        buf = ""
        for para in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
            para = para.strip()
            if not para:
                continue
            buf = f"{buf}\n\n{para}" if buf else para
            while len(buf) >= size:
                chunks.append((path.name, buf[:size]))
                buf = buf[size:].lstrip()
            if len(buf) >= min_size:
                chunks.append((path.name, buf))
                buf = ""
        if buf:
            chunks.append((path.name, buf))
    return chunks


def docs_context(question: str, max_chars: int = 5500) -> str:
    words = {w for w in re.findall(r"\w{4,}", question.lower())}
    scored = sorted(doc_chunks(), key=lambda c: -len(words & set(re.findall(r"\w{4,}", c[1].lower()))))
    parts, total = [], 0
    for i, (name, text) in enumerate(scored, 1):
        if total + len(text) > max_chars:
            break
        parts.append(f"[{i}] ({name}) {text}")
        total += len(text)
    return "\n\n".join(parts)


# --- Ollama ---------------------------------------------------------------------------------------------------------------------

def post(path: str, body: dict) -> dict:
    req = urllib.request.Request(OLLAMA_URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
        return json.loads(resp.read())


def options(args, num_predict: int | None = None) -> dict:
    opts = {"temperature": 0, "seed": SEED, "num_ctx": args.num_ctx, "num_thread": args.num_thread}
    if num_predict:
        opts["num_predict"] = num_predict
    return opts


def chat(args, system: str, user: str, fmt=None, num_predict: int | None = None) -> tuple[dict, float]:
    body = {"model": args.model, "stream": False, "keep_alive": args.keep_alive, "options": options(args, num_predict),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if fmt is not None:
        body["format"] = fmt
    if args.model.startswith("qwen3"):                     # D7: think: false (qwen3.5); inne modele bez tego pola
        body["think"] = False
    started = time.monotonic()
    data = post("/api/chat", body)
    return data, time.monotonic() - started


def unload(model: str) -> None:
    try:
        post("/api/generate", {"model": model, "keep_alive": 0})
    except REQUEST_ERRORS as exc:
        print(f"unload {model}: {exc}", file=sys.stderr)


# --- zapis i sterowanie ---------------------------------------------------------------------------------------------------------

class Recorder:
    def __init__(self, path: pathlib.Path):
        self.path = path
        self.lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh, delimiter=";").writerow(FIELDS)

    def write(self, row: dict) -> None:
        with self.lock, self.path.open("a", newline="", encoding="utf-8") as fh:
            csv.writer(fh, delimiter=";").writerow([row.get(f, "") for f in FIELDS])


def control(args) -> bool:
    """False = przerwać (STOP albo pauza S4 dłuższa niż MAX_PAUSE_S); przy PAUSE czeka."""
    ctl = pathlib.Path(args.control_dir)
    started = time.monotonic()
    while (ctl / "PAUSE").exists() and not (ctl / "STOP").exists():
        if time.monotonic() - started > MAX_PAUSE_S:
            print("pauza S4 za długa – koniec trybu", file=sys.stderr)
            return False
        time.sleep(5)
    return not (ctl / "STOP").exists()


def ns(data: dict, key: str) -> str:
    value = data.get(key)
    return f"{value / 1e9:.3f}" if isinstance(value, (int, float)) else ""


def base_row(args, mode: str, qid: str, rep: int, slot: int = 0) -> dict:
    return {"ts_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run": args.run, "phase": args.phase,
            "variant": args.variant, "model": args.model, "mode": mode, "qid": qid, "rep": rep, "slot": slot,
            "num_ctx": args.num_ctx, "num_thread": args.num_thread}


def fill_timings(row: dict, data: dict, client_s: float, content: str) -> None:
    row.update({"http_ok": 1, "load_s": ns(data, "load_duration"), "prompt_tokens": data.get("prompt_eval_count", ""),
                "prompt_s": ns(data, "prompt_eval_duration"), "eval_tokens": data.get("eval_count", ""),
                "eval_s": ns(data, "eval_duration"), "total_s": ns(data, "total_duration"), "client_s": f"{client_s:.3f}",
                "resp_sha": hashlib.sha256(content.encode()).hexdigest()[:16], "resp_chars": len(content)})


def judge(row: dict, content: str, q: dict | None, catalog: dict) -> None:
    """Poprawność JSON i (informacyjnie) trafienie narzędzia, rodzaju okresu i urządzenia."""
    names = {t["name"] for t in catalog["tools"]}
    try:
        call = json.loads(content)
        ok = isinstance(call, dict) and call.get("tool") in names and isinstance(call.get("args"), dict)
    except (json.JSONDecodeError, TypeError):
        call, ok = None, False
    row["json_ok"] = int(ok)
    if not ok:
        return
    args = call["args"]
    period = args.get("period") if isinstance(args.get("period"), dict) else {}
    row.update({"tool": call["tool"], "period_kind": period.get("kind", ""), "device": args.get("device", "")})
    if q:
        row.update({"tool_expected": "|".join(q["tools"]), "tool_hit": int(call["tool"] in q["tools"]),
                    "device_expected": q["device_id"] if q["device_id"] is not None else "null",
                    "device_hit": int(args.get("device") == q["device_id"]),
                    "period_hit": int(period.get("kind") == q.get("period")) if q.get("period") else ""})


# --- tryby ----------------------------------------------------------------------------------------------------------------------

def ask_router(args, rec, catalog, prefix, q, rep, slot=0, previous=None, history=None, mode="router"):
    row = base_row(args, mode, q["id"], rep, slot)
    try:
        data, client_s = chat(args, prefix, router_suffix(q["question"], previous, history), fmt=response_schema(catalog))
        content = (data.get("message") or {}).get("content", "")
        fill_timings(row, data, client_s, content)
        judge(row, content, q if "tools" in q else None, catalog)
    except REQUEST_ERRORS as exc:
        row.update({"http_ok": 0, "error": str(exc)[:200]})
    rec.write(row)
    return row


def previous_of(q: dict, by_id: dict) -> dict | None:
    if not q.get("previous"):
        return None
    prev = by_id[q["previous"]]
    return {"question": prev["question"], "call": expected_call(prev)}


def run_router(args, rec, catalog, prefix, questions) -> None:
    qs = questions["router"][: args.limit or None]
    by_id = {q["id"]: q for q in questions["router"]}
    if args.cold:                                          # zimny start: model wyładowany, pierwsze zapytanie z ładowaniem
        unload(args.model)
        if not control(args):
            return
        ask_router(args, rec, catalog, prefix, qs[0], 0, mode="cold", previous=previous_of(qs[0], by_id))
    for rep in range(1, args.repeat + 1):
        for q in qs:
            if not control(args):
                return
            ask_router(args, rec, catalog, prefix, q, rep, previous=previous_of(q, by_id))


def run_concurrent(args, rec, catalog, prefix, questions) -> None:
    """Dwa pytania naraz (OLLAMA_NUM_PARALLEL=1 → kolejka): czas drugiego = czekanie + własne."""
    qs = questions["router"][:2]
    threads = [threading.Thread(target=ask_router, args=(args, rec, catalog, prefix, q, 1, slot + 1),
                                kwargs={"mode": "concurrent"}) for slot, q in enumerate(qs)]
    if not control(args):
        return
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def run_thread(args, rec, catalog, prefix, questions) -> None:
    history = [(q["question"], expected_call(q)) for q in questions["router"][:6]]
    for q in questions["thread"]:
        if not control(args):
            return
        ask_router(args, rec, catalog, prefix, q, 1, history=history, mode="thread")


def run_sql(args, rec, catalog, devices, questions) -> None:
    system = (HERE / "sql_prompt.md").read_text(encoding="utf-8").replace(
        "{{DEVICES}}", "\n".join(f"- {d['id']}: {d['name']}" for d in devices))
    fmt = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}
    for q in questions["sql"]:
        if not control(args):
            return
        row = base_row(args, "sql", q["id"], 1)
        try:
            data, client_s = chat(args, system, f"Now: {now_text()}\nQuestion: {q['question']}", fmt=fmt, num_predict=400)
            content = (data.get("message") or {}).get("content", "")
            fill_timings(row, data, client_s, content)
            try:
                row["json_ok"] = int(bool(json.loads(content).get("sql", "").strip().lower().startswith(("select", "with"))))
            except (json.JSONDecodeError, AttributeError):
                row["json_ok"] = 0
        except REQUEST_ERRORS as exc:
            row.update({"http_ok": 0, "error": str(exc)[:200]})
        rec.write(row)


def run_docs(args, rec, questions) -> None:
    template = (HERE / "docs_prompt.md").read_text(encoding="utf-8")
    for q in questions["docs"]:
        if not control(args):
            return
        row = base_row(args, "docs", q["id"], 1)
        try:
            data, client_s = chat(args, template.replace("{{CONTEXT}}", docs_context(q["question"])), q["question"],
                                  num_predict=200)
            content = (data.get("message") or {}).get("content", "")
            fill_timings(row, data, client_s, content)
        except REQUEST_ERRORS as exc:
            row.update({"http_ok": 0, "error": str(exc)[:200]})
        rec.write(row)


def run_embed(args, rec) -> None:
    """200 fragmentów docs/*.md partiami po 8; items/s = fragmenty na sekundę (czas klienta).
    Zestaw zapisany obok wyników (embed-chunks-<sha>.json); resp_sha = SHA-256 zestawu, resp_chars = suma znaków partii."""
    chunks = [text for _, text in doc_chunks()][:200]
    set_sha = hashlib.sha256("\x00".join(chunks).encode()).hexdigest()[:16]
    frozen = pathlib.Path(args.out).parent / f"embed-chunks-{set_sha}.json"
    if not frozen.exists():
        lengths = sorted(len(c) for c in chunks)
        frozen.write_text(json.dumps({"sha": set_sha, "count": len(chunks), "min": lengths[0], "median": lengths[len(lengths) // 2],
                                      "max": lengths[-1], "chunks": chunks}, ensure_ascii=False), encoding="utf-8")
    for start in range(0, len(chunks), 8):
        if not control(args):
            return
        batch = chunks[start:start + 8]
        row = base_row(args, "embed", f"E{start // 8 + 1:02d}", 1)
        try:
            started = time.monotonic()
            data = post("/api/embed", {"model": args.model, "input": batch, "keep_alive": args.keep_alive,
                                       "options": {"num_thread": args.num_thread}})
            client_s = time.monotonic() - started
            row.update({"http_ok": 1, "load_s": ns(data, "load_duration"), "prompt_tokens": data.get("prompt_eval_count", ""),
                        "total_s": ns(data, "total_duration"), "client_s": f"{client_s:.3f}", "items": len(batch),
                        "resp_sha": set_sha, "resp_chars": sum(len(c) for c in batch),
                        "json_ok": int(len(data.get("embeddings") or []) == len(batch))})
        except REQUEST_ERRORS as exc:
            row.update({"http_ok": 0, "error": str(exc)[:200]})
        rec.write(row)


def run_soak(args, rec, catalog, prefix, questions) -> None:
    deadline = time.monotonic() + args.minutes * 60
    rep = 0
    while time.monotonic() < deadline:
        rep += 1
        for q in questions["router"]:
            if time.monotonic() >= deadline or not control(args):
                return
            ask_router(args, rec, catalog, prefix, q, rep, mode="soak")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--mode", required=True,
                   choices=["ids", "router", "concurrent", "sql", "thread", "docs", "embed", "soak", "unload"])
    p.add_argument("--model", default="")
    p.add_argument("--run", default="manual")
    p.add_argument("--phase", default="")
    p.add_argument("--variant", default="")
    p.add_argument("--num-ctx", type=int, default=8192)
    p.add_argument("--num-thread", type=int, default=4)
    p.add_argument("--keep-alive", default="30m")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--limit", type=int, default=0, help="tylko N pierwszych pytań (próba dzienna: 1)")
    p.add_argument("--cold", action="store_true", help="wyładuj model i zmierz pierwsze zapytanie z ładowaniem")
    p.add_argument("--minutes", type=float, default=15.0)
    p.add_argument("--out", default="/out/results.csv")
    p.add_argument("--control-dir", default="/out")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg = load_devices()
    if args.mode == "ids":                                 # dla skryptów hosta: id PLC, metryka łącza, liczniki real
        meters = [d["id"] for d in cfg["devices"] if d["kind"] == "energy_meter" and d["source"] == "real"]
        print(cfg["plc_id"], cfg["link_metric"], ",".join(meters))
        return 0
    if not args.model:
        print("--model wymagany", file=sys.stderr)
        return 2
    if args.mode == "unload":
        unload(args.model)
        return 0
    catalog, questions = load_catalog(), load_questions(cfg["devices"])
    rec = Recorder(pathlib.Path(args.out))
    prefix = router_prefix(catalog, cfg["devices"])
    {"router": lambda: run_router(args, rec, catalog, prefix, questions),
     "concurrent": lambda: run_concurrent(args, rec, catalog, prefix, questions),
     "thread": lambda: run_thread(args, rec, catalog, prefix, questions),
     "sql": lambda: run_sql(args, rec, catalog, cfg["devices"], questions),
     "docs": lambda: run_docs(args, rec, questions),
     "embed": lambda: run_embed(args, rec),
     "soak": lambda: run_soak(args, rec, catalog, prefix, questions)}[args.mode]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
