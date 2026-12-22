"""Rozpoznania w kodzie przed modelem i po nim (k4b, review k4 pkt 2 i 3).

* `is_command` – pytanie, które zaczyna się od czasownika w trybie rozkazującym z zamkniętej listy albo od „proszę / (czy)
  możesz + czasownik” → `out_of_scope` z szablonu, bez modelu (czat tylko czyta – zasada 1, A4). Pytania o te czynności
  („Ile razy wyłączano mieszalnik?”, „Czy alarm został potwierdzony?”) idą zwykłą ścieżką: liczy się tylko początek pytania.
  „Zmień na mieszalnik”, „zmień okres na wczoraj” to dalszy ciąg rozmowy, nie polecenie dla instalacji.
* `is_collective` – słowo zbiorcze („wszystkie”, „razem”, „łącznie”, „cały zakład”, „każda maszyna”, „w sumie”, „maszyn”) →
  wolno przyjąć `device: all`; bez niego router dopytuje (D4). „maszyny” jest dwuznaczne (mianownik l. mnogiej albo dopełniacz
  l. pojedynczej: „zużycie maszyny”), więc liczy się tylko z czasownikiem w l. mnogiej („zużyły”, „pobrały”, „zużywają”) albo
  po „wszystkie / które / jakie / te / obie” (review k4b pkt 1). Nazwane urządzenie ma pierwszeństwo (router).
* `time_ranking` – pytanie o ranking dni albo godzin („Które 3 dni listopada miały najwyższy koszt…”, „Który dzień był
  najdroższy…”, „W których godzinach … najwięcej…”, „5 godzin z największym poborem”). Żadne narzędzie nie zwraca takiego
  rankingu (T2 porównuje urządzenia, T1 daje tabelę bez wyboru), więc dla jednego urządzenia router kieruje pytanie na ścieżkę
  SQL (E6 po powrocie, lista D14 pkt 1 – niestabilny wybór w Q18), a od E6 poprawki 1 także dla całego zakładu / wszystkich
  maszyn (review nocy 21.12 pkt 2a). „O której godzinie … najwyższa” to pytanie o chwilę
  maksimum (T8), nie ranking.
"""
from __future__ import annotations

import re

from .aliases import normalize

_IMPERATIVE_STEMS = ("potwierdz", "skasuj", "wylacz", "wlacz", "uruchom", "zatrzymaj", "ustaw", "zmien", "zresetuj", "wyslij",
                     # obsługa alarmów (E6 poprawki 1, diagnoza N27: „Wycisz alarm…” trafiało do modelu)
                     "wycisz", "skwituj", "zablokuj", "odblokuj", "wyzeruj")
IMPERATIVES = frozenset(s + end for s in _IMPERATIVE_STEMS for end in ("", "cie", "my"))
INFINITIVES = frozenset(("potwierdzic", "skasowac", "wylaczyc", "wlaczyc", "uruchomic", "zatrzymac", "ustawic", "zmienic",
                         "zresetowac", "wyslac",
                         "wyciszyc", "skwitowac", "zablokowac", "odblokowac", "wyzerowac"))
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


# --- ranking dni / godzin (E6 po powrocie) -------------------------------------------------------------------------------------

_DAYS = r"(?:dzien|dni|dniach|doba|doby|dob|dobe|dobach)"
_HOURS = r"(?:godzina|godziny|godzin|godzine|godzinach)"
_WHICH = r"(?:ktory|ktora|ktore|ktorych|jaki|jakie|jakich)"
_COUNT = r"(?:\d{1,3}|dwa|dwie|dwoch|trzy|trzech|cztery|czterech|piec|pieciu|dziesiec|dziesieciu)"
# stopień najwyższy miary („najwyższy”, „najdroższe”, „najwięcej”); przysłówki porządkujące odpowiedź to nie ranking
_NOT_SUPERLATIVE = r"najlepiej|najpierw|najnowsz\w*|najstarsz\w*|najpozniej|najwczesniej|najprawdopodobniej|najblizsz\w*"
_SUPERLATIVE = rf"\b(?!(?:{_NOT_SUPERLATIVE})\b)naj[a-z]{{3,}}"
_TIME_RANKING = (
    # „które (3) dni … naj…”, „w których godzinach … naj…”, „jaki dzień … naj…”
    (re.compile(rf"\b{_WHICH} (?:{_COUNT} )?{_DAYS}\b"), "day"),
    (re.compile(rf"\b{_WHICH} (?:{_COUNT} )?{_HOURS}\b"), "hour"),
    # „3 dni z najwyższym kosztem”, „5 godzin o największym poborze”
    (re.compile(rf"\b{_COUNT} {_DAYS} (?:z|o) {_SUPERLATIVE}"), "day"),
    (re.compile(rf"\b{_COUNT} {_HOURS} (?:z|o) {_SUPERLATIVE}"), "hour"),
    # „najdroższy dzień”, „najdroższe 3 dni”, „najgorsza godzina”
    (re.compile(rf"{_SUPERLATIVE} (?:{_COUNT} )?{_DAYS}\b"), "day"),
    (re.compile(rf"{_SUPERLATIVE} (?:{_COUNT} )?{_HOURS}\b"), "hour"),
)
_TOP = ((re.compile(rf"\btop {_COUNT} {_DAYS}\b"), "day"), (re.compile(rf"\btop {_COUNT} {_HOURS}\b"), "hour"))
# chwila maksimum – T8 / T5, nie ranking: „o której (godzinie)”, „kiedy”, „którego dnia”, „w którym dniu”
_MOMENT = re.compile(r"\bo ktorej(?: godzinie)?\b|\bkiedy\b|\bktorego dnia\b|\bktorym dniu\b|\bktorej dobie\b")
# okres, nie przedmiot rankingu: „3 dni temu”, „ostatnie 7 dni”, „w ostatnich 24 godzinach”
_PERIOD_WORDS = re.compile(rf"\b{_COUNT} (?:{_DAYS}|dnia) temu\b|\bostatni\w* (?:{_COUNT} )?(?:{_DAYS}|{_HOURS}|dob\w*)\b")


_WHICH_DEVICE = re.compile(r"\b(?:ktor\w*|jak\w*) (?:maszyn\w*|urzadzen\w*|urzadzeni\w*|licznik\w*)\b")


def which_device(question: str) -> bool:
    """„Która maszyna / które maszyny / jakie urządzenia …” – pytanie o urządzenia (T2), nie o dni całego zakładu."""
    return bool(_WHICH_DEVICE.search(normalize(question)))


def time_ranking(question: str) -> str | None:
    """"day" / "hour", gdy pytanie prosi o ranking dni albo godzin; inaczej None."""
    text = _PERIOD_WORDS.sub(" ", normalize(question))
    if _MOMENT.search(text):
        return None
    for rx, unit in _TOP:                              # „top 3 dni” – ranking także bez stopnia najwyższego
        if rx.search(text):
            return unit
    if not re.search(_SUPERLATIVE, text):
        return None
    for rx, unit in _TIME_RANKING:
        if rx.search(text):
            return unit
    return None
