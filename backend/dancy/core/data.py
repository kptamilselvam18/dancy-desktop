"""Live market data from Yahoo Finance (via yfinance), cached.

Money values from helpers are in INR Crores (1 Cr = 1e7) unless noted.
"""
import logging
import os
import threading
_local = threading.local()
import math

import pandas as pd
import yfinance as yf
from django.conf import settings
from django.core.cache import cache

log = logging.getLogger('dancy')
CR = 1e7

INDICES = {'NIFTY 50': '^NSEI', 'SENSEX': '^BSESN', 'NIFTY BANK': '^NSEBANK',
           'NIFTY IT': '^CNXIT'}


def clean(v):
    """Convert numpy/NaN values to plain floats or None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def limited():
    import time
    return max(0, int((cache.get('yahoo-retry-at') or 0)-time.time()))

def cached(key, ttl, fn):
    fresh = getattr(_local,'fresh',False)
    val = None if fresh else cache.get(key)
    if fresh and key.startswith('info:') and getattr(_local,'key',None)==key:
        return _local.info
    if val is None:
        yahoo=key.split(':',1)[0] in ('info','quote','quick','hist','stmts','holders','actions','news','named','future')
        if yahoo and limited():
            return None
        try:
            val = fn()
        except Exception as exc:  # network / upstream errors
            if yahoo and any(x in str(exc).lower() for x in ('too many requests','rate limit','429 client error')):
                import time
                cache.set('yahoo-retry-at',time.time()+3600,3600)
            log.warning('fetch failed for %s: %s', key, exc)
            return None
        if val is not None:
            cache.set(key, val, ttl)
            if fresh and key.startswith('info:'):
                _local.key, _local.info = key, val
    return val


def get_info(ysym):
    return cached(f'info:{ysym}', settings.FUNDAMENTALS_TTL,
                  lambda: yf.Ticker(ysym).info or None)


def get_quote(ysym, fast=False):
    """Fast-changing price fields (short cache)."""
    if ysym.endswith('.NS'):
        from . import nse_mcp
        primary=nse_mcp.quote(ysym[:-3], refresh=True) if fast else nse_mcp.quote(ysym[:-3])
        if primary:
            if fast:return primary
            if not primary.get('high_52w') or not primary.get('low_52w'):
                primary.update(nse_mcp.range52(ysym[:-3]))
            return primary
    def fetch():
        fi = yf.Ticker(ysym).fast_info
        price, prev = clean(fi.last_price), clean(fi.previous_close)
        if fast and price is not None:
            return dict(price=price,prev_close=prev,change=price-prev if prev else None,
                        change_pct=(price/prev-1)*100 if prev else None)
        if price is None:
            return None
        return {
            'price': price, 'prev_close': prev,
            'change': (price - prev) if prev else None,
            'change_pct': ((price / prev - 1) * 100) if prev else None,
            'day_high': clean(fi.day_high), 'day_low': clean(fi.day_low),
            'high_52w': clean(fi.year_high), 'low_52w': clean(fi.year_low),
            'market_cap': clean(fi.market_cap),
            'volume': clean(fi.last_volume),
        }
    return cached(f'quick:{ysym}' if fast else f'quote:{ysym}', settings.QUOTE_TTL, fetch)


def get_history(ysym, period='1y'):
    """Daily OHLCV with 50/200 DMA. Returns dict of parallel lists."""
    if period not in ('1mo', '6mo', '1y', '3y', '5y', '10y', 'max'):
        period = '1y'

    def fetch():
        # Always pull extra history so the 200 DMA is valid from day one.
        fetch_period = {'1mo': '1y', '6mo': '2y', '1y': '2y', '3y': '5y',
                        '5y': '10y'}.get(period, 'max')
        h = yf.Ticker(ysym).history(period=fetch_period, auto_adjust=False)
        if h.empty:
            return None
        h['dma50'] = h['Close'].rolling(50).mean()
        h['dma200'] = h['Close'].rolling(200).mean()
        days = {'1mo': 31, '6mo': 183, '1y': 366, '3y': 1096, '5y': 1827,
                '10y': 3653}.get(period)
        if days:
            h = h[h.index >= h.index[-1] - pd.Timedelta(days=days)]
        if len(h) > 1500:   # thin long ranges to weekly points
            h = h.iloc[::5]
        return {
            'dates': [d.strftime('%Y-%m-%d') for d in h.index],
            'close': [clean(x) for x in h['Close']],
            'volume': [clean(x) for x in h['Volume']],
            'dma50': [clean(x) for x in h['dma50']],
            'dma200': [clean(x) for x in h['dma200']],
        }
    return cached(f'hist:{ysym}:{period}', settings.HISTORY_TTL, fetch)


def _pick(df, *names):
    """First matching row of a yfinance statement as {Timestamp: value}."""
    for n in names:
        if df is not None and n in df.index:
            return {c: clean(v) for c, v in df.loc[n].items()}
    return {}


def _cr(series):
    return {k: (v / CR if v is not None else None) for k, v in series.items()}


def _raw_statements(ysym):
    """Pull raw statements once and keep them as plain dicts for caching."""
    def fetch():
        t = yf.Ticker(ysym)
        out = {}
        for key, attr in (('inc', 'income_stmt'), ('qinc', 'quarterly_income_stmt'),
                          ('bal', 'balance_sheet'), ('cf', 'cashflow')):
            df = getattr(t, attr)
            if df is None or df.empty:
                out[key] = None
                continue
            df = df[sorted(df.columns)]          # oldest -> newest
            # Drop periods that are entirely empty (Yahoo pads some)
            df = df.loc[:, df.notna().sum() > 3]
            out[key] = df
        return out
    return cached(f'stmts:{ysym}', settings.FUNDAMENTALS_TTL, fetch)


def _table(cols, fmt, rows):
    """rows: list of (name, {col: value}, kind) -> JSON-friendly table."""
    # Drop periods where Yahoo has no data for any displayed row
    cols = [c for c in cols if any(s.get(c) is not None for _, s, _ in rows)]
    return {
        'periods': [c.strftime(fmt) for c in cols],
        'rows': [{'name': n, 'kind': k, 'values': [s.get(c) for c in cols]}
                 for n, s, k in rows if any(s.get(c) is not None for c in cols)],
    }


def _div(a, b, mult=1.0):
    return {c: (a[c] / b[c] * mult) if a.get(c) is not None and b.get(c) else None
            for c in b}


def _other_and_op(df, cols, pbt, interest, dep, ebitda, oth_int, oth_misc):
    """Other income and a reconciled Operating Profit (OP + OI - Int - Dep = PBT)."""
    is_bank = not ebitda and not _pick(df, 'Operating Income')
    other, op = {}, {}
    for c in cols:
        if pbt.get(c) is None:
            continue
        i, d = interest.get(c) or 0, dep.get(c) or 0
        if is_bank:   # lenders: revenue is already net of interest expense
            op[c] = pbt[c] + d
            continue
        if oth_int.get(c) is not None or oth_misc.get(c) is not None:
            other[c] = (oth_int.get(c) or 0) + (oth_misc.get(c) or 0)
        elif ebitda.get(c) is not None:
            other[c] = pbt[c] + i + d - ebitda[c]
        else:
            other[c] = 0.0
        if dep.get(c) is None and ebitda.get(c) is not None:
            op[c] = ebitda[c]   # quarterly data often lacks depreciation
        else:
            op[c] = pbt[c] + i + d - other[c]
    return other, op


def build_pl(df, fmt):
    """Profit & Loss in Screener's layout (values in Cr)."""
    if df is None:
        return None
    cols = list(df.columns)
    sales = _cr(_pick(df, 'Total Revenue', 'Operating Revenue'))
    ebitda = _cr(_pick(df, 'EBITDA', 'Normalized EBITDA'))
    oth_int = _cr(_pick(df, 'Interest Income Non Operating'))
    oth_misc = _cr(_pick(df, 'Other Non Operating Income Expenses'))
    dep = _cr(_pick(df, 'Reconciled Depreciation',
                    'Depreciation And Amortization In Income Statement'))
    interest = _cr(_pick(df, 'Interest Expense', 'Interest Expense Non Operating'))
    pbt = _cr(_pick(df, 'Pretax Income'))
    tax = _cr(_pick(df, 'Tax Provision'))
    np_ = _cr(_pick(df, 'Net Income Common Stockholders', 'Net Income'))
    eps = _pick(df, 'Diluted EPS', 'Basic EPS')
    other, op = _other_and_op(df, cols, pbt, interest, dep, ebitda, oth_int, oth_misc)
    if not ebitda and not _pick(df, 'Operating Income'):
        interest = {}   # bank interest expense is already netted out of revenue
    expenses = {c: sales[c] - op[c] if sales.get(c) is not None and op.get(c) is not None
                else None for c in cols}
    return _table(cols, fmt, [
        ('Sales', sales, 'num'), ('Expenses', expenses, 'num'),
        ('Operating Profit', op, 'num'), ('OPM %', _div(op, sales, 100), 'pct'),
        ('Other Income', other, 'num'), ('Interest', interest, 'num'),
        ('Depreciation', dep, 'num'), ('Profit before tax', pbt, 'num'),
        ('Tax %', _div(tax, pbt, 100), 'pct'), ('Net Profit', np_, 'num'),
        ('EPS in Rs', eps, 'eps'),
    ])


