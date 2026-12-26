from django.shortcuts import render,redirect,get_object_or_404
from django.http import HttpResponse,HttpResponseForbidden
from django.core.paginator import Paginator
from django.contrib import messages
from . import market,reports,checklist,automation,desk
from .models import ResearchItem as Item,Company
from .excel import workbook

def lab(request):
    g=request.GET
    tab=g.get('tab','market')
    symbol=g.get('symbol','').strip().upper()
    kind=g.get('kind','documents')
    if kind not in reports.HEADERS:kind='documents'
    q=g.get('q','').strip()
    owner=desk.owner(request)
    funcs=desk.ratios(owner)
    mail=desk.items(request).filter(kind='mail',name='digest').first()
    pref=mail.value if mail else {}
    def save(k,n,v):
        Item.objects.update_or_create(owner=owner,kind=k,name=n,defaults={'value':v})
    if request.method=='POST':
        if request.META.get('REMOTE_ADDR') not in ('127.0.0.1','::1'):return HttpResponseForbidden()
        p=request.POST
        action=p.get('action')
        try:
            status='Saved'
            if action in ('upload','excel'):
                upload=request.FILES.get('file')
                if not upload or upload.size>8000000:raise ValueError('Select a file below 8 MB')
                raw=upload.read()
                if action=='upload':status=str(reports.ingest(kind,raw))+' records imported'
                else:
                    c=get_object_or_404(Company,symbol=p.get('symbol','').strip().upper())
                    vals=desk.values(getattr(c,'snapshot',None),funcs,extra=checklist.extras().get(c.symbol))
                    vals.update(symbol=c.symbol,name=c.name)
                    book=automation.fill(raw,vals)
                    return HttpResponse(book,content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="DancY-analysis.xlsx"'})
            elif action=='rules':
                rules=[x.strip() for x in p['rules'].splitlines() if x.strip()]
                if len(rules)!=35:raise ValueError('Enter exactly 35 expressions')
                for x in rules:desk.compile_query(x,funcs)
                save('criteria','rules',dict(rules=rules))
            elif action=='reset':desk.items(request).filter(kind='criteria').delete()
            elif action=='evidence':
                get_object_or_404(Company,symbol=symbol)
                v={str(i):p[str(i)]=='yes' for i in range(15) if p.get(str(i)) in ('yes','no')}
                save('evidence',symbol,dict(v,note=p.get('note','')[:4000]))
            elif action=='mail':
                if 'enable' in p and not automation.ready():raise ValueError('SMTP configuration missing')
                save('mail','digest',dict(pref,enabled='enable' in p))
            messages.success(request,status)
        except (ValueError,KeyError,IndexError,automation.zipfile.BadZipFile,automation.ET.ParseError,RuntimeError) as e:messages.error(request,str(e)[:200])
        return redirect(request.get_full_path())
    ctx=dict(tab=tab,symbol=symbol,kind=kind,kinds=reports.HEADERS,header=reports.HEADERS[kind],q=q,fields=sorted(funcs))
    rows=[]
    if tab=='data':
        if 'sample' in g:return HttpResponse(reports.HEADERS[kind]+'\r\n',content_type='text/csv',headers={'Content-Disposition':'attachment; filename="'+kind+'.csv"'})
        if kind not in ('valuation','bhav'):
            rows=reports.rows(kind,q)
            if kind=='flows':rows.sort(key=lambda x:(x[0],x[1]['net_cr'] or 0),reverse=True)
    elif tab=='score':
        if symbol:
            detail=checklist.scan(request,symbol)
            if detail:ctx.update(detail)
            else:messages.error(request,'Unknown symbol')
        else:
            rules,rows=checklist.scan(request)
            ctx.update(rules='\n'.join(rules))
            if q:rows=[r for r in rows if q.lower() in str(r).lower()]
            if 'export' in g:return workbook({'Checklist':[['Symbol','Company','Pass','Fail','Unknown','Assessed','Industry','Snapshot']]+rows,'Rules':[['Rule']]+[[x] for x in checklist.MANUAL+rules]})
    elif tab=='auto':
        if 'sample' in g:return workbook({'Analysis':[['Metric','Value']]+[[x,'DANCY:'+x] for x in ['symbol','name','pe','rs_rank','delivery_5d','fii_pct']]})
        from . import nse_mcp
        ctx.update(mcp_status=nse_mcp.status(),pref=pref,ready=automation.ready(),jobs=market.records('jobs'),folder=str(automation.DROP))
    else:
        metrics=reports.HEADERS['valuation'].split(',')[2:]
        key=g.get('metric','pe')
        if key not in metrics:key='pe'
        vals,points=market.series(symbol,key)
        rows=sorted(((s,r) for s,r in market.universe().items() if q.upper() in s),key=lambda x:-(x[1].get('rs_rank') or 0))
        ctx.update(metrics=metrics,metric=key,vals=vals,points=points,total=Company.objects.count())
    params=g.copy();params.pop('page',None)
    ctx.update(page=Paginator(rows,60).get_page(g.get('page')),params=params.urlencode())
    return render(request,'core/hub.html',ctx)
