"""Config oceny stanu maszyn (etap 5): blok `condition` przy urządzeniu w config/devices.yaml (D1–D7) i sekcja `data_diagnostics`
w config/site.yaml (D10). Wszystkie progi i okna w configu, nie w kodzie; błąd = ConfigError z miejscem (jak E3-O1).

Język (zasada twarda 8): trend daje „szacowaną liczbę dni (kalendarzowych) do przekroczenia progu” z przedziałem; Isolation Forest
– „odchylenie od stanu zdrowego”. Żadnego „przewidywania awarii”.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .errors import ConfigError, day, integer, need, no_unknown, number

# Cechy minuty pracy dostępne w pump_1m (D5); nazwa w configu -> kolumna średniej w pump_1m_calc
FEATURES = {"vibration": "vibration_avg", "bearing_temperature": "bearing_temperature_avg", "motor_current": "motor_current_avg",
            "flow": "flow_avg", "speed": "speed_avg"}
CONDITION_KINDS = ("pump",)          # rodzaje urządzeń z oceną stanu w etapie 5


@dataclass(frozen=True)
class Levels:
    warn: float                       # ostrzeżenie (żółty)
    crit: float                       # alarm krytyczny (czerwony)


@dataclass(frozen=True)
class Evaluation:
    warmup_skip_min: int              # D3: minuty pracy pomijane od startu (rozgrzewanie)
    median_window_min: int            # D6: mediana krocząca z tylu minut do oceny (progi, cechy IF – pytanie 4 review k0)


@dataclass(frozen=True)
class EventRules:
    close_ratio: float                # D7: zamknięcie, gdy wartość < close_ratio × próg ostrzeżenia (K0-U1) …
    close_after_min: int              # … przez tyle minut pracy


@dataclass(frozen=True)
class Trend:
    window_days: int                  # D4: ostatnie N dób pracy
    min_days: int                     # mniej dób – „brak trendu (za mało dób)”
    min_eval_minutes: int             # doba pracy = co najmniej tyle minut do oceny
    min_r2: float                     # słabsze dopasowanie – „brak trendu (słabe dopasowanie)”
    bootstrap: int                    # liczba losowań bootstrapu reszt
    interval: float                   # przedział (0,8 = 80 %: percentyle 10 i 90)
    min_interval_ratio: float         # P5 (Grzegorz 1.12): przedział co najmniej ± max(ratio × liczba dni, min_interval_days)
    min_interval_days: float
    alarm_lower_days: float           # D6: Alarm, gdy dolna granica ≤ tyle dni
    warn_upper_days: float            # D6: Ostrzeżenie, gdy górna granica ≤ tyle dni
    close_alarm_lower_days: float     # K0-U2: Alarm z trendu zamyka się, gdy dolna granica > tyle …
    close_warn_upper_days: float      # … Ostrzeżenie – gdy górna granica > tyle …
    close_after_runs: int             # … przez tyle kolejnych obliczeń dobowych (albo „brak trendu” tyle dób)


@dataclass(frozen=True)
class Anomaly:
    features: tuple[str, ...]         # D5: cechy minuty pracy (nazwy z FEATURES)
    train_from: date                  # pierwsza doba lokalna nauki (okres zdrowy po montażu łożyska)
    train_days: int                   # długość okna nauki (doby)
    min_train_coverage: float         # K0-U4: mniej minut do oceny niż ułamek oczekiwanych – IF wyłączony (zdarzenie danych)
    quantile: float                   # próg wyniku = kwantyl wyników okresu nauki (0,995)
    n_estimators: int
    random_state: int                 # nauka deterministyczna (model bez pliku, pytanie 3 review k0)
    info_after_min: int               # D6: Informacja, gdy poza progiem przez tyle minut pracy

    @property
    def train_to(self) -> date:       # pierwsza doba PO oknie nauki (zakres [train_from, train_to))
        return self.train_from + timedelta(days=self.train_days)


@dataclass(frozen=True)
class ConditionConfig:
    device_id: str
    norm: str                         # D1: nazwa normy i klasy (opis progu w Grafanie i zdarzeniach)
    evaluation: Evaluation
    vibration: Levels                 # mm/s RMS
    temperature: Levels               # °C łożyska
    events: EventRules
    trend: Trend                      # trend drgań do progu `vibration.crit`
    anomaly: Anomaly
    # D12 [b] (E5-k7a): pierwsza doba lokalna w całości po montażu łożyska (`bearing_installed_at`); trend liczy tylko doby od niej,
    # żeby po wymianie łożyska nie mieszać median starego i nowego (dopasowanie dawałoby „brak trendu” przez ok. 14 dób pracy)
    trend_from: date | None = None


@dataclass(frozen=True)
class Diagnostics:
    """D10: zdarzenia kategorii „diagnostyka danych” (stan toru danych, nie maszyny)."""
    plc_offline_after_min: int        # PLC offline (link_status ≠ 0 albo brak danych) dłużej niż tyle minut
    meter_error_share_max: float      # udział sekund błędu licznika w dobie (E2-PLC1, 0,01 = 1 %)
    idle_waste_info_after_min: int    # bieg jałowy w czasie pracy dłużej niż tyle minut (Informacja)


def _levels(raw: Any, where: str, unit: str) -> Levels:
    no_unknown(raw, {f"warn_{unit}", f"crit_{unit}"}, where)
    warn = number(need(raw, f"warn_{unit}", where), f"{where}.warn_{unit}", positive=True)
    crit = number(need(raw, f"crit_{unit}", where), f"{where}.crit_{unit}", positive=True)
    if not warn < crit:
        raise ConfigError(f"{where}: próg ostrzeżenia {warn:g} musi być mniejszy niż próg krytyczny {crit:g}")
    return Levels(warn, crit)


def _fraction(value: Any, where: str, lo: float = 0.0, hi: float = 1.0) -> float:
    """Ułamek w przedziale otwartym (lo, hi)."""
    x = number(value, where)
    if not lo < x < hi:
        raise ConfigError(f"{where}: {value!r}, wymagany ułamek w przedziale ({lo:g}, {hi:g})")
    return x


def _coverage(value: Any, where: str) -> float:
    """Ułamek (0, 1] – 1 = wymagane wszystkie minuty okna nauki."""
    x = number(value, where)
    if not 0 < x <= 1:
        raise ConfigError(f"{where}: {value!r}, wymagany ułamek w przedziale (0, 1]")
    return x


def _trend(raw: Any, where: str) -> Trend:
    keys = {"window_days", "min_days", "min_eval_minutes", "min_r2", "bootstrap", "interval", "min_interval_ratio",
            "min_interval_days", "alarm_lower_days", "warn_upper_days", "close_alarm_lower_days", "close_warn_upper_days",
            "close_after_runs"}
    no_unknown(raw, keys, where)
    g = lambda k: need(raw, k, where)        # noqa: E731
    window = integer(g("window_days"), f"{where}.window_days", 3, 120)
    min_days = integer(g("min_days"), f"{where}.min_days", 3, 120)
    if min_days > window:
        raise ConfigError(f"{where}: min_days {min_days} > window_days {window}")
    t = Trend(window, min_days,
              integer(g("min_eval_minutes"), f"{where}.min_eval_minutes", 1, 24 * 60),
              _fraction(g("min_r2"), f"{where}.min_r2"),
              integer(g("bootstrap"), f"{where}.bootstrap", 100, 20000),
              _fraction(g("interval"), f"{where}.interval"),
              number(g("min_interval_ratio"), f"{where}.min_interval_ratio", minimum=0.0),
              number(g("min_interval_days"), f"{where}.min_interval_days", minimum=0.0),
              number(g("alarm_lower_days"), f"{where}.alarm_lower_days", positive=True),
              number(g("warn_upper_days"), f"{where}.warn_upper_days", positive=True),
              number(g("close_alarm_lower_days"), f"{where}.close_alarm_lower_days", positive=True),
              number(g("close_warn_upper_days"), f"{where}.close_warn_upper_days", positive=True),
              integer(g("close_after_runs"), f"{where}.close_after_runs", 1, 30))
    if t.min_interval_ratio >= 1:
        raise ConfigError(f"{where}.min_interval_ratio: {t.min_interval_ratio:g}, wymagane < 1")
    if not t.alarm_lower_days < t.warn_upper_days:
        raise ConfigError(f"{where}: alarm_lower_days {t.alarm_lower_days:g} musi być mniejsze niż warn_upper_days {t.warn_upper_days:g}")
    if not t.close_alarm_lower_days > t.alarm_lower_days:
        raise ConfigError(f"{where}: close_alarm_lower_days {t.close_alarm_lower_days:g} musi być większe niż alarm_lower_days "
                          f"{t.alarm_lower_days:g} (histereza, K0-U2)")
    if not t.close_warn_upper_days > t.warn_upper_days:
        raise ConfigError(f"{where}: close_warn_upper_days {t.close_warn_upper_days:g} musi być większe niż warn_upper_days "
                          f"{t.warn_upper_days:g} (histereza, K0-U2)")
    return t


def _anomaly(raw: Any, where: str, first_full_day: date) -> Anomaly:
    no_unknown(raw, {"features", "train_from", "train_days", "min_train_coverage", "quantile", "n_estimators", "random_state",
                     "info_after_min"}, where)
    features = need(raw, "features", where)
    if not isinstance(features, list) or not features:
        raise ConfigError(f"{where}.features: oczekiwana niepusta lista z {sorted(FEATURES)}")
    unknown = [f for f in features if not isinstance(f, str) or f not in FEATURES]
    if unknown or len(set(features)) != len(features):
        raise ConfigError(f"{where}.features: nieznane albo powtórzone cechy {unknown or features}, dozwolone {sorted(FEATURES)}")
    since = day(need(raw, "train_from", where), f"{where}.train_from")
    if since < first_full_day:
        # przegląd k7a W3: doba montażu w ciągu doby ma jeszcze minuty starego łożyska – okno nauki od pierwszej PEŁNEJ doby
        raise ConfigError(f"{where}.train_from: {since} przed pierwszą pełną dobą po montażu łożyska ({first_full_day}) – okno "
                          "nauki musi być po montażu")
    a = Anomaly(tuple(features), since,
                integer(need(raw, "train_days", where), f"{where}.train_days", 7, 365),
                _coverage(need(raw, "min_train_coverage", where), f"{where}.min_train_coverage"),
                _fraction(need(raw, "quantile", where), f"{where}.quantile", lo=0.5),
                integer(need(raw, "n_estimators", where), f"{where}.n_estimators", 10, 1000),
                integer(need(raw, "random_state", where), f"{where}.random_state", 0, 2 ** 31 - 1),
                integer(need(raw, "info_after_min", where), f"{where}.info_after_min", 1, 24 * 60))
    return a


def load_condition(dev: Any, where: str, timezone: ZoneInfo) -> ConditionConfig:
    w = f"{where}.condition"
    raw = need(dev, "condition", where)
    no_unknown(raw, {"norm", "evaluation", "vibration", "temperature", "events", "trend", "anomaly"}, w)
    norm = need(raw, "norm", w)
    if not isinstance(norm, str) or not norm.strip():
        raise ConfigError(f"{w}.norm: oczekiwany opis normy i klasy (tekst)")
    ev = need(raw, "evaluation", w)
    no_unknown(ev, {"warmup_skip_min", "median_window_min"}, f"{w}.evaluation")
    evaluation = Evaluation(integer(need(ev, "warmup_skip_min", f"{w}.evaluation"), f"{w}.evaluation.warmup_skip_min", 0, 240),
                            integer(need(ev, "median_window_min", f"{w}.evaluation"), f"{w}.evaluation.median_window_min", 1, 120))
    er = need(raw, "events", w)
    no_unknown(er, {"close_ratio", "close_after_min"}, f"{w}.events")
    events = EventRules(_fraction(need(er, "close_ratio", f"{w}.events"), f"{w}.events.close_ratio"),
                        integer(need(er, "close_after_min", f"{w}.events"), f"{w}.events.close_after_min", 1, 24 * 60))
    # W3 (review k1): okno nauki IF liczone od montażu łożyska (D5) – przy ocenie stanu montaż wymagany, ze strefą czasu
    # (bez strefy wynik zależałby od strefy kontenera)
    installed = need(dev, "bearing_installed_at", where)
    try:
        moment = installed if isinstance(installed, datetime) else datetime.fromisoformat(str(installed).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        raise ConfigError(f"{where}.bearing_installed_at: {installed!r} nie jest chwilą ISO 8601") from None
    if moment.tzinfo is None:
        raise ConfigError(f"{where}.bearing_installed_at: {installed!r} bez strefy czasu – podaj np. 2026-09-04T22:00:00Z")
    local = moment.astimezone(timezone)
    installed_local = local.date()
    # montaż o północy lokalnej (jak 05.09 00:00) – ta doba jest już cała po montażu; w ciągu doby – dopiero następna
    at_midnight = (local.hour, local.minute, local.second, local.microsecond) == (0, 0, 0, 0)
    first_full_day = installed_local if at_midnight else installed_local + timedelta(days=1)
    return ConditionConfig(str(need(dev, "id", where)), norm.strip(), evaluation,
                           _levels(need(raw, "vibration", w), f"{w}.vibration", "mm_s"),
                           _levels(need(raw, "temperature", w), f"{w}.temperature", "c"),
                           events, _trend(need(raw, "trend", w), f"{w}.trend"),
                           _anomaly(need(raw, "anomaly", w), f"{w}.anomaly", first_full_day), first_full_day)


def load_conditions(raw: dict, timezone: ZoneInfo) -> dict[str, ConditionConfig]:
    """Bloki `condition` ze wszystkich sekcji urządzeń; tylko rodzaje z CONDITION_KINDS (etap 5: pompa)."""
    out: dict[str, ConditionConfig] = {}
    sections = [("devices", raw.get("devices") or [])]
    if raw.get("simulator") is not None:
        sections.append(("simulator.devices", raw["simulator"].get("devices") or []))
    for section, items in sections:
        for dev in items:
            if not isinstance(dev, dict) or "condition" not in dev:
                continue
            where = f"{section}.{dev.get('id')}"
            if str(dev.get("id")) in out:
                raise ConfigError(f"{where}.condition: urządzenie {dev.get('id')!r} ma blok condition więcej niż raz")
            if dev.get("kind") not in CONDITION_KINDS:
                raise ConfigError(f"{where}.condition: ocena stanu tylko dla {', '.join(CONDITION_KINDS)} (kind: {dev.get('kind')!r})")
            out[str(dev["id"])] = load_condition(dev, where, timezone)
    return out


def load_diagnostics(raw: Any, where: str = "site.data_diagnostics") -> Diagnostics:
    no_unknown(raw, {"plc_offline_after_min", "meter_error_share_max", "idle_waste_info_after_min"}, where)
    return Diagnostics(integer(need(raw, "plc_offline_after_min", where), f"{where}.plc_offline_after_min", 1, 24 * 60),
                       _fraction(need(raw, "meter_error_share_max", where), f"{where}.meter_error_share_max"),
                       integer(need(raw, "idle_waste_info_after_min", where), f"{where}.idle_waste_info_after_min", 1, 24 * 60))


def condition_fingerprint(devices_raw: dict, site_raw: dict) -> str:
    """Wersja configu oceny stanu (bloki `condition` i `data_diagnostics`) – osobna od wersji wyników energii (`fingerprint`),
    żeby zmiana progów alarmów nie unieważniała kosztów etapu 4."""
    blocks = {d["id"]: d.get("condition") for d in (devices_raw.get("devices") or []) +
              list((devices_raw.get("simulator") or {}).get("devices") or []) if isinstance(d, dict) and "condition" in d}
    text = json.dumps({"condition": blocks, "data_diagnostics": site_raw.get("data_diagnostics")}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