def _sub(a, *bs):
    return {c: a[c] - sum((b.get(c) or 0) for b in bs) if a.get(c) is not None
            else None for c in a}


def build_bs(df):
    if df is None:
        return None
    cols = list(df.columns)
    eq = _cr(_pick(df, 'Common Stock', 'Capital Stock'))
    networth = _cr(_pick(df, 'Stockholders Equity', 'Common Stock Equity'))
    reserves = _sub(networth, eq)
    debt = _cr(_pick(df, 'Total Debt'))
    total = _cr(_pick(df, 'Total Assets'))
    minority = _cr(_pick(df, 'Minority Interest'))
    other_liab = _sub(total, networth, debt, minority)
    fixed = _cr(_pick(df, 'Net PPE'))
    cwip = _cr(_pick(df, 'Construction In Progress'))
    inv = _cr(_pick(df, 'Investmentin Financial Assets', 'Investments And Advances',
                    'Long Term Equity Investment'))
    other_assets = _sub(total, fixed, cwip, inv)
    return _table(cols, '%b %Y', [
        ('Equity Capital', eq, 'num'), ('Reserves', reserves, 'num'),
        ('Borrowings', debt, 'num'), ('Other Liabilities', other_liab, 'num'),
        ('Total Liabilities', total, 'num'), ('Fixed Assets', fixed, 'num'),
        ('CWIP', cwip, 'num'), ('Investments', inv, 'num'),
        ('Other Assets', other_assets, 'num'), ('Total Assets', total, 'num'),
    ])


