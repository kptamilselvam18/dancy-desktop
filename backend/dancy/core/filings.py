"""Exchange filing history, indexed by symbol and merged across refreshes."""
import re,time
from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlsplit
import requests
from django.db import transaction
from django.utils import timezone
from . import reports,market
from .models import Company

HOSTS={'nsearchives.nseindia.com','nsearchives.nseindia.in','archives.nseindia.com','archives.nseindia.in'}
def archive_url(link):
    if not isinstance(link,str):return ''
    try:
        link=link.strip()
        u=urlsplit(link)
        if u.scheme=='https' and u.netloc in HOSTS:return link
    except ValueError:pass
    return ''

def normalize(x):
    sym=str(x.get('symbol') or '').strip().upper()
    link=archive_url(x.get('attchmntFile') or x.get('attachment'))
    title=' · '.join(str(t).strip() for t in [x.get('desc') or x.get('subject'),x.get('attchmntText')] if t)[:1000]
    if not sym or not link or not title:return
    for field in ('an_dt','dt','sort_date'):
        try:
            day=market.parse_day(str(x.get(field)).split()[0])
            return dict(symbol=sym,date=day,url=link,title=title,source='NSE',category=reports.category(title))
        except (ValueError,IndexError):pass

def store(sym,rows):
    with transaction.atomic():
        prior=market.records('filing_archive').filter(name=sym).first()
        docs={r['url']:r for r in (prior.value['files'] if prior else [])}
        for r in rows:
            if r.get('symbol')==sym and archive_url(r.get('url')):docs[r['url']]=r
        if docs:
            ordered=sorted(docs.values(),key=lambda x:x['date'],reverse=True)[:200]
            if not prior or ordered!=prior.value['files']:market.put('filing_archive',sym,dict(files=ordered))
def is_filing(r):
    return bool(archive_url(r.get('url'))) or r.get('category','').lower() in ('filing','annual report','exchange filing')
def backfill(days=90,force=False):
    from .management.commands.sync_companies import UA
    today=timezone.localdate()
    known=set(Company.objects.values_list('symbol',flat=True))
    checked=set(market.records('filing_window').values_list('name',flat=True))
    touched=set()
    with requests.Session() as s:
        s.headers.update(UA)
        s.get('https://www.nseindia.com/',timeout=10).raise_for_status()
        for start in range(0,days,3):
            import daily
            if not force and not daily.settings()['enabled']:break
            end=today-timedelta(days=start)
            first=end-timedelta(days=2)
            dates=[str(first+timedelta(days=i)) for i in range(3)]
            if start and all(d in checked for d in dates):continue
            r=s.get('https://www.nseindia.com/api/corporate-announcements',params={'index':'equities','from_date':first.strftime('%d-%m-%Y'),'to_date':end.strftime('%d-%m-%Y')},timeout=25)
            r.raise_for_status()
            entries=r.json()
            if not isinstance(entries,list):raise ValueError('Exchange response format')
            groups=defaultdict(list)
            for x in entries:
                row=normalize(x)
                if row and row['date'] in dates and row['symbol'] in known:groups[row['symbol']].append(row)
            for sym,records in groups.items():store(sym,records)
            touched.update(groups)
            if groups:
                for d in dates:
                    if d<str(today):market.put('filing_window',d,dict(received=True))
            market.put('jobs','Filing archive',dict(status=f'{len(touched)} issuers in this run · checked through {first}'))
            time.sleep(3)
    return len(touched)

def monitor():
    import daily
    from django.db import close_old_connections
    while True:
        wait=3600
        try:
            event=daily._research_events['filings']
            force=event.is_set()
            event.clear()
            if force or daily.settings()['enabled']:
                recent=market.records('jobs').filter(name='Integrated filings',updated__gt=timezone.now()-timedelta(hours=24)).first()
                if force or not recent or not recent.value.get('ok'):
                    try:
                        total=integrated(force)
                        market.put('jobs','Integrated filings',dict(status=f'{total} issuers returned',ok=bool(total)))
                    except Exception as exc:market.put('jobs','Integrated filings',dict(status=type(exc).__name__,ok=False))
                n=backfill(force=force)
                if n:wait=21600
                market.put('jobs','Filing archive',dict(status=f'{n} issuers returned this run'))
        except Exception as e:
            market.put('jobs','Filing archive',dict(status=type(e).__name__+' · retry in one hour'))
        finally:close_old_connections()
        event.wait(wait)

def archive_panel(sym):
    rec=market.records('filing_archive').filter(name=sym).first()
    return rec.value['files'] if rec else []

def extract_updates(sym,session):
    from . import disclosure
    docs=archive_panel(sym)
    old=market.records('filing_evidence').filter(name=sym).first()
    results=old.value if old else {}
    choices=[r for r in docs if r['url'].lower().endswith('.pdf') and (r['category'] in ('Presentation','Order','Earnings call') or re.search(r'capacity addition|acquisition|award of|expansion|capex|guidance|investor update|new order',r['title'],re.I))]
    for row in [r for r in choices[:12] if r['url'] not in results][:3]:
        url=row['url']
        try:parsed=disclosure.read_pdf(session,url,row['date'])
        except requests.RequestException:raise
        except Exception:continue
        result={}
        for key in ['customers','plans']:
            result[key]=parsed[key]
            for entry in result[key]:
                entry['source']=entry['source'].replace('Annual report',row['category'])
                entry['date']=row['date']
        results[url]=result
        market.put('filing_evidence',sym,results)
        time.sleep(2)
def integrated_record(x):
    sym=str(x.get('symbol') or '').strip().upper()
    for field in ('ixbrl','xbrl','attachment'):
        link=archive_url(x.get(field))
        if link:break
    if not sym or not link:return
    for date in ('revised_Date','broadcast_Date','qe_Date'):
        try:
            stamp=market.parse_day(str(x.get(date)).split()[0])
            break
        except (ValueError,IndexError):continue
    else:return
    label=' · '.join(str(x[k]) for k in ('type','qe_Date','consolidated','audited') if x.get(k))
    return dict(symbol=sym,date=stamp,title=label or 'Integrated filing',source='NSE',url=link,category='Integrated filing')

def integrated(force=False):
    import daily
    from .management.commands.sync_companies import UA
    listed=set(Company.objects.values_list('symbol',flat=True))
    today=timezone.localdate()
    seen=set()
    with requests.Session() as s:
        s.headers.update(UA)
        s.get('https://www.nseindia.in/',timeout=12).raise_for_status()
        for segment in ['equities','sme']:
            for kind in ['Financials','Governance']:
                previous=None
                for page in range(1,201):
                    if not force and not daily.settings()['enabled']:return len(seen)
                    params=dict(index=segment,type='Integrated Filing- '+kind,page=page,size=100,from_date=(today-timedelta(days=185)).strftime('%d-%m-%Y'),to_date=today.strftime('%d-%m-%Y'))
                    res=s.get('https://www.nseindia.in/api/integrated-filing-results',params=params,timeout=22)
                    res.raise_for_status()
                    body=res.json()
                    raw=body['data']
                    if not isinstance(raw,list):raise ValueError('Unexpected integrated filing format')
                    if not raw or previous==raw:break
                    previous=raw
                    groups=defaultdict(list)
                    for x in raw:
                        row=integrated_record(x)
                        if row and row['symbol'] in listed:groups[row['symbol']].append(row)
                    for sym,rows in groups.items():store(sym,rows)
                    seen.update(groups)
                    if page*int(body.get('size') or len(raw))>=int(body.get('totalCount') or 0):break
                    time.sleep(2)
    return len(seen)
