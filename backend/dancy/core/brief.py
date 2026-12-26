from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from . import data,reports,research,market,filings
from .models import Company
import re

PPT='https://nsearchives.nseindia.com/corporate/ABSMARINE_18112026143900_IntimationtoNSEforPPTH1FY26-27.pdf'
AR='https://nsearchives.nseindia.com/annual_reports/SME_AR_30522_ABSMARINE_2025_2026_A_4942091_22082026195020.pdf#page=15'
RULES=[
 ('roe','ROE','≥ 15%',lambda v:v>=15),
 ('roce','ROCE','≥ 15%',lambda v:v>=15),
 ('opm','Operating margin','≥ 12%',lambda v:v>=12),
 ('npm','Net margin','≥ 8%',lambda v:v>=8),
 ('sales_growth_3y','Sales CAGR · 3Y','≥ 10%',lambda v:v>=10),
 ('profit_growth_3y','Profit CAGR · 3Y','≥ 10%',lambda v:v>=10),
 ('debt_to_equity','Debt / equity','0 to 1',lambda v:0<=v<=1),
 ('free_cash_flow','Free cash flow','> ₹0 cr',lambda v:v>0),
 ('sales_growth','Annual sales growth','≥ 10%',lambda v:v>=10),
 ('profit_growth','Annual profit growth','≥ 10%',lambda v:v>=10),
 ('current_ratio','Current ratio','≥ 1.5',lambda v:v>=1.5),
 ('eps','Earnings per share','> ₹0',lambda v:v>0),
 ('pe','Price / earnings','0 < P/E ≤ 30',lambda v:0<v<=30),
 ('pb','Price / book','0 < P/B ≤ 5',lambda v:0<v<=5),
 ('ev_ebitda','EV / EBITDA','0 < multiple ≤ 15',lambda v:0<v<=15)]
MINIMUM=10
def score(values):
    tests=[]
    for k,label,limit,fn in RULES:
        v=values.get(k)
        tests.append((label,limit,v,None if v is None else fn(v)))
    known=sum(t[3]!=None for t in tests)
    points=sum(t[3] is True for t in tests)
    return dict(total=len(RULES),minimum=MINIMUM,tests=tests,known=known,points=points,score=round(100*points/known,1) if known>=MINIMUM else None)

def panel(sym,c=None):
    snap=getattr(c,'snapshot',None)
    vals=snap.as_dict() if snap else {}
    stamp=snap.updated_at.strftime('%d %b %Y') if snap else 'No saved snapshot'
    customers=[];plans=[];news=[]
    if sym=='ABSMARINE':
        if not c:
            vals=dict(roe=29,roce=21,opm=47,npm=81/319*100,sales_growth_3y=42,profit_growth_3y=108,debt_to_equity=377/(25+287),free_cash_flow=-187,sales_growth=100*(319/180-1),profit_growth=200,eps=32.59)
            stamp='FY26 · supplied consolidated figures'
        for label,pct,kind in [('Government',20,'Standalone category'),('Public sector companies',30,'Standalone category'),('Private and international',50,'Standalone category'),('Top ten combined',90,'Approximate concentration'),('ONGC',None,'Named client'),('Cairn',None,'Named client'),('IndianOil LNG',None,'Named client')]:
            customers.append(dict(customer=label,share_pct=pct,basis=kind,date='2026-03-31',url=AR if pct==90 else PPT+'#page=30',source='FY26 report' if pct==90 else 'H1 FY27 presentation'))
        for title,target in [('Add 7–8 vessels, subject to deployment opportunities','2–3 years from June 2026'),('Target approximately 10% revenue growth over FY26','FY27')]:
            plans.append(dict(title=title,target=target,date='2026-11-18',source='Management guidance',url=PPT))
        news.append(dict(title='ABS Marine reported ₹164.75 crore in H1 FY27 operating revenue, up 21.1% year on year',date='2026-11-18',url=PPT,source='Investor presentation'))
    review=market.records('annual_review').filter(name=sym).first()
    if review:
        customers.extend(review.value.get('customers',[]))
        plans.extend(review.value.get('plans',[]))
    files=filings.archive_panel(sym)
    if review and review.value.get('url'):
        files.append(dict(date='FY '+str(review.value.get('year','')),title='Annual report',source='NSE',url=review.value['url'],category='Annual report'))
    evidence=market.records('filing_evidence').filter(name=sym).first()
    for group in (evidence.value if evidence else {}).values():
        customers.extend(group.get('customers',[]))
        plans.extend(group.get('plans',[]))
    last=market.records('company_news').filter(name=sym).first()
    if last:news.extend(last.value.get('news',[]))
    for kind,items in [('customers',customers),('plans',plans),('documents',news)]:
        for date,r,_ in reports.rows(kind,sym):
            if r['symbol']==sym:items.append(dict(r,date=date))
        items.sort(key=lambda x:(x['date'][3:]+'-03-31' if x['date'].startswith('FY ') else x['date']),reverse=True)
    files.extend(n for n in news if filings.is_filing(n))
    files=list({n['url']:n for n in files}.values())
    files.sort(key=lambda x:x['date'].replace('FY ','')+'-03-31' if x['date'].startswith('FY ') else x['date'],reverse=True)
    news=list({n['url']:n for n in news if not filings.is_filing(n)}.values())
    summary=[(label,vals.get(key)) for key,label in [('current_price','Price ₹'),('market_cap','Market cap ₹ cr'),('sales','Sales ₹ cr'),('net_profit','Profit ₹ cr'),('pe','P/E'),('roe','ROE %')]]
    return dict(files=files,summary=summary,report=review.value if review else None,sym=sym,stamp=stamp,customers=customers,plans=plans,news=news[:50],**score(vals))
