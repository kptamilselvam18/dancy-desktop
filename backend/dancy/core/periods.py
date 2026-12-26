from datetime import datetime
import json
from urllib.parse import quote
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.core.paginator import Paginator
from django.shortcuts import render,redirect,get_object_or_404
from django.db.models import Q
from .models import Company,Statement,Snapshot,ResearchItem
from .excel import workbook

KEYS=['q_sales','q_profit','q_eps','q_opm','sales_yoy_pct','profit_yoy_pct','sales_qoq_pct','profit_qoq_pct']
def month(label):
    d=datetime.strptime(label,'%b %Y')
    return d.year*12+d.month

def metrics(table):
    if not table or not table['periods']: return {}
    periods=list(map(month,table['periods']))
    rows={r['name']:dict(zip(periods,r['values'])) for r in table['rows']}
    end=max(periods)
    def growth(name,n):
        v=rows.get(name,{})
        if v.get(end) is not None and (v.get(end-n) or 0)>0:
            return round((v[end]/v[end-n]-1)*100,3)
    vals=[rows.get(k,{}).get(end) for k in ('Sales','Net Profit','EPS in Rs','OPM %')]
    vals+=[growth(k,n) for n in (12,3) for k in ('Sales','Net Profit')]
    return dict(zip(KEYS,vals),period=table['periods'][periods.index(end)],end=end)

def merge(a,b):
    if not a or not a['periods']: return b
    if not b or not b['periods']: return a
    periods=sorted(set(a['periods']+b['periods']),key=month)
    rows={}
    for t in (a,b):
        for r in t['rows']:
            v=rows.setdefault(r['name'],[r['kind'],{}])[1]
            v.update({p:x for p,x in zip(t['periods'],r['values']) if x is not None})
    return dict(periods=periods,rows=[dict(name=k,kind=m,values=[v.get(p) for p in periods]) for k,(m,v) in rows.items()])

def archive(symbol,fin):
    c=Company.objects.filter(symbol=symbol).first()
    if not c:return fin
    existing=Statement.objects.filter(company=c).first()
    old=existing.tables if existing else {}
    if not any(t and t.get('periods') for t in fin.values()):return old
    tables={k:merge(old.get(k),fin.get(k)) for k in old.keys()|fin.keys()}
    tables=json.loads(json.dumps(tables,cls=DjangoJSONEncoder,allow_nan=False))
    if tables!=old:
        with transaction.atomic():
            Statement.objects.update_or_create(company=c,defaults={'tables':tables})
            Snapshot.objects.filter(company=c).update(quarterly=metrics(tables.get('quarters')))
    return tables

def results(request):
    q=request.GET.get('q','').strip()
    period=request.GET.get('period','')
    mode=request.GET.get('mode','')
    records=Statement.objects.select_related('company')
    if q:records=records.filter(Q(company__name__icontains=q)|Q(company__symbol__icontains=q)|Q(company__industry__icontains=q))
    rows=[]
    periods=set()
    for r in records:
        t=r.tables.get('quarters')
        if not t:continue
        periods.update(t['periods'])
        if period:
            if period not in t['periods']:continue
            t=dict(t,periods=t['periods'][:t['periods'].index(period)+1])
        m=metrics(t)
        if not m:continue
        if mode=='growth' and not all((m[k] or 0)>0 for k in KEYS[4:6]):continue
        if mode=='fall' and (m['profit_yoy_pct'] or 0)>=0:continue
        rows.append([r.company.symbol,m['period']]+[m[k] for k in KEYS])
    rows.sort(key=lambda x:(-month(x[1]),x[0]))
    headers=['Company','Quarter','Sales ₹ Cr','Profit ₹ Cr','EPS ₹','OPM %','Sales YoY %','Profit YoY %','Sales QoQ %','Profit QoQ %']
    if request.GET.get('export'): return workbook({'Quarterly results':[headers]+rows})
    return render(request,'core/results.html',dict(page=Paginator(rows,50).get_page(request.GET.get('page')),headers=headers,periods=sorted(periods,key=month,reverse=True),period=period,mode=mode,q=q))

def notebook(request):
    from .desk import owner
    key=owner(request)
    sym=request.GET.get('symbol','').upper()
    notes=ResearchItem.objects.filter(owner=key,kind='notebook')
    if request.method=='POST':
        c=get_object_or_404(Company,symbol=request.POST['symbol'].upper())
        body=request.POST.get('body','').strip()
        if body:
            notes.update_or_create(owner=key,kind='notebook',name=c.symbol,defaults={'value':{'body':body}})
        return redirect('/notebook/?symbol='+quote(c.symbol,safe=''))
    q=request.GET.get('q','').strip()
    current=notes.filter(name=sym).first()
    return render(request,'core/notebook.html',dict(symbol=sym,current=current,notes=notes.filter(Q(name__icontains=q)|Q(value__body__icontains=q)).order_by('-updated'),q=q))


def standalone():
    return {r.company_id:metrics(r.tables.get('quarters')) for r in
            Statement.objects.filter(company__snapshot__isnull=True)}
