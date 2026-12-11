"""T10 csv_report – plik CSV do pobrania (D3, D8, L2).

Raport składa się z wyników innych narzędzi (te same liczby co w odpowiedzi), więc nie ma osobnych wzorów:
energy_daily / energy_hourly – T1 z podziałem na doby / godziny dla każdego urządzenia z energią; events – T6; state_periods – T5;
measurement_hourly – T8 z podziałem na godziny; pump_daily – doby pompy z `pump_1m_calc` (minuty pracy, drgania i temperatura
w pracy, przepływ).
Format (D8, Q17): separator `;`, przecinek dziesiętny, daty `dd.mm.rrrr`, czas lokalny, nagłówki po polsku, UTF-8 z BOM
(Excel). Treść pliku w `meta["csv"]`; zapis pliku ważnego 7 dni i link – usługa HTTP (k6).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from .. import labels
from . import base
from .base import ToolContext, ToolError, ToolResult
from .energy import _compute, _full_days_only
from .events import events as events_tool
from .measurements import measurement_stats
from .status import state_periods

PUMP_DAILY_SQL = """
SELECT (bucket AT TIME ZONE %(tz)s)::date AS day, count(*) FILTER (WHERE running) AS run_minutes,
       avg(vibration_avg) FILTER (WHERE running) AS vibration, max(bearing_temperature_max) AS bearing_temperature_max,
       avg(flow_avg) FILTER (WHERE running) AS flow
FROM pump_1m_calc
WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s
GROUP BY 1 ORDER BY 1
"""


# Arkusz (Excel, LibreOffice) czyta komórkę zaczynającą się od tych znaków jako formułę (CSV injection, review k6 W1).
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_text(text: str) -> str:
    """Komórka TEKSTOWA: na początku znak formuły → apostrof przed nią (arkusz pokaże tekst, nie policzy formuły);
    separator „;” i końce wierszy zamienione. Liczb tu nie podajemy – „-1,5” z fmt zostaje liczbą."""
    if text.startswith(FORMULA_START):
        text = "'" + text
    return text.replace(";", ",").replace("\r", " ").replace("\n", " ")


def fmt(value) -> str:
    """Wartość komórki po polsku: przecinek dziesiętny, data dd.mm.rrrr, czas dd.mm.rrrr HH:MM, brak = pusta komórka.
    Tekst – przez safe_text (bez formuł arkusza); liczby (także ujemne) bez zmian."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "tak" if value else "nie"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f").replace(".", ",")
    if isinstance(value, float):
        return f"{value:.6g}".replace(".", ",") if abs(value) < 1e6 else f"{value:.1f}".replace(".", ",")
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = str(value)
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":          # ISO z wyników narzędzi
        try:
            dt = datetime.fromisoformat(text)
            return dt.strftime("%d.%m.%Y") if len(text) == 10 else dt.strftime("%d.%m.%Y %H:%M")
        except ValueError:
            pass
    return safe_text(text)


def to_csv(header: list[str], rows: list[list]) -> str:
    lines = [";".join(safe_text(str(h)) for h in header)] + [";".join(fmt(v) for v in r) for r in rows]
    return "﻿" + "\r\n".join(lines) + "\r\n"


def _energy(ctx: ToolContext, args: dict, hourly: bool) -> tuple[list[str], list[list], dict]:
    ids, skipped = base.energy_devices(ctx, args["device"])
    if not ids:
        raise ToolError("urządzenie nie ma pomiaru energii")
    rng = base.periods.resolve(args["period"], ctx.now, ctx.tz)
    if not hourly:
        rng, _ = _full_days_only(ctx, rng, "day")        # rok bieżący: do ostatniej pełnej doby, jak T1 (zakres widać w odpowiedzi)
    out = []
    for d in ids:
        part = _compute(ctx, [d], rng, "hour" if hourly else "day")
        for r in part["rows"]:
            out.append([r["key"], d, ctx.device(d).name, r["energy_kwh"], r["cost_zl"], r["coverage"],
                        "tak" if r["price_provisional"] else "nie"])
    header = ["Godzina" if hourly else "Doba", "Urządzenie", "Nazwa", "Energia [kWh]", "Koszt [zł]", "Pokrycie",
              "Stawki tymczasowe"]
    return header, out, {"period": base.period_info(rng, ctx.tz), "skipped": skipped, "sources": base.sources(ctx, ids)}


