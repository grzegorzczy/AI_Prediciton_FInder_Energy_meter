"""Błędy usługi czatu. Komunikaty po polsku – część z nich trafia do użytkownika (okres, wywołanie narzędzia)."""
from __future__ import annotations


class ConfigError(Exception):
    """Błąd config/chat.yaml albo jego zgodności z devices.yaml / site.yaml (komunikat z miejscem błędu)."""


class PeriodError(ValueError):
    """Okres nie daje się policzyć (brak liczby, data w przyszłości, odwrócony zakres…) – D2."""


class PeriodTooLong(PeriodError):
    """Okres dłuższy niż limit danego rodzaju danych (92 / 366 / 31 dni – D3); kod dopytuje o krótszy."""


class CallError(ValueError):
    """Wywołanie narzędzia od modelu niezgodne z katalogiem (nieznane narzędzie, parametr, wartość) – D1."""
