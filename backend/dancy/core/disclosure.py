"""Desktop-only annual report collection. Persist progress independently per NSE symbol."""
import io,re,time,threading,logging
from datetime import timedelta
from urllib.parse import urlsplit
import requests
from django.db import close_old_connections
from django.utils import timezone
from django.shortcuts import render
from django.core.paginator import Paginator
from . import market,reports,filings
from .models import Company

URL='https://www.nseindia.com/api/annual-reports'
_lock=threading.Lock()
_priority=set()
def prioritize(sym):
    if len(_priority)<25:_priority.add(sym)

def extract(pages,year,url):
    customers=[];plans=[];seen=set()
    for i,text in enumerate(pages,1):
        text=' '.join(text.split())
        for s in re.split(r'(?<=[.!?])\s+',text):
            if len(s)>550 or s in seen:continue
            seen.add(s)
            source=dict(date='FY '+str(year),source='Annual report · p. '+str(i),url=url+'#page='+str(i))
            match=re.search(r'\b((?:our |the )?(?:top (?:\d+|twenty|ten|five|three|two|four|twenty-five)|largest|one|a single) (?:customers?|clients?))\s+(?:accounts? for|accounted for|contributed|contributes?|represents?|represented|constituted|constitutes?|generated)\s+(?:approximately |about |nearly )?(\d{1,3}(?:\.\d+)?)\s*%\s+(?:of |to )(?:our |the )?(?:total |consolidated |operating |standalone )?(?:revenues?|sales|turnover)\b',s,re.I)
            if match and float(match[2])<=100 and len(customers)<30:
                customers.append(dict(source,customer=match[1],share_pct=float(match[2]),basis='Report excerpt · '+s))
            if not match and len(customers)<30:
                reverse=re.search(r'\b(\d{1,3}(?:\.\d+)?)\s*% of (?:our |the )?(?:total |consolidated |standalone )?(?:revenue|revenues|sales|turnover) (?:came from|was derived from|was generated from|is attributable to|is derived from) (?:our |the )?((?:top (?:\d+|five|ten|three)|largest|single) (?:customers?|clients?))\b',s,re.I)
                if reverse and float(reverse[1])<=100:
                    customers.append(dict(source,customer=reverse[2],share_pct=float(reverse[1]),basis='Report excerpt · '+s))
            if len(customers)<30:
                named=re.search(r'\b(?:our (?:key|major|principal|largest) (?:customers|clients) (?:include|are)|(?:a |an )?(?:purchase order|contract) (?:was )?(?:received from|awarded by))\s+([A-Z][A-Za-z0-9& .-]{2,85}?(?:Limited|Ltd|Corporation|Inc|PLC|LLP))\b',s,re.I)
                if named:
                    customers.append(dict(source,customer=named[1],share_pct=None,basis='Named in report · '+s))
            if len(plans)<25 and re.search(r'\b(?:we|the company|the group) (?:plans? to|intends? to|aims? to|proposes? to|will invest|will expand|targets? to|expects? to|is planning to|are planning to|will launch|will commission|will add|will open|will build|is targeting|has earmarked|has budgeted)\b',s,re.I) and re.search(r'\b(?:capacity|invest\w*|launch\w*|expan\w*|plant|capex|commission\w*|growth|revenue|production|stores|manufacturing|open|build|deploy)\b',s,re.I):
                plans.append(dict(source,title=s,target='Report excerpt · verify timing in source'))
    return dict(parser=2,customers=customers,plans=plans,year=year,url=url)

def collect(session,sym):
    from pypdf import PdfReader
    response=session.get(URL,params={'index':'equities','symbol':sym},timeout=16)
    response.raise_for_status()
    records=response.json()['data']
    if not isinstance(records,list):raise ValueError('Invalid report index')
    valid=[r for r in records if r.get('fileName') and str(r.get('symbol') or sym).upper()==sym]
    if not valid:return dict(status='No report listed')
    row=max(valid,key=lambda r:int(r['toYr']))
    link=row['fileName']
    u=urlsplit(link)
    if u.scheme!='https' or u.netloc not in ('nsearchives.nseindia.com','nsearchives.nseindia.in','archives.nseindia.com') or not u.path.lower().endswith('.pdf'):raise ValueError('Unexpected file URL')
    prior=market.records('annual_review').filter(name=sym).first()
    if prior and prior.value.get('parser')==2 and prior.value.get('url')==link:return prior.value
    return read_pdf(session,link,row['toYr'])

