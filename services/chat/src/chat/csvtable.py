"""Pełna tabela odpowiedzi jako CSV (D8 „reszta w CSV”, review k6 W3): z SUROWYCH wierszy wyniku, nie z komórek szablonu.

Komórki szablonu mają jednostki, twarde spacje tysięcy i dopiski („11,0 kWh”, „1.11.2026 (niepełna)”) – arkusz nie policzy
z nich sumy. Tu, jak w raporcie T10: wartości przez tools.reports.fmt (dd.mm.rrrr, przecinek dziesiętny, bez separatora
tysięcy, tekst bez formuł arkusza), jednostka w nagłówku kolumny. Kolumny ze słownikami i listami (szczegóły) pomijamy.
Wartości słownikowe (stan, typ dnia, poziom, kategoria, rodzaj, źródło, klucz grupy) po polsku – labels.value_text.
"""
from __future__ import annotations

from typing import Any

from .labels import value_text
from .tools.reports import to_csv

HEADERS = {
    "device": "Urządzenie", "device_id": "Urządzenie", "name": "Nazwa", "device_name": "Nazwa", "source": "Źródło",
    "kind": "Rodzaj", "day_type": "Typ dnia", "energy_kwh": "Energia [kWh]", "cost_zl": "Koszt [zł]",
    "energy_estimate_kwh": "Energia z uzupełnieniem [kWh]", "cost_estimate_zl": "Koszt z uzupełnieniem [zł]",
    "coverage": "Pokrycie (0–1)", "complete": "Pełny okres", "price_provisional": "Stawki tymczasowe", "minutes": "Minuty",
    "state": "Stan", "start": "Od", "end": "Do", "rank": "Miejsce", "share_pct": "Udział [%]",
    "share_energy_pct": "Udział w energii [%]", "share_cost_pct": "Udział w koszcie [%]", "samples": "Próbki", "at": "Czas",
    "age_s": "Wiek odczytu [s]", "id": "Nr", "category": "Kategoria", "severity": "Poziom", "message": "Komunikat",
    "opened_at": "Otwarte", "closed_at": "Zamknięte", "is_open": "Otwarte teraz", "power_w": "Moc [W]",
    "last_reading": "Ostatni odczyt", "reading_age_s": "Wiek odczytu [s]", "stale": "Nieaktualny",
    "open_events": "Otwarte zdarzenia", "worst_open_severity": "Najwyższy poziom", "meter_error_s": "Błąd licznika [s]",
    "gap_s": "Przerwa w danych [s]", "missing_minutes": "Brakujące minuty", "vibration_mm_s": "Drgania [mm/s]",
    "local_day": "Doba", "day_median": "Mediana doby", "days_to_target": "Szacowana liczba dni do progu",
    "days_lower": "Dni – dolna granica", "days_upper": "Dni – górna granica",
}
KEY_HEADERS = {"day": "Doba", "hour": "Godzina", "state": "Stan", "zone": "Strefa", "shift": "Zmiana",
               "component": "Składnik", "device": "Urządzenie"}
WITH_UNIT = ("value", "min", "max", "avg")
UNIT_LABEL = {"value": "Wartość", "min": "Min", "max": "Maks", "avg": "Średnia"}


def _unit(result: Any) -> str:
    unit = (getattr(result, "meta", None) or {}).get("unit") or (getattr(result, "summary", None) or {}).get("unit") or ""
    return unit if isinstance(unit, str) else ""


def _header(col: str, result: Any, call: dict | None) -> str:
    if col == "key":
        return KEY_HEADERS.get(((call or {}).get("args") or {}).get("group_by") or "", "Grupa")
    if col in WITH_UNIT:
        unit = _unit(result)
        return f"{UNIT_LABEL[col]} [{unit}]" if unit else UNIT_LABEL[col]
    return HEADERS.get(col, col)


def tool_table(result: Any, call: dict | None) -> tuple[list[str], list[list]] | None:
    """(nagłówki, wiersze surowe) z result.rows narzędzia; None – wynik bez wierszy."""
    rows = [r for r in (getattr(result, "rows", None) or []) if isinstance(r, dict)]
    if not rows:
        return None
    cols: list[str] = []
    for r in rows:
        for k, v in r.items():
            if k not in cols and not isinstance(v, (dict, list, tuple, set)):
                cols.append(k)
    cols = [c for c in cols if not any(isinstance(r.get(c), (dict, list, tuple, set)) for r in rows)]
    group_by = ((call or {}).get("args") or {}).get("group_by")
    return [_header(c, result, call) for c in cols], [[value_text(c, r.get(c), group_by) for c in cols] for r in rows]


def sql_table(result: Any) -> tuple[list[str], list[list]] | None:
    """(kolumny, wiersze surowe) wyniku ścieżki SQL (sqlpath.SqlResult)."""
    if not getattr(result, "rows", None):
        return None
    return [str(c) for c in result.columns], [list(r) for r in result.rows]


def to_text(headers: list[str], rows: list[list]) -> str:
    """Treść pliku: ten sam format co T10 (separator „;”, UTF-8 z BOM, CRLF; nagłówki i tekst bez formuł arkusza)."""
    return to_csv(headers, rows)
