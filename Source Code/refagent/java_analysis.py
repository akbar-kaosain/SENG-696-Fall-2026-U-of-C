"""Lightweight, dependency-free analysis of Java source files.

This is not a full Java parser. It is a careful lexical scanner that is good
enough to find types, methods, fields and references for planning,
metrics and dependency analysis. Comments and string/char literals are
blanked out first (newlines preserved) so that braces and keywords inside
them never confuse the scanner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CONTROL_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "synchronized", "return", "new",
    "throw", "else", "do", "try", "assert", "case", "super", "this",
}
MODIFIERS = r"(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp|transient|volatile)"


def strip_comments_and_strings(src: str) -> str:
    """Replace comments and string/char literals with spaces, keeping newlines."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            j = src.find("\n", i)
            j = n if j == -1 else j
            out.append(" " * (j - i))
            i = j
        elif c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
        elif src.startswith('"""', i):  # text block
            j = src.find('"""', i + 3)
            j = n if j == -1 else j + 3
            out.append('"' + re.sub(r"[^\n]", " ", src[i + 1:j - 1]) + '"')
            i = j
        elif c in ('"', "'"):
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(c + " " * max(0, j - i - 2) + (c if j - i >= 2 else ""))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def match_brace(text: str, open_idx: int) -> int:
    """Return index of the brace closing the one at open_idx (or len-1)."""
    depth = 0
    for k in range(open_idx, len(text)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return k
    return len(text) - 1


def braces_balanced(src: str) -> bool:
    clean = strip_comments_and_strings(src)
    depth = 0
    for ch in clean:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


@dataclass
class MethodInfo:
    name: str
    params: list[str]
    start_line: int
    end_line: int
    loc: int
    cyclomatic: int
    is_constructor: bool = False
    visibility: str = "package"
    magic_numbers: int = 0
    long_statements: int = 0

    @property
    def param_count(self) -> int:
        return len(self.params)


@dataclass
class JavaClassInfo:
    path: str
    package: str
    name: str
    kind: str
    imports: list[str]
    methods: list[MethodInfo]
    field_count: int
    loc: int
    referenced_types: set[str] = field(default_factory=set)
    source: str = ""

    @property
    def qualified_name(self) -> str:
        return f"{self.package}.{self.name}" if self.package else self.name


_TYPE_DECL = re.compile(r"\b(class|interface|enum|record)\s+([A-Z_$][\w$]*)")
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.*]+)\s*;", re.M)
_METHOD = re.compile(
    r"(?P<mods>(?:" + MODIFIERS + r"\s+|@[\w.]+(?:\([^)]*\))?\s+)*)"
    r"(?:<[^>{};]*>\s+)?"
    r"(?:(?P<ret>[\w$.]+(?:\s*<[^{};()]*>)?(?:\s*\[\s*\])*)\s+)?"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^(){};]*)\)\s*"
    r"(?:throws\s+[\w$.,\s]+)?\{"
)
_DECISION = re.compile(r"\b(if|for|while|case|catch)\b|&&|\|\||\?(?=\s)")
_NUMBER = re.compile(r"(?<![\w.$])(\d+(?:\.\d+)?[lLfFdD]?)(?![\w.])")
_IDENT_TYPE = re.compile(r"\b([A-Z][\w$]*)\b")


def _line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def _split_params(params: str) -> list[str]:
    params = params.strip()
    if not params:
        return []
    depth, cur, out = 0, "", []
    for ch in params:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def count_loc(src: str) -> int:
    clean = strip_comments_and_strings(src)
    return sum(1 for line in clean.splitlines() if line.strip())


def analyze_source(source: str, path: str = "") -> JavaClassInfo:
    clean = strip_comments_and_strings(source)
    pkg_m = _PACKAGE.search(clean)
    package = pkg_m.group(1) if pkg_m else ""
    imports = _IMPORT.findall(clean)

    expected = re.sub(r"\.java$", "", path.replace("\\", "/").split("/")[-1]) if path else None
    decls = list(_TYPE_DECL.finditer(clean))
    primary = None
    for m in decls:
        if expected and m.group(2) == expected:
            primary = m
            break
    if primary is None and decls:
        primary = decls[0]
    if primary is None:
        return JavaClassInfo(path, package, expected or "", "unknown", imports, [], 0,
                             count_loc(source), set(), source)
    name, kind = primary.group(2), primary.group(1)

    body_open = clean.find("{", primary.end())
    body_close = match_brace(clean, body_open) if body_open != -1 else len(clean) - 1

    methods: list[MethodInfo] = []
    pos = body_open + 1 if body_open != -1 else 0
    while True:
        m = _METHOD.search(clean, pos, body_close)
        if not m:
            break
        mname = m.group("name")
        ret = m.group("ret")
        if mname in CONTROL_KEYWORDS or (ret in CONTROL_KEYWORDS if ret else False):
            pos = m.end()
            continue
        if ret and re.fullmatch(MODIFIERS, ret):
            ret = None
        is_ctor = ret is None
        if is_ctor and mname[0].islower():
            # e.g. a call like foo(x) { ... } is not legal Java; skip
            pos = m.end()
            continue
        if ret is None and mname != name and not mname[0].isupper():
            pos = m.end()
            continue
        open_idx = m.end() - 1
        close_idx = match_brace(clean, open_idx)
        body = clean[open_idx:close_idx + 1]
        start_line = _line_of(clean, m.start("name"))
        end_line = _line_of(clean, close_idx)
        loc = sum(1 for line in clean[m.start("name"):close_idx + 1].splitlines() if line.strip())
        cc = 1 + len(_DECISION.findall(body))
        mods = m.group("mods") or ""
        vis = "public" if "public" in mods else "protected" if "protected" in mods else \
            "private" if "private" in mods else "package"
        nums = [x for x in _NUMBER.findall(body) if x.rstrip("lLfFdD") not in ("0", "1", "0.0", "1.0", "2")]
        long_stmts = sum(1 for line in source.splitlines()[start_line - 1:end_line] if len(line.strip()) > 120)
        methods.append(MethodInfo(mname, _split_params(m.group("params")), start_line, end_line, loc, cc,
                                  is_ctor, vis, len(nums), long_stmts))
        pos = close_idx + 1

    # fields: statements directly inside the primary type body (depth 1)
    field_count = 0
    if body_open != -1:
        depth = 0
        seg = []
        for ch in clean[body_open:body_close + 1]:
            if ch == "{":
                depth += 1
                if depth == 2:
                    seg = []
                continue
            if ch == "}":
                depth -= 1
                if depth == 1:
                    seg = []
                continue
            if depth == 1:
                if ch == ";":
                    stmt = "".join(seg).strip()
                    head = stmt.split("=", 1)[0]
                    if stmt and "(" not in head and not stmt.startswith(("import", "package")):
                        field_count += max(1, head.count(",") + 1) if "<" not in head else 1
                    seg = []
                else:
                    seg.append(ch)
    refs = set(_IDENT_TYPE.findall(clean)) - {name}
    return JavaClassInfo(path, package, name, kind, imports, methods, field_count,
                         count_loc(source), refs, source)


def estimate_tokens(text: str) -> int:
    """Rough token estimate (about 4 characters per token for code)."""
    return max(1, len(text) // 4)
