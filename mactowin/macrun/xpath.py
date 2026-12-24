"""XPath 1.0 over the nodes of foundation_xml: what -nodesForXPath:error: takes.

A query is compiled to a function of a context (node, position, size). Values are node lists, strings,
floats and booleans, converted as XPath says. Names match as they are written, prefix and all.
"""

from __future__ import annotations

import math
import re
from typing import Callable, List

_TOKEN = re.compile(r"""\s*(?:(\d+(?:\.\d*)?|\.\d+)|("[^"]*"|'[^']*')|(//|::|\.\.|!=|<=|>=|[()\[\]@,/|+\-=<>*.$])|"""
                    r"""([^\W\d][\w.\-]*(?::(?!:)(?:[^\W\d][\w.\-]*|\*))?))""")
AXES = {"child", "descendant", "descendant-or-self", "parent", "ancestor", "ancestor-or-self", "self", "attribute",
        "following-sibling", "preceding-sibling", "following", "preceding", "namespace"}
NODE_TYPES = {"text", "node", "comment", "processing-instruction"}
ELEMENT, ATTRIBUTE, INSTRUCTION, COMMENT, TEXT = 2, 3, 5, 6, 7


class XPathError(ValueError):
    pass


def tokens(text: str) -> list:
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if m is None:
            raise XPathError(f"unexpected {text[pos:pos + 10]!r}")
        kind = m.lastindex
        out.append((("number", "string", "op", "name")[kind - 1], m.group(kind)))
        pos = m.end()
    return out


# ======================================================================= values

def string(v) -> str:
    if isinstance(v, list):
        return v[0].text() if v else ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if math.isinf(v):
            return "Infinity" if v > 0 else "-Infinity"
        return str(int(v)) if v == int(v) else repr(v)
    return v


def number(v) -> float:
    if isinstance(v, (bool, float)):
        return float(v)
    s = string(v).strip()
    return float(s) if re.fullmatch(r"-?(\d+(\.\d*)?|\.\d+)", s) else math.nan


def boolean(v) -> bool:
    return bool(v) and not (isinstance(v, float) and math.isnan(v))


def compare(op: str, a, b) -> bool:
    if isinstance(a, list) and not isinstance(b, bool):
        return any(compare(op, n.text(), b) for n in a)
    if isinstance(b, list) and not isinstance(a, bool):
        return any(compare(op, a, n.text()) for n in b)
    if op in ("=", "!="):
        if isinstance(a, bool) or isinstance(b, bool):
            same = boolean(a) == boolean(b)
        elif isinstance(a, float) or isinstance(b, float):
            same = number(a) == number(b)
        else:
            same = a == b
        return same == (op == "=")
    x, y = number(a), number(b)
    return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]


# ======================================================================= nodes

def _descendants(n) -> list:
    out = []
    for c in n.children:
        out.append(c)
        out += _descendants(c)
    return out


def _ancestors(n) -> list:
    out = []
    while n.parent is not None:
        n = n.parent
        out.append(n)
    return out


def along(axis: str, n) -> list:
    """The nodes on an axis, nearest first."""
    if axis == "child":
        return list(n.children)
    if axis == "attribute":
        return list(n.attributes)
    if axis == "self":
        return [n]
    if axis == "parent":
        return [n.parent] if n.parent is not None else []
    if axis in ("descendant", "descendant-or-self"):
        return ([n] if axis.endswith("self") else []) + _descendants(n)
    if axis in ("ancestor", "ancestor-or-self"):
        return ([n] if axis.endswith("self") else []) + _ancestors(n)
    if axis in ("following-sibling", "preceding-sibling"):
        if n.parent is None or n.kind == ATTRIBUTE:
            return []
        i = next(i for i, c in enumerate(n.parent.children) if c is n)
        return n.parent.children[i + 1:] if axis.startswith("f") else n.parent.children[:i][::-1]
    if axis in ("following", "preceding"):
        out = []
        for a in [n] + _ancestors(n):
            for s in along(axis + "-sibling", a):
                out += [s] + _descendants(s) if axis == "following" else _descendants(s)[::-1] + [s]
        return out
    return []


def ordered(nodes: list) -> list:
    """In document order, each once."""
    unique = list({id(n): n for n in nodes}.values())
    if len(unique) < 2:
        return unique
    top = unique[0]
    while top.parent is not None:
        top = top.parent
    place, stack = {}, [top]
    while stack:
        n = stack.pop()
        place[id(n)] = len(place)
        stack += list(n.children)[::-1] + list(n.attributes)[::-1]
    return sorted(unique, key=lambda n: place.get(id(n), 1 << 60))


