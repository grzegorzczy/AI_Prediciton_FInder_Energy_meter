"""Harness pytań testowych czatu (E6 D13): tests/chat_questions.yaml przez router → narzędzia → szablony, sprawdzenia (a)–(d).

  (a) narzędzie (dla dopytania / odmowy – właściwa reakcja),
  (b) urządzenie i RODZAJ okresu w wywołaniu modelu (daty liczy kod – osobne testy),
  (c) liczby = zapytanie referencyjne tests/chat_reference.sql w tej samej chwili (tolerancja 0,1 % albo ostatnia cyfra),
      liczby z wyniku widoczne w tekście odpowiedzi,
  (d) frazy wymagane i zakazane (D8), wpis chat_log przechodzi chatlog.check.

Model: atrapa (FakeProvider ze scenariuszem `fake` z pliku pytań – k4, cała ścieżka bez modelu) albo prawdziwy dostawca
(Ollama – Z6, Z8, k8). Każde pytanie w nowej rozmowie; R3 („A przedwczoraj?”) w wątku po Q01.
Harness tylko czyta: narzędzia przez połączenie app_chat (tylko odczyt, limit czasu), referencje przez osobne połączenie
(na produkcji – app_reader, SELECT). Użycie: tests/chat/test_harness_db.py (atrapa, aip-test) i `run_harness` z innym dostawcą.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import yaml

REPO = Path(__file__).resolve().parents[1]
QUESTIONS = REPO / "tests" / "chat_questions.yaml"
REFERENCE = REPO / "tests" / "chat_reference.sql"
REL_TOL = 0.001
SECTIONS = ("questions", "reserve", "variants")
# Zbiór niewidziany (review k4, przed Z8): tests/chat_holdout.yaml, sekcja `holdout`, sprawdzane tylko (a) i (b) – bez liczb i fraz.
HOLDOUT = REPO / "tests" / "chat_holdout.yaml"
HOLDOUT_SECTION = "holdout"
REPORT_SECTIONS = SECTIONS + (HOLDOUT_SECTION,)
HOLDOUT_KEYS = ("id", "question", "tool", "device", "period")

FORMATS: dict[str, Callable[[Any], str]] = {}


def _formats():
    if not FORMATS:
        from chat import render
        FORMATS.update({"kwh": render.kwh, "zl": render.zl, "signed_pct": render.signed_pct, "minutes": render.minutes,
                        "mm_s": lambda x: render.unit_value(x, "mm/s"), "celsius": lambda x: render.unit_value(x, "°C"),
                        "volt": lambda x: render.unit_value(x, "V"), "days": lambda x: render.num(x, 1)})
    return FORMATS


# --- pliki ---------------------------------------------------------------------------------------------------------------------

def load_questions(path: Path = QUESTIONS) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    out = []
    for section in SECTIONS:
        for q in data.get(section) or ():
            out.append({**q, "section": section})
    return out


def load_holdout(path: Path = HOLDOUT) -> list[dict]:
    """Pytania zbioru niewidzianego (brak pliku = pusta lista). Wymagane klucze: HOLDOUT_KEYS (device / period mogą być null)."""
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    out = []
    for q in data.get(HOLDOUT_SECTION) or ():
        missing = [k for k in HOLDOUT_KEYS if k not in q]
        if missing:
            raise ValueError(f"{path.name}: {q.get('id', '?')} – brak kluczy {missing}")
        out.append({**q, "section": HOLDOUT_SECTION})
    return out


def load_reference(path: Path = REFERENCE) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for block in re.split(r"^-- name: ", text, flags=re.MULTILINE)[1:]:
        name, _, body = block.partition("\n")
        out[name.strip()] = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("--")).strip()
    return out


def _as_list(x) -> list:
    return list(x) if isinstance(x, (list, tuple)) else [x]


def fake_call(q: dict) -> dict:
    """Wywołanie, które zwraca atrapa modelu: pierwsze oczekiwane narzędzie + argumenty `fake`."""
    return {"tool": _as_list(q["tool"])[0], "args": dict(q.get("fake") or {})}


def fake_script(questions: list[dict]) -> dict[str, dict]:
    return {q["question"].strip(): fake_call(q) for q in questions}


def fake_sql_script(questions: list[dict]) -> dict[str, str]:
    """Ścieżka SQL na atrapie (k5): pytanie → zapytanie `fake_sql` z pliku pytań."""
    return {q["question"].strip(): q["fake_sql"] for q in questions if q.get("fake_sql")}


# --- wynik ---------------------------------------------------------------------------------------------------------------------

@dataclass
class QuestionResult:
    id: str
    section: str
    question: str
    counts: bool
    a: bool = False
    b: bool = False
    c: bool | None = None                             # None – bez liczb do sprawdzenia
    d: bool | None = False                            # None – pytanie czeka na ścieżkę (pending)
    pending: str | None = None                        # krok, w którym pytanie dostanie ścieżkę (Q18 → k5)
    status: str | None = None
    call: dict | None = None
    answer: str = ""
    latency_s: float = 0.0
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # zaliczone inaczej niż wprost (okres równoważny, dopytanie przez kod)
    only_ab: bool = False                             # zbiór niewidziany: tylko (a) i (b)

    @property
    def passed(self) -> bool:
        if self.only_ab:
            return self.a and self.b
        return self.pending is None and self.a and self.b and self.c is not False and self.d

    @property
    def passed_bcd(self) -> bool:
        return self.pending is None and self.b and self.c is not False and self.d

    def line(self) -> str:
        mark = lambda v: "–" if v is None else ("ok" if v else "NIE")   # noqa: E731
        head = f"{self.id:5} a={mark(self.a)} b={mark(self.b)} c={mark(self.c)} d={mark(self.d)} {self.latency_s:5.1f}s"
        if self.pending:
            head += f" [ścieżka w {self.pending}]"
        if self.problems:
            head += "  " + "; ".join(self.problems)
            if self.call is not None:
                from chat.prompt import compact_call
                head += f"  [wywołanie: {compact_call(self.call)}]"
        if self.notes:
            head += "  (uwagi: " + "; ".join(self.notes) + ")"
        return head


@dataclass
class Report:
    results: list[QuestionResult]
    model: str

    def criterion(self) -> tuple[int, int]:
        main = [r for r in self.results if r.counts]
        return sum(r.passed for r in main), len(main)

    def text(self) -> str:
        ok, n = self.criterion()
        lines = [f"Model: {self.model}. Kryterium (Q01–Q20, a–d): {ok}/{n}."]
        for section in REPORT_SECTIONS:
            part = [r for r in self.results if r.section == section]
            if part:
                scope = " (a, b)" if section == HOLDOUT_SECTION else ""
                lines.append(f"{section}{scope}: {sum(r.passed for r in part)}/{len(part)}")
                lines.extend("  " + r.line() for r in part)
        return "\n".join(lines)


# --- przebieg ------------------------------------------------------------------------------------------------------------------

class Harness:
    def __init__(self, cfg, router, reference_conn, now: datetime, *, tz: str = "Europe/Warsaw", session: str = "harness"):
        self.cfg = cfg
        self.router = router
        self.ref_conn = reference_conn
        self.now = now
        self.tz = tz
        self.session = session
        self.refs = load_reference()

    def run(self, questions: list[dict]) -> list[QuestionResult]:
        by_id = {q["id"]: q for q in questions}
        return [self.run_one(q, by_id) for q in questions]

    def run_one(self, q: dict, by_id: dict | None = None) -> QuestionResult:
        res = QuestionResult(q["id"], q["section"], q["question"], bool(q.get("counts_for_criterion")),
                             pending=q.get("pending"), only_ab=q["section"] == HOLDOUT_SECTION)
        thread = self.router.new_thread()
        t0 = time.monotonic()
        try:
            if q.get("after"):                        # R3: pytanie w wątku po wskazanym (nowa rozmowa dla pary)
                prev = (by_id or {})[q["after"]]
                self.router.ask(prev["question"], thread, self.now, session_id=self.session)
            first = self.router.ask(q["question"], thread, self.now, session_id=self.session)
            res.call = first.call
            res.status = first.status
            self._check_choice(q, first, res)
            final = self._follow_choices(q, first, thread, res)
        except Exception as exc:                      # noqa: BLE001 – błąd = pytanie niezaliczone, reszta biegnie dalej
            res.problems.append(f"wyjątek {type(exc).__name__}: {exc}")
            res.latency_s = time.monotonic() - t0
            return res
        res.latency_s = time.monotonic() - t0
        res.answer = final.answer.full_text()
        res.status = final.status
        if res.pending or res.only_ab:
            res.d = None
            return res
        res.c = self._check_numbers(q, final, res)
        res.d = self._check_phrases(q, [first, final], res)
        return res

    # (a) i (b) – pierwsza decyzja modelu
    def _check_choice(self, q: dict, out, res: QuestionResult) -> None:
        call = out.call
        tools = _as_list(q["tool"])
        if call is None:
            errors = [e.error for e in out.log if getattr(e, "error", None)]
            res.problems.append(f"brak wywołania (status {out.status}" + (f": {errors[-1]}" if errors else "") + ")")
            return
        res.a = call["tool"] in tools
        if not res.a:
            res.problems.append(f"narzędzie {call['tool']} zamiast {tools}")
            return
        if call["tool"] in ("clarify", "out_of_scope", "sql"):
            res.b = True
            return
        args = call["args"]
        if getattr(out, "period_from_code", None) is not None:    # k4b: okres rozstrzygnął kod (D1) – widoczne w raporcie
            model_period = out.period_from_code["model_period"]
            res.notes.append(f"okres z kodu (model: {(model_period or {}).get('kind', 'brak')})")
        devices = _as_list(q.get("device"))
        kinds = _as_list(q.get("period"))
        dev_ok = args.get("device") in devices
        if not dev_ok and devices == [None] and out.status == "clarify" and (q.get("choose") or res.only_ab):
            dev_ok = True                             # Q20: model zgadł urządzenie, ale kod dopytał z listą (D4) – reakcja właściwa
            res.notes.append(f"model podał {args.get('device')}, dopytał kod")
        period = args.get("period")
        kind_ok = (period or {}).get("kind") in kinds if period else None in kinds
        if not kind_ok and period and (q.get("fake") or {}).get("period"):
            same = self._same_range(period, q["fake"]["period"])
            if same:
                kind_ok = True                        # „wczoraj” jako days_ago 1, „w listopadzie” jako last_month – ten sam zakres
                res.notes.append(f"okres {period['kind']} = {kinds[0]} (ten sam zakres)")
        res.b = dev_ok and kind_ok
        if not dev_ok:
            res.problems.append(f"urządzenie {args.get('device')} zamiast {devices}")
        if not kind_ok:
            res.problems.append(f"okres {(period or {}).get('kind')} zamiast {kinds}")

    def _same_range(self, a: dict, b: dict) -> bool:
        from zoneinfo import ZoneInfo

        from chat import periods
        tz = ZoneInfo(self.tz)
        try:
            ra, rb = periods.resolve(a, self.now, tz), periods.resolve(b, self.now, tz)
        except Exception:                             # noqa: BLE001 – niepoprawny okres = różny
            return False
        return (ra.start, ra.end) == (rb.start, rb.end)

    def _follow_choices(self, q: dict, out, thread, res: QuestionResult):
        labels = _as_list(q["choose"]) if q.get("choose") else []
        if labels:
            # Q20: najpierw dopytanie z listą do wyboru i bez liczb (D13), potem wybór i wynik
            if out.status != "clarify" or len(out.choices) < 2:
                res.problems.append(f"oczekiwane dopytanie z wyborem, jest {out.status}")
                res.b = False
            elif re.search(r"\d", out.answer.text):
                res.problems.append("dopytanie zawiera liczby")
                res.b = False
        for label in labels:
            if out.status != "clarify":
                break
            choice = next((c for c in out.choices if label.lower() in c.label.lower()), None)
            if choice is None:
                res.problems.append(f"brak przycisku {label!r} w {[c.label for c in out.choices]}")
                return out
            if choice.call is not None:
                out = self.router.choose(choice, q["question"], thread, self.now, session_id=self.session)
            else:
                out = self.router.ask(choice.question, thread, self.now, session_id=self.session)
        return out

    # (c) – liczby
    def _check_numbers(self, q: dict, out, res: QuestionResult) -> bool | None:
        checks = [c for c in _as_list(q.get("check") or {}) if c]
        numeric = [c for c in checks if c.get("ref") or c.get("equals") or c.get("shown") or c.get("mode")]
        if not numeric:
            return None
        if out.status != "ok" or out.result is None:
            res.problems.append(f"brak wyniku do sprawdzenia liczb (status {out.status})")
            return False
        ok = True
        text = out.answer.full_text()
        for chk in numeric:
            try:
                ok &= self._check_block(chk, out, text, res)
            except Exception as exc:                  # noqa: BLE001
                res.problems.append(f"sprawdzenie {chk.get('ref')}: {type(exc).__name__}: {exc}")
                ok = False
        return ok

    def _check_block(self, chk: dict, out, text: str, res: QuestionResult) -> bool:
        r = out.result
        ok = True
        mode = chk.get("mode")
        if mode == "sql":
            return self._check_sql(chk, out, res)
        if mode == "ranking":
            rows = self._ref(chk["ref"], self._params(chk.get("params", {}), out))
            m = chk["measure"]
            exp = sorted(rows, key=lambda e: (e[m] is None, -(e[m] or 0)))
            got = [row["device"] for row in r.rows]
            by_dev = {e["device_id"]: e[m] for e in rows}
            # kolejność wg wartości; przy remisie (równe wartości) kolejność urządzeń dowolna – po powrocie (6), k8 Q05
            if not got or any(d not in by_dev for d in got) or len(set(got)) != len(got) or not all(
                    _tie_equal(by_dev[d], e[m]) for d, e in zip(got, exp)):
                res.problems.append(f"kolejność {got} ≠ referencja {[e['device_id'] for e in exp]}")
                ok = False
            for row in r.rows:
                if row["device"] in by_dev:
                    ok &= self._same(f"{row['device']}.{m}", row["value"], by_dev[row["device"]], res)
        elif mode == "status":
            got = {row["device"]: row for row in r.rows}
            for dev in chk["devices"]:
                (e,) = self._ref(chk["ref"], {"device": dev})
                if dev not in got or got[dev]["state"] != e["state"]:
                    res.problems.append(f"stan {dev}: {got.get(dev, {}).get('state')} ≠ {e['state']}")
                    ok = False
                else:
                    ok &= self._same(f"{dev}.wiek", got[dev]["reading_age_s"], float(e["reading_age_s"]), res, abs_tol=1)
        elif mode == "ids":
            exp = sorted(e["id"] for e in self._ref(chk["ref"], self._params(chk.get("params", {}), out)))
            got = sorted(row["id"] for row in r.rows)
            if got != exp:
                res.problems.append(f"zdarzenia {got} ≠ referencja {exp}")
                ok = False
        elif chk.get("ref"):
            rows = self._ref(chk["ref"], self._params(chk.get("params", {}), out))
            if len(rows) != 1:
                res.problems.append(f"{chk['ref']}: {len(rows)} wierszy referencji")
                return False
            e = rows[0]
            for path, column in chk.get("pairs", ()):
                ok &= self._same(path, resolve(r, path), e[column], res)
        for path, expected in (chk.get("equals") or {}).items():
            got = resolve(r, path)
            if got != expected:
                res.problems.append(f"{path} = {got} ≠ {expected}")
                ok = False
        fmt = _formats()
        for path, kind in chk.get("shown", ()):
            shown = fmt[kind](resolve(r, path))
            if shown not in text:
                res.problems.append(f"w odpowiedzi brak „{shown}” ({path})")
                ok = False
        return ok

    def _check_sql(self, chk: dict, out, res: QuestionResult) -> bool:
        """Ścieżka SQL (k5): nazwy kolumn pisze model, więc porównanie po wartościach, nie po nazwach.
        value – kolumna liczby w referencji; key (opcjonalnie) – kolumna klucza (np. doba): wiersz wyniku musi zawierać klucz
        z referencji i liczbę tego klucza; top – liczby wyniku = największe liczby referencji (remisy dopuszczalne w dowolnej
        kolejności kluczy); n – dokładna liczba wierszy."""
        ref = self._ref(chk["ref"], self._params(chk.get("params", {}), out))
        rows = list(out.result.rows)
        ok = True
        n = chk.get("n")
        if not rows or (n is not None and len(rows) != n) or len(rows) > len(ref):
            res.problems.append(f"SQL: {len(rows)} wierszy (oczekiwane {n or f'1–{len(ref)}'})")
            return False
        vcol, kcol = chk["value"], chk.get("key")
        by_key = {_key(e[kcol]): e[vcol] for e in ref} if kcol else {}
        got_values = []
        for i, row in enumerate(rows):
            nums = [v for v in row if _is_number(v)]
            if kcol:
                keys = [_key(v) for v in row if _key(v) in by_key]
                if not keys:
                    res.problems.append(f"SQL wiersz {i + 1}: brak klucza {kcol} z referencji w {list(row)}")
                    ok = False
                    continue
                exp = by_key[keys[0]]
                if not any(_close(v, exp) for v in nums):
                    res.problems.append(f"SQL wiersz {i + 1} ({keys[0]}): {nums} ≠ {exp}")
                    ok = False
                got_values.append(exp)
            else:
                got_values.append(next((v for v in nums if any(_close(v, e[vcol]) for e in ref)), None))
        if chk.get("top"):
            best = sorted((e[vcol] for e in ref if e[vcol] is not None), key=lambda v: -float(v))[:len(rows)]
            for i, (g, e) in enumerate(zip(got_values, best)):
                if g is None or not _close(g, e):
                    res.problems.append(f"SQL wiersz {i + 1}: {g} zamiast {e} (kolejność od największej)")
                    ok = False
        elif not kcol:
            for i, g in enumerate(got_values):
                if g is None:
                    res.problems.append(f"SQL wiersz {i + 1}: żadna liczba nie zgadza się z referencją {chk['ref']}")
                    ok = False
        return ok

    def _same(self, label: str, got, exp, res: QuestionResult, abs_tol: float = 0.0) -> bool:
        if isinstance(exp, datetime) or isinstance(got, datetime):
            g = datetime.fromisoformat(got) if isinstance(got, str) else got
            if g != exp:
                res.problems.append(f"{label}: {got} ≠ {exp}")
                return False
            return True
        if isinstance(exp, (list, tuple)) or isinstance(got, (list, tuple)) or exp is None and isinstance(got, list):
            if list(got or []) != list(exp or []):
                res.problems.append(f"{label}: {got} ≠ {exp}")
                return False
            return True
        if isinstance(exp, (int, float)) and not isinstance(exp, bool) or hasattr(exp, "is_finite"):
            if got is None:
                res.problems.append(f"{label}: brak ≠ {exp}")
                return False
            g, e = float(got), float(exp)
            if abs(g - e) <= max(abs(e) * REL_TOL, abs_tol, 1e-9):
                return True
            res.problems.append(f"{label}: {g} ≠ {e}")
            return False
        if got != exp:
            res.problems.append(f"{label}: {got!r} ≠ {exp!r}")
            return False
        return True

    def _params(self, params: dict, out) -> dict:
        from chat.tools import base as tbase
        r = out.result
        p = {}
        for key, value in params.items():
            if isinstance(value, str) and value.startswith("@minutes."):
                lo = datetime.fromisoformat(r.period["from"])
                hi = datetime.fromisoformat(r.period["to"])
                first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, r.period.get("kind") or "x"))
                p[key] = first if value.endswith("from") else last
            elif isinstance(value, str) and value.startswith("@"):
                got = resolve(r, value[1:])
                p[key] = datetime.fromisoformat(got) if isinstance(got, str) else got
            else:
                p[key] = value
        return p

    def _ref(self, name: str, params: dict) -> list[dict]:
        params = {"tz": self.tz, "now": self.now, **params}
        return list(self.ref_conn.execute(self.refs[name], params).fetchall())

    # (d) – frazy
    def _check_phrases(self, q: dict, outs: list, res: QuestionResult) -> bool:
        from chat import chatlog, render
        ok = True
        final = outs[-1]
        text = final.answer.full_text()
        checks = [c for c in _as_list(q.get("check") or {}) if c]
        for chk in checks:
            try:
                phrases = expand_phrases(chk.get("must_contain", ()), final.result)
            except PhraseError as exc:
                res.problems.append(str(exc))
                ok = False
                continue
            for phrase in phrases:
                if phrase not in text:
                    res.problems.append(f"brak frazy „{phrase}”")
                    ok = False
            for phrase in chk.get("must_not_contain", ()):
                if phrase in text:
                    res.problems.append(f"zakazana tu fraza „{phrase}”")
                    ok = False
        for out in outs:
            try:
                render.check_wording(out.answer.full_text())
            except ValueError as exc:
                res.problems.append(str(exc))
                ok = False
            for entry in out.log:
                try:
                    chatlog.check(entry)
                except Exception as exc:              # noqa: BLE001
                    res.problems.append(f"chat_log: {exc}")
                    ok = False
        if final.status not in ("ok", "refused") and not res.pending:
            res.problems.append(f"status końcowy {final.status}")
            ok = False
        return ok


SQL_ABS_TOL = 0.005                                   # model zaokrągla do 2 miejsc (reguła promptu SQL)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) or hasattr(v, "is_finite")


def _close(got, exp) -> bool:
    if got is None or exp is None:
        return got is None and exp is None
    g, e = float(got), float(exp)
    return abs(g - e) <= max(abs(e) * REL_TOL, SQL_ABS_TOL)


def _key(v):
    """Klucz wiersza SQL do porównania: doba jako 'RRRR-MM-DD' (date, datetime o północy albo tekst), liczba jako float."""
    from datetime import date
    if isinstance(v, datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second) == (0, 0, 0) else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}", v):
        return v[:10]
    if _is_number(v):
        return float(v)
    return v


class PhraseError(Exception):
    """Frazy (d) nie da się wyliczyć z wyniku (brak wartości pod ścieżką) – chybienie (d) z jasnym powodem."""


# Frazy (d) liczone z wyniku (lista „E6 k8 – po powrocie” (6)): zamiast tekstu pisanego pod dane testowe (zegar 2.12.2026,
# bieg jałowy, poziom pompy) – szablon albo warunek. Wynik narzędzia jest wcześniej porównany z referencją (c: pairs), więc
# fraza z wyniku = fraza z referencji. Szablon: „{@ścieżka|format}” (format: dt, level, num1; bez formatu – str).
# Warunek: {if: "@ścieżka", op: null | not_null | positive, then: [frazy], else: [frazy]}.
_PLACEHOLDER = re.compile(r"\{@([^{}|]+)(?:\|(\w+))?\}")


def _format_value(value: Any, fmt: str | None) -> str:
    from chat import render
    if fmt == "dt":
        return render.dt_text(value)
    if fmt == "level":
        return render.LEVEL_PL.get(value, str(value))
    if fmt == "num1":
        return render.num(value, 1)
    if fmt is None:
        return str(value)
    raise PhraseError(f"nieznany format frazy „{fmt}”")


def _value_at(result, path: str) -> Any:
    try:
        return resolve(result, path)
    except (KeyError, IndexError, TypeError, AttributeError, StopIteration):
        return None


def expand_phrases(items, result) -> list[str]:
    """must_contain → lista fraz do znalezienia w odpowiedzi (stałe, szablony z wyniku, warunki)."""
    out: list[str] = []
    for item in items or ():
        if isinstance(item, dict):
            value = _value_at(result, str(item["if"]).lstrip("@"))
            op = item.get("op", "not_null")
            op = "null" if op is None else op                        # YAML: „op: null” bez cudzysłowu to None
            if op == "null":
                hit = value is None
            elif op == "not_null":
                hit = value is not None
            elif op == "positive":
                hit = value is not None and float(value) > 0
            else:
                raise PhraseError(f"nieznany warunek frazy „{op}”")
            out += expand_phrases(item.get("then" if hit else "else") or (), result)
            continue
        phrase = str(item)

        def fill(m: re.Match) -> str:
            value = _value_at(result, m.group(1))
            if value is None:
                raise PhraseError(f"fraza „{phrase}”: brak wartości {m.group(1)} w wyniku")
            return _format_value(value, m.group(2))

        out.append(_PLACEHOLDER.sub(fill, phrase))
    return out


def _tie_equal(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= max(abs(float(b)) * REL_TOL, 1e-9)


def resolve(result, path: str) -> Any:
    """Wartość z wyniku narzędzia: "summary.energy_kwh", "meta.previous.summary.x", "rows.#device=X.col",
    "summary.data_events[].id" (lista), "csvsum:Nagłówek" (suma kolumny pliku CSV)."""
    if path.startswith("csvsum:"):
        header = path.split(":", 1)[1]
        lines = result.meta["csv"].lstrip("﻿").split("\r\n")
        table = [line.split(";") for line in lines if line]
        col = table[0].index(header)
        return sum(float(row[col].replace(",", ".")) for row in table[1:] if row[col])
    node: Any = {"summary": result.summary, "meta": result.meta, "rows": result.rows, "period": result.period}
    parts = path.split(".")
    i = 0
    while i < len(parts):
        part = parts[i]
        if part.endswith("[]"):
            items = node[part[:-2]] or []
            rest = ".".join(parts[i + 1:])
            return [_get(x, rest) for x in items]
        if part.startswith("#"):
            key, _, value = part[1:].partition("=")
            node = next(x for x in node if str(x.get(key)) == value)
        else:
            node = node[part]
        i += 1
    return node


def _get(node, path: str):
    for part in path.split("."):
        node = node[part]
    return node


def run_harness(cfg, provider, tool_conn, reference_conn, now: datetime, *, questions: list[dict] | None = None,
                sections: tuple[str, ...] = SECTIONS, sql=None) -> Report:
    """Cały przebieg: router z podanym dostawcą (atrapa albo model), narzędzia na połączeniu tool_conn (app_chat);
    sql – sqlpath.SqlConfig (rola app_chat_sql) albo None (ścieżka SQL wyłączona)."""
    from chat.router import Router
    from chat.tools import ToolContext, run

    qs = [q for q in (questions or load_questions()) if q["section"] in sections]
    router = Router(cfg, provider, lambda call, at: run(ToolContext(tool_conn, cfg, at), call), app_version="harness",
                    sql=sql)
    h = Harness(cfg, router, reference_conn, now)
    by_id = {q["id"]: q for q in (questions or load_questions())}
    results = [h.run_one(q, by_id) for q in qs]
    return Report(results, getattr(provider, "model", provider.name))
