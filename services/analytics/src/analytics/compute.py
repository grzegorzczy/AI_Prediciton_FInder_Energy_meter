"""Obliczenie minut (etap 4, e4-k0-plan „Model obliczeń”): czyste funkcje bez bazy – testowalne wprost.

Zasada nadrzędna (e4-decyzje.md): brak danych ≠ zero ≠ postój. Energia i koszt tylko z obecnych próbek; minuta z pokryciem < 50 %
ma stan `no_data`; brakujące sekundy dzielimy na błąd licznika (`meter_error_s`, meter_status ≠ 0) i brak próbki (`gap_s`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .calendar import WORK
from .config import DeviceThresholds, Site

MINUTE = timedelta(minutes=1)
NO_DATA_BELOW = 0.5            # reguła 2: pokrycie < 50 % = no_data, nigdy off


@dataclass(frozen=True)
class MinuteInput:
    """Wiersz energy_1m (albo jego brak: samples = 0) dla jednej minuty."""
    bucket: datetime            # UTC, początek minuty
    samples: int = 0            # active_power_n
    power_sum: float = 0.0      # active_power_sum [W]
    error_samples: int = 0      # meter_error_seconds (próbki meter_status ≠ 0)


def classify(avg_w: float, dev: DeviceThresholds) -> str:
    if avg_w < dev.off_below_w:
        return "off"
    return "run" if avg_w >= dev.run_above_w else "idle"


def minute_row(inp: MinuteInput, dev: DeviceThresholds, site: Site, poll_s: float, config_version: str) -> dict:
    """Wiersz energy_state_1m dla minuty (bez flagi straty biegu jałowego – ta zależy od sąsiednich minut)."""
    coverage = min(1.0, inp.samples * poll_s / 60.0)
    error_s = min(60.0, inp.error_samples * poll_s)                         # U2 (k2): jitter może dać > 60 próbek
    gap_s = max(0.0, 60.0 - (inp.samples + inp.error_samples) * poll_s)
    if error_s + gap_s > 60.0:
        gap_s = 60.0 - error_s
    if inp.samples > 0:
        avg = inp.power_sum / inp.samples
        energy = inp.power_sum * poll_s / 3600.0                            # D1: całka z obecnych próbek
    else:
        avg = energy = None                                                 # brak próbek = NULL, nigdy 0
    state = "no_data" if coverage < NO_DATA_BELOW else classify(avg, dev)
    local = inp.bucket.astimezone(site.timezone)
    category, shift = site.calendar.category(local)
    price = site.tariff.price(local, site.calendar)
    return {
        "bucket": inp.bucket, "device_id": dev.device_id, "local_day": local.date(), "state": state,
        "time_category": category, "shift": shift, "day_type": site.calendar.day_type(local.date()), "zone": price.zone,
        "samples": inp.samples, "coverage": coverage, "meter_error_s": error_s, "gap_s": gap_s,
        "power_avg_w": avg, "energy_wh": energy, "idle_waste": False,
        "price_zl_kwh": price.total, "price_components": price.components, "price_provisional": price.provisional,
        "cost_zl": None if energy is None else energy / 1000.0 * price.total,
        "config_version": config_version,
    }


def mark_idle_waste(rows: list[dict], dev: DeviceThresholds) -> None:
    """D7: bieg jałowy w czasie pracy w ciągu DŁUŻSZYM niż idle_waste_after_min = strata (cały ciąg). Krótszy ciąg to przerwa
    technologiczna (np. pauza mieszalnika 2 min); idle w przerwie i poza pracą – osobne pozycje. Urządzenia `always` – bez straty.
    `rows` – kolejne minuty jednego urządzenia (pełna siatka); ciąg przerywa każda inna minuta lub dziura w siatce."""
    if dev.calendar != "shifts" or dev.idle_waste_after_min is None:
        return
    run: list[dict] = []

    def close() -> None:
        if len(run) > dev.idle_waste_after_min:
            for r in run:
                r["idle_waste"] = True
        run.clear()

    for r in rows:
        if r["state"] == "idle" and r["time_category"] == WORK and (not run or r["bucket"] - run[-1]["bucket"] == MINUTE):
            run.append(r)
        else:
            close()
            if r["state"] == "idle" and r["time_category"] == WORK:
                run.append(r)
    close()


def grid(start: datetime, end: datetime) -> list[datetime]:
    """Pełna siatka minut [start, end) (K0-U1): także minuty bez wiersza w energy_1m."""
    out, t = [], floor_minute(start)
    while t < end:
        out.append(t)
        t += MINUTE
    return out


def floor_minute(t: datetime) -> datetime:
    return t.astimezone(timezone.utc).replace(second=0, microsecond=0)


def compute_device(inputs: dict[datetime, MinuteInput], minutes: list[datetime], dev: DeviceThresholds, site: Site,
                   poll_s: float, config_version: str) -> list[dict]:
    rows = [minute_row(inputs.get(m) or MinuteInput(m), dev, site, poll_s, config_version) for m in minutes]
    mark_idle_waste(rows, dev)
    return rows


def day_bounds(day, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """[początek, koniec) doby lokalnej w UTC (23 / 24 / 25 h)."""
    start = datetime(day.year, day.month, day.day, tzinfo=zone)
    nxt = day + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