# ======================================================================= the parser

class Parser:
    def __init__(self, text: str):
        self.t, self.i = tokens(text), 0

    def peek(self, ahead: int = 0) -> tuple:
        return self.t[self.i + ahead] if self.i + ahead < len(self.t) else ("end", "")

    def take(self, value: str = "") -> tuple:
        got = self.peek()
        if got[0] == "end" or value and got[1] != value:
            raise XPathError(f"expected {value or 'more'!r}, found {got[1]!r}")
        self.i += 1
        return got

    def op(self, *values: str) -> str:
        kind, v = self.peek()
        if v in values and kind in ("op", "name"):
            self.i += 1
            return v
        return ""

    def whole(self) -> Callable:
        f = self.either()
        if self.peek()[0] != "end":
            raise XPathError(f"unexpected {self.peek()[1]!r}")
        return f

    def _chain(self, ops, below, make) -> Callable:
        left = below()
        while True:
            op = self.op(*ops)
            if not op:
                return left
            left = make(op, left, below())

    def either(self):
        return self._chain(("or",), self.both, lambda _o, a, b: lambda c: boolean(a(c)) or boolean(b(c)))

    def both(self):
        return self._chain(("and",), self.equal, lambda _o, a, b: lambda c: boolean(a(c)) and boolean(b(c)))

    def equal(self):
        return self._chain(("=", "!="), self.ordering, lambda o, a, b: lambda c: compare(o, a(c), b(c)))

    def ordering(self):
        return self._chain(("<", "<=", ">", ">="), self.sum, lambda o, a, b: lambda c: compare(o, a(c), b(c)))

    def sum(self):
        return self._chain(("+", "-"), self.product, lambda o, a, b: lambda c: number(a(c)) + (
            number(b(c)) if o == "+" else -number(b(c))))

    def product(self):
        def work(o, a, b):
            def f(c):
                x, y = number(a(c)), number(b(c))
                if o == "*":
                    return x * y
                if y == 0 or math.isnan(x) or math.isnan(y):
                    return math.nan if o == "mod" or not x or math.isnan(x) or math.isnan(y) else math.copysign(math.inf, x)
                return x / y if o == "div" else math.fmod(x, y)
            return f
        return self._chain(("*", "div", "mod"), self.minus, work)

    def minus(self):
        if self.op("-"):
            f = self.minus()
            return lambda c: -number(f(c))
        return self.union()

    def union(self):
        return self._chain(("|",), self.path, lambda _o, a, b: lambda c: ordered(a(c) + b(c)))

    def path(self):
        kind, v = self.peek()
        start = None
        call = kind == "name" and self.peek(1)[1] == "(" and v not in NODE_TYPES
        if kind in ("number", "string") or v in ("(", "$") or call:
            start = self.primary()
            tests = self.predicates()
            if tests:
                primary = start
                start = lambda c: self.keep(primary(c), tests)  # noqa: E731
            if self.peek()[1] not in ("/", "//"):
                return start
        steps: List[Callable] = []
        absolute = False
        if start is None and self.peek()[1] in ("/", "//"):
            absolute = True
            if self.op("//"):
                steps.append(self.make_step("descendant-or-self", lambda n: True, []))
            else:
                self.take("/")
                if self.peek()[0] != "name" and self.peek()[1] not in ("@", ".", "..", "*"):
                    return lambda c: [self.root(c[0])]
            steps.append(self.step())
        elif start is None:
            steps.append(self.step())
        while self.peek()[1] in ("/", "//"):
            if self.take()[1] == "//":
                steps.append(self.make_step("descendant-or-self", lambda n: True, []))
            steps.append(self.step())

        def run(c):
            nodes = start(c) if start else [self.root(c[0])] if absolute else [c[0]]
            if not isinstance(nodes, list):
                raise XPathError("a path needs nodes")
            for s in steps:
                nodes = ordered([m for n in nodes for m in s(n)])
            return nodes
        return run

    @staticmethod
    def root(n):
        while n.parent is not None:
            n = n.parent
        return n

    @staticmethod
    def keep(nodes: list, tests: List[Callable]) -> list:
        for t in tests:
            size, kept = len(nodes), []
            for i, n in enumerate(nodes):
                v = t((n, i + 1, size))
                if v == i + 1 if isinstance(v, float) else boolean(v):
                    kept.append(n)
            nodes = kept
        return nodes

    def predicates(self) -> List[Callable]:
        out = []
        while self.op("["):
            out.append(self.either())
            self.take("]")
        return out

    def make_step(self, axis: str, test: Callable, tests: List[Callable]) -> Callable:
        return lambda n: self.keep([m for m in along(axis, n) if test(m)], tests)

    def step(self) -> Callable:
        if self.op(".."):
            return self.make_step("parent", lambda n: True, [])
        if self.op("."):
            return self.make_step("self", lambda n: True, [])
        axis = "attribute" if self.op("@") else "child"
        if self.peek()[0] == "name" and self.peek(1)[1] == "::":
            axis = self.take()[1]
            self.take("::")
            if axis not in AXES:
                raise XPathError(f"no axis {axis!r}")
        kind, v = self.take()
        main = ATTRIBUTE if axis == "attribute" else ELEMENT
        if v == "*":
            def test(n): return n.kind == main
        elif kind != "name":
            raise XPathError(f"unexpected {v!r}")
        elif v in NODE_TYPES and self.peek()[1] == "(":
            self.take("(")
            target = self.take()[1][1:-1] if self.peek()[0] == "string" else ""
            self.take(")")
            wanted = {"text": TEXT, "comment": COMMENT, "processing-instruction": INSTRUCTION}.get(v)
            def test(n): return (wanted is None or n.kind == wanted) and (not target or n.name == target)
        elif v.endswith(":*"):
            def test(n): return n.kind == main and n.name.startswith(v[:-1])
        else:
            def test(n): return n.kind == main and n.name == v
        return self.make_step(axis, test, self.predicates())

    def primary(self) -> Callable:
        kind, v = self.take()
        if kind == "number":
            return lambda c, x=float(v): x
        if kind == "string":
            return lambda c, x=v[1:-1]: x
        if v == "(":
            f = self.either()
            self.take(")")
            return f
        if kind != "name":
            raise XPathError(f"unexpected {v!r}")
        self.take("(")
        args: List[Callable] = []
        while not self.op(")"):
            if args:
                self.take(",")
            args.append(self.either())
        if v not in FUNCTIONS:
            raise XPathError(f"no function {v}()")
        return lambda c, fn=FUNCTIONS[v]: fn(c, *(a(c) for a in args))


