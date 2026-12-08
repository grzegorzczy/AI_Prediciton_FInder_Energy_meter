#!/usr/bin/env python3
"""Generuje grafana/dashboards/*.json (G7-b). Źródło prawdy: ten plik + docs/status-codes.md (kody i komunikaty).

Użycie:  python grafana/generate.py            zapisuje pliki
         python grafana/generate.py --check    kończy kodem 1, gdy pliki w repo różnią się od wyniku generatora

Dane urządzeń (liczba liczników, skale osi pompy) czyta z config/devices.yaml (zasada 3, E3-k8); po zmianie configu
przegeneruj dashboardy – test --check pilnuje zgodności JSON z configiem.

Zasady (docs/handoff/e2-k7-plan.md): źródło danych wyłącznie app_reader; długie zakresy z energy_1m / energy_1h;
progi jakości jako zmienne dashboardu; brak "przewidywania awarii" w nazwach (zasada 8); wykresy nie łączą punktów
przez luki dłuższe niż próg (spanNulls jako próg w ms); brak danych nie jest zerem.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
OUT = ROOT / "dashboards"
DS = {"type": "grafana-postgresql-datasource", "uid": "aip-timescaledb"}
FOLDER_TAG = "AI Predykcja"

# --- wspólne stałe (jedno miejsce) ------------------------------------------------------------------------------------
DEFAULTS = {"u_nom": "230", "u_band_pct": "10", "f_nom": "50", "f_band_hz": "0.2", "stale_s": "10"}
TZ = "Europe/Warsaw"
LOCAL_MIDNIGHT = f"(date_trunc('day', now() AT TIME ZONE '{TZ}') AT TIME ZONE '{TZ}')"
PLC = "(SELECT device_id FROM devices WHERE kind = 'plc' ORDER BY device_id LIMIT 1)"
DEV = "device_id = '$device'"
POLL = "(SELECT (meta ->> 'poll_interval_s')::float8 FROM devices WHERE device_id = '$device')"
STALE = "make_interval(secs => $stale_s)"
# E5-k7a S3: panel z warunkiem zakresu przy dłuższym zakresie nie ma wierszy – zamiast „Brak danych” wyjaśnienie (zrzut 21)
SPAN_GUARD_24H = "($__timeTo()::timestamptz - $__timeFrom()::timestamptz) <= interval '24 hours'"
ONLY_24H = "Panel tylko dla zakresów do 24 h – wybierz krótszy zakres"
SPAN_GUARD_7D = "($__timeTo()::timestamptz - $__timeFrom()::timestamptz) <= interval '7 days'"
NO_DATA_CODE = 100          # sztuczny stan "brak danych" (luka w danych lub dane starsze niż $stale_s)
NO_METER_CODE = 101         # PLC działa, ale licznik nie ma świeżego statusu

# Etykieta urządzenia z dopiskiem SYMULACJA wyliczanym z devices.source (S10): żadnych nazw urządzeń w generatorze (zasada 3).
SIM_MARK = "SYMULACJA"
SIM_LABEL = f"name || CASE WHEN source = 'sim' THEN ' ({SIM_MARK})' ELSE '' END"
SIM_BANNER = (f"**„{SIM_MARK}” = dane z symulatora**, nie pomiar z maszyny (`source = sim`). "
              "Urządzenia bez dopisku to pomiary prawdziwe.")          # 1 linia bez przewijania (K6R-V4)

# --- dane urządzeń z config/devices.yaml (zasada 3; E3-k8 W1, W2) ---------------------------------------------------------

CONFIG = REPO / "config" / "devices.yaml"
# Klucz modelu pompy w configu -> skala osi panelu (softMax). Parametry modelu to parametry SYMULACJI (komentarz w configu);
# pompa bez modelu (prawdziwa, etap 4+) nie daje skali – oś wtedy z danych.
PUMP_SCALE_KEYS = {"speed": "speed_rpm", "current": "current_a", "flow": "flow_m3_h", "vibration": "vibration_end_mm_s"}


def load_devices(path: Path = CONFIG) -> list[dict]:
    """Wszystkie urządzenia z configu: sekcja `devices` (prawdziwe) i `simulator.devices`."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return list(raw.get("devices") or []) + list((raw.get("simulator") or {}).get("devices") or [])


def nice_ceil(value: float) -> float | int:
    """Najbliższa „ładna” wartość powyżej (> 0): krok = połowa rzędu wielkości (2950 -> 3000, 21 -> 25, 40 -> 45, 7 -> 7,5)."""
    step = 10 ** math.floor(math.log10(value)) / 2
    result = round((math.floor(value / step) + 1) * step, 6)
    return int(result) if result == int(result) else result


def meter_count(devices: list[dict]) -> int:
    return sum(1 for dev in devices if dev.get("kind") == "energy_meter")


def pump_scales(devices: list[dict]) -> dict[str, float]:
    """Skala osi pompy przy postoju (W2): największa „ładna” wartość powyżej parametru modelu wśród pomp z modelem."""
    scales: dict[str, float] = {}
    for dev in devices:
        model = dev.get("model") or {}
        if dev.get("kind") != "pump":
            continue
        for name, key in PUMP_SCALE_KEYS.items():
            if float(model.get(key) or 0) > 0:          # brak albo ≤ 0: bez skali, oś z danych
                scales[name] = max(scales.get(name, 0), nice_ceil(float(model[key])))
    return scales


def table_height(rows: int) -> int:
    """Wysokość tabeli w jednostkach siatki (30 px + 8 px odstępu): nagłówek i `rows` wierszy po 36 px plus tytuł 56 px."""
    needed_px = (rows + 1) * 36 + 56
    return max(3, math.ceil((needed_px + 8) / 38))


DEVICES = load_devices()

ANNOTATION_SQL = (
    'SELECT start_time AS time, end_time AS "timeEnd", kind AS tags, description AS text FROM data_windows '
    "WHERE start_time <= $__timeTo() AND end_time >= $__timeFrom() ORDER BY start_time"
)


# --- kody statusów z docs/status-codes.md ---------------------------------------------------------------------------------

def _table_rows(text: str, marker: str) -> list[list[str]]:
    start = text.index(marker)
    end = text.find("\n## ", start + 1)
    block = text[start:end if end != -1 else None]
    rows = []
    for line in block.splitlines():
        if line.startswith("|") and not set(line.replace("|", "").strip()) <= set("- "):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if cells and cells[0].isdigit():
                rows.append(cells)
    return rows


def load_status_codes() -> dict:
    text = (REPO / "docs" / "status-codes.md").read_text(encoding="utf-8")
    link = {int(r[0]): r[3] for r in _table_rows(text, "## `link_status`")}
    meter = {int(r[0]): r[3] for r in _table_rows(text, "## `meter_status`")}
    errors = {int(r[0]): r[2].strip("`") for r in _table_rows(text, "## `meter_error_code`")}
    return {"link": link, "meter": meter, "errors": errors}


CODES = load_status_codes()
COLORS = {0: "green", 1: "red", 2: "orange", 3: "purple", 10: "purple"}


def mapping(codes: dict[int, str], extra: dict[int, tuple[str, str]] | None = None) -> list[dict]:
    options = {}
    for i, (code, text) in enumerate(sorted(codes.items())):
        options[str(code)] = {"text": text, "color": COLORS.get(code, "blue"), "index": i}
    for j, (code, (text, color)) in enumerate(sorted((extra or {}).items())):
        options[str(code)] = {"text": text, "color": color, "index": len(codes) + j}
    return [{"type": "value", "options": options}]


LINK_MAP = mapping(CODES["link"], {NO_DATA_CODE: ("Brak danych", "text")})
METER_MAP = mapping(CODES["meter"], {NO_DATA_CODE: ("Brak danych", "text")})
TILE_MAP = mapping({**CODES["meter"], NO_DATA_CODE: "Brak danych z PLC", NO_METER_CODE: "Brak danych z licznika"},
                   None)
TILE_MAP[0]["options"][str(NO_DATA_CODE)]["color"] = "red"
TILE_MAP[0]["options"][str(NO_METER_CODE)]["color"] = "orange"
ERROR_COLORS = {161: "orange", 162: "red", 163: "purple"}          # każdy kod inny kolor (K7c W-2)
ERROR_MAP = mapping({c: f"{c} {n}" for c, n in CODES["errors"].items()}, {0: ("Brak błędu", "green")})
for _code, _color in ERROR_COLORS.items():
    ERROR_MAP[0]["options"][str(_code)]["color"] = _color
# E5-k7b (K7aV-U1, K7b-U3): kody widziane w danych, ale bez potwierdzonej nazwy (zdanie pod tabelą w docs/status-codes.md).
# Numer bez nazwy, kolor błędu; nazwa dopiero po potwierdzeniu z dokumentacji CODESYS, razem z wpisem w collectorze.
UNNAMED_ERROR_CODES = (166,)
UNKNOWN_CODE_TEXT = "kod nieznany"
UNKNOWN_CODE_NOTE = (" Kod spoza tablicy w docs/status-codes.md jest czerwony z opisem „kod nieznany” (166 – widziany "
                     "od 25.11.2026, nazwa do potwierdzenia).")
assert not set(UNNAMED_ERROR_CODES) & set(CODES["errors"]), "kod z nazwą w docs/status-codes.md – usuń go z UNNAMED_ERROR_CODES"
for _code in UNNAMED_ERROR_CODES:
    ERROR_MAP[0]["options"][str(_code)] = {"text": f"{_code} {UNKNOWN_CODE_TEXT}", "color": "red",
                                           "index": len(ERROR_MAP[0]["options"])}

# --- urządzenia symulatora na dashboardach etapu 2 (E3-k8 W3) ----------------------------------------------------------------
# Symulator nie ma PLC ani rejestrów statusu i publikuje skrócony zestaw metryk (S3). Dla `source = 'sim'` kafelki „Przeglądu”
# i „Licznika na żywo” pokazują stan ze świeżości danych, „nie dotyczy” zamiast stanu PLC i „Nie symulowane” zamiast braku danych.
# Zapytania prawdziwych liczników zostają bez zmian (część „real” każdego zapytania = dawne zapytanie; test porównuje wyniki).
SIM_DEV = "EXISTS (SELECT 1 FROM devices s WHERE s.device_id = '$device' AND s.source = 'sim')"
SIM_FRESH_CODE, SIM_STALE_CODE, SIM_NA_CODE = 102, 103, 104      # poza kodami meter_status i link_status (docs/status-codes.md)
SIM_NA_COUNT = -1                  # „nie dotyczy” dla liczników zdarzeń (liczba >= 0, więc bez kolizji z wartością Findera)
NOT_SIMULATED = -999999            # wartownik „wielkość nie symulowana” (mapowany na tekst; poza zakresem każdej wielkości)
NOT_SIMULATED_TEXT = "Nie symulowane"
SIM_NA_TEXT = f"nie dotyczy ({SIM_MARK})"
NOT_SIMULATED_MAP = [{"type": "value", "options": {str(NOT_SIMULATED): {"text": NOT_SIMULATED_TEXT, "color": "text", "index": 0}}}]
for _code, _text, _color in ((SIM_FRESH_CODE, f"Aktualne ({SIM_MARK})", "green"), (SIM_STALE_CODE, f"Brak danych ({SIM_MARK})", "red")):
    TILE_MAP[0]["options"][str(_code)] = {"text": _text, "color": _color, "index": len(TILE_MAP[0]["options"])}
PLC_TILE_MAP = json.loads(json.dumps(LINK_MAP))          # kopia: „Stan i diagnostyka” zostaje z LINK_MAP bez zmian
PLC_TILE_MAP[0]["options"][str(SIM_NA_CODE)] = {"text": SIM_NA_TEXT, "color": "text", "index": len(PLC_TILE_MAP[0]["options"])}
SIM_AWARE: dict[tuple[str, str], str] = {}               # (uid, tytuł) -> dawne zapytanie (część „real”), do testu Findera


def with_simulator_branch(uid: str, title: str, real_sql: str, branch_sql: str) -> str:
    """Zapytanie = dawne zapytanie (dla urządzenia sim odcięte) UNION ALL wiersz dla urządzenia sim."""
    SIM_AWARE[(uid, title)] = real_sql
    return f"SELECT * FROM ({real_sql}) r WHERE NOT {SIM_DEV} UNION ALL {branch_sql}"


def not_simulated(metric_sql: str) -> str:
    """Urządzenie sim nadaje (jakakolwiek próbka w ostatniej dobie), a tej metryki w dobie nie ma: wielkości nie ma w modelu (S3).
    Zatrzymany symulator daje zwykły brak danych, nie „Nie symulowane”."""
    return (f"{SIM_DEV} AND NOT EXISTS (SELECT 1 FROM measurements n WHERE n.device_id = '$device' AND n.metric = {metric_sql} "
            "AND n.time > now() - interval '1 day') AND EXISTS (SELECT 1 FROM measurements a WHERE a.device_id = '$device' "
            "AND a.time > now() - interval '1 day')")


# --- budowanie paneli -------------------------------------------------------------------------------------------------------

class Dash:
    def __init__(self, uid: str, title: str, description: str, refresh: str = "", time_from: str = "now-24h"):
        self.uid, self.title, self.description = uid, title, description
        self.refresh, self.time_from = refresh, time_from
        self.panels: list[dict] = []
        self.variables: list[dict] = []
        self.links: list[dict] = []
        self._id = 0
        self._row_y = 0
        self._row_x = 0
        self._row_h = 0
        self._target = self.panels         # lista, do której trafiają panele (pulpit albo zwinięty wiersz)

    def add(self, panel: dict, w: int, h: int, new_row: bool = False) -> dict:
        if new_row or self._row_x + w > 24:
            self._row_y += self._row_h
            self._row_x, self._row_h = 0, 0
        self._id += 1
        panel["id"] = self._id
        panel["gridPos"] = {"x": self._row_x, "y": self._row_y, "w": w, "h": h}
        self._row_x += w
        self._row_h = max(self._row_h, h)
        self._target.append(panel)
        return panel

    def collapsed_row(self, title: str, description: str) -> dict:
        """Wiersz domyślnie zwinięty (K6-U4): kolejne panele trafiają do row["panels"] (Grafana pokazuje je po rozwinięciu)."""
        self._target = self.panels
        row = {"type": "row", "title": title, "description": description, "collapsed": True, "panels": []}
        self.add(row, 24, 1, new_row=True)
        self._target = row["panels"]
        self._row_x = 24                   # następny panel zaczyna nowy rząd pod wierszem
        return row

    def json(self) -> dict:
        return {
            "uid": self.uid, "title": self.title, "description": self.description, "tags": [FOLDER_TAG],
            "timezone": TZ, "schemaVersion": 39, "version": 1, "editable": True, "graphTooltip": 1,
            "refresh": self.refresh, "time": {"from": self.time_from, "to": "now"},
            "timepicker": {"refresh_intervals": ["5s", "10s", "30s", "1m", "5m"]},
            "templating": {"list": self.variables}, "links": self.links,
            "annotations": {"list": [{
                "name": "Okna testów i przerw", "enable": True, "iconColor": "rgba(255, 152, 48, 0.6)",
                "datasource": DS, "target": {"refId": "Anno", "datasource": DS, "editorMode": "code",
                                              "format": "table", "rawQuery": True, "rawSql": ANNOTATION_SQL}}]},
            "panels": self.panels,
        }


def target(sql: str, fmt: str = "time_series", ref: str = "A", hide: bool = False) -> dict:
    return {"refId": ref, "datasource": DS, "editorMode": "code", "format": fmt, "rawQuery": True,
            "rawSql": " ".join(sql.split()), "hide": hide}


def _panel(kind: str, title: str, description: str, targets: list[dict], unit: str = "", options: dict | None = None,
           custom: dict | None = None, mappings: list | None = None, thresholds: list | None = None,
           overrides: list | None = None, decimals: int | None = None, min_: float | None = None,
           max_: float | None = None, transformations: list | None = None, time_from: str | None = None,
           no_value: str | None = None, soft_max: float | None = None) -> dict:
    defaults: dict = {"unit": unit, "color": {"mode": "palette-classic"}}
    if mappings:
        defaults["mappings"] = mappings
    if thresholds:
        defaults["thresholds"] = {"mode": "absolute", "steps": thresholds}
    if decimals is not None:
        defaults["decimals"] = decimals
    if min_ is not None:
        defaults["min"] = min_
    if max_ is not None:
        defaults["max"] = max_
    if custom:
        defaults["custom"] = custom
    if soft_max is not None:             # skala robocza przy samych zerach (postój); wyższe dane nadal rozszerzają oś (W2)
        defaults.setdefault("custom", {})["axisSoftMax"] = soft_max
    panel = {"type": kind, "title": title, "description": description, "datasource": DS, "targets": targets,
             "fieldConfig": {"defaults": defaults, "overrides": overrides or []}, "options": options or {}}
    if transformations:
        panel["transformations"] = transformations
    if time_from:                       # własny zakres czasu panelu, niezależny od pulpitu (K7-V1, V2)
        panel["timeFrom"] = time_from
        panel["hideTimeOverride"] = False
    if no_value is not None:
        panel["fieldConfig"]["defaults"]["noValue"] = no_value
    return panel


def timeseries(title, description, targets, unit="", span_ms=5000, bars=False, **kw):
    # Linie bez wypełnienia (K7-V11, V12: wypełnienia i tła nic nie znaczyły); słupki wyrównane do POCZĄTKU wiaderka (K7-V5)
    custom = {"lineWidth": 1, "fillOpacity": 60 if bars else 0, "showPoints": "never", "spanNulls": span_ms,
              "drawStyle": "bars" if bars else "line", "barAlignment": 1 if bars else 0}
    options = {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
               "tooltip": {"mode": "multi", "sort": "none"}}
    return _panel("timeseries", title, description, targets, unit, options=options, custom=custom, **kw)


# E5-k7a (D1 z k6c): progi kolorów Grafany nie przyjmują zmiennych, więc opis podaje je wprost (zmienna „Dane uznane za stare po”
# działa tylko w tekście opisu i w innych panelach).
AGE_COLOURS_NOTE = " Kolory: pomarańczowy od 10 s, czerwony od 60 s; brak odczytu od ponad 1 h – czerwony napis."

# E5-k6c (review k6c, W1): brak odczytu w oknie zapytania (1 h) = NULL; bez mapowania Grafana barwi NULL kolorem pierwszego
# progu (zielonym), czyli wiele godzin bez danych wyglądało spokojnie. Mapowanie ma pierwszeństwo przed progami.
NO_READING_MAP = [{"type": "special", "options": {"match": "null", "result": {"text": "brak odczytu od ponad 1 h", "color": "red",
                                                                              "index": 0}}}]


def stat(title, description, targets, unit="", calc="lastNotNull", color_mode="value", **kw):
    options = {"reduceOptions": {"calcs": [calc], "fields": "", "values": False}, "colorMode": color_mode,
               "graphMode": "none", "textMode": "auto", "justifyMode": "center"}
    panel = _panel("stat", title, description, targets, unit, options=options, **kw)
    # E5-k6c (jak k6b V2): przy kilku progach kolor z progów – domyślny palette-classic daje zawsze pierwszy kolor palety (zielony),
    # np. „Wiek ostatniego odczytu” pokazywał stare dane jak świeże. Jeden próg = kolor z mapowań, bez zmian.
    if len(kw.get("thresholds") or []) > 1:
        panel["fieldConfig"]["defaults"]["color"] = {"mode": "thresholds"}
    return panel


def table(title, description, targets, **kw):
    return _panel("table", title, description, targets, options={"showHeader": True, "cellHeight": "sm"}, **kw)


# E5-k7b (K7aV-U1, K7b-U2): wartość spoza mapowania dostawała kolor z palette-classic, czyli zielony – kod błędu 166 wyglądał
# jak „Brak błędu” (ta sama klasa usterki co k6b V2 i k6c). Reguła dla każdego panelu stanu: za mapowaniem wartości mapowanie
# zakresu na czerwony tekst „wartość nieznana” (Grafana bierze pierwsze pasujące mapowanie, więc znane wartości zostają) oraz
# stały kolor czerwony pola jako druga zapora. Zakres obejmuje każdą liczbę spotykaną w praktyce (kody PLC to UINT 0–65535).
UNKNOWN_VALUE_TEXT = "wartość nieznana"
UNKNOWN_RANGE = (-2147483648, 2147483647)


def unknown_value_mapping(text: str, index: int) -> dict:
    return {"type": "range", "options": {"from": UNKNOWN_RANGE[0], "to": UNKNOWN_RANGE[1],
                                         "result": {"text": text, "color": "red", "index": index}}}


def unknown_in_red(panel: dict, text: str = UNKNOWN_VALUE_TEXT) -> dict:
    """Panel stanu (oś stanów albo kafelek stanu): zakres „wartość nieznana” za mapowaniami i stały czerwony kolor pola."""
    defaults = panel["fieldConfig"]["defaults"]
    mappings = defaults["mappings"]
    known = sum(len(m.get("options", {})) if m["type"] == "value" else 1 for m in mappings)
    defaults["mappings"] = [*mappings, unknown_value_mapping(text, known)]     # nowa lista – wspólne *_MAP bez zmian
    defaults["color"] = {"mode": "fixed", "fixedColor": "red"}
    return panel


def state_timeline(title, description, targets, mappings, unknown_text=UNKNOWN_VALUE_TEXT, **kw):
    options = {"mergeValues": True, "showValue": "auto", "alignValue": "left", "rowHeight": 0.8,
               "legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"},
               "tooltip": {"mode": "single"}}
    return unknown_in_red(_panel("state-timeline", title, description, targets, mappings=mappings, options=options,
                                 custom={"fillOpacity": 85, "lineWidth": 0}, **kw), unknown_text)


def barchart(title, description, targets, unit="", **kw):
    options = {"orientation": "vertical", "xTickLabelRotation": -45, "showValue": "never", "stacking": "none",
               "legend": {"showLegend": False}, "tooltip": {"mode": "single"}}
    return _panel("barchart", title, description, targets, unit, options=options, custom={"fillOpacity": 80}, **kw)


def variables(*names: str, real_only: bool = False) -> list[dict]:
    labels = {
        "u_nom": "Napięcie znamionowe [V]", "u_band_pct": "Pasmo napięcia [± %] (orientacyjne)",
        "f_nom": "Częstotliwość znamionowa [Hz]", "f_band_hz": "Pasmo częstotliwości [± Hz]",
        "stale_s": "Dane uznane za stare po [s]",
    }
    out = [device_variable("device", "Licznik", "energy_meter", real_only)]
    for name in names:
        out.append(textbox(name, labels[name]))
    return out


def device_variable(name: str, label: str, kind: str, real_only: bool = False) -> dict:
    """Lista urządzeń danego rodzaju; etykieta z dopiskiem SYMULACJA z devices.source (S10, K6-U2: wartość = device_id bez zmian).
    `real_only` (W3): tylko pomiary prawdziwe – dashboardy z wielkościami, których symulator nie ma."""
    only = " AND source = 'real'" if real_only else ""
    sql = f"SELECT device_id AS __value, {SIM_LABEL} AS __text FROM devices WHERE kind = '{kind}' AND enabled{only} ORDER BY 1"
    variable = {"type": "query", "name": name, "label": label, "datasource": DS, "refresh": 1, "sort": 1,
                "multi": False, "includeAll": False, "hide": 0, "query": sql, "definition": sql, "current": {}}
    if real_only:                       # W3: licznik sim przeniesiony linkiem lub z URL nie zostaje wybrany (pierwszy z listy)
        variable["allowCustomValue"] = False
    return variable


