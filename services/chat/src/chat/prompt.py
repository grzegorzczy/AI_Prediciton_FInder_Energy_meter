"""Prompt routera (D1, D4): stały prefiks i zmienna końcówka – jedno miejsce dla Ollamy i chmury (k4).

* Prefiks = instrukcja + katalog T1–T11 (catalog.prompt_text) + urządzenia z devices.yaml (zasada 3) + przykłady few-shot
  z config/chat.yaml. Zależy tylko od konfiguracji – bez „teraz” i bez danych z bazy – więc Ollama liczy go raz i trzyma
  w pamięci prefiksu (D1). Ten sam tekst idzie do chmury jako `systemInstruction` (D9: „schemat”).
* Końcówka (Ollama) = do N wymian wątku (pytanie + wywołanie, bez wyników – D4, zasada 5), urządzenia wykryte w pytaniu
  po aliasach (podpowiedź, D2), jednoznaczny okres z pytania (period_words, k4b), „teraz” ZA historią (pomiar 7.12: historia nie przesuwa wtedy „teraz” w pamięci prefiksu)
  i pytanie. Chmura składa końcówkę sama (llm/cloud.py: cloud_payload) z tych samych wymian, bez podpowiedzi aliasów.
* Wywołanie w historii jest skrócone (`compact_call`): bez argumentów równych wartości domyślnej i bez pustych – jak
  w przykładach („Omit arguments whose value equals the default”).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Iterable

from . import catalog, period_words
from .llm.base import Exchange, history_calls, now_text

RULES = """You are the router of a read-only chat about energy and machine data of one production plant.
Your ONLY job: choose ONE tool from the catalog and its arguments for the user's question (questions are in Polish).
Answer with ONE JSON object and nothing else: {"tool": "<name>", "args": {...}}.

Rules:
- Never compute numbers, dates or answers yourself. The code computes date ranges from "period" and runs the tool.
- "device": an id from the device list, "all" for all machines / the whole plant, or null when the user did not say which
  device. Never guess a device: if the question names no device, leave it out (the code will ask the user).
- "period": {"kind": ...}; "n" for last_n_hours, last_n_days, days_ago; "date" for day (YYYY-MM-DD) and month (YYYY-MM);
  "from"/"to" for range.
- Energy use and cost are ONE tool (energy_summary). Comparison with the previous period: "compare": "previous".
- The chat only reads data. Commands (switch off, acknowledge an alarm, change a threshold) and questions not about plant
  data: tool "out_of_scope".
- Ambiguous question: tool "clarify" with a short Polish question and options.
- If earlier calls are given and the question continues them ("A przedwczoraj?", "a dla mieszalnika?"), reuse the last tool
  and change only what the new question changes."""


def devices_text(cfg) -> str:
    """Urządzenia z devices.yaml: id, nazwa, rodzaj, mierzone wielkości (nazwy katalogu), znacznik symulacji."""
    lines = []
    for d in sorted(cfg.devices.values(), key=lambda d: d.id):
        sim = "; SIMULATION" if d.source == "sim" else ""
        lines.append(f"- {d.id}: {d.name} ({d.kind}; metrics: {', '.join(sorted(d.metrics))}{sim})")
    return "\n".join(lines)


def examples_text(cfg) -> str:
    """Przykłady few-shot z config/chat.yaml w postaci zapisanej w pliku (bez argumentów domyślnych – U1)."""
    lines = []
    for ex in cfg.examples:
        lines.append(f"Q: {ex['question']}")
        lines.append(f"A: {json.dumps(ex['raw'], ensure_ascii=False, sort_keys=True)}")
    return "\n".join(lines)


def router_prefix(cfg) -> str:
    """Stały prefiks promptu routera. Tylko konfiguracja – ten sam tekst przy każdym pytaniu (pamięć prefiksu Ollamy)."""
    return "\n\n".join([RULES, "Tools:\n" + catalog.prompt_text(), "Devices:\n" + devices_text(cfg),
                        "Examples:\n" + examples_text(cfg)])


def compact_call(call: dict) -> dict:
    """Wywołanie po catalog.validate → postać do historii: bez wartości domyślnych i pustych. Wynik przechodzi validate."""
    tool = catalog.TOOL_BY_NAME[call["tool"]]
    args = {}
    for p in tool.params:
        value = call["args"].get(p.name)
        if value is None or value == () or value == p.default:
            continue
        args[p.name] = list(value) if isinstance(value, tuple) else value
    return {"tool": tool.name, "args": args}


def device_hints(cfg, question: str) -> list[str]:
    """Urządzenia wymienione w pytaniu (aliasy z odmianą) – podpowiedź dla modelu, nie decyzja (model zwraca id, kod sprawdza)."""
    out = []
    for hit in cfg.aliases.find(question):
        if hit.target == "all":
            out.append("all (all devices)")
        else:
            out.append(f"{hit.target} ({cfg.devices[hit.target].name})")
    return out


def router_suffix(cfg, question: str, history: Iterable[Exchange], now: datetime) -> str:
    """Końcówka promptu: wcześniejsze wymiany (pytanie + wywołanie), podpowiedź urządzeń, „teraz” i pytanie."""
    lines = []
    for q, call in history_calls(history):
        lines.append(f"Earlier question: {q}")
        lines.append(f"Earlier call: {json.dumps(call, ensure_ascii=False, sort_keys=True)}")
    hints = device_hints(cfg, question)
    if hints:
        lines.append(f"Devices named in the question: {', '.join(hints)}")
    period = period_words.find(question, now.astimezone(cfg.timezone)).decisive
    if period is not None:                            # k4b: okres rozpoznany przez kod (jednoznaczny) – podpowiedź
        lines.append(f"Period named in the question: {json.dumps(period, ensure_ascii=False, sort_keys=True)}")
    lines.append(f"Now: {now_text(now)}")
    lines.append(f"Question: {question.strip()}")
    return "\n".join(lines)
