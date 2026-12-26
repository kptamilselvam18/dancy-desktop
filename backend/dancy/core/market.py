"""Local market history, public-file import and dated valuations."""
import csv,io,math,statistics,datetime as dt
from collections import defaultdict
from django.db import transaction
from django.utils import timezone
from .models import Company,Snapshot,ResearchItem as Item
from . import data
from .analysis import price_cagr

SYSTEM='market-data'
def records(kind):
    return Item.objects.filter(owner=SYSTEM,kind=kind)
def put(kind,name,value):
    Item.objects.update_or_create(owner=SYSTEM,kind=kind,name=name,defaults={'value':value})
def number(v):
    if v is None or str(v).strip() in ('-','','NA','N/A'):return None
    x=float(str(v).replace(',',''))
    if not math.isfinite(x):raise ValueError('Invalid number')
    return x
def read_csv(raw):
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    for r in reader:
        yield {k.strip().lower():str(v or '').strip() for k,v in r.items() if k}
def parse_day(s):
    s=str(s).strip().split('T')[0] if len(str(s))>10 and str(s)[4]=='-' else s
    for fmt in ('%d-%b-%Y','%Y-%m-%d','%d-%m-%Y','%d/%m/%Y'):
        try:return dt.datetime.strptime(s,fmt).date().isoformat()
        except ValueError:pass
    raise ValueError('Date expected in YYYY-MM-DD format')
def prices(raw,expected=None):
    valid=set(Company.objects.values_list('symbol',flat=True))
    groups=defaultdict(dict)
    for r in read_csv(raw):
        sym=r['symbol'].upper()
        if sym not in valid or r.get('series','EQ') not in ('EQ','BE','BZ','SM','ST','SZ'):continue
        day=parse_day(r.get('date1') or r.get('date'))
        if expected and day!=expected:raise ValueError('Unexpected trade date')
        close=number(r.get('close_price') or r.get('close'))
        vol=number(r.get('ttl_trd_qnty') or r.get('volume'))
        delivery=number(r.get('deliv_per') or r.get('delivery_pct'))
        if not close or close<0 or vol is None or vol<0 or delivery is not None and not 0<=delivery<=100:raise ValueError('Invalid trading record')
        groups[day][sym]=[close,vol,delivery]
    if not groups:raise ValueError('No recognised NSE equity rows')
    with transaction.atomic():
        for day,rows in groups.items():
            prior=records('bhav').filter(name=day).first()
            put('bhav',day,{**(prior.value if prior else {}),**rows})
    return sum(map(len,groups.values()))

def fetch_nse():
    import requests
    from .management.commands.sync_companies import UA
    known=set(records('bhav').values_list('name',flat=True))
    for i in range(7):
        day=timezone.localdate()-dt.timedelta(days=i)
        if day.weekday()>4:continue
        if str(day) in known:continue
        from . import nse_mcp
        rows=nse_mcp.daily_rows(day)
        if rows:
            symbols=set(Company.objects.values_list('symbol',flat=True))
            matches={r[1] for r in rows if r[1] in symbols and r[2] in ('EQ','SM','BE','BZ','ST','SZ')}
            if len(matches)>=max(1,len(symbols)*0.90):
                out=io.StringIO()
                out.write('date,symbol,series,close,volume,delivery_pct\n')
                csv.writer(out).writerows(rows)
                count=prices(out.getvalue().encode(),str(day))
                nse_mcp.eod.status(f'{count} delivery records · {day}')
                return count
            nse_mcp.eod.status('Partial data · using NSE CSV')
        r=requests.get('https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_'+day.strftime('%d%m%Y')+'.csv',headers=UA,timeout=12)
        if r.status_code==404:continue
        r.raise_for_status()
        return prices(r.content,str(day))

