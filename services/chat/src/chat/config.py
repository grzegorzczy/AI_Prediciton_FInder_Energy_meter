"""Wczytanie i walidacja config/chat.yaml razem z devices.yaml (zasada 3) i site.yaml (strefa czasu).

Każdy błąd = ConfigError z miejscem. Wartości [po pomiarze] mogą być puste (null) – `pending` je wylicza; z require_complete=True
(start usługi na produkcji, k8) pusta wartość jest błędem.
Sprawdzenie bez bazy:  python -m chat.config --check [--strict] [--chat config/chat.yaml] [--devices …] [--site …]
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from . import catalog
from .aliases import AliasIndex
from .errors import CallError, ConfigError

# Wartości ustalane po pomiarze wstępnym (e6-k0-plan.md rozdz. 6) – w repo puste do raportu e6-pomiary-wstepne.md
MEASUREMENT_KEYS = ("llm.models", "llm.default_model", "llm.num_ctx", "llm.num_thread", "llm.keep_alive",
                    "thread.max_exchanges", "response_time_target.p50_s", "response_time_target.p95_s")
TOP_KEYS = {"llm", "thread", "response_time_target", "limits", "quality", "cloud", "aliases", "examples", "link_answers",
            "suggestions", "web"}
LLM_KEYS = {"provider", "ollama_url", "models", "default_model", "num_ctx", "num_thread", "keep_alive", "temperature", "seed",
            "strict_schema"}
LIMIT_KEYS = ("minute_data_days", "daily_data_days", "hourly_csv_days", "raw_measurements_days", "statement_timeout_s",
              "table_rows", "sql_row_limit", "csv_valid_days")
# Wielkości liczników symulatora (services/simulator: samples.METER_METRICS bez stanu licznika; test pilnuje zgodności)
SIM_METER_METRICS = ("active_power", "reactive_power", "voltage", "current", "power_factor")
PUMP_METRICS = tuple(n for n, m in catalog.METRICS.items() if "pump" in m.kinds)
_KEEP_ALIVE = re.compile(r"^-1$|^0$|^\d+(s|m|h)$")
_DIGEST = re.compile(r"^(sha256:)?[0-9a-f]{64}$")          # pełny skrót manifestu (B0: e6-pomiary-b0.md)


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    kind: str                        # energy_meter | pump
    source: str                      # real | sim
    metrics: frozenset[str]          # nazwy z catalog.METRICS

    @property
    def has_energy(self) -> bool:    # K0-D9: pompa nie ma pomiaru energii (T1–T3 → „brak pomiaru energii”)
        return self.kind == "energy_meter"

    def ref(self) -> catalog.DeviceRef:
        return catalog.DeviceRef(self.kind, self.metrics)


@dataclass(frozen=True)
class ChatConfig:
    timezone: ZoneInfo
    devices: dict[str, Device]
    aliases: AliasIndex
    llm: dict
    thread: dict
    response_time_target: dict
    limits: dict
    quality: dict
    cloud: dict
    examples: tuple[dict, ...]       # {question, call} – call po catalog.validate
    pending: tuple[str, ...]         # puste wartości [po pomiarze]
    link_answers: tuple[dict, ...] = ()       # katalog odpowiedzi z odesłaniem do pulpitu (L7, L8, L9) – k4
    suggestions: tuple[str, ...] = ()         # przykładowe pytania (D4 odmowa, D10 przyciski)
    holidays: frozenset[date] = frozenset()   # site.yaml calendar.holidays – typ dnia (L9) w wynikach T1, T3, T5, T11
    web: dict = field(default_factory=dict)   # okno czatu (k6): adresy Grafany i czatu, port, katalog stanu

    def web_urls(self, profile: str | None = None) -> tuple[str, str]:
        """(grafana_url, chat_url) – produkcja albo profil z web.profiles (aip_test). Adresy tylko z configu (U4)."""
        if not profile:
            return self.web["grafana_url"], self.web["chat_url"]
        try:
            p = self.web["profiles"][profile]
        except KeyError:
            raise ConfigError(f"web.profiles: brak profilu {profile!r}") from None
        return p["grafana_url"], p["chat_url"]

    def day_type(self, d: date) -> str:
        """Typ dnia jak w analityce (site.yaml): workday (pn–pt bez świąt) / saturday / sunday_holiday."""
        if d in self.holidays or d.isoweekday() == 7:
            return "sunday_holiday"
        return "saturday" if d.isoweekday() == 6 else "workday"

    def device_refs(self) -> dict[str, catalog.DeviceRef]:
        return {d.id: d.ref() for d in self.devices.values()}


def _need(m: Any, key: str, where: str) -> Any:
    if not isinstance(m, dict) or key not in m:
        raise ConfigError(f"{where}: brak pola '{key}'")
    return m[key]


def _no_unknown(m: Any, allowed: set[str], where: str) -> None:
    if not isinstance(m, dict):
        raise ConfigError(f"{where}: oczekiwany słownik")
    extra = sorted(set(m) - allowed)
    if extra:
        raise ConfigError(f"{where}: nieznane pola {extra}")


def _pos_int(v: Any, where: str, allow_null: bool = False) -> int | None:
    if v is None and allow_null:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        raise ConfigError(f"{where}: oczekiwana dodatnia liczba całkowita")
    return v


def _pos_num(v: Any, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise ConfigError(f"{where}: oczekiwana liczba dodatnia")
    return float(v)


def device_metrics(dev: dict, profiles: dict) -> frozenset[str]:
    """Wielkości urządzenia (nazwy katalogu): profil rejestrów (real), stały zestaw symulatora (sim), pompa; plus pochodne L6/L7."""
    kind = dev.get("kind")
    if kind == "pump":
        return frozenset(PUMP_METRICS)
    if dev.get("source") == "real":
        if dev.get("profile") not in profiles:
            raise ConfigError(f"devices.yaml {dev.get('id')}: urządzenie real bez znanego profilu – nie wiadomo, co mierzy")
        db = set((profiles[dev["profile"]] or {}).get("metrics", {}))
        names = {n for n, m in catalog.METRICS.items() if m.db_metric in db and kind in m.kinds}
    else:
        names = set(SIM_METER_METRICS)
    if "reactive_power" in names:
        names.add("reactive_energy")                       # L6
        if "active_power" in names:
            names.add("reactive_ratio")                    # L7
    return frozenset(names)


def _devices(raw: dict) -> dict[str, Device]:
    profiles = raw.get("profiles") or {}
    rows = list(raw.get("devices") or []) + list((raw.get("simulator") or {}).get("devices") or [])
    out: dict[str, Device] = {}
    for d in rows:
        did = _need(d, "id", "devices.yaml")
        if did in out or did == "all":
            raise ConfigError(f"devices.yaml: zdublowane albo zastrzeżone id {did!r}")
        kind = _need(d, "kind", f"devices.yaml {did}")
        if kind not in ("energy_meter", "pump"):
            raise ConfigError(f"devices.yaml {did}: rodzaj {kind!r} nieobsługiwany przez czat")
        source = _need(d, "source", f"devices.yaml {did}")
        if source not in ("real", "sim"):
            raise ConfigError(f"devices.yaml {did}: source {source!r} (oczekiwane real albo sim)")
        out[did] = Device(did, str(_need(d, "name", f"devices.yaml {did}")), kind, source, device_metrics(d, profiles))
    if not out:
        raise ConfigError("devices.yaml: brak urządzeń")
    return out


def _llm(raw: Any) -> dict:
    _no_unknown(raw, LLM_KEYS, "llm")
    if _need(raw, "provider", "llm") != "ollama":
        raise ConfigError("llm.provider: tylko ollama (chmura – sekcja cloud)")
    url = _need(raw, "ollama_url", "llm")
    if not isinstance(url, str) or not re.match(r"^https?://[^/]+", url):
        raise ConfigError("llm.ollama_url: oczekiwany adres http(s)")
    if "ollama.com" in url.lower():
        raise ConfigError("llm.ollama_url: tylko lokalna Ollama, nie usługa w chmurze (D7)")
    models = raw.get("models")
    names: list[str] = []
    if models is not None:
        if not isinstance(models, list) or not models:
            raise ConfigError("llm.models: oczekiwana niepusta lista {name, digest}")
        for i, m in enumerate(models):
            where = f"llm.models[{i}]"
            _no_unknown(m, {"name", "digest"}, where)
            name = _need(m, "name", where)
            if not isinstance(name, str) or not name:
                raise ConfigError(f"{where}.name: oczekiwany tekst")
            if "cloud" in name.lower():
                raise ConfigError(f"{where}: model {name!r} działa w chmurze Ollamy – zablokowany (D7)")
            if not isinstance(_need(m, "digest", where), str) or not _DIGEST.match(m["digest"]):
                raise ConfigError(f"{where}.digest: oczekiwany skrót sha256")
            names.append(name)
    default = raw.get("default_model")
    if default is not None and default not in names:
        raise ConfigError(f"llm.default_model: {default!r} nie jest na liście llm.models")
    _pos_int(raw.get("num_ctx"), "llm.num_ctx", allow_null=True)
    _pos_int(raw.get("num_thread"), "llm.num_thread", allow_null=True)
    ka = raw.get("keep_alive")
    if ka is not None and not (isinstance(ka, str) and _KEEP_ALIVE.match(ka)):
        raise ConfigError("llm.keep_alive: oczekiwane \"-1\", \"0\" albo czas, np. \"30m\"")
    if _need(raw, "temperature", "llm") != 0:
        raise ConfigError("llm.temperature: 0 (powtarzalność wyboru narzędzia – D1)")
    if isinstance(raw.get("seed"), bool) or not isinstance(_need(raw, "seed", "llm"), int):
        raise ConfigError("llm.seed: oczekiwana liczba całkowita")
    if not isinstance(_need(raw, "strict_schema", "llm"), bool):
        raise ConfigError("llm.strict_schema: true albo false")
    return dict(raw)


CLOUD_MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,63}$")        # idzie do ścieżki adresu API
CLOUD_SCHEMA_FIELDS = ("responseJsonSchema", "responseSchema")       # review k7 (7.12), pyt. 2
CLOUD_THINKING = ("minimal", "low", "medium", "high")                  # thinkingLevel generateContent (docs Gemini, 7.12)
CLOUD_THINKING_CASE = ("lower", "upper")                                # decyzja 7.12: lower; upper – zapas po HTTP 400


def _cloud(raw: Any) -> dict:
    """Sekcja cloud (D9, O1; decyzja Grzegorza 7.12 – wybór modelu i licznik limitów). models – kolejność = kolejność trybu
    „Automatycznie”; tylko modele stabilne (bez „preview”: ostrzejsze limity, mogą zniknąć – review k7)."""
    _no_unknown(raw, {"enabled", "provider", "api_key_env", "response_schema_field", "thinking_level_case", "quota_file",
                      "models"}, "cloud")
    if not isinstance(_need(raw, "enabled", "cloud"), bool):
        raise ConfigError("cloud.enabled: true albo false")
    if _need(raw, "provider", "cloud") != "gemini":
        raise ConfigError("cloud.provider: gemini (O1, decyzja 5.12)")
    env = _need(raw, "api_key_env", "cloud")
    if not isinstance(env, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", env):
        raise ConfigError("cloud.api_key_env: nazwa zmiennej środowiska (sam klucz tylko w .env – zasada 6)")
    if _need(raw, "response_schema_field", "cloud") not in CLOUD_SCHEMA_FIELDS:
        raise ConfigError(f"cloud.response_schema_field: jedno z {', '.join(CLOUD_SCHEMA_FIELDS)}")
    if _need(raw, "thinking_level_case", "cloud") not in CLOUD_THINKING_CASE:
        raise ConfigError(f"cloud.thinking_level_case: jedno z {', '.join(CLOUD_THINKING_CASE)}")
    qf = _need(raw, "quota_file", "cloud")
    if not isinstance(qf, str) or not qf.startswith("/") or not qf.endswith(".json"):
        raise ConfigError("cloud.quota_file: ścieżka bezwzględna do pliku .json (wolumen usługi chat)")
    models = raw.get("models")
    if models is None:
        models = []
    if not isinstance(models, list):
        raise ConfigError("cloud.models: lista modeli")
    if raw["enabled"] and not models:
        raise ConfigError("cloud.models: wymagany co najmniej jeden model, gdy chmura włączona")
    seen = set()
    for i, m in enumerate(models):
        where = f"cloud.models[{i}]"
        _no_unknown(m, {"id", "name", "rpm", "rpd", "thinking"}, where)
        mid = _need(m, "id", where)
        if not isinstance(mid, str) or not CLOUD_MODEL_ID.match(mid):
            raise ConfigError(f"{where}.id: niepoprawna nazwa modelu Gemini")
        if "preview" in mid or {"exp", "latest"} & set(mid.split("-")):
            raise ConfigError(f"{where}.id: tylko modele stabilne (bez preview / exp / aliasu latest – review k7)")
        if mid in seen:
            raise ConfigError(f"{where}.id: model {mid} powtórzony")
        seen.add(mid)
        name = _need(m, "name", where)
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{where}.name: nazwa do okna czatu")
        for k in ("rpm", "rpd"):
            v = _need(m, k, where)
            if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                raise ConfigError(f"{where}.{k}: dodatnia liczba całkowita (limit z AI Studio)")
        if m["rpd"] < m["rpm"]:
            raise ConfigError(f"{where}: rpd mniejsze niż rpm")
        if _need(m, "thinking", where) not in CLOUD_THINKING:
            raise ConfigError(f"{where}.thinking: jedno z {', '.join(CLOUD_THINKING)} (najniższy obsługiwany przez model)")
    out = dict(raw)
    out["models"] = [dict(m) for m in models]
    return out


def _quality(raw: Any) -> dict:
    _no_unknown(raw, {"voltage", "frequency"}, "quality")
    v = _need(raw, "voltage", "quality")
    _no_unknown(v, {"nominal", "band_pct"}, "quality.voltage")
    f = _need(raw, "frequency", "quality")
    _no_unknown(f, {"nominal", "band_abs"}, "quality.frequency")
    _pos_num(_need(v, "nominal", "quality.voltage"), "quality.voltage.nominal")
    if not 0 < _pos_num(_need(v, "band_pct", "quality.voltage"), "quality.voltage.band_pct") < 100:
        raise ConfigError("quality.voltage.band_pct: 0–100")
    _pos_num(_need(f, "nominal", "quality.frequency"), "quality.frequency.nominal")
    _pos_num(_need(f, "band_abs", "quality.frequency"), "quality.frequency.band_abs")
    return dict(raw)


def _example_device(question: str, call: dict, aliases: AliasIndex, where: str) -> None:
    """Review k1 (U1): przykład nie może uczyć zgadywania. Urządzenie w wywołaniu = to, które pytanie wymienia (alias);
    pytanie bez urządzenia → wywołanie bez `device` (jedyny dozwolony brak – kod dopyta); „all” tylko przy „wszystkie …”
    albo gdy to wartość domyślna parametru, a pytanie nie wymienia konkretnego urządzenia."""
    tool = catalog.TOOL_BY_NAME[call["tool"]]
    dev_params = {p.name: p for p in tool.params if p.type in ("device", "pump_device")}
    other = [m for m in catalog.missing(call) if m not in dev_params]
    if other:
        raise ConfigError(f"{where}: przykład bez wymaganych parametrów {other}")
    named, all_ = aliases.devices(question), aliases.mentions_all(question)
    for name, p in dev_params.items():
        value = call["args"].get(name)
        if value is None:
            if named:
                raise ConfigError(f"{where}: pytanie wymienia {named}, a wywołanie nie podaje {name}")
            if all_:
                raise ConfigError(f"{where}: pytanie mówi o wszystkich urządzeniach – w wywołaniu {name}: all")
        elif value == "all":
            if named or not (all_ or p.default == "all"):
                raise ConfigError(f"{where}: {name}=all, a pytanie nie mówi o wszystkich urządzeniach")
        elif named != [value]:
            raise ConfigError(f"{where}: {name}={value}, a pytanie wymienia {named or 'żadne urządzenie'} – przykład uczyłby "
                              "zgadywania")


_DASHBOARD_UID = re.compile(r"^aip-[a-z0-9-]+$")


def _link_answers(raw: Any) -> tuple[dict, ...]:
    """Katalog odpowiedzi z odesłaniem do pulpitu (k4: L7, L8, L9). Wzorce kompilowane jak aliasy (odmiana, bez ogonków)."""
    from .aliases import compile_pattern
    if not isinstance(raw, list) or not raw:
        raise ConfigError("link_answers: oczekiwana niepusta lista")
    out, seen = [], set()
    for i, e in enumerate(raw):
        where = f"link_answers[{i}]"
        _no_unknown(e, {"id", "patterns", "dashboard", "dashboard_title", "text"}, where)
        eid = _need(e, "id", where)
        if not isinstance(eid, str) or eid in seen:
            raise ConfigError(f"{where}.id: oczekiwany niepowtarzalny tekst")
        seen.add(eid)
        pats = _need(e, "patterns", where)
        if not isinstance(pats, list) or not pats or not all(isinstance(p, str) for p in pats):
            raise ConfigError(f"{where}.patterns: oczekiwana niepusta lista tekstów")
        compiled = tuple(compile_pattern(eid, p) for p in pats)
        if not isinstance(_need(e, "dashboard", where), str) or not _DASHBOARD_UID.match(e["dashboard"]):
            raise ConfigError(f"{where}.dashboard: uid pulpitu aip-…")
        for key in ("dashboard_title", "text"):
            if not isinstance(_need(e, key, where), str) or not e[key].strip():
                raise ConfigError(f"{where}.{key}: oczekiwany tekst")
        out.append({**e, "compiled": compiled})
    return tuple(out)


# Adres z przeglądarki użytkownika (U4): tylko schemat, host i port – bez ścieżki, zapytania i danych logowania (nagłówek
# frame-ancestors, <iframe> w pulpicie i linki „Otwórz w Grafanie” składają resztę same).
_WEB_URL = re.compile(r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::[0-9]{1,5})?$")
_PROFILE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _web_url(v: Any, where: str) -> str:
    if not isinstance(v, str) or not _WEB_URL.match(v):
        raise ConfigError(f"{where}: oczekiwany adres http(s)://host[:port] bez ścieżki (adres z przeglądarki użytkownika)")
    port = v.rsplit(":", 1)[-1]
    if port.isdigit() and not 1 <= int(port) <= 65535:
        raise ConfigError(f"{where}: port poza zakresem 1–65535")
    return v


def _web(raw: Any) -> dict:
    """Okno czatu (k6, D10, U4): nazwa zakładu, port, adresy Grafany i czatu (produkcja + profile, np. aip_test), katalog stanu."""
    _no_unknown(raw, {"plant_name", "port", "grafana_url", "chat_url", "state_dir", "profiles"}, "web")
    name = _need(raw, "plant_name", "web")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ConfigError("web.plant_name: nazwa zakładu (1–80 znaków)")
    port = _pos_int(_need(raw, "port", "web"), "web.port")
    if port > 65535:
        raise ConfigError("web.port: port poza zakresem 1–65535")
    for key in ("grafana_url", "chat_url"):
        _web_url(_need(raw, key, "web"), f"web.{key}")
    if raw["grafana_url"] == raw["chat_url"]:
        raise ConfigError("web: czat i Grafana pod tym samym adresem")
    sd = _need(raw, "state_dir", "web")
    if not isinstance(sd, str) or not sd.startswith("/") or sd.rstrip("/") in ("", "/"):
        raise ConfigError("web.state_dir: ścieżka bezwzględna do wolumenu usługi chat")
    profiles = raw.get("profiles") or {}
    if not isinstance(profiles, dict):
        raise ConfigError("web.profiles: słownik nazwa → {grafana_url, chat_url}")
    out_profiles = {}
    for pname, p in profiles.items():
        where = f"web.profiles.{pname}"
        if not isinstance(pname, str) or not _PROFILE.match(pname):
            raise ConfigError(f"{where}: nazwa profilu małymi literami (np. aip_test)")
        _no_unknown(p, {"grafana_url", "chat_url"}, where)
        g = _web_url(_need(p, "grafana_url", where), f"{where}.grafana_url")
        c = _web_url(_need(p, "chat_url", where), f"{where}.chat_url")
        if g == c:
            raise ConfigError(f"{where}: czat i Grafana pod tym samym adresem")
        out_profiles[pname] = {"grafana_url": g, "chat_url": c}
    return {**raw, "plant_name": name.strip(), "profiles": out_profiles}


def _suggestions(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list) or not 3 <= len(raw) <= 10 or not all(isinstance(q, str) and q.strip() for q in raw):
        raise ConfigError("suggestions: od 3 do 10 pytań (tekst)")
    return tuple(raw)


def _get(d: dict, dotted: str) -> Any:
    for part in dotted.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


def load_config_dicts(chat: Any, devices_raw: Any, site_raw: Any, require_complete: bool = False) -> ChatConfig:
    _no_unknown(chat, TOP_KEYS, "chat.yaml")
    for key in TOP_KEYS:
        _need(chat, key, "chat.yaml")
    try:
        tz = ZoneInfo(_need(site_raw, "timezone", "site.yaml"))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ConfigError("site.yaml timezone: nieznana strefa") from None
    devices = _devices(devices_raw)
    aliases = AliasIndex(chat["aliases"], set(devices))
    llm = _llm(chat["llm"])
    thread = chat["thread"]
    _no_unknown(thread, {"max_exchanges", "idle_timeout_min"}, "thread")
    _pos_int(thread.get("max_exchanges"), "thread.max_exchanges", allow_null=True)
    _pos_int(_need(thread, "idle_timeout_min", "thread"), "thread.idle_timeout_min")
    rtt = chat["response_time_target"]
    _no_unknown(rtt, {"p50_s", "p95_s", "sql_p95_s"}, "response_time_target")
    for k in ("p50_s", "p95_s", "sql_p95_s"):
        _pos_int(rtt.get(k), f"response_time_target.{k}", allow_null=True)
    if rtt.get("p50_s") and rtt.get("p95_s") and rtt["p50_s"] > rtt["p95_s"]:
        raise ConfigError("response_time_target: p50 większe niż p95")
    if rtt.get("p95_s") and rtt.get("sql_p95_s") and rtt["sql_p95_s"] < rtt["p95_s"]:
        raise ConfigError("response_time_target: cel ścieżki SQL krótszy niż cel ścieżki narzędzi")
    limits = chat["limits"]
    _no_unknown(limits, set(LIMIT_KEYS), "limits")
    for k in LIMIT_KEYS:
        _pos_int(_need(limits, k, "limits"), f"limits.{k}")
    quality = _quality(chat["quality"])
    cloud = _cloud(chat["cloud"])
    refs = {d.id: d.ref() for d in devices.values()}
    examples = []
    if not isinstance(chat["examples"], list) or not chat["examples"]:
        raise ConfigError("examples: oczekiwana niepusta lista")
    for i, ex in enumerate(chat["examples"]):
        where = f"examples[{i}]"
        _no_unknown(ex, {"question", "call"}, where)
        q = _need(ex, "question", where)
        if not isinstance(q, str) or not q.strip():
            raise ConfigError(f"{where}.question: oczekiwany tekst")
        try:
            call = catalog.validate(_need(ex, "call", where), refs)
        except CallError as exc:
            raise ConfigError(f"{where}: {exc}") from None
        _example_device(q, call, aliases, where)
        examples.append({"question": q, "call": call, "raw": ex["call"]})
    pending = tuple(k for k in MEASUREMENT_KEYS if _get(chat, k) is None)
    if require_complete and pending:
        raise ConfigError(f"brak wartości [po pomiarze]: {', '.join(pending)}")
    if llm.get("models") is not None and llm.get("default_model") is None and require_complete:
        raise ConfigError("llm.default_model: wymagany")
    return ChatConfig(tz, devices, aliases, llm, dict(thread), dict(rtt), dict(limits), quality, cloud, tuple(examples), pending,
                      _link_answers(chat["link_answers"]), _suggestions(chat["suggestions"]), _holidays(site_raw),
                      _web(chat["web"]))


def _holidays(site_raw: Any) -> frozenset[date]:
    raw = ((site_raw or {}).get("calendar") or {}).get("holidays") or []
    out = set()
    for item in raw:
        try:
            out.add(item if isinstance(item, date) else date.fromisoformat(str(item)))
        except ValueError:
            raise ConfigError(f"site.yaml calendar.holidays: niepoprawna data {item!r}") from None
    return frozenset(out)


def _read(path: str | Path) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: błąd YAML ({exc})") from None


def load_config(chat_path: str | Path = "config/chat.yaml", devices_path: str | Path = "config/devices.yaml",
                site_path: str | Path = "config/site.yaml", require_complete: bool = False) -> ChatConfig:
    return load_config_dicts(_read(chat_path), _read(devices_path), _read(site_path), require_complete)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat.config", description="Sprawdzenie configu czatu (bez bazy i modelu).")
    parser.add_argument("--check", action="store_true", help="wczytaj, sprawdź i wypisz podsumowanie")
    parser.add_argument("--strict", action="store_true", help="puste wartości [po pomiarze] = błąd (start na produkcji)")
    parser.add_argument("--chat", default="config/chat.yaml")
    parser.add_argument("--devices", default="config/devices.yaml")
    parser.add_argument("--site", default="config/site.yaml")
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.chat, args.devices, args.site, require_complete=args.strict)
    except ConfigError as exc:
        print(f"BŁĄD configu czatu: {exc}", file=sys.stderr)
        return 2
    print(f"OK: {len(cfg.devices)} urządzeń, {len(cfg.aliases.patterns)} aliasów, {len(catalog.TOOLS)} pozycji katalogu, "
          f"{len(cfg.examples)} przykładów, chmura {'włączona' if cfg.cloud['enabled'] else 'wyłączona'}")
    if cfg.pending:
        print(f"do uzupełnienia po pomiarze: {', '.join(cfg.pending)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