def textbox(name: str, label: str) -> dict:
    return {"type": "textbox", "name": name, "label": label, "query": DEFAULTS[name],
            "current": {"text": DEFAULTS[name], "value": DEFAULTS[name]}, "hide": 0,
            "options": [{"selected": True, "text": DEFAULTS[name], "value": DEFAULTS[name]}]}


def nav_links() -> list[dict]:
    items = [("Przegląd", "aip-przeglad"), ("Licznik na żywo", "aip-na-zywo"), ("Jakość energii", "aip-jakosc"),
             ("Energia i profil", "aip-energia"), ("Stan i diagnostyka", "aip-diagnostyka"), ("Flota", "aip-flota"),
             ("Pompa", "aip-pompa"), ("Koszty i stany", "aip-koszty"), ("Alarmy", "aip-alarmy")]
    return [{"type": "link", "title": title, "url": f"/d/{uid}", "icon": "dashboard", "includeVars": True,
             "keepTime": True, "targetBlank": False, "asDropdown": False} for title, uid in items]


def new_dash(uid, title, description, *var_names, refresh="", time_from="now-24h", real_only=False) -> Dash:
    d = Dash(uid, title, description, refresh, time_from)
    d.variables = variables(*var_names, real_only=real_only)
    d.links = nav_links()
    return d


# --- 1. Przegląd -------------------------------------------------------------------------------------------------------------

COVERAGE_AXIS = {"id": "custom.axisPlacement", "value": "right"}


def coverage_override(name: str, dashed: bool = False, style: str = "line") -> dict:
    props = [{"id": "unit", "value": "percentunit"}, COVERAGE_AXIS, {"id": "custom.drawStyle", "value": style},
             {"id": "min", "value": 0}, {"id": "max", "value": 1}, {"id": "custom.fillOpacity", "value": 0}]
    if dashed:
        props.append({"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [6, 6]}})
        props.append({"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}})
    else:
        props.append({"id": "color", "value": {"mode": "fixed", "fixedColor": "yellow"}})
    return {"matcher": {"id": "byName", "options": name}, "properties": props}


def overview() -> Dash:
    d = new_dash("aip-przeglad", "Przegląd",
                 "Strona startowa: stan, bieżąca moc i zużycie dziś i wczoraj. Wartości „dziś” liczone od północy czasu lokalnego "
                 "(Europe/Warsaw), niezależnie od wybranego zakresu czasu.", "stale_s", refresh="30s", time_from="now-6h")
    link_age = (f"SELECT time, value FROM measurements WHERE device_id = {PLC} AND metric = 'link_status' "
                "AND time > now() - interval '1 hour' ORDER BY time DESC LIMIT 1")
    meter_age = (f"SELECT time, value FROM measurements WHERE {DEV} AND metric = 'meter_status' "
                 "AND time > now() - interval '1 hour' ORDER BY time DESC LIMIT 1")
    tile_sql = (f"WITH l AS ({link_age}), m AS ({meter_age}) SELECT now() AS time, CASE "
                f"WHEN l.time IS NULL OR now() - l.time > {STALE} OR l.value <> 0 THEN {NO_DATA_CODE} "
                f"WHEN m.time IS NULL OR now() - m.time > {STALE} THEN {NO_METER_CODE} ELSE m.value END AS \"Stan licznika\" "
                "FROM (SELECT 1) x LEFT JOIN l ON true LEFT JOIN m ON true")
    plc_sql = (f"WITH l AS ({link_age}) SELECT now() AS time, CASE WHEN l.time IS NULL OR now() - l.time > {STALE} "
               f"THEN {NO_DATA_CODE} ELSE l.value END AS \"Stan PLC\" FROM (SELECT 1) x LEFT JOIN l ON true")
    uid = "aip-przeglad"
    # W3: sim – stan ze świeżości dowolnej metryki urządzenia (brak PLC i meter_status), PLC „nie dotyczy”.
    tile_sql = with_simulator_branch(uid, "Stan licznika", tile_sql,
                         f"SELECT now() AS time, CASE WHEN max(time) > now() - {STALE} THEN {SIM_FRESH_CODE} ELSE {SIM_STALE_CODE} END "
                         f"FROM measurements WHERE {DEV} AND time > now() - interval '1 hour' HAVING {SIM_DEV}")
    plc_sql = with_simulator_branch(uid, "Stan PLC", plc_sql, f"SELECT now() AS time, {SIM_NA_CODE} WHERE {SIM_DEV}")
    # E5-k7b (review k7b, W1): kafelki stanu pokazują surowy kod (gałąź ELSE) – ta sama reguła co osie stanów
    d.add(unknown_in_red(stat("Stan licznika",
               "Stan licznika uwzględniający łącze z PLC (K3-U3): „Brak danych z PLC”, gdy link_status ≠ 0 albo ostatni wpis link_status "
               "jest starszy niż próg ze zmiennej „Dane uznane za stare po”; „Brak danych z licznika”, gdy ostatni meter_status jest "
               "starszy niż ten próg; w pozostałych przypadkach nazwa stanu z docs/status-codes.md. Licznik symulatora (bez PLC i statusu): "
               f"„Aktualne ({SIM_MARK})”, gdy ostatnia próbka jest młodsza niż próg, inaczej „Brak danych ({SIM_MARK})”.",
               [target(tile_sql, "table")], mappings=TILE_MAP, color_mode="background",
               thresholds=[{"color": "green", "value": None}])), 6, 4)
    d.add(unknown_in_red(stat("Stan PLC", "Stan łącza z PLC (link_status). „Brak danych”: ostatni wpis starszy niż próg ze zmiennej „Dane uznane za stare po”. "
               f"Licznik symulatora nie ma PLC: „{SIM_NA_TEXT}”.",
               [target(plc_sql, "table")], mappings=PLC_TILE_MAP, color_mode="background",
               thresholds=[{"color": "green", "value": None}])), 6, 4)
    d.add(stat("Moc czynna teraz",
               "Ostatnia zmierzona moc czynna P [W] z ostatnich 10 minut (średnia moc pobierana z sieci).",
               [target(f"SELECT time, value AS \"Moc czynna\" FROM measurements WHERE {DEV} AND metric = 'active_power' "
                       "AND time > now() - interval '10 minutes' ORDER BY time", "time_series")], unit="watt", decimals=1), 6, 4)
    d.add(stat("Wiek ostatniego odczytu",
               "Ile sekund minęło od ostatniego pomiaru tego licznika w bazie. Powyżej progu „Dane uznane za stare po” oznacza brak świeżych danych." + AGE_COLOURS_NOTE,
               [target(f"SELECT now() AS time, extract(epoch FROM now() - max(time)) AS \"Wiek odczytu\" FROM measurements "
                       f"WHERE {DEV} AND time > now() - interval '1 hour'", "table")], unit="s", decimals=0,
               mappings=NO_READING_MAP,
               thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 10}, {"color": "red", "value": 60}]), 6, 4)

    day = "(now() AT TIME ZONE 'Europe/Warsaw')::date"
    d.add(stat("Zużycie dziś",
               "Energia czynna z pomiarów od północy (czas lokalny): całka mocy, czyli suma mocy z obecnych próbek × okres próbkowania. Przy pokryciu poniżej 100% to dolna granica "
               "(luki nie są interpolowane). Pokrycie i szacunek pełnej doby w tabeli obok.",
               [target(f"SELECT now() AS time, integral_wh AS \"Energia\" FROM energy_daily_check WHERE {DEV} AND day = {day}", "table")],
               unit="watth", decimals=1), 4, 5, new_row=True)
    d.add(stat("Zużycie wczoraj", "Energia czynna z pomiarów za poprzednią dobę (czas lokalny), jak obok. Dolna granica przy pokryciu poniżej 100%.",
               [target(f"SELECT now() AS time, integral_wh AS \"Energia\" FROM energy_daily_check WHERE {DEV} AND day = {day} - 1", "table")],
               unit="watth", decimals=1), 4, 5)
    d.add(table("Zużycie dziś i wczoraj",
                "Zawsze dwie ostatnie doby lokalne, niezależnie od zakresu czasu. Z pomiarów [Wh]: energia z całki mocy (dolna granica). Pokrycie doby: część CAŁEJ doby z pomiarem mocy (dla bieżącej doby "
                "także godziny, które jeszcze nie nastąpiły; kafelek „Pokrycie danych od północy” liczy tylko upłynioną część). Ekstrapolacja [Wh]: energia / pokrycie, tylko przy pokryciu ≥ 50%. Licznik [Wh]: przyrost licznika wzorcowego "
                "(kwantyzacja 100 Wh, więc informacyjnie). Zakończona: doba już się skończyła.",
                [target(f"SELECT to_char(day, 'YYYY-MM-DD') AS \"Doba\", integral_wh AS \"Z pomiarów\", coverage AS \"Pokrycie doby\", "
                        f"integral_extrapolated_wh AS \"Ekstrapolacja\", counter_delta_wh AS \"Licznik\", "
                        f"day_complete AS \"Zakończona\" FROM energy_daily_check WHERE {DEV} AND day >= {day} - 1 ORDER BY day DESC",
                        "table")],
                decimals=0,
                custom={"minWidth": 50, "align": "right"},
                overrides=[{"matcher": {"id": "byName", "options": "Pokrycie doby"}, "properties": [{"id": "unit", "value": "percentunit"}, {"id": "decimals", "value": 0}]}]),
          16, 5)
    d.add(table("Moc maksymalna dziś",
                "Minuta z największą mocą czynną od północy (czas lokalny) i jej wartość. Dokładność czasu: jedna minuta.",
                [target(f"SELECT bucket AS \"Minuta\", active_power_max AS \"Moc maks. [W]\" FROM energy_1m WHERE {DEV} "
                        f"AND bucket >= {LOCAL_MIDNIGHT} AND active_power_max IS NOT NULL ORDER BY active_power_max DESC LIMIT 1", "table")]),
          6, 4, new_row=True)
    d.add(stat("Średni cos φ dziś", "Współczynnik mocy PF liczony od północy jako suma / liczba próbek z agregatu minutowego.",
               [target(f"SELECT now() AS time, sum(power_factor_sum) / nullif(sum(power_factor_n), 0) AS \"cos φ\" FROM energy_1m "
                       f"WHERE {DEV} AND bucket >= {LOCAL_MIDNIGHT}", "table")], decimals=2), 6, 4)
    d.add(stat("Pokrycie danych od północy",
               "Jaka część czasu od północy (czas lokalny) ma pomiar mocy: liczba próbek × okres próbkowania / upłynięty czas. Luki (awarie, zaniki) obniżają wartość.",
               [target(f"SELECT now() AS time, least(1.0, sum(active_power_n) * {POLL} / extract(epoch FROM now() - {LOCAL_MIDNIGHT})) "
                       f"AS \"Pokrycie\" FROM energy_1m WHERE {DEV} AND bucket >= {LOCAL_MIDNIGHT}", "table")],
               unit="percentunit", decimals=1,
               thresholds=[{"color": "red", "value": None}, {"color": "orange", "value": 0.8}, {"color": "green", "value": 0.95}]), 6, 4)
    episodes_sql = with_simulator_branch(uid, "Epizody błędu licznika dziś",
                             f"SELECT now() AS time, count(*) AS \"Epizody\" FROM (SELECT value, lag(value) OVER (ORDER BY time) AS prev "
                             f"FROM measurements WHERE {DEV} AND metric = 'meter_status' AND time >= {LOCAL_MIDNIGHT}) s "
                             "WHERE value <> 0 AND prev = 0",
                             f"SELECT now() AS time, {SIM_NA_COUNT} WHERE {SIM_DEV}")
    d.add(stat("Epizody błędu licznika dziś",
               "Liczba przejść meter_status z 0 na wartość ≠ 0 w bazie od północy (czas lokalny), także sprzed zaniku zasilania lub restartu PLC. "
               "Licznik meter_error_count z PLC zeruje się przy restarcie PLC, więc nie musi się z tą liczbą zgadzać (w „Stanie i diagnostyce” widać jego przebieg). "
               f"Brak pokrycia z powodu awarii PLC nie jest błędem licznika. Licznik symulatora nie ma statusu: „{SIM_NA_TEXT}”.",
               [target(episodes_sql, "table")], decimals=0,
               mappings=[{"type": "value", "options": {str(SIM_NA_COUNT): {"text": SIM_NA_TEXT, "color": "text", "index": 0}}}],
               thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}]), 6, 4)
    d.add(timeseries("Moc czynna", "Moc czynna P [W] w wybranym zakresie czasu (średnia w kroku wykresu), z agregatu minutowego.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(active_power_sum) / nullif(sum(active_power_n), 0) AS \"Moc czynna\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1")],
                     unit="watt", span_ms=150000), 24, 8, new_row=True)
    return d


# --- 2. Licznik na żywo ------------------------------------------------------------------------------------------------------

VAR_UNIT = "suffix: var"           # Grafana nie ma jednostki wyświetlającej "var": własny sufiks (K7-V7)
# metryka, skrót (tytuł kafelka), nazwa wykresu, jednostka, opis, szerokość kafelka
LIVE = [
    ("voltage", "Napięcie U", "Napięcie U", "volt", "Napięcie fazowe [V].", 5),
    ("current", "Prąd I", "Prąd I", "amp", "Prąd [A].", 5),
    ("active_power", "Moc czynna P", "Moc czynna P", "watt", "Moc czynna P [W]: faktycznie pobierana energia.", 5),
    ("reactive_power", "Moc bierna Q", "Moc bierna Q", VAR_UNIT, "Moc bierna Q [var].", 5),
    ("power_factor", "Współczynnik mocy PF", "Współczynnik mocy PF", "", "PF = P / S (cos φ przy przebiegach sinusoidalnych), bez jednostki.", 4),
]
# K6-U4: wielkości spoza modelu symulatora (S, f i mapa v2) – w wierszu „Jakość zasilania i diagnostyka licznika”, domyślnie zwiniętym;
# Finder widzi je po rozwinięciu (nic nie usunięte).
LIVE_EXTRA = [
    ("apparent_power", "Moc pozorna S", "Moc pozorna S", "voltamp", "Moc pozorna S [VA] = U × I.", 4),
    ("frequency", "Częstotliwość f", "Częstotliwość f", "hertz", "Częstotliwość sieci [Hz].", 4),
]


NO_V2 = "Brak danych (mapa v1)"          # metryki mapy v2: przed v2 brak wartości = brak danych, nigdy zero
# Pusty wykres „Licznika na żywo” (W3): tekst nie może zależeć od urządzenia, więc obejmuje oba powody – Finder przed mapą v2
# i licznik symulatora bez tej wielkości (S3). Kafelki i tabela rozróżniają je wartownikiem NOT_SIMULATED.
CHART_NO_DATA = "Brak danych (mapa v1) albo wielkość nie symulowana"
# metryka, tytuł kafelka (pełna nazwa, K8-V2), nazwa wykresu, jednostka, opis, szerokość kafelka
LIVE_V2 = [
    ("thd_voltage", "THD napięcia", "THD napięcia (THD U)", "percent",
     "Zawartość harmonicznych napięcia U1 [%] (mapa v2).", 6),
    ("thd_current", "THD prądu", "THD prądu (THD I)", "percent",
     "Zawartość harmonicznych prądu I1 [%] (mapa v2). Zasilacze impulsowe dają wartości rzędu 100–150%. Przy małym prądzie względem zakresu licznika "
     "(80 mA wobec 40 A) wartość może być niepewna.", 6),
    ("phase_angle", "Kąt U–I", "Kąt U–I", "degree",
     "Kąt między napięciem a prądem [°] (mapa v2). U nas kąt jest ujemny przy mocy biernej Q < 0 (zmierzone 25.11.2026: −50,6° przy Q ≈ −9 var); "
     "konwencja znaku Findera nie jest potwierdzona w dokumentacji.", 6),
    ("meter_temperature", "Temperatura licznika", "Temperatura licznika", "celsius",
     "Temperatura wewnętrzna licznika [°C] (mapa v2), odświeżana w PLC co 10 s.", 6),
]


def live() -> Dash:
    d = new_dash("aip-na-zywo", "Licznik na żywo",
                 "Pomiary z licznika w czasie rzeczywistym (odświeżanie 5 s, domyślnie ostatnie 15 min). Dla zakresów dłuższych niż kilka godzin "
                 "użyj dashboardów „Jakość energii” i „Energia i profil” (dane zagregowane).", refresh="5s", time_from="now-15m")
    uid = "aip-na-zywo"

    def tile_sql(metric: str, short: str, title: str) -> str:
        # W3: dla sim bez tej wielkości w modelu jeden wiersz-wartownik („Nie symulowane”); Finder – dawne zapytanie bez zmian.
        real = (f"SELECT $__timeGroupAlias(time, $__interval), avg(value) AS \"{title}\" FROM measurements WHERE $__timeFilter(time) "
                f"AND {DEV} AND metric = '{metric}' GROUP BY 1")
        SIM_AWARE[(uid, short)] = real + " ORDER BY 1"
        return (f"{real} UNION ALL SELECT now(), {NOT_SIMULATED}::float8 "
                f"WHERE {not_simulated(chr(39) + metric + chr(39))} ORDER BY 1")

    v2_metrics = {item[0] for item in LIVE_V2}

    def tiles(items) -> None:
        for i, (metric, short, title, unit, desc, width) in enumerate(items):
            extra = {"no_value": NO_V2} if metric in v2_metrics else {}
            d.add(stat(short, f"{title}: ostatnia wartość w oknie. {desc} Licznik symulatora bez tej wielkości: „{NOT_SIMULATED_TEXT}”.",
                       [target(tile_sql(metric, short, title))], unit=unit, decimals=2,
                       color_mode="none", mappings=NOT_SIMULATED_MAP, **extra), width, 3, new_row=(i == 0))

    def charts(items) -> None:
        for i, (metric, short, title, unit, desc, width) in enumerate(items):
            extra = {"min_": 0, "max_": 1} if metric == "power_factor" else {}
            last = i == len(items) - 1 and len(items) % 2 == 1
            d.add(timeseries(title, desc + " Średnia w kroku wykresu; luki dłuższe niż 5 s przerywają linię (brak danych, nie zero).",
                             [target(f"SELECT $__timeGroupAlias(time, $__interval), avg(value) AS \"{title}\" FROM measurements WHERE $__timeFilter(time) "
                                     f"AND {DEV} AND metric = '{metric}' GROUP BY 1 ORDER BY 1")], unit=unit, decimals=2,
                             no_value=CHART_NO_DATA, **extra),
                  24 if last else 12, 7, new_row=(i == 0))

    tiles(LIVE)
    label = ("CASE metric WHEN 'voltage' THEN 'Napięcie U [V]' WHEN 'current' THEN 'Prąd I [A]' "
             "WHEN 'active_power' THEN 'Moc czynna P [W]' WHEN 'reactive_power' THEN 'Moc bierna Q [var]' "
             "WHEN 'apparent_power' THEN 'Moc pozorna S [VA]' WHEN 'power_factor' THEN 'PF' WHEN 'frequency' THEN 'Częstotliwość f [Hz]' "
             "WHEN 'thd_voltage' THEN 'THD U [%]' WHEN 'thd_current' THEN 'THD I [%]' WHEN 'phase_angle' THEN 'Kąt U–I [°]' "
             "ELSE 'Temperatura [°C]' END")
    metrics = ("'voltage','current','active_power','reactive_power','apparent_power','power_factor','frequency',"
               "'thd_voltage','thd_current','phase_angle','meter_temperature'")
    values_real = (f"SELECT {label} AS \"Wielkość\", "
                   "last(value, time) AS \"Ostatnia\", min(value) AS \"Min\", max(value) AS \"Maks\", "
                   "avg(value) AS \"Średnia\" FROM measurements WHERE $__timeFilter(time) AND "
                   f"{DEV} AND metric IN ({metrics}) GROUP BY metric")
    SIM_AWARE[(uid, "Wartości w oknie")] = values_real + " ORDER BY 1"
    ns = f"{NOT_SIMULATED}::float8"
    values_sql = (f"{values_real} UNION ALL SELECT {label}, {ns}, {ns}, {ns}, {ns} FROM unnest(ARRAY[{metrics}]) AS v(metric) "
                  f"WHERE {not_simulated('v.metric')} ORDER BY 1")
    d.add(table("Wartości w oknie",
                "Ostatnia, minimalna, maksymalna i średnia wartość każdej wielkości w wybranym oknie czasu. "
                f"Licznik symulatora: wielkości spoza modelu jako „{NOT_SIMULATED_TEXT}”.",
                [target(values_sql, "table")], decimals=2, no_value=NO_V2, mappings=NOT_SIMULATED_MAP),
          24, 14, new_row=True)   # K8-V3: 11 wierszy bez przewijania
    charts(LIVE)
    # K6-U4: wielkości, których symulator nie ma – w wierszu domyślnie zwiniętym (Finder: rozwiń wiersz)
    d.collapsed_row("Jakość zasilania i diagnostyka licznika",
                    "Moc pozorna, częstotliwość, THD, kąt U–I i temperatura licznika – wielkości mierzone tylko przez licznik prawdziwy "
                    "(Finder, mapa v2); symulator ich nie ma. Domyślnie zwinięty, kliknij tytuł, żeby rozwinąć.")
    tiles(LIVE_EXTRA + [(m, sh, ti, u, de, 4) for m, sh, ti, u, de, _ in LIVE_V2])          # 6 kafelków × 4 = pełny rząd
    charts(LIVE_EXTRA + [item for item in LIVE_V2 if item[0] != "meter_temperature"])    # temperatura: wykres w „Stan i diagnostyka”
    return d


# --- 3. Jakość energii -------------------------------------------------------------------------------------------------------

