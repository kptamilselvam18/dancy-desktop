"""Safe parser/evaluator for Screener-style queries (no eval()).

Grammar:  expr  := or ;  or := and (OR and)* ;  and := not (AND not)*
          not   := NOT not | cmp ;  cmp := sum (op sum)?
          sum   := term ((+|-) term)* ; term := atom ((*|/) atom)*
          atom  := number | metric | '(' expr ')' | '-' atom
"""
import re

from .metric_defs import METRICS


class QueryError(ValueError):
    pass


# label/key (lower) -> key, longest first so multi-word labels win
_NAMES = {}
for _k, (_label, _u) in METRICS.items():
    _NAMES[_label.lower()] = _k
    _NAMES[_k.lower()] = _k
    _NAMES[_k.replace('_', ' ')] = _k
_ALIASES = {'p/e': 'pe', 'pe ratio': 'pe', 'market cap': 'market_cap',
            'price': 'current_price', 'roe': 'roe', 'roce': 'roce',
            'debt to equity ratio': 'debt_to_equity', 'promoter': 'promoter_holding'}
_NAMES.update(_ALIASES)
_NAMES['insider estimate']='promoter_holding'
_SORTED = sorted(_NAMES, key=len, reverse=True)
_OPS = ['>=', '<=', '!=', '==', '>', '<', '=', '+', '-', '*', '/', '(', ')']


def tokenize(text, extra=()):
    names={**_NAMES, **{k:k for k in extra}}
    keys=sorted(names,key=len,reverse=True)
    text=re.sub(r'(?<=\d)%','',text)
    if len(text)>1500 or text.count('(')>35:
        raise QueryError('Expression too long')
    toks, i, s = [], 0, text.strip()
    low = s.lower()
    while i < len(s):
        if s[i].isspace():
            i += 1
            continue
        m = re.match(r'\d+(\.\d+)?', s[i:])
        if m:
            toks.append(('num', float(m.group()))); i += m.end(); continue
        for w in ('and', 'or', 'not'):
            if re.match(rf'{w}\b', low[i:]):
                toks.append(('kw', w)); i += len(w); break
        else:
            for name in keys:
                if low.startswith(name, i) and not (
                        i + len(name) < len(s) and s[i + len(name)].isalnum()
                        and name[-1].isalnum()):
                    toks.append(('var', names[name])); i += len(name); break
            else:
                for op in _OPS:
                    if s.startswith(op, i):
                        toks.append(('op', op)); i += len(op); break
                else:
                    raise QueryError(f'Unknown term near: "{s[i:i + 25]}"')
    return toks


_CMP = {'>': lambda a, b: a > b, '<': lambda a, b: a < b, '>=': lambda a, b: a >= b,
        '<=': lambda a, b: a <= b, '=': lambda a, b: a == b,
        '==': lambda a, b: a == b, '!=': lambda a, b: a != b}
_ARITH = {'+': lambda a, b: a + b, '-': lambda a, b: a - b,
          '*': lambda a, b: a * b, '/': lambda a, b: a / b if b else None}


def _arith(op, a, b):
    """Null-propagating arithmetic: missing data never matches."""
    return lambda r: (None if (x := a(r)) is None or (y := b(r)) is None
                      else _ARITH[op](x, y))


def _or(x,y):
    return True if x or y else (None if x is None or y is None else False)


def _and(x,y):
    return False if x is False or y is False else (None if x is None or y is None else True)


class _Parser:
    def __init__(self, toks):
        self.t, self.i, self.used = toks, 0, set()

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek(); self.i += 1; return tok

    def parse(self):
        if not self.t:
            raise QueryError('Query is empty')
        node = self.or_()
        if self.i != len(self.t):
            raise QueryError(f'Unexpected "{self.peek()[1]}"')
        return node

    def or_(self):
        n = self.and_()
        while self.peek() == ('kw', 'or'):
            self.take(); a, b = n, self.and_(); n = lambda r, a=a, b=b: _or(a(r), b(r))
        return n

    def and_(self):
        n = self.not_()
        while self.peek() == ('kw', 'and'):
            self.take(); a, b = n, self.not_(); n = lambda r, a=a, b=b: _and(a(r), b(r))
        return n

    def not_(self):
        if self.peek() == ('kw', 'not'):
            self.take(); a = self.not_(); return lambda r: None if (x := a(r)) is None else not x
        return self.cmp()

    def cmp(self):
        a = self.sum()
        kind, op = self.peek()
        if kind == 'op' and op in _CMP:
            self.take(); b = self.sum(); f = _CMP[op]
            return lambda r: None if (x := a(r)) is None or (y := b(r)) is None else f(x, y)
        return lambda r: None if (x := a(r)) is None else bool(x)

    def sum(self):
        n = self.term()
        while self.peek() in (('op', '+'), ('op', '-')):
            op = self.take()[1]; n = _arith(op, n, self.term())
        return n

    def term(self):
        n = self.atom()
        while self.peek() in (('op', '*'), ('op', '/')):
            op = self.take()[1]; n = _arith(op, n, self.atom())
        return n

    def atom(self):
        kind, val = self.take()
        if kind == 'num':
            return lambda r, v=val: v
        if kind == 'var':
            self.used.add(val)
            return lambda r, k=val: r.get(k)
        if (kind, val) == ('op', '-'):
            a = self.atom(); return lambda r: None if (x := a(r)) is None else -x
        if (kind, val) == ('op', '('):
            n = self.or_()
            if self.take() != ('op', ')'):
                raise QueryError('Missing closing parenthesis')
            return n
        raise QueryError(f'Unexpected "{val}"' if val else 'Query ended unexpectedly')


def compile_query(text, extra=()):
    """Return (predicate(row_dict) -> bool or None, set_of_metric_keys_used)."""
    p = _Parser(tokenize(text,extra))
    fn = p.parse()
    return fn, p.used


class Formula(_Parser):
    def or_(self):
        return self.sum()


def compile_ratio(text):
    p=Formula(tokenize(text))
    result=p.parse()
    if not p.used:
        raise QueryError('Use at least one financial metric')
    return result