def build_cf(df):
    if df is None:
        return None
    cols = list(df.columns)
    op = _cr(_pick(df, 'Operating Cash Flow'))
    inv = _cr(_pick(df, 'Investing Cash Flow'))
    fin = _cr(_pick(df, 'Financing Cash Flow'))
    net = {c: sum(x.get(c) or 0 for x in (op, inv, fin)) if op.get(c) is not None
           else None for c in cols}
    fcf = _cr(_pick(df, 'Free Cash Flow'))
    return _table(cols, '%b %Y', [
        ('Cash from Operating Activity', op, 'num'),
        ('Cash from Investing Activity', inv, 'num'),
        ('Cash from Financing Activity', fin, 'num'),
        ('Net Cash Flow', net, 'num'), ('Free Cash Flow', fcf, 'num'),
    ])


def build_ratios(inc, bal):
    if inc is None or bal is None:
        return None
    cols = [c for c in inc.columns if c in set(bal.columns)]
    if not cols:
        return None
    inc, bal = inc[cols], bal[cols]
    sales = _pick(inc, 'Total Revenue', 'Operating Revenue')
    cogs = _pick(inc, 'Cost Of Revenue', 'Reconciled Cost Of Revenue')
    ebit = _pick(inc, 'EBIT', 'Operating Income')
    ni = _pick(inc, 'Net Income Common Stockholders', 'Net Income')
    rec = _pick(bal, 'Accounts Receivable', 'Receivables')
    invt = _pick(bal, 'Inventory')
    pay = _pick(bal, 'Accounts Payable', 'Payables')
    wc = _pick(bal, 'Working Capital')
    eq = _pick(bal, 'Stockholders Equity', 'Common Stock Equity')
    debt = _pick(bal, 'Total Debt')
    cap = {c: (eq.get(c) or 0) + (debt.get(c) or 0) if eq.get(c) else None for c in cols}
    debtor = _div(rec, sales, 365)
    inv_days = _div(invt, cogs, 365)
    payable = _div(pay, cogs, 365)
    ccc = {c: (debtor.get(c) or 0) + (inv_days.get(c) or 0) - (payable.get(c) or 0)
           if debtor.get(c) is not None else None for c in cols}
    return _table(cols, '%b %Y', [
        ('Debtor Days', debtor, 'days'), ('Inventory Days', inv_days, 'days'),
        ('Days Payable', payable, 'days'), ('Cash Conversion Cycle', ccc, 'days'),
        ('Working Capital Days', _div(wc, sales, 365), 'days'),
        ('ROCE %', _div(ebit, cap, 100), 'pct'), ('ROE %', _div(ni, eq, 100), 'pct'),
    ])


