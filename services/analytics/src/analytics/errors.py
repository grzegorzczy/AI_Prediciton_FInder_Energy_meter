"""Wspólne błędy i pomocnicze walidatory configu analityki (E3-O1: każdy błąd configu = ConfigError z miejscem)."""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any


class ConfigError(Exception):
    pass


def need(mapping: Any, key: str, where: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping:
        raise ConfigError(f"{where}: brak pola '{key}'")
    return mapping[key]


def no_unknown(mapping: Any, allowed: set[str], where: str) -> None:
    if not isinstance(mapping, dict):
        raise ConfigError(f"{where}: oczekiwano słownika")
    unknown = set(mapping) - allowed
    if unknown:
        raise ConfigError(f"{where}: nieznane klucze {sorted(unknown)} (literówka?)")


def number(value: Any, where: str, minimum: float | None = None, positive: bool = False) -> float:
    """Skończona liczba (nie bool); `positive` – > 0, `minimum` – >= minimum."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{where}: {value!r} nie jest liczbą")
    if positive and value <= 0:
        raise ConfigError(f"{where}: {value!r}, wymagana liczba dodatnia")
    if minimum is not None and value < minimum:
        raise ConfigError(f"{where}: {value!r}, wymagane >= {minimum:g}")
    return float(value)


def integer(value: Any, where: str, lo: int, hi: int) -> int:
    if type(value) is not int or not lo <= value <= hi:
        raise ConfigError(f"{where}: {value!r}, wymagana liczba całkowita {lo}–{hi}")
    return value


def day(value: Any, where: str) -> date:
    """Data YYYY-MM-DD (YAML może podać ją jako date albo tekst)."""
    if isinstance(value, datetime):
        raise ConfigError(f"{where}: {value!r} – podaj samą datę YYYY-MM-DD (bez godziny)")
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ConfigError(f"{where}: {value!r} nie jest datą YYYY-MM-DD") from None


def clock(value: Any, where: str) -> int:
    """Godzina "HH:MM" -> minuty od północy."""
    text = str(value)
    try:
        hh, mm = text.split(":")
        minutes = int(hh) * 60 + int(mm)
        ok = len(hh) == 2 and len(mm) == 2 and 0 <= int(hh) <= 24 and 0 <= int(mm) < 60 and minutes <= 24 * 60
    except ValueError:
        ok = False
    if not ok:
        raise ConfigError(f"{where}: {value!r} nie jest godziną HH:MM")
    return minutes