def quality() -> Dash:
    d = new_dash("aip-jakosc", "Jakość energii",
                 "Napięcie, częstotliwość i współczynnik mocy z agregatu minutowego. Pasma (±% napięcia, ±Hz częstotliwości) są wartościami orientacyjnymi "
                 "ze zmiennych dashboardu, nie oceną zgodności z normą. Tylko liczniki prawdziwe (symulator nie ma częstotliwości, THD i kąta).",
                 "u_nom", "u_band_pct", "f_nom", "f_band_hz", time_from="now-24h", real_only=True)
    band = "$u_nom * (1 - $u_band_pct / 100.0)"
    band_hi = "$u_nom * (1 + $u_band_pct / 100.0)"
    dashed_red = [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [10, 10]}},
                  {"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}, {"id": "custom.lineWidth", "value": 2}]
    # Linia dokładnie na brzegu obszaru wykresu bywa przycinana (górna wyglądała na szarą, K7c W-9): niewidoczne serie dają zapas osi.
    hidden_range = [{"matcher": {"id": "byRegexp", "options": "Zakres osi.*"},
                     "properties": [{"id": "custom.lineWidth", "value": 0}, {"id": "custom.fillOpacity", "value": 0},
                                    {"id": "custom.hideFrom", "value": {"legend": True, "tooltip": True, "viz": False}}]}]
    d.add(timeseries("Napięcie (min, średnia, maks.)",
                     "Napięcie [V] w kroku wykresu: minimum, średnia i maksimum z agregatu minutowego. Czerwone przerywane linie to granice pasma orientacyjnego "
                     "(napięcie znamionowe ± pasmo %); linia napięcia poza nimi oznacza wyjście z pasma.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), min(voltage_min) AS \"Minimum\", "
                             "sum(voltage_sum) / nullif(sum(voltage_n), 0) AS \"Średnia\", max(voltage_max) AS \"Maksimum\", "
                             f"{band} AS \"Dolna granica pasma\", {band_hi} AS \"Górna granica pasma\", "
                             f"{band} - 2 AS \"Zakres osi (dół)\", {band_hi} + 2 AS \"Zakres osi (góra)\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1")],
                     unit="volt", span_ms=150000, decimals=1,
                     overrides=[{"matcher": {"id": "byRegexp", "options": ".*granica pasma"}, "properties": dashed_red}, *hidden_range]), 14, 9)
    d.add(stat("Poza pasmem U [min]",
               "Liczba minut w wybranym zakresie, w których minimum lub maksimum napięcia wyszło poza pasmo (napięcie znamionowe ± pasmo %). "
               "Pasmo jest orientacyjne i nie oznacza oceny zgodności z normą.",
               [target(f"SELECT now() AS time, count(*) AS \"Minuty\" FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} "
                       f"AND (voltage_min < {band} OR voltage_max > {band_hi})", "table")], decimals=0,
               thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}]), 5, 9)
    d.add(stat("Z danymi U [min]",
               "Liczba minut w zakresie, w których jest pomiar napięcia (mianownik dla panelu „Poza pasmem U [min]”).",
               [target(f"SELECT now() AS time, count(*) FILTER (WHERE voltage_n > 0) AS \"Minuty\" FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV}",
                       "table")], decimals=0, color_mode="none"), 5, 9)
    d.add(barchart("Rozkład napięcia (histogram)",
                   "Liczba minut w koszykach po 0,5 V według średniego napięcia minuty, w wybranym zakresie czasu.",
                   [target(f"SELECT to_char(floor(voltage_sum / voltage_n * 2) / 2, 'FM999.0') AS \"Napięcie [V]\", count(*) AS \"Minuty\" "
                           f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} AND voltage_n > 0 GROUP BY floor(voltage_sum / voltage_n * 2) "
                           "ORDER BY floor(voltage_sum / voltage_n * 2)", "table")]), 12, 8, new_row=True)
    d.add(timeseries("Odchyłka częstotliwości od znamionowej",
                     "Średnia częstotliwość sieci minus częstotliwość znamionowa [Hz] w kroku wykresu, z granicami pasma (± zmienna, czerwone przerywane linie).",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(frequency_sum) / nullif(sum(frequency_n), 0) - $f_nom AS \"Odchyłka\", "
                             "$f_band_hz AS \"Górna granica\", -$f_band_hz AS \"Dolna granica\", "
                             "$f_band_hz * 1.1 AS \"Zakres osi (góra)\", -$f_band_hz * 1.1 AS \"Zakres osi (dół)\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1")],
                     unit="suffix: Hz", span_ms=150000, decimals=2,
                     overrides=[{"matcher": {"id": "byRegexp", "options": ".*granica"}, "properties": dashed_red}, *hidden_range]), 12, 8)
    d.add(timeseries("Współczynnik mocy PF",
                     "Współczynnik mocy PF z licznika (średnia w kroku wykresu, 0–1) oraz, od mapy v2, cos φ = cos(kąt U–I) (średnia cos z próbek, z agregatu). "
                     "PF to nie jest cos φ, gdy prąd jest odkształcony: PF = cos φ / √(1 + THD_I²). Przy THD prądu ok. 140% PF wynosi 0,37, a cos φ 0,64 "
                     "(zmierzone 25.11.2026: kąt −50,6°, THD I 140,2%). Seria cos φ nie ma wartości przed mapą v2.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(power_factor_sum) / nullif(sum(power_factor_n), 0) AS \"PF\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1"),
                      target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(phase_cos_sum) / nullif(sum(phase_angle_n), 0) AS \"cos φ\" "
                             f"FROM energy_ext_1m WHERE $__timeFilter(bucket) AND {DEV} AND phase_angle_n > 0 GROUP BY 1 ORDER BY 1", ref="B")],
                     span_ms=150000, decimals=2, min_=0, max_=1), 12, 8, new_row=True)
    d.add(timeseries("Stosunek mocy biernej do czynnej (Q/P)",
                     "Stosunek średniej mocy biernej do średniej mocy czynnej Q/P w kroku wykresu; pusty, gdy P ≈ 0. Znak zależy od charakteru obciążenia (indukcyjne lub pojemnościowe).",
                     [target("SELECT $__timeGroupAlias(bucket, $__interval), (sum(reactive_power_sum) / nullif(sum(reactive_power_n), 0)) / "
                             "nullif(sum(active_power_sum) / nullif(sum(active_power_n), 0), 0) AS \"Q/P\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1")],
                     span_ms=150000, decimals=2), 12, 8)
    def quality_panel(title, desc, metric_key, column, unit, label):
        return timeseries(title, desc,
                          [target(f"SELECT $__timeGroupAlias(bucket, $__interval), min({column}_min) AS \"Minimum\", "
                                  f"sum({column}_sum) / nullif(sum({column}_n), 0) AS \"Średnia\", max({column}_max) AS \"Maksimum\" "
                                  f"FROM energy_ext_1m WHERE $__timeFilter(bucket) AND {DEV} AND {column}_n > 0 GROUP BY 1 ORDER BY 1")],
                          unit=unit, span_ms=150000, decimals=2, no_value=NO_V2)

    d.add(quality_panel("THD napięcia (THD U)",
                        "Zawartość harmonicznych napięcia U1 [%]: minimum, średnia i maksimum w kroku wykresu (agregat minutowy, mapa v2). Brak wartości przed mapą v2.",
                        "thd_voltage", "thd_voltage", "percent", "THD U"), 8, 8, new_row=True)
    d.add(quality_panel("THD prądu (THD I)",
                        "Zawartość harmonicznych prądu I1 [%]: minimum, średnia i maksimum w kroku wykresu (mapa v2). Zasilacze impulsowe dają ok. 100–150%. "
                        "Przy małym prądzie względem zakresu licznika (80 mA wobec 40 A) wartość może być niepewna; nie oceniamy jej progami.",
                        "thd_current", "thd_current", "percent", "THD I"), 8, 8)
    d.add(quality_panel("Kąt U–I",
                        "Kąt między napięciem a prądem [°]: minimum, średnia i maksimum w kroku wykresu (mapa v2). U nas kąt jest ujemny przy mocy biernej Q < 0 "
                        "(zmierzone 25.11.2026: −50,6° przy Q ≈ −9 var); konwencja znaku Findera nie jest potwierdzona w dokumentacji.",
                        "phase_angle", "phase_angle", "degree", "Kąt"), 8, 8)
    return d


# --- 4. Energia i profil -----------------------------------------------------------------------------------------------------

WEEKDAYS = ["Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Niedz"]
PART = "Pokrycie upłynionej części (w toku)"      # jedna nazwa i definicja dla minuty, godziny i doby (K7c W-4)
PROFILE_RANGE = "28d"
DAYS_RANGE = "14d"
PROFILE_DAYS, DAILY_DAYS = 28, 14
BASE_NIGHTS = 14                 # ostatnie noce w panelu mocy bazowej (K8-V6), zakres jak doby
# Własny zakres panelu liczony w SQL od „teraz”, a nie nadpisaniem `timeFrom`: Grafana stosuje `timeFrom` tylko przy WZGLĘDNYM zakresie pulpitu,
# a przy bezwzględnym (np. po zaznaczeniu wykresu) go ignoruje, więc panele pokazywały godziny z zakresu pulpitu (K7C-V1, k7d).
# Znacznik w SQL dla każdego takiego panelu (pilnuje go test): panel -> fragment zapytania.
OWN_RANGE_MARKER = {
    "daily": f"(now() AT TIME ZONE '{TZ}')::date - {DAILY_DAYS - 1}",
    "profile": f"now() - interval '{PROFILE_DAYS} days'",
}
OWN_RANGE_PANELS = {            # (dashboard, tytuł) -> klucz znacznika
    ("energia", f"Zużycie na dobę (ostatnie {DAYS_RANGE})"): "daily",
    ("energia", f"Profil: godzina × dzień tygodnia (ostatnie {PROFILE_RANGE})"): "profile",
    ("energia", "Moc maks. profilu"): "profile",
    ("energia", f"Kontrola całki mocy a licznik wzorcowy (doby, ostatnie {DAYS_RANGE})"): "daily",
    ("energia", f"Energia bierna na dobę: całka i licznik (ostatnie {DAYS_RANGE})"): "daily",
    ("energia", f"Moc bazowa (5. percentyl nocą, ostatnie {BASE_NIGHTS} nocy)"): "daily",
}


# Etykieta doby jako TEKST (K8-V5): samo "23.11" Grafana odczytywala jako liczbe 23,11 i dopisywala jednostke osi wartosci ("23.1 varh").
# Skrot dnia tygodnia (jak w profilu) czyni etykiete jednoznacznie tekstowa i dodaje informacje.
def _day_label(day_expr: str) -> str:
    names = " ".join(f"WHEN {i + 1} THEN '{name}'" for i, name in enumerate(WEEKDAYS))
    return f"to_char({day_expr}, 'DD.MM') || ' ' || CASE extract(isodow FROM {day_expr})::int {names} END"


def _elapsed(bucket_expr: str, width: str) -> str:
    """Sekundy upłynięte w wiaderku (dla wiaderka w toku tylko część do `now()`)."""
    return f"extract(epoch FROM least(now(), {bucket_expr} + interval '{width}') - {bucket_expr})"


def energy() -> Dash:
    d = new_dash("aip-energia", "Energia i profil",
                 "Zużycie energii z całki mocy (suma mocy z obecnych próbek × okres próbkowania) z pokryciem, profil godzinowo-tygodniowy, "
                 "porównania okresów, moc bazowa i kontrola zgodności z licznikiem wzorcowym. Luki nie są interpolowane: zużycie przy pokryciu poniżej 100% jest dolną granicą. "
                 f"Panele „Zużycie na dobę”, profil i kontrola z licznikiem mają własny zakres czasu (ostatnie {DAYS_RANGE} i {PROFILE_RANGE}, liczone od teraz), niezależny od zakresu pulpitu.",
                 time_from="now-7d")
    d.add(timeseries("Zużycie na minutę",
                     "Energia czynna [Wh] w każdej minucie (całka mocy, linia; niepełna, bieżąca minuta nie jest rysowana, żeby nie wyglądała na spadek zużycia) oraz pokrycie pełnych minut "
                     "pomiarem (żółta linia po prawej). Pomarańczowy punkt „" + PART + "” to pokrycie samej upłyniętej części bieżącej minuty (inna definicja niż pokrycie pełnych minut). "
                     "Obie osie zaczynają się od zera. Panel działa dla zakresów do 7 dni; dla dłuższych użyj paneli godzinowego i dobowego.",
                     [target(f"SELECT bucket AS time, CASE WHEN bucket + interval '1 minute' <= now() THEN active_power_sum * {POLL} / 3600.0 END AS \"Energia [Wh]\", "
                             f"CASE WHEN bucket + interval '1 minute' <= now() THEN least(1.0, active_power_n * {POLL} / 60.0) END AS \"Pokrycie\", "
                             f"CASE WHEN bucket + interval '1 minute' > now() THEN least(1.0, active_power_n * {POLL} / greatest({_elapsed('bucket', '1 minute')}, 1)) END "
                             f"AS \"{PART}\" FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} AND {SPAN_GUARD_7D} ORDER BY 1")],
                     unit="suffix: Wh", span_ms=150000, decimals=3, min_=0,
                     overrides=[coverage_override("Pokrycie"), coverage_override(PART, dashed=True, style="points")]), 24, 8)
    d.add(timeseries("Zużycie na godzinę",
                     "Energia czynna [Wh] w każdej godzinie (agregat godzinny; słupek zaczyna się na początku godziny) oraz pokrycie godziny pomiarem (żółta linia po prawej). "
                     "Pomarańczowy punkt „" + PART + "” (godzina w toku) to pokrycie samej upłyniętej części godziny, a nie całej godziny, żeby brak końcówki nie wyglądał na awarię.",
                     [target(f"SELECT bucket AS time, active_power_sum * {POLL} / 3600.0 AS \"Energia [Wh]\", "
                             f"CASE WHEN bucket + interval '1 hour' <= now() THEN least(1.0, active_power_n * {POLL} / 3600.0) END AS \"Pokrycie\", "
                             f"CASE WHEN bucket + interval '1 hour' > now() THEN least(1.0, active_power_n * {POLL} / greatest({_elapsed('bucket', '1 hour')}, 1)) END "
                             f"AS \"{PART}\" FROM energy_1h WHERE $__timeFilter(bucket) AND {DEV} ORDER BY 1")],
                     unit="watth", bars=True, span_ms=9000000, decimals=2, min_=0,
                     overrides=[coverage_override("Pokrycie"), coverage_override(PART, dashed=True, style="points")]), 12, 8, new_row=True)
    day_len = f"extract(epoch FROM ((day + 1)::timestamp AT TIME ZONE '{TZ}') - (day::timestamp AT TIME ZONE '{TZ}'))"
    day_elapsed = f"extract(epoch FROM now() - (day::timestamp AT TIME ZONE '{TZ}'))"
    d.add(barchart(f"Zużycie na dobę (ostatnie {DAYS_RANGE})",
                   "Energia czynna [Wh] w dobie lokalnej (Europe/Warsaw) z pomiarów (dolna granica przy braku pokrycia). W nawiasie pod słupkiem: pokrycie doby pomiarem; "
                   "dla doby w toku „w toku” i " + PART.lower() + " (samej upłyniętej części doby, nie całej doby). "
                   f"Zakres: ostatnie {DAYS_RANGE} liczone od teraz, niezależnie od zakresu pulpitu (także bezwzględnego).",
                   [target(f"SELECT to_char(day, 'DD.MM') || CASE WHEN day_complete THEN ' (' || coalesce(round(coverage * 100)::text, '?') || '%)' "
                           f"ELSE ' (w toku, ' || coalesce(round(least(1.0, coverage * {day_len} / greatest({day_elapsed}, 1)) * 100)::text, '?') || '%)' END "
                           f"AS \"Doba (pokrycie)\", integral_wh AS \"Energia [Wh]\" FROM energy_daily_check "
                           f"WHERE {DEV} AND day >= {OWN_RANGE_MARKER['daily']} ORDER BY day", "table")],
                   unit="watth", decimals=1, min_=0), 12, 8)
    grouped = (f"SELECT extract(hour FROM bucket AT TIME ZONE '{TZ}')::int AS hour, extract(isodow FROM bucket AT TIME ZONE '{TZ}')::int AS dow, "
               f"sum(active_power_sum) / nullif(sum(active_power_n), 0) AS w FROM energy_1h WHERE bucket >= {OWN_RANGE_MARKER['profile']} AND {DEV} GROUP BY 1, 2")
    cols = ", ".join(f"max(p) FILTER (WHERE dow = {i + 1}) AS \"{name}\"" for i, name in enumerate(WEEKDAYS))
    d.add(table(f"Profil: godzina × dzień tygodnia (ostatnie {PROFILE_RANGE})",
                f"Średnia moc czynna dla każdej godziny doby (czas lokalny) i dnia tygodnia w ostatnich {PROFILE_RANGE} (liczone od teraz, niezależnie od zakresu pulpitu, także bezwzględnego; z agregatu godzinnego), "
                "jako **procent największej średniej mocy w profilu** (100% = wartość z kafelka obok). Jedna wspólna, jednobarwna skala od jasnoniebieskiego (mało) do ciemnoniebieskiego (dużo): "
                "to profil zużycia, nie ocena dobrze/źle. Pusta, przezroczysta komórka bez liczby oznacza brak danych.",
                [target(f"SELECT hour AS \"Godzina\", {cols} FROM (SELECT hour, dow, 100.0 * w / nullif(max(w) OVER (), 0) AS p FROM ({grouped}) g) n "
                        "GROUP BY hour ORDER BY hour", "table")],
                custom={"cellOptions": {"type": "color-background", "mode": "gradient"}, "minWidth": 40, "align": "center"},   # 8 kolumn bez przewijania (K8-V7)
                decimals=0, unit="percent", min_=0, max_=100,
                overrides=[{"matcher": {"id": "byName", "options": "Godzina"},
                            "properties": [{"id": "custom.cellOptions", "value": {"type": "auto"}}, {"id": "unit", "value": "none"},
                                           {"id": "color", "value": {"mode": "fixed", "fixedColor": "text"}}]}]), 18, 12, new_row=True)
    d.panels[-1]["fieldConfig"]["defaults"]["color"] = {"mode": "continuous-blues"}
    d.panels[-1]["fieldConfig"]["defaults"]["mappings"] = [{"type": "special", "options": {
        "match": "null+nan", "result": {"text": "", "color": "transparent", "index": 0}}}]
    d.add(stat("Moc maks. profilu",
               f"Największa średnia moc godzinowa w profilu obok (ostatnie {PROFILE_RANGE}, liczone od teraz niezależnie od zakresu pulpitu) [W]: to jest 100% skali kolorów.",
               [target(f"SELECT now() AS time, max(w) AS \"Maks. średnia moc\" FROM ({grouped}) g", "table")], unit="watt", decimals=1,
               color_mode="none"), 6, 12)
    d.add(timeseries("Moc: bieżący zakres a poprzednia doba",
                     "Średnia moc czynna [W] w wybranym zakresie czasu oraz ta sama wielkość sprzed 24 godzin (przesunięta na oś bieżącego zakresu).",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(active_power_sum) / nullif(sum(active_power_n), 0) AS \"Teraz\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1"),
                      target(f"SELECT $__timeGroupAlias(bucket + interval '1 day', $__interval), sum(active_power_sum) / nullif(sum(active_power_n), 0) AS \"Doba wcześniej\" "
                             f"FROM energy_1m WHERE bucket BETWEEN $__timeFrom()::timestamptz - interval '1 day' AND $__timeTo()::timestamptz - interval '1 day' AND {DEV} GROUP BY 1 ORDER BY 1",
                             ref="B")],
                     unit="watt", span_ms=150000, decimals=2), 12, 8, new_row=True)
    d.add(timeseries("Moc: bieżący zakres a poprzedni tydzień",
                     "Średnia moc czynna [W] w wybranym zakresie czasu oraz ta sama wielkość sprzed 7 dni (przesunięta na oś bieżącego zakresu).",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), sum(active_power_sum) / nullif(sum(active_power_n), 0) AS \"Teraz\" "
                             f"FROM energy_1m WHERE $__timeFilter(bucket) AND {DEV} GROUP BY 1 ORDER BY 1"),
                      target(f"SELECT $__timeGroupAlias(bucket + interval '7 days', $__interval), sum(active_power_sum) / nullif(sum(active_power_n), 0) AS \"Tydzień wcześniej\" "
                             f"FROM energy_1m WHERE bucket BETWEEN $__timeFrom()::timestamptz - interval '7 days' AND $__timeTo()::timestamptz - interval '7 days' AND {DEV} GROUP BY 1 ORDER BY 1",
                             ref="B")],
                     unit="watt", span_ms=150000, decimals=2), 12, 8)
    night_day = f"(bucket AT TIME ZONE '{TZ}')::date"
    d.add(barchart(f"Moc bazowa (5. percentyl nocą, ostatnie {BASE_NIGHTS} nocy)",
                   "Moc bazowa doby: 5. percentyl średniej minutowej mocy czynnej [W] w godzinach lokalnych 00:00–05:00 (obciążenie tła, gdy maszyny nie pracują). "
                   f"Jedna wartość na dobę lokalną. Zakres: ostatnie {BASE_NIGHTS} nocy liczone od teraz, niezależnie od zakresu pulpitu (także bezwzględnego): "
                   "przy krótkim zakresie (np. 1 godzina) nie ma nocy, więc panel o zakresie pulpitu byłby pusty.",
                   [target(f"SELECT {_day_label(night_day)} AS \"Noc (doba)\", "
                           "percentile_cont(0.05) WITHIN GROUP (ORDER BY active_power_sum / active_power_n) AS \"Moc bazowa [W]\" FROM energy_1m "
                           f"WHERE {night_day} >= {OWN_RANGE_MARKER['daily']} AND {DEV} AND active_power_n > 0 "
                           f"AND extract(hour FROM bucket AT TIME ZONE '{TZ}') < 5 "
                           f"GROUP BY {night_day} ORDER BY {night_day}", "table")],
                   unit="watt", decimals=2, min_=0), 24, 8, new_row=True)
    d.add(timeseries("Energia bierna z mocy (całka Q, godziny)",
                     "Energia bierna z całki mocy biernej [varh] w każdej godzinie, z podziałem na znak Q (suma Q × okres próbkowania / 3600 z obecnych próbek; "
                     "agregat godzinny, obejmuje także okres sprzed mapy v2). Q > 0: indukcyjna (konwencja odbiornika), Q < 0: pojemnościowa, podana jako moduł, "
                     "żeby porównywać ją ze stanem licznika n4. Bieżąca godzina jest niepełna z natury.",
                     [target(f"SELECT bucket AS time, reactive_pos_sum * {POLL} / 3600.0 AS \"Q > 0 [varh]\", -reactive_neg_sum * {POLL} / 3600.0 AS \"|Q| przy Q < 0 [varh]\" "
                             f"FROM energy_ext_1h WHERE $__timeFilter(bucket) AND {DEV} AND reactive_power_n > 0 ORDER BY 1")],
                     unit="suffix: varh", bars=True, span_ms=9000000, decimals=2, min_=0), 12, 8, new_row=True)
    d.add(barchart(f"Energia bierna na dobę: całka i licznik (ostatnie {DAYS_RANGE})",
                   "Energia bierna [varh] w dobie lokalnej: całka mocy biernej (Q > 0 i |Q| przy Q < 0) oraz przyrost liczników n2 (Q > 0) i n4 (Q < 0). "
                   "Przyrost liczy zapytanie z agregatu godzinnego z zapasem 3 dni wstecz (jak funkcja reactive_1h_calc_range: bez przeglądania całej historii). "
                   "Licznik zmienia stan co 100 varh, a przy Q ≈ −9 var to jeden krok na ok. 11 godzin, więc przyrost dobowy to 0, 100 lub 200: "
                   "brak przyrostu oznacza „brak kroku licznika”, a nie „brak energii biernej”. Przyrost licznika jest pusty przed mapą v2 (brak danych, nie zero): dane licznika są od 25.11.2026 10:43 UTC, a do pierwszego kroku licznika n4 "
                   "(co 100 varh) seria licznika jest pusta lub zerowa, co nie oznacza błędu. "
                   f"Zakres: ostatnie {DAYS_RANGE} liczone od teraz, niezależnie od zakresu pulpitu (także bezwzględnego).",
                   [target("WITH h AS (SELECT bucket, counter_pos_first AS pf, counter_pos_last AS pl, counter_neg_first AS nf, counter_neg_last AS nl, "
                           "reactive_pos_sum, reactive_neg_sum FROM energy_ext_1h WHERE " + DEV + " AND bucket >= now() - interval '17 days'), "
                           "pos AS (SELECT bucket, pf, pl, lag(pl) OVER (ORDER BY bucket) AS prev FROM h WHERE pl IS NOT NULL), "
                           "neg AS (SELECT bucket, nf, nl, lag(nl) OVER (ORDER BY bucket) AS prev FROM h WHERE nl IS NOT NULL) "
                           f"SELECT {_day_label('day')} AS \"Doba\", pos_int AS \"Całka Q > 0\", neg_int AS \"Całka |Q| (Q < 0)\", "
                           "pos_delta AS \"Licznik n2 (Q > 0)\", neg_delta AS \"Licznik n4 (Q < 0)\" FROM ("
                           f"SELECT (h.bucket AT TIME ZONE '{TZ}')::date AS day, sum(h.reactive_pos_sum) * {POLL} / 3600.0 AS pos_int, "
                           f"-sum(h.reactive_neg_sum) * {POLL} / 3600.0 AS neg_int, "
                           "sum(CASE WHEN p.pl IS NULL THEN NULL WHEN p.prev IS NULL THEN p.pl - p.pf WHEN p.pl < p.prev THEN p.pl ELSE p.pl - p.prev END) AS pos_delta, "
                           "sum(CASE WHEN n.nl IS NULL THEN NULL WHEN n.prev IS NULL THEN n.nl - n.nf WHEN n.nl < n.prev THEN n.nl ELSE n.nl - n.prev END) AS neg_delta "
                           "FROM h LEFT JOIN pos p ON p.bucket = h.bucket LEFT JOIN neg n ON n.bucket = h.bucket "
                           f"WHERE (h.bucket AT TIME ZONE '{TZ}')::date >= {OWN_RANGE_MARKER['daily']} GROUP BY 1) g ORDER BY day", "table")],
                   unit="suffix: varh", decimals=1, min_=0, no_value=NO_V2), 12, 8)
    d.add(table(f"Kontrola całki mocy a licznik wzorcowy (doby, ostatnie {DAYS_RANGE})",
                "Dla każdej doby lokalnej: energia z całki mocy, pokrycie doby, przyrost licznika wzorcowego i różnica. Skróty: Licznik = przyrost licznika wzorcowego, "
                "Ekstrap. = całka uzupełniona do pełnej doby (całka / pokrycie), Rozdz. = rozdzielczość licznika, W rozdz. = różnica nie większa niż jeden krok licznika, "
                "Luki = godziny po luce w danych. Licznik zmienia stan co 100 Wh, więc przy małym "
                "obciążeniu przyrost dobowy to 1–2 kroki: główną miarą zgodności jest „W granicach rozdzielczości”, a odchyłka procentowa jest podawana tylko przy "
                f"przyroście co najmniej 5 kroków licznika. Zakres: ostatnie {DAYS_RANGE} liczone od teraz, niezależnie od zakresu pulpitu (także bezwzględnego).",
                [target(f"SELECT to_char(day, 'YYYY-MM-DD') AS \"Doba\", integral_wh AS \"Całka [Wh]\", coverage AS \"Pokrycie doby\", counter_delta_wh AS \"Licznik [Wh]\", "
                        "integral_extrapolated_wh AS \"Ekstrap. [Wh]\", diff_wh AS \"Różnica [Wh]\", resolution_wh AS \"Rozdz. [Wh]\", "
                        "within_resolution AS \"W rozdz.\", deviation_pct AS \"Odchyłka [%]\", day_complete AS \"Zakończona\", "
                        f"gap_before_count AS \"Luki\" FROM energy_daily_check WHERE {DEV} AND day >= {OWN_RANGE_MARKER['daily']} "
                        "ORDER BY day DESC", "table")], decimals=1,
                custom={"minWidth": 50, "align": "right"},
                overrides=[{"matcher": {"id": "byName", "options": "Pokrycie doby"}, "properties": [{"id": "unit", "value": "percentunit"}]}]),
          24, 8, new_row=True)
    return d


