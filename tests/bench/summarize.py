"""E6 pomiar wstępny: CSV z nocy → tabele T1–T3 do raportu (e6-decyzje.md M7) i wybór modeli dla run_bench.sh.

Tylko biblioteka standardowa. Wejście w katalogu --out-dir (w kontenerze bench: /out = ~/aip-bench):
results-<run>.csv (llm_bench.py), probe-<run>.csv (impact_probe.sh), phases-<run>.csv i impact-<run>.csv (run_bench.sh).
  --pick N          N najlepszych modeli z fazy A (p95 czasu klienta, potem odsetek poprawnego JSON) – jedna linia
  --ctx-fits MODEL  "yes", gdy w fazie A prompt + odpowiedź < 3000 tokenów (warunek num_ctx 4096, M4 pkt 3)
  bez opcji         tabele Markdown T1–T3
"""
from __future__ import annotations

import argparse
import csv
import math
import pathlib
import statistics
import sys
from datetime import datetime


def read(path: pathlib.Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def pct(values: list[float], p: float) -> float | None:
    """Percentyl metodą najbliższej rangi (bez interpolacji – przy 25 próbkach p95 = 24. wartość)."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return vals[max(0, math.ceil(p / 100 * len(vals)) - 1)]


def fmt(value, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def warm_router(rows: list[dict], phase: str, model: str | None = None) -> list[dict]:
    return [r for r in rows if r["phase"] == phase and r["mode"] == "router" and r["http_ok"] == "1"
            and (model is None or r["model"] == model)]


def json_rate(rows: list[dict]) -> float:
    return sum(r["json_ok"] == "1" for r in rows) / len(rows) if rows else 0.0


def pick(rows: list[dict], n: int) -> list[str]:
    models = sorted({r["model"] for r in rows if r["phase"] == "A"})
    scored = []
    for m in models:
        warm = warm_router(rows, "A", m)
        failed = [r for r in rows if r["phase"] == "A" and r["model"] == m and r["mode"] == "router" and r["http_ok"] != "1"]
        p95 = pct([num(r["client_s"]) for r in warm] + [math.inf] * len(failed), 95)   # błąd = nieskończenie długo
        if p95 is not None and p95 != math.inf:              # model z ponad 5 % błędów nie przechodzi do B i C
            scored.append((p95, -json_rate(warm + failed), m))
    return [m for _, _, m in sorted(scored)[:n]]


def ctx_fits(rows: list[dict], model: str) -> bool:
    sizes = [(num(r["prompt_tokens"]) or 0) + (num(r["eval_tokens"]) or 0)
             for r in rows if r["phase"] == "A" and r["model"] == model and r["http_ok"] == "1"]
    return bool(sizes) and max(sizes) < 3000


def window(probe: list[dict], start: str, end: str) -> list[dict]:
    a, b = ts(start), ts(end)
    return [p for p in probe if a <= ts(p["ts_utc"]) < b]


def col(rows: list[dict], key: str) -> list[float]:
    return [v for v in (num(r.get(key)) for r in rows) if v is not None]


def delta(rows: list[dict], key: str) -> float | None:
    vals = col(rows, key)
    return vals[-1] - vals[0] if len(vals) >= 2 else None


def table(head: list[str], body: list[list[str]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    lines += ["| " + " | ".join(row) + " |" for row in body]
    return "\n".join(lines)


def t1(rows, phases, probe) -> str:
    body = []
    for ph in [p for p in phases if p["phase"] == "A"]:
        m = ph["label"]
        mine = [r for r in rows if r["phase"] == "A" and r["model"] == m]
        cold = next((r for r in mine if r["mode"] == "cold" and r["http_ok"] == "1"), None)
        warm = warm_router(rows, "A", m)
        rep1 = [r for r in warm if r["rep"] == "1"]
        by_q: dict[str, dict[str, str]] = {}
        for r in warm:
            by_q.setdefault(r["qid"], {})[r["rep"]] = r["resp_sha"]
        same = sum(1 for v in by_q.values() if v.get("1") and v.get("1") == v.get("2"))
        client = col(warm, "client_s")
        prompt_tps = [num(r["prompt_tokens"]) / num(r["prompt_s"]) for r in warm
                      if num(r["prompt_tokens"]) and num(r["prompt_s"])]
        gen_tps = [num(r["eval_tokens"]) / num(r["eval_s"]) for r in warm if num(r["eval_tokens"]) and num(r["eval_s"])]
        cold_tps = (num(cold["prompt_tokens"]) / num(cold["prompt_s"])
                    if cold and num(cold["prompt_tokens"]) and num(cold["prompt_s"]) else None)
        conc = [num(r["client_s"]) for r in mine if r["mode"] == "concurrent" and r["http_ok"] == "1"]
        pw = window(probe, ph["start_utc"], ph["end_utc"])
        # memory.peak rośnie od utworzenia kontenera (wspólnego dla modeli fazy A) – nie nadaje się na RAM jednego modelu
        both = [num(p.get("ollama_anon_mib")) + num(p.get("ollama_file_mapped_mib")) for p in pw
                if num(p.get("ollama_anon_mib")) is not None and num(p.get("ollama_file_mapped_mib")) is not None]
        body.append([m,ph.get("note") or "–", fmt(num(cold["load_s"]) if cold else None), fmt(num(cold["prompt_tokens"]) if cold else None, 0),
                     f"{fmt(cold_tps)} / {fmt(statistics.median(prompt_tps) if prompt_tps else None)}",
                     fmt(statistics.median(gen_tps) if gen_tps else None),
                     f"{fmt(pct(client, 50))} / {fmt(pct(client, 95))} / {fmt(max(client) if client else None)}",
                     f"{sum(r['json_ok'] == '1' for r in rep1)}/{len(rep1)}",
                     f"{sum(r['tool_hit'] == '1' for r in rep1)}/{len(rep1)}", f"{same}/{len(by_q)}",
                     " / ".join(fmt(c) for c in conc) or "–",
                     f"{fmt(max(col(pw, 'ollama_anon_mib'), default=None), 0)} / "
                     f"{fmt(max(col(pw, 'ollama_file_mapped_mib'), default=None), 0)} / "
                     f"{fmt(max(both, default=None), 0)}",
                     ph["temp_start_c"] or "–"])
    return "### T1 – model × (W1, num_ctx 8192; po S4 W2 – kolumna wariant), faza A\n\n" + table(
        ["model", "wariant", "ładowanie [s]", "tokeny promptu (zimny)", "prompt tok/s zimny / ciepły", "generacja tok/s",
         "czas p50 / p95 / maks. [s]", "JSON poprawny", "narzędzie (inf.)", "zgodność powtórki", "2 naraz [s]",
         "RAM maks. w oknie modelu: anon / file_mapped / anon+file_mapped [MiB]", "CPU na starcie [°C]"], body)


def t2(rows, phases, probe) -> str:
    body = []
    for ph in [p for p in phases if p["phase"] == "B"]:
        model = ph["label"].split("/")[0]
        mine = [r for r in rows if r["phase"] == "B" and r["model"] == model and r["mode"] == "router"
                and r["http_ok"] == "1" and ph["start_utc"][:19] <= r["ts_utc"][:19] <= ph["end_utc"][:19]]
        client = col(mine, "client_s")
        pw = window(probe, ph["start_utc"], ph["end_utc"])
        age = col(pw, "link_age_s")
        body.append([ph["label"], f"{fmt(pct(client, 50))} / {fmt(pct(client, 95))}",
                     f"{fmt(delta(pw, 'ollama_nr_throttled'), 0)} / {fmt((delta(pw, 'ollama_throttled_usec') or 0) / 1e6)} s",
                     fmt(max(col(pw, "link_gap30_s"), default=None)),
                     f"{fmt(pct(age, 50))} / {fmt(pct(age, 99))} / {fmt(max(age, default=None))}"])
    return "### T2 – wariant CPU × model, faza B\n\n" + table(
        ["model / wariant", "czas p50 / p95 [s]", "throttling: okresy / czas", "maks. odstęp link_status [s]",
         "wiek link_status p50 / p99 / maks. [s]"], body)


def t3(phases, probe, impact) -> str:
    imp: dict[str, dict[str, str]] = {}
    for r in impact:
        imp.setdefault(r["phase"], {})[r["item"]] = r["value"]
    body = []
    for ph in phases:
        pw = window(probe, ph["start_utc"], ph["end_utc"])
        age, q = col(pw, "link_age_s"), col(pw, "query_ms")
        i = imp.get(f"{ph['phase']}:{ph['label']}", {})
        meter = ", ".join(f"{v}" for k, v in i.items() if k.startswith("meter_status_nonzero_s")) or "–"
        rps = " / ".join(f"{k.split(':')[1]} {v}" for k, v in i.items() if k.startswith("rows_per_s_avg")) or "–"
        body.append([f"{ph['phase']} {ph['label']}", f"{fmt(pct(age, 50))} / {fmt(pct(age, 99))} / {fmt(max(age, default=None))}",
                     i.get("link_gap_max_s", "–"), i.get("link_gaps_over_2s", "–"), meter, rps,
                     fmt(min(col(pw, "mem_avail_mib"), default=None), 0), fmt(max(col(pw, "temp_c"), default=None)),
                     f"{fmt(pct(q, 50), 0)} / {fmt(max(q, default=None), 0)}",
                     " ".join(sorted({p['event'].strip() for p in pw if p.get('event', '').strip()})) or "–"])
    return "### T3 – fazy vs linie bazowe (sonda co 5 s + impact_report.sql)\n\n" + table(
        ["faza", "wiek link_status p50 / p99 / maks. [s]", "maks. odstęp link_status [s]", "odstępy > 2 s",
         "meter_status ≠ 0 [s]", "wiersze/s śr.", "MemAvailable min. [MiB]", "temp. maks. [°C]",
         "zapytanie sondy p50 / maks. [ms]", "zdarzenia"], body)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--run", required=True)
    p.add_argument("--out-dir", default="/out")
    p.add_argument("--pick", type=int)
    p.add_argument("--ctx-fits")
    args = p.parse_args(argv)
    d = pathlib.Path(args.out_dir)
    rows = read(d / f"results-{args.run}.csv")
    if args.pick:
        print(" ".join(pick(rows, args.pick)))
        return 0
    if args.ctx_fits:
        print("yes" if ctx_fits(rows, args.ctx_fits) else "no")
        return 0
    phases = [r for r in read(d / f"phases-{args.run}.csv") if r["run"] == args.run]
    probe, impact = read(d / f"probe-{args.run}.csv"), read(d / f"impact-{args.run}.csv")
    print(f"# E6 pomiar wstępny – run {args.run}\n")
    print(t1(rows, phases, probe), t2(rows, phases, probe), t3(phases, probe, impact), sep="\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
