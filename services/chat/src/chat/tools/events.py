"""T6 events – alarmy i zdarzenia (D3): otwarte teraz albo trwające w okresie.

Otwarte = otwarte przed chwilą „teraz” i niezamknięte do niej. W okresie = zdarzenie, którego czas trwania przecina [od, do)
(także otwarte wcześniej i trwające w okresie – Q11). `machine` (stan maszyny) i `data` (tor danych) liczone osobno (Q10).
Przejścia poziomów z `details.transitions` (K0-U1). Treść komunikatu z bazy jest już w brzmieniu zasady 8 (analityka).
"""
from __future__ import annotations

from . import base
from .base import ToolContext, ToolResult

SEVERITY_RANK = {"info": 1, "warning": 2, "alarm": 3, "critical": 4}

EVENTS_SQL = """
SELECT id, device_id, category, kind, severity, opened_at, updated_at, closed_at, value_worst, threshold, unit, message,
       acknowledged_at, source,
       CASE WHEN jsonb_typeof(details -> 'transitions') = 'array' THEN jsonb_array_length(details -> 'transitions') ELSE 0 END
           AS transitions,
       details ->> 'close_reason' AS close_reason
FROM events
WHERE (%(devices)s::text[] IS NULL OR device_id = ANY(%(devices)s))
  AND (%(category)s::text IS NULL OR category = %(category)s)
  AND CASE severity WHEN 'critical' THEN 4 WHEN 'alarm' THEN 3 WHEN 'warning' THEN 2 ELSE 1 END >= %(min_rank)s
  AND opened_at < %(end)s AND opened_at <= %(now)s
  AND (closed_at IS NULL OR closed_at > %(start)s)
  AND (NOT %(open_only)s OR closed_at IS NULL OR closed_at > %(now)s)
ORDER BY opened_at DESC, id DESC
"""


def events(ctx: ToolContext, args: dict) -> ToolResult:
    device, open_only = args["device"], args["open_only"]
    category = None if args["category"] == "all" else args["category"]
    min_rank = SEVERITY_RANK[args["min_severity"]] if args["min_severity"] else 1
    if open_only or args["period"] is None:
        start = end = ctx.now
        period = {"kind": "now", "from": ctx.now.astimezone(ctx.tz).isoformat(), "to": ctx.now.astimezone(ctx.tz).isoformat()}
        open_only = True
        end_sql = ctx.now + base.MINUTE         # opened_at < end i opened_at ≤ now – wystarczy drugi warunek
    else:
        rng = base.resolve(ctx, args["period"], ctx.limit("daily_data_days"), "zdarzeń")
        start, end_sql = rng.start, rng.end
        period = base.period_info(rng, ctx.tz)
    ids = None if device in (None, "all") else [device]
    rows = ctx.query(EVENTS_SQL, {"devices": ids, "category": category, "min_rank": min_rank, "start": start,
                                  "end": end_sql, "now": ctx.now, "open_only": open_only})
    result = ToolResult("events", {**args, "open_only": open_only}, period=period)
    by_cat: dict[str, int] = {"machine": 0, "data": 0}
    by_sev: dict[str, int] = {}
    for r in rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
        by_sev[r["severity"]] = by_sev.get(r["severity"], 0) + 1
        r["is_open"] = r["closed_at"] is None or r["closed_at"] > ctx.now
        r["device_name"] = ctx.cfg.devices[r["device_id"]].name if r["device_id"] in ctx.cfg.devices else r["device_id"]
        for k in ("opened_at", "updated_at", "closed_at", "acknowledged_at"):
            if r[k] is not None:
                r[k] = r[k].astimezone(ctx.tz).isoformat()
    result.rows = rows
    result.summary = {"count": len(rows), "by_category": by_cat, "by_severity": by_sev,
                      "open": sum(1 for r in rows if r["is_open"])}
    ids_for_source = ids or sorted(ctx.cfg.devices)
    result.meta = {"sources": sorted({ctx.device(r["device_id"]).source for r in rows if r["device_id"] in ctx.cfg.devices})
                   or base.sources(ctx, ids_for_source), "source_table": "events"}
    return result
