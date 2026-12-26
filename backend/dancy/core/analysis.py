"""Derived metrics: top ratios, compounded growth, pros & cons."""
from . import data
from .data import CR, clean


def _row(table, name):
    if not table:
        return []
    for r in table['rows']:
        if r['name'] == name:
            return r['values']
    return []


def _last(vals, back=0):
    vals = [v for v in vals if v is not None]
    return vals[-1 - back] if len(vals) > back else None


def cagr(vals, years):
    vals = [v for v in vals if v is not None]
    if len(vals) <= years:
        return None
    start, end = vals[-1 - years], vals[-1]
    if not start or start <= 0 or end is None or end <= 0:
        return None
    return ((end / start) ** (1 / years) - 1) * 100


def growth(vals, years):
    """CAGR if possible, else simple % change for 1 year."""
    if years == 1:
        a, b = _last(vals, 1), _last(vals)
        return (b / a - 1) * 100 if a and b is not None and a > 0 else None
    return cagr(vals, years)


def ttm(quarter_vals):
    q = [v for v in quarter_vals if v is not None]
    return sum(q[-4:]) if len(q) >= 4 else None


def price_cagr(hist, years):
    """Annualised price return over `years` using dated history."""
    from datetime import date, timedelta
    if not hist or not hist['dates']:
        return None
    end = date.fromisoformat(hist['dates'][-1])
    cutoff = (end - timedelta(days=int(years * 365.25))).isoformat()
    if hist['dates'][0] > cutoff:
        return None
    last = hist['close'][-1]
    for d, c in zip(hist['dates'], hist['close']):
        if d >= cutoff and c and last:
            if years >= 1:
                return ((last / c) ** (1 / years) - 1) * 100
            return (last / c - 1) * 100
    return None


def pct(v):
    """Yahoo returns ratios as fractions; Screener shows percentages."""
    return v * 100 if v is not None else None


def compute_metrics(ysym, hist=None):
    """One flat dict of screenable metrics for a company."""
    info = data.get_info(ysym) or {}
    quote = data.get_quote(ysym) or {}
    fin = data.get_financials(ysym)
    holders = data.get_holders(ysym) or {}
    if hist is None:
        hist = data.get_history(ysym, '3y')

    if hist and hist.get('dates') and hist.get('volume') and ysym.endswith('.NS'):
        from .market import put
        pts=[[d,v,vol,None] for d,v,vol in zip(hist['dates'],hist['close'],hist['volume']) if v and v>0]
        if pts:put('daily',ysym[:-3],dict(points=pts[-260:]))
    return from_sources(info,quote,fin,holders,hist)

def from_sources(info,quote,fin,holders,hist):
    def g(k):
        return clean(info.get(k))

    pl, q = fin.get('profit_loss'), fin.get('quarters')
    sales_y, np_y = _row(pl, 'Sales'), _row(pl, 'Net Profit')
    sales_ttm = ttm(_row(q, 'Sales')) or _last(sales_y)
    np_ttm = ttm(_row(q, 'Net Profit')) or _last(np_y)
    op_ttm = ttm(_row(q, 'Operating Profit')) or _last(_row(pl, 'Operating Profit'))
    price = quote.get('price') or g('currentPrice')
    mcap = (quote.get('market_cap') or g('marketCap') or 0) / CR or None
    pe = (mcap / np_ttm) if mcap and np_ttm and np_ttm > 0 else g('trailingPE')
    bv = g('bookValue')
    debt = _last(_row(fin.get('balance_sheet'), 'Borrowings'))
    networth = None
    bs = fin.get('balance_sheet')
    if bs:
        eq, res = _last(_row(bs, 'Equity Capital')), _last(_row(bs, 'Reserves'))
        networth = (eq or 0) + (res or 0) if eq is not None or res is not None else None
    if bv and g('sharesOutstanding'):
        # Yahoo's per-share book value is more reliable than its consolidated
        # equity line (which can include minority interest for groups/banks).
        networth = bv * g('sharesOutstanding') / CR
    pg3 = cagr(np_y, 3)
    # Prefer trailing dividend / price; Yahoo's dividendYield is already a %.
    dy = (g('trailingAnnualDividendRate') / price * 100
          if g('trailingAnnualDividendRate') and price else g('dividendYield'))
    m = {
        'current_price': price,
        'market_cap': mcap,
        'pe': pe,
        'pb': (price / bv) if price and bv and bv > 0 else g('priceToBook'),
        'book_value': bv,
        'dividend_yield': dy,
        'roe': (np_ttm / networth * 100) if np_ttm and networth and networth > 0
        else pct(g('returnOnEquity')),
        'roce': _last(_row(fin.get('ratios'), 'ROCE %')),
        'debt_to_equity': (debt / networth) if debt is not None and networth else
        (g('debtToEquity') / 100 if g('debtToEquity') is not None else None),
        'current_ratio': g('currentRatio'),
        'opm': (op_ttm / sales_ttm * 100) if op_ttm and sales_ttm else None,
        'npm': (np_ttm / sales_ttm * 100) if np_ttm is not None and sales_ttm else None,
        'sales': sales_ttm,
        'net_profit': np_ttm,
        'eps': g('trailingEps'),
        'sales_growth': growth(sales_y, 1),
        'profit_growth': growth(np_y, 1),
        'sales_growth_3y': cagr(sales_y, 3),
        'profit_growth_3y': pg3,
        'debt': debt,
        'free_cash_flow': _last(_row(fin.get('cash_flow'), 'Free Cash Flow')),
        'promoter_holding': holders.get('Promoters'),
        'institutional_holding': holders.get('Institutions'),
        'high_52w': quote.get('high_52w'),
        'low_52w': quote.get('low_52w'),
        'return_1y': price_cagr(hist, 1),
        'return_3m': price_cagr(hist, 0.25),
        'beta': g('beta'),
        'ev_ebitda': g('enterpriseToEbitda'),
        'peg': (pe / pg3) if pe and pg3 and pg3 > 0 else None,
    }
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}