# --- 5. Stan i diagnostyka ---------------------------------------------------------------------------------------------------

SENTINEL = "SELECT $__timeFrom()::timestamptz, NULL"      # wiersz zapewniający pole czasu także przy pustym wyniku (K7-V4)


def _states(metric_device: str, metric: str, label: str) -> str:
    """Zmiany stanu metryki + sztuczny stan „brak danych” po luce dłuższej niż $stale_s (zakres do 7 dni).
    K8-V1: pierwszy wiersz PO luce jest też wierszem stanu, nawet gdy wartość się nie zmieniła (0 -> 0); bez niego oś
    zostawała w „Brak danych” do końca zakresu."""
    return (
        f"WITH s AS (SELECT time, value, lag(value) OVER w AS prev, lag(time) OVER w AS prev_time, lead(time) OVER w AS next_time "
        f"FROM measurements "
        f"WHERE $__timeFilter(time) AND device_id = {metric_device} AND metric = '{metric}' AND {SPAN_GUARD_7D} WINDOW w AS (ORDER BY time)) "
        f"SELECT time, value AS \"{label}\" FROM s WHERE prev IS DISTINCT FROM value OR time - prev_time > {STALE} "
        f"UNION ALL SELECT time + {STALE}, {NO_DATA_CODE} FROM s WHERE next_time - time > {STALE} "
        f"UNION ALL {SENTINEL} ORDER BY 1")


def diagnostics() -> Dash:
    d = new_dash("aip-diagnostyka", "Stan i diagnostyka",
                 "Stan łącza z PLC i licznika, kody błędów komunikacji, liczniki błędów, wiek danych i luki. Zmiany stanów są liczone dla zakresów do 7 dni. "
                 "Brak pokrycia z powodu awarii PLC nie jest błędem licznika. Tylko liczniki prawdziwe (symulator nie ma PLC ani rejestrów statusu).",
                 "stale_s", time_from="now-24h", real_only=True)
    d.add(state_timeline("Łącze z PLC (link_status)",
                         "Stan łącza collectora z PLC: kody i komunikaty z docs/status-codes.md. „Brak danych”: luka w danych dłuższa niż próg (collector zatrzymany, zanik zasilania).",
                         [target(_states(PLC, "link_status", "Łącze z PLC"))], LINK_MAP), 24, 5)
    d.add(state_timeline("Stan licznika (meter_status)",
                         "Stan licznika z PLC: kody i komunikaty z docs/status-codes.md. Przy link_status ≠ 0 licznik nie publikuje statusu (stąd „Brak danych”).",
                         [target(_states(f"'$device'", "meter_status", "Stan licznika"))], METER_MAP), 24, 5, new_row=True)
    d.add(state_timeline("Kod błędu komunikacji PLC–licznik (meter_error_code)",
                         "Kod błędu publikowany tylko przy meter_status ≠ 0: 161 RESPONSE_TIMEOUT, 162 RESPONSE_CRC_FAIL, 163 RESPONSE_WRONG_SLAVE "
                         "(źródło nazw: dokumentacja CODESYS MB_ErrorCodes, patrz docs/status-codes.md). Kod jest pokazywany tylko w czasie błędu (meter_status ≠ 0), "
                         "poza nim „Brak błędu” (zielony)." + UNKNOWN_CODE_NOTE + " Epizody są krótkie (ok. 4 s), więc przy długich zakresach ich opisy bywają ucięte do pierwszych znaków (np. „16”): "
                         "przybliż wykres, żeby zobaczyć pełną nazwę.",
                         [target("WITH s AS (SELECT time, value, lead(time) OVER w AS next_time FROM measurements WHERE $__timeFilter(time) AND "
                                 f"{DEV} AND metric = 'meter_error_code' AND {SPAN_GUARD_7D} WINDOW w AS (ORDER BY time)) "
                                 "SELECT time, value AS \"Kod błędu\" FROM s "
                                 "UNION ALL SELECT time + interval '1 second', 0 FROM s WHERE next_time IS NULL OR next_time - time > interval '2 seconds' "
                                 "UNION ALL SELECT $__timeFrom()::timestamptz, 0 ORDER BY 1")], ERROR_MAP, no_value="Brak błędów w zakresie",
                         unknown_text=UNKNOWN_CODE_TEXT), 24, 4, new_row=True)
    d.add(timeseries("Licznik błędów komunikacji (meter_error_count)",
                     "Licznik błędów komunikacji PLC–licznik (16-bitowy, po 65535 wraca do 0; restart PLC go zeruje).",
                     [target(f"SELECT $__timeGroupAlias(time, $__interval), max(value) AS \"meter_error_count\" FROM measurements WHERE $__timeFilter(time) "
                             f"AND {DEV} AND metric = 'meter_error_count' GROUP BY 1 ORDER BY 1")], span_ms=60000, decimals=0), 12, 7, new_row=True)
    d.add(timeseries("Wiek danych licznika (meter_data_age_ms)",
                     "Czas od ostatniej udanej odpowiedzi licznika [ms], maksimum w kroku wykresu. Przy NO_DATA (FFFFFFFF) wartość nie jest publikowana.",
                     [target(f"SELECT $__timeGroupAlias(time, $__interval), max(value) AS \"Wiek danych\" FROM measurements WHERE $__timeFilter(time) "
                             f"AND {DEV} AND metric = 'meter_data_age_ms' GROUP BY 1 ORDER BY 1")], unit="ms", span_ms=60000, decimals=0), 12, 7)
    missing = f"greatest(0, {_elapsed('bucket', '1 hour')} - active_power_n * {POLL})"
    d.add(timeseries("Sekundy bez pomiaru mocy na godzinę",
                     "Ile sekund w godzinie nie ma pomiaru mocy, liczone tylko względem upłyniętej części godziny (godzina w toku, jasna seria, nie jest karana za czas, który jeszcze nie nastąpił). "
                     "Awaria PLC i zanik zasilania także dają sekundy bez pomiaru, ale nie są błędem licznika.",
                     [target(f"SELECT bucket AS time, CASE WHEN bucket + interval '1 hour' <= now() THEN {missing} END AS \"Godzina zakończona\", "
                             f"CASE WHEN bucket + interval '1 hour' > now() THEN {missing} END AS \"Godzina w toku\" FROM energy_1h "
                             f"WHERE $__timeFilter(bucket) AND {DEV} AND {POLL} IS NOT NULL ORDER BY 1")],
                     unit="s", bars=True, span_ms=9000000, decimals=0, min_=0), 12, 7, new_row=True)
    d.add(timeseries("Wiersze na minutę w bazie",
                     "Liczba wierszy zapisanych w bazie na minutę: sprawny licznik daje 13 wierszy na sekundę przy mapie v1 (780 na minutę) albo 20 przy mapie v2 (1 200 na minutę), "
                     "przy meter_status ≠ 0 5 na sekundę (300 na minutę), przy awarii PLC 1 na sekundę (60 na minutę); model z docs/status-codes.md. "
                     "Bieżąca, niepełna minuta jest pomijana. Panel dla zakresów do 24 godzin.",
                     [target(f"SELECT time_bucket(interval '1 minute', time) AS time, count(*) AS \"Wiersze\" FROM measurements WHERE $__timeFilter(time) "
                             f"AND time < date_trunc('minute', now()) "
                             f"AND (device_id = '$device' OR device_id = {PLC}) AND {SPAN_GUARD_24H} GROUP BY 1 ORDER BY 1")],
                     span_ms=150000, decimals=0, min_=0, no_value=ONLY_24H), 12, 7)
    d.add(stat("Temperatura licznika",
               "Ostatnia temperatura wewnętrzna licznika [°C] w wybranym zakresie czasu (mapa v2, odświeżana w PLC co 10 s). Bez progów: granice z karty katalogowej nie są znane.",
               [target(f"SELECT now() AS time, (SELECT temperature_sum / nullif(temperature_n, 0) FROM energy_ext_1m WHERE {DEV} AND temperature_n > 0 "
                       f"AND $__timeFilter(bucket) ORDER BY bucket DESC LIMIT 1) AS \"Temperatura\"", "table")],
               unit="celsius", decimals=1, no_value=NO_V2), 4, 7, new_row=True)
    d.add(timeseries("Temperatura licznika [°C]",
                     "Temperatura wewnętrzna licznika: minimum, średnia i maksimum w kroku wykresu (agregat minutowy, mapa v2). Brak wartości przed mapą v2.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), min(temperature_min) AS \"Minimum\", "
                             f"sum(temperature_sum) / nullif(sum(temperature_n), 0) AS \"Średnia\", max(temperature_max) AS \"Maksimum\" "
                             f"FROM energy_ext_1m WHERE $__timeFilter(bucket) AND {DEV} AND temperature_n > 0 GROUP BY 1 ORDER BY 1")],
                     unit="celsius", span_ms=150000, decimals=1, no_value=NO_V2), 8, 7)
    d.add(stat("Czas pracy licznika",
               "Czas pracy licznika w dobach (ostatnia wartość z zakresu; mapa v2, odświeżany w PLC co 10 s). Wartość jest zapisywana jako REAL w sekundach, "
               "więc po ok. 194 dniach traci rozdzielczość 1 s; wykres obok pokazuje zerowania (restart licznika).",
               [target(f"SELECT now() AS time, (SELECT run_time_last / 86400.0 FROM energy_ext_1m WHERE {DEV} AND run_time_last IS NOT NULL "
                       f"AND $__timeFilter(bucket) ORDER BY bucket DESC LIMIT 1) AS \"Czas pracy\"", "table")],
               unit="suffix: d", decimals=2, no_value=NO_V2), 4, 7)
    d.add(timeseries("Czas pracy licznika [dni]",
                     "Czas pracy licznika [dni] (ostatnia wartość w kroku wykresu, agregat minutowy, mapa v2). Spadek wartości oznacza restart licznika; brak wartości przed mapą v2.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), min(run_time_min) / 86400.0 AS \"Minimum\", max(run_time_max) / 86400.0 AS \"Maksimum\" "
                             f"FROM energy_ext_1m WHERE $__timeFilter(bucket) AND {DEV} AND run_time_last IS NOT NULL GROUP BY 1 ORDER BY 1")],
                     unit="suffix: d", span_ms=150000, decimals=3, no_value=NO_V2), 8, 7)
    return d


# --- 6. Flota (E3-k6) --------------------------------------------------------------------------------------------------------

METERS = "d.kind = 'energy_meter' AND d.enabled"
D_POLL = "(d.meta ->> 'poll_interval_s')::float8"
D_LABEL = SIM_LABEL.replace("name", "d.name").replace("source", "d.source")
# K6R-V3: Grafana mierzy etykiety osi kategorii (oś wierszy osi stanów, oś kategorii wykresu słupkowego) o kilka pikseli za wąsko
# i najszerszej etykiecie ucina pierwszą literę; tych osi nie da się poszerzyć opcją. Dwie spacje cyfrowe (U+2007) z przodu
# poszerzają wyliczoną oś; etykieta wyrównana do prawej, więc odstęp jest niewidoczny.
AXIS_PAD = "repeat(chr(8199), 2) || "
D_AXIS_LABEL = AXIS_PAD + "(" + D_LABEL + ")"
KWH = "suffix: kWh"               # K6R-V6: stała jednostka w kWh (jednostka "kwatth" przełączała małe wartości na Wh)
FRESH_MAP = mapping({2: "Dane", 1: "Dane niepełne", 0: "Brak danych"})
for _code, _color in {2: "green", 1: "orange", 0: "red"}.items():
    FRESH_MAP[0]["options"][str(_code)]["color"] = _color


def banner(d: Dash) -> None:
    panel = _panel("text", "Dane symulowane", "Objaśnienie znacznika SYMULACJA (S10).", [],
                   options={"mode": "markdown", "content": SIM_BANNER})
    d.add(panel, 24, 3, new_row=True)


def coverage_states(device_filter: str, label: str, poll: str, source: str, n_col: str, hourly: str) -> str:
    """Oś stanów świeżości/pokrycia: kubełki co max($__interval, 1 min) wygenerowane w SQL (brak wiersza w agregacie = „Brak danych”,
    a nie przerwa w osi), na urządzenie. Kubełek w toku liczony tylko z upłyniętej części. Kubełki w całości przed pierwszym odczytem
    urządzenia nie mają stanu (NULL, przezroczyste; K6R-V2): urządzenie, którego jeszcze nie było, nie jest awarią. Pierwszy odczyt
    raz na urządzenie (CTE `f`): godzina z małego agregatu godzinnego (`min` na agregacie minutowym trwał sekundy), a gdy wypada
    w zakresie, dokładny kubełek z danych zakresu (`a`)."""
    return (f"WITH s AS (SELECT make_interval(secs => greatest($__interval_ms / 1000.0, 60)) AS step), "
            f"b AS (SELECT generate_series(time_bucket(s.step, $__timeFrom()::timestamptz), $__timeTo()::timestamptz, s.step) AS t FROM s), "
            f"a AS (SELECT time_bucket(s.step, bucket) AS t, device_id, sum({n_col}) AS n FROM {source}, s "
            f"WHERE $__timeFilter(bucket) GROUP BY 1, 2), "
            f"h AS MATERIALIZED (SELECT d.device_id, (SELECT min(x.bucket) FROM {hourly} x WHERE x.device_id = d.device_id) AS first_h "
            f"FROM devices d WHERE {device_filter}), "
            f"f AS MATERIALIZED (SELECT h.device_id, CASE WHEN h.first_h >= $__timeFrom()::timestamptz - interval '1 hour' "
            f"THEN (SELECT min(a.t) FROM a WHERE a.device_id = h.device_id) ELSE h.first_h END AS first FROM h) "
            f"SELECT b.t AS time, {label} AS metric, CASE "
            f"WHEN f.first IS NULL OR b.t + s.step <= f.first THEN NULL "
            f"WHEN coalesce(a.n, 0) * {poll} >= 0.95 * extract(epoch FROM least(now(), b.t + s.step) - b.t) THEN 2 "
            f"WHEN coalesce(a.n, 0) > 0 THEN 1 ELSE 0 END AS value "
            f"FROM b CROSS JOIN s CROSS JOIN devices d JOIN f ON f.device_id = d.device_id LEFT JOIN a ON a.t = b.t AND a.device_id = d.device_id "
            f"WHERE {device_filter} AND b.t <= now() ORDER BY 1, 2")


