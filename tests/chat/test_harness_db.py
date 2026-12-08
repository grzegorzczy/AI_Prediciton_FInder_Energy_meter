"""k4: harness pytań (tests/chat_harness.py) na bazie `aip-test` z danymi tests/chat/tooldata.py.

* atrapa modelu (FakeProvider zwraca wywołania `fake` z tests/chat_questions.yaml) – cała ścieżka router → narzędzia → szablony
  bez modelu: każde pytanie przechodzi sprawdzenia (b)–(d) (D13; (a) i (b) na atrapie są z założenia, liczą się przy modelu);
* prawdziwy model (Z6, Z8) – tylko z CHAT_HARNESS_OLLAMA_URL (i CHAT_HARNESS_MODEL); wynik informacyjny, test nie ocenia trafności.
Zegar zamrożony (NOW z tooldata) – „teraz” narzędzi i zapytań referencyjnych to ta sama chwila.
"""
from __future__ import annotations

import os

import pytest

import chat_harness as H
from tooldata import NOW

from chat.llm.fake import FakeProvider

QUESTIONS = H.load_questions()


@pytest.fixture(scope="module")
def fake_report(tools_db, cfg, sql_config):
    _, admin, chat = tools_db
    provider = FakeProvider(H.fake_script(QUESTIONS), H.fake_sql_script(QUESTIONS))
    report = H.run_harness(cfg, provider, chat, admin, NOW, questions=QUESTIONS, sql=sql_config)
    print("\n" + report.text())
    return report


@pytest.mark.parametrize("qid", [q["id"] for q in QUESTIONS])
def test_question_on_fake_model(fake_report, qid):
    r = next(x for x in fake_report.results if x.id == qid)
    assert r.passed, r.line()
    assert r.c is not None or qid in NO_NUMBERS, r.line()           # liczby sprawdzone wszędzie, gdzie odpowiedź je podaje


# Pytania bez liczb do porównania: odmowy, brak pomiaru energii, frazy sprawdzane tekstem (wariant pytania o to samo narzędzie)
NO_NUMBERS = {"R1", "R2", "R4", "Q19", "Q19a", "Q19b", "Q03a", "Q03b", "Q08b", "Q10a", "Q10b", "Q11a", "Q12a", "Q12b", "Q13a",
              "Q13b", "Q16b", "Q17b", "Q20b"}


def test_criterion_on_fake_model(fake_report):
    assert fake_report.criterion() == (20, 20)                    # k5: Q18 ścieżką SQL
    assert len([r for r in fake_report.results if r.section == "variants"]) == 40


# --- prawdziwy model (Z6 / Z8) – informacyjnie ---------------------------------------------------------------------------------

@pytest.mark.model
@pytest.mark.skipif(not os.environ.get("CHAT_HARNESS_OLLAMA_URL"), reason="bez CHAT_HARNESS_OLLAMA_URL (Z6, Z8)")
def test_harness_on_real_model(tools_db, cfg, sql_config):
    from chat import prompt
    from chat.llm.ollama import OllamaProvider

    _, admin, chat = tools_db
    llm = {**cfg.llm, "ollama_url": os.environ["CHAT_HARNESS_OLLAMA_URL"]}
    provider = OllamaProvider(llm, prompt.router_prefix(cfg), lambda q, h, now: prompt.router_suffix(cfg, q, h, now),
                              model=os.environ.get("CHAT_HARNESS_MODEL") or None, timeout_s=600)
    sections = tuple(os.environ.get("CHAT_HARNESS_SECTIONS", "questions,reserve").split(","))
    report = H.run_harness(cfg, provider, chat, admin, NOW, questions=QUESTIONS + H.load_holdout(), sections=sections,
                           sql=sql_config)
    print("\n" + report.text())
    lat = sorted(r.latency_s for r in report.results)
    print(f"Czas odpowiedzi: mediana {lat[len(lat) // 2]:.1f} s, maks. {lat[-1]:.1f} s")
    assert report.results


# --- k5: tokeny promptu i zapas do num_ctx (informacyjnie, z modelem) ----------------------------------------------------------

def _eval_count(provider, body: dict, *, cold: bool) -> tuple[int, float]:
    """prompt_eval_count jednego żądania. cold – keep_alive 0: model zwalnia pamięć po żądaniu, następne liczy prompt od zera
    (Ollama liczy tylko tokeny spoza pamięci prefiksu). Odpowiedź skrócona do 1 tokenu – liczy się sam prompt."""
    import json
    import time
    import urllib.request
    body = {**body, "options": {**body["options"], "num_predict": 1}}
    if cold:
        body["keep_alive"] = 0
    req = urllib.request.Request(os.environ["CHAT_HARNESS_OLLAMA_URL"].rstrip("/") + "/api/chat",
                                 data=json.dumps(body, ensure_ascii=False).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=900) as resp:
        data = json.loads(resp.read())
    return data["prompt_eval_count"], time.monotonic() - t0


