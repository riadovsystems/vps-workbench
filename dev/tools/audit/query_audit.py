"""Статичний скан Python-коду проєктів стека на зайві запити до БД і Redis.

Порядок роботи й тлумачення знахідок — dev/maintenance/rules/QUERY_AUDIT.md. Це перший механічний прохід для агента
`query-auditor`: кожна знахідка — кандидат, а не вердикт; частоту шляху й розмір циклу звіряє людина чи агент.

Що робить (лише читає, нічого не міняє, без мережі, лише стандартна бібліотека):
  1. Обходить проєкти: сам стек, bots/*, sites/*, libs/* (або ті, що в --only). У git-репо бере `git ls-files` (лише
     закомічене), без git — обхід теки.
  2. Розбирає кожен .py через `ast` і шукає правила (`--rule` обмежує):
       n-plus-one        доступ до зв'язку (`o.client.name`, `o.items.all()`) у циклі по queryset без
                         select_related/prefetch_related
       loop-orm          запит ORM у циклі (`Model.objects.…`, `session.get/query/scalar…`, `obj.save()` на кожен рядок)
       loop-db           запит драйвера в циклі (`execute`, `fetch`, `fetchrow`, `fetchval`)
       loop-redis        команда Redis у циклі без pipeline (`get`/`set`/`hget`/`incr`/`exists`…) — MGET/pipeline
       loop-commit       commit/`atomic()`/`transaction()` на кожну ітерацію — один на пакет
       redis-keys        Redis `KEYS` (зупиняє сервер на час обходу) — SCAN по префіксу
       redis-set-no-ttl  Redis `set` без `ex`/`px`/`exat`/`pxat`/`keepttl` і без `expire` у тій самій функції
       select-star       рядок SQL з `SELECT *`
       count-exists      `qs.count()` у перевірці «чи є» — `exists()`
       len-qs            `len(Model.objects…)` тягне всі рядки — `count()`/`exists()`
       polling           `while True` + запит до БД/Redis + `sleep` (опитування)
  3. Друкує знахідки (проєкт, файл:рядок, правило, фрагмент) і підсумок; `--md` пише Markdown-звіт.

За замовчуванням пропускає тести й міграції (`tests/`, `test_*.py`, `conftest.py`, `migrations/`, `alembic/`) —
`--include-tests` вмикає; vendored-код (`.venv`, `venv`, `node_modules`, `site-packages`, `vendor`) —
`--include-vendored` вмикає. Рядок із коментарем `# query-audit: ignore` не звітується (свідоме рішення в коді).

Запуск із кореня стека:
    python dev/tools/audit/query_audit.py --md dev/maintenance/reports/queries_<дата>_raw.md
    python dev/tools/audit/query_audit.py --only sites/my_shop bots/my_bot --rule loop-redis
    python dev/tools/audit/query_audit.py --root <інша копія стека> --summary
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

RULES = {
    "n-plus-one": "зв'язок у циклі по queryset без select_related/prefetch_related",
    "loop-orm": "запит ORM у циклі",
    "loop-db": "запит драйвера БД у циклі",
    "loop-redis": "команда Redis у циклі без pipeline/MGET",
    "loop-commit": "commit/транзакція на кожну ітерацію",
    "redis-keys": "Redis KEYS — SCAN по префіксу",
    "redis-set-no-ttl": "Redis set без TTL",
    "select-star": "SELECT * у SQL",
    "count-exists": "count() у перевірці «чи є» — exists()",
    "len-qs": "len(queryset) — count()/exists()",
    "polling": "while True + запит + sleep (опитування)",
}
IGNORE_MARK = "query-audit: ignore"

# Теки, що ніколи не є кодом проєкту (обхід без git).
ALWAYS_SKIP = {".git", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", "worktrees"}
VENDORED = {".venv", "venv", "_venv", "env", "node_modules", "site-packages", "vendor", "third_party"}
TEST_DIRS = {"tests", "test", "testing", "migrations", "alembic"}
TEST_FILE_RE = re.compile(r"^(test_.*|.*_test|conftest)\.py$")
# Теки верхнього рівня, у яких лежать окремі проєкти (їх обходять окремо).
NESTED_PROJECTS = {"bots", "libs", "sites"}

REDIS_CMDS = {
    "get", "set", "setex", "psetex", "setnx", "getset", "getdel", "getex", "append", "strlen",
    "hget", "hset", "hsetnx", "hgetall", "hmget", "hmset", "hdel", "hincrby", "hexists", "hkeys", "hvals", "hlen",
    "incr", "incrby", "decr", "decrby", "exists", "delete", "unlink", "expire", "pexpire", "ttl", "pttl", "type",
    "sadd", "srem", "sismember", "smismember", "smembers", "scard", "spop",
    "lpush", "rpush", "lpop", "rpop", "lrange", "llen", "lrem", "ltrim", "lindex",
    "zadd", "zrem", "zscore", "zrange", "zrangebyscore", "zrevrange", "zcard", "zincrby", "zrank",
}  # fmt: skip
EXPIRE_CMDS = {"expire", "pexpire", "expireat", "pexpireat"}
TTL_KWARGS = {"ex", "px", "exat", "pxat", "keepttl"}
DB_CMDS = {"execute", "fetch", "fetchrow", "fetchval"}
ORM_METHODS = {
    "get", "filter", "exclude", "all", "first", "last", "count", "exists", "create", "get_or_create",
    "update_or_create", "update", "delete", "values", "values_list", "aggregate", "annotate", "in_bulk",
    "earliest", "latest", "aget", "afirst", "alast", "acount", "aexists", "acreate", "aget_or_create",
    "aupdate_or_create", "aupdate", "adelete", "aaggregate",
}  # fmt: skip
SESSION_METHODS = {"get", "query", "scalar", "scalars", "merge", "refresh"}
REL_METHODS = {"all", "filter", "exclude", "count", "exists", "first", "last", "values", "values_list", "order_by",
               "get", "aggregate", "acount", "aexists", "afirst"}  # fmt: skip
NON_FK = {
    "id", "pk", "date", "time", "created", "updated", "name", "title", "text", "data", "meta", "payload", "settings",
    "config", "status", "type", "value", "values", "email", "phone", "username", "slug", "description", "price",
    "amount", "url", "path", "file", "image", "photo", "content", "body", "message", "lang", "language", "code",
}  # fmt: skip
NON_FK_SUFFIX = ("_at", "_on", "_date", "_time", "_id", "_json", "_url", "_path", "_file")
PREFETCH = {"select_related", "prefetch_related"}
TX_CTX = {"atomic", "transaction", "begin"}

REDIS_NAME_RE = re.compile(r"redis|valkey")
REDIS_SHORT = {"r", "rds", "rdb", "rc", "kv", "cache", "_cache", "storage_redis", "client_redis"}
PIPE_RE = re.compile(r"pipe")
DB_NAME_RE = re.compile(r"(^|_)(conn|connection|cur|cursor|db|pool|session|tx|transaction|database)s?$")
SESSION_RE = re.compile(r"(^|_)(session|db|dbs|db_session)$")
REDIS_IMPORT_RE = re.compile(r"redis|valkey|django\.core\.cache|aiocache|cashews")
DB_IMPORT_RE = re.compile(
    r"^(sqlite3|aiosqlite|asyncpg|psycopg|psycopg2|pymysql|aiomysql|mysql|MySQLdb|sqlalchemy|databases|tortoise|"
    r"peewee|django\.db|aiopg|clickhouse)"
)
SELECT_STAR_RE = re.compile(r"\bselect\s+(?:distinct\s+)?(?:\w+\.)?\*\s+from\b", re.I)


@dataclass
class Finding:
    project: str
    file: str
    line: int
    rule: str
    fragment: str
    note: str = ""


@dataclass
class FuncCtx:
    has_expire: bool = False
    assigns: dict[str, ast.expr] = field(default_factory=dict)


# ---------------------------------------------------------------- розбір виразів


def chain_names(expr: ast.AST) -> list[str]:
    """Назви вздовж ланцюжка `A.objects.filter(...).first` -> ['first', 'filter', 'objects', 'A']."""
    out: list[str] = []
    while True:
        if isinstance(expr, ast.Attribute):
            out.append(expr.attr)
            expr = expr.value
        elif isinstance(expr, ast.Call):
            expr = expr.func
        elif isinstance(expr, (ast.Subscript, ast.Await)):
            expr = expr.value
        elif isinstance(expr, ast.Name):
            out.append(expr.id)
            return out
        else:
            return out


def receiver_name(expr: ast.AST) -> str:
    """Остання назва отримувача: `self.redis` -> 'redis', `get_redis()` -> 'get_redis', `r` -> 'r'."""
    names = chain_names(expr)
    return names[0].lower() if names else ""


def target_names(target: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}


def is_queryset(expr: ast.AST, assigns: dict[str, ast.expr], depth: int = 0) -> bool:
    """Django queryset без select_related/prefetch_related (прямо або через ім'я, присвоєне у функції)."""
    if isinstance(expr, ast.Name) and expr.id in assigns and depth < 3:
        return is_queryset(assigns[expr.id], assigns, depth + 1)
    names = chain_names(expr)
    return "objects" in names and not PREFETCH & set(names)


def is_count_call(expr: ast.AST) -> bool:
    """`<queryset>.count()` без аргументів (list.count(x) має аргумент)."""
    if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "count"):
        return False
    if expr.args or expr.keywords:
        return False
    names = set(chain_names(expr.func.value))
    return bool(names & {"objects", "filter", "exclude"})