def fleet() -> Dash:
    d = Dash("aip-flota", "Flota",
             "Wszystkie liczniki energii naraz: prawdziwe (pomiar przez PLC) i symulowane (dopisek SYMULACJA). Stan = świeżość danych "
             "(nie praca/postój maszyny – to etap 4). Moc i energia z agregatów minutowych i godzinnych.", "30s", "now-24h")
    d.variables = [textbox("stale_s", "Dane uznane za stare po [s]")]
    d.links = nav_links()
    banner(d)
    last = ("(SELECT max(time) FROM measurements m WHERE m.device_id = d.device_id AND m.metric = 'active_power' "
            "AND m.time > now() - interval '1 hour')")
    power_now = (f"(SELECT value FROM measurements m WHERE m.device_id = d.device_id AND m.metric = 'active_power' "
                 f"AND m.time > now() - {STALE} ORDER BY m.time DESC LIMIT 1)")
    energy_today = (f"(SELECT c.integral_wh / 1000.0 FROM energy_daily_check c WHERE c.device_id = d.device_id "
                    f"AND c.day = (now() AT TIME ZONE '{TZ}')::date)")
    d.add(table("Liczniki floty",
                "Jeden wiersz na licznik (prawdziwe na górze). Źródło: „pomiar” (prawdziwy sprzęt) albo „SYMULACJA”. Stan: „Aktualne”, gdy ostatnia "
                "próbka mocy jest młodsza niż próg ze zmiennej „Dane uznane za stare po”, inaczej „Brak danych”. Wiek odczytu: sekundy od ostatniej "
                "próbki mocy (puste: brak próbki w ostatniej godzinie). Moc teraz: tylko gdy dane są aktualne (brak danych to nie zero). "
                "Energia od północy (czas lokalny) z całki mocy, przy lukach dolna granica.",
                [target(f"SELECT label AS \"Urządzenie\", src AS \"Źródło\", CASE WHEN last IS NULL OR now() - last > {STALE} THEN 'Brak danych' "
                        "ELSE 'Aktualne' END AS \"Stan\", extract(epoch FROM now() - last) AS \"Wiek odczytu\", p AS \"Moc teraz\", "
                        "e AS \"Energia od północy\" "
                        f"FROM (SELECT d.source, {D_LABEL} AS label, CASE WHEN d.source = 'sim' THEN '{SIM_MARK}' ELSE 'pomiar' END AS src, "
                        f"{last} AS last, {power_now} AS p, {energy_today} AS e FROM devices d WHERE {METERS}) f "
                        "ORDER BY source = 'sim', label", "table")],
                decimals=1,
                overrides=[
                    {"matcher": {"id": "byName", "options": "Źródło"}, "properties": [
                        {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                        {"id": "mappings", "value": [{"type": "value", "options": {
                            SIM_MARK: {"text": SIM_MARK, "color": "orange", "index": 0},
                            "pomiar": {"text": "pomiar", "color": "green", "index": 1}}}]}]},
                    {"matcher": {"id": "byName", "options": "Stan"}, "properties": [
                        {"id": "custom.cellOptions", "value": {"type": "color-background"}},
                        {"id": "mappings", "value": [{"type": "value", "options": {
                            "Aktualne": {"text": "Aktualne", "color": "green", "index": 0},
                            "Brak danych": {"text": "Brak danych", "color": "red", "index": 1}}}]}]},
                    {"matcher": {"id": "byName", "options": "Wiek odczytu"}, "properties": [{"id": "unit", "value": "s"}, {"id": "decimals", "value": 0}]},
                    {"matcher": {"id": "byName", "options": "Moc teraz"}, "properties": [{"id": "unit", "value": "watt"}]},
                    {"matcher": {"id": "byName", "options": "Energia od północy"}, "properties": [{"id": "unit", "value": KWH}, {"id": "decimals", "value": 3}]},
                ]), 24, table_height(meter_count(DEVICES)), new_row=True)       # W1: wszystkie liczniki bez przewijania
    d.add(timeseries("Moc czynna – flota",
                     "Średnia moc czynna [W] każdego licznika w kroku wykresu, z agregatu minutowego. Luki dłuższe niż 2,5 min przerywają linię "
                     "(brak danych, nie zero).",
                     [target(f"SELECT $__timeGroupAlias(e.bucket, $__interval), {D_LABEL} AS metric, "
                             "sum(e.active_power_sum) / nullif(sum(e.active_power_n), 0) AS value FROM energy_1m e JOIN devices d USING (device_id) "
                             f"WHERE $__timeFilter(e.bucket) AND {METERS} GROUP BY 1, 2 ORDER BY 1")],
                     unit="watt", span_ms=150000, decimals=1), 24, 8, new_row=True)
    hourly = timeseries("Energia na godzinę – flota",
                        "Energia czynna [kWh] w każdej godzinie, słupki skumulowane na licznik (z agregatu godzinnego; godzina w toku niepełna). "
                        "Z całki mocy: przy lukach dolna granica.",
                        [target(f"SELECT e.bucket AS time, {D_LABEL} AS metric, e.active_power_sum * {D_POLL} / 3600000.0 AS value "
                                f"FROM energy_1h e JOIN devices d USING (device_id) WHERE $__timeFilter(e.bucket) AND {METERS} ORDER BY 1")],
                        unit=KWH, bars=True, span_ms=9000000, decimals=2, min_=0)
    hourly["fieldConfig"]["defaults"]["custom"]["stacking"] = {"mode": "normal", "group": "A"}
    d.add(hourly, 12, 8, new_row=True)
    d.add(_panel("barchart", "Udział w energii zakresu",
                 "Energia czynna [kWh] każdego licznika w wybranym zakresie czasu (pełne godziny z agregatu godzinnego, z całki mocy).",
                 [target(f"SELECT {D_AXIS_LABEL} AS \"Urządzenie\", sum(e.active_power_sum * {D_POLL}) / 3600000.0 AS \"Energia [kWh]\" "
                         f"FROM energy_1h e JOIN devices d USING (device_id) WHERE $__timeFilter(e.bucket) AND {METERS} "
                         "GROUP BY 1 ORDER BY 2 DESC", "table")],
                 unit=KWH, decimals=2, min_=0, custom={"fillOpacity": 80},
                 options={"orientation": "horizontal", "showValue": "always", "stacking": "none",
                          "legend": {"showLegend": False}, "tooltip": {"mode": "single"}}), 12, 8)
    d.add(state_timeline("Świeżość danych w czasie",
                         "Dla każdego licznika i kroku osi (co najmniej 1 min): „Dane” – pomiar mocy przez co najmniej 95% kroku, „Dane niepełne” – część "
                         "kroku bez pomiaru, „Brak danych” – żadnego pomiaru po pierwszym odczycie; przed pierwszym odczytem licznika oś jest pusta. Z agregatu minutowego; krok w toku liczony z upłyniętej części.",
                         [target(coverage_states(METERS, D_AXIS_LABEL, D_POLL, "energy_1m", "active_power_n", "energy_1h"))], FRESH_MAP), 24, 8, new_row=True)
    return d


# --- 7. Pompa (E3-k6) --------------------------------------------------------------------------------------------------------

PUMP = "device_id = '$pump'"
RPM_UNIT = "suffix: obr/min"     # K6R-V5: pełna liczba bez skrótu tysięcy (jednostka "rpm" dawała „3K rd/m”); dane nadal w rpm
TREND_DAYS = 90                  # własny zakres trendu drgań (S9, plan k6); 84 dni historii mieszczą się w nim
TREND_MARKER = f"now() - interval '{TREND_DAYS} days'"
RUN_NOTE = ("Minuta pracy (K4-D2): wszystkie próbki obrotów w minucie > 0; minuty postoju i częściowe (start, koniec zmiany) nie wchodzą "
            "do drgań – drgania w postoju i rozruchu nie mówią o stanie łożyska.")


NO_RUN_TEXT = "Brak minut pracy w zakresie"

# --- ocena stanu (etap 5, D11): słowniki i progi wspólne dla „Pompy” i „Alarmów” ---------------------------------------------
# Zasada 8: „szacowana liczba dni do przekroczenia progu” z przedziałem, „odchylenie od stanu zdrowego” – nigdy „awaria za …”.

SEVERITY_PL = {"info": "Informacja", "warning": "Ostrzeżenie", "alarm": "Alarm", "critical": "Alarm krytyczny"}
SEVERITY_RANK = {"info": 1, "warning": 2, "alarm": 3, "critical": 4}
KIND_PL = {"vibration": "Drgania łożyska", "temperature": "Temperatura łożyska", "trend": "Trend drgań do progu",
           "anomaly": "Odchylenie od stanu zdrowego (IF)", "model_unavailable": "Model IF niedostępny", "plc_offline": "PLC offline",
           "meter_errors": "Błędy licznika", "idle_waste": "Bieg jałowy w pracy"}
# Powody zamknięcia (events.py `_close`); „below_hysteresis” zależy od rodzaju i parametrów configu – close_reason_sql().
CLOSE_PL = {"below_hysteresis": "poniżej histerezy zamknięcia", "threshold_exceeded": "próg przekroczony (prognoza bez sensu)",
            "no_trend": "brak trendu", "back_within_threshold": "wynik IF wrócił w próg", "data_back": "dane wróciły",
            "day_within_limit": "doba w normie", "work_resumed": "praca wznowiona", "model_trained": "model nauczony",
            "reason_changed": "zmiana przyczyny"}
TREND_REASON_PL = {"slope": "drgania nie rosną", "too_few_days": "za mało dób pracy", "weak_fit": "słabe dopasowanie"}
UNIT_PL = {"d": "dni", "min": "min", "mm/s": "mm/s", "°C": "°C", "%": "%"}       # „share” (ułamek doby) – ×100 i „%”
# k6b V3: krótko, żeby kolumna „Źródło” się nie ucinała; znaczenie „przebiegu wstecznego” w panelu „Jak czytać”
SOURCE_SQL = "CASE e.source WHEN 'replay' THEN 'przebieg wsteczny' ELSE 'na żywo' END"
DATA_SUFFIX = " (dane)"            # K6-U3: poziom zdarzenia toru danych – fioletowy, nigdy czerwony (jak „brak danych” w etapie 4)
DATA_COLOR = "purple"
LEVEL_COLORS = {"Alarm krytyczny": "red", "Alarm": "orange", "Ostrzeżenie": "yellow", "Informacja": "blue"}


def forecast_note(cond: dict) -> str:
    return (f"Szacowana liczba dni (kalendarzowych) do przekroczenia progu – z dopasowania ln(mediana doby drgań) do "
            f"{cond['window_days']} dób pracy, z przedziałem {pl_number(cond['interval'] * 100)} % (bootstrap reszt, co najmniej "
            f"± max({pl_number(cond['min_interval_ratio'] * 100)} %, {pl_number(cond['min_interval_days'])} doba)). Liczba dni od środka "
            "doby obliczenia (ostatnia zakończona doba). To szacunek z trendu, nie zapowiedź uszkodzenia.")


def if_note(cond: dict) -> str:
    return (f"Isolation Forest uczony na {cond['train_days']} dobach po montażu łożyska (stan zdrowy). Potwierdza dryf wielu cech "
            "naraz, ale nie wyprzedza progów i nie ekstrapoluje zmiany jednej cechy (K3R-U3) – o przekroczeniu progu mówią drgania i trend.")


def levels_text(cond: dict) -> str:
    """Poziomy D6 z parametrami z configu (opis „Stanu oceny” i panelu „Jak czytać”)."""
    return (f"Informacja – odchylenie od stanu zdrowego (Isolation Forest) przez co najmniej {pl_number(cond['info_after_min'])} min "
            f"pracy; Ostrzeżenie – drgania ≥ {pl_number(cond['vib_warn'])} mm/s (mediana {cond['median_window_min']} min pracy), "
            f"temperatura łożyska ≥ {pl_number(cond['temp_warn'])} °C albo górna granica szacowanej liczby dni ≤ "
            f"{pl_number(cond['warn_days'])}; Alarm – dolna granica szacowanej liczby dni do przekroczenia progu ≤ "
            f"{pl_number(cond['alarm_days'])}; Alarm krytyczny – drgania ≥ {pl_number(cond['vib_crit'])} mm/s albo temperatura ≥ "
            f"{pl_number(cond['temp_crit'])} °C")


def close_reason_sql(cond: dict, default: str) -> str:
    """Powód zamknięcia po polsku; „below_hysteresis” – inny dla trendu (granice dni przez N obliczeń dobowych, K0-U2) niż dla
    progów (wartość < ratio × próg ostrzeżenia przez N min pracy) – review k6, pkt 3."""
    trend = (f"przedział dni powyżej progów zamknięcia (dolna > {pl_number(cond['close_alarm_days'])}, górna > "
             f"{pl_number(cond['close_warn_days'])}) przez {cond['close_after_runs']} doby")
    level = (f"poniżej {pl_number(cond['close_ratio'] * 100)} % progu przez {pl_number(cond['close_after_min'])} min pracy")
    reason = "(e.details ->> 'close_reason')"
    return (f"CASE WHEN {reason} = 'below_hysteresis' AND e.kind = 'trend' THEN '{trend}' "
            f"WHEN {reason} = 'below_hysteresis' THEN '{level}' ELSE {case_sql(reason, CLOSE_PL, default)} END")


def case_sql(expr: str, mapping: dict[str, str], default: str | None = None) -> str:
    whens = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in mapping.items())
    return f"CASE {expr} {whens} ELSE {default or expr} END"


def level_sql(severity: str, category: str) -> str:
    """Poziom po polsku; zdarzenia toru danych z dopiskiem „(dane)” (kolor inny niż maszyna, K6-U3)."""
    return f"({case_sql(severity, SEVERITY_PL)} || CASE WHEN {category} = 'data' THEN '{DATA_SUFFIX}' ELSE '' END)"


def num_sql(expr: str, decimals: int = 2) -> str:
    """Liczba z przecinkiem dziesiętnym (polski zapis), bez zer na końcu."""
    return (f"replace(trim(trailing '.' FROM trim(trailing '0' FROM round(({expr})::numeric, {decimals})::text)), '.', ',')")


def with_unit_sql(e: str, number: str) -> str:
    """Liczba z jednostką zdarzenia; `share` (ułamek doby, błędy licznika) jako procent; bez jednostki – bez spacji na końcu."""
    unit = case_sql(f"{e}.unit", UNIT_PL)
    return (f"CASE WHEN {e}.unit = 'share' THEN {num_sql(f'100 * ({number})')} || ' %' "
            f"ELSE concat_ws(' ', {num_sql(number)}, {unit}) END")


def value_sql(e: str, value: str) -> str:
    """Wartość zdarzenia z jednostką; dla IF – odchylenie = próg − wynik (0 = próg modelu, > 0 = poza progiem); dla trendu –
    szacowana liczba dni (najmniejsza w trakcie zdarzenia)."""
    return (f"CASE WHEN {value} IS NULL THEN NULL WHEN {e}.kind = 'anomaly' THEN {num_sql(f'{e}.threshold - ({value})', 3)} || ' (odchylenie)' "
            f"ELSE {with_unit_sql(e, value)} END")


def threshold_sql(e: str) -> str:
    """Próg najwyższego poziomu; trend – której granicy przedziału dotyczy (review k6, pkt 6: wynik 15,3 dnia przy Alarmie)."""
    days = num_sql(f"{e}.threshold")
    return (f"CASE WHEN {e}.threshold IS NULL THEN NULL WHEN {e}.kind = 'anomaly' THEN '0 (próg modelu)' "
            f"WHEN {e}.kind = 'trend' THEN CASE WHEN {e}.severity = 'warning' THEN 'górna granica ≤ ' ELSE 'dolna granica ≤ ' END "
            f"|| {days} || ' dni' ELSE {with_unit_sql(e, f'{e}.threshold')} END")


def duration_sql(seconds: str) -> str:
    s = f"greatest(0, ({seconds}))::bigint"
    return (f"(CASE WHEN {s} >= 86400 THEN ({s} / 86400) || ' d ' ELSE '' END || (({s} % 86400) / 3600) || ' h ' "
            f"|| lpad((({s} % 3600) / 60)::text, 2, '0') || ' min')")


def level_mappings() -> list[dict]:
    """Kolor komórki „Poziom”: najpierw dane (fioletowy), potem poziomy maszyny od najwyższego."""
    items = [(".*" + DATA_SUFFIX.replace("(", "\\(").replace(")", "\\)") + "$", DATA_COLOR)]
    items += [(f"^{text}.*", color) for text, color in LEVEL_COLORS.items()]
    items += [("^Bez otwartych zdarzeń.*", "green"), ("^Poniżej progów.*", "green"), ("^Próg .* przekroczony.*", "red")]
    return [{"type": "regex", "options": {"pattern": p, "result": {"color": c, "index": i}}} for i, (p, c) in enumerate(items)]


def pump_condition(devices: list[dict]) -> dict:
    """Parametry oceny stanu pompy z blokiem `condition` (config/devices.yaml, D1–D7) – progi, teksty i zapytania „Pompy”
    i „Alarmów” (zasada 3). Pulpit jest generowany statycznie, więc bierze PIERWSZĄ pompę z blokiem `condition` (dziś jedyną);
    przy kilku pompach o różnych progach (etap 7) – progi z bazy (`events.threshold`) albo pulpit na pompę."""
    for dev in devices:
        cond = dev.get("condition")
        if dev.get("kind") == "pump" and cond:
            trend, ev, an, ev_cfg = cond["trend"], cond["evaluation"], cond["anomaly"], cond["events"]
            return {"vib_warn": float(cond["vibration"]["warn_mm_s"]), "vib_crit": float(cond["vibration"]["crit_mm_s"]),
                    "temp_warn": float(cond["temperature"]["warn_c"]), "temp_crit": float(cond["temperature"]["crit_c"]),
                    "norm": str(cond.get("norm", "")), "alarm_days": float(trend["alarm_lower_days"]),
                    "warn_days": float(trend["warn_upper_days"]), "interval": float(trend["interval"]),
                    "window_days": int(trend["window_days"]), "min_eval_minutes": int(trend["min_eval_minutes"]),
                    "min_interval_ratio": float(trend["min_interval_ratio"]), "min_interval_days": float(trend["min_interval_days"]),
                    "close_alarm_days": float(trend["close_alarm_lower_days"]), "close_warn_days": float(trend["close_warn_upper_days"]),
                    "close_after_runs": int(trend["close_after_runs"]), "median_window_min": int(ev["median_window_min"]),
                    "train_days": int(an["train_days"]), "info_after_min": float(an["info_after_min"]),
                    "close_ratio": float(ev_cfg["close_ratio"]), "close_after_min": float(ev_cfg["close_after_min"])}
    raise ValueError("brak pompy z blokiem condition w config/devices.yaml")


