"""Polskie nazwy wartości słownikowych (stany, strefy, typy dni, poziomy, kategorie, rodzaje zdarzeń, źródło danych).

Jedno źródło dla szablonów odpowiedzi (render.py) i plików CSV (tools/reports.py – raport T10, csvtable.py – pełna tabela
odpowiedzi). Lista „E6 k8 – po powrocie” (tłumaczenie wartości w CSV): w pliku „dzień roboczy”, nie „workday”. Nazwy rodzajów
zdarzeń – te same co na pulpicie „Alarmy” (grafana/generate.py KIND_PL, test pilnuje zgodności). Wartość spoza słownika
zostaje bez zmian (nic nie znika po cichu).
"""
from __future__ import annotations

from typing import Any

STATE_PL = {"run": "praca", "idle": "bieg jałowy", "off": "postój", "no_data": "brak danych"}
ZONE_PL = {"peak": "szczyt", "offpeak": "poza szczytem"}
DAY_TYPE_PL = {"workday": "dzień roboczy", "saturday": "sobota", "sunday_holiday": "niedziela lub święto"}
SEVERITY_PL = {"info": "informacja", "warning": "ostrzeżenie", "alarm": "alarm", "critical": "alarm krytyczny"}
CATEGORY_PL = {"machine": "maszyna", "data": "dane"}
LEVEL_PL = {"none": "bez otwartych zdarzeń", **SEVERITY_PL}
SHIFT_PL = {"": "poza zmianą"}
SOURCE_PL = {"real": "rzeczywiste", "sim": "symulacja"}
EVENT_KIND_PL = {"vibration": "Drgania łożyska", "temperature": "Temperatura łożyska", "trend": "Trend drgań do progu",
                 "anomaly": "Odchylenie od stanu zdrowego (IF)", "model_unavailable": "Model IF niedostępny",
                 "plc_offline": "PLC offline", "meter_errors": "Błędy licznika", "idle_waste": "Bieg jałowy w pracy"}
DEVICE_KIND_PL = {"energy_meter": "licznik energii", "pump": "pompa"}
KIND_PL = {**EVENT_KIND_PL, **DEVICE_KIND_PL}        # kolumna „kind”: rodzaj zdarzenia albo urządzenia (klucze rozłączne)

# kolumna wyniku narzędzia → słownik (csvtable.tool_table); „key” – wg group_by wywołania
COLUMN_VALUES: dict[str, dict[str, str]] = {
    "state": STATE_PL, "day_type": DAY_TYPE_PL, "severity": SEVERITY_PL, "worst_open_severity": LEVEL_PL,
    "category": CATEGORY_PL, "kind": KIND_PL, "source": SOURCE_PL, "zone": ZONE_PL, "shift": SHIFT_PL,
}
GROUP_VALUES: dict[str, dict[str, str]] = {"state": STATE_PL, "zone": ZONE_PL, "shift": SHIFT_PL, "day_type": DAY_TYPE_PL}


def value_text(column: str, value: Any, group_by: str | None = None) -> Any:
    """Wartość komórki po polsku, gdy kolumna ma słownik i wartość w nim jest; inaczej bez zmian (także None i liczby)."""
    if not isinstance(value, str):
        return value
    names = GROUP_VALUES.get(group_by or "") if column == "key" else COLUMN_VALUES.get(column)
    return names.get(value, value) if names else value