def get_financials(ysym):
    """All Screener-style tables for a company."""
    from .periods import archive
    raw = _raw_statements(ysym)
    return archive(ysym.removesuffix('.NS'),tables_from_raw(raw))

def tables_from_raw(raw):
    if not raw:
        return {}
    return {
        'quarters': build_pl(raw['qinc'], '%b %Y'),
        'profit_loss': build_pl(raw['inc'], '%b %Y'),
        'balance_sheet': build_bs(raw['bal']),
        'cash_flow': build_cf(raw['cf']),
        'ratios': build_ratios(raw['inc'], raw['bal']),
    }


def get_holders(ysym):
    """Ownership split. Yahoo 'insiders' ~= promoter group for NSE stocks."""
    def fetch():
        mh = yf.Ticker(ysym).major_holders
        if mh is None or mh.empty:
            return None
        v = {k: clean(r.iloc[0]) for k, r in mh.iterrows()}
        if v.get('insidersPercentHeld') is None or v.get('institutionsPercentHeld') is None:
            return None
        promoter = (v.get('insidersPercentHeld') or 0) * 100
        inst = (v.get('institutionsPercentHeld') or 0) * 100
        return {'Promoters': round(promoter, 2), 'Institutions': round(inst, 2),
                'Public & Others': round(max(0.0, 100 - promoter - inst), 2),
                'institutions_count': v.get('institutionsCount')}
    return cached(f'holders:{ysym}', settings.FUNDAMENTALS_TTL, fetch)


def get_actions(ysym):
    def fetch():
        t = yf.Ticker(ysym)
        divs = [{'date': d.strftime('%Y-%m-%d'), 'type': 'Dividend',
                 'detail': f'Rs {clean(v):g} per share'} for d, v in t.dividends.items()]
        splits = [{'date': d.strftime('%Y-%m-%d'), 'type': 'Split',
                   'detail': f'{clean(v):g}:1'} for d, v in t.splits.items()]
        return sorted(divs + splits, key=lambda x: x['date'], reverse=True)[:40]
    return cached(f'actions:{ysym}', settings.FUNDAMENTALS_TTL, fetch) or []


def get_news(ysym):
    def fetch():
        items = []
        for n in yf.Ticker(ysym).news or []:
            c = n.get('content') or n
            url = ((c.get('canonicalUrl') or {}).get('url') or c.get('link'))
            if c.get('title') and url:
                items.append({'title': c['title'], 'url': url,
                              'date': (c.get('pubDate') or '')[:10],
                              'source': (c.get('provider') or {}).get('displayName', '')})
        return items
    return cached(f'news:{ysym}', 1800, fetch) or []


def get_indices():
    out = []
    for name, sym in INDICES.items():
        q = get_quote(sym)
        if q:
            out.append({'name': name, **q})
    return out