def _round(x: float) -> float:
    return x if math.isnan(x) or math.isinf(x) else float(math.floor(x + 0.5))


def _substring(c, s, start, length=None):
    s, first = string(s), _round(number(start))
    end = math.inf if length is None else first + _round(number(length))
    return "".join(ch for i, ch in enumerate(s, 1) if first <= i < end)


def _translate(c, s, old, new):
    old, new = string(old), string(new)
    table = {}
    for i, ch in enumerate(old):
        table.setdefault(ord(ch), new[i] if i < len(new) else None)
    return string(s).translate(table)


def _named(c, nodes, local):
    n = c[0] if nodes is None else nodes[0] if nodes else None
    name = (n.name or "") if n is not None else ""
    return name.rpartition(":")[2] if local else name


FUNCTIONS = {
    "position": lambda c: float(c[1]), "last": lambda c: float(c[2]), "count": lambda c, n: float(len(n)),
    "name": lambda c, n=None: _named(c, n, False), "local-name": lambda c, n=None: _named(c, n, True),
    "namespace-uri": lambda c, n=None: ([c[0]] if n is None else n)[0].uri() if n is None or n else "",
    "string": lambda c, v=None: string([c[0]] if v is None else v), "concat": lambda c, *v: "".join(map(string, v)),
    "starts-with": lambda c, a, b: string(a).startswith(string(b)), "contains": lambda c, a, b: string(b) in string(a),
    "substring-before": lambda c, a, b: string(a).partition(string(b))[0] if string(b) in string(a) else "",
    "substring-after": lambda c, a, b: string(a).partition(string(b))[2], "substring": _substring,
    "string-length": lambda c, v=None: float(len(string([c[0]] if v is None else v))),
    "normalize-space": lambda c, v=None: " ".join(string([c[0]] if v is None else v).split()), "translate": _translate,
    "boolean": lambda c, v: boolean(v), "not": lambda c, v: not boolean(v), "true": lambda c: True,
    "false": lambda c: False, "number": lambda c, v=None: number([c[0]] if v is None else v),
    "sum": lambda c, n: float(sum(number([x]) for x in n)), "floor": lambda c, v: float(math.floor(number(v))),
    "ceiling": lambda c, v: float(math.ceil(number(v))), "round": lambda c, v: _round(number(v)),
}


def evaluate(node, query: str):
    """A query's value from a node: a list of nodes, a string, a float or a boolean."""
    return Parser(query).whole()((node, 1, 1))