def const_number(expr: ast.AST) -> float | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, (int, float)) and not isinstance(expr.value, bool):
        return float(expr.value)
    return None


def imported_modules(tree: ast.Module) -> list[str]:
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
            mods += [f"{node.module}.{a.name}" for a in node.names]
    return mods


# ---------------------------------------------------------------- сканер одного файлу


class Scanner(ast.NodeVisitor):
    def __init__(self, project: str, rel: str, lines: list[str], tree: ast.Module, rules: set[str]) -> None:
        self.project, self.rel, self.lines, self.rules = project, rel, lines, rules
        mods = imported_modules(tree)
        self.redis_file = any(REDIS_IMPORT_RE.search(m) for m in mods)
        self.db_file = any(DB_IMPORT_RE.search(m) for m in mods)
        self.found: dict[tuple[int, str], Finding] = {}
        self.loop = 0
        self.targets: list[set[str]] = []
        self.funcs: list[FuncCtx] = [self.func_ctx(tree)]

    # -- службове

    @staticmethod
    def func_ctx(node: ast.AST) -> FuncCtx:
        ctx = FuncCtx()
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in EXPIRE_CMDS:
                ctx.has_expire = True
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                ctx.assigns[n.targets[0].id] = n.value
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
                ctx.assigns[n.target.id] = n.value
        return ctx

    def add(self, node: ast.AST, rule: str, note: str = "") -> None:
        if rule not in self.rules:
            return
        line = getattr(node, "lineno", 0)
        src = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
        if IGNORE_MARK in src:
            return
        key = (line, rule)
        if key not in self.found:
            frag = src if len(src) <= 140 else src[:137] + "..."
            self.found[key] = Finding(self.project, self.rel, line, rule, frag, note)

    def is_loop_target(self, expr: ast.AST) -> bool:
        return isinstance(expr, ast.Name) and any(expr.id in t for t in self.targets)

    def is_redis(self, receiver: ast.AST) -> bool:
        if self.is_loop_target(receiver):
            return False
        name = receiver_name(receiver)
        return bool(REDIS_NAME_RE.search(name)) or (self.redis_file and name in REDIS_SHORT)

    def is_db(self, receiver: ast.AST) -> bool:
        if self.is_loop_target(receiver):
            return False
        name = receiver_name(receiver)
        if PIPE_RE.search(name) or REDIS_NAME_RE.search(name):
            return False
        return self.db_file or bool(DB_NAME_RE.search(name))

    def query_kind(self, call: ast.Call) -> str | None:
        """Який запит робить виклик: 'redis' | 'db' | 'orm' | None (без урахування циклу)."""
        func = call.func
        if not isinstance(func, ast.Attribute):
            return None
        name, recv = func.attr, func.value
        # redis get(name) має один аргумент; get(key, default) — словник чи кеш у пам'яті
        dict_get = name == "get" and len(call.args) > 1
        if name in REDIS_CMDS and not dict_get and self.is_redis(recv) and not PIPE_RE.search(receiver_name(recv)):
            return "redis"
        if name in DB_CMDS and self.is_db(recv):
            return "db"
        names = chain_names(recv)
        if name in ORM_METHODS and "objects" in names:
            return "orm"
        if name in SESSION_METHODS and SESSION_RE.search(receiver_name(recv)) and not self.is_loop_target(recv):
            return "orm"
        return None

    # -- області видимості й цикли

    def visit_function(self, node: ast.AST) -> None:
        saved = self.loop, self.targets
        self.loop, self.targets = 0, []
        self.funcs.append(self.func_ctx(node))
        self.generic_visit(node)
        self.funcs.pop()
        self.loop, self.targets = saved

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = visit_function

    def check_n_plus_one(self, iter_expr: ast.AST, target: ast.AST, body: list[ast.AST]) -> None:
        if "n-plus-one" not in self.rules or not is_queryset(iter_expr, self.funcs[-1].assigns):
            return
        names = target_names(target)
        call_funcs: set[int] = set()
        nodes = [n for b in body for n in ast.walk(b)]
        for n in nodes:
            if isinstance(n, ast.Call):
                call_funcs.add(id(n.func))
        for n in nodes:
            if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute)):
                continue
            inner = n.value
            if not (isinstance(inner.value, ast.Name) and inner.value.id in names):
                continue
            rel = inner.attr
            if rel.startswith("_") or rel in NON_FK or rel.endswith(NON_FK_SUFFIX):
                continue
            if id(n) in call_funcs and n.attr not in REL_METHODS:
                continue  # метод значення поля (`o.title.strip()`), а не зв'язок
            self.add(n, "n-plus-one", f"{inner.value.id}.{rel}.{n.attr}")
            return

    def visit_loop_body(self, target: ast.AST, parts: list[ast.AST]) -> None:
        self.loop += 1
        self.targets.append(target_names(target))
        for p in parts:
            self.visit(p)
        self.targets.pop()
        self.loop -= 1

    def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
        self.visit(node.iter)
        self.check_n_plus_one(node.iter, node.target, node.body)
        self.visit_loop_body(node.target, node.body)
        for s in node.orelse:
            self.visit(s)

    visit_AsyncFor = visit_For

    def visit_comprehension_node(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp) -> None:
        gens = node.generators
        self.visit(gens[0].iter)
        elts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        self.check_n_plus_one(gens[0].iter, gens[0].target, [*elts, *gens[0].ifs])
        self.loop += 1
        self.targets.append(set().union(*(target_names(g.target) for g in gens)))
        for i, g in enumerate(gens):
            if i:
                self.visit(g.iter)
            for cond in g.ifs:
                self.visit(cond)
        for e in elts:
            self.visit(e)
        self.targets.pop()
        self.loop -= 1

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_comprehension_node

    def visit_While(self, node: ast.While) -> None:
        if isinstance(node.test, ast.Constant) and node.test.value in (True, 1):
            self.check_polling(node)
        self.check_truthy(node.test)
        self.generic_visit(node)

    def check_polling(self, node: ast.While) -> None:
        sleep, query = None, None
        stack: list[ast.AST] = list(node.body)
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(n, ast.Call):
                fname = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                if fname == "sleep" and sleep is None:
                    sleep = n
                elif query is None and self.query_kind(n):
                    query = n
            stack.extend(ast.iter_child_nodes(n))
        if sleep is not None and query is not None:
            secs = const_number(sleep.args[0]) if sleep.args else None
            self.add(node, "polling", f"sleep({secs:g})" if secs is not None else "sleep(…)")

    # -- окремі вузли

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        if self.loop:
            for item in node.items:
                expr = item.context_expr
                names = chain_names(expr.func) if isinstance(expr, ast.Call) else []
                if names and names[0] in TX_CTX:
                    self.add(node, "loop-commit", names[0])
        self.generic_visit(node)

    visit_AsyncWith = visit_With

    def visit_Expr(self, node: ast.Expr) -> None:
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return  # docstring чи голий рядок — не SQL у коді
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and SELECT_STAR_RE.search(node.value):
            self.add(node, "select-star")

    def check_truthy(self, test: ast.AST) -> None:
        if isinstance(test, ast.BoolOp):
            for v in test.values:
                self.check_truthy(v)
        elif isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            self.check_truthy(test.operand)
        elif is_count_call(test):
            self.add(test, "count-exists")

    def visit_If(self, node: ast.If | ast.IfExp) -> None:
        self.check_truthy(node.test)
        self.generic_visit(node)

    visit_IfExp = visit_If

    def visit_Compare(self, node: ast.Compare) -> None:
        if is_count_call(node.left) and len(node.ops) == 1:
            op, num = node.ops[0], const_number(node.comparators[0])
            if (isinstance(op, (ast.Gt, ast.NotEq, ast.Eq)) and num == 0) or (isinstance(op, ast.GtE) and num == 1):
                self.add(node, "count-exists")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id == "len" and len(node.args) == 1:
            arg = node.args[0]
            if isinstance(arg, ast.Call) and "objects" in chain_names(arg):
                self.add(node, "len-qs")
        if isinstance(func, ast.Attribute):
            self.check_redis_call(node, func)
            if self.loop:
                self.check_loop_call(node, func)
        self.generic_visit(node)

    def check_redis_call(self, node: ast.Call, func: ast.Attribute) -> None:
        name, recv = func.attr, func.value
        if name == "keys" and not self.is_loop_target(recv):
            if self.is_redis(recv) or (node.args and not isinstance(recv, ast.Dict)):
                self.add(node, "redis-keys")
        elif name == "set" and self.is_redis(recv) and receiver_name(recv) != "cache":
            kw = {k.arg for k in node.keywords}
            if None in kw or kw & TTL_KWARGS or len(node.args) >= 3 or self.funcs[-1].has_expire:
                return
            self.add(node, "redis-set-no-ttl")

    def check_loop_call(self, node: ast.Call, func: ast.Attribute) -> None:
        kind = self.query_kind(node)
        if kind == "redis":
            self.add(node, "loop-redis", func.attr)
        elif kind == "db":
            self.add(node, "loop-db", func.attr)
        elif kind == "orm":
            self.add(node, "loop-orm", func.attr)
        elif func.attr in ("save", "asave") and self.is_loop_target(func.value) and not node.args:
            self.add(node, "loop-orm", "save() на кожен рядок — bulk_update/bulk_create")
        elif func.attr == "commit" and not node.args and not self.is_loop_target(func.value):
            self.add(node, "loop-commit", "commit")


