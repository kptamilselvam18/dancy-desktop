"""Exchange announcements and dated, source-labelled datasets."""
from collections import defaultdict
from urllib.parse import urlsplit
import requests
from django.db import transaction
from .market import read_csv,number,parse_day,records,put
from .models import Company

HEADERS={
 'customers':'date,symbol,customer,share_pct,basis,source,url',
 'plans':'date,symbol,title,target,source,url',
 'ownership':'date,symbol,promoter,fii,dii,government,public,shareholders,source',
 'flows':'date,sector,net_cr,source',
 'segments':'date,symbol,segment,revenue_cr,profit_cr,source',
 'kpis':'date,symbol,metric,value,unit,source',
 'products':'date,product,value,unit,source',
 'documents':'date,symbol,category,title,url,source',
 'valuation':'date,symbol,pe,pb,ev_ebitda,price_to_sales,market_cap',
 'bhav':'date,symbol,close,volume,delivery_pct'}
NUMERIC=set('share_pct promoter fii dii government public shareholders net_cr revenue_cr profit_cr value pe pb ev_ebitda price_to_sales market_cap'.split())
def cleanlink(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or any(c.isspace() for c in url):raise ValueError('An HTTPS source link is required.')
    return url
def ingest(kind,raw):
    from .market import prices,rebuild
    if kind=='bhav':
        n=prices(raw)
        rebuild()
        return n
    if kind not in HEADERS:raise ValueError('Unknown import')
    names=HEADERS[kind].split(',')
    valid=set(Company.objects.values_list('symbol',flat=True))
    if kind in ('customers','plans','documents'):valid.add('ABSMARINE')
    daily=defaultdict(dict)
    for row in read_csv(raw):
        r={k:row[k] for k in names}
        day=parse_day(r.pop('date'))
        if 'symbol' in r:
            r['symbol']=r['symbol'].upper()
            if r['symbol'] not in valid:raise ValueError('Unknown NSE symbol '+r['symbol'])
        for k in r:
            if k in NUMERIC:
                r[k]=number(r[k])
                if kind=='ownership' and k!='shareholders' and r[k]!=None and not 0<=r[k]<=100:raise ValueError('Ownership must be a percentage.')
            elif not r[k]:raise ValueError('Missing '+k)
        if kind in ('customers','plans','documents'):cleanlink(r['url'])
        if kind=='customers' and r['share_pct'] is not None and not 0<=r['share_pct']<=100:raise ValueError('Share must be 0 to 100')
        key='|'.join(r[k] for k in ('symbol','customer','basis','title') if k in r) if kind in ('customers','plans') else '|'.join(r[k] for k in ('symbol','sector','segment','metric','product','unit','url') if k in r)
        if kind=='valuation':r.pop('symbol')
        daily[day][key]=r
    if not daily:raise ValueError('Empty CSV')
    with transaction.atomic():
        for day,rows in daily.items():
            old=records(kind).filter(name=day).first()
            put(kind,day,{**(old.value if old else {}),**rows})
    return sum(map(len,daily.values()))

def category(title):
    text=title.lower()
    for category,keywords in [
        ('Annual report',['annual report','annual disclosure']),
        ('Credit rating',['rating','crisil','icra','care ratings']),
        ('Earnings call',['transcript','conference call','concall','audio recording','earnings call']),
        ('Presentation',['investor presentation','analyst presentation']),
        ('Financial results',['financial result','quarterly result','audited results']),
        ('Ownership',['shareholding','insider trading','disclosure under regulation 29']),
        ('Corporate action',['dividend','bonus','split','buyback','rights issue']),
        ('Order',['order received','order win','award of order','contract awarded'])]:
        if any(k in text for k in keywords):return category
    return 'Announcement'

def exchange():
    from .management.commands.sync_companies import UA
    from datetime import datetime
    with requests.Session() as s:
        s.headers.update(UA)
        s.get('https://www.nseindia.com/',timeout=8)
        r=s.get('https://www.nseindia.com/api/corporate-announcements',params={'index':'equities'},timeout=16)
        r.raise_for_status()
        entries=r.json()
    if not isinstance(entries,list):raise ValueError('NSE response unavailable')
    symbols=set(Company.objects.values_list('symbol',flat=True))
    groups=defaultdict(dict)
    for x in entries:
        sym=x.get('symbol')
        link=x.get('attchmntFile') or ''
        if sym not in symbols or not link.startswith(('https://nsearchives.nseindia.com/','https://archives.nseindia.com/','https://nsearchives.nseindia.in/','https://archives.nseindia.in/')):continue
        try:day=parse_day(x['an_dt'].split()[0])
        except (ValueError,AttributeError,KeyError,IndexError):continue
        text=' · '.join(filter(None,[x.get('desc'),x.get('attchmntText')]))[:1000]
        groups[day][sym+'|'+link]=dict(symbol=sym,title=text,category=category(text),url=link,source='NSE')
    for day,items in groups.items():
        old=records('documents').filter(name=day).first()
        put('documents',day,{**(old.value if old else {}),**items})
    return sum(map(len,groups.values()))

def rows(kind,q=''):
    previous={}
    result=[]
    for day in records(kind).order_by('name'):
        for name,r in day.value.items():
            if q and q.casefold() not in ' '.join(str(v) for v in r.values()).casefold():continue
            old=previous.get(name,{})
            change=None
            if kind=='ownership':
                change=[round(r[k]-old[k],3) if r.get(k)!=None and old.get(k)!=None else None for k in ('promoter','fii','dii')]
            elif kind in ('segments','products','kpis'):
                k='revenue_cr' if kind=='segments' else 'value'
                if old.get(k) and old[k]>0 and r.get(k)!=None:change=round((r[k]/old[k]-1)*100,2)
            result.append((day.name,r,change))
            previous[name]=r
    return result[::-1]

def holdings():
    latest={}
    for date,r,chg in rows('ownership'):
        latest.setdefault(r['symbol'],dict(fii_pct=r['fii'],dii_pct=r['dii'],promoter_pct=r['promoter'],promoter_change=chg[0],fii_change=chg[1],dii_change=chg[2]))
    return latest