@pytest.mark.model
@pytest.mark.skipif(not os.environ.get("CHAT_HARNESS_OLLAMA_URL"), reason="bez CHAT_HARNESS_OLLAMA_URL (pomiar k5)")
def test_prompt_tokens_and_sql_path_on_real_model(tools_db, cfg, sql_config):
    from chat import catalog, prompt, sqlpath
    from chat.llm.base import Exchange
    from chat.llm.ollama import SQL_SCHEMA, OllamaProvider
    from chat.router import Router
    from chat.tools import ToolContext, run

    _, admin, chat = tools_db
    llm = {**cfg.llm, "ollama_url": os.environ["CHAT_HARNESS_OLLAMA_URL"]}
    p = OllamaProvider(llm, prompt.router_prefix(cfg), lambda q, h, now: prompt.router_suffix(cfg, q, h, now),
                       model=os.environ.get("CHAT_HARNESS_MODEL") or None, timeout_s=900)
    q18 = next(x for x in QUESTIONS if x["id"] == "Q18")["question"]
    hist = []
    for x in QUESTIONS:
        if x.get("counts_for_criterion") and x["tool"] not in ("sql", "clarify") and len(hist) < cfg.thread["max_exchanges"]:
            try:
                hist.append(Exchange(x["question"], catalog.validate(H.fake_call(x))))
            except Exception:                                      # noqa: BLE001 – pytanie z niepełnym wywołaniem atrapy
                pass
    schema = sqlpath.sql_part(sql_config.views.text)
    correction = sqlpath.correction_text("SELECT local_day, sum(cost_zl) FROM chat_energy_minute WHERE device_id = "
                                         "'sim_pakowaczka' GROUP BY local_day ORDER BY 2 DESC LIMIT 3",
                                         "nieznana kolumna (SQLSTATE 42703)")
    bodies = {
        "prefiks (system + „?”)": p.body(p._prefix, "?", SQL_SCHEMA),
        "router, bez historii": p.tool_body(q18, (), NOW),
        f"router, historia {len(hist)} wymian": p.tool_body(q18, tuple(hist), NOW),
        "SQL (prefiks + reguły + widoki)": p.sql_body(q18, schema, NOW),
        "SQL z poprawką": p.sql_body(q18, schema, NOW, correction),
    }
    print(f"\nModel {p.model}, num_ctx {llm.get('num_ctx')}:")
    counts = {}
    if os.environ.get("CHAT_K5_ONLY_SQL"):                       # tylko ścieżka SQL (Q18, Q18a, Q18b), bez pomiaru tokenów
        bodies = {}
    for label, body in bodies.items():
        counts[label], secs = _eval_count(p, body, cold=True)
        print(f"  {label}: {counts[label]} tokenów (zimno, {secs:.0f} s)")
    # N4 (a): po routerze prompt SQL liczy tylko część za wspólnym prefiksem
    if bodies:
        _eval_count(p, bodies["router, bez historii"], cold=False)
        warm, secs = _eval_count(p, bodies["SQL (prefiks + reguły + widoki)"], cold=False)
        print(f"  SQL po routerze (ciepło): {warm} tokenów policzonych ({secs:.0f} s) – wspólny prefiks z pamięci")

    router = Router(cfg, p, lambda call, at: run(ToolContext(chat, cfg, at), call), app_version="harness", sql=sql_config)
    for qid in ("Q18", "Q18a", "Q18b"):
        x = next(v for v in QUESTIONS if v["id"] == qid)
        r = H.Harness(cfg, router, admin, NOW).run_one(x)
        print(f"  {r.line()}")
        print("    " + next((s for s in r.answer.splitlines() if s.startswith(("Zapytanie:", "Powód:"))), r.answer[:200]))
    assert bodies == {} or counts


# --- k5b: czas ścieżki SQL przy dwóch slotach Ollamy (review k5, p. 1) – informacyjnie, z modelem -------------------------------