# ---------------------------------------------------------------- файли й проєкти


def skip_reason(rel: str, include_tests: bool, include_vendored: bool) -> str | None:
    parts = rel.split("/")
    dirs, name = parts[:-1], parts[-1]
    if ALWAYS_SKIP & set(dirs):
        return "service"
    if not include_vendored and VENDORED & set(dirs):
        return "vendored"
    if not include_tests and (TEST_DIRS & set(dirs) or TEST_FILE_RE.match(name)):
        return "tests"
    return None


def list_py(proj: Path, is_root: bool) -> list[str]:
    """Закомічені .py (git ls-files), без git — обхід теки; для кореня стека — без bots/, libs/ і sites/."""
    if (proj / ".git").exists():
        r = subprocess.run(  # noqa: S603 — фіксована команда git, шлях — тека проєкту
            ["git", "-C", str(proj), "ls-files", "-z", "--", "*.py"],  # noqa: S607
            capture_output=True,
        )
        if r.returncode == 0:
            files = [f for f in r.stdout.decode("utf-8", errors="replace").split("\0") if f.endswith(".py")]
            return sorted(f for f in files if not (is_root and f.split("/", 1)[0] in NESTED_PROJECTS))
    out: list[str] = []
    for dp, dns, fns in os.walk(proj):
        rel_dir = os.path.relpath(dp, proj).replace("\\", "/")
        dns[:] = [d for d in dns if d not in ALWAYS_SKIP and not (is_root and rel_dir == "." and d in NESTED_PROJECTS)]
        for f in fns:
            if f.endswith(".py"):
                out.append(os.path.normpath(os.path.join(rel_dir, f)).replace("\\", "/"))
    return sorted(out)


