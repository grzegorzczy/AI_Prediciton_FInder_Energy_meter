"""Narzędzia T1–T11 (D3). `run` wykonuje wywołanie po `catalog.validate` w jednej transakcji tylko do odczytu (zasada 4).

k3 (6.12): T1–T6. T7–T11 – dokończenie k3 (7.12).
"""
from __future__ import annotations

from typing import Callable

from .. import catalog, db
from .base import ToolContext, ToolError, ToolResult
from .energy import energy_summary, idle_off_hours, ranking
from .events import events
from .status import device_status, state_periods

HANDLERS: dict[str, Callable[[ToolContext, dict], ToolResult]] = {
    "energy_summary": energy_summary,
    "ranking": ranking,
    "idle_off_hours": idle_off_hours,
    "device_status": device_status,
    "state_periods": state_periods,
    "events": events,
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