def pl_number(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def threshold_lines(warn: float, crit: float) -> list[dict]:
    return [{"color": "green", "value": None}, {"color": "yellow", "value": warn}, {"color": "red", "value": crit}]


def with_threshold_lines(panel: dict, warn: float, crit: float) -> dict:
    """Linie progów ostrzeżenia (żółta) i alarmu krytycznego (czerwona), przerywane; seria danych w swoim kolorze."""
    defaults = panel["fieldConfig"]["defaults"]
    defaults["thresholds"] = {"mode": "absolute", "steps": threshold_lines(warn, crit)}
    defaults.setdefault("custom", {})["thresholdsStyle"] = {"mode": "dashed"}
    soft = defaults["custom"].get("axisSoftMax")
    defaults["custom"]["axisSoftMax"] = max(soft or 0, nice_ceil(crit * 1.1))     # czerwona linia zawsze widoczna
    return panel


# Umowa dat (review k6, pkt 4): x = 0 to ŚRODEK doby obliczenia (12:00 lokalnie) – mediana doby opisuje całą dobę; 1.12 + 12,9
# dnia = 14.12 (jak w raportach k3/k5).
NOON = "(t.local_day::timestamp + interval '12 hours')"


def ms_sql(ts: str) -> str:
    return f"(extract(epoch FROM {ts}) * 1000)::float8"


def days_axis_sql(inner: str, n_values: int) -> str:
    """E5-k7a S2/S4: oś X z danych – dwa wiersze bez wartości na początku i końcu okna {TREND_DAYS} dni od teraz rozpinają oś
    niezależnie od zakresu pulpitu (`timeFrom` Grafana pomija przy zakresie bezwzględnym, np. po zaznaczeniu fragmentu – zrzut 04)."""
    nulls = ", NULL" * n_values
    return (f"SELECT * FROM ({inner}) q UNION ALL SELECT {ms_sql(TREND_MARKER)}{nulls} "
            f"UNION ALL SELECT {ms_sql('now()')}{nulls} ORDER BY 1")


def on_data_axis(panel: dict) -> dict:
    """Panel czasowy -> panel „trend” z osią X z pola „Data” (ms), jak „Trend drgań do progu”. Lekcja k6b V1: w panelu „trend”
    pole X bierze min/max i axisSoft* z `defaults` (miękkie minimum 0 = 1.01.1970), więc granice osi wartości idą do nadpisań
    serii wartości, a `defaults` zostają bez nich. Bez `timeFrom` – zakres osi wyznaczają dane."""
    defaults = panel["fieldConfig"]["defaults"]
    custom = defaults.get("custom", {})
    limits = [{"id": k, "value": defaults.pop(k)} for k in ("min", "max") if k in defaults]
    limits += [{"id": f"custom.{k}", "value": custom.pop(k)} for k in ("axisSoftMin", "axisSoftMax") if k in custom]
    names = [n for n in re.findall(r'AS "([^"]+)"', panel["targets"][0]["rawSql"]) if n != "Data"]
    overrides = {o["matcher"]["options"]: o for o in panel["fieldConfig"]["overrides"] if o["matcher"]["id"] == "byName"}
    for name in names:
        o = overrides.get(name)
        if o is None:
            o = {"matcher": {"id": "byName", "options": name}, "properties": []}
            panel["fieldConfig"]["overrides"].append(o)
        own = {prop["id"] for prop in o["properties"]}
        o["properties"] += [lim for lim in limits if lim["id"] not in own]          # nadpisanie serii ma pierwszeństwo
    panel["fieldConfig"]["overrides"].insert(0, {"matcher": {"id": "byName", "options": "Data"},
                                                 "properties": [{"id": "unit", "value": "time: DD.MM"}]})
    panel["type"] = "trend"
    panel["options"]["xField"] = "Data"
    for t in panel["targets"]:
        t["format"] = "table"
    panel.pop("timeFrom", None)
    panel.pop("hideTimeOverride", None)
    return panel


LAST_TRANSITION_AT = "(o.details -> 'transitions' -> -1 ->> 'at')::timestamptz"


def level_since_sql() -> str:
    """E5-k7a S1: od kiedy trwa OBECNY poziom – ostatnie przejście w `details.transitions` (eskalacja w tym samym zdarzeniu,
    K0-U1), a w nawiasie początek zdarzenia. Rodzaje dobowe (`opened_day`: trend, błędy licznika) – chwila przejścia to koniec
    doby lokalnej obliczenia, więc doba = data lokalna (chwila − 1 s); dla pierwszego przejścia daje to `opened_day`."""
    day = lambda ts: f"to_char((({ts}) AT TIME ZONE '{TZ}' - interval '1 second')::date, 'DD.MM.YYYY')"   # noqa: E731
    minute = lambda ts: f"to_char(({ts}) AT TIME ZONE '{TZ}', 'DD.MM.YYYY HH24:MI')"                  # noqa: E731
    opened_day = "to_char((o.details ->> 'opened_day')::date, 'DD.MM.YYYY')"
    # jsonb_typeof: także JSON-owe null w `transitions` (przegląd k7a, drobne 3) – wtedy tekst jak przy jednym przejściu;
    # zagnieżdżony CASE, bo AND w SQL nie gwarantuje kolejności obliczeń
    return ("CASE WHEN CASE WHEN jsonb_typeof(o.details -> 'transitions') = 'array' "
            "THEN jsonb_array_length(o.details -> 'transitions') ELSE 0 END > 1 THEN "
            f"CASE WHEN o.details ? 'opened_day' THEN ' od doby ' || {day(LAST_TRANSITION_AT)} || ' (zdarzenie od doby ' || {opened_day} || ')' "
            f"ELSE ' od ' || {minute(LAST_TRANSITION_AT)} || ' (zdarzenie od ' || {minute('o.opened_at')} || ')' END "
            f"WHEN o.details ? 'opened_day' THEN ' (od doby ' || {opened_day} || ')' "
            f"ELSE ' (od ' || {minute('o.opened_at')} || ')' END")


def trend_status_sql(cond: dict) -> str:
    """Kafelek „Szacowana liczba dni”: ostatnia doba trend_daily; poziom tej DOBY wg D6 (dolna ≤ alarm, górna ≤ ostrzeżenie) –
    zdarzenie ma histerezę, więc jego poziom pokazuje „Stan oceny” (review k6, pkt 5); po przekroczeniu progu – tekst
    o przekroczeniu i odnośnik do Alarmu krytycznego (K6-U1)."""
    day = "to_char(t.local_day, 'DD.MM.YYYY')"
    at = lambda days: f"to_char({NOON} + ({days}) * interval '1 day', 'DD.MM')"   # noqa: E731
    bounds = (f"CASE WHEN t.days_upper = 'Infinity' THEN 'co najmniej ' || {num_sql('t.days_lower', 1)} || ', przedział otwarty z góry' "
              f"ELSE 'od ' || {num_sql('t.days_lower', 1)} || ' do ' || {num_sql('t.days_upper', 1)} END")
    dates = (f"CASE WHEN t.days_upper = 'Infinity' THEN 'najwcześniej ' || {at('t.days_lower')} "
             f"ELSE {at('t.days_lower')} || '–' || {at('t.days_upper')} END")
    reason = case_sql("t.reason", TREND_REASON_PL)
    return (
        "WITH t AS (SELECT * FROM trend_daily WHERE device_id = '$pump' AND metric = 'vibration' ORDER BY local_day DESC LIMIT 1) "
        "SELECT now() AS time, coalesce((SELECT CASE "
        f"WHEN t.status = 'target_reached' THEN 'Próg ' || {num_sql('t.target')} || ' mm/s przekroczony (mediana doby ' || {day} "
        "|| ') – prognoza do progu nie ma już sensu; zob. Alarm krytyczny z drgań na pulpicie „Alarmy”' "
        f"WHEN t.status = 'no_trend' THEN 'Brak trendu (' || {reason} || '), doba ' || {day} "
        f"ELSE CASE WHEN t.days_lower <= {cond['alarm_days']} THEN 'Alarm' "
        f"WHEN t.days_upper <= {cond['warn_days']} THEN 'Ostrzeżenie' ELSE 'Poniżej progów' END || ' (poziom doby): ' "
        f"|| {num_sql('t.days_to_target', 1)} || ' dni (' || {bounds} || ') – ok. ' "
        f"|| {at('t.days_to_target')} || ' (' || {dates} || ')' "
        "|| CASE WHEN t.interval_floor_applied THEN '; przedział poszerzony do minimum' ELSE '' END "
        "|| CASE WHEN t.interval_clamped THEN '; przedział domknięty do wyniku' ELSE '' END "
        f"|| '; stan na ' || {day} END FROM t), 'Brak obliczeń trendu') AS \"Status\"")


FORECAST_MAX_DAYS = 60            # oś prognozy najwyżej 60 dni naprzód (review k6, pkt 10: 14 dób historii nie znika)


def trend_forecast_sql(cond: dict) -> str:
    """Wykres „Trend drgań do progu” (oś liczbowa – data w ms, także przyszłość): mediany dób pracy z okna dopasowania, dopasowanie
    ostatniej doby przedłużone do progu i pas 80 % – dwie krzywe wykładnicze z tego samego punktu (wartość dopasowania w dobie
    obliczenia), które osiągają próg w dniu dolnej i górnej granicy (review k6, pyt. 2); odcinek na progu = przedział daty."""
    ok = "t.status = 'ok' AND t.fitted > 0 AND t.fitted < t.target"
    up = "CASE WHEN t.days_upper < 'Infinity' THEN t.days_upper END"
    last = f"greatest(t.days_to_target, coalesce({up}, t.days_to_target))"
    curve = lambda days: (f"CASE WHEN {ok} AND {days} > 0 AND p.x >= 0 AND p.x <= {days} "             # noqa: E731
                          f"THEN t.fitted * exp(ln(t.target / t.fitted) / ({days}) * p.x) END")
    return (
        "WITH t AS (SELECT * FROM trend_daily WHERE device_id = '$pump' AND metric = 'vibration' ORDER BY local_day DESC LIMIT 1), "
        "p AS (SELECT k::float8 AS x FROM t, generate_series(coalesce(t.window_from - t.local_day, -14), 0) k "
        f"UNION SELECT k / 4.0 FROM t, generate_series(1, CASE WHEN {ok} THEN floor(4 * least({last}, 365))::int ELSE 0 END) k "
        f"UNION SELECT t.days_to_target FROM t WHERE {ok} UNION SELECT t.days_lower FROM t WHERE {ok} "
        f"UNION SELECT {up} FROM t WHERE {ok} AND {up} IS NOT NULL) "
        f"SELECT (extract(epoch FROM ({NOON} + p.x * interval '1 day') AT TIME ZONE '{TZ}') * 1000)::float8 AS \"Data\", "
        "m.day_median AS \"Mediana doby (praca)\", "
        f"CASE WHEN {ok} AND p.x <= t.days_to_target THEN t.fitted * exp(t.slope_per_day * p.x) END AS \"Dopasowanie i prognoza\", "
        f"{curve('t.days_lower')} AS \"Pas 80 % – dolna granica dni\", {curve(up)} AS \"Pas 80 % – górna granica dni\", "
        f"CASE WHEN {ok} AND p.x >= t.days_lower AND p.x <= coalesce({up}, t.days_lower) THEN t.target END "
        "AS \"Przedział daty przekroczenia (80 %)\" "
        "FROM p CROSS JOIN t LEFT JOIN trend_daily m ON m.device_id = t.device_id AND m.metric = 'vibration' "
        "AND p.x <= 0 AND p.x = floor(p.x) AND m.local_day = t.local_day + p.x::int "
        f"AND m.eval_minutes >= {cond['min_eval_minutes']} AND m.day_median > 0 "          # tylko doby z dopasowania (trend.py)
        f"WHERE p.x <= {FORECAST_MAX_DAYS} ORDER BY 1")


def add_condition_panels(d: Dash, cond: dict) -> None:
    """„Pompa”: trend drgań do progu z prognozą i pasem, historia szacowanej liczby dni, odchylenie od stanu zdrowego (D11)."""
    crit = pl_number(cond["vib_crit"])
    pct = f"{cond['interval'] * 100:g} %"
    # k6b V1: oś Y (0 … próg + 10 %) tylko na seriach wartości – w `defaults` działała też na polu X „Data” (oś liczbowa
    # w panelu „trend” bierze min/max i axisSoftMin/Max pola X), a miękkie minimum 0 ms = 1.01.1970 ściskało wykres do kreski.
    y_axis = [{"id": "custom.axisSoftMin", "value": 0}, {"id": "custom.axisSoftMax", "value": nice_ceil(cond["vib_crit"] * 1.1)}]
    forecast = _panel(
        "trend", f"Trend drgań do progu {crit} mm/s – prognoza z ostatniej doby",
        forecast_note(cond) + f" Punkty: mediana doby z minut do oceny (doby pracy okna dopasowania). Linia: dopasowanie ostatniej doby przedłużone do "
        f"progu {crit} mm/s. **Pas {pct}: z przedziału szacowanej liczby dni, nie z rozrzutu pomiarów** – dwie krzywe z tego samego "
        f"punktu dochodzą do progu w dniu dolnej i górnej granicy; gruby odcinek na linii {crit} mm/s = przedział daty przekroczenia "
        "(przy otwartej górnej granicy tylko dolna krzywa). Oś: daty (także przyszłe, najwyżej " + str(FORECAST_MAX_DAYS) + " dni), "
        "niezależnie od zakresu pulpitu.",
        [target(trend_forecast_sql(cond), "table")], unit="suffix: mm/s", decimals=2,
        thresholds=threshold_lines(cond["vib_warn"], cond["vib_crit"]),
        custom={"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": True, "drawStyle": "line",
                "thresholdsStyle": {"mode": "dashed"}},
        options={"xField": "Data", "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "multi", "sort": "none"}},
        overrides=[
            {"matcher": {"id": "byName", "options": "Data"}, "properties": [{"id": "unit", "value": "time: DD.MM"}]},
            {"matcher": {"id": "byName", "options": "Mediana doby (praca)"}, "properties": [
                {"id": "custom.showPoints", "value": "always"}, {"id": "custom.pointSize", "value": 7},
                {"id": "custom.lineWidth", "value": 0}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "blue"}}, *y_axis]},
            {"matcher": {"id": "byName", "options": "Dopasowanie i prognoza"}, "properties": [
                {"id": "color", "value": {"mode": "fixed", "fixedColor": "text"}}, *y_axis]},
            {"matcher": {"id": "byName", "options": "Pas 80 % – dolna granica dni"}, "properties": [
                {"id": "custom.fillBelowTo", "value": "Pas 80 % – górna granica dni"}, {"id": "custom.fillOpacity", "value": 20},
                {"id": "custom.lineWidth", "value": 1}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}, *y_axis]},
            {"matcher": {"id": "byName", "options": "Pas 80 % – górna granica dni"}, "properties": [
                {"id": "custom.lineWidth", "value": 1}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}, *y_axis]},
            {"matcher": {"id": "byName", "options": "Przedział daty przekroczenia (80 %)"}, "properties": [
                {"id": "custom.lineWidth", "value": 6}, {"id": "custom.showPoints", "value": "always"},
                {"id": "custom.pointSize", "value": 10}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}, *y_axis]}])
    d.add(forecast, 14, 10, new_row=True)
    days = timeseries(
        f"Szacowana liczba dni do przekroczenia progu {crit} mm/s – historia",
        f"Dla każdej doby: szacowana liczba dni (linia) i przedział {pct} (pas). Linie: {pl_number(cond['warn_days'])} dni – "
        f"Ostrzeżenie, gdy górna granica jest niżej; {pl_number(cond['alarm_days'])} dni – Alarm, gdy dolna granica jest niżej (D6). "
        f"Oś przycięta do 60 dni; doby bez trendu (np. drgania nie rosły) są puste. Oś {TREND_DAYS} dni od teraz, niezależnie od "
        "zakresu pulpitu (także po zaznaczeniu fragmentu), jak trend drgań.",
        [target(days_axis_sql("SELECT " + ms_sql(f"(local_day::timestamp AT TIME ZONE '{TZ}')") + " AS \"Data\", "
                              "days_to_target AS \"Szacowana liczba dni\", days_lower AS \"Dolna granica\", "
                              "CASE WHEN days_upper < 'Infinity' THEN days_upper END AS \"Górna granica\" "
                              f"FROM trend_daily WHERE device_id = '$pump' AND metric = 'vibration' AND local_day >= ({TREND_MARKER})::date", 3),
                "table")],
        unit="suffix: dni", span_ms=3 * 86400000, decimals=1, min_=0, max_=60,
        thresholds=[{"color": "transparent", "value": None}, {"color": "orange", "value": cond["alarm_days"]},
                    {"color": "yellow", "value": cond["warn_days"]}],                    # Alarm pomarańczowy, Ostrzeżenie żółte
        overrides=[{"matcher": {"id": "byName", "options": "Górna granica"}, "properties": [
                        {"id": "custom.fillBelowTo", "value": "Dolna granica"}, {"id": "custom.fillOpacity", "value": 20},
                        {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}]},
                   {"matcher": {"id": "byName", "options": "Dolna granica"}, "properties": [
                        {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}]},
                   {"matcher": {"id": "byName", "options": "Szacowana liczba dni"}, "properties": [
                        {"id": "custom.lineWidth", "value": 2}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "text"}}]}])
    days["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] = {"mode": "dashed"}
    d.add(on_data_axis(days), 10, 10)
    deviation = timeseries(
        "Odchylenie od stanu zdrowego (Isolation Forest)",
        "Odchylenie = próg modelu − wynik Isolation Forest dla minuty do oceny (bez jednostki): 0 = próg, powyżej 0 = minuta poza "
        "stanem zdrowym; średnia w kroku wykresu; postoje (brak minut do oceny) przerywają linię. Słupki (prawa oś): odsetek "
        "minut poza progiem w dobie lokalnej. Pusta siatka = brak minut pracy w zakresie (postój). " + if_note(cond),
        # k6b V4: wyniki IF są tylko dla minut pracy – bez wierszy w postoju linia łączyła koniec zmiany z początkiem następnej.
        # Wypełnienie NULL pustych kroków (Grafana) daje nulle, a spanNulls 2,5 min przerywa linię jak w innych panelach pompy.
        [target(f"SELECT $__timeGroupAlias(bucket, $__interval, NULL), avg(threshold - score) AS \"Odchylenie od stanu zdrowego\" "
                f"FROM anomaly_scores WHERE $__timeFilter(bucket) AND {PUMP} GROUP BY 1 ORDER BY 1"),
         target(f"SELECT time_bucket('1 day', bucket, '{TZ}') AS time, avg(is_outside::int) AS \"Minuty poza progiem (doba)\" "
                f"FROM anomaly_scores WHERE $__timeFilter(bucket) AND {PUMP} GROUP BY 1 ORDER BY 1", ref="B")],
        span_ms=150000, decimals=3,
        thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 0}],
        overrides=[{"matcher": {"id": "byName", "options": "Minuty poza progiem (doba)"}, "properties": [
            COVERAGE_AXIS, {"id": "unit", "value": "percentunit"}, {"id": "min", "value": 0}, {"id": "max", "value": 1},
            {"id": "decimals", "value": 0}, {"id": "custom.drawStyle", "value": "bars"}, {"id": "custom.fillOpacity", "value": 25},
            {"id": "custom.barAlignment", "value": 1}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "purple"}}]}])
    deviation["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] = {"mode": "dashed"}
    d.add(deviation, 24, 8, new_row=True)


def pump() -> Dash:
    scale = pump_scales(DEVICES)
    d = Dash("aip-pompa", "Pompa",
             "Stan pompy z agregatu minutowego pump_1m: drgania, temperatura łożyska, prąd, przepływ, obroty. Ocena stanu (etap 5): "
             "progi drgań i temperatury, szacowana liczba dni do przekroczenia progu drgań z przedziałem, odchylenie od stanu zdrowego "
             "(Isolation Forest); zdarzenia na pulpicie „Alarmy”.", "1m", "now-7d")
    d.variables = [device_variable("pump", "Pompa", "pump")]
    d.links = nav_links()
    banner(d)
    cond = pump_condition(DEVICES)
    d.add(text_stat("Stan oceny",
                    "Najwyższy poziom otwartego zdarzenia maszyny tej pompy (drgania, temperatura, trend do progu, odchylenie od stanu "
                    "zdrowego) i od kiedy ten poziom trwa; gdy zdarzenie wcześniej miało niższy poziom, w nawiasie jego początek (trend – "
                    "doby obliczenia; zdarzenie otwiera się na koniec doby). Szczegóły i historia przejść na pulpicie „Alarmy”. "
                    "Poziomy (D6): " + levels_text(cond) + ".",
                    "WITH o AS (SELECT e.*, " + case_sql("e.severity", {k: str(v) for k, v in SEVERITY_RANK.items()}, "0") + "::int AS rank "
                    "FROM events e WHERE e.device_id = '$pump' AND e.category = 'machine' AND e.closed_at IS NULL) "
                    "SELECT now() AS time, coalesce((SELECT " + case_sql("o.severity", SEVERITY_PL) + " || ': ' || "
                    + case_sql("o.kind", KIND_PL) + " || " + level_since_sql() + " "
                    "|| CASE WHEN (SELECT count(*) FROM o) > 1 THEN '; otwartych zdarzeń: ' || (SELECT count(*) FROM o) ELSE '' END "
                    "FROM o ORDER BY o.rank DESC, o.opened_at LIMIT 1), 'Bez otwartych zdarzeń') AS \"Status\"",
                    level_mappings()), 10, 4, new_row=True)
    d.add(text_stat(f"Szacowana liczba dni do przekroczenia progu {pl_number(cond['vib_crit'])} mm/s",
                    forecast_note(cond) + " W nawiasie przedział i daty. Poziom w tekście to poziom TEJ doby (D6); zdarzenie ma "
                    "histerezę, więc jego poziom pokazuje „Stan oceny”. „Przedział poszerzony do minimum” – rozrzut bootstrapu węższy "
                    "niż minimum; „domknięty do wyniku” – percentyle bootstrapu nie zawierały wyniku dopasowania; „przedział otwarty "
                    "z góry” – część losowań bez wzrostu drgań.",
                    trend_status_sql(cond), level_mappings()), 14, 4)
    d.add(stat("Drgania (ost. godz. pracy)",
               "Średnie drgania RMS [mm/s] z ostatnich 60 minut pracy (w ostatnich 7 dniach). " + RUN_NOTE,
               [target(f"SELECT now() AS time, avg(vibration_avg) AS \"Drgania\" FROM (SELECT vibration_avg FROM pump_1m_calc WHERE {PUMP} "
                       "AND running AND bucket > now() - interval '7 days' ORDER BY bucket DESC LIMIT 60) r", "table")],
               unit="suffix: mm/s", decimals=2, color_mode="none"), 6, 4, new_row=True)
    d.add(stat("Temperatura łożyska teraz",
               "Ostatnia średnia minutowa temperatury łożyska [°C] z ostatnich 10 minut.",
               [target(f"SELECT bucket AS time, bearing_temperature_avg AS \"Temperatura\" FROM pump_1m_calc WHERE {PUMP} "
                       "AND bucket > now() - interval '10 minutes' ORDER BY bucket")],
               unit="celsius", decimals=1, color_mode="none"), 6, 4)
    d.add(stat("Obroty teraz",
               "Ostatnia średnia minutowa obrotów [obr/min] z ostatnich 10 minut (0 = postój).",
               [target(f"SELECT bucket AS time, speed_avg AS \"Obroty\" FROM pump_1m_calc WHERE {PUMP} "
                       "AND bucket > now() - interval '10 minutes' ORDER BY bucket")],
               unit=RPM_UNIT, decimals=0, color_mode="none"), 6, 4)
    d.add(stat("Minuty pracy dziś",
               "Liczba minut pracy od północy (czas lokalny). " + RUN_NOTE,
               [target(f"SELECT now() AS time, count(*) FILTER (WHERE running) AS \"Minuty pracy\" FROM pump_1m_calc WHERE {PUMP} "
                       f"AND bucket >= {LOCAL_MIDNIGHT}", "table")], decimals=0, color_mode="none"), 6, 4)
    trend = timeseries(f"Trend drgań z minut pracy (ostatnie {TREND_DAYS} dni)",
                       f"Średnia dobowa drgań RMS [mm/s] tylko z minut pracy (doba lokalna) i liczba minut pracy w dobie (prawa oś, pokrycie). "
                       f"Oś {TREND_DAYS} dni od teraz, niezależnie od zakresu pulpitu (także po zaznaczeniu fragmentu wykresu). Doby bez pracy (np. niedziele) są puste. "
                       + RUN_NOTE,
                       [target(days_axis_sql("SELECT " + ms_sql(f"time_bucket('1 day', bucket, '{TZ}')") + " AS \"Data\", "
                                             "avg(vibration_avg) AS \"Drgania (średnia doby pracy)\", count(*) AS \"Minuty pracy\" "
                                             f"FROM pump_1m_calc WHERE {PUMP} AND running AND bucket >= {TREND_MARKER} GROUP BY 1", 2),
                               "table")],
                       unit="suffix: mm/s", span_ms=90000000, decimals=2, min_=0,
                       overrides=[{"matcher": {"id": "byName", "options": "Minuty pracy"}, "properties": [
                           COVERAGE_AXIS, {"id": "unit", "value": "none"}, {"id": "custom.drawStyle", "value": "bars"},
                           {"id": "custom.fillOpacity", "value": 25}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "yellow"}}]}])
    trend["fieldConfig"]["defaults"]["custom"]["showPoints"] = "always"
    trend["description"] += f" Linie progów: {pl_number(cond['vib_warn'])} i {pl_number(cond['vib_crit'])} mm/s ({cond['norm']})."
    # E5-k7a S2: oś X z danych (zawsze {TREND_DAYS} dni) zamiast `timeFrom`, który przy zakresie bezwzględnym nie działa (zrzut 04)
    d.add(on_data_axis(with_threshold_lines(trend, cond["vib_warn"], cond["vib_crit"])), 24, 9, new_row=True)
    add_condition_panels(d, cond)
    # W2: bez żadnej minuty pracy w zakresie zapytanie nie zwraca wierszy -> tekst zamiast pustej siatki z samych NULL-i.
    d.add(with_threshold_lines(timeseries("Drgania – minuty pracy",
                     "Drgania RMS [mm/s] w kroku wykresu, średnia tylko z minut pracy; postoje i minuty częściowe są puste (przerwa w linii, nie zero). "
                     f"Bez minut pracy w zakresie: „{NO_RUN_TEXT}”. " + RUN_NOTE,
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), avg(vibration_avg) FILTER (WHERE running) AS \"Drgania (praca)\" "
                             f"FROM pump_1m_calc WHERE $__timeFilter(bucket) AND {PUMP} "
                             f"AND EXISTS (SELECT 1 FROM pump_1m_calc r WHERE $__timeFilter(r.bucket) AND r.{PUMP} AND r.running) "
                             "GROUP BY 1 ORDER BY 1")],
                     unit="suffix: mm/s", span_ms=150000, decimals=2, min_=0, no_value=NO_RUN_TEXT,
                     soft_max=scale.get("vibration")), cond["vib_warn"], cond["vib_crit"]), 12, 8, new_row=True)
    d.add(timeseries("Obroty",
                     "Obroty [obr/min] w kroku wykresu, wszystkie minuty: 0 = postój. Pokazuje, kiedy pompa pracowała.",
                     [target(f"SELECT $__timeGroupAlias(bucket, $__interval), avg(speed_avg) AS \"Obroty\" "
                             f"FROM pump_1m_calc WHERE $__timeFilter(bucket) AND {PUMP} GROUP BY 1 ORDER BY 1")],
                     unit=RPM_UNIT, span_ms=150000, decimals=0, min_=0, soft_max=scale.get("speed")), 12, 8)
    for title, column, unit, desc, soft_max in (
            ("Temperatura łożyska", "bearing_temperature_avg", "celsius", "Temperatura łożyska [°C], średnia w kroku wykresu, wszystkie minuty.", None),
            ("Prąd silnika", "motor_current_avg", "amp", "Prąd silnika [A], średnia w kroku wykresu, wszystkie minuty (0 = postój).",
             scale.get("current")),
            ("Przepływ", "flow_avg", "suffix: m³/h", "Przepływ [m³/h], średnia w kroku wykresu, wszystkie minuty (0 = postój).",
             scale.get("flow"))):
        panel = timeseries(title, desc + " Luki dłuższe niż 2,5 min przerywają linię (brak danych, nie zero).",
                           [target(f"SELECT $__timeGroupAlias(bucket, $__interval), avg({column}) AS \"{title}\" "
                                   f"FROM pump_1m_calc WHERE $__timeFilter(bucket) AND {PUMP} GROUP BY 1 ORDER BY 1")],
                           unit=unit, span_ms=150000, decimals=1, soft_max=soft_max)
        if column == "bearing_temperature_avg":
            panel["description"] += (f" Linie progów: ostrzeżenie {pl_number(cond['temp_warn'])} °C, alarm krytyczny "
                                     f"{pl_number(cond['temp_crit'])} °C (D2).")
            with_threshold_lines(panel, cond["temp_warn"], cond["temp_crit"])
        d.add(panel, 8, 7, new_row=(column == "bearing_temperature_avg"))
    share = timeseries("Udział minut pracy na godzinę",
                       "Część minut każdej godziny, które były minutami pracy (0–100%). " + RUN_NOTE,
                       [target(f"SELECT time_bucket('1 hour', bucket) AS time, avg(running::int) AS \"Udział minut pracy\" "
                               f"FROM pump_1m_calc WHERE $__timeFilter(bucket) AND {PUMP} GROUP BY 1 ORDER BY 1")],
                       unit="percentunit", bars=True, span_ms=9000000, decimals=0, min_=0, max_=1)
    d.add(share, 24, 6, new_row=True)
    return d


# --- 8. Koszty i stany (E4-k5, D15) -------------------------------------------------------------------------------------------
# Źródło: wyniki usługi analytics (energy_state_1m – minuty, energy_daily – doby lokalne, tariffs – odbicie cennika). Doby zawsze
# lokalne (Europe/Warsaw, K5-U2): kafelki i tabele dobowe filtrują po `local_day` (doba 23 / 25 h liczona przez analitykę), panele
# zakresu po `bucket` (wykluczanie chunków, K5-U1). „Dziś” = data lokalna z now(); test podmienia now() na stałą chwilę.

SITE = REPO / "config" / "site.yaml"
COST_UNIT = "suffix: zł"
TODAY = f"(now() AT TIME ZONE '{TZ}')::date"
FROM_DAY = f"($__timeFrom()::timestamptz AT TIME ZONE '{TZ}')::date"
TO_DAY = f"(($__timeTo()::timestamptz - interval '1 microsecond') AT TIME ZONE '{TZ}')::date"
SEL = "device_id IN ($meters)"
S_SEL = "s.device_id IN ($meters)"
# Zakres pulpitu prawostronnie otwarty (review k5): $__timeFilter to BETWEEN – minuta na końcu zakresu liczyłaby się podwójnie
# w zakresach stykających się (np. dwie doby); panel składników i tak używa [od, do).
DAY_TIME = f"(local_day::timestamp AT TIME ZONE '{TZ}')"
OWN_DAYS = 31                     # własny zakres paneli dobowych jakości danych i kosztu na dobę
ERROR_LIMIT_PCT = 1.0             # E2-PLC1 (K0-D3): powyżej 1 % doby wracamy do przewodu
STATE_CODES = {0: ("wyłączona", "blue"), 1: ("bieg jałowy", "yellow"), 2: ("praca", "green"),
               3: ("bieg jałowy – strata", "orange"), 9: ("brak danych", "#8e8e8e")}      # brak danych szary, nie czerwony (D15)
STATE_MAP = [{"type": "value", "options": {str(code): {"text": text, "color": color, "index": i}
                                           for i, (code, (text, color)) in enumerate(STATE_CODES.items())}}]
NET_COST = ("**Koszt zmienny energii netto**: energia × stawki zmienne [zł/kWh] cennika z `config/site.yaml` (energia, dystrybucja "
            "zmienna, opłaty jakościowa, OZE, kogeneracyjna, mocowa), bez opłat stałych i VAT. Doby lokalne (Europe/Warsaw). ")


def site_holidays_until(path: Path = SITE) -> str:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str(raw["calendar"]["holidays_until"])


def meters_variable() -> dict:
    """Wybór liczników (wiele, domyślnie wszystkie); etykieta z dopiskiem SYMULACJA z devices.source (S10)."""
    sql = f"SELECT device_id AS __value, {SIM_LABEL} AS __text FROM devices WHERE kind = 'energy_meter' AND enabled ORDER BY 1"
    return {"type": "query", "name": "meters", "label": "Liczniki", "datasource": DS, "refresh": 1, "sort": 1, "multi": True,
            "includeAll": True, "hide": 0, "query": sql, "definition": sql,
            "current": {"selected": True, "text": ["All"], "value": ["$__all"]}}


def unit_overrides(units: dict[str, str], decimals: dict[str, int] | None = None,
                   widths: dict[str, int] | None = None) -> list[dict]:
    """Jednostki, miejsca po przecinku i stałe szerokości kolumn tabel [px] (K6-U3: ucięte kWh / zł w wąskich tabelach)."""
    out = []
    for name in dict.fromkeys([*units, *(widths or {})]):
        props = [{"id": "unit", "value": units[name]}] if name in units else []
        if decimals and name in decimals:
            props.append({"id": "decimals", "value": decimals[name]})
        if widths and name in widths:
            props.append({"id": "custom.width", "value": widths[name]})
        out.append({"matcher": {"id": "byName", "options": name}, "properties": props})
    return out


def cost_tile_sql(first_day: str, last_day: str) -> str:
    return (f"SELECT now() AS time, sum(cost_zl) AS \"Koszt\", sum(energy_wh) / 1000.0 AS \"Energia\" FROM energy_daily "
            f"WHERE {SEL} AND local_day BETWEEN {first_day} AND {last_day}")


