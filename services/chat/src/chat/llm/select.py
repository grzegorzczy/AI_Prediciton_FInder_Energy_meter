"""Wybór dostawcy dla jednego pytania (D4, D9) – reguła, której musi trzymać się router (k4).

1. Chmura tylko na wyraźne żądanie użytkownika dla TEGO pytania (przełącznik „Wyślij to pytanie do chmury”, domyślnie lokalnie)
   i tylko przy cloud.enabled: true. Przy wyłączonej chmurze dostawca chmurowy w ogóle nie powstaje (fabryka nie jest wołana).
2. Błąd, przekroczony czas albo niepewność modelu lokalnego NIGDY nie przełącza na chmurę. `provider_for` nie ma wejścia dla błędu
   lokalnego, a `choose_tool` / `write_sql` przepuszczają ProviderError bez łapania – router pokazuje komunikat i kończy pytanie.
   Ponowna próba w chmurze to nowe pytanie z przełącznikiem włączonym przez człowieka (i z podglądem treści).
3. Odwrotnie tak samo: błąd chmury (np. HTTP 429) nie przełącza na model lokalny.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Iterable, Mapping

from .base import CloudDisabled, Exchange, LLMProvider, LLMReply


def provider_for(cloud: Mapping, use_cloud: bool, local: LLMProvider,
                 cloud_factory: Callable[[], LLMProvider]) -> LLMProvider:
    """Dostawca dla pytania. use_cloud – przełącznik użytkownika (tylko prawdziwe True/False, nie „prawdziwopodobne” wartości)."""
    if use_cloud is not True and use_cloud is not False:
        raise TypeError("use_cloud: oczekiwane True albo False")
    if not use_cloud:
        return local
    if not isinstance(cloud, Mapping) or cloud.get("enabled") is not True:
        raise CloudDisabled("Model w chmurze jest wyłączony – pytanie można zadać tylko lokalnie.")
    provider = cloud_factory()
    if not provider.is_cloud:
        raise TypeError("cloud_factory: oczekiwany dostawca chmurowy")
    return provider


def choose_tool(cloud: Mapping, use_cloud: bool, local: LLMProvider, cloud_factory: Callable[[], LLMProvider],
                question: str, history: Iterable[Exchange], now: datetime) -> LLMReply:
    """Wybór narzędzia jednym dostawcą. Bez try/except: błąd dostawcy idzie do routera, bez zastępstwa (reguła 2 i 3)."""
    return provider_for(cloud, use_cloud, local, cloud_factory).choose_tool(question, history, now)


def write_sql(cloud: Mapping, use_cloud: bool, local: LLMProvider, cloud_factory: Callable[[], LLMProvider],
              question: str, schema_text: str, now: datetime) -> LLMReply:
    """Ścieżka SQL tym samym dostawcą co wybór narzędzia w tym pytaniu (router przekazuje ten sam use_cloud)."""
    return provider_for(cloud, use_cloud, local, cloud_factory).write_sql(question, schema_text, now)
