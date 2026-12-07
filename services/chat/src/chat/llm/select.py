"""Wybór dostawcy dla jednego pytania (D4, D9) – reguła, której musi trzymać się router (k4).

1. Chmura tylko na wyraźne żądanie użytkownika dla TEGO pytania (przełącznik „Wyślij to pytanie do chmury”, domyślnie lokalnie)
   i tylko przy cloud.enabled: true. Przy wyłączonej chmurze dostawca chmurowy w ogóle nie powstaje (fabryka nie jest wołana).
2. Błąd, przekroczony czas albo niepewność modelu lokalnego NIGDY nie przełącza na chmurę. `provider_for` nie ma wejścia dla błędu
   lokalnego, a `choose_tool` / `write_sql` przepuszczają ProviderError bez łapania – router pokazuje komunikat i kończy pytanie.
   Ponowna próba w chmurze to nowe pytanie z przełącznikiem włączonym przez człowieka (i z podglądem treści).
3. Odwrotnie tak samo: błąd chmury (np. HTTP 429) nie przełącza na model lokalny. Przejście na INNY model w chmurze po 429 –
   tylko w trybie „Automatycznie” (cloud_choice.py, decyzja 7.12); tryb i model wybiera użytkownik w oknie czatu (cloud_choice).
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Iterable, Mapping

from .base import CloudDisabled, Exchange, LLMProvider, LLMReply
from .cloud_choice import AUTO

CloudFactory = Callable[[str], LLMProvider]                 # wybór z okna czatu (AUTO albo id modelu) → CloudChoice


def provider_for(cloud: Mapping, use_cloud: bool, local: LLMProvider, cloud_factory: CloudFactory,
                 cloud_choice: str = AUTO) -> LLMProvider:
    """Dostawca dla pytania. use_cloud – przełącznik użytkownika (tylko prawdziwe True/False, nie „prawdziwopodobne” wartości);
    cloud_choice – „Automatycznie” (AUTO) albo model wybrany w oknie czatu (bez znaczenia, gdy use_cloud = False)."""
    if use_cloud is not True and use_cloud is not False:
        raise TypeError("use_cloud: oczekiwane True albo False")
    if not use_cloud:
        return local
    if not isinstance(cloud, Mapping) or cloud.get("enabled") is not True:
        raise CloudDisabled("Model w chmurze jest wyłączony – pytanie można zadać tylko lokalnie.")
    if not isinstance(cloud_choice, str) or not cloud_choice:
        raise TypeError("cloud_choice: oczekiwany AUTO albo id modelu")
    provider = cloud_factory(cloud_choice)
    if not provider.is_cloud:
        raise TypeError("cloud_factory: oczekiwany dostawca chmurowy")
    return provider


def choose_tool(cloud: Mapping, use_cloud: bool, local: LLMProvider, cloud_factory: CloudFactory,
                question: str, history: Iterable[Exchange], now: datetime, cloud_choice: str = AUTO) -> LLMReply:
    """Wybór narzędzia jednym dostawcą. Bez try/except: błąd dostawcy idzie do routera, bez zastępstwa (reguła 2 i 3)."""
    return provider_for(cloud, use_cloud, local, cloud_factory, cloud_choice).choose_tool(question, history, now)


def write_sql(cloud: Mapping, use_cloud: bool, local: LLMProvider, cloud_factory: CloudFactory,
              question: str, schema_text: str, now: datetime, cloud_choice: str = AUTO) -> LLMReply:
    """Ścieżka SQL tym samym trybem co wybór narzędzia w tym pytaniu (router przekazuje ten sam use_cloud i cloud_choice)."""
    return provider_for(cloud, use_cloud, local, cloud_factory, cloud_choice).write_sql(question, schema_text, now)