def tariff_status_sql() -> str:
    """Status cennika (D16, K5-U4) – ta sama reguła co ostrzeżenie usługi analytics (`coverage_warnings`): koniec znanych stawek
    składnika (ostatnia wpisana wersja) ≤ dziś + 30 dni (decyzja z review k5: ostrzeżenie od 1.12 dla stawek do 31.12). Wersja `provisional` obowiązująca dziś – stawki tymczasowe w użyciu."""
    return (
        "WITH c AS (SELECT component, min(label) AS label, CASE WHEN bool_or(valid_to IS NULL) THEN NULL ELSE max(valid_to) END AS until "
        "FROM tariffs GROUP BY component), "
        f"t AS (SELECT {TODAY} AS today), "
        "past AS (SELECT string_agg(label, ', ' ORDER BY label) AS labels, min(until) AS until FROM c, t WHERE until < t.today), "
        "near AS (SELECT string_agg(label, ', ' ORDER BY label) AS labels, min(until) AS until FROM c, t "
        "WHERE until >= t.today AND until <= t.today + 30), "
        "prov AS (SELECT string_agg(DISTINCT label, ', ') AS labels, min(valid_from) AS since FROM tariffs, t "
        "WHERE provisional AND valid_from <= t.today AND (valid_to IS NULL OR valid_to >= t.today)) "
        # W5 (review k5): części składane w jeden komunikat (najgorsza na początku – od niej kolor), żeby stawki tymczasowe
        # nie zasłaniały ostrzeżenia o końcu stawek innych składników
        "SELECT now() AS time, CASE WHEN (SELECT count(*) FROM c) = 0 THEN 'Brak cennika w bazie (usługa analytics nie zsynchronizowała tariffs)' "
        "WHEN past.until IS NULL AND prov.since IS NULL AND near.until IS NULL THEN 'Stawki wpisane do ' "
        "|| coalesce((SELECT to_char(min(until), 'DD.MM.YYYY') FROM c), 'bez końca') "
        "ELSE concat_ws('; ', "
        "'Stawki tymczasowe od ' || to_char(past.until + 1, 'DD.MM.YYYY') || ' (' || past.labels "
        "|| ') – ostatnia znana stawka; uzupełnić po decyzji URE i przeliczyć (recompute)', "
        "'Stawki tymczasowe od ' || to_char(prov.since, 'DD.MM.YYYY') || ' (' || prov.labels "
        "|| ') – uzupełnić po decyzji URE i przeliczyć (recompute)', "
        "'Stawki ' || extract(year FROM near.until + 1) || ' niepotwierdzone (' || near.labels "
        "|| ') – uzupełnić po decyzji URE; obecne do ' || to_char(near.until, 'DD.MM.YYYY')) END AS \"Status\" "
        "FROM past, near, prov")


def holidays_status_sql(until: str) -> str:
    day = f"DATE '{until}'"
    shown = f"to_char({day}, 'DD.MM.YYYY')"
    return (f"SELECT now() AS time, CASE WHEN {day} < {TODAY} THEN 'Lista dni wolnych skończyła się ' || {shown} "
            "|| ' – święta liczone jak dni robocze; dopisać kolejny rok w config/site.yaml' "
            f"WHEN {day} <= {TODAY} + 30 THEN 'Lista dni wolnych kończy się ' || {shown} || ' – dopisać kolejny rok w config/site.yaml' "
            f"ELSE 'Dni wolne wpisane do ' || {shown} END AS \"Status\"")


STATUS_MAP = [{"type": "regex", "options": {"pattern": pattern, "result": {"color": color, "index": i}}}
              for i, (pattern, color) in enumerate((("^Stawki tymczasowe.*|^Lista dni wolnych skończyła.*|^Brak cennika.*", "orange"),
                                                    (".*niepotwierdzone.*|^Lista dni wolnych kończy.*", "yellow"),
                                                    ("^Stawki wpisane.*|^Dni wolne wpisane.*", "green")))]


def text_stat(title: str, description: str, sql: str, mappings: list | None = None) -> dict:
    panel = stat(title, description, [target(sql, "table")], color_mode="background", mappings=mappings or STATUS_MAP)
    panel["options"]["reduceOptions"]["fields"] = "/^Status$/"
    panel["options"]["textMode"] = "value"
    panel["fieldConfig"]["defaults"]["color"] = {"mode": "fixed", "fixedColor": "text"}
    return panel