def technical(points):
    if not points:return {}
    points=sorted(points)
    day=points[-1][0];close=[p[1] for p in points];last=close[-1]
    out=dict(close_price=last,trade_date=day)
    def ret(n):
        return round(100*(last/close[-1-n]-1),3) if len(close)>n and close[-1-n] else None
    for n in [21,63,126,189,252]:out['return_'+str(n)+'d']=ret(n)
    for n in (50,200):
        if len(close)>=n:out['dma'+str(n)]=statistics.mean(close[-n:])
    if len(close)>14:
        diff=[b-a for a,b in zip(close[-15:],close[-14:])]
        gain=sum(max(x,0) for x in diff);loss=sum(max(-x,0) for x in diff)
        out['rsi14']=100*gain/(gain+loss) if gain+loss else 50
    if len(close)>=21:
        out['volatility_pct']=statistics.stdev([math.log(b/a) for a,b in zip(close[-21:],close[-20:])])*math.sqrt(252)*100
        if all(p[2]!=None for p in points[-21:]):out['traded_cr']=statistics.mean(p[1]*p[2] for p in points[-21:])/1e7
    if len(close)>200:
        out['golden_cross']=int(out['dma50']>out['dma200'] and statistics.mean(close[-51:-1])<=statistics.mean(close[-201:-1]))
    return out

def rebuild():
    market=defaultdict(list)
    for record in records('bhav').order_by('-name')[:260]:
        for sym,row in record.value.items():market[sym].append([record.name]+row)
    saved={r.name:r for r in records('daily')}
    result={}
    for c in Company.objects.only('symbol').iterator():
        pts=sorted(market[c.symbol])
        h=data.cache.get('hist:'+c.yahoo_symbol+':3y') or {}
        hist=[[d,v,vol,None] for d,v,vol in zip(h.get('dates',[]),h.get('close',[]),h.get('volume',[])) if v and v>0]
        prior=saved.get(c.symbol)
        if prior:hist=prior.value['points']+hist
        combined=sorted({p[0]:p for p in hist+pts}.values())[-260:]
        if not combined:continue
        out=technical(combined)
        for n in (1,5,21):
            subset=combined[-n:]
            if len(subset)==n and all(p[3]!=None for p in subset) and sum(p[2] for p in subset):
                out['delivery_'+str(n)+'d']=sum(p[2]*p[3] for p in subset)/sum(p[2] for p in subset)
        result[c.symbol]=out
        if not prior or combined!=prior.value['points']:put('daily',c.symbol,dict(points=combined))
    cohorts=defaultdict(list)
    for sym,row in result.items():
        if row.get('return_252d')!=None:cohorts[row['trade_date']].append((row['return_252d'],sym))
    for group in cohorts.values():
        if len(group)<2:continue
        ranks=sorted(v for v,_ in group)
        for v,sym in group:
            import bisect
            i=(bisect.bisect_left(ranks,v)+bisect.bisect_right(ranks,v)-1)/2
            result[sym]['rs_rank']=round(1+98*i/(len(group)-1))
            result[sym]['cohort']=len(group)
    put('summary','technical',result)
    return len(result)

def universe():
    row=records('summary').filter(name='technical').first()
    return row.value if row else {}

def valuations():
    days=defaultdict(dict)
    for s in Snapshot.objects.select_related('company'):
        days[timezone.localtime(s.updated_at).date().isoformat()][s.company.symbol]=dict(pe=s.pe,pb=s.pb,ev_ebitda=s.ev_ebitda,price_to_sales=s.market_cap/s.sales if s.sales and s.market_cap else None,market_cap=s.market_cap)
    for day,vals in days.items():
        old=records('valuation').filter(name=day).first()
        put('valuation',day,{**(old.value if old else {}),**vals})
def series(sym,key):
    vals=[(r.name,r.value[sym][key]) for r in records('valuation').order_by('name') if r.value.get(sym,{}).get(key)!=None]
    if not vals:return [],''
    lo=min(v for _,v in vals);hi=max(v for _,v in vals)
    return vals,' '.join(f'{i*800/max(1,len(vals)-1):.1f},{140-120*(v-lo)/(hi-lo or 1):.1f}' for i,(_,v) in enumerate(vals))

