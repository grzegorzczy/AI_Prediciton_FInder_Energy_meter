"""Aliasy urządzeń po polsku z odmianą (D2) – podpowiedź dla routera; model i tak zwraca id, kod je sprawdza.

Wzorzec aliasu = słowa; słowo zakończone `*` pasuje do każdego słowa o tym początku (odmiana: „pomp*” → pompa, pompy, pompie,
pompę). Porównanie po normalizacji: małe litery, bez polskich znaków (użytkownik pisze „chlodnia”), znaki inne niż litery i cyfry
= odstęp („P-101” = „p 101”). Minimalna długość początku słowa z `*` – 4 znaki (krótsze łapałyby przypadkowe słowa).
Słowa „licznik” bez dopowiedzenia nie ma wśród aliasów: każde urządzenie energii to licznik (Finder i 4 symulowane) – takie
pytanie ma trafić do dopytania, a nie do zgadywania.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .errors import ConfigError

ALL = "all"
MIN_PREFIX = 4
_PL = str.maketrans({"ł": "l", "Ł": "l"})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_PL).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9*]+", " ", text).split())


@dataclass(frozen=True)
class Pattern:
    target: str                      # id urządzenia albo "all"
    alias: str                       # tekst z config/chat.yaml
    words: tuple[tuple[str, bool], ...]   # (słowo, czy początek)

    def match_at(self, tokens: list[str], i: int) -> bool:
        if i + len(self.words) > len(tokens):
            return False
        for (word, prefix), tok in zip(self.words, tokens[i:i + len(self.words)]):
            if not (tok.startswith(word) if prefix else tok == word):
                return False
        return True


@dataclass(frozen=True)
class Hit:
    target: str
    alias: str
    start: int                       # indeks słowa w znormalizowanym pytaniu
    end: int


def compile_pattern(target: str, alias: str) -> Pattern:
    norm = normalize(alias)
    if not norm or norm.replace("*", "").strip() == "":
        raise ConfigError(f"aliases.{target}: pusty alias {alias!r}")
    words = []
    for w in norm.split():
        prefix = w.endswith("*")
        core = w.rstrip("*")
        if "*" in core or not core:
            raise ConfigError(f"aliases.{target}: '*' tylko na końcu słowa ({alias!r})")
        if prefix and len(core) < MIN_PREFIX:
            raise ConfigError(f"aliases.{target}: początek słowa {core!r} krótszy niż {MIN_PREFIX} znaki ({alias!r})")
        words.append((core, prefix))
    return Pattern(target, alias, tuple(words))


def _words_overlap(a: tuple[str, bool], b: tuple[str, bool]) -> bool:
    (wa, pa), (wb, pb) = a, b
    if pa and pb:
        return wa.startswith(wb) or wb.startswith(wa)
    if pa:
        return wb.startswith(wa)
    if pb:
        return wa.startswith(wb)
    return wa == wb


def conflicts(a: Pattern, b: Pattern) -> bool:
    """Czy wzorce mogą pasować do tych samych słów: ta sama długość – słowo w słowo; różna – krótszy wobec każdego okna
    dłuższego („pomp*” i „pompa p 102”: „pompy” trafiłoby tylko w pierwszy cel, czyli po cichu złe urządzenie)."""
    short, long_ = (a, b) if len(a.words) <= len(b.words) else (b, a)
    n = len(short.words)
    return any(all(_words_overlap(x, y) for x, y in zip(short.words, long_.words[i:i + n]))
               for i in range(len(long_.words) - n + 1))


class AliasIndex:
    def __init__(self, aliases: dict[str, list[str]], device_ids: set[str]) -> None:
        if not isinstance(aliases, dict):
            raise ConfigError("aliases: oczekiwany słownik id → lista aliasów")
        self.patterns: list[Pattern] = []
        for target, items in aliases.items():
            if target != ALL and target not in device_ids:
                raise ConfigError(f"aliases.{target}: nie ma takiego urządzenia w devices.yaml")
            if not isinstance(items, list) or not items or not all(isinstance(x, str) for x in items):
                raise ConfigError(f"aliases.{target}: oczekiwana niepusta lista tekstów")
            self.patterns.extend(compile_pattern(target, a) for a in items)
        missing = sorted(device_ids - set(aliases))
        if missing:
            raise ConfigError(f"aliases: urządzenia bez aliasu: {missing}")
        for i, a in enumerate(self.patterns):
            for b in self.patterns[i + 1:]:
                if a.target == b.target:
                    continue
                # „wszystkie pompy” (all) zawiera „pomp*” (pompa) – to nie konflikt: dłuższe trafienie wygrywa w find
                if ALL in (a.target, b.target) and len(a.words) != len(b.words):
                    continue
                if conflicts(a, b):
                    raise ConfigError(f"aliases: {a.alias!r} ({a.target}) i {b.alias!r} ({b.target}) mogą wskazać to samo")

    def find(self, question: str) -> list[Hit]:
        """Trafienia w pytaniu po jednym na cel (pierwsze wystąpienie), w kolejności występowania. Trafienie zawarte w dłuższym
        trafieniu innego celu odpada („wszystkie pompy” → all, nie pompa); częściowe nakładanie zostaje (dwa cele → dopytanie)."""
        tokens = normalize(question).replace("*", " ").split()
        found = [Hit(p.target, p.alias, i, i + len(p.words))
                 for i in range(len(tokens)) for p in self.patterns if p.match_at(tokens, i)]
        kept = [h for h in found
                if not any(o.target != h.target and o.start <= h.start and h.end <= o.end and o.end - o.start > h.end - h.start
                           for o in found)]
        hits: dict[str, Hit] = {}
        for h in sorted(kept, key=lambda h: (h.start, -(h.end - h.start))):
            hits.setdefault(h.target, h)
        return sorted(hits.values(), key=lambda h: (h.start, h.target))

    def devices(self, question: str) -> list[str]:
        """Id urządzeń wymienionych w pytaniu (bez "all")."""
        return [h.target for h in self.find(question) if h.target != ALL]

    def mentions_all(self, question: str) -> bool:
        return any(h.target == ALL for h in self.find(question))