def scan_source(project: str, rel: str, text: str, rules: set[str]) -> list[Finding]:
    """Знахідки одного файлу; SyntaxError — нагору (рахується як «не розібрано»)."""
    tree = ast.parse(text, filename=rel)
    sc = Scanner(project, rel, text.splitlines(), tree, rules)
    sc.visit(tree)
    return sorted(sc.found.values(), key=lambda f: (f.line, f.rule))


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    files: Counter = field(default_factory=Counter)  # проєкт -> проскановано файлів
    skipped: Counter = field(default_factory=Counter)  # причина -> файлів
    unparsed: list[str] = field(default_factory=list)


def scan_projects(
    root: Path, projects: list[Path], rules: set[str], include_tests: bool = False, include_vendored: bool = False
) -> Result:
    res = Result()
    for proj in projects:
        is_root = proj.resolve() == root.resolve()
        name = "stack" if is_root else proj.relative_to(root).as_posix()
        res.files[name] += 0
        for rel in list_py(proj, is_root):
            why = skip_reason(rel, include_tests, include_vendored)
            if why:
                res.skipped[why] += 1
                continue
            try:
                text = (proj / rel).read_bytes().decode("utf-8-sig", errors="replace")
                res.findings += scan_source(name, rel, text, rules)
            except (SyntaxError, ValueError, RecursionError):
                res.unparsed.append(f"{name}/{rel}")
                continue
            except OSError:
                continue  # файл у ls-files, але не на диску (видалено без коміту)
            res.files[name] += 1
    return res


