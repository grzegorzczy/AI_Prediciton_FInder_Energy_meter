"""Okres nazwany w pytaniu (k4b, review k4 pkt 1): zamknięty słownik polskich wyrażeń dla rodzajów z D2.

Kod rozpoznaje okres tak jak aliasy urządzeń. Wynik ma dwa zastosowania:
  * podpowiedź dla modelu lokalnego („Period named in the question: …”, prompt.router_suffix);
  * rozstrzygnięcie przez kod (router): wyrażenie jednoznaczne, a model podał okres o innym zakresie → wygrywa kod (D1),
    w chat_log „okres z kodu” (tool_args.period_source = "code" + okres modelu).
Słownik pisany z D2 (rodzaje: now, today, yesterday, days_ago, this_week, last_week, last_n_days, last_n_hours, last_weekend,
this_month, last_month, month, day, range; od E6 „po powrocie” także this_year, last_year, year), z decyzjami U2 („w ostatnim tygodniu” = ostatnie 7 dni) i C7 („w ostatnim miesiącu”
= ostatnie 30 dni). Jednoznaczny = jeden okres w pytaniu i żadnego wyrażenia, którego słownik nie umie przełożyć na rodzaj z D2
(dzień tygodnia, pora dnia, godzina, przyszłość, kwartał, „ostatni rok”, „cały rok”, „rok temu”, „od wczoraj”…). Para „ten / poprzedni” (porównanie) → okres bieżący.
Normalizacja jak w aliasach (małe litery, bez polskich znaków), ale daty zostają w całości („1.12.2026”, „2026-12-01”).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

_PL = str.maketrans({"ł": "l", "Ł": "l"})
_TOKEN = re.compile(r"\d+(?:[.\-:/]\d+)*|[a-z]+")

NUMBER_WORDS = {
    "jeden": 1, "jednego": 1, "jednym": 1, "jedna": 1,
    "dwa": 2, "dwoch": 2, "dwu": 2, "dwoma": 2, "dwie": 2,
    "trzy": 3, "trzech": 3, "trzema": 3,
    "cztery": 4, "czterech": 4, "czterema": 4,
    "piec": 5, "pieciu": 5,
    "szesc": 6, "szesciu": 6,
    "siedem": 7, "siedmiu": 7,
    "osiem": 8, "osmiu": 8,
    "dziewiec": 9, "dziewieciu": 9,
    "dziesiec": 10, "dziesieciu": 10,
    "czternascie": 14, "czternastu": 14,
    "trzydziesci": 30, "trzydziestu": 30,
}
MONTH_FORMS = {
    1: ("styczen", "stycznia", "styczniu", "styczniem"),
    2: ("luty", "lutego", "lutym"),
    3: ("marzec", "marca", "marcu", "marcem"),
    4: ("kwiecien", "kwietnia", "kwietniu", "kwietniem"),
    5: ("maj", "maja", "maju", "majem"),
    6: ("czerwiec", "czerwca", "czerwcu", "czerwcem"),
    7: ("lipiec", "lipca", "lipcu", "lipcem"),
    8: ("sierpien", "sierpnia", "sierpniu", "sierpniem"),
    9: ("wrzesien", "wrzesnia", "wrzesniu", "wrzesniem"),
    10: ("pazdziernik", "pazdziernika", "pazdzierniku", "pazdziernikiem"),
    11: ("listopad", "listopada", "listopadzie", "listopadem"),
    12: ("grudzien", "grudnia", "grudniu", "grudniem"),
}
MONTH_BY_FORM = {f: m for m, forms in MONTH_FORMS.items() for f in forms}

_NUM = r"(?:\d{1,4}|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"
_MON = r"(?:" + "|".join(sorted(MONTH_BY_FORM, key=len, reverse=True)) + r")"
_ISO = r"\d{4}-\d{1,2}-\d{1,2}"
_DOT = r"\d{1,2}\.\d{1,2}(?:\.\d{4})?"
_NAMED = r"\d{1,2} " + _MON + r"(?: \d{4})?"
_DATE = rf"(?:{_ISO}|{_DOT}|{_NAMED})"
_WEEK = r"(?:tydzien|tygodnia|tygodniu|tygodniem)"
_MONTH_WORD = r"(?:miesiac|miesiaca|miesiacu|miesiacem)"
_THIS = r"(?:ten|tym|tego|biezac\w*|obecn\w*)"
_PREV = r"(?:zeszl\w*|poprzedni\w*|ubiegl\w*)"
_LAST = r"ostatni\w*"
_YEAR_WORD = r"(?:rok|roku|rokiem)"
_YEAR = r"(?P<y>20\d{2})"
# Sama liczba po przyimku („w 2026”) jest rokiem tylko na końcu pytania albo przed słowem łączącym – nie przed rzeczownikiem ani
# jednostką („z 2024 pomiarów”, „za 2000 zł”, „dla 2000 obr/min”) – i tylko dla lat od (bieżący − 10) do bieżącego (review 11.12).
_AFTER_BARE_YEAR = r"(?= (?:w|we|i|a|oraz|lub|albo|czy|niz|do|vs|ile|jak\w*|byl\w*) |$)"
BARE_YEAR_BACK = 10

# (wzorzec, rodzaj albo None = wyrażenie niejednoznaczne). Kolejność bez znaczenia: krótsze trafienie zawarte w dłuższym odpada.
_RULES: tuple[tuple[str, str | None], ...] = (
    (rf"od (?P<a>{_ISO}|{_DOT}|{_NAMED}|\d{{1,2}}) do (?P<b>{_DATE})", "range"),
    (rf"(?P<d>{_DATE})", "day"),
    (rf"(?:w|we|za|z|dla|przez|na|caly|calym|calego|i|oraz|lub|albo|a) (?P<m>{_MON})(?: (?P<y>\d{{4}}))?", "month"),
    (rf"(?P<m>{_MON}) (?P<y>\d{{4}})", "month"),
    (r"(?P<iso>\d{4}-\d{1,2})", "month"),
    (r"teraz|obecnie|aktualn\w*|w tej chwili|w tym momencie", "now"),
    (r"dzis|dzisiaj|dzisiejsz\w*|od polnocy", "today"),
    (r"wczoraj|wczorajsz\w*", "yesterday"),
    (r"przedwczoraj|przedwczorajsz\w*", "days_ago_2"),
    (rf"(?P<n>{_NUM}) (?:dni|dzien) temu", "days_ago"),
    (rf"{_THIS} {_WEEK}|od poniedzialku", "this_week"),
    (rf"{_PREV} {_WEEK}", "last_week"),
    (rf"{_LAST} {_WEEK}", "last_n_days_7"),
    (rf"{_LAST} {_MONTH_WORD}", "last_n_days_30"),
    (rf"{_LAST} (?P<n>{_NUM}) (?:dni|dniach|dniami|dob|dobach|dobami)", "last_n_days"),
    (rf"{_LAST} (?P<n>{_NUM}) (?:godzin\w*|h)", "last_n_hours"),
    (rf"{_LAST} (?:godzine|godziny|godzinie)", "last_n_hours_1"),
    (rf"{_LAST} (?:doba|dobe|doby|dobie)", "last_n_hours_24"),
    (rf"(?:{_LAST}|{_PREV}) weekend\w*|weekend\w*", "last_weekend"),
    (rf"{_THIS} {_MONTH_WORD}|od poczatku miesiaca", "this_month"),
    (rf"{_PREV} {_MONTH_WORD}", "last_month"),
    # rok (E6 po powrocie): „w tym roku”, „od początku roku”, „w zeszłym roku”, „w 2026”, „w 2026 roku”, „w roku 2026”, „za rok 2026”
    (rf"{_THIS} {_YEAR_WORD}|od poczatku roku", "this_year"),
    (rf"{_PREV} {_YEAR_WORD}", "last_year"),
    (rf"(?:w|we|za|z|dla) (?:cal\w+ )?{_YEAR_WORD} {_YEAR}", "year"),
    (rf"(?:w|we|za|z|dla) (?:cal\w+ )?{_YEAR} (?:{_YEAR_WORD}|r)", "year"),
    (rf"{_YEAR_WORD} {_YEAR}", "year"),
    (rf"{_YEAR} (?:{_YEAR_WORD}|r)", "year"),
    (rf"(?:w|we|za|z|dla) (?:cal\w+ )?{_YEAR}{_AFTER_BARE_YEAR}", "year_bare"),
    # niejednoznaczne: rodzaju z D2 nie da się ustalić bez zgadywania – kod nie rozstrzyga
    (r"(?:ten|tym|najblizsz\w*|przyszl\w*|nastepn\w*|kazd\w*|ktor\w*) weekend\w*", None),
    (r"poniedzialek|wtorek|wtorku|sroda|srode|srody|czwartek|czwartku|piatek|piatku|sobota|sobote|soboty|sobotach"
     r"|niedziela|niedziele|niedzieli|niedzielach", None),
    (r"rano|rankiem|wieczor\w*|w nocy|noca|nocna|po poludniu|przed poludniem|poludni\w*|o godzinie|miedzy", None),
    (r"\d{1,2}:\d{2}", None),
    (r"jutr\w*|pojutrz\w*|przyszl\w*|nastepn\w*|najblizsz\w*|do konca", None),
    # „w ostatnim roku”, „przez ostatni rok”, „ostatnie 12 miesięcy” = ostatnie 365 pełnych dób (decyzja 11.12, odp. 3)
    (rf"{_LAST} {_YEAR_WORD}|{_LAST} (?:12|dwanascie|dwunastu) miesi[ae]c\w*", "last_n_days_365"),
    (rf"{_LAST} {_YEAR_WORD} (?:kalendarz\w*|obrotow\w*|obrachunkow\w*|rozliczeniow\w*)", None),
    # „cały rok”, „w skali roku” – dopytanie przyciskami (`year_question`); reszta niejednoznaczna bez podpowiedzi
    (rf"(?:tydzien|miesiac|rok|kwartal) temu|kwartal\w*|pol roku|(?:caly|calym|calego) (?:rok|roku)"
     r"|w skali roku|w ciagu roku|rocznie|roczn\w+", None),
    # „od 2025 roku”, „do 2025”, „po / przed 2026 rokiem”, „od zeszłego roku”, „w I połowie 2026”, „w tygodniu 50” – nie cały rok
    (rf"(?:od|do|po|przed) (?:{_YEAR_WORD} )?20\d{{2}}(?: (?:{_YEAR_WORD}|r))?|(?:od|do|po|przed) (?:{_THIS}|{_PREV}|{_LAST}) {_YEAR_WORD}"
     rf"|polow\w+|polrocz\w+|{_WEEK} \d{{1,2}} 20\d{{2}}", None),
    (rf"(?:od|do) {_MON}|od (?:wczoraj|przedwczoraj)\w*", None),
)
_COMPILED = tuple((re.compile(rf"(?<!\S)(?:{p})(?!\S)"), kind) for p, kind in _RULES)
_PAIRS = {frozenset({"this_week", "last_week"}): "this_week", frozenset({"this_month", "last_month"}): "this_month",
          frozenset({"today", "yesterday"}): "today", frozenset({"this_year", "last_year"}): "this_year"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_PL).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(_TOKEN.findall(text))


@dataclass(frozen=True)
class PeriodHit:
    period: dict | None              # None – wyrażenie niejednoznaczne
    text: str                        # dopasowany fragment (po normalizacji)
    start: int
    end: int


@dataclass(frozen=True)
class PeriodFound:
    hits: tuple[PeriodHit, ...] = ()
    periods: tuple[dict, ...] = field(default=())       # różne okresy jednoznacznych trafień, w kolejności w pytaniu
    decisive: dict | None = None                         # okres, który rozstrzyga kod (albo None)


def _int(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    return NUMBER_WORDS.get(token)


def _latest(month: int, day: int | None, today: date) -> int:
    """Rok bez podanego roku: najpóźniejszy, w którym ta data (miesiąc) nie jest w przyszłości."""
    d = date(today.year, month, day or 1)
    return today.year if d <= today else today.year - 1


def _date(text: str, today: date, *, month: int | None = None, year: int | None = None) -> date | None:
    """Data z „2026-12-01”, „1.12(.2026)”, „1 grudnia (2026)” albo samej liczby dnia (miesiąc i rok z drugiej daty zakresu)."""
    try:
        if re.fullmatch(_ISO, text):
            y, m, d = (int(x) for x in text.split("-"))
            return date(y, m, d)
        if re.fullmatch(_DOT, text):
            parts = [int(x) for x in text.split(".")]
            d, m = parts[0], parts[1]
            y = parts[2] if len(parts) == 3 else (year or _latest(m, d, today))
            return date(y, m, d)
        words = text.split()
        if len(words) >= 2 and words[1] in MONTH_BY_FORM:
            d, m = int(words[0]), MONTH_BY_FORM[words[1]]
            y = int(words[2]) if len(words) == 3 else (year or _latest(m, d, today))
            return date(y, m, d)
        if text.isdigit() and month is not None and year is not None:
            return date(year, month, int(text))
    except ValueError:
        return None
    return None


def _period(kind: str, m: re.Match, today: date) -> dict | None:
    g = m.groupdict()
    if kind == "range":
        b = _date(g["b"], today)
        if b is None:
            return None
        a = _date(g["a"], today, month=b.month, year=b.year)
        if a is None:
            return None
        if a > b and not re.search(r"\d{4}", g["a"]):            # „od 20 grudnia do 5 stycznia” – początek rok wcześniej
            a = a.replace(year=a.year - 1)
        return {"kind": "range", "from": a.isoformat(), "to": b.isoformat()} if a <= b else None
    if kind == "day":
        d = _date(g["d"], today)
        return {"kind": "day", "date": d.isoformat()} if d else None
    if kind == "month":
        if g.get("iso"):
            y, mo = (int(x) for x in g["iso"].split("-"))
        else:
            mo = MONTH_BY_FORM[g["m"]]
            y = int(g["y"]) if g.get("y") else _latest(mo, None, today)
        return {"kind": "month", "date": f"{y:04d}-{mo:02d}"} if 1 <= mo <= 12 else None
    if kind == "year":
        return {"kind": "year", "date": g["y"]}
    if kind == "year_bare":
        return {"kind": "year", "date": g["y"]} if today.year - BARE_YEAR_BACK <= int(g["y"]) <= today.year else None
    if kind in ("days_ago", "last_n_days", "last_n_hours"):
        n = _int(g["n"])
        return {"kind": kind, "n": n} if n else None
    if kind == "days_ago_2":
        return {"kind": "days_ago", "n": 2}
    if kind.startswith(("last_n_days_", "last_n_hours_")):
        base, n = kind.rsplit("_", 1)
        return {"kind": base, "n": int(n)}
    return {"kind": kind}


def find(question: str, now: datetime) -> PeriodFound:
    """Okresy nazwane w pytaniu. `now` – świadome strefy, w strefie zakładu (rok miesiąca bez roku, daty bez roku)."""
    text = normalize(question)
    today = now.date()
    raw: list[PeriodHit] = []
    for rx, kind in _COMPILED:
        for m in rx.finditer(text):
            period = None if kind is None else _period(kind, m, today)
            if kind is not None and period is None:
                continue                              # np. „31.02” – nie data
            raw.append(PeriodHit(period, m.group(0), m.start(), m.end()))
    # trafienie zawarte w dłuższym odpada („w ostatni weekend” ≠ dodatkowo „weekend”; „od 1 do 5 grudnia” ≠ „5 grudnia”)
    hits = [h for h in raw if not any(o is not h and o.start <= h.start and h.end <= o.end
                                      and (o.end - o.start) > (h.end - h.start) for o in raw)]
    # rok, który jest częścią daty albo miesiąca („w listopadzie 2026 roku”, „1 grudnia 2026 r.”), nie jest osobnym okresem
    hits = [h for h in hits if not ((h.period or {}).get("kind") == "year" and any(
        o is not h and o.period is not None and o.period.get("kind") != "year" and o.start < h.end and h.start < o.end
        for o in hits))]
    hits = sorted({(h.start, h.end, repr(h.period)): h for h in hits}.values(), key=lambda h: (h.start, h.end))
    periods: list[dict] = []
    for h in hits:
        if h.period is not None and h.period not in periods:
            periods.append(h.period)
    decisive = None
    if not any(h.period is None for h in hits):
        if len(periods) == 1:
            decisive = periods[0]
        elif len(periods) == 2 and all(len(p) == 1 for p in periods):
            current = _PAIRS.get(frozenset(p["kind"] for p in periods))
            if current:                               # „w tym tygodniu w porównaniu z zeszłym tygodniem”
                decisive = {"kind": current}
                periods = [decisive]
    return PeriodFound(tuple(hits), tuple(periods), decisive)


_PER_YEAR = re.compile(r"(?<!\S)w skali (?:calego )?roku(?!\S)")
_WHOLE_YEAR = re.compile(r"(?<!\S)(?:caly|calym|calego) (?:rok|roku)(?!\S)")


def year_question(question: str, now: datetime) -> str | None:
    """„Cały rok” (`whole_year`) albo „w skali roku” (`per_year`) bez żadnego jednoznacznego okresu w pytaniu – router dopytuje
    przyciskami (decyzja 11.12, odp. 3). „W całym 2026 roku”, „cały zeszły rok” mają okres i tu nie trafiają."""
    if find(question, now).periods:
        return None
    text = normalize(question)
    if _PER_YEAR.search(text):
        return "per_year"
    return "whole_year" if _WHOLE_YEAR.search(text) else None


def month_named(question: str, now: datetime) -> dict | None:
    """Ścieżka SQL (k5): dokładnie jedna nazwa miesiąca w pytaniu, w dowolnej formie, także bez przyimka („3 dni listopada”) →
    ten miesiąc (najpóźniejszy, który nie jest w przyszłości). Tylko podpowiedź dat dla zapytania SQL – router używa `find`.
    Bez podpowiedzi: rok w pytaniu (rozstrzyga `find`), „mają” (forma „maja” = czasownik)."""
    tokens = normalize(question).split()
    if any(re.fullmatch(r"\d{4}", t) for t in tokens):
        return None
    months = {MONTH_BY_FORM[t] for t in tokens if t in MONTH_BY_FORM and t != "maja"}
    if len(months) != 1:
        return None
    month = months.pop()
    return {"kind": "month", "date": f"{_latest(month, None, now.date()):04d}-{month:02d}"}