def read_pdf(session,link,year):
    from pypdf import PdfReader
    if not filings.archive_url(link):raise ValueError('Invalid filing URL')
    buf=io.BytesIO()
    with session.get(link,stream=True,timeout=25,allow_redirects=False) as f:
        f.raise_for_status()
        for chunk in f.iter_content(65536):
            if buf.tell()+len(chunk)>32000000:raise ValueError('Report over 32 MB')
            buf.write(chunk)
    if not buf.getvalue().startswith(b'%PDF'):raise ValueError('Invalid report')
    reader=PdfReader(buf)
    def pages():
        for page in reader.pages[:400]:
            try:yield (page.extract_text() or '')[:60000]
            except Exception:yield ''
    result=extract(pages(),year,link)
    result['status']='Matches' if result['customers'] or result['plans'] else 'No automatic matches'
    return result

def sweep(force=False):
    from .management.commands.sync_companies import UA
    now=timezone.now()
    checked={r.name:r for r in market.records('annual_check')}
    pending=[s for s in Company.objects.order_by('-in_nifty500','symbol').values_list('symbol',flat=True) if force or s not in checked or checked[s].value.get('version')!=3 or checked[s].updated<now-timedelta(days=1 if checked[s].value.get('failed') else 7)]
    if not pending:return
    pending.sort(key=lambda s: (s in checked,checked[s].updated.timestamp() if s in checked else 0))
    total=len(pending)
    failures=0
    with requests.Session() as session:
        session.headers.update(UA)
        session.get('https://www.nseindia.com/',timeout=10).raise_for_status()
        while pending:
            import daily
            if not force and not daily.status().get('enabled'):break
            sym=next((s for s in list(_priority) if s in pending),pending[0])
            _priority.discard(sym);pending.remove(sym)
            try:
                val=collect(session,sym)
                if val.get('url'):market.put('annual_review',sym,val)
                failures=0
                status=dict(status=val['status'])
            except requests.RequestException as exc:
                if exc.response is None or exc.response.status_code!=404:
                    failures+=1
                    if failures>=3 or (exc.response is not None and exc.response.status_code in (403,429)):raise
                status=dict(status='Report unavailable',failed=True)
            except Exception as exc:
                status=dict(status='Could not read · '+type(exc).__name__,failed=True)
            try:filings.extract_updates(sym,session)
            except Exception as exc:
                status.update(failed=True,status=status['status']+' · attachment retry '+type(exc).__name__)
            status['version']=3
            market.put('annual_check',sym,status)
            if (total-len(pending))%10==1:market.put('jobs','Annual reports',dict(status=f'{total-len(pending)}/{total} checked'))
            time.sleep(5)
def monitor():
    import daily
    while True:
        try:
            event=daily._research_events['annual']
            force=event.is_set()
            event.clear()
            if force or daily.status().get('enabled'):
                sweep(force)
                market.put('jobs','Annual reports',dict(status='Queue checked'))
        except Exception as e:
            logging.getLogger('dancy').warning('Annual reports paused: %s',type(e).__name__)
            try:market.put('jobs','Annual reports',dict(status='Paused · '+type(e).__name__+' · retry in one hour'))
            except Exception:pass
        finally:close_old_connections()
        event.wait(3600)

def news_sweep(force=False):
    import daily
    from .brief import fetch_stories
    cutoff=timezone.now()-timedelta(hours=24)
    recent={r.name for r in market.records('news_check').filter(updated__gt=cutoff) if r.value.get('version')==3}
    errors=0
    if force:recent.clear()
    companies=list(Company.objects.exclude(symbol__in=recent).order_by('-in_nifty500','symbol'))
    previous={r.name:r.updated.timestamp() for r in market.records('news_check')}
    companies.sort(key=lambda c:previous.get(c.symbol,0))
    for index,c in enumerate(companies,1):
        if not force and not daily.settings()['enabled']:return
        try:
            result=fetch_stories(c.symbol,c.yahoo_symbol,background=True)
            market.put('news_check',c.symbol,dict(items=len(result['news']),version=3))
            errors=0
            if index%10==1:market.put('jobs','Company news',dict(status=f'{index}/{len(companies)} checked'))
        except Exception:
            errors+=1
            if errors>=3:raise
        time.sleep(5)

def news_monitor():
    import daily
    while True:
        try:
            event=daily._research_events['news']
            force=event.is_set()
            event.clear()
            if force or daily.settings()['enabled']:
                news_sweep(force)
                market.put('jobs','Company news',dict(status='Queue checked'))
        except Exception as exc:
            try:market.put('jobs','Company news',dict(status='Paused · '+type(exc).__name__+' · hourly retry'))
            except Exception:logging.exception('News status unavailable')
        finally:close_old_connections()
        event.wait(3600)

