"""Przycisk „Otwórz w Grafanie” (D10, k6): właściwy pulpit z zakresem odpowiedzi i urządzeniem (tabela rozdz. 4 e6-k0-plan.md).

Adres Grafany przychodzi z config/chat.yaml (web.grafana_url – adres z przeglądarki użytkownika, U4), tu tylko ścieżka:
/d/<uid>?from=<ms>&to=<ms>&var-<zmienna>=<urządzenie>. Uid i nazwy zmiennych pulpitów pilnuje test z grafana/dashboards/*.json
(tests/grafana/test_chat_dashboard.py). Urządzenie trafia do zmiennej tylko wtedy, gdy lista pulpitu je zawiera (rodzaj; pulpity
„Jakość energii” i „Stan i diagnostyka” pokazują tylko liczniki prawdziwe – W3 etapu 2), inaczej pulpit wybiera pierwsze z listy.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode


@dataclass(frozen=True)
class Dashboard:
    uid: str
    title: str
    var: str | None = None           # zmienna urządzenia w pulpicie
    kind: str | None = None          # rodzaj urządzeń na liście zmiennej (devices.kind)
    real_only: bool = False          # lista tylko z licznikami prawdziwymi


DASHBOARDS = {d.uid: d for d in (
    Dashboard("aip-przeglad", "Przegląd", "device", "energy_meter"),
    Dashboard("aip-na-zywo", "Licznik na żywo", "device", "energy_meter"),
    Dashboard("aip-jakosc", "Jakość energii", "device", "energy_meter", real_only=True),
    Dashboard("aip-energia", "Energia i profil", "device", "energy_meter"),
    Dashboard("aip-diagnostyka", "Stan i diagnostyka", "device", "energy_meter", real_only=True),
    Dashboard("aip-flota", "Flota"),
    Dashboard("aip-pompa", "Pompa", "pump", "pump"),
    Dashboard("aip-koszty", "Koszty i stany", "meters", "energy_meter"),
    Dashboard("aip-alarmy", "Alarmy"),
)}

QUALITY_METRICS = ("voltage", "frequency", "power_factor", "thd_voltage", "thd_current", "phase_angle", "reactive_ratio")
LIVE_METRICS = ("current", "apparent_power", "reactive_power")      # wykresy na pulpicie „Licznik na żywo”
DIAGNOSTIC_METRICS = ("meter_temperature", "run_time")
COST_GROUPS = ("zone", "shift", "component", "state")


def dashboard_for(call: dict | None, devices: dict) -> str | None:
    """Pulpit dla wywołania narzędzia (rozdz. 4 planu k0). None – ścieżka SQL, dopytanie, odmowa (bez linku)."""
    if not call or not isinstance(call.get("args"), dict):
        return None
    tool, a = call.get("tool"), call["args"]
    dev = devices.get(a.get("device") or "")
    pump = dev is not None and dev.kind == "pump"
    every = a.get("device") in (None, "all")
    if tool == "energy_summary":
        if a.get("group_by") in COST_GROUPS:
            return "aip-koszty"
        return "aip-flota" if every else "aip-energia"
    if tool == "ranking":
        return "aip-flota" if a.get("measure", "energy") == "energy" else "aip-koszty"
    if tool in ("idle_off_hours", "energy_forecast"):
        return "aip-koszty"
    if tool == "device_status":
        return "aip-pompa" if pump else "aip-flota" if every else "aip-przeglad"
    if tool == "state_periods":
        return "aip-pompa" if pump else "aip-koszty"
    if tool == "events":
        return "aip-alarmy"
    if tool == "pump_condition":
        return "aip-pompa"
    if tool == "data_quality":
        return "aip-flota" if every else "aip-diagnostyka"
    if tool == "measurement_stats":
        return _measurement_dashboard(a, pump, every)
    if tool == "csv_report":
        report = a.get("report")
        if report in ("energy_daily", "energy_hourly"):
            return "aip-flota" if every else "aip-energia"
        if report == "measurement_hourly":
            return _measurement_dashboard({**a, "period": None}, pump, every)
        return {"events": "aip-alarmy", "pump_daily": "aip-pompa", "state_periods": "aip-koszty"}.get(report)
    return None


def _measurement_dashboard(a: dict, pump: bool, every: bool) -> str:
    metric = a.get("metric")
    if pump:
        return "aip-pompa"
    if every:
        return "aip-flota"
    if (a.get("period") or {}).get("kind") == "now" or metric in LIVE_METRICS:
        return "aip-na-zywo"
    if metric in QUALITY_METRICS:
        return "aip-jakosc"
    if metric in DIAGNOSTIC_METRICS:
        return "aip-diagnostyka"
    if metric == "reactive_energy":
        return "aip-energia"
    return "aip-przeglad"


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def url(grafana_url: str, uid: str, period: dict | None = None, device: str | None = None, devices: dict | None = None) -> str:
    """Adres pulpitu: zakres odpowiedzi (ms od epoki; „teraz” – ostatnia godzina) i urządzenie, jeśli pulpit je ma."""
    dash = DASHBOARDS[uid]
    q: list[tuple[str, str]] = []
    if period and period.get("from") and period.get("to"):
        if period.get("kind") == "now" or period["from"] == period["to"]:
            q += [("from", "now-1h"), ("to", "now")]
        else:
            q += [("from", str(_ms(period["from"]))), ("to", str(_ms(period["to"])))]
    dev = (devices or {}).get(device or "")
    if dash.var and dev is not None and dev.kind == dash.kind and (not dash.real_only or dev.source == "real"):
        q.append((f"var-{dash.var}", dev.id))
    return f"{grafana_url.rstrip('/')}/d/{uid}" + (f"?{urlencode(q)}" if q else "")


def for_answer(grafana_url: str, call: dict | None, period: dict | None, answer_links: list[dict], devices: dict) -> list[dict]:
    """Linki karty odpowiedzi: z katalogu odpowiedzi (L7–L9: uid w answer.links) albo pulpit narzędzia z zakresem i urządzeniem."""
    out = []
    for link in answer_links:
        if link.get("uid") in DASHBOARDS:
            out.append({"title": link.get("title") or DASHBOARDS[link["uid"]].title, "url": url(grafana_url, link["uid"])})
    uid = dashboard_for(call, devices)
    if uid is not None and not out:
        device = (call or {}).get("args", {}).get("device")
        out.append({"title": DASHBOARDS[uid].title, "url": url(grafana_url, uid, period, device, devices)})
    return out
