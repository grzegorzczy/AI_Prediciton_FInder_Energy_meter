"""Config analityki: progi stanów urządzeń (blok `analytics` w config/devices.yaml, D5) i dane zakładu (config/site.yaml, D6–D10);
od etapu 5 także ocena stanu maszyn (blok `condition` przy pompie, sekcja `data_diagnostics` zakładu – condition_config.py).

Usługa nie startuje z błędnym configiem (D13, E3-O1): każdy błąd = ConfigError z miejscem.
Sprawdzenie bez bazy:  python -m analytics.config --check [--devices config/devices.yaml] [--site config/site.yaml] [--today YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .calendar import SiteCalendar, load_calendar
from .condition_config import ConditionConfig, Diagnostics, condition_fingerprint, load_conditions, load_diagnostics
from .errors import ConfigError, integer, need, no_unknown, number
from .tariff import Tariff, coverage_warnings, load_tariff

CALENDARS = ("shifts", "always")


@dataclass(frozen=True)
class DeviceThresholds:
    device_id: str
    source: str                   # real / sim
    calendar: str                 # shifts: strata biegu jałowego w czasie pracy; always: praca ciągła (chłodnia, Finder)
    off_below_w: float            # średnia mocy minuty < off_below_w -> off
    run_above_w: float            # średnia >= run_above_w -> run; pomiędzy -> idle
    idle_waste_after_min: int | None   # tylko shifts: idle w czasie pracy dłuższy niż tyle minut = strata (D7)


@dataclass(frozen=True)
class Site:
    site: str
    timezone: ZoneInfo
    calendar: SiteCalendar
    tariff: Tariff
    data_diagnostics: Diagnostics      # etap 5, D10: progi zdarzeń „diagnostyka danych”


@dataclass(frozen=True)
class AnalyticsConfig:
    devices: dict[str, DeviceThresholds]
    site: Site
    fingerprint: str              # skrót progów i configu zakładu – zapisywany przy wynikach (zmiana bez recompute = WARNING)
    condition: dict[str, ConditionConfig]   # etap 5: ocena stanu (pompa) – progi, trend, Isolation Forest
    condition_version: str        # skrót bloków `condition` i `data_diagnostics` (osobny od `fingerprint` energii)
    plc: tuple[str, str] | None = None   # etap 5, D10: (id PLC, metryka stanu łącza) – diagnostyka „brak danych z PLC”


def _thresholds(dev: Any, source: str, where: str) -> DeviceThresholds:
    block = need(dev, "analytics", where)
    w = f"{where}.analytics"
    no_unknown(block, {"calendar", "off_below_w", "run_above_w", "idle_waste_after_min"}, w)
    calendar = need(block, "calendar", w)
    if calendar not in CALENDARS:
        raise ConfigError(f"{w}.calendar: {calendar!r}, dozwolone {', '.join(CALENDARS)}")
    off = number(need(block, "off_below_w", w), f"{w}.off_below_w", minimum=0.0)
    run = number(need(block, "run_above_w", w), f"{w}.run_above_w", minimum=0.0)
    if run < off:
        raise ConfigError(f"{w}: run_above_w {run:g} < off_below_w {off:g}")
    waste = None
    if calendar == "shifts":
        waste = integer(need(block, "idle_waste_after_min", w), f"{w}.idle_waste_after_min", 1, 24 * 60)
    elif "idle_waste_after_min" in block:
        raise ConfigError(f"{w}.idle_waste_after_min: tylko dla calendar: shifts (praca ciągła – bieg jałowy nie jest stratą)")
    return DeviceThresholds(str(need(dev, "id", where)), source, calendar, off, run, waste)


def load_devices(raw: Any) -> dict[str, DeviceThresholds]:
    """Progi każdego licznika energii (sekcja główna i `simulator.devices`); pompa poza etapem 4 (K0-D9) – bez bloku."""
    if not isinstance(raw, dict):
        raise ConfigError("devices.yaml: oczekiwano słownika na najwyższym poziomie")
    out: dict[str, DeviceThresholds] = {}
    sections = [("devices", raw.get("devices") or [], "real")]
    sim = raw.get("simulator")
    if sim is not None:
        sections.append(("simulator.devices", need(sim, "devices", "simulator") or [], "sim"))
    for section, items, source in sections:
        if not isinstance(items, list):
            raise ConfigError(f"{section}: oczekiwana lista urządzeń")
        for dev in items:
            dev_id = str(need(dev, "id", section))
            where = f"{section}.{dev_id}"
            kind = dev.get("kind")
            if kind == "energy_meter":
                out[dev_id] = _thresholds(dev, source, where)
            elif "analytics" in dev:
                raise ConfigError(f"{where}.analytics: tylko dla liczników energii (kind: energy_meter)")
    if not out:
        raise ConfigError("devices.yaml: brak liczników energii z blokiem analytics")
    return out


def load_site(raw: Any) -> Site:
    no_unknown(raw, {"site", "timezone", "calendar", "tariff", "data_diagnostics"}, "site.yaml")
    try:
        zone = ZoneInfo(str(need(raw, "timezone", "site.yaml")))
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"site.yaml: nieznana strefa czasowa {raw.get('timezone')!r}") from None
    return Site(str(need(raw, "site", "site.yaml")), zone, load_calendar(need(raw, "calendar", "site.yaml")),
                load_tariff(need(raw, "tariff", "site.yaml")), load_diagnostics(need(raw, "data_diagnostics", "site.yaml")))


def _read(path: str | Path) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"nie można wczytać {path}: {exc}") from exc


def fingerprint(devices_raw: dict, site_raw: dict) -> str:
    blocks = {d["id"]: d.get("analytics") for d in (devices_raw.get("devices") or []) +
              list((devices_raw.get("simulator") or {}).get("devices") or []) if isinstance(d, dict) and "analytics" in d}
    # etap 5: `data_diagnostics` (progi zdarzeń) nie wpływa na koszty – poza skrótem wyników energii (bez fałszywego „config zmieniony”)
    site = {k: v for k, v in site_raw.items() if k != "data_diagnostics"} if isinstance(site_raw, dict) else site_raw
    text = json.dumps({"devices": blocks, "site": site}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load_config_dicts(devices_raw: Any, site_raw: Any) -> AnalyticsConfig:
    try:
        devices = load_devices(devices_raw)
        site = load_site(site_raw)
        condition = load_conditions(devices_raw, site.timezone)
    except (TypeError, AttributeError, KeyError) as exc:      # zła struktura (lista zamiast słownika itp.)
        raise ConfigError(f"nieprawidłowa struktura configu: {exc!r}") from exc
    plc = devices_raw.get("plc")
    link = (str(plc["id"]), str(plc.get("link_metric") or "link_status")) if isinstance(plc, dict) and plc.get("id") else None
    return AnalyticsConfig(devices, site, fingerprint(devices_raw, site_raw), condition,
                           condition_fingerprint(devices_raw, site_raw), link)


def load_config(devices_path: str | Path, site_path: str | Path) -> AnalyticsConfig:
    return load_config_dicts(_read(devices_path), _read(site_path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m analytics.config", description="Sprawdzenie configu analityki (bez bazy).")
    parser.add_argument("--check", action="store_true", help="wczytaj, sprawdź i wypisz podsumowanie")
    parser.add_argument("--devices", default="config/devices.yaml")
    parser.add_argument("--site", default="config/site.yaml")
    parser.add_argument("--today", help="data odniesienia ostrzeżeń (domyślnie dziś)")
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.devices, args.site)
    except ConfigError as exc:
        print(f"BŁĄD configu: {exc}", file=sys.stderr)
        return 2
    today = date.fromisoformat(args.today) if args.today else datetime.now(cfg.site.timezone).date()
    print(f"OK: {len(cfg.devices)} liczników, taryfa „{cfg.site.tariff.name}”, "
          f"{len(cfg.site.tariff.components)} składników, dni wolne do {cfg.site.calendar.holidays_until}, skrót {cfg.fingerprint}")
    for dev in cfg.devices.values():
        print(f"  {dev.device_id} ({dev.source}): {dev.calendar}, off < {dev.off_below_w:g} W, run >= {dev.run_above_w:g} W"
              + (f", strata idle po {dev.idle_waste_after_min} min" if dev.idle_waste_after_min else ""))
    diag = cfg.site.data_diagnostics
    print(f"  diagnostyka danych: PLC offline > {diag.plc_offline_after_min} min, błędy licznika > {diag.meter_error_share_max:.1%} doby, "
          f"bieg jałowy w pracy > {diag.idle_waste_info_after_min} min")
    for c in cfg.condition.values():
        t, a = c.trend, c.anomaly
        print(f"  {c.device_id} – ocena stanu ({c.norm}): drgania {c.vibration.warn:g} / {c.vibration.crit:g} mm/s, "
              f"łożysko {c.temperature.warn:g} / {c.temperature.crit:g} °C; mediana {c.evaluation.median_window_min} min pracy, "
              f"bez {c.evaluation.warmup_skip_min} min od startu; trend {t.window_days} dób (min. {t.min_days}), "
              f"Alarm: dolna granica ≤ {t.alarm_lower_days:g} dni, Ostrzeżenie: górna ≤ {t.warn_upper_days:g} dni; "
              f"IF: nauka {a.train_from}…{a.train_to - timedelta(days=1)}, kwantyl {a.quantile:g}, cechy {', '.join(a.features)}")
    print(f"  wersja configu oceny stanu: {cfg.condition_version}")
    for warning in coverage_warnings(cfg.site.tariff, cfg.site.calendar, today):
        print(f"UWAGA: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
