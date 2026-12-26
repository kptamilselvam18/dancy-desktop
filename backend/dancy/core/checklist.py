"""Explainable screening checklist. Missing observations carry no pass or fail."""
from . import desk,market,reports
from .models import Company
from .query import compile_query

FIELDS='close_price rs_rank return_21d return_63d return_126d return_189d return_252d dma50 dma200 golden_cross rsi14 volatility_pct traded_cr delivery_1d delivery_5d delivery_21d fii_pct dii_pct promoter_pct promoter_change fii_change dii_change'.split()
MANUAL=[
'Growing end market','Policy support','Import substitution','Large addressable market',
'Essential demand','Exposure to expanding industries','New business segment','Higher-value product mix',
'Export opportunity','Capacity expansion','Order book visibility','Customer diversification',
'No material audit qualifications','Limited related-party risk','Competitive advantage']
RULES=[
'market_cap > 0 AND market_cap < 20000','sales_growth > 15','sales_growth_vs_3y_pp > 0',
'sales_yoy_pct > 20','profit_yoy_pct > 20','sales_qoq_pct > 0','profit_qoq_pct > 0',
'sales_growth_3y > 12','profit_growth_3y > 15','profit_growth > 15','profit_sales_growth_gap_pp > 0',
'opm > 15','npm > 8','q_opm > opm','roe > 15','roce > 18','debt_to_equity >= 0 AND debt_to_equity < 0.5',
'current_ratio > 1.5','free_cash_flow > 0','fcf_yield_pct > 2','net_profit > 0',
'pe > 0 AND pe < 30','peg > 0 AND peg < 1.5','ev_ebitda > 0 AND ev_ebitda < 15',
'promoter_pct > 45','promoter_change >= 0','fii_change > 0','dii_change > 0',
'rs_rank >= 70','close_price > dma50','dma50 > dma200','return_63d > 0',
'delivery_5d > delivery_21d','traded_cr > 5','below_high_pct >= 0 AND below_high_pct < 15']
def extras():
    result=market.universe()
    for sym,fields in reports.holdings().items():result.setdefault(sym,{}).update(fields)
    return result
def evaluate(r,checks,evidence):
    verdicts=[evidence.get(str(i)) for i in range(len(MANUAL))]+[fn(r) for fn in checks]
    yes=sum(x is True for x in verdicts)
    known=sum(x is not None for x in verdicts)
    return yes,known,verdicts
def scan(request,symbol=None):
    from .periods import standalone
    funcs=desk.ratios(desk.owner(request))
    saved=desk.items(request).filter(kind='criteria').first()
    rules=saved.value['rules'] if saved else RULES
    checks=[compile_query(q,funcs)[0] for q in rules]
    notes={n.name:n.value for n in desk.items(request).filter(kind='evidence')}
    extra=standalone()
    technical=extras()
    rows=[]
    qs=Company.objects.select_related('snapshot')
    if symbol:qs=qs.filter(symbol=symbol)
    for c in qs.iterator():
        snap=getattr(c,'snapshot',None)
        vals=desk.values(snap,funcs,extra.get(c.pk),technical.get(c.symbol))
        evidence=notes.get(c.symbol,{})
        yes,known,verdicts=evaluate(vals,checks,evidence)
        if symbol:return dict(company=c,manual=list(zip(MANUAL,verdicts)),checks=list(zip(rules,verdicts[len(MANUAL):])),yes=yes,known=known,note=evidence.get('note',''),stamp=snap.updated_at if snap else None)
        rows.append([c.symbol,c.name,yes,known-yes,50-known,known,c.industry,str(snap.updated_at.date()) if snap else None])
    rows.sort(key=lambda r:(-r[2],-r[5],r[0]))
    return rules,rows