def feed(request,symbol):
    sym=symbol.upper()
    ticker='ABSMARINE.NS' if sym=='ABSMARINE' else get_object_or_404(Company,symbol=sym).yahoo_symbol
    from . import disclosure
    disclosure.prioritize(sym)
    return JsonResponse(fetch_stories(sym,ticker))

def fetch_stories(sym,ticker,background=False):
    news=[];signals=[];seen=set()
    def append(title,url,day,source,official=False):
        try:reports.cleanlink(url)
        except (ValueError,TypeError,AttributeError):return
        if not title or url in seen:return
        seen.add(url)
        row=dict(title=title[:350],url=url,date=day,source=source)
        news.append(row)
        if official and re.search(r'\b(expansion|capex|capacity addition|proposed acquisition|guidance|commissioning|greenfield|future plans)\b',title,re.I):signals.append(row)
    for n in ([] if background and data.limited() else data.get_news(ticker)):
        append(n['title'],n['url'],n['date'],n['source'] or 'Yahoo Finance')
    rows=data.cached('company-filings:'+sym,1800,lambda:research.filings(sym))
    checked=rows is not None or bool(news)
    rows=rows or []
    for d,title,body,url in rows:
        try:day=market.parse_day(str(d).split()[0])
        except (ValueError,IndexError):continue
        append(' · '.join(filter(None,[title,body])),url,day,'NSE',True)
    archive=[dict(n,symbol=sym,category=reports.category(n['title'])) for n in news if filings.is_filing(n)]
    if archive:filings.store(sym,archive)
    news=[n for n in news if not filings.is_filing(n)]
    if not news:
        for story in headlines(sym):append(*story)
        checked=checked or bool(news)
    if news:
        old=market.records('company_news').filter(name=sym).first()
        merged={n['url']:n for n in ((old.value['news'] if old else [])+news)}
        market.put('company_news',sym,dict(news=sorted(merged.values(),key=lambda n:n['date'],reverse=True)[:50]))
    if background and not checked:raise ConnectionError('Feeds unavailable')
    return dict(files=archive,news=sorted(news,key=lambda n:n['date'],reverse=True)[:30],signals=signals[:15])
def headlines(sym):
    """Supplement sparse feeds with exact company-name matches in Indian business news."""
    from email.utils import parsedate_to_datetime
    from xml.etree import ElementTree
    import requests
    name=Company.objects.filter(symbol=sym).values_list('name',flat=True).first()
    if not name:return []
    name=re.sub(r'\s+(?:limited|ltd\.?)$','',name.strip(),flags=re.I)
    if len(name)<4:return []
    def fetch():
        r=requests.get('https://news.google.com/rss/search',params=dict(q='"'+name+'" (shares OR results OR capex OR order OR revenue OR expansion) when:60d',hl='en-IN',gl='IN',ceid='IN:en'),timeout=7)
        r.raise_for_status()
        if len(r.content)>2000000 or b'<!ENTITY' in r.content:return []
        items=[]
        for item in ElementTree.fromstring(r.content).findall('./channel/item'):
            title=item.findtext('title') or ''
            link=item.findtext('link') or ''
            if not link.startswith('https://news.google.com/') or not re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',title,re.I):continue
            try:day=parsedate_to_datetime(item.findtext('pubDate')).date().isoformat()
            except (ValueError,TypeError,AttributeError):continue
            items.append((title,link,day,item.findtext('source') or 'Google News'))
            if len(items)>=12:break
        return items
    return data.cached('company-rss:'+sym,21600,fetch) or []
