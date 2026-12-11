"""Katalog narzędzi routera (D3 + luki L1–L10 przyjęte 5.12, uwaga U1 z e6-k0-review.md).

Model wybiera tylko narzędzie i parametry ({"tool": ..., "args": {...}}); liczby, daty i teksty liczy kod (D1).
U1 – większy katalog a trafność małego modelu:
  * każdy parametr opcjonalny ma wartość domyślną – model podaje tylko to, co od niej odbiega (`validate` uzupełnia resztę);
  * opisy krótkie (prompt routera = stały prefiks, liczony raz – D1);
  * przykłady few-shot (głównie T8) są w config/chat.yaml i przechodzą przez `validate`.
`device` / `period` bez wartości = None = „nie podano” – kod dopytuje (D2, D4), nigdy nie zgaduje (`missing`).
Nazwy narzędzi zgodne z zamrożoną migawką pomiaru tests/bench/tools_catalog.json (test w k1).
Bez danych urządzeń (zasada 3): lista urządzeń i ich wielkości przychodzą z config.py (devices.yaml).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import CallError

# D2: rodzaje okresów; zakres liczy periods.py
PERIOD_KINDS = ("now", "today", "yesterday", "this_week", "last_week", "this_month", "last_month", "last_weekend",
                "last_n_hours", "last_n_days", "days_ago", "day", "month", "range",
                "this_year", "last_year", "year")        # rok: E6 po powrocie (nowe rodzaje na końcu – migawka pomiaru bez nich)
PERIOD_NEEDS = {"last_n_hours": ("n",), "last_n_days": ("n",), "days_ago": ("n",), "day": ("date",), "month": ("date",),
                "range": ("from", "to"), "year": ("date",)}
PERIOD_KEYS = ("kind", "n", "date", "from", "to")
MAX_N = 3660                         # górna granica n (dni / godzin) – dalej i tak zatrzymają limity zakresu (D3)


@dataclass(frozen=True)
class Metric:
    label: str                       # nazwa po polsku (szablony k4)
    unit: str
    kinds: tuple[str, ...]           # rodzaje urządzeń (devices.yaml `kind`)
    db_metric: str | None            # nazwa w measurements; None = wielkość pochodna (L6, L7)
    aggs: tuple[str, ...] = ("min", "avg", "max", "all")


# T8: wielkości. Które urządzenie mierzy którą – config.device_metrics (profil z devices.yaml, symulator, pochodne).
METRICS: dict[str, Metric] = {
    "active_power": Metric("moc czynna", "W", ("energy_meter",), "active_power"),
    "reactive_power": Metric("moc bierna", "var", ("energy_meter",), "reactive_power"),
    "apparent_power": Metric("moc pozorna", "VA", ("energy_meter",), "apparent_power"),
    "power_factor": Metric("współczynnik mocy", "", ("energy_meter",), "power_factor"),
    "voltage": Metric("napięcie", "V", ("energy_meter",), "voltage", ("min", "avg", "max", "all", "outside_band")),
    "current": Metric("prąd", "A", ("energy_meter",), "current"),
    "frequency": Metric("częstotliwość", "Hz", ("energy_meter",), "frequency",
                        ("min", "avg", "max", "all", "outside_band")),
    "thd_voltage": Metric("THD napięcia", "%", ("energy_meter",), "thd_voltage"),
    "thd_current": Metric("THD prądu", "%", ("energy_meter",), "thd_current"),
    "phase_angle": Metric("kąt U–I", "°", ("energy_meter",), "phase_angle"),
    "meter_temperature": Metric("temperatura licznika", "°C", ("energy_meter",), "meter_temperature"),
    "run_time": Metric("czas pracy licznika", "s", ("energy_meter",), "run_time"),
    # L6: energia bierna (całka Q i przyrost licznika varh) – tylko suma
    "reactive_energy": Metric("energia bierna", "varh", ("energy_meter",), None, ("sum",)),
    # L7: stosunek mocy biernej do czynnej Q/P
    "reactive_ratio": Metric("stosunek Q/P", "", ("energy_meter",), None),
    "vibration": Metric("drgania", "mm/s", ("pump",), "vibration_rms"),
    "bearing_temperature": Metric("temperatura łożyska", "°C", ("pump",), "bearing_temperature"),
    "motor_current": Metric("prąd silnika", "A", ("pump",), "motor_current"),
    "flow": Metric("przepływ", "m³/h", ("pump",), "flow"),
    "speed": Metric("obroty", "rpm", ("pump",), "speed"),
}
AGGS = ("min", "avg", "max", "all", "sum", "outside_band")


@dataclass(frozen=True)
class Param:
    name: str
    type: str                        # device | pump_device | period | enum | int | bool | str | str_list | metric
    default: Any = None
    choices: tuple[Any, ...] = ()    # enum: dozwolone wartości (None dozwolone, gdy default None albo w choices)
    needed: bool = False             # None = brak → dopytanie (D4)
    minimum: int | None = None
    maximum: int | None = None
    hint: str = ""                   # krótki opis do promptu (U1)


@dataclass(frozen=True)
class Tool:
    name: str
    id: str
    description: str
    params: tuple[Param, ...] = field(default_factory=tuple)

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)


def _device(needed: bool = True, default: Any = None) -> Param:
    return Param("device", "device", default=default, needed=needed)


def _period(needed: bool = True) -> Param:
    return Param("period", "period", needed=needed)


TOOLS: tuple[Tool, ...] = (
    Tool("energy_summary", "T1", "Energy use AND cost (always both) of a device or all devices in a period.",
         (_device(), _period(),
          Param("group_by", "enum", "none", ("none", "hour", "day", "shift", "state", "zone", "component")),   # L3: hour
          Param("compare", "enum", "none", ("none", "previous")))),
    Tool("ranking", "T2", "Which machines used or cost the most: ranking of all devices (never for one device).",
         (Param("measure", "enum", "energy", ("energy", "cost", "idle_minutes", "idle_cost", "off_hours_energy"),
                hint="cost = total cost; idle_cost / idle_minutes = cost / minutes of idle running (\"bieg jałowy\"); "
                     "off_hours_energy = energy outside working hours"),
          _period(), Param("top_n", "int", 5, minimum=1, maximum=20))),
    Tool("idle_off_hours", "T3", "Idle running (\"bieg jałowy\") during shifts and energy outside working hours (standby, "
         "machines left on), base load: minutes, kWh AND cost of idle running / standby of a device or all devices.",
         (_device(), _period())),
    Tool("device_status", "T4", "State now: run / idle / off / no data, power, age of last reading, open events "
         "(not the pump condition assessment - that is pump_condition).",
         (_device(),)),
    Tool("state_periods", "T5", "List of state intervals: when a machine or pump ran or stood still, first start, last "
         "stop, longest stop, minutes per state. No energy and no cost (cost of idle running: idle_off_hours).",
         (_device(), _period(), Param("state", "enum", None, ("run", "idle", "off")))),                        # L10: pompa
    Tool("events", "T6", "Alarms and events: open now or within a period.",
         (_device(needed=False), _period(needed=False), Param("open_only", "bool", False),
          Param("category", "enum", "all", ("machine", "data", "all")),
          Param("min_severity", "enum", None, ("info", "warning", "alarm", "critical")))),
    Tool("pump_condition", "T7", "Pump condition assessment: assessment level, vibration, bearing temperature, deviation "
         "from healthy state, trend, estimated number of days until the threshold is exceeded. Any question about the "
         "pump's condition, wear or time left to a threshold.",
         (Param("device", "pump_device", needed=True), Param("history_days", "int", None, minimum=1, maximum=366))),
    Tool("measurement_stats", "T8", "Min / avg / max of a measured quantity; the value now; hourly or daily table.",
         (_device(), Param("metric", "metric", needed=True), _period(),
          Param("agg", "enum", "all", AGGS, hint="sum only for reactive_energy; outside_band = minutes outside band"),
          Param("group_by", "enum", "none", ("none", "hour", "day")),                                            # L2
          Param("compare", "enum", "none", ("none", "previous")))),                                              # L5
    Tool("data_quality", "T9", "Gaps in data, meter errors, PLC offline, data windows.",
         (_device(needed=False), _period())),
    Tool("csv_report", "T10", "CSV file to download.",
         (Param("report", "enum", "energy_daily",
                ("energy_daily", "energy_hourly", "events", "pump_daily", "state_periods", "measurement_hourly")),  # L2
          _device(needed=False, default="all"), _period(),
          Param("metric", "metric", None, hint="only for measurement_hourly"))),
    Tool("energy_forecast", "T11", "Estimated energy use and cost until the end of this month or for next month.",
         (_device(needed=False, default="all"), Param("month", "enum", "current", ("current", "next")))),
    Tool("sql", "sql", "Only when no tool above fits a question about plant data."),
    Tool("clarify", "clarify", "Device, period or meaning unclear: ask the user (short Polish question).",
         (Param("question", "str", needed=True), Param("options", "str_list", ()))),
    Tool("out_of_scope", "out_of_scope", "Not about plant data, or a command to change something - the chat only reads.",
         (Param("reason", "enum", "off_topic", ("command", "off_topic")),)),
)
TOOL_BY_NAME = {t.name: t for t in TOOLS}
CONTROL_TOOLS = ("sql", "clarify", "out_of_scope")


# --- JSON Schema dla Ollamy (`format`) -----------------------------------------------------------------------------------------

def _param_schema(p: Param) -> dict:
    if p.type in ("device", "pump_device"):
        return {"type": ["string", "null"]}
    if p.type == "period":
        return {"type": ["object", "null"],
                "properties": {"kind": {"enum": list(PERIOD_KINDS)}, "n": {"type": "integer", "minimum": 1, "maximum": MAX_N},
                               "date": {"type": "string"}, "from": {"type": "string"}, "to": {"type": "string"}},
                "required": ["kind"], "additionalProperties": False}
    if p.type == "metric":
        return {"enum": [*METRICS, None] if p.default is None and not p.needed else list(METRICS)}
    if p.type == "enum":
        return {"enum": [*p.choices, *([None] if p.default is None else [])]}
    if p.type == "int":
        s: dict = {"type": ["integer", "null"] if p.default is None else "integer"}
        if p.minimum is not None:
            s["minimum"] = p.minimum
        if p.maximum is not None:
            s["maximum"] = p.maximum
        return s
    if p.type == "bool":
        return {"type": "boolean"}
    if p.type == "str_list":
        return {"type": "array", "items": {"type": "string"}}
    return {"type": "string"}


def response_schema(strict: bool = False) -> dict:
    """Schemat odpowiedzi routera. strict=False – jak w pomiarze 6.12 (nazwa z listy + dowolny obiekt `args`, argumenty sprawdza
    `validate`); strict=True – `anyOf` z osobnym schematem argumentów każdego narzędzia (wybór po pomiarze/k8, llm.strict_schema)."""
    if not strict:
        return {"type": "object", "properties": {"tool": {"type": "string", "enum": [t.name for t in TOOLS]},
                                                 "args": {"type": "object"}},
                "required": ["tool", "args"]}
    variants = []
    for t in TOOLS:
        args = {"type": "object", "properties": {p.name: _param_schema(p) for p in t.params}, "additionalProperties": False}
        variants.append({"type": "object", "properties": {"tool": {"const": t.name}, "args": args},
                         "required": ["tool", "args"], "additionalProperties": False})
    return {"anyOf": variants}


# --- opis do promptu (U1: krótko, wartości domyślne widoczne) ----------------------------------------------------------------

def _param_text(p: Param) -> str:
    if p.type == "device":
        base = 'device (id | "all")'
    elif p.type == "pump_device":
        base = "device (pump id)"
    elif p.type == "period":
        base = "period"
    elif p.type == "metric":
        base = "metric (see metrics)"
    elif p.type == "enum":
        base = f"{p.name}: {'|'.join(str(c) for c in p.choices)}"
    elif p.type == "int":
        base = f"{p.name} (integer)"
    elif p.type == "bool":
        base = f"{p.name} (true|false)"
    elif p.type == "str_list":
        base = f"{p.name} (list of strings)"
    else:
        base = f"{p.name} (text)"
    if not p.needed and p.type not in ("device", "period") and p.default not in (None, ()):
        base += f" [default {str(p.default).lower() if isinstance(p.default, bool) else p.default}]"
    elif not p.needed and p.type in ("device", "period") and p.default is not None:
        base += f" [default {p.default}]"
    if p.hint:
        base += f" – {p.hint}"
    return base


# k4b (review k4 pkt 1): jedna linia na rodzaj okresu z D2. U2 (review k1): „w ostatnim tygodniu” = ostatnie 7 dni,
# „w zeszłym tygodniu” = poprzedni tydzień kalendarzowy. C7 (6.12): „w ostatnim miesiącu” = ostatnie 30 dni, last_month = zeszły.
PERIOD_LINES = (
    "Periods (pick the kind that matches the words; the code computes the dates):",
    "- now: \"teraz\", \"w tej chwili\", \"aktualnie\".",
    "- today: \"dziś\", \"dzisiaj\".",
    "- yesterday: \"wczoraj\".",
    "- days_ago n: \"przedwczoraj\" = n=2, \"N dni temu\" = n=N.",
    "- this_week: \"w tym tygodniu\" (Monday until now).",
    "- last_week: \"w zeszłym / poprzednim tygodniu\" (previous calendar week).",
    "- last_n_days n: \"w ostatnich N dniach\"; \"w ostatnim tygodniu\", \"przez ostatni tydzień\" = last_n_days n=7; "
    "\"w ostatnim miesiącu\", \"przez ostatni miesiąc\" = last_n_days n=30.",
    "- last_n_hours n: \"w ostatnich N godzinach\"; \"ostatnia doba\" = n=24.",
    "- last_weekend: \"w ostatni / zeszły weekend\", \"w weekend\" (last finished weekend).",
    "- this_month: \"w tym miesiącu\".",
    "- last_month: \"w zeszłym / poprzednim miesiącu\" = last_month.",
    "- month date YYYY-MM: a named month (\"w październiku\", \"za listopad\"); without a year - the latest such month "
    "that is not in the future.",
    "- day date YYYY-MM-DD: one date (\"5 grudnia\", \"5.12\").",
    "- range from/to: \"od … do …\" with dates.",
    "- this_year: \"w tym roku\", \"od początku roku\".",
    "- last_year: \"w zeszłym / poprzednim roku\".",
    "- year date YYYY: a year given as a number.",
)


def prompt_text() -> str:
    """Katalog do stałego prefiksu promptu: jedna linia na narzędzie, wielkości T8 na końcu. Parametry z wartością domyślną
    pomija się w odpowiedzi, gdy wartość się zgadza (U1)."""
    lines = []
    for t in TOOLS:
        params = "; ".join(_param_text(p) for p in t.params) or "no arguments"
        lines.append(f"- {t.name}: {t.description} Args: {params}.")
    metric_lines = ", ".join(f"{name} ({'/'.join(m.kinds)})" for name, m in METRICS.items())
    lines.append(f"Metrics for measurement_stats: {metric_lines}.")
    lines.extend(PERIOD_LINES)
    lines.append("Omit arguments whose value equals the default.")
    return "\n".join(lines)


# --- walidacja wywołania od modelu ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DeviceRef:
    """To, co walidacja wie o urządzeniu (z config.py): rodzaj i mierzone wielkości (nazwy z METRICS)."""
    kind: str
    metrics: frozenset[str]


def _check_period(value: Any, where: str) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise CallError(f"{where}: okres musi być obiektem {{\"kind\": …}}")
    unknown = sorted(set(value) - set(PERIOD_KEYS))
    if unknown:
        raise CallError(f"{where}: nieznane pola okresu {unknown}")
    kind = value.get("kind")
    if kind not in PERIOD_KINDS:
        raise CallError(f"{where}: nieznany rodzaj okresu {kind!r}")
    for key in PERIOD_NEEDS.get(kind, ()):
        if value.get(key) in (None, ""):
            raise CallError(f"{where}: okres {kind} wymaga pola {key!r}")
    if "n" in value and value["n"] is not None:
        if isinstance(value["n"], bool) or not isinstance(value["n"], int) or not 1 <= value["n"] <= MAX_N:
            raise CallError(f"{where}: n musi być liczbą całkowitą 1–{MAX_N}")
    for key in ("date", "from", "to"):
        if value.get(key) is not None and not isinstance(value[key], str):
            raise CallError(f"{where}: {key} musi być tekstem daty")
    return {k: value[k] for k in PERIOD_KEYS if value.get(k) is not None}


def _check_value(p: Param, value: Any, where: str) -> Any:
    if value is None:                # null od modelu = „nie podano” = wartość domyślna (U1; dla device/period – None)
        return p.default
    if p.type in ("device", "pump_device"):
        if not isinstance(value, str) or not value:
            raise CallError(f"{where}: urządzenie musi być id z listy albo \"all\"")
        if p.type == "pump_device" and value == "all":
            raise CallError(f"{where}: stan techniczny dotyczy jednej pompy, nie \"all\"")
        return value
    if p.type == "period":
        return _check_period(value, where)
    if p.type == "metric":
        if not isinstance(value, str) or value not in METRICS:
            raise CallError(f"{where}: nieznana wielkość {value!r}")
        return value
    if p.type == "enum":
        if not isinstance(value, (str, int)) or isinstance(value, bool) or value not in p.choices:
            raise CallError(f"{where}: wartość {value!r} spoza listy {list(p.choices)}")
        return value
    if p.type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise CallError(f"{where}: oczekiwana liczba całkowita")
        if (p.minimum is not None and value < p.minimum) or (p.maximum is not None and value > p.maximum):
            raise CallError(f"{where}: liczba poza zakresem {p.minimum}–{p.maximum}")
        return value
    if p.type == "bool":
        if not isinstance(value, bool):
            raise CallError(f"{where}: oczekiwane true albo false")
        return value
    if p.type == "str_list":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise CallError(f"{where}: oczekiwana lista tekstów")
        return tuple(value)
    if not isinstance(value, str):
        raise CallError(f"{where}: oczekiwany tekst")
    return value


def validate(call: Any, devices: dict[str, DeviceRef] | None = None) -> dict:
    """Sprawdza wywołanie od modelu i zwraca je z uzupełnionymi wartościami domyślnymi (U1).
    devices (opcjonalnie): id → DeviceRef; wtedy także: urządzenie istnieje, pompa dla T7, urządzenie mierzy wielkość (D1).
    Brak wymaganego urządzenia / okresu NIE jest błędem – to dopytanie (`missing`)."""
    if not isinstance(call, dict) or set(call) - {"tool", "args"} or "tool" not in call:
        raise CallError('wywołanie musi mieć postać {"tool": …, "args": {…}}')
    tool = TOOL_BY_NAME.get(call["tool"]) if isinstance(call["tool"], str) else None
    if tool is None:
        raise CallError(f"nieznane narzędzie {call['tool']!r}")
    args = call.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise CallError(f"{tool.name}: args musi być obiektem")
    unknown = sorted(set(args) - {p.name for p in tool.params})
    if unknown:
        raise CallError(f"{tool.name}: nieznane parametry {unknown}")
    out: dict[str, Any] = {}
    for p in tool.params:
        where = f"{tool.name}.{p.name}"
        out[p.name] = _check_value(p, args[p.name], where) if p.name in args else p.default
    _cross_check(tool, out)
    if devices is not None:
        _check_devices(tool, out, devices)
    return {"tool": tool.name, "args": out}


def _cross_check(tool: Tool, a: dict) -> None:
    if tool.name == "measurement_stats" and a["metric"] is not None:
        if a["agg"] not in METRICS[a["metric"]].aggs:
            raise CallError(f"measurement_stats: agg {a['agg']!r} niedostępne dla {a['metric']} "
                            f"(dozwolone: {list(METRICS[a['metric']].aggs)})")
    if tool.name == "measurement_stats" and a["period"] is not None and a["period"]["kind"] == "now":
        if a["group_by"] != "none" or a["compare"] != "none":
            raise CallError("measurement_stats: dla „teraz” bez group_by i compare")
    if tool.name == "csv_report":
        if a["report"] == "measurement_hourly" and a["metric"] is None:
            raise CallError("csv_report: raport measurement_hourly wymaga wielkości (metric)")
        if a["report"] != "measurement_hourly" and a["metric"] is not None:
            raise CallError("csv_report: metric tylko dla measurement_hourly")
    if tool.name == "events":
        # postać kanoniczna (review k4b pkt 2): „wszystkie urządzenia” = brak filtra; „teraz” = otwarte teraz; przy otwartych okres
        # nie gra roli (narzędzie go pomija) – jedno pytanie ma jedno wywołanie w chat_log i w harnessie
        if a["device"] == "all":
            a["device"] = None
        if a["period"] is not None and a["period"]["kind"] == "now":
            a["open_only"] = True
        if a["period"] is None:
            a["open_only"] = True                             # bez okresu = otwarte teraz (D3: okres albo open_only)
        if a["open_only"]:
            a["period"] = None
    if tool.name == "clarify" and not a["question"]:
        raise CallError("clarify: brak pytania")


def _check_devices(tool: Tool, a: dict, devices: dict[str, DeviceRef]) -> None:
    dev = a.get("device")
    if dev is None or dev == "all":
        return
    ref = devices.get(dev)
    if ref is None:
        raise CallError(f"{tool.name}: nieznane urządzenie {dev!r}")
    if tool.name == "pump_condition" and ref.kind != "pump":
        raise CallError(f"pump_condition: {dev} nie jest pompą")
    if tool.name == "state_periods" and ref.kind == "pump" and a.get("state") == "idle":
        raise CallError("state_periods: pompa ma tylko pracę i postój (L10)")
    metric = a.get("metric")
    if metric is not None and metric not in ref.metrics:
        raise CallError(f"{tool.name}: {dev} nie mierzy {metric}")


def missing(call: dict) -> list[str]:
    """Parametry potrzebne do odpowiedzi, których model nie podał (None) – kod dopytuje (D4). Wejście: wynik `validate`."""
    tool = TOOL_BY_NAME[call["tool"]]
    return [p.name for p in tool.params if p.needed and call["args"].get(p.name) in (None, "", ())]


def tool_names() -> list[str]:
    return [t.name for t in TOOLS]
