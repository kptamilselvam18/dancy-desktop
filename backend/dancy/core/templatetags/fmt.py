from django import template

register = template.Library()


def indian(n, decimals=0):
    """1234567.8 -> '12,34,568' (Indian digit grouping)."""
    neg = n < 0
    s = f'{abs(n):.{decimals}f}'
    whole, _, frac = s.partition('.')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ','.join(groups + [tail])
    return ('-' if neg else '') + whole + (('.' + frac) if frac else '')


@register.filter
def num(v, decimals=None):
    if v is None or v == '':
        return '—'
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    if decimals is None:
        decimals = 0 if abs(v) >= 1000 else 2
    return indian(v, int(decimals))


@register.filter
def signed(v):
    return '—' if v is None else f'{v:+.2f}'
