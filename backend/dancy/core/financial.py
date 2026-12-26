from statistics import median
from datetime import datetime
from . import brief
from django.contrib import messages
from django.shortcuts import render,redirect,get_object_or_404
from django.http import HttpResponse
from . import desk,marine,market,reports,analysis
from .models import Company,ResearchItem
from .excel import workbook

SECTIONS={'quarters':'Quarterly results','half':'Half yearly results','profit_loss':'Profit & loss','balance_sheet':'Balance sheet','cash_flow':'Cash flows','ratios':'Ratios','year':'Yearly insights','quarter':'Quarterly insights','related':'Related parties','actions':'Corporate actions'}
COLUMNS=['Owned fleet','Order book','Utilization','Offshore','Day rate','CMP','P/E','Market cap','Div yield','Latest NP','NP YoY','Latest sales','Sales YoY','ROCE']
UNITS=['vessels','₹ cr','%','% revenue','USD/day','₹','×','₹ cr','%','₹ cr','%','₹ cr','%','%']
HEADER='basis,section,period,metric,value,source,pdf'
def fmt(v):
    if v is None:return '—'
    if isinstance(v,str):return v
    a=f'{abs(v):.2f}'.rstrip('0').rstrip('.')
    i,_,d=a.partition('.')
    t=i[-3:]
    i=i[:-3]
    while i:t=i[-2:]+','+t;i=i[:-2]
    return ('−' if v<0 else '')+t+('.'+d if d else '')
def load_csv(raw,store):
    count=0
    for r in market.read_csv(raw):
        basis,section,period,metric,value,source,pdf=[r[k] for k in HEADER.split(',')]
        if basis not in ('standalone','consolidated') or section not in SECTIONS or not metric or not source:raise ValueError('Check basis, section, metric and source')
        if period!='TTM':datetime.strptime(period,'%b %Y')
        if pdf:reports.cleanlink(pdf)
        value=value if section in ('related','actions') else market.number(value)
        store.setdefault(basis,{}).setdefault(section,{}).setdefault(period,{})[metric]=[value,source,pdf]
        count+=1
    if not count:raise ValueError('Empty file')
def half_year(q):
    if not q:return {}
    dates=q['periods']
    pairs=[]
    for j,label in enumerate(dates):
        if label[:3] not in ('Mar','Sep'):continue
        prior=('Dec '+str(int(label[-4:])-1)) if label.startswith('Mar') else 'Jun '+label[-4:]
        if prior in dates:pairs.append((dates.index(prior),j))
    if not pairs:return {}
    sums={}
    for row in q['rows']:
        if row['name'] not in marine.INCOME or row['name'] in ('OPM %','Tax %','EPS in Rs'):continue
        v=row['values']
        sums[row['name']]=[v[i]+v[j] if v[i]!=None and v[j]!=None else None for i,j in pairs]
    if 'Sales' in sums and 'Operating Profit' in sums:
        sums['OPM %']=[100*a/b if b and a!=None else None for a,b in zip(sums['Operating Profit'],sums['Sales'])]
    return dict(periods=[dates[j] for i,j in pairs],rows=[dict(name=k,values=sums[k]) for k in marine.INCOME if k in sums])

def peer(c,kpis):
    snap=getattr(c,'snapshot',None)
    m={**snap.as_dict(),**snap.quarterly} if snap else {}
    return [kpis.get((c.symbol,k.lower())) for k in COLUMNS[:5]]+[m.get(k) for k in 'current_price pe market_cap dividend_yield q_profit profit_yoy_pct q_sales sales_yoy_pct roce'.split()]