def overview(request):
    from .brief import score
    categories=['customers','plans','documents','filings']
    sets={k:{r['symbol'] for d,r,v in reports.rows(k)} for k in categories[:2]}
    sets['documents']=set()
    sets['filings']=set(market.records('filing_archive').values_list('name',flat=True))
    for day,r,_ in reports.rows('documents'):
        sets['filings' if filings.is_filing(r) else 'documents'].add(r['symbol'])
    for rec in market.records('filing_evidence'):
        for k in categories[:2]:
            if any(group.get(k) for group in rec.value.values()):sets[k].add(rec.name)
    for rec in market.records('annual_review'):
        if rec.value.get('url'):sets['filings'].add(rec.name)
        for k in categories[:2]:
            if rec.value.get(k):sets[k].add(rec.name)
    for rec in market.records('company_news'):
        for story in rec.value.get('news',[]):
            sets['filings' if filings.is_filing(story) else 'documents'].add(rec.name)
    checks={r.name:r.value['status'] for r in market.records('annual_check')}
    q=request.GET.get('q','').strip().lower()
    kind=request.GET.get('kind','')
    rows=[];counts=[0]*5;total=0;snapshots=0;complete=0;export=[];full=0;partial=0
    for c in Company.objects.select_related('snapshot').iterator():
        total+=1
        snap=getattr(c,'snapshot',None)
        rating=score(snap.as_dict() if snap else {})
        n=rating['score']
        flags=[n is not None]+[c.symbol in sets[k] for k in categories]
        counts=[a+b for a,b in zip(counts,flags)]
        snapshots+=int(snap is not None)
        complete+=int(all(flags))
        is_full=rating['known']==rating['total']
        is_partial=n is not None and not is_full
        full+=int(is_full)
        partial+=int(is_partial)
        if kind=='full' and not is_full:continue
        if kind=='partial' and not is_partial:continue
        if kind=='snapshot' and not snap:continue
        if kind=='complete' and not all(flags):continue
        if kind=='missing' and all(flags):continue
        if kind in ['score']+categories and not flags[(['score']+categories).index(kind)]:continue
        if q in (c.symbol+' '+c.name).lower():
            stamp=timezone.localtime(snap.updated_at).date().isoformat() if snap else ''
            rows.append((c.symbol,c.name,n,*flags[1:],checks.get(c.symbol,'Pending'),stamp,rating['known']))
            if 'export' in request.GET:
                from .metric_defs import METRICS
                export.append([c.symbol,c.name,stamp,n,rating["known"],*['Yes' if f else '' for f in flags[1:]],checks.get(c.symbol,'Pending')]+[getattr(snap,k,None) for k in METRICS])
    if 'export' in request.GET:
        from .metric_defs import METRICS
        from .excel import workbook
        included={r[0] for r in export}
        tabs={}
        for category,keys in [('customers',['date','customer','share_pct','basis','source','url']),('plans',['date','title','target','source','url']),('news',['date','title','source','url']),('files',['date','title','category','source','url'])]:
            tabs[category.title()]=[['Symbol']+keys]
        unique=set()
        def add(name,sym,row):
            if sym not in included:return
            table=tabs[name]
            key=(sym,name,row.get('url'),row.get('customer') or row.get('title') if name in ('Customers','Plans') else '',row.get('date'))
            if key in unique:return
            unique.add(key)
            table.append([sym]+[row.get(k) for k in table[0][1:]])
        for category in categories[:3]:
            for day,item,_ in reports.rows(category):
                name=category.title() if category!='documents' else ('Files' if filings.is_filing(item) else 'News')
                add(name,item['symbol'],dict(item,date=day))
        for kind in ('annual_review','filing_evidence','company_news','filing_archive'):
            for rec in market.records(kind).iterator():
                if rec.name not in included:continue
                if kind=='annual_review' and rec.value.get('url'):
                    add('Files',rec.name,dict(date='FY '+str(rec.value.get('year','')),title='Annual report',category='Annual report',source='NSE',url=rec.value['url']))
                for group in (rec.value.values() if kind=='filing_evidence' else [rec.value]):
                    for name in tabs:
                        for entry in group.get(name.lower(),[]):
                            add('Files' if name=='News' and filings.is_filing(entry) else name,rec.name,entry)
        return workbook({'Stocks':[['Symbol','Company','Snapshot date','Score','Available / 15','Customers','Plans','News','Filings','Report check']+list(METRICS)]+export,**tabs})
    rows.sort(key=lambda row:-(row[2] if row[2]!=None else -1))
    job=market.records('jobs').filter(name='Annual reports').first()
    return render(request,'core/universe.html',dict(integrated_job=market.records('jobs').filter(name='Integrated filings').first(),filing_job=market.records("jobs").filter(name="Filing archive").first(),full=full,partial=partial,total=total,snapshots=snapshots,complete=complete,newsjob=market.records('jobs').filter(name='Company news').first(),checked=len(checks),newschecked=market.records('news_check').count(),counts=counts,page=Paginator(rows,75).get_page(request.GET.get('page')),q=q,kind=kind,job=job))