def growth_tables(fin, hist_long):
    """Screener's 'Compounded Sales Growth' etc. boxes."""
    pl, q = fin.get('profit_loss'), fin.get('quarters')
    sales, np_ = _row(pl, 'Sales'), _row(pl, 'Net Profit')
    qs = [v for v in _row(q, 'Sales') if v is not None]
    qn = [v for v in _row(q, 'Net Profit') if v is not None]
    yoy_s = ((qs[-1] / qs[-5] - 1) * 100) if len(qs) >= 5 and qs[-5] else None
    yoy_p = ((qn[-1] / qn[-5] - 1) * 100) if len(qn) >= 5 and qn[-5] and qn[-5] > 0 else None
    roe = [v for v in _row(fin.get('ratios'), 'ROE %') if v is not None]

    def avg(vals, n):
        return sum(vals[-n:]) / n if len(vals) >= n else None
    return [
        {'title': 'Compounded Sales Growth', 'items': [
            ('3 Years', cagr(sales, 3)), ('1 Year', growth(sales, 1)),
            ('Latest Qtr YoY', yoy_s)]},
        {'title': 'Compounded Profit Growth', 'items': [
            ('3 Years', cagr(np_, 3)), ('1 Year', growth(np_, 1)),
            ('Latest Qtr YoY', yoy_p)]},
        {'title': 'Stock Price CAGR', 'items': [
            ('10 Years', price_cagr(hist_long, 10)), ('5 Years', price_cagr(hist_long, 5)),
            ('3 Years', price_cagr(hist_long, 3)), ('1 Year', price_cagr(hist_long, 1))]},
        {'title': 'Return on Equity', 'items': [
            ('3 Years', avg(roe, 3)), ('Last Year', roe[-1] if roe else None)]},
    ]


def pros_cons(m):
    """Rule-based strengths / weaknesses, in Screener's style."""
    pros, cons = [], []

    def has(k, op, v):
        x = m.get(k)
        return x is not None and (x > v if op == '>' else x < v)
    if has('debt_to_equity', '<', 0.1) and m['debt_to_equity']>=0:
        pros.append('Company is almost debt free.')
    if has('roe', '>', 20):
        pros.append(f"Company has a good return on equity (ROE) of {m['roe']:.1f}%.")
    if has('roce', '>', 20):
        pros.append(f"Company has a healthy ROCE of {m['roce']:.1f}%.")
    if has('dividend_yield', '>', 2):
        pros.append(f"Stock is providing a good dividend yield of {m['dividend_yield']:.2f}%.")
    if has('profit_growth_3y', '>', 20):
        pros.append(f"Company has delivered good profit growth of "
                    f"{m['profit_growth_3y']:.1f}% CAGR over last 3 years.")
    if has('pb', '<', 1) and has('pb', '>', 0):
        pros.append(f"Stock is trading at {m['pb']:.2f} times its book value.")
    if has('promoter_holding', '>', 50):
        pros.append(f"Reported insider ownership is {m['promoter_holding']:.1f}%.")
    if has('pe', '>', 60):
        cons.append(f"Stock is trading at a high P/E of {m['pe']:.1f}.")
    if has('pb', '>', 8):
        cons.append(f"Stock is trading at {m['pb']:.1f} times its book value.")
    if has('roe', '<', 10) and m.get('roe') is not None:
        cons.append(f"Company has a low return on equity of {m['roe']:.1f}%.")
    if has('sales_growth_3y', '<', 8):
        cons.append(f"The company has delivered a poor sales growth of "
                    f"{m['sales_growth_3y']:.1f}% over past three years.")
    if has('debt_to_equity', '>', 1):
        cons.append(f"Company has a high debt to equity of {m['debt_to_equity']:.2f}.")
    if has('net_profit', '<', 0):
        cons.append('Company is making losses on a trailing twelve month basis.')
    if has('dividend_yield', '<', 0.01):
        cons.append('Company is not paying out dividend.')
    if has('promoter_holding', '<', 25) and m.get('promoter_holding'):
        cons.append(f"Reported insider ownership is low at {m['promoter_holding']:.1f}%.")
    return pros, cons