def costs() -> Dash:
    d = Dash("aip-koszty", "Koszty i stany",
             "Koszt zmienny energii netto, stany maszyn, bieg jałowy, pobór poza pracą, moc bazowa, braki danych licznika i status "
             "cennika – z wyników usługi analytics (minuta po minucie, doby lokalne). Domyślnie dziś od północy.", "1m", "now/d")
    d.variables = [meters_variable()]
    d.links = nav_links()
    d.add(_panel("text", "Co pokazuje ten pulpit", "Definicja kosztu i znacznik danych symulowanych.", [],
                 options={"mode": "markdown", "content": NET_COST + SIM_BANNER}), 24, 3, new_row=True)
    fleet_note = ("Suma wybranych liczników (zmienna „Liczniki”); przy „All” to **flota (real + symulacja)** – licznik prawdziwy "
                  "i liczniki symulowane razem. ")
    measured = "Koszt i energia zmierzone (z obecnych próbek): przy brakach danych dolna granica – szacunek z uzupełnieniem w tabeli jakości. "
    tiles = (("Koszt dziś", TODAY, TODAY, "Doba lokalna w toku (od północy czasu lokalnego), aktualizowana co minutę. "),
             ("Koszt wczoraj", f"{TODAY} - 1", f"{TODAY} - 1", "Poprzednia doba lokalna (23, 24 albo 25 h – zmiana czasu). "),
             ("Koszt 7 dób", f"{TODAY} - 6", TODAY, "Ostatnie 7 dób lokalnych łącznie z dzisiejszą (w toku). "),
             ("Koszt w tym miesiącu", f"date_trunc('month', {TODAY})::date", TODAY,
              "Od 1. dnia bieżącego miesiąca (czas lokalny) do teraz. "))
    for i, (title, first, last, note) in enumerate(tiles):
        d.add(stat(title, note + fleet_note + measured + "Niezależne od zakresu pulpitu.",
                   [target(cost_tile_sql(first, last), "table")], color_mode="none", no_value="Brak danych",
                   overrides=unit_overrides({"Koszt": COST_UNIT, "Energia": KWH}, {"Koszt": 2, "Energia": 1})),
              6, 4, new_row=(i == 0))
    d.add(text_stat("Status cennika",
                    "Stawki zmienne z config/site.yaml (tabela tariffs). Żółty: koniec wpisanych stawek w ciągu 30 dni (D16) – uzupełnić "
                    "nowe stawki po decyzji URE. Pomarańczowy: koszt liczony na stawkach tymczasowych (ostatnia znana stawka albo wersja "
                    "oznaczona jako tymczasowa) – po wpisaniu prawdziwych stawek przeliczyć okres (recompute). Ta sama reguła co "
                    "ostrzeżenie w logu usługi analytics.", tariff_status_sql()), 16, 3, new_row=True)
    until = site_holidays_until()
    d.add(text_stat("Kalendarz dni wolnych",
                    "Koniec listy świąt w config/site.yaml (K0-U5). Po tej dacie święta byłyby liczone jak dni robocze (strefy, zmiany, "
                    "opłata mocowa); 30 dni wcześniej – żółty. Data wpisana przy generowaniu pulpitu – po zmianie listy uruchom "
                    "grafana/generate.py (test pilnuje zgodności).", holidays_status_sql(until)), 8, 3)
    # --- rozbicie kosztu w zakresie pulpitu (energy_state_1m, filtr na bucket) ---
    range_note = "Zakres pulpitu (pełne minuty z wyników analityki). "
    base = f"FROM energy_state_1m s WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND {S_SEL}"
    cols = "sum(s.cost_zl) AS \"Koszt\", sum(s.energy_wh) / 1000.0 AS \"Energia\""
    money = unit_overrides({"Koszt": COST_UNIT, "Energia": KWH}, {"Koszt": 2, "Energia": 2})
    d.add(table("Koszt wg urządzeń", range_note + fleet_note + measured,
                [target(f"SELECT {D_LABEL} AS \"Urządzenie\", {cols} FROM energy_state_1m s JOIN devices d USING (device_id) "
                        f"WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND {S_SEL} "
                        f"GROUP BY 1 ORDER BY 2 DESC NULLS LAST", "table")], overrides=money), 8, 7, new_row=True)
    d.add(table("Koszt wg stref", range_note + "Strefy taryfy C22a (szczyt / pozaszczyt) wg godziny i miesiąca, dni wolne całą dobą "
                "pozaszczyt. " + fleet_note,
                [target("SELECT coalesce((SELECT max(t.zone_label) FROM tariffs t WHERE t.zone = g.zone), g.zone) AS \"Strefa\", "
                        f"\"Koszt\", \"Energia\" FROM (SELECT s.zone, {cols} {base} GROUP BY 1) g ORDER BY 2 DESC NULLS LAST",
                        "table")], overrides=money), 8, 7)
    shift_label = ("CASE WHEN s.shift IS NULL THEN 'poza zmianami' WHEN s.time_category = 'break' THEN 'zmiana ' || s.shift || ' – przerwy' "
                   "ELSE 'zmiana ' || s.shift END")
    d.add(table("Koszt wg zmian", range_note + "Zmiany i przerwy z kalendarza zakładu (config/site.yaml); „poza zmianami” – noce, "
                "niedziele i święta. " + fleet_note,
                [target(f"SELECT {shift_label} AS \"Zmiana\", {cols} {base} GROUP BY 1 ORDER BY 1", "table")], overrides=money), 8, 7)
    # K5-U1: odczyt `price_components` (jsonb) z minut miesiąca trwał > 1 s – doby lokalne w całości w zakresie z `energy_daily`
    # (cost_by_component_zl, te same minuty), z minut tylko części dób na brzegach zakresu (dwa skany z filtrem stałym na bucket).
    f, t = "$__timeFrom()::timestamptz", "$__timeTo()::timestamptz"
    full_from = f"((({f} AT TIME ZONE '{TZ}') - interval '1 microsecond')::date + 1)"          # pierwsza doba w całości w zakresie
    full_to = f"(({t} AT TIME ZONE '{TZ}')::date)"                                           # doba po ostatniej pełnej
    fs, te = f"({full_from}::timestamp AT TIME ZONE '{TZ}')", f"({full_to}::timestamp AT TIME ZONE '{TZ}')"
    edge = f"FROM energy_state_1m s WHERE {S_SEL} AND s.energy_wh IS NOT NULL AND s.bucket"
    d.add(table("Koszt wg składników ceny", range_note + "Koszt każdego składnika = energia minuty × jego stawka (zapisana przy minucie); "
                "doby lokalne w całości w zakresie z podsumowań dobowych (te same minuty, szybciej). Suma składników = koszt "
                "całkowity. " + fleet_note,
                [target(f"WITH m AS (SELECT s.price_components AS pc, s.energy_wh {edge} >= {f} AND s.bucket < least({fs}, {t}) "
                        f"UNION ALL SELECT s.price_components, s.energy_wh {edge} >= greatest({te}, {fs}, {f}) AND s.bucket < {t}), "
                        "g AS (SELECT pc, sum(energy_wh) AS wh FROM m GROUP BY 1), "
                        "parts AS (SELECT c.key, g.wh / 1000.0 * c.value::float8 AS cost FROM g, jsonb_each_text(g.pc) c "
                        "UNION ALL SELECT c.key, c.value::float8 FROM energy_daily e, jsonb_each_text(e.cost_by_component_zl) c "
                        f"WHERE e.{SEL} AND e.local_day >= {full_from} AND e.local_day < {full_to}) "
                        "SELECT coalesce((SELECT min(t.label) FROM tariffs t WHERE t.component = parts.key), parts.key) AS \"Składnik\", "
                        "sum(cost) AS \"Koszt\" FROM parts GROUP BY parts.key ORDER BY 2 DESC", "table")],
                overrides=unit_overrides({"Koszt": COST_UNIT}, {"Koszt": 2})), 12, 7, new_row=True)
    daily = timeseries(f"Koszt na dobę (ostatnie {OWN_DAYS} dób)",
                       "Koszt zmienny energii netto każdej doby lokalnej, słupki skumulowane na licznik (doba dzisiejsza w toku). "
                       f"Własny zakres: ostatnie {OWN_DAYS} dób od dziś, niezależnie od zakresu pulpitu. " + fleet_note,
                       [target(f"SELECT {DAY_TIME} AS time, {D_LABEL} AS metric, e.cost_zl AS value "
                               f"FROM energy_daily e JOIN devices d USING (device_id) WHERE e.{SEL} AND e.local_day > {TODAY} - {OWN_DAYS} "
                               "ORDER BY 1")],
                       unit=COST_UNIT, bars=True, span_ms=0, decimals=2, min_=0, time_from=f"{OWN_DAYS}d")
    daily["fieldConfig"]["defaults"]["custom"]["stacking"] = {"mode": "normal", "group": "A"}
    d.add(daily, 12, 7)
    # --- stany ---
    d.add(state_timeline("Stany maszyn",
                         "Stan każdej minuty z progów mocy z config/devices.yaml (sekcja analytics): wyłączona, bieg jałowy, praca; "
                         "„bieg jałowy – strata” = bieg jałowy w czasie pracy w ciągu dłuższym niż próg (D7). „Brak danych” (szary) – "
                         "pokrycie minuty pomiarem poniżej 50 %; przyczynę pokazują adnotacje okien testów i przerw (pomarańczowe znaczniki "
                         "na osi, K0-U7); szary także, gdy analityka nie ma wyników dla minut (luka albo zatrzymana usługa). Zakres pulpitu do 7 dni; przy dłuższym panel jest pusty (jak inne osie stanów) – koszty i stratę pokazują panele dobowe.",
                         [target("WITH s AS (SELECT s.bucket, " + D_AXIS_LABEL + " AS label, CASE WHEN s.state = 'no_data' THEN 9 "
                                 "WHEN s.idle_waste THEN 3 WHEN s.state = 'run' THEN 2 WHEN s.state = 'idle' THEN 1 ELSE 0 END AS code "
                                 "FROM energy_state_1m s JOIN devices d USING (device_id) WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND " + S_SEL + " "
                                 "AND ($__timeTo()::timestamptz - $__timeFrom()::timestamptz) <= interval '7 days'), "
                                 "c AS (SELECT *, lag(code) OVER w AS prev, lag(bucket) OVER w AS prev_bucket, lead(bucket) OVER w AS next_bucket "
                                 "FROM s WINDOW w AS (PARTITION BY label ORDER BY bucket)) "
                                 "SELECT bucket AS time, label AS metric, code AS value FROM c "
                                 "WHERE prev IS DISTINCT FROM code OR bucket - prev_bucket > interval '1 minute' "
                                 # W3 (review k5): luka w wynikach analityki albo ich koniec starszy niż 5 min = „brak danych” (kod 9),
                                 # nie poprzedni stan przeciągnięty przez spanNulls (jak _states, K8-V1)
                                 "UNION ALL SELECT bucket + interval '1 minute', label, 9 FROM c WHERE next_bucket - bucket > interval '1 minute' "
                                 "OR (next_bucket IS NULL AND bucket + interval '1 minute' < least($__timeTo()::timestamptz, now() - interval '5 minutes')) "
                                 # K6-U1 (review k6): punkt KOŃCA każdej serii. W formacie długim inne urządzenia mają w tej chwili null,
                                 # a spanNulls nie przedłuża ostatniej wartości – bez punktu końca trwający przedział (np. praca od 06:00
                                 # do teraz, stały pobór Findera) kończył się na najbliższym wierszu ramki. Wyniki świeże: ostatni stan
                                 # do końca ostatniej policzonej minuty; wyniki stare (W3): „brak danych” do końca zakresu.
                                 "UNION ALL SELECT bucket + interval '1 minute', label, code FROM c WHERE next_bucket IS NULL "
                                 "AND bucket + interval '1 minute' >= least($__timeTo()::timestamptz, now() - interval '5 minutes') "
                                 "UNION ALL SELECT least($__timeTo()::timestamptz, now()), label, 9 FROM c WHERE next_bucket IS NULL "
                                 "AND bucket + interval '1 minute' < least($__timeTo()::timestamptz, now() - interval '5 minutes') "
                                 "ORDER BY 1, 2")],
                         STATE_MAP), 24, 9, new_row=True)
    d.panels[-1]["fieldConfig"]["defaults"]["custom"]["spanNulls"] = True      # format długi: inne urządzenia w tej chwili = null
    # --- bieg jałowy ---
    waste = f"FROM energy_state_1m s WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND {S_SEL} AND s.idle_waste"
    d.add(stat("Strata biegu jałowego",
               "Bieg jałowy w czasie pracy w ciągu dłuższym niż próg urządzenia (D7): godziny, energia i koszt w zakresie pulpitu. "
               + fleet_note,
               # W4 (review k5): po wszystkich minutach zakresu – bez wyników analityki „Brak danych”, nie 0
               [target("SELECT now() AS time, CASE WHEN count(*) > 0 THEN count(*) FILTER (WHERE s.idle_waste) / 60.0 END AS \"Czas\", "
                       "CASE WHEN count(*) > 0 THEN coalesce(sum(s.energy_wh) FILTER (WHERE s.idle_waste), 0) / 1000.0 END AS \"Energia\", "
                       "CASE WHEN count(*) > 0 THEN coalesce(sum(s.cost_zl) FILTER (WHERE s.idle_waste), 0) END AS \"Koszt\" "
                       f"FROM energy_state_1m s WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND {S_SEL}", "table")], color_mode="none", no_value="Brak danych",
               overrides=unit_overrides({"Czas": "suffix: h", "Energia": KWH, "Koszt": COST_UNIT}, {"Czas": 1, "Energia": 2, "Koszt": 2})),
          5, 8, new_row=True)
    d.add(table("Postoje w biegu jałowym (lista)",
                "Każdy ciąg minut „bieg jałowy – strata”: od, do, minuty, energia i koszt (najnowsze na górze, do 500). Ciąg przecięty "
                "granicą zakresu pulpitu jest pokazany tylko w części z zakresu. " + range_note,
                [target("WITH w AS (SELECT s.device_id, s.bucket, s.energy_wh, s.cost_zl, s.bucket - (row_number() OVER "
                        "(PARTITION BY s.device_id ORDER BY s.bucket)) * interval '1 minute' AS grp " + waste + ") "
                        f"SELECT {D_LABEL} AS \"Urządzenie\", min(w.bucket) AS \"Od\", max(w.bucket) + interval '1 minute' AS \"Do\", "
                        "count(*) AS \"Minuty\", sum(w.energy_wh) / 1000.0 AS \"Energia\", sum(w.cost_zl) AS \"Koszt\" "
                        "FROM w JOIN devices d USING (device_id) GROUP BY 1, w.device_id, w.grp ORDER BY 2 DESC LIMIT 500", "table")],
                overrides=unit_overrides({"Energia": KWH, "Koszt": COST_UNIT, "Od": "time:DD.MM HH:mm", "Do": "time:DD.MM HH:mm"},
                                         {"Energia": 3, "Koszt": 2},
                                         {"Urządzenie": 190, "Od": 95, "Do": 95, "Minuty": 60})), 10, 8)
    d.add(table("Strata biegu jałowego na dobę",
                "Doby lokalne zakresu pulpitu (cała doba, także gdy zakres obejmuje jej część), urządzenia ze stratą > 0. Doba w toku – "
                "wartości bieżące.",
                [target(f"SELECT to_char(e.local_day, 'YYYY-MM-DD') AS \"Doba\", {D_LABEL} AS \"Urządzenie\", e.idle_waste_min AS \"Minuty\", "
                        "e.idle_waste_wh / 1000.0 AS \"Energia\", e.idle_waste_zl AS \"Koszt\" FROM energy_daily e JOIN devices d USING (device_id) "
                        f"WHERE e.{SEL} AND e.local_day BETWEEN {FROM_DAY} AND {TO_DAY} AND e.idle_waste_min > 0 ORDER BY 1 DESC, 2",
                        "table")],
                overrides=unit_overrides({"Energia": KWH, "Koszt": COST_UNIT}, {"Energia": 3, "Koszt": 2},
                                         {"Doba": 95, "Urządzenie": 190, "Minuty": 60})), 9, 8)
    # --- poza pracą, moc bazowa ---
    d.add(table("Pobór poza pracą",
                "Doby lokalne zakresu pulpitu, tylko urządzenia pracujące na zmiany (K0-U6). Czuwanie: poza zmianami w stanie „wyłączona” "
                "(zasilacze, sterowanie). Zostawione po zmianie: poza zmianami w biegu jałowym albo pracy. Moc bazowa: mediana mocy minut "
                "poza zmianami (mediana z dób).",
                [target(f"SELECT {D_LABEL} AS \"Urządzenie\", sum(e.off_hours_standby_wh) / 1000.0 AS \"Czuwanie [kWh]\", "
                        "sum(e.off_hours_standby_zl) AS \"Czuwanie [zł]\", sum(e.off_hours_left_on_wh) / 1000.0 AS \"Zostawione [kWh]\", "
                        "sum(e.off_hours_left_on_zl) AS \"Zostawione [zł]\", percentile_cont(0.5) WITHIN GROUP (ORDER BY e.base_power_w) "
                        "AS \"Moc bazowa\" FROM energy_daily e JOIN devices d USING (device_id) "
                        f"WHERE e.{SEL} AND e.local_day BETWEEN {FROM_DAY} AND {TO_DAY} "
                        "AND (e.off_hours_standby_wh IS NOT NULL OR e.off_hours_left_on_wh IS NOT NULL OR e.base_power_w IS NOT NULL) "
                        "GROUP BY 1 ORDER BY 1", "table")],
                overrides=unit_overrides({"Czuwanie [kWh]": KWH, "Zostawione [kWh]": KWH, "Czuwanie [zł]": COST_UNIT,
                                          "Zostawione [zł]": COST_UNIT, "Moc bazowa": "watt"},
                                         {"Czuwanie [kWh]": 2, "Zostawione [kWh]": 2, "Czuwanie [zł]": 2, "Zostawione [zł]": 2,
                                          "Moc bazowa": 0})), 18, 6, new_row=True)
    d.add(stat("Moc bazowa floty",
               "Mediana sumy mocy wybranych liczników w minutach poza zmianami (K0-U6), tylko minuty z danymi (pokrycie ≥ 50 %) ze wszystkich wybranych liczników. "
               "Przy „All” flota łączy licznik prawdziwy i liczniki symulowane (z urządzeniami pracującymi całą dobę, calendar: always). "
               "Suma zawiera urządzenia pracujące cyklicznie całą dobę (calendar: always, z cyklem postój / praca), dlatego mediana zależy "
               "od zakresu – inna dla 24 h, inna dla 7 dni (K6-U2). " + range_note,
               [target(f"WITH b AS (SELECT s.bucket, sum(s.power_avg_w) AS p, count(s.power_avg_w) AS n FROM energy_state_1m s "
                       f"WHERE s.bucket >= $__timeFrom()::timestamptz AND s.bucket < $__timeTo()::timestamptz AND {S_SEL} AND s.time_category = 'off_hours' AND s.state <> 'no_data' GROUP BY 1) "
                       "SELECT now() AS time, percentile_cont(0.5) WITHIN GROUP (ORDER BY p) AS \"Moc bazowa\" FROM b "
                       f"WHERE n = (SELECT count(*) FROM devices WHERE {SEL})", "table")],
               unit="watt", decimals=0, color_mode="none", no_value="Brak minut poza zmianami w zakresie"), 6, 6)
    # --- jakość danych (własny zakres OWN_DAYS dób) ---
    errors = timeseries(f"Błędy licznika prawdziwego na dobę (ostatnie {OWN_DAYS} dób)",
                        "Udział sekund błędu komunikacji PLC–licznik (meter_status ≠ 0, meter_error_s) w dobie lokalnej, liczniki prawdziwe. "
                        f"Czerwona linia {ERROR_LIMIT_PCT:g} %: powyżej – wracamy do diagnozy przewodu RS485 (E2-PLC1, K0-D3). Brak próbek "
                        "z innych przyczyn (PLC, sieć) to luki, nie błędy licznika. "
                        f"Doba w toku liczona do pełnej doby (udział rośnie w ciągu dnia). Własny zakres: ostatnie {OWN_DAYS} dób od dziś.",
                        [target(f"SELECT {DAY_TIME} AS time, {D_LABEL} AS metric, 100.0 * e.meter_error_s / e.day_seconds AS value "
                                f"FROM energy_daily e JOIN devices d USING (device_id) WHERE e.{SEL} AND d.source = 'real' "
                                f"AND e.local_day > {TODAY} - {OWN_DAYS} ORDER BY 1")],
                        unit="percent", bars=True, span_ms=0, decimals=2, min_=0, soft_max=ERROR_LIMIT_PCT * 1.5,
                        thresholds=[{"color": "green", "value": None}, {"color": "red", "value": ERROR_LIMIT_PCT}],
                        time_from=f"{OWN_DAYS}d")
    errors["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] = {"mode": "line"}
    d.add(errors, 12, 8, new_row=True)
    d.add(table(f"Pokrycie i szacunek kosztu (ostatnie {OWN_DAYS} dób)",
                "Na dobę lokalną i licznik: pokrycie doby pomiarem, sekundy błędu licznika i luk, koszt zmierzony (dolna granica) "
                "i z uzupełnieniem (koszt / pokrycie, tylko doba zamknięta z pokryciem ≥ 50 %), stawki tymczasowe. Doba w toku na górze; jej pokrycie liczone do pełnej doby, więc rośnie w ciągu dnia.",
                [target(f"SELECT to_char(e.local_day, 'YYYY-MM-DD') AS \"Doba\", {D_LABEL} AS \"Urządzenie\", e.coverage AS \"Pokrycie\", "
                        "e.meter_error_s AS \"Błędy [s]\", e.gap_s AS \"Luki [s]\", e.cost_zl AS \"Koszt zmierzony\", "
                        "e.cost_estimate_zl AS \"Koszt z uzupełnieniem\", CASE WHEN e.price_provisional THEN 'tak' ELSE '' END AS \"Stawki tymcz.\" "
                        f"FROM energy_daily e JOIN devices d USING (device_id) WHERE e.{SEL} AND e.local_day > {TODAY} - {OWN_DAYS} "
                        "ORDER BY 1 DESC, d.source = 'sim', 2", "table")],
                overrides=unit_overrides({"Pokrycie": "percentunit", "Błędy [s]": "s", "Luki [s]": "s", "Koszt zmierzony": COST_UNIT,
                                          "Koszt z uzupełnieniem": COST_UNIT},
                                         {"Pokrycie": 1, "Błędy [s]": 0, "Luki [s]": 0, "Koszt zmierzony": 2, "Koszt z uzupełnieniem": 2})),
          12, 8)
    # --- cennik ---
    d.add(table("Stawki obowiązujące dziś",
                "Składniki ceny zmiennej na dziś (tabela tariffs z config/site.yaml) ze źródłem. Składnik bez stawki na dziś – ostatnia "
                "znana stawka oznaczona jako tymczasowa (D16).",
                [target("WITH c AS (SELECT component, max(valid_to) AS last_to, bool_or(valid_to IS NULL) AS open FROM tariffs GROUP BY 1) "
                        "SELECT t.label AS \"Składnik\", coalesce(t.zone_label, CASE t.zone WHEN 'all' THEN 'cała doba' ELSE t.zone END) AS \"Strefa\", "
                        "t.rate_zl_kwh AS \"Stawka\", to_char(t.valid_from, 'YYYY-MM-DD') AS \"Od\", coalesce(to_char(t.valid_to, 'YYYY-MM-DD'), '–') "
                        f"AS \"Do\", CASE WHEN t.valid_to < {TODAY} THEN 'tak (ostatnia znana)' WHEN t.provisional THEN 'tak' ELSE '' END "
                        "AS \"Tymczasowa\", t.source AS \"Źródło\" FROM tariffs t JOIN c USING (component) "
                        f"WHERE (t.valid_from <= {TODAY} AND (t.valid_to IS NULL OR t.valid_to >= {TODAY})) "
                        f"OR (NOT c.open AND t.valid_to = c.last_to AND c.last_to < {TODAY}) ORDER BY t.component, t.zone", "table")],
                overrides=unit_overrides({"Stawka": "suffix: zł/kWh"}, {"Stawka": 4})), 24, table_height(8), new_row=True)
    return d


# --- 9. Alarmy (E5-k6, D11) ----------------------------------------------------------------------------------------------------
# Źródło: `events` (usługa analytics, D7, D10). Grafana tylko czyta (bez Grafana Alerting, D8). Otwarte zdarzenia – zawsze,
# niezależnie od zakresu; przejścia i zamknięcia – w zakresie [od, do). Kategoria `data` (tor danych) osobno i nigdy na czerwono.

EV_FROM = "FROM events e JOIN devices d ON d.device_id = e.device_id"
DEV_LABEL = f"d.name || CASE WHEN d.source = 'sim' THEN ' ({SIM_MARK})' ELSE '' END"
EV_RANK = case_sql("e.severity", {k: str(v) for k, v in SEVERITY_RANK.items()}, "0") + "::int"
COND = pump_condition(DEVICES)       # „Alarmy”: teksty z parametrów pompy z configu (zasada 3)
ALARM_TEXT = (
    "**Poziomy (D6, " + COND["norm"] + "):** " + levels_text(COND) + ". Jedno otwarte zdarzenie na urządzenie i rodzaj; wzrost "
    "poziomu w tym samym zdarzeniu (historia przejść), zamknięcie z histerezą.\n\n"
    "**Diagnostyka danych (D10, fioletowa)** – PLC offline, błędy licznika, bieg jałowy w pracy, brak modelu: stan toru danych, "
    "nie maszyny. **Źródło „przebieg wsteczny”** – zdarzenie otwarte z historii przy wdrożeniu oceny stanu, z datą "
    "„jakby wtedy”; „na żywo” – otwarte przez pętlę. Szacowana liczba dni do przekroczenia progu to szacunek z trendu z przedziałem "
    "80 %, nie zapowiedź uszkodzenia; odchylenie od stanu zdrowego potwierdza dryf, nie wyprzedza progów (K3R-U3).")


def open_events_sql(category: str) -> str:
    return (f"SELECT {level_sql('e.severity', 'e.category')} AS \"Poziom\", {DEV_LABEL} AS \"Urządzenie\", "
            f"{case_sql('e.kind', KIND_PL)} AS \"Rodzaj\", e.opened_at AS \"Od\", "
            f"{duration_sql('extract(epoch FROM now() - e.opened_at)')} AS \"Czas trwania\", "
            f"{value_sql('e', 'e.value_worst')} AS \"Najgorsza wartość\", {threshold_sql('e')} AS \"Próg\", "
            f"e.message AS \"Komunikat\", {SOURCE_SQL} AS \"Źródło\" {EV_FROM} "
            f"WHERE e.closed_at IS NULL AND e.category = '{category}' ORDER BY {EV_RANK} DESC, e.opened_at")


def transitions_sql() -> str:
    """Historia: otwarcie i każdy wzrost poziomu (details.transitions) oraz zamknięcia – w zakresie pulpitu [od, do)."""
    at = "(x.t ->> 'at')::timestamptz"
    value = "(x.t ->> 'value')::float8"
    severity = "(x.t ->> 'severity')"
    reason = close_reason_sql(COND, "'bez powodu'")
    # model_unavailable ma puste `transitions` (otwarcie bez przejścia) – wtedy otwarcie z opened_at (review k6, pkt 12)
    trans = ("CASE WHEN jsonb_array_length(coalesce(e.details -> 'transitions', '[]'::jsonb)) > 0 THEN e.details -> 'transitions' "
             "ELSE jsonb_build_array(jsonb_build_object('at', e.opened_at, 'severity', e.severity, 'value', e.value_worst)) END")
    return (f"SELECT {at} AS \"Chwila\", CASE WHEN x.n = 1 THEN 'otwarcie' ELSE 'wzrost poziomu' END AS \"Zmiana\", "
            f"{level_sql(severity, 'e.category')} AS \"Poziom\", "
            f"{DEV_LABEL} AS \"Urządzenie\", {case_sql('e.kind', KIND_PL)} AS \"Rodzaj\", {value_sql('e', value)} AS \"Wartość\", "
            f"{SOURCE_SQL} AS \"Źródło\", e.id AS \"Zdarzenie\" {EV_FROM} "
            f"CROSS JOIN LATERAL jsonb_array_elements({trans}) WITH ORDINALITY AS x(t, n) "
            f"WHERE {at} >= $__timeFrom() AND {at} < $__timeTo() "
            f"UNION ALL SELECT e.closed_at, 'zamknięcie: ' || {reason}, "
            f"{level_sql('e.severity', 'e.category')}, {DEV_LABEL}, {case_sql('e.kind', KIND_PL)}, NULL, {SOURCE_SQL}, e.id {EV_FROM} "
            "WHERE e.closed_at >= $__timeFrom() AND e.closed_at < $__timeTo() ORDER BY 1 DESC, 8 DESC")


def closed_events_sql() -> str:
    reason = close_reason_sql(COND, "'–'")
    return (f"SELECT e.opened_at AS \"Od\", e.closed_at AS \"Do\", "
            f"{duration_sql('extract(epoch FROM e.closed_at - e.opened_at)')} AS \"Czas trwania\", "
            f"{level_sql('e.severity', 'e.category')} AS \"Najwyższy poziom\", {DEV_LABEL} AS \"Urządzenie\", "
            f"{case_sql('e.kind', KIND_PL)} AS \"Rodzaj\", {value_sql('e', 'e.value_worst')} AS \"Najgorsza wartość\", "
            f"{reason} AS \"Powód zamknięcia\", {SOURCE_SQL} AS \"Źródło\" {EV_FROM} "
            "WHERE e.closed_at >= $__timeFrom() AND e.closed_at < $__timeTo() ORDER BY e.closed_at DESC")


def level_column(name: str = "Poziom") -> dict:
    return {"matcher": {"id": "byName", "options": name}, "properties": [
        {"id": "mappings", "value": level_mappings()}, {"id": "custom.cellOptions", "value": {"type": "color-background"}},
        {"id": "custom.width", "value": 150}]}


def count_tile(title: str, description: str, where: str, color: str) -> dict:
    """Kafelek liczby otwartych zdarzeń: 0 – zielony, ≥ 1 – kolor poziomu (k6b V2; kolor z progów ustawia `stat()`, k6c)."""
    return stat(title, description,
                [target(f"SELECT now() AS time, count(*) AS \"Otwarte\" FROM events WHERE closed_at IS NULL AND {where}", "table")],
                decimals=0, color_mode="background", thresholds=[{"color": "green", "value": None}, {"color": color, "value": 1}])


# Rodzaje okien data_windows (migracje 004–020; nowy rodzaj bez tłumaczenia pokazuje się surowo, test pilnuje listy z migracji)
WINDOW_KIND_PL = {"deploy": "wdrożenie", "sim_reset": "wymiana łożyska (symulacja)", "sim_backfill": "wgrywanie historii symulatora",
                  "plc_program_download": "wgranie programu PLC", "ipc_reboot": "restart komputera", "network_outage": "przerwa sieci",
                  "collector_start": "start collectora", "collector_stopped": "collector zatrzymany",
                  "calm_window": "okno pomiaru (spokój)", "mqtt_broker_restart": "restart brokera MQTT",
                  "plc_lan1_unplugged": "odłączony LAN1 PLC (test)", "plc_program_stop": "zatrzymany program PLC (test)",
                  "power_outage": "zanik zasilania", "rs485_break": "przerwa RS485 (test)"}


def time_columns(*names: str) -> list[dict]:
    return [{"matcher": {"id": "byName", "options": n}, "properties": [{"id": "unit", "value": "time: DD.MM.YYYY HH:mm"},
                                                                         {"id": "custom.width", "value": 135}]} for n in names]


def alarms() -> Dash:
    d = Dash("aip-alarmy", "Alarmy",
             "Zdarzenia oceny stanu maszyn i diagnostyki toru danych (etap 5, D6, D7, D10, D11) z usługi analytics: otwarte, "
             "historia przejść poziomów, zamknięte. Grafana tylko czyta tabelę events.", "1m", "now-90d")
    d.links = nav_links()
    banner(d)
    for severity in ("critical", "alarm", "warning", "info"):
        color = LEVEL_COLORS[SEVERITY_PL[severity]]
        d.add(count_tile(f"{SEVERITY_PL[severity]} – otwarte",
                         f"Liczba otwartych zdarzeń maszyny na poziomie „{SEVERITY_PL[severity]}” (niezależnie od zakresu pulpitu); "
                         "0 – zielony, więcej – kolor poziomu.",
                         f"category = 'machine' AND severity = '{severity}'", color), 4, 4, new_row=(severity == "critical"))
    d.add(count_tile("Diagnostyka danych – otwarte",
                     "Otwarte zdarzenia toru danych (PLC offline, błędy licznika, bieg jałowy w pracy, brak modelu) – nie stan maszyny "
                     "(D10); 0 – zielony, więcej – fioletowy.", "category = 'data'", DATA_COLOR), 8, 4)
    # k6b V3: szersze kolumny, w których teksty się ucinały (Rodzaj „Odchylenie od stanu zdrowego (IF)”, Próg „dolna granica ≤ …”)
    widths = {"Urządzenie": 190, "Rodzaj": 270, "Czas trwania": 120, "Najgorsza wartość": 160, "Próg": 190, "Źródło": 150}
    for category, title, desc in (
            ("machine", "Otwarte zdarzenia – maszyna",
             "Otwarte zdarzenia stanu maszyny od najwyższego poziomu (niezależnie od zakresu pulpitu). Odchylenie od stanu zdrowego: "
             "próg modelu − wynik (0 = próg, > 0 = poza progiem); trend: najmniejsza szacowana liczba dni."),
            ("data", "Otwarte zdarzenia – diagnostyka danych",
             "Otwarte zdarzenia toru danych (D10) – fioletowe, bo to nie stan maszyny.")):
        d.add(table(title, desc, [target(open_events_sql(category), "table")],
                    overrides=[level_column(), *time_columns("Od"), *unit_overrides({}, widths=widths)]),
              24, table_height(4 if category == "machine" else 3), new_row=True)
    d.add(table("Historia przejść",
                "Otwarcia, wzrosty poziomu (np. trend: Ostrzeżenie → Alarm) i zamknięcia w zakresie pulpitu, od najnowszych.",
                [target(transitions_sql(), "table")],
                overrides=[level_column(), *time_columns("Chwila"),
                           # „Zmiana” bez stałej szerokości – bierze resztę wiersza (długi powód zamknięcia trendu)
                           *unit_overrides({}, widths={"Urządzenie": 190, "Rodzaj": 270, "Wartość": 160,
                                                       "Źródło": 150, "Zdarzenie": 90})]), 24, table_height(10), new_row=True)
    d.add(table("Zamknięte w zakresie",
                "Zdarzenia zamknięte w zakresie pulpitu: czas trwania, najwyższy osiągnięty poziom, powód zamknięcia.",
                [target(closed_events_sql(), "table")],
                overrides=[level_column("Najwyższy poziom"), *time_columns("Od", "Do"),
                           *unit_overrides({}, widths={"Czas trwania": 120, "Urządzenie": 190, "Rodzaj": 270,
                                                       "Najgorsza wartość": 160, "Źródło": 150})]), 24, table_height(6), new_row=True)
    # E5-k7a (K7-U4): pulpit ma same tabele, więc adnotacje okien (wdrożenia, wymiana łożyska) widać tu w osobnej tabeli
    d.add(table("Okna danych w zakresie",
                "Wdrożenia, przerwy i wymiany łożyska symulatora z tabeli data_windows (te same co adnotacje „Okna testów i przerw” "
                "na wykresach). „Wyłączone z oceny: tak” – minuty okna nie wchodzą do oceny stanu (np. luka restartu przy wymianie "
                "łożyska); minuty po wymianie są oceniane normalnie.",
                [target(f"SELECT start_time AS \"Od\", end_time AS \"Do\", {case_sql('kind', WINDOW_KIND_PL)} AS \"Rodzaj\", "
                        "description AS \"Opis\", CASE WHEN exclude_from_analytics THEN 'tak' ELSE 'nie' END AS \"Wyłączone z oceny\" "
                        "FROM data_windows WHERE start_time < $__timeTo() AND end_time >= $__timeFrom() ORDER BY start_time DESC",
                        "table")],
                overrides=[*time_columns("Od", "Do"), *unit_overrides({}, widths={"Rodzaj": 230, "Wyłączone z oceny": 150})]),
          24, table_height(5), new_row=True)
    d.add(_panel("text", "Jak czytać", "Znaczenie poziomów i oznaczeń (zasada 8).", [],
                 options={"mode": "markdown", "content": ALARM_TEXT}), 24, 6, new_row=True)
    return d


DASHBOARDS = {"przeglad": overview, "na-zywo": live, "jakosc": quality, "energia": energy, "diagnostyka": diagnostics,
              "flota": fleet, "pompa": pump, "koszty": costs, "alarmy": alarms}


# --- Czat AI (E6 k6: D10, O2, U4) -------------------------------------------------------------------------------------------
# Pulpit „Czat AI” = panel tekstowy z <iframe> strony czatu (wymaga GF_PANELS_DISABLE_SANITIZE_HTML=true w Grafanie) i link
# w nagłówku każdego pulpitu. Adres czatu – z config/chat.yaml (web.chat_url / web.profiles.*), adres z przeglądarki
# użytkownika, nigdy nazwa usługi Dockera (U4). Produkcyjna Grafana bez zmian do k8 (plan k0): grafana/dashboards/ czyta
# produkcja (wczytuje zmiany sama po git pull), więc do czasu k8 zestaw z czatem trafia tylko do grafana/dashboards-chat/
# (Grafana na aip-test, profil aip_test). k8: CHAT_IN_PRODUCTION = True → pulpit i linki także w grafana/dashboards/.
CHAT_IN_PRODUCTION = False
CHAT_CONFIG = REPO / "config" / "chat.yaml"
OUT_CHAT = ROOT / "dashboards-chat"
CHAT_PROFILE = "aip_test"
CHAT_UID = "aip-czat"


# Ta sama reguła co chat.config._WEB_URL (test: tests/chat/test_app.py): tylko http(s)://host[:port] – adres trafia do
# <iframe> i do markdown pulpitu, więc nic poza schematem, hostem i portem (review k6 U8).
WEB_URL = re.compile(r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::[0-9]{1,5})?$")


def web_url(value, where: str) -> str:
    if not isinstance(value, str) or not WEB_URL.match(value):
        raise ValueError(f"{where}: oczekiwany adres http(s)://host[:port] bez ścieżki – {value!r}")
    port = value.rsplit(":", 1)[-1]
    if port.isdigit() and not 1 <= int(port) <= 65535:
        raise ValueError(f"{where}: port poza zakresem 1–65535")
    return value


def chat_urls(profile: str | None = None, path: Path = CHAT_CONFIG) -> tuple[str, str]:
    """(grafana_url, chat_url) z config/chat.yaml – produkcja albo profil (web.profiles), sprawdzone regułą WEB_URL."""
    web = (yaml.safe_load(path.read_text(encoding="utf-8")) or {})["web"]
    src = web if profile is None else web["profiles"][profile]
    where = "web" if profile is None else f"web.profiles.{profile}"
    return (web_url(src.get("grafana_url"), f"{where}.grafana_url"), web_url(src.get("chat_url"), f"{where}.chat_url"))


def chat_header_links(chat_url: str) -> list[dict]:
    """Nagłówek pulpitów: „Czat AI” (pulpit z ramką) i „Czat AI (osobne okno)” – strona czatu bezpośrednio (D10)."""
    return [{"type": "link", "title": "Czat AI", "url": f"/d/{CHAT_UID}", "icon": "dashboard", "includeVars": False,
             "keepTime": False, "targetBlank": False, "asDropdown": False},
            {"type": "link", "title": "Czat AI (osobne okno)", "url": f"{chat_url}/", "icon": "external link",
             "includeVars": False, "keepTime": False, "targetBlank": True, "asDropdown": False}]


def chat_frame_html(chat_url: str) -> str:
    return (f'<iframe src="{chat_url}/" title="Czat AI" referrerpolicy="no-referrer" '
            'style="width:100%;height:100%;min-height:640px;border:0;display:block"></iframe>')


class ChatDash(Dash):
    def json(self) -> dict:
        out = super().json()
        out["timepicker"] = {"hidden": True}              # czat ma własny zakres w pytaniu; zakres pulpitu nic nie zmienia
        out["annotations"] = {"list": []}
        return out


def chat_dashboard(chat_url: str) -> Dash:
    d = ChatDash(CHAT_UID, "Czat AI",
                 "Czat AI z danymi zakładu (etap 6, D10): pytania po polsku o energię, koszty, stany maszyn, zdarzenia, pompę i "
                 "jakość danych. Liczby z bazy (narzędzia i sprawdzone zapytania), model tylko wybiera narzędzie. Tylko odczyt.")
    d.links = nav_links() + chat_header_links(chat_url)
    note = (f"**Czat AI** – odpowiedzi z bazy pomiarów; model wybiera tylko narzędzie albo pisze zapytanie sprawdzane przez kod. "
            f"Czat niczego nie zmienia (tylko odczyt). Jeśli ramka niżej jest pusta albo prosi o hasło: otwórz czat raz "
            f"[w osobnym oknie]({chat_url}/), zaloguj się (konto czatu) i odśwież ten pulpit.")
    d.add(_panel("text", "O czacie", "Jak korzystać z czatu i co zrobić, gdy ramka jest pusta.", [],
                 options={"mode": "markdown", "content": note}), 24, 2, new_row=True)
    d.add(_panel("text", "Czat", "Strona usługi chat w ramce (wymaga GF_PANELS_DISABLE_SANITIZE_HTML=true; strona czatu pozwala "
                 "na ramkę tylko w tej Grafanie – nagłówek frame-ancestors).", [],
                 options={"mode": "html", "content": chat_frame_html(chat_url)}), 24, 24, new_row=True)
    return d


def _text(d: Dash) -> str:
    return json.dumps(d.json(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render_set(with_chat: bool, chat_url: str | None = None) -> dict[str, str]:
    out = {}
    for name, build in DASHBOARDS.items():
        d = build()
        if with_chat:
            d.links = [*d.links, *chat_header_links(chat_url)]
        out[name] = _text(d)
    if with_chat:
        out["czat"] = _text(chat_dashboard(chat_url))
    return out


def render() -> dict[str, str]:
    """Pulpity produkcji (grafana/dashboards/)."""
    return render_set(CHAT_IN_PRODUCTION, chat_urls()[1] if CHAT_IN_PRODUCTION else None)


def render_chat() -> dict[str, str]:
    """Zestaw z pulpitem „Czat AI” dla Grafany na aip-test (grafana/dashboards-chat/, profil aip_test)."""
    return render_set(True, chat_urls(CHAT_PROFILE)[1])


def outputs() -> dict[Path, dict[str, str]]:
    out = {OUT: render()}
    if not CHAT_IN_PRODUCTION:
        out[OUT_CHAT] = render_chat()
    return out


def main(argv: list[str]) -> int:
    sets = outputs()
    if "--check" in argv:
        bad = [f"{folder.name}/{n}" for folder, rendered in sets.items() for n, text in rendered.items()
               if not (folder / f"{n}.json").exists() or (folder / f"{n}.json").read_text(encoding="utf-8") != text]
        extra = [f"{folder.name}/{p.name}" for folder, rendered in sets.items() if folder.is_dir()
                 for p in folder.glob("*.json") if p.stem not in rendered]
        if bad or extra:
            print("Pliki różnią się od wyniku generatora:", ", ".join(bad + extra))
            return 1
        print("OK: JSON zgodny z generatorem")
        return 0
    for folder, rendered in sets.items():
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in rendered.items():
            with open(folder / f"{name}.json", "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        print(f"zapisano ({folder.name}):", ", ".join(f"{n}.json" for n in rendered))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