def detail(request,symbol):
    sym=symbol.upper()
    ref=sym=='ABSMARINE' and request.GET.get('live')!='1'
    c=None if ref else get_object_or_404(Company,symbol=sym)
    name='ABS Marine' if ref else c.name
    saved=desk.items(request).filter(kind='financial_pack',name=sym).first()
    pack=saved.value if saved else {}
    if request.method=='POST':
        try:
            if 'flag' in request.POST:
                ResearchItem.objects.update_or_create(owner=desk.owner(request),kind='financial_flag',name=sym,defaults={'value':{'note':request.POST['flag'][:2000]}})
                messages.success(request,'Review note saved locally')
            else:
                f=request.FILES['file']
                if f.size>3000000:raise ValueError('Maximum 3 MB')
                load_csv(f.read(),pack)
                ResearchItem.objects.update_or_create(owner=desk.owner(request),kind='financial_pack',name=sym,defaults={'value':pack})
                messages.success(request,'Imported financial records')
        except (KeyError,ValueError) as e:messages.error(request,'CSV error · '+str(e)[:120])
        return redirect(request.get_full_path())
    if 'sample' in request.GET:return HttpResponse(HEADER+'\r\n',content_type='text/csv',headers={'Content-Disposition':'attachment; filename="financials.csv"'})
    basis=request.GET.get('basis','consolidated' if ref else 'archive')
    if basis not in ('archive','consolidated','standalone'):basis='archive'
    archive=getattr(c,'statement',None)
    tables=marine.TABLES if ref and basis=='consolidated' else archive.tables if archive and basis=='archive' else {}
    origin = market.records('statement_origin').filter(name=sym).first() if c else None
    if origin and basis=='consolidated':
        tables = origin.value['tables']
    daily = market.records('daily').filter(name=sym).first() if c else None
    points = daily.value.get('points',[]) if daily else []
    derived=False
    if tables.get('quarters') and not tables.get('half'):
        half=half_year(tables['quarters'])
        if half.get('rows'):
            tables=dict(tables,half=half)
            derived=True
    custom=pack.get(basis,{})
    operating={}
    kpis={}
    history={}
    for date,r,_ in reports.rows('kpis'):
        operating.setdefault((r['symbol'],r['metric'],r['unit']),(r['value'],date))
        kpis.setdefault((r['symbol'],r['metric'].lower()),r['value'])
        if r['symbol']==sym and basis=='archive':
            period=datetime.fromisoformat(date).strftime('%b %Y')
            history.setdefault(period,{}).setdefault(r['metric']+' · '+r['unit'],[r['value'],r['source'],''])
    if ref:
        peers=list(zip(marine.SYMS,marine.NAMES,marine.PEERS))
        core=3
    else:
        group=Company.objects.select_related('snapshot').filter(industry=c.industry).exclude(pk=c.pk).order_by('-snapshot__market_cap')[:9] if c.industry else []
        peers=[(p.symbol,p.name,peer(p,kpis)) for p in [c,*group]]
        core=len(peers)
    extra=request.GET.get('add','').upper().replace(' ',',').split(',')[:15]
    for p in Company.objects.filter(symbol__in=extra).select_related('snapshot'):
        if p.symbol not in [x[0] for x in peers]:peers.append((p.symbol,p.name,peer(p,kpis)))
    if any(extra) and not set(extra).intersection(x[0] for x in peers):messages.warning(request,'No matching local peer')
    cols=list(zip(COLUMNS,UNITS))
    if ref:
        tiles=[('Share price','₹241','Supplied CMP'),('Owned fleet','12','Vessels'),('Order book','₹625 cr','Outstanding'),('Offshore','75%','Share of revenue')]
    else:
        members={s for s,_,_ in peers[:core]}
        metrics=list(dict.fromkeys((k,u) for s,k,u in operating if s in members))
        metrics.sort(key=lambda item:(sym,*item) not in operating)
        cols=metrics+cols[5:]
        peers=[(s,n,[operating.get((s,k,u),(None,None))[0] for k,u in metrics]+vs[5:]) for s,n,vs in peers]
        snap=getattr(c,'snapshot',None)
        m=snap.as_dict() if snap else {}
        tiles=[('Share price',fmt(m.get('current_price')),'₹ · saved snapshot')]
        snapshot=getattr(c,'snapshot',None)
        if snapshot:
            tiles[0]=('Saved price',fmt(snapshot.current_price),snapshot.updated_at.date().isoformat())
        if points and (not snapshot or points[-1][0]>=snapshot.updated_at.date().isoformat()):
            tiles[0]=('Closing price',fmt(points[-1][1]),'INR | '+points[-1][0])
        for k,u in metrics:
            v,day=operating.get((sym,k,u),(None,None))
            if v!=None:tiles.append((k,fmt(v),u+' · '+day))
        for field,label,unit in [('market_cap','Market cap','₹ crore'),('pe','P/E','Multiple'),('roce','ROCE','%')]:
            tiles.append((label,fmt(m.get(field)),unit))
        tiles=tiles[:4]
    med=[median(v) if (v:=[n for n in col if n is not None]) else None for col in zip(*(x[2] for x in peers[:core]))]
    sheets={'Peers':[['Company']+[k+' '+u for k,u in cols]]+[[n]+v for _,n,v in peers]+[['Core median']+med]}
    sections=[];growth=[];sales=None
    for key,title in SECTIONS.items():
        t=tables.get(key) or {}
        periods=t.get('periods',[])
        data={r['name']:dict(zip(periods,r['values'])) for r in t.get('rows',[])}
        if ref and key=='year' and basis=='consolidated':
            periods=marine.YEARS[-5:]
            data={label:{} for label in marine.INSIGHTS}
        pdfs={};sources=set()
        for period,records in (history if key=='year' and history else custom.get(key,{})).items():
            for metric,(value,source,pdf) in records.items():
                data.setdefault(metric,{})[period]=value
                sources.add(source)
                if pdf:pdfs[period]=pdf
        dates=sorted(set(periods).union(*(v.keys() for v in data.values())),key=lambda d:datetime.max if d=='TTM' else datetime.strptime(d,'%b %Y'))
        raw=[[label]+[vals.get(d) for d in dates] for label,vals in data.items()]
        if raw:sheets[title]=[['Metric']+dates]+raw
        if key=='profit_loss':
            sales=next((data.get('Sales',{}).get(d) for d in reversed(dates) if data.get('Sales',{}).get(d)!=None),None)
            if ref and basis=='consolidated' and key not in custom:
                growth=[(n,list(zip(['10 years','5 years','3 years','TTM' if i<2 else '1 year'],[fmt(v) for v in vs]))) for i,(n,vs) in enumerate(marine.GROWTH)]
            elif raw:
                for label in ('Sales','Net Profit'):
                    series=data.get(label,{})
                    years=[d for d in dates if d!='TTM']
                    pairs=[]
                    for n in [10,5,3,1]:
                        last=years[-1] if years else None
                        end=series.get(last)
                        start=series.get(last[:4]+str(int(last[4:])-n)) if last else None
                        pairs.append((str(n)+' yr',fmt(((end/start)**(1/n)-1)*100 if start and start>0 and end!=None and end>=0 else None)))
                    growth.append((label+' CAGR',pairs))
                if basis=='archive':
                    for g in analysis.growth_tables(tables,market.data.cache.get('hist:'+c.yahoo_symbol+':3y') if c else None)[2:]:
                        growth.append((g['title'],[(k,fmt(v)) for k,v in g['items']]))
        rows=[]
        for label,*vs in raw:
            changes=[]
            for a,b in zip([None]+vs,vs):
                changes.append(fmt(b-a) if isinstance(a,(int,float)) and isinstance(b,(int,float)) else '—')
            rows.append((label,[fmt(v) for v in vs],changes))
        sections.append(dict(key=key,title=title,dates=dates,rows=rows,pdfs=[pdfs.get(d) for d in dates],sources=sorted(sources)))
    review=brief.panel(sym,c)
    sheets['Score']=[['Score / 100','Passed','Available','Total','Snapshot'],[review['score'],review['points'],review['known'],review['total'],review['stamp']]]
    sheets['Fundamentals']=[['Test','Target','Value','Result']]+[[label,limit,v,'Unknown' if ok is None else 'Pass' if ok else 'Fail'] for label,limit,v,ok in review['tests']]
    for group,fields in [('files',['date','title','category','source','url']),('customers',['date','customer','share_pct','basis','source','url']),('plans',['date','title','target','source','url']),('news',['date','title','source','url'])]:
        sheets[group.title()]=[fields]+[[item.get(k) for k in fields] for item in review[group]]
    if 'export' in request.GET:return workbook(sheets)
    params=request.GET.copy()
    for k in ['basis','export','sample']:params.pop(k,None)
    docs=[(r['date'],r) for r in review['files']]
    return render(request,'core/financial.html',dict(origin=origin,brief=review,sym=sym,name=name,ref=ref,c=c,basis=basis,archive=archive,params=params.urlencode(),add=','.join(filter(None,extra)),cols=cols,tiles=tiles,derived=derived,peers=[(s,n,list(map(fmt,v))) for s,n,v in peers],core=core,median=list(map(fmt,med)),sections=sections,growth=growth,sales=sales,docs=docs,header=HEADER,flag=desk.items(request).filter(kind='financial_flag',name=sym).first()))