def csv_report(ctx: ToolContext, args: dict) -> ToolResult:
    report = args["report"]
    if report in ("energy_daily", "energy_hourly"):
        header, rows, info = _energy(ctx, args, report == "energy_hourly")
    elif report == "events":
        r = events_tool(ctx, {"device": args["device"], "period": args["period"], "open_only": False, "category": "all",
                              "min_severity": None})
        header = ["Otwarte", "Zamknięte", "Urządzenie", "Kategoria", "Rodzaj", "Poziom", "Komunikat"]
        rows = [[e["opened_at"], e["closed_at"], e["device_id"], labels.value_text("category", e["category"]),
                 labels.value_text("kind", e["kind"]), labels.value_text("severity", e["severity"]), e["message"]]
                for e in r.rows]
        info = {"period": r.period, "sources": r.meta["sources"]}
    elif report == "state_periods":
        if args["device"] in (None, "all"):
            raise ToolError("raport stanów dla jednego urządzenia")
        r = state_periods(ctx, {"device": args["device"], "period": args["period"], "state": None})
        header = ["Stan", "Od", "Do", "Minuty"]
        rows = [[labels.value_text("state", x["state"]), x["start"], x["end"], x["minutes"]] for x in r.rows]
        info = {"period": r.period, "sources": r.meta.get("sources", [])}
    elif report == "measurement_hourly":
        if args["device"] in (None, "all"):
            raise ToolError("raport godzinowy wielkości dla jednego urządzenia")
        r = measurement_stats(ctx, {"device": args["device"], "metric": args["metric"], "period": args["period"],
                                    "agg": "all", "group_by": "hour", "compare": "none"})
        header = ["Godzina", "Min", "Średnia", "Maks", "Próbki"]
        rows = [[x["key"], x["min"], x["avg"], x["max"], x["samples"]] for x in r.rows]
        info = {"period": r.period, "sources": r.meta["sources"]}
    else:                                                           # pump_daily
        dev = args["device"]
        pumps = [d for d in ctx.cfg.devices if ctx.device(d).kind == "pump"] if dev in (None, "all") else [dev]
        if not pumps or any(ctx.device(d).kind != "pump" for d in pumps):
            raise ToolError("raport dobowy pompy tylko dla pompy")
        rng = base.resolve(ctx, args["period"], ctx.limit("minute_data_days"), "danych minutowych")
        first, last, _ = base.full_minutes(rng)
        header = ["Doba", "Pompa", "Minuty pracy", "Drgania w pracy [mm/s]", "Temperatura łożyska maks. [°C]",
                  "Przepływ w pracy [m³/h]"]
        rows = []
        for d in pumps:
            for x in ctx.query(PUMP_DAILY_SQL, {"device": d, "tz": ctx.tz_name, "start": first, "end": last}):
                rows.append([x["day"], d, x["run_minutes"], x["vibration"], x["bearing_temperature_max"], x["flow"]])
        info = {"period": base.period_info(rng, ctx.tz), "sources": base.sources(ctx, pumps)}
    result = ToolResult("csv_report", args, period=info["period"])
    result.rows = [dict(zip(header, r)) for r in rows[: ctx.limit("table_rows")]]
    result.summary = {"report": report, "rows": len(rows), "columns": header,
                      "filename": f"{report}_{(info['period'] or {}).get('from', '')[:10]}.csv"}
    result.meta = {"csv": to_csv(header, rows), "sources": info.get("sources", []), "skipped": info.get("skipped", []),
                   "valid_days": ctx.limit("csv_valid_days")}
    if not rows:
        result.status = "no_data"
    return result
