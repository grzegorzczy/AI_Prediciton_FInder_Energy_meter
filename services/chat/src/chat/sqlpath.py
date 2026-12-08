"""Ścieżka SQL (D5, k5): model pisze jeden SELECT do widoków chat_*, kod go sprawdza, wykonuje i składa odpowiedź z szablonu.

Walidator (sqlglot, dialekt postgres) – lista DOZWOLONYCH, nie zakazanych (U1 z review k2):
  * tekst bez komentarzy (`--`, `/*`) i bez średnika (jeden na samym końcu jest zdejmowany); dokładnie jedno polecenie;
  * korzeń: SELECT albo UNION / INTERSECT / EXCEPT z SELECT-ów (CTE dozwolone, bez RECURSIVE); w całym drzewie żadnego DML,
    DDL, COPY, SELECT INTO, FOR UPDATE, VALUES, LATERAL;
  * relacje: tylko widoki chat_* opisane w metadanych (bez schematu) albo nazwy CTE; funkcja w FROM – odrzucona;
  * funkcje: tylko z listy (agregaty, daty, matematyka, okna); rzutowania tylko na typy proste (bez reg*, oid itp.);
  * LIMIT ≤ 500: dopisany albo zmniejszony. Wykonujemy tekst wygenerowany z drzewa po walidacji – to, co sprawdzone.
Wykonanie: nowe połączenie roli app_chat_sql na każde zapytanie (U1 b – ustawienia sesji i blokady doradcze nie przeżyją),
transakcja READ ONLY z SET LOCAL statement_timeout, wynik ≤ 500 wierszy, potem ROLLBACK i zamknięcie połączenia. Druga linia
w bazie: rola widzi tylko widoki chat_*, ma work_mem 16 MB i temp_file_limit 256 MB (migrate.py, U1 c).
Opis widoków dla modelu (zasada 5): wyłącznie z katalogu (nazwy kolumn, typy, COMMENT) – nigdy z danych.
Błąd walidacji albo wykonania → jedna poprawka modelu; do modelu idzie komunikat walidatora albo SQLSTATE ze stałym opisem,
nigdy tekst błędu bazy (może zawierać wartości z danych). Druga porażka → „nie umiem odpowiedzieć”.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
from sqlglot.optimizer.scope import Scope, traverse_scope

MAX_ROWS = 500
VIEW_PREFIX = "chat_"
TYPED_FUNCTIONS = frozenset((
    "SUM", "AVG", "MIN", "MAX", "COUNT", "ROUND", "ABS", "FLOOR", "CEIL", "SQRT", "POWER", "SIGN", "TRUNC",
    "COALESCE", "NULLIF", "GREATEST", "LEAST", "CASE", "IF",
    "EXTRACT", "TIMESTAMP_TRUNC", "DATE_TRUNC", "TIME_TO_STR", "CAST", "DATE", "CURRENT_TIMESTAMP", "CURRENT_DATE",
    "LOCALTIMESTAMP",
    "STDDEV", "STDDEV_SAMP", "STDDEV_POP", "VARIANCE", "PERCENTILE_CONT", "PERCENTILE_DISC", "LOGICAL_AND", "LOGICAL_OR",
    "EXISTS",                                                  # tabele podzapytania sprawdzane jak wszędzie
    "ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD", "FIRST_VALUE", "LAST_VALUE",
    "LOWER", "UPPER", "LENGTH", "CONCAT",
))
NAMED_FUNCTIONS = frozenset(("timezone",))                  # funkcje, których sqlglot nie zna z typu (Anonymous)
CAST_TYPES = frozenset(("DATE", "DECIMAL", "TEXT", "VARCHAR", "CHAR", "INT", "BIGINT", "SMALLINT", "DOUBLE", "FLOAT",
                        "TIMESTAMP", "TIMESTAMPTZ", "INTERVAL", "BOOLEAN", "TIME"))
FORBIDDEN_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command, exp.Copy,
                   exp.Into, exp.Lock, exp.Values, exp.Lateral, exp.Set, exp.Transaction, exp.Commit, exp.Rollback,
                   exp.Fetch,                                # FETCH FIRST – limit tylko przez LIMIT (dopisywany przez kod)
                   exp.Operator,                             # OPERATOR(schemat.op) – dowolny operator z dowolnego schematu
                   exp.Placeholder, exp.Parameter)           # %s, $1, :x – zapytanie bez parametrów
DECIMAL_MAX_PARAM = 100                               # numeric(p, s): p, s ≤ 100; inne typy bez parametrów (char(10485760))
# SQLSTATE → stały polski opis (do modelu przy poprawce i do użytkownika); tekst błędu bazy nie wychodzi poza ten moduł
SQLSTATE_PL = {
    "42601": "błąd składni",
    "42703": "nieznana kolumna",
    "42P01": "nieznany widok lub tabela",
    "42883": "nieznana funkcja albo zły typ argumentu",
    "42804": "niezgodny typ danych",
    "42803": "kolumna poza GROUP BY i poza funkcją agregującą",
    "42702": "niejednoznaczna nazwa kolumny",
    "42725": "niejednoznaczna funkcja",
    "22P02": "zły zapis wartości (np. liczby albo daty)",
    "22007": "zły zapis daty lub czasu",
    "22008": "data lub czas poza zakresem",
    "22012": "dzielenie przez zero",
    "22003": "liczba poza zakresem",
    "57014": "przekroczony limit czasu zapytania (5 s)",
    "53400": "przekroczony limit pamięci lub plików tymczasowych",
    "42501": "brak uprawnień (czat czyta tylko widoki chat_*)",
    "53300": "za dużo jednoczesnych zapytań do bazy – spróbuj za chwilę",
    "08001": "brak połączenia z bazą – spróbuj za chwilę",
    "08006": "połączenie z bazą zerwane – spróbuj za chwilę",
    "25006": "zapis niedozwolony (transakcja tylko do odczytu)",
}
DESCRIBE_SQL = """
SELECT c.relname AS view, obj_description(c.oid, 'pg_class') AS view_comment, a.attnum,
       a.attname AS column_name, format_type(a.atttypid, a.atttypmod) AS column_type,
       col_description(c.oid, a.attnum) AS column_comment
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE n.nspname = 'public' AND c.relkind = 'v' AND c.relname LIKE 'chat\\_%'
  AND has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname, a.attnum
