"""E6-k8 (4.8): harness pytań czatu na PRODUKCJI – oficjalny przebieg Q01–Q20 (kryterium 17/20).

Uruchamianie wyłącznie przez tests/run-harness-prod.sh (jednorazowy kontener z obrazu aip-chat:local w sieciach produkcji;
hasła z .env podaje Compose – nikt ich nie wypisuje). Tylko odczyt danych:
  * narzędzia – rola app_chat (tylko odczyt, 5 s), ścieżka SQL – app_chat_sql (widoki chat_*),
  * zapytania referencyjne (c) – app_reader (SELECT),
  * jedyny zapis – wpisy chat_log rolą app_chat_log, jak w usłudze (app_version e6-k8-harness; U4: liczba wierszy przed / po).
Model: Ollama produkcji (config llm, http://ollama:11434) – ten sam model i kolejka co usługa chat. Każde pytanie w nowej rozmowie.
Frazy (d) z datą i zależne od danych są od 10.12 szablonami / warunkami liczonymi z wyniku (lista „E6 k8 – po powrocie” (6),
chat_harness.expand_phrases). drop_date_phrases zostaje jako bezpiecznik: fraza z datą zapisaną na sztywno (pod zegar testowy
2.12.2026) byłaby pominięta i wypisana jawnie – test pilnuje, że takich nie ma.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import re

import psycopg
from psycopg.rows import dict_row

import chat_harness as H
from chat import chatlog, db, sqlpath
from chat.config import load_config
from chat.llm import ollama
from chat.router import Router
from chat.tools import ToolContext, run

APP_VERSION = "e6-k8-harness"
DATE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}")


def drop_date_phrases(node, qid: str, skipped: list[str]):
    """Kopia sprawdzeń bez fraz must_contain z datą (zegar testowy); pominięte trafiają do listy `skipped`."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key == "must_contain" and isinstance(value, list):
                keep = [p for p in value if not DATE.search(str(p))]
                skipped += [f"{qid}: {p}" for p in value if DATE.search(str(p))]
                out[key] = keep
            else:
                out[key] = drop_date_phrases(value, qid, skipped)
        return out
    if isinstance(node, list):
        return [drop_date_phrases(v, qid, skipped) for v in node]
    return node


def main() -> int:
    cdir = Path(os.environ.get("CHAT_CONFIG_DIR", "/config"))
    cfg = load_config(cdir / "chat.yaml", cdir / "devices.yaml", cdir / "site.yaml", require_complete=True)
    sections = tuple(os.environ.get("CHAT_HARNESS_SECTIONS", "questions").split(","))
    env = dict(os.environ)
    tools = db.connect("app_chat", env)
    log_conn = db.connect("app_chat_log", env)
    reference = psycopg.connect(host=env.get("DB_HOST", "timescaledb"), port=int(env.get("DB_PORT", "5432")),
                                dbname=env["POSTGRES_DB"], user="app_reader", password=env["APP_READER_PASSWORD"],
                                autocommit=True, connect_timeout=5, application_name="aip-chat-harness-ref",
                                row_factory=dict_row)
    reference.execute("SET default_transaction_read_only = on")
    sql = sqlpath.config(env, float(cfg.limits["statement_timeout_s"]))
    provider = ollama.make(cfg, timeout_s=900)
    router = Router(cfg, provider, lambda call, at: run(ToolContext(tools, cfg, at), call), app_version=APP_VERSION, sql=sql)

    written = []
    ask = router.ask

    def ask_and_log(*args, **kwargs):
        out = ask(*args, **kwargs)
        for entry in out.log:
            written.append(chatlog.write(log_conn, entry)[0])
        return out

    router.ask = ask_and_log
    now = datetime.now(cfg.timezone).replace(microsecond=0)
    print(f"k8 harness: model {provider.model}, chwila {now.isoformat()}, sekcje {','.join(sections)}", flush=True)
    skipped: list[str] = []
    questions = [{**q, "check": drop_date_phrases(q["check"], q["id"], skipped)} if "check" in q else q
                 for q in H.load_questions()]
    by_id = {q["id"]: q for q in questions}
    h = H.Harness(cfg, router, reference, now)
    results = []
    t0 = time.monotonic()
    for q in [q for q in questions if q["section"] in sections]:
        r = h.run_one(q, by_id)
        results.append(r)
        print(r.line(), flush=True)
    report = H.Report(results, provider.model)
    print("\n" + report.text())
    lat = sorted(r.latency_s for r in results if r.section == "questions")
    if lat:
        p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))]
        print(f"Q01–Q20: mediana {lat[len(lat) // 2]:.1f} s, p95 {p95:.1f} s, maks. {lat[-1]:.1f} s; "
              f"przebieg {time.monotonic() - t0:.0f} s")
    print("chat_log: zapisane wpisy " + json.dumps({"n": len(written), "id_min": min(written, default=None),
                                                   "id_max": max(written, default=None)}))
    sel = {q["id"] for q in questions if q["section"] in sections}
    print("Pominięte frazy z datą (zegar testowy): " + "; ".join(s for s in skipped if s.split(":")[0] in sel))
    passed, total = report.criterion()
    print(f"KRYTERIUM {passed}/{total} (próg 17/20)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
