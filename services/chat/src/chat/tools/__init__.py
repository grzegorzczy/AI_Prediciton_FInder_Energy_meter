"""Narzędzia T1–T11 (D3). `run` wykonuje wywołanie po `catalog.validate` w jednej transakcji tylko do odczytu (zasada 4).

k3 (6.12): T1–T11.
"""
from __future__ import annotations

from typing import Callable

from .. import catalog, db
from .base import ToolContext, ToolError, ToolResult
from .energy import energy_summary, idle_off_hours, ranking
from .events import events
from .forecast import energy_forecast
from .measurements import measurement_stats
from .pump import pump_condition
from .quality import data_quality
from .reports import csv_report
from .status import device_status, state_periods

HANDLERS: dict[str, Callable[[ToolContext, dict], ToolResult]] = {
    "energy_summary": energy_summary,
    "ranking": ranking,
    "idle_off_hours": idle_off_hours,
    "device_status": device_status,
    "state_periods": state_periods,
    "events": events,
    "pump_condition": pump_condition,
    "measurement_stats": measurement_stats,
    "data_quality": data_quality,
    "csv_report": csv_report,
    "energy_forecast": energy_forecast,
}


def run(ctx: ToolContext, call: dict) -> ToolResult:
    """Wywołanie musi być po `catalog.validate` i kompletne (`catalog.missing` puste – inaczej router dopytuje, D4)."""
    gaps = catalog.missing(call)
    if gaps:
        raise ToolError(f"brak parametrów {gaps} – najpierw dopytanie")
    handler = HANDLERS.get(call["tool"])
    if handler is None:
        raise ToolError(f"narzędzie {call['tool']} nie jest jeszcze dostępne")
    with db.read_only(ctx.conn, ctx.cfg.limits["statement_timeout_s"]):
        return handler(ctx, call["args"])


__all__ = ["HANDLERS", "ToolContext", "ToolError", "ToolResult", "run"]