class _Recorder:
    """Opener OllamaProvider, który zapisuje metryki każdego żądania (bez zmiany odpowiedzi): prompt_eval_count,
    prompt_eval_cached_count (Ollama 0.40.21 – tokeny z pamięci slotu llama-server), czasy w sekundach."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, request, timeout):
        import io
        import json
        import time
        import urllib.request
        kind = "sql" if b"Views:" in request.data else "router"
        t0 = time.monotonic()
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
        wall = time.monotonic() - t0
        try:
            d = json.loads(raw)
        except ValueError:
            d = {}
        ns = 1e9
        self.calls.append({"kind": kind, "wall_s": round(wall, 1), "prompt": d.get("prompt_eval_count"),
                           "cached": d.get("prompt_eval_cached_count"),
                           "prompt_s": round((d.get("prompt_eval_duration") or 0) / ns, 1), "gen": d.get("eval_count"),
                           "gen_s": round((d.get("eval_duration") or 0) / ns, 1),
                           "load_s": round((d.get("load_duration") or 0) / ns, 1)})

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()
        return _Resp(raw)


def _p95(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, -(-95 * len(xs) // 100) - 1))]


@pytest.mark.model
@pytest.mark.skipif(not os.environ.get("CHAT_K5B"), reason="pomiar k5b tylko z CHAT_K5B=1 (tests/k5b-measure.sh)")
def test_k5b_sql_latency_with_slots(tools_db, cfg, sql_config):
    """Rozgrzewanie (router, potem SQL), 3 rundy: router, Q18, router, Q18a. CHAT_K5B_SQL_START:
    shared – prompt SQL zaczyna się prefiksem routera (N4 a, stan k5); own – ta sama treść, ale część SQL (reguły + widoki)
    PRZED prefiksem routera, więc prompt SQL ma własny początek (llama-server wybiera slot po najdłuższym wspólnym początku)."""
    import json

    from chat import prompt
    from chat.llm.base import InvalidModelOutput, now_text
    from chat.llm.ollama import SQL_SCHEMA, OllamaProvider
    from chat.router import Router
    from chat.sqlpath import sql_part
    from chat.tools import ToolContext, run

    _, admin, chat = tools_db
    start = os.environ.get("CHAT_K5B_SQL_START", "shared")
    assert start in ("shared", "own")
    rec = _Recorder()
    llm = {**cfg.llm, "ollama_url": os.environ["CHAT_HARNESS_OLLAMA_URL"]}
    p = OllamaProvider(llm, prompt.router_prefix(cfg), lambda q, h, now: prompt.router_suffix(cfg, q, h, now),
                       model=os.environ.get("CHAT_HARNESS_MODEL") or None, timeout_s=900, opener=rec)
    if os.environ.get("CHAT_K5B_NUM_BATCH"):              # -b/-ub llama-server: ostatni punkt kontrolny SWA = koniec - (4 + ub)
        p._options["num_batch"] = int(os.environ["CHAT_K5B_NUM_BATCH"])
    if start == "own":
        def own_body(question, schema_text, now, correction=None):
            user = f"Now: {now_text(now)}\nQuestion: {question.strip()}" + (f"\n{correction}" if correction else "")
            return p.body(f"{schema_text}\n\n{p._prefix}", user, SQL_SCHEMA)
        p.sql_body = own_body
    router = Router(cfg, p, lambda call, at: run(ToolContext(chat, cfg, at), call), app_version="harness", sql=sql_config)
    h = H.Harness(cfg, router, admin, NOW)
    by_id = {x["id"]: x for x in QUESTIONS}
    print(f"\nk5b: model {p.model}, start promptu SQL: {start}, NUM_PARALLEL={os.environ.get('CHAT_K5B_NUM_PARALLEL')}, "
          f"num_batch={p._options.get('num_batch', 'domyślny')}")

    # rozgrzewanie jak przy starcie usługi: najpierw router, potem prompt SQL (w produkcji w tle)
    p.choose_tool("Ile energii zużyła pakowaczka wczoraj?", (), NOW)
    try:
        p.write_sql("Ile energii zużyła pakowaczka wczoraj?", sql_part(sql_config.views.text), NOW)
    except InvalidModelOutput:
        pass
    print("  rozgrzewanie: " + json.dumps(rec.calls, ensure_ascii=False))

    rows = []
    for rnd in (1, 2, 3):
        for qid in ("Q01", "Q18", "Q08", "Q18a"):
            n0 = len(rec.calls)
            r = h.run_one(by_id[qid])
            calls = rec.calls[n0:]
            rows.append({"round": rnd, "id": qid, "kind": "sql" if qid.startswith("Q18") else "router",
                         "latency_s": round(r.latency_s, 1), "ok": r.passed, "calls": calls})
            print(f"  r{rnd} {r.line()}  " + json.dumps(calls, ensure_ascii=False), flush=True)
    for kind in ("router", "sql"):
        lat = [x["latency_s"] for x in rows if x["kind"] == kind]
        print(f"  {kind}: n={len(lat)} mediana {sorted(lat)[len(lat) // 2]:.1f} s, p95 {_p95(lat):.1f} s, maks. {max(lat):.1f} s")
    print("K5B_JSON " + json.dumps({"start": start, "num_parallel": os.environ.get("CHAT_K5B_NUM_PARALLEL"),
                                    "num_batch": p._options.get("num_batch"), "rows": rows},
                                   ensure_ascii=False))
    assert rows