def default_projects(root: Path) -> list[Path]:
    projects = [root]
    for base in sorted(NESTED_PROJECTS):
        d = root / base
        if d.is_dir():
            projects += sorted(p for p in d.iterdir() if p.is_dir() and not p.name.startswith("."))
    return projects


# ---------------------------------------------------------------- вивід


def md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("`", "'")


def render_md(res: Result, root: Path) -> str:
    by_rule = Counter(f.rule for f in res.findings)
    by_proj = Counter(f.project for f in res.findings)
    skipped = ", ".join(f"{k} {v}" for k, v in sorted(res.skipped.items())) or "—"
    out = [
        f"# Статичний скан запитів — {date.today().isoformat()}",
        "",
        f"Корінь: `{root.name}`; проєктів {len(res.files)}, файлів .py проскановано {sum(res.files.values())}, "
        f"пропущено {sum(res.skipped.values())} ({skipped}), не розібрано {len(res.unparsed)}. "
        f"Знахідок {len(res.findings)}.",
        "",
        "Кожна знахідка — кандидат: частоту шляху й розмір циклу звіряти з кодом "
        "(`dev/maintenance/rules/QUERY_AUDIT.md`).",
        "",
        "## За правилами",
        "",
        "| Правило | Що | Знахідок |",
        "|---|---|---|",
    ]
    out += [f"| `{r}` | {RULES[r]} | {by_rule[r]} |" for r in RULES if by_rule[r]]
    out += ["", "## За проєктами", "", "| Проєкт | Файлів | Знахідок | Правила |", "|---|---|---|---|"]
    for proj in sorted(res.files, key=lambda p: (-by_proj[p], p)):
        rules = Counter(f.rule for f in res.findings if f.project == proj)
        detail = ", ".join(f"{r} {n}" for r, n in rules.most_common())
        out.append(f"| {proj} | {res.files[proj]} | {by_proj[proj]} | {detail or '—'} |")
    for proj in sorted(by_proj, key=lambda p: (-by_proj[p], p)):
        out += ["", f"## {proj}", "", "| Файл:рядок | Правило | Фрагмент |", "|---|---|---|"]
        for f in (f for f in res.findings if f.project == proj):
            out.append(f"| `{f.file}:{f.line}` | `{f.rule}` | `{md_cell(f.fragment)}` |")
    if res.unparsed:
        out += ["", "## Не розібрано (SyntaxError)", ""] + [f"- `{u}`" for u in res.unparsed]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Статичний скан коду на зайві запити до БД і Redis (лише читання).")
    ap.add_argument("--root", default=str(ROOT), help="корінь стека (типово — той, де лежить скрипт)")
    ap.add_argument("--only", nargs="*", help="шляхи проєктів відносно кореня (stack — '.')")
    ap.add_argument("--rule", nargs="*", choices=sorted(RULES), help="лише ці правила")
    ap.add_argument("--include-tests", action="store_true", help="сканувати й тести та міграції")
    ap.add_argument("--include-vendored", action="store_true", help="сканувати й .venv/node_modules/site-packages")
    ap.add_argument("--md", help="записати Markdown-звіт у файл")
    ap.add_argument("--summary", action="store_true", help="лише підсумок, без рядка на кожну знахідку")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # консоль Windows у cp1251 не друкує все, що є у фрагментах
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    root = Path(args.root).resolve()
    projects = [(root / p).resolve() for p in args.only] if args.only else default_projects(root)
    missing = [p for p in projects if not p.is_dir()]
    if missing:
        print(f"FAIL: немає тек: {', '.join(str(p) for p in missing)}")
        return 2
    res = scan_projects(root, projects, set(args.rule or RULES), args.include_tests, args.include_vendored)

    if not args.summary:
        for f in res.findings:
            print(f"{f.project}\t{f.file}:{f.line}\t{f.rule}\t{f.fragment}")
    by_rule = Counter(f.rule for f in res.findings)
    print(
        f"OK: проєктів {len(res.files)}, файлів {sum(res.files.values())}, знахідок {len(res.findings)}"
        f" ({', '.join(f'{r} {n}' for r, n in by_rule.most_common()) or '—'}); не розібрано {len(res.unparsed)}"
    )
    if args.md:
        Path(args.md).write_bytes(render_md(res, root).encode("utf-8"))
        print(f"Звіт: {args.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