"""


class SqlRejected(Exception):
    """Zapytanie odrzucone przez walidator. Komunikat po polsku, bez danych – może iść do modelu przy poprawce."""


DETAIL_MAX = 500                                      # tekst błędu bazy w chat_log (review k5 p. 3)


class SqlFailed(Exception):
    """Błąd wykonania: SQLSTATE i stały opis (str). Tekst błędu bazy zostaje w `detail` – tylko do chat_log (lokalnie, do
    modelu i chmury nie idzie), przycięty do DETAIL_MAX znaków (review k5 p. 3)."""

    def __init__(self, sqlstate: str | None, detail: str = ""):
        self.sqlstate = sqlstate
        self.detail = detail[:DETAIL_MAX]
        super().__init__(f"{SQLSTATE_PL.get(sqlstate or '', 'błąd wykonania zapytania')} (SQLSTATE {sqlstate or '?'})")

    @property
    def fixable(self) -> bool:
        """Błąd, który model może poprawić w zapytaniu (składnia, typy, dane, limit czasu / pamięci). Połączenie, liczba
        połączeń, nieznany błąd → bez poprawki (nowe zapytanie nic nie zmieni)."""
        s = self.sqlstate or ""
        return s[:2] in ("42", "22", "57", "53") and s != "53300"


# --- opis widoków (metadane) ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Views:
    text: str                                         # opis dla modelu (część promptu SQL za wspólnym prefiksem)
    names: frozenset[str]                             # widoki, które przepuszcza walidator


def describe_views(conn) -> Views:
    """Opis widoków chat_* z katalogu: komentarz widoku, kolumny z typem i komentarzem. Zapytanie tylko do pg_catalog –
    ten sam tekst przy dowolnych danych (zasada 5, test z dwiema bazami)."""
    rows = conn.execute(DESCRIBE_SQL).fetchall()
    rows = [r if isinstance(r, dict) else dict(zip(("view", "view_comment", "attnum", "column_name", "column_type",
                                                    "column_comment"), r)) for r in rows]
    lines: list[str] = []
    names: list[str] = []
    for r in rows:
        if r["view"] not in names:
            names.append(r["view"])
            lines.append(f"View {r['view']}: {r['view_comment'] or ''}".rstrip())
        lines.append(f"- {r['column_name']} {r['column_type']}: {r['column_comment'] or ''}".rstrip(": "))
    return Views("\n".join(lines), frozenset(names))


# --- walidator -----------------------------------------------------------------------------------------------------------------

def validate(text: str, views: frozenset[str]) -> str:
    """Zwraca zapytanie do wykonania (wygenerowane z drzewa, z LIMIT ≤ 500) albo zgłasza SqlRejected. Każdy inny wyjątek
    sqlglot (także RecursionError przy głębokim zagnieżdżeniu) = odrzucenie – walidator nie przepuszcza niczego, czego nie
    sprawdził."""
    try:
        return _validate(text, views)
    except SqlRejected:
        raise
    except Exception as exc:                          # noqa: BLE001
        raise SqlRejected(f"nie da się sprawdzić zapytania ({type(exc).__name__})") from None


def _validate(text: str, views: frozenset[str]) -> str:
    if not isinstance(text, str) or not text.strip():
        raise SqlRejected("puste zapytanie")
    if "--" in text or "/*" in text or "*/" in text:
        raise SqlRejected("komentarze są niedozwolone")
    text = text.strip()
    if text.endswith(";"):                            # Z6 k5: gemma3:4b kończy zapytanie średnikiem – jeden na końcu zdejmujemy
        text = text[:-1]
    if ";" in text:
        raise SqlRejected("średnik jest niedozwolony – dokładnie jedno polecenie bez średnika")
    try:
        trees = sqlglot.parse(text, read="postgres")
    except (ParseError, sqlglot.errors.TokenError) as exc:
        raise SqlRejected(f"nie da się odczytać zapytania ({type(exc).__name__})") from None
    trees = [t for t in trees if t is not None]
    if len(trees) != 1:
        raise SqlRejected("dokładnie jedno polecenie")
    root = trees[0]
    if not isinstance(root, (exp.Select, exp.SetOperation)):
        raise SqlRejected("dozwolony tylko SELECT")
    # Relacje rozstrzygane według zasięgu, jak w PostgreSQL (review k5 B1): nazwa CTE jest widoczna tylko w swoim WITH, za swoją
    # definicją, nie we własnym ciele – w innych miejscach ta sama nazwa to prawdziwa relacja (np. pg_catalog.pg_roles).
    cte_refs = {id(node) for scope in traverse_scope(root) for node, source in scope.selected_sources.values()
                if isinstance(source, Scope) and isinstance(node, exp.Table)}
    for node in root.walk():
        if node.comments:
            raise SqlRejected("komentarze są niedozwolone")
        if isinstance(node, FORBIDDEN_NODES):
            raise SqlRejected(f"niedozwolona konstrukcja: {type(node).__name__.upper()}")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise SqlRejected("WITH RECURSIVE jest niedozwolone")       # nieskończony generator wierszy
        if isinstance(node, exp.Table):
            _check_table(node, views, id(node) in cte_refs)
        elif isinstance(node, exp.Cast):
            _check_cast(node.to)
        if isinstance(node, exp.Func) and not isinstance(node, (exp.Cast, exp.Connector)):   # AND / OR to w sqlglot Func
            _check_function(node)
    return _with_limit(root).sql(dialect="postgres")


def _cast_type(to) -> str:
    """Nazwa typu rzutowania: tylko zwykły DataType (reg*, oid itp. są w sqlglot ObjectIdentifier – podklasą DataType)."""
    if type(to) is exp.DataType and isinstance(to.this, exp.DataType.Type):
        return to.this.name
    return ""


def _check_cast(to) -> None:
    if _cast_type(to) not in CAST_TYPES:
        raise SqlRejected(f"niedozwolone rzutowanie na {to.sql('postgres')}")
    params = to.expressions or []
    if params and (_cast_type(to) != "DECIMAL" or not all(
            isinstance(p, exp.DataTypeParam) and isinstance(p.this, exp.Literal) and p.this.is_int
            and int(p.this.name) <= DECIMAL_MAX_PARAM for p in params)):
        raise SqlRejected(f"rzutowanie z parametrem {to.sql('postgres')} jest niedozwolone (dozwolone numeric(p, s))")


def _check_table(node: exp.Table, views: frozenset[str], is_cte: bool) -> None:
    ident = node.this
    if not isinstance(ident, exp.Identifier):
        raise SqlRejected("funkcja albo wyrażenie w FROM jest niedozwolone – tylko widoki chat_*")
    if node.args.get("db") is not None or node.args.get("catalog") is not None:
        raise SqlRejected(f"nazwa ze schematem jest niedozwolona ({node.sql('postgres')}) – tylko widoki chat_*")
    if is_cte:
        return
    name = ident.name if ident.quoted else ident.name.lower()
    if name not in views:
        raise SqlRejected(f"relacja {name!r} niedozwolona – tylko widoki chat_* z opisu")


def _check_function(node: exp.Func) -> None:
    if isinstance(node, exp.Anonymous):
        name = node.name.lower()
        if name not in NAMED_FUNCTIONS:
            raise SqlRejected(f"funkcja {name}() jest niedozwolona")
        return
    if node.sql_name() not in TYPED_FUNCTIONS:
        raise SqlRejected(f"funkcja {node.sql_name().lower()}() jest niedozwolona")


def _with_limit(root: exp.Expression) -> exp.Expression:
    if isinstance(root, exp.Select):
        limit = root.args.get("limit")
        value = None
        if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal) and limit.expression.is_int:
            value = int(limit.expression.name)
        if value is None or value > MAX_ROWS:
            root = root.limit(min(value or MAX_ROWS, MAX_ROWS), copy=True)
        return root
    return exp.select("*").from_(root.subquery("q")).limit(MAX_ROWS)


# --- wykonanie -----------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SqlConfig:
    """Ścieżka SQL w routerze: opis widoków (raz przy starcie usługi), fabryka połączeń roli app_chat_sql, limit czasu."""
    views: Views
    connect: Callable[[], Any]
    timeout_s: float = 5.0


def config(env: dict | None = None, timeout_s: float = 5.0) -> SqlConfig:
    """Konfiguracja usługi: opis widoków z katalogu (jedno połączenie przy starcie), potem nowe połączenie na zapytanie."""
    from . import db                                  # psycopg dopiero przy łączeniu

    with db.connect("app_chat_sql", env) as conn:
        views = describe_views(conn)
    return SqlConfig(views, lambda: db.connect("app_chat_sql", env), timeout_s)


@dataclass
class SqlResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool = False                           # więcej niż MAX_ROWS (nie powinno – LIMIT), na wszelki wypadek


def execute(connect: Callable[[], Any], sql: str, timeout_s: float = 5.0) -> SqlResult:
    """Wykonanie rolą app_chat_sql: nowe połączenie, READ ONLY, SET LOCAL statement_timeout, ROLLBACK, zamknięcie."""
    ms = max(1, int(timeout_s * 1000))
    conn = None
    try:
        conn = connect()                              # błąd połączenia (limit 3 połączeń roli, restart bazy) → SqlFailed
        with conn.transaction(force_rollback=True):
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = {ms}")
            from psycopg.rows import tuple_row                 # psycopg dopiero przy wykonaniu (testy bez bazy)
            cur = conn.cursor(row_factory=tuple_row)
            cur.execute(sql)
            columns = [d.name for d in cur.description or ()]
            rows = cur.fetchmany(MAX_ROWS + 1)
        return SqlResult(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)
    except Exception as exc:                          # noqa: BLE001 – psycopg.Error i pochodne: tylko SQLSTATE dalej
        sqlstate = getattr(exc, "sqlstate", None) or getattr(getattr(exc, "diag", None), "sqlstate", None)
        if sqlstate is None and not _is_db_error(exc):
            raise
        if sqlstate is None and type(exc).__name__ == "OperationalError":
            sqlstate = "08001"                        # połączenie nie powstało – psycopg nie podaje wtedy SQLSTATE
        raise SqlFailed(sqlstate, str(exc)) from None
    finally:
        if conn is not None:
            conn.close()


def _is_db_error(exc: Exception) -> bool:
    return any(c.__module__.startswith("psycopg") for c in type(exc).__mro__)


# --- prompt części SQL (za wspólnym prefiksem routera – N4 a) ---------------------------------------------------------------------

SQL_RULES = """Task now: no tool in the catalog fits, so write exactly ONE PostgreSQL SELECT statement instead of a tool call.
Answer only with JSON {"sql": "<statement>"}.
SQL rules:
- Use only the chat_* views described below; no other tables, no schema names.
- No comments, no semicolon, no INSERT / UPDATE / DELETE, no WITH RECURSIVE.
- Functions only: sum, avg, min, max, count, round, abs, floor, ceil, coalesce, nullif, greatest, least, extract,
  date_trunc, to_char, now(), rank, row_number, lag, lead. No string or array functions; casts only to simple types
  (numeric(p, s), int, date, text, timestamptz); EXISTS and IN (subquery) are allowed.
