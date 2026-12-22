"""Odpowiedź czatu z szablonu (D8) – liczby wyłącznie z wyniku narzędzia, nigdy od modelu.

Każda odpowiedź: 1–3 zdania z liczbami w polskim formacie (przecinek dziesiętny, spacja tysięcy, d.mm.rrrr, czas lokalny),
tabela do `limits.table_rows` wierszy (reszta – CSV), zakres w datach, narzędzie i parametry, pewność, źródło danych
(dane rzeczywiste / „(SYMULACJA)” jak w Grafanie), model i czas odpowiedzi.
Zasady treści: brak danych ≠ zero ≠ postój (pokrycie i szacunek z uzupełnieniem), stawki tymczasowe – dopisek;
zasada twarda 8 – szacowana liczba dni do przekroczenia progu z przedziałem, słowa z FORBIDDEN nigdy (test).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from . import catalog
from .labels import CATEGORY_PL, DAY_TYPE_PL, LEVEL_PL, SEVERITY_PL, STATE_PL, ZONE_PL  # noqa: F401 – labels.py

NBSP = " "
FORBIDDEN = ("awaria nastąpi", "przewidywanie awarii", "przewidujemy awarię", "przewidywana awaria", "prognoza awarii",
             "awarię przewidujemy")
TREND_REASON_PL = {"slope": "drgania nie rosną", "too_few_days": "za mało dób pracy", "weak_fit": "słabe dopasowanie"}
MEASURE_PL = {"energy": "zużycie energii", "cost": "koszt energii", "idle_minutes": "minuty biegu jałowego (strata)",
              "idle_cost": "koszt biegu jałowego (strata)", "off_hours_energy": "energia poza godzinami pracy"}
REPORT_PL = {"energy_daily": "zużycie i koszt dzień po dniu", "energy_hourly": "zużycie i koszt godzina po godzinie",
             "events": "zdarzenia", "pump_daily": "pompa dzień po dniu", "state_periods": "przedziały stanów",
             "measurement_hourly": "wielkość mierzona godzina po godzinie"}
DECIMALS = {"W": 0, "var": 0, "VA": 0, "": 3, "V": 1, "A": 2, "Hz": 2, "%": 1, "°": 1, "°C": 1, "s": 0, "varh": 1,
            "mm/s": 2, "m³/h": 1, "rpm": 0}


# --- formaty ---------------------------------------------------------------------------------------------------------------------

def num(x: Any, decimals: int = 1) -> str:
    """Liczba po polsku: przecinek dziesiętny, twarda spacja co 3 cyfry. None → „brak danych”."""
    if x is None:
        return "brak danych"
    text = f"{float(x):,.{decimals}f}".replace(",", " ").replace(".", ",").replace(" ", NBSP)
    return "0" + text[2:] if text.startswith("-0") and set(text[1:]) <= set("0,") else text


def pct(x: Any, decimals: int = 1) -> str:
    return "brak danych" if x is None else f"{num(x, decimals)}{NBSP}%"


def signed_pct(x: Any) -> str:
    return "brak danych" if x is None else ("+" if x > 0 else "") + pct(x)


def kwh(x: Any) -> str:
    return "brak danych" if x is None else f"{num(x, 1)}{NBSP}kWh"


def zl(x: Any) -> str:
    return "brak danych" if x is None else f"{num(x, 2)}{NBSP}zł"


def unit_value(x: Any, unit: str) -> str:
    if x is None:
        return "brak danych"
    text = num(x, DECIMALS.get(unit, 2))
    return f"{text}{NBSP}{unit}" if unit else text


def minutes(x: Any) -> str:
    return "brak danych" if x is None else f"{num(x, 0)}{NBSP}min"


def _dt(value: Any) -> datetime | None:
    if value is None:
        return None
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def date_text(d: date) -> str:
    return f"{d.day}.{d.month:02d}.{d.year}"


def dt_text(value: Any) -> str:
    t = _dt(value)
    return "brak" if t is None else f"{date_text(t.date())} {t.hour:02d}:{t.minute:02d}"


def hm(value: Any) -> str:
    t = _dt(value)
    return "brak" if t is None else f"{t.hour:02d}:{t.minute:02d}"


def period_text(period: dict | None) -> str | None:
    """Zakres zawsze w datach (D2): „od 1.12.2026 00:00 do 2.12.2026 00:00”; „teraz” – „stan na …”."""
    if not period:
        return None
    if period.get("kind") == "now" or period.get("from") == period.get("to"):
        return f"stan na {dt_text(period['from'])}"
    return f"od {dt_text(period['from'])} do {dt_text(period['to'])}"


def source_text(sources: list[str] | None) -> str:
    s = set(sources or ())
    if s == {"real"}:
        return "dane rzeczywiste"
    if s == {"sim"}:
        return "(SYMULACJA)"
    if s == {"real", "sim"}:
        return "dane rzeczywiste i (SYMULACJA)"
    return "brak danych o źródle"


def call_text(call: dict) -> str:
    """Narzędzie i parametry (D8) – bez wartości domyślnych, jak w historii wątku."""
    from .prompt import compact_call
    c = compact_call(call)
    tool = catalog.TOOL_BY_NAME[c["tool"]]
    return f"{tool.name} ({tool.id}) {json.dumps(c['args'], ensure_ascii=False, sort_keys=True)}"


# --- odpowiedź -------------------------------------------------------------------------------------------------------------------

@dataclass
class Answer:
    text: str                                         # 1–3 zdania z liczbami
    notes: list[str] = field(default_factory=list)    # pokrycie, stawki tymczasowe, pominięte urządzenia, objaśnienia
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    more_rows: int = 0                                # wiersze poza tabelą (są w CSV)
    period: str | None = None
    call: str | None = None
    confidence: str | None = None                     # „wysoka” (narzędzie) / „średnia” (SQL, k5)
    source: str | None = None
    model: str | None = None
    latency_s: float | None = None
    links: list[dict] = field(default_factory=list)   # {"title": nazwa pulpitu, "uid": uid Grafany} – adres w k6
    csv: dict | None = None                           # {"filename", "content", "valid_days"} – T10

    def full_text(self) -> str:
        """Cała karta odpowiedzi jako tekst (chat_log.answer, sprawdzenie fraz w harnessie)."""
        parts = [self.text, *self.notes]
        if self.headers:
            parts.append(" | ".join(self.headers))
            parts.extend(" | ".join(r) for r in self.rows)
            if self.more_rows:
                parts.append(f"… i {self.more_rows} wierszy więcej w pliku CSV")
        if self.period:
            parts.append(f"Zakres: {self.period}")
        if self.call:
            parts.append(f"Narzędzie: {self.call}")
        if self.confidence:
            parts.append(f"Pewność: {self.confidence}")
        if self.source:
            parts.append(f"Źródło: {self.source}")
        for link in self.links:
            parts.append(f"Pulpit w Grafanie: „{link['title']}”")
        if self.csv:
            parts.append(f"Plik CSV: {self.csv['filename']} (ważny {self.csv['valid_days']} dni)")
        meta = [m for m in (self.model, None if self.latency_s is None else f"czas odpowiedzi {num(self.latency_s, 1)}{NBSP}s")
                if m]
        if meta:
            parts.append(", ".join(meta))
        return "\n".join(p for p in parts if p)


def _wording_key(text: str) -> str:
    """Tekst do porównania z FORBIDDEN: małe litery bez polskich znaków, „_”, cudzysłowy i inne znaki → spacja (aliasy kolumn
    od modelu na ścieżce SQL: prognoza_awarii, "Przewidywana awaria" – review k5 W1)."""
    low = text.lower().translate(_PL_ASCII)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", low).split())


_PL_ASCII = str.maketrans("ąćęłńóśźż", "acelnoszz")


def check_wording(text: str) -> None:
    """Zasada twarda 8: zakazane sformułowania nigdy nie wychodzą (druga linia za testami szablonów)."""
    key = _wording_key(text)
    for phrase in FORBIDDEN:
        if _wording_key(phrase) in key:
            raise ValueError(f"zakazane sformułowanie w odpowiedzi: {phrase!r}")


def _table(answer: Answer, headers: list[str], rows: list[list[str]], limit: int) -> None:
    answer.headers = headers
    answer.rows = rows[:limit]
    answer.more_rows = max(0, len(rows) - limit)


def _name(cfg, device: str | None) -> str:
    if device in (None, "all"):
        return "wszystkie urządzenia"
    dev = cfg.devices.get(device)
    return dev.name if dev else device


def _coverage_note(cov: float | None, est_kwh: float | None, est_zl: float | None) -> str | None:
    if cov is None or cov >= 0.9995:
        return None
    if est_kwh is not None:
        return (f"Pomiar obejmuje {pct(cov * 100)} okresu (brak danych to nie zero); szacunek z uzupełnieniem: "
                f"{kwh(est_kwh)}, {zl(est_zl)}.")
    return f"Pomiar obejmuje {pct(cov * 100)} okresu (brak danych to nie zero) – za mało na szacunek z uzupełnieniem."


# Komunikaty okna (k6): rozgrzewanie modelu przy starcie usługi (review k4b pkt 3 – prefiks 4,8 tys. znaków, zimny start Z6
# do 204 s) i czekanie na ścieżkę SQL (review pomiaru, pkt 4 – p95 ≤ 90 s). Okno nie przyjmuje pytań do końca rozgrzewania.
WARMING_UP = "Model się uruchamia (ok. 3–4 min)."
SQL_WAIT = "Piszę zapytanie do bazy – to potrwa ok. 2 min."             # cel SQL p95 ≤ 150 s (review k5b)
PROVISIONAL_NOTE = "Koszt liczony na stawkach tymczasowych (jak na pulpicie „Koszty i stany”) – może się zmienić."


def _skipped_note(cfg, skipped: list[dict] | None) -> str | None:
    if not skipped:
        return None
    return "Pominięto: " + ", ".join(f"{s.get('name') or _name(cfg, s['device'])} (bez pomiaru energii)" for s in skipped) + "."


def _day_type_note(meta: dict) -> str | None:
    if meta.get("day_type"):
        return f"Typ dnia: {DAY_TYPE_PL.get(meta['day_type'], meta['day_type'])}."
    counts = meta.get("day_types") or {}
    if len(counts) > 1 or sum(counts.values()) > 1:
        return "Typy dni: " + ", ".join(f"{DAY_TYPE_PL.get(k, k)} {v}" for k, v in counts.items()) + "."
    return None


# --- szablony narzędzi -----------------------------------------------------------------------------------------------------------

def _no_energy(cfg, r) -> str:
    measured = [catalog.METRICS[m].label for m in r.meta.get("measured", []) if m in catalog.METRICS]
    return (f"{r.meta.get('name') or _name(cfg, r.args.get('device'))} nie ma pomiaru energii – zużycia ani kosztu nie podaję. "
            f"To urządzenie mierzy: {', '.join(measured)}.")


def _empty_range() -> str:
    return "Brak danych od północy – okres dopiero się zaczął, nie ma jeszcze pełnej minuty pomiaru."


FULL_DAYS_NOTE = "Okres dłuższy niż {days} dni liczony z danych dobowych – do ostatniej pełnej doby, bez dzisiejszej doby."
DATA_DAYS_NOTE = "Dane w bazie obejmują {days} z {expected} dób tego okresu (od {first}) – wynik dotyczy tylko tych dób."
DATA_FROM_NOTE = ("Dane od {first}: okres zaczyna się {start}, a wcześniejszych danych w bazie nie ma – wynik obejmuje "
                  "{days} z {expected} pełnych dób okresu.")
TRUNCATED_NOTE = ("Okres obcięty do {start} – {end}: pytanie wymienia rok {year}, a wcześniejsza część nie jest policzona. "
                  "Zapytaj o rok {year} osobno, np. dopisując do pytania „w {year} roku”.")
YEAR_STARTS_TODAY_NOTE = "Rok zaczął się dziś – wynik obejmuje tylko dzisiejszą dobę, od północy do teraz (jak „dziś”)."


def _long_period_notes(cfg, r) -> list[str]:
    m, out = r.meta, []
    dd = m.get("data_days")
    if m.get("full_days_only"):
        out.append(FULL_DAYS_NOTE.format(days=cfg.limits["minute_data_days"]))
    if dd and dd.get("first_day") and dd.get("from_day") and dd["first_day"] > dd["from_day"]:
        # E6 poprawki 1 (pkt 2d): okres zaczyna się przed pierwszymi danymi – wprost „dane od …”, przy każdej długości okresu
        start = (r.period or {}).get("from")              # faktyczny początek okresu z karty (np. „ostatnie 7 dni” od 10:00)
        start = date.fromisoformat(start[:10]) if start else date.fromisoformat(dd["from_day"])
        out.append(DATA_FROM_NOTE.format(first=date_text(date.fromisoformat(dd["first_day"])), start=date_text(start),
                                         days=dd["days"], expected=dd["expected"]))
    elif m.get("full_days_only") and dd and dd.get("first_day") and dd["days"] < dd["expected"]:
        out.append(DATA_DAYS_NOTE.format(days=dd["days"], expected=dd["expected"],
                                         first=date_text(date.fromisoformat(dd["first_day"]))))
    p = r.period or {}
    if p.get("kind") == "this_year" and p.get("from") and p.get("to") and p["from"][:10] == p["to"][:10]:
        out.append(YEAR_STARTS_TODAY_NOTE)
    return out


def _energy_summary(cfg, r, a: Answer, limit: int) -> None:
    s, m = r.summary, r.meta
    who = _name(cfg, r.args["device"])
    if r.args["device"] == "all":
        who = f"wszystkie urządzenia z pomiarem energii ({len(m.get('devices', []))})"
    if r.status == "no_data":
        a.text = f"Brak danych pomiarowych – {who} w tym okresie (brak danych to nie zero)."
    else:
        a.text = f"Zużycie energii – {who}: {kwh(s.get('energy_kwh'))}, koszt {zl(s.get('cost_zl'))}."
    prev = m.get("previous")
    if prev:
        ps = prev["summary"]
        a.text += (f" Poprzedni okres ({period_text(prev['period'])}): {kwh(ps.get('energy_kwh'))}, {zl(ps.get('cost_zl'))};"
                   f" zmiana zużycia {signed_pct(s.get('diff_energy_pct'))}, kosztu {signed_pct(s.get('diff_cost_pct'))}.")
    a.notes += [n for n in (_coverage_note(s.get("coverage"), s.get("energy_estimate_kwh"), s.get("cost_estimate_zl")),
                            PROVISIONAL_NOTE if s.get("price_provisional") else None, _skipped_note(cfg, m.get("skipped")),
                            _day_type_note(m)) if n]
    a.notes += _long_period_notes(cfg, r)
    gb = r.args.get("group_by", "none")
    if gb in ("day", "hour"):
        head = "Doba" if gb == "day" else "Godzina"
        rows = []
        for x in r.rows:
            label = date_text(date.fromisoformat(x["key"])) if gb == "day" else dt_text(x["key"])
            if not x.get("complete", True):
                label += " (niepełna)"
            rows.append([label, kwh(x["energy_kwh"]), zl(x["cost_zl"]), pct(None if x.get("coverage") is None
                                                                             else x["coverage"] * 100)])
        _table(a, [head, "Energia", "Koszt", "Pokrycie"], rows, limit)
        if any(not x.get("complete", True) for x in r.rows):
            a.notes.append("Skrajne okresy oznaczone „niepełna” obejmują tylko część doby lub godziny.")
    elif gb in ("state", "zone", "shift"):
        names = {"state": STATE_PL, "zone": ZONE_PL, "shift": {"": "poza zmianą"}}[gb]
        head = {"state": "Stan", "zone": "Strefa", "shift": "Zmiana"}[gb]
        _table(a, [head, "Energia", "Koszt"], [[names.get(x["key"], str(x["key"])), kwh(x["energy_kwh"]), zl(x["cost_zl"])]
                                              for x in r.rows], limit)
    elif gb == "component":
        _table(a, ["Składnik ceny", "Koszt"], [[str(x["key"]), zl(x["cost_zl"])] for x in r.rows], limit)
    elif r.args["device"] == "all":
        _table(a, ["Urządzenie", "Energia", "Koszt", "Udział w koszcie"],
               [[d["name"], kwh(d["energy_kwh"]), zl(d["cost_zl"]), pct(d.get("share_cost_pct"))]
                for d in m.get("devices", [])], limit)


def _ranking(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    unit = s["unit"]
    fmt = {"kWh": kwh, "zł": zl, "min": minutes}[unit]
    if r.status == "no_data" or not r.rows:
        a.text = f"Brak danych do rankingu ({MEASURE_PL[s['measure']]}) w tym okresie."
    else:
        top = r.rows[0]
        a.text = (f"Najwięcej – {MEASURE_PL[s['measure']]}: {top['name']}, {fmt(top['value'])} "
                  f"({pct(top.get('share_pct'))} sumy). Suma wszystkich urządzeń: {fmt(s.get('total'))}.")
    _table(a, ["Miejsce", "Urządzenie", MEASURE_PL[s["measure"]].capitalize(), "Udział"],
           [[str(x["rank"]), x["name"], fmt(x["value"]), pct(x.get("share_pct"))] for x in r.rows], limit)
    low = [x["name"] for x in r.rows if x.get("coverage") is not None and x["coverage"] < 0.9995]
    if low:
        a.notes.append(f"Niepełne pokrycie pomiarem (brak danych to nie zero): {', '.join(low)}.")
    if r.meta.get("price_provisional") and unit == "zł":
        a.notes.append(PROVISIONAL_NOTE)
    note = _skipped_note(cfg, r.meta.get("skipped"))
    if note:
        a.notes.append(note)


def _idle_off_hours(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    who = _name(cfg, r.args["device"])
    a.text = (f"{who.capitalize() if r.args['device'] == 'all' else who}: bieg jałowy w czasie zmiany (strata) "
              f"{minutes(s['idle_waste_min'])}, {kwh(s['idle_waste_kwh'])}, {zl(s['idle_waste_zl'])}. Poza godzinami pracy: "
              f"czuwanie (postój) {kwh(s['standby_kwh'])}, {zl(s['standby_zl'])}; zostawione w pracy lub na biegu jałowym "
              f"{minutes(s['left_on_min'])}, {kwh(s['left_on_kwh'])}, {zl(s['left_on_zl'])}.")
    if s.get("base_power_w") is not None:
        a.text += f" Moc bazowa (mediana poza pracą): {unit_value(s['base_power_w'], 'W')}."
    cov = s.get("coverage")
    if cov is not None and cov < 0.9995:
        a.notes.append(f"Pomiar obejmuje {pct(cov * 100)} okresu (brak danych to nie zero).")
    if s.get("price_provisional"):
        a.notes.append(PROVISIONAL_NOTE)
    note = _skipped_note(cfg, r.meta.get("skipped"))
    if note:
        a.notes.append(note)
    if r.rows and "key" in r.rows[0]:
        first = [date_text(date.fromisoformat(x["key"])) for x in r.rows]
    else:
        first = [x["name"] for x in r.rows]
    _table(a, ["Doba" if r.rows and "key" in r.rows[0] else "Urządzenie", "Strata biegu jałowego", "Czuwanie",
               "Zostawione"],
           [[f, f"{minutes(x['idle_waste_min'])}, {zl(x['idle_waste_zl'])}", kwh(x["standby_kwh"]),
             f"{minutes(x['left_on_min'])}, {kwh(x['left_on_kwh'])}"] for f, x in zip(first, r.rows)], limit)


def _device_status(cfg, r, a: Answer, limit: int) -> None:
    counts = r.summary.get("states", {})
    order = ("run", "idle", "off", "no_data")
    parts = [f"{STATE_PL[k]} {counts[k]}" for k in order if counts.get(k)]
    if len(r.rows) == 1:
        x = r.rows[0]
        a.text = f"{x['name']}: {STATE_PL.get(x['state'], x['state'])}"
        if x["state"] == "no_data":
            a.text += " (ostatnia policzona minuta starsza niż 5 min – brak danych to nie postój)"
        a.text += "."
    else:
        a.text = f"Stan {len(r.rows)} urządzeń: " + ", ".join(parts) + "."
    if r.summary.get("open_events"):
        a.text += f" Otwarte zdarzenia: {r.summary['open_events']}."
    rows = []
    for x in r.rows:
        if x["kind"] == "pump":
            value = f"drgania {unit_value(x.get('vibration_mm_s'), 'mm/s')}"
        else:
            value = f"moc {unit_value(x.get('power_w'), 'W')}"
        age = "brak odczytu" if x.get("reading_age_s") is None else f"{dt_text(x['last_reading'])} ({num(x['reading_age_s'], 0)} s temu)"
        ev = str(x["open_events"]) + (f" ({SEVERITY_PL.get(x['worst_open_severity'])})" if x.get("worst_open_severity") else "")
        src = "rzeczywiste" if x["source"] == "real" else "SYMULACJA"
        rows.append([x["name"], STATE_PL.get(x["state"], x["state"]), value, age, ev, src])
    _table(a, ["Urządzenie", "Stan", "Wartość", "Ostatni odczyt", "Otwarte zdarzenia", "Dane"], rows, limit)


def _state_periods(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    if "devices" in s and len(s) == 1:
        a.text = f"Czas w stanach – {s['devices']} urządzeń."
        _table(a, ["Urządzenie", "Praca", "Bieg jałowy", "Postój", "Brak danych", "Pierwsza praca", "Ostatnia praca"],
               [[x["name"], minutes(x["minutes"].get("run", 0)), minutes(x["minutes"].get("idle", 0)),
                 minutes(x["minutes"].get("off", 0)), minutes(x["missing_minutes"] + x["minutes"].get("no_data", 0)),
                 hm(x["first_run_start"]), hm(x["last_run_end"])] for x in r.rows], limit)
        return
    name = r.meta.get("name") or _name(cfg, r.args["device"])
    if r.status == "no_data":
        a.text = f"{name}: brak danych o stanach w tym okresie (brak danych to nie postój)."
        return
    mins = s.get("minutes", {})
    if s.get("first_run_start"):
        a.text = (f"{name}: pierwsza praca od {dt_text(s['first_run_start'])}, ostatnia praca do {dt_text(s['last_run_end'])} "
                  f"({s['run_intervals']} przedziałów pracy).")
    else:
        a.text = f"{name}: w tym okresie bez pracy."
    a.text += " Czas w stanach: " + ", ".join(f"{STATE_PL[k]} {minutes(v)}" for k, v in mins.items()) + "."
    missing = s.get("missing_minutes", 0)
    if missing:
        a.notes.append(f"Brak danych przez {minutes(missing)} (to nie postój).")
    if r.args.get("state"):
        a.notes.append(f"Pokazane tylko przedziały: {STATE_PL[r.args['state']]} – {s.get('state_intervals', 0)}, "
                       f"łącznie {minutes(s.get('state_minutes', 0))}.")
    _table(a, ["Stan", "Od", "Do", "Czas"], [[STATE_PL.get(x["state"], x["state"]), dt_text(x["start"]), dt_text(x["end"]),
                                              minutes(x["minutes"])] for x in r.rows], limit)


def _events(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    when = "otwarte teraz" if r.args.get("open_only") else "w okresie"
    if not s["count"]:
        a.text = f"Brak zdarzeń ({when})."
        return
    cats = s["by_category"]
    a.text = (f"Zdarzenia {when}: {s['count']} (maszynowe {cats.get('machine', 0)}, toru danych {cats.get('data', 0)}); "
              f"otwarte teraz: {s['open']}.")
    _table(a, ["Otwarte od", "Zamknięte", "Urządzenie", "Kategoria", "Waga", "Opis"],
           [[dt_text(x["opened_at"]), "otwarte" if x["is_open"] else dt_text(x["closed_at"]), x["device_name"],
             CATEGORY_PL.get(x["category"], x["category"]), SEVERITY_PL.get(x["severity"], x["severity"]), x["message"] or ""]
            for x in r.rows], limit)


def forecast_sentence(trend: dict | None, unit: str = "mm/s") -> str:
    """Zasada twarda 8 (D8): „szacowana liczba dni (kalendarzowych) do przekroczenia progu …: X (od A do B), czyli ok. dd.mm”.
    Data = południe doby trendu + X dni (jak kafelek pulpitu „Pompa”). Brak liczby – powód po polsku."""
    if not trend:
        return "Brak obliczeń trendu drgań – szacowanej liczby dni do przekroczenia progu nie podaję."
    target = "brak danych" if trend.get("target") is None else f"{num(trend['target'], 1)}{NBSP}{unit}"
    day = date.fromisoformat(trend["local_day"])
    if trend["status"] == "target_reached":
        return (f"Próg {target} został już przekroczony (mediana doby {date_text(day)}) – szacowanej liczby dni nie podaję; "
                "zob. pulpit „Alarmy”.")
    if trend["status"] == "ok" and trend.get("days_to_target") is not None and float(trend["days_to_target"]) < 0.05:
        # liczba dni ≤ 0 nie jest prognozą (review 11.12) – trend doszedł do progu, zdarzenia rozstrzygają o poziomie
        return (f"Według trendu drgania są przy progu {target} (stan na {date_text(day)}) – szacowanej liczby dni nie podaję; "
                "zob. pulpit „Alarmy”.")
    if trend["status"] != "ok" or trend.get("days_to_target") is None:
        reason = TREND_REASON_PL.get(trend.get("reason"), "brak trendu wzrostowego")
        return f"Brak trendu ({reason}, doba {date_text(day)}) – szacowanej liczby dni do przekroczenia progu {target} nie podaję."
    noon = datetime.combine(day, datetime.min.time()) + timedelta(hours=12)
    at = noon + timedelta(days=float(trend["days_to_target"]))
    if trend.get("upper_open") or trend.get("days_upper") is None:
        bounds = f"co najmniej {num(trend['days_lower'], 1)}, przedział otwarty z góry"
    else:
        bounds = f"od {num(trend['days_lower'], 1)} do {num(trend['days_upper'], 1)}"
    return (f"Szacowana liczba dni (kalendarzowych) do przekroczenia progu {target}: {num(trend['days_to_target'], 1)} "
            f"({bounds}), czyli ok. {at.day}.{at.month:02d} (stan na {date_text(day)}).")


def threshold_exceeded_sentence(x: dict) -> str:
    """Krok 1a (a): otwarty Alarm krytyczny z drgań – próg przekroczony, od kiedy i z jaką wartością; liczby dni nie ma
    (ostatni wiersz trendu jest z końca poprzedniej doby i mógłby dać „0,4 dnia” przy przekroczonym progu)."""
    unit = x.get("unit") or "mm/s"
    worst = "" if x.get("value_worst") is None else f"; najwyższa mediana 15 min pracy {unit_value(x['value_worst'], unit)}"
    return (f"Próg {num(x['threshold'], 1)}{NBSP}{unit} został przekroczony {dt_text(x['since'])} – alarm krytyczny drgań jest "
            f"nadal otwarty{worst}; szacowanej liczby dni do przekroczenia progu nie podaję.")


def learning_sentence(x: dict) -> str:
    """Krok 1a (b): okno nauki modelu po wymianie łożyska (zdarzenie model_unavailable, reason window_open)."""
    return (f"Trwa uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – do "
            f"{date_text(date.fromisoformat(x['last_day']))}; ocena odchylenia od "
            f"{date_text(date.fromisoformat(x['scoring_from']))}.")


def forecast_after_replacement(trend: dict | None, learning: dict) -> str:
    """Trend po wymianie łożyska: wiersz sprzed wymiany (stare łożysko) nie jest prognozą dla nowego."""
    first = date_text(date.fromisoformat(learning["train_from"]))
    if not trend or trend.get("before_replacement"):
        return (f"Trend drgań jest liczony od nowa od {first} – szacowanej liczby dni do przekroczenia progu jeszcze nie podaję "
                "(ostatnie obliczenie dotyczy poprzedniego łożyska).")
    if trend["status"] == "no_trend" and trend.get("reason") == "too_few_days":
        return (f"Trend drgań jest liczony od nowa od {first} (za mało dób pracy nowego łożyska, doba "
                f"{date_text(date.fromisoformat(trend['local_day']))}) – szacowanej liczby dni do przekroczenia progu jeszcze nie podaję.")
    return forecast_sentence(trend)


def _pump_condition(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    name = r.meta.get("name") or _name(cfg, r.args["device"])
    learning, exceeded = s.get("model_learning"), s.get("threshold_exceeded")
    a.text = (f"{name}: poziom oceny – {LEVEL_PL.get(s['level'], s['level'])}. Drgania (ostatnia godzina pracy) "
              f"{unit_value(s.get('vibration_mm_s'), 'mm/s')}, temperatura łożyska {unit_value(s.get('bearing_temperature_c'), '°C')}"
              f"{'' if s.get('running_now') else ' (pompa teraz nie pracuje)'}. ")
    if exceeded:
        a.text += threshold_exceeded_sentence(exceeded) + (" " + learning_sentence(learning) if learning else "")
    elif learning:
        a.text += learning_sentence(learning) + " " + forecast_after_replacement(s.get("trend"), learning)
    else:
        a.text += forecast_sentence(s.get("trend"))
    an = s.get("anomaly")
    if an:
        a.notes.append(f"Odchylenie od stanu zdrowego (wykrywanie anomalii): {an['outside_minutes']} z {an['scored_minutes']} "
                       f"ostatnich ocenionych minut poza progiem.")
    for e in s.get("open_machine_events", []):
        since = e.get("since") or e["opened_at"]
        level_since = "" if since == e["opened_at"] else f" (obecny poziom od {dt_text(since)})"
        a.notes.append(f"Otwarte zdarzenie od {dt_text(e['opened_at'])}{level_since}: "
                       f"{SEVERITY_PL.get(e['severity'], e['severity'])} – {e['message'] or e['kind']}.")
    if r.rows:
        _table(a, ["Doba", "Mediana drgań", "Szacowana liczba dni", "Przedział"],
               [[date_text(date.fromisoformat(x["local_day"])), unit_value(x["day_median"], "mm/s"),
                 "poprzednie łożysko" if x.get("before_replacement") else
                 "przy progu" if x["days_to_target"] is not None and float(x["days_to_target"]) < 0.05 else
                 num(x["days_to_target"], 1) if x["days_to_target"] is not None else TREND_REASON_PL.get(x["reason"], "—"),
                 "—" if x["days_lower"] is None or x.get("before_replacement") else (f"od {num(x['days_lower'], 1)}" + (
                     "" if x["upper_open"] or x["days_upper"] is None else f" do {num(x['days_upper'], 1)}"))]
                for x in r.rows], limit)


def _measurement_stats(cfg, r, a: Answer, limit: int) -> None:
    m, s = r.meta, r.summary
    label, unit = m["label"], m["unit"]
    agg = r.args.get("agg", "all")
    if r.args["period"]["kind"] == "now":
        if len(r.rows) == 1:
            x = r.rows[0]
            a.text = (f"{label.capitalize()} teraz – {x['name']}: {unit_value(x['value'], unit)}" +
                      ("" if x["at"] is None else f" (odczyt {dt_text(x['at'])}, {num(x['age_s'], 0)} s temu)") + ".")
        else:
            a.text = f"{label.capitalize()} teraz – {len(r.rows)} urządzeń."
            _table(a, ["Urządzenie", "Wartość", "Odczyt"], [[x["name"], unit_value(x["value"], unit), dt_text(x["at"])]
                                                           for x in r.rows], limit)
        return
    if "devices" in s and len(r.rows) and "device" in r.rows[0]:
        a.text = f"{label.capitalize()} – {len(r.rows)} urządzeń."
        _table(a, ["Urządzenie", "Minimum", "Średnia", "Maksimum"],
               [[x["name"], unit_value(x.get("min"), unit), unit_value(x.get("avg"), unit), unit_value(x.get("max"), unit)]
                for x in r.rows], limit)
        return
    name = _name(cfg, r.args["device"])
    if r.status == "no_data":
        a.text = f"{label.capitalize()} – {name}: brak danych w tym okresie."
        return
    if "outside_minutes" in s:
        b = s["band"]
        a.text = (f"{label.capitalize()} – {name}: poza pasmem {num(b['low'], 2)}–{num(b['high'], 2)}{NBSP}{unit} przez "
                  f"{minutes(s['outside_minutes'])} z {minutes(s['data_minutes'])} z danymi.")
        a.notes.append("Pasmo orientacyjne (zmienne pulpitu „Jakość energii”), nie ocena zgodności z normą.")
        return
    if "sum_pos_varh" in s:
        a.text = (f"Energia bierna – {name}: pobrana (Q > 0) {unit_value(s['sum_pos_varh'], 'varh')}, oddana (Q < 0) "
                  f"{unit_value(s['sum_neg_varh'], 'varh')}.")
        return
    if r.args["metric"] == "reactive_ratio":
        a.text = f"Stosunek mocy biernej do czynnej (Q/P) – {name}: {num(s.get('avg'), 3)}."
        return
    parts = []
    if agg in ("min", "all"):
        parts.append(f"minimum {unit_value(s.get('min'), unit)} ({dt_text(s.get('at_min'))})")
    if agg in ("avg", "all") and s.get("avg") is not None:
        parts.append(f"średnia {unit_value(s.get('avg'), unit)}")
    if agg in ("max", "all"):
        parts.append(f"maksimum {unit_value(s.get('max'), unit)} ({dt_text(s.get('at_max'))})")
    a.text = f"{label.capitalize()} – {name}: " + ", ".join(parts) + "."
    if s.get("extremes_from") == "bucket_avg" and agg in ("min", "max", "all"):
        a.notes.append("Minimum i maksimum ze średnich minutowych lub godzinowych (agregat nie przechowuje skrajnych próbek).")
    prev = m.get("previous")
    if prev and s.get("diff_avg_pct") is not None:
        p = prev["summary"].get(r.args["device"], {})
        a.text += (f" Poprzedni okres ({period_text(prev['period'])}): średnia {unit_value(p.get('avg'), unit)}; "
                   f"zmiana {signed_pct(s['diff_avg_pct'])}.")
    if r.rows:
        hourly = r.args.get("group_by") == "hour"
        _table(a, ["Godzina" if hourly else "Doba", "Minimum", "Średnia", "Maksimum"],
               [[dt_text(x["key"]) if hourly else date_text(date.fromisoformat(x["key"])), unit_value(x["min"], unit),
                 unit_value(x["avg"], unit), unit_value(x["max"], unit)] for x in r.rows], limit)


def _data_quality(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    a.text = (f"Jakość danych: błędy licznika {num(s['meter_error_s'], 0)}{NBSP}s, brak próbek (przerwy) "
              f"{num(s['gap_s'], 0)}{NBSP}s, najniższe pokrycie {pct(None if s['min_coverage'] is None else s['min_coverage'] * 100)}"
              f"; zdarzenia toru danych: {len(s['data_events'])}.")
    br = s.get("breakdown")
    if br is None:
        a.notes.append(f"Okres dłuższy niż {r.meta.get('codes_limit_days', 31)} dni – dobowe sumy bez rozbicia na kody błędów.")
    else:
        link = br.get("plc_link") or {}
        if link.get("samples"):
            a.notes.append(f"Łącze PLC–licznik: {link['bad_samples']} z {link['samples']} próbek ze statusem błędu.")
        for dev, d in br.items():
            if dev == "plc_link" or not isinstance(d, dict):
                continue
            if d.get("error_codes"):
                a.notes.append(f"{_name(cfg, dev)} – kody błędów licznika: " +
                               ", ".join(f"{c['code']} ({c['samples']} próbek)" for c in d["error_codes"]) + ".")
    for w in s.get("data_windows", []):
        a.notes.append(f"Okno danych: {w['description'] or w['kind']} ({dt_text(w['start'])} – {dt_text(w['end'])}).")
    _table(a, ["Urządzenie", "Pokrycie", "Błędy licznika", "Przerwy"],
           [[x["name"], pct(None if x["coverage"] is None else x["coverage"] * 100),
             "—" if x.get("meter_error_s") is None else f"{num(x['meter_error_s'], 0)}{NBSP}s",
             "—" if x.get("gap_s") is None else f"{num(x['gap_s'], 0)}{NBSP}s"] for x in r.rows], limit)


def _csv_report(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    if r.status == "no_data":
        a.text = f"Raport CSV „{REPORT_PL.get(s['report'], s['report'])}”: brak danych w tym okresie."
        return
    a.text = (f"Raport CSV „{REPORT_PL.get(s['report'], s['report'])}”: {s['rows']} wierszy, plik {s['filename']} "
              f"(separator „;”, przecinek dziesiętny). Poniżej pierwsze wiersze.")
    a.csv = {"filename": s["filename"], "content": r.meta.get("csv", ""), "valid_days": r.meta.get("valid_days", 7)}
    cols = s["columns"]
    from .tools.reports import fmt as csv_fmt
    _table(a, cols, [[csv_fmt(x.get(c)) for c in cols] for x in r.rows], limit)
    a.more_rows = max(0, s["rows"] - len(a.rows))
    note = _skipped_note(cfg, r.meta.get("skipped"))
    if note:
        a.notes.append(note)


def _energy_forecast(cfg, r, a: Answer, limit: int) -> None:
    s = r.summary
    when = "do końca tego miesiąca" if r.args.get("month", "current") == "current" else "na przyszły miesiąc"
    if r.status == "too_few_days":
        h = r.meta.get("history", {})
        a.text = (f"Za mało danych na szacunek {when}: {h.get('full_days', 0)} pełnych dób z co najmniej 14 potrzebnych.")
        return
    a.text = (f"Szacunek zużycia {when} – {_name(cfg, r.args.get('device'))}: {kwh(s['energy_kwh'])} "
              f"(od {kwh(s['energy_low_kwh'])} do {kwh(s['energy_high_kwh'])}), koszt ok. {zl(s['cost_zl'])} "
              f"(od {zl(s['cost_low_zl'])} do {zl(s['cost_high_zl'])}).")
    if r.args.get("month", "current") == "current":
        a.text += f" W tym zmierzone od 1. dnia miesiąca: {kwh(s['measured_kwh'])}."
    a.notes.append("To szacunek: średnia doba danego typu (roboczy / sobota / niedziela i święto) z ostatnich 28 dób × liczba "
                   "pozostałych dób; przedział z 10. i 90. percentyla dób.")
    if s.get("interval_clamped_types"):
        a.notes.append("Przedział domknięty do średniej – odstająca doba przesunęła średnią poza percentyle.")
    if s.get("types_without_history"):
        a.notes.append("Dla typów dni bez historii użyto średniej wszystkich dób.")
    if s.get("price_provisional"):
        a.notes.append(PROVISIONAL_NOTE)


TEMPLATES = {"energy_summary": _energy_summary, "ranking": _ranking, "idle_off_hours": _idle_off_hours,
             "device_status": _device_status, "state_periods": _state_periods, "events": _events,
             "pump_condition": _pump_condition, "measurement_stats": _measurement_stats, "data_quality": _data_quality,
             "csv_report": _csv_report, "energy_forecast": _energy_forecast}


def render(cfg, result, call: dict, *, model: str | None = None, latency_s: float | None = None) -> Answer:
    """Karta odpowiedzi dla wyniku narzędzia (ToolResult). call – wywołanie po catalog.validate (do „Narzędzie: …”)."""
    a = Answer(text="", period=period_text(result.period), call=call_text(call), confidence="wysoka",
               source=source_text(result.meta.get("sources") or ([result.meta["sources"]] if isinstance(
                   result.meta.get("sources"), str) else None)), model=model, latency_s=latency_s)
    if result.status == "no_energy_measurement":
        a.text = _no_energy(cfg, result)
        a.source = source_text([result.meta.get("source")]) if result.meta.get("source") else a.source
    elif result.status == "empty_range":
        a.text = _empty_range()
    else:
        TEMPLATES[result.tool](cfg, result, a, int(cfg.limits["table_rows"]))
    check_wording(a.full_text())
    return a


# --- odpowiedzi bez narzędzia ------------------------------------------------------------------------------------------------------

def refusal(reason: str, examples: list[str]) -> Answer:
    """out_of_scope (D4): stała odpowiedź + 3 przykładowe pytania. Polecenia – czat tylko czyta (A4)."""
    if reason == "command":
        text = "Czat tylko odczytuje dane – nie wykonuje poleceń (sterowanie, potwierdzanie alarmów)."
    else:
        text = "Odpowiadam tylko na pytania o dane z zakładu: energia i koszty, stany maszyn, zdarzenia, pompa, jakość danych."
    return Answer(text=text, notes=["Możesz zapytać na przykład: " + "; ".join(f"„{e}”" for e in examples[:3]) + "."])


SQL_NOTE = ("Odpowiedź z zapytania SQL napisanego przez model i sprawdzonego przez walidator (tylko widoki chat_*, tylko odczyt) – "
            "sprawdź, czy liczy to, o co pytasz.")
SQL_CANNOT = "Nie umiem odpowiedzieć na to pytanie – zapytanie do bazy nie powiodło się."


def sql_value(v: Any) -> str:
    """Komórka wyniku SQL po polsku (D8): liczby z przecinkiem, daty jak w innych odpowiedziach, NULL = brak danych."""
    if v is None:
        return "brak danych"
    if isinstance(v, bool):
        return "tak" if v else "nie"
    if isinstance(v, datetime):
        return dt_text(v)
    if isinstance(v, date):
        return date_text(v)
    if isinstance(v, int):
        return num(v, 0)
    if isinstance(v, (float, Decimal)):
        return num(v, 0 if float(v).is_integer() and abs(float(v)) >= 1000 else 2)
    return str(v)


def sql_answer(columns: list[str], rows: list[tuple], sql: str, limit: int = 20) -> Answer:
    """Ścieżka SQL (D5): wynik w tabeli ≤ 20 wierszy, pewność „średnia”, zapytanie widoczne pod odpowiedzią."""
    n = len(rows)
    if n == 0:
        text = "Zapytanie nie zwróciło żadnego wiersza – brak danych spełniających warunki pytania."
    elif n == 1 and len(columns) == 1:
        text = f"Wynik: {sql_value(rows[0][0])} ({columns[0]})."
    else:
        text = f"Wynik zapytania do bazy – {n} {_rows_word(n)}."
    answer = Answer(text=text, notes=[SQL_NOTE], confidence="średnia")
    if n and not (n == 1 and len(columns) == 1):
        answer.headers = list(columns)
        answer.rows = [[sql_value(v) for v in r] for r in rows[:limit]]
        if n > limit:
            answer.notes.append(f"Pokazano {limit} pierwszych z {n} wierszy.")
    answer.notes.append(f"Zapytanie: {sql}")
    return answer


def _rows_word(n: int) -> str:
    if n == 1:
        return "wiersz"
    return "wiersze" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "wierszy"


def link_answer(entry: dict) -> Answer:
    """Odpowiedź z katalogu odpowiedzi (config/chat.yaml: link_answers) – odesłanie do pulpitu w Grafanie (L7, L8, L9)."""
    return Answer(text=entry["text"], links=[{"title": entry["dashboard_title"], "uid": entry["dashboard"]}],
                  confidence="wysoka")


def message(text: str, notes: list[str] | None = None) -> Answer:
    """Komunikat (dopytanie, błąd, okres za długi) – bez liczb z bazy."""
    a = Answer(text=text, notes=list(notes or ()))
    check_wording(a.full_text())
    return a
