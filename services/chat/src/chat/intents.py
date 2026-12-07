"""Rozpoznania w kodzie przed modelem i po nim (k4b, review k4 pkt 2 i 3).

* `is_command` – pytanie, które zaczyna się od czasownika w trybie rozkazującym z zamkniętej listy albo od „proszę / (czy)
  możesz + czasownik” → `out_of_scope` z szablonu, bez modelu (czat tylko czyta – zasada 1, A4). Pytania o te czynności
  („Ile razy wyłączano mieszalnik?”, „Czy alarm został potwierdzony?”) idą zwykłą ścieżką: liczy się tylko początek pytania.
  „Zmień na mieszalnik”, „zmień okres na wczoraj” to dalszy ciąg rozmowy, nie polecenie dla instalacji.
* `is_collective` – słowo zbiorcze („wszystkie”, „razem”, „łącznie”, „cały zakład”, „każda maszyna”, „w sumie”, „maszyn”) →
  wolno przyjąć `device: all`; bez niego router dopytuje (D4). „maszyny” jest dwuznaczne (mianownik l. mnogiej albo dopełniacz
  l. pojedynczej: „zużycie maszyny”), więc liczy się tylko z czasownikiem w l. mnogiej („zużyły”, „pobrały”, „zużywają”) albo
  po „wszystkie / które / jakie / te / obie” (review k4b pkt 1). Nazwane urządzenie ma pierwszeństwo (router).
"""
from __future__ import annotations

from .aliases import normalize

_IMPERATIVE_STEMS = ("potwierdz", "skasuj", "wylacz", "wlacz", "uruchom", "zatrzymaj", "ustaw", "zmien", "zresetuj", "wyslij")
IMPERATIVES = frozenset(s + end for s in _IMPERATIVE_STEMS for end in ("", "cie", "my"))
INFINITIVES = frozenset(("potwierdzic", "skasowac", "wylaczyc", "wlaczyc", "uruchomic", "zatrzymac", "ustawic", "zmienic",
                         "zresetowac", "wyslac"))
POLITE = frozenset(("prosze", "mozesz", "mozecie", "moglbys", "moglabys"))
OBJECT_PRONOUNS = frozenset(("mi", "nam", "to", "go", "je"))
# „zmień na …”, „zmień okres …” – zmiana pytania w wątku, nie sterowanie
CONVERSATION_AFTER = frozenset(("na", "okres", "zakres", "urzadzenie", "pytanie", "jednostke"))

COLLECTIVE_PREFIXES = ("wszystk", "lacznie", "razem")
EACH_OF = ("maszyn", "urzadz", "licznik")             # „każda maszyna”, „każdego urządzenia” (samo „każdy dzień” – nie)
COLLECTIVE_WORDS = frozenset(("maszyn", "maszynach", "maszynom", "maszynami", "urzadzen", "urzadzeniach",
                              "urzadzeniom", "urzadzeniami", "licznikow", "licznikach", "zaklad", "zakladu", "zakladzie",
                              "zakladem", "suma", "sumie", "sumarycznie", "sumaryczne", "sumaryczny"))
PLURAL_BEFORE = frozenset(("wszystkie", "ktore", "jakie", "te", "obie"))
# czasownik w l. mnogiej: przeszły niemęskoosobowy („zużyły”, „były”) albo teraźniejszy / przyszły („zużywają”, „pracują”, „będą”)
PLURAL_VERB_ENDINGS = ("ly", "aja", "uja", "oja", "eja")
NOT_VERBS = frozenset(("caly", "maly", "bialy", "zly", "goly", "smialy", "dojrzaly"))
PLURAL_VERBS = frozenset(("beda", "sa"))


def _plural_verb(tok: str) -> bool:
    if tok in PLURAL_VERBS:
        return True
    return len(tok) >= 4 and tok.endswith(PLURAL_VERB_ENDINGS) and tok not in NOT_VERBS


def is_command(question: str) -> bool:
    tokens = normalize(question).split()
    if not tokens:
        return False
    i = 0
    if tokens[0] in IMPERATIVES:
        verb_at = 0
    else:
        if tokens[0] == "czy" and len(tokens) > 1 and tokens[1] in POLITE:
            i = 2
        elif tokens[0] in POLITE:
            i = 1
        else:
            return False
        while i < len(tokens) and tokens[i] in OBJECT_PRONOUNS:
            i += 1
        if i >= len(tokens) or (tokens[i] not in INFINITIVES and tokens[i] not in IMPERATIVES):
            return False
        verb_at = i
    nxt = tokens[verb_at + 1] if verb_at + 1 < len(tokens) else ""
    if tokens[verb_at].startswith(("zmien", "ustaw")) and nxt in CONVERSATION_AFTER:
        return False
    return True


def is_collective(question: str) -> bool:
    tokens = normalize(question).split()
    for i, tok in enumerate(tokens):
        if tok.startswith(COLLECTIVE_PREFIXES):
            return True
        if tok.startswith("kazd") and i + 1 < len(tokens) and tokens[i + 1].startswith(EACH_OF):
            return True
        if tok in COLLECTIVE_WORDS:
            return True
        if tok == "maszyny" and ((i > 0 and tokens[i - 1] in PLURAL_BEFORE) or any(_plural_verb(t) for t in tokens)):
            return True
    return False