- Times: *_utc columns for fast range filters; *_local columns and local_day are Polish time (Europe/Warsaw). The current time
  is in the line "Now:" - take dates from it and write them as DATE 'YYYY-MM-DD' literals.
- NULL energy or cost means no data, not zero.
- Return at most 20 rows that answer the question, with clear column aliases; round numbers with round(x::numeric, 2)."""


def sql_part(views_text: str) -> str:
    """Stała część promptu SQL (reguły + opis widoków) – za stałym prefiksem routera, przed „teraz” i pytaniem."""
    return f"{SQL_RULES}\nViews:\n{views_text}"


# --- wynik do szablonu -----------------------------------------------------------------------------------------------------------

@dataclass
class SqlAttempt:
    sql_text: str                                     # tekst od modelu
    error: str | None = None                          # komunikat walidatora albo opis SQLSTATE (do poprawki)
    cloud_payload: dict | None = field(default=None, repr=False)


def correction_text(previous_sql: str | None, error: str) -> str:
    """Dopisek do pytania przy jedynej poprawce. previous_sql tylko dla modelu lokalnego (do chmury – sam komunikat)."""
    head = f"Your previous query was rejected: {error}."
    if previous_sql:
        head = f"Your previous query: {_one_line(previous_sql)}\n{head}"
    return head + " Write a corrected query."


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
