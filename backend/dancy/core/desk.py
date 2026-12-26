import csv,io,math,re,threading,logging
from statistics import median
from django.contrib import messages
from django.db import close_old_connections
from django.db.models import Q
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from .models import Company,Snapshot,ResearchItem as Item
from .query import _NAMES,QueryError,compile_query,compile_ratio
from .metric_defs import METRICS
from .excel import workbook
from . import data,analysis

def owner(request):
    if request.user.is_authenticated:
        return 'user-'+str(request.user.pk)
    if request.META.get('REMOTE_ADDR') in ('127.0.0.1','::1'):
        return 'desktop'
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key

def items(request):
    return Item.objects.filter(owner=owner(request)).order_by('name')

DERIVED={
    'estimated_shares_cr':'market_cap / current_price',
    'estimated_dividend_per_share':'dividend_yield * current_price / 100',
    'estimated_payout_pct':'dividend_yield * current_price / eps',
    'estimated_book_equity_cr':'book_value * market_cap / current_price',
    'estimated_sales_per_share':'sales * current_price / market_cap',
    'estimated_debt_per_share':'debt * current_price / market_cap',
    'estimated_fcf_per_share':'free_cash_flow * current_price / market_cap',
    'price_to_fcf':'market_cap / free_cash_flow',
    'price_minus_book_rs':'current_price - book_value',
    'profit_to_debt_pct':'100 * net_profit / debt',
    'estimated_op_profit_cr':'opm * sales / 100',
    'estimated_equity_turnover':'sales * current_price / (book_value * market_cap)',
    'distance_from_high_rs':'high_52w - current_price',
    'distance_from_low_rs':'current_price - low_52w',
    'price_to_sales':'market_cap / sales',
    'earnings_yield_pct':'net_profit * 100 / market_cap',
    'fcf_yield_pct':'free_cash_flow * 100 / market_cap',
    'fcf_to_debt_pct':'free_cash_flow * 100 / debt',
    'debt_to_sales_pct':'debt * 100 / sales',
    'debt_to_market_cap_pct':'debt * 100 / market_cap',
    'below_high_pct':'100 * (high_52w - current_price) / high_52w',
    'above_low_pct':'100 * (current_price - low_52w) / low_52w',
    'range_position_pct':'100 * (current_price - low_52w) / (high_52w - low_52w)',
    'range_width_pct':'100 * (high_52w - low_52w) / low_52w',
    'book_yield_pct':'100 * book_value / current_price',
    'profit_sales_growth_gap_pp':'profit_growth - sales_growth',
    'roce_roe_gap_pp':'roce - roe',
    'margin_gap_pp':'opm - npm',
    'sales_growth_vs_3y_pp':'sales_growth - sales_growth_3y',
    'profit_growth_vs_3y_pp':'profit_growth - profit_growth_3y',
}
BUILTINS={k:compile_ratio(v) for k,v in DERIVED.items()}
def ratios(key):
    from .periods import KEYS
    from .checklist import FIELDS
    return {**{k:(lambda row,k=k:row.get(k)) for k in KEYS+FIELDS},**BUILTINS,**{r.name:compile_ratio(r.value['expr']) for r in Item.objects.filter(owner=key,kind='ratio')}}

def values(snap,functions,standalone=None,extra=None):
    row=snap.as_dict() if snap else dict.fromkeys(METRICS)
    if snap: row.update(snap.quarterly)
    elif standalone: row.update(standalone)
    if extra:row.update(extra)
    for key,fn in functions.items():
        try:
            v=fn(row)
            row[key]=v if v is not None and math.isfinite(v) else None
        except ArithmeticError:
            row[key]=None
    return row

def options(request):
    funcs=ratios(owner(request))
    labels={**METRICS,**{k:(k,'') for k in funcs}}
    labels['promoter_holding']=('Insider estimate','%')
    saved=items(request).filter(kind='columns').first()
    selected=[k for k in (saved.value['keys'] if saved else []) if k in labels]
    return funcs,labels,selected

def evaluate(rule):
    from .research import filings,named_holders
    info=rule.value
    text,sym=info['expr'],info['symbol']
    stamp=timezone.localtime().strftime('%d %b %Y %H:%M IST')
    old=set(info.get('prev',[]))
    unknown=set()
    try:
        if rule.kind=='phrase':
            current={str(d)+' · '+str(title)+' '+str(body or '')[:180] for d,title,body,url in filings(sym)
                     if text.casefold() in str(title).casefold()+' '+str(body).casefold()}
        elif rule.kind=='holder':
            rows=named_holders(sym+'.NS')
            if not rows: raise ValueError('No holdings')
            current={f'{name} · {dt} · {shares} shares' for name,dt,shares in rows if text.casefold() in name.casefold()}
        else:
            funcs=ratios(rule.owner)
            pred,_=compile_query(text,funcs)
            current=set()
            qs=Company.objects.select_related('snapshot')
            if sym: qs=qs.filter(symbol=sym)
            if info.get('industry'): qs=qs.filter(industry=info['industry'])
            from .periods import standalone
            from .checklist import extras
            tech=extras()
            extra=standalone()
            for c in qs.iterator():
                answer=pred(values(getattr(c,'snapshot',None),funcs,extra.get(c.pk),tech.get(c.symbol)))
                if answer is None: unknown.add(c.symbol)
                elif answer: current.add(c.symbol)
        new=current-old
        info.update(prev=sorted(current|(old&unknown)),count=len(current),missing=len(unknown),checked=stamp,error='')
        if new:
            info['history']=([dict(stamp=stamp,results=sorted(new))]+info.get('history',[]))[:15]
            info['unread']=True
    except QueryError:
        info['error']='Review query or missing custom ratio.'
    except Exception:
        logging.getLogger('dancy').exception('Alert check failed')
        info['error']='Feed unavailable. Last successful results retained.'
    Item.objects.filter(pk=rule.pk).update(value=info,updated=timezone.now())

_lock=threading.Lock()
def check_alerts(key=None,deliver=False):
    if not _lock.acquire(False): return False
    def work():
        try:
            rules=Item.objects.filter(kind__in=['alert','holder','phrase'])
            if key: rules=rules.filter(owner=key)
            for rule in rules: evaluate(rule)
            if deliver:
                from .automation import digest
                digest()
        finally:
            close_old_connections()
            _lock.release()
    threading.Thread(target=work,daemon=True).start()
    return True

def save(request):
    post=request.POST
    key=owner(request)
    kind=post.get('kind','')
    name=post.get('name','').strip()[:100]
    expr=post.get('expr','').strip()
    symbol=post.get('symbol','').strip().upper()
    if kind=='screen':
        if not name or not expr: raise ValueError('Name and query required.')
        compile_query(expr,ratios(key))
        from urllib.parse import urlencode
        selected=items(request).filter(kind='list',pk=int(post['list'])).first() if post.get('list','').isdigit() else None
        params=dict(q=expr,industry=post.get('industry',''),list=selected.pk if selected else '',sort=post.get('sort','market_cap'),order=post.get('order','desc'))
        Item.objects.update_or_create(owner=key,kind='screen',name=name,defaults={'value':dict(expr=expr,url='/screen/raw/?'+urlencode(params))})
        return
    if kind=='delete':
        items(request).filter(pk=int(post['id'])).delete()
        return
    if kind=='check':
        check_alerts(key)
        return
    if kind=='read':
        for r in items(request).filter(value__unread=True):
            r.value['unread']=False
            r.save(update_fields=['value'])
        return
    if kind=='columns':
        labels=options(request)[1]
        name='Screen columns'
        val={'keys':[k for k in post.getlist('cols') if k in labels]}
    elif kind=='ratio':
        from .periods import KEYS
        from .checklist import FIELDS
        name=name.lower()
        if not re.fullmatch('[a-z][a-z0-9_]{1,35}',name) or name in FIELDS or name in KEYS or name in DERIVED or name in _NAMES or name in ('and','or','not','status','symbol','name','updated_at'):
            raise ValueError('Use a unique short key, such as cash_yield.')
        compile_ratio(expr)
        val={'expr':expr}
    elif kind=='list':
        syms=list(dict.fromkeys(re.split(r'[,\s]+',expr.upper())))
        if not expr: raise ValueError('Enter NSE symbols.')
        bad=set(syms)-set(Company.objects.filter(symbol__in=syms).values_list('symbol',flat=True))
        if bad: raise ValueError('Unknown symbols: '+', '.join(sorted(bad)[:10]))
        val={'symbols':syms}
    elif kind in ('alert','phrase','holder'):
        if not expr: raise ValueError('Enter an alert condition.')
        if (symbol or kind!='alert') and not Company.objects.filter(symbol=symbol).exists():
            raise ValueError('Enter an exact NSE symbol.')
        if kind=='alert': compile_query(expr,ratios(key))
        val={'expr':expr,'symbol':symbol,'industry':post.get('industry','') if kind=='alert' else ''}
    elif kind in ('product','person'):
        from datetime import date
        f=request.FILES.get('file')
        if not f or f.size>4000000: raise ValueError('Choose a CSV under 4 MB.')
        series={}
        for r in csv.DictReader(io.StringIO(f.read().decode('utf-8-sig'))):
            day=date.fromisoformat(r['date']).isoformat()
            label=r['symbol'].strip().upper() if kind=='person' else r['product'].strip()
            value=float(r['shares' if kind=='person' else 'value'])
            if not label or not math.isfinite(value) or (kind=='person' and value<0):
                raise ValueError('Invalid name or value.')
            series.setdefault(label,{})[day]=value
        if not series: raise ValueError('No records in file.')
        rows=[]
        for label,d in sorted(series.items()):
            pairs=sorted(d.items())
            latest=pairs[-1][1]
            prior=pairs[-2][1] if len(pairs)>1 else None
            delta=100*(latest/prior-1) if prior and prior>0 else None
            rows.append([label,pairs[-1][0],latest,prior,delta,pairs])
        val={'rows':rows}
    elif kind=='segments':
        f=request.FILES.get('file')
        if not f or f.size>2000000 or not Company.objects.filter(symbol=symbol).exists():
            raise ValueError('Choose a segment CSV under 2 MB and an exact symbol.')
        rows=[]
        for r in csv.DictReader(io.StringIO(f.read().decode('utf-8-sig'))):
            revenue,profit=float(r['revenue']),float(r['profit'])
            if not all(map(math.isfinite,[revenue,profit])): raise ValueError('Invalid figures.')
            rows.append([r['period'],r['segment'],revenue,profit,100*profit/revenue if revenue else None])
        if not rows: raise ValueError('No rows in CSV.')
        name=symbol
        val={'rows':rows}
    else: raise ValueError('Choose an action.')
    if not name: raise ValueError('Name required.')
    Item.objects.update_or_create(owner=key,kind=kind,name=name,defaults={'value':val})
    if kind in ('alert','phrase','holder'): check_alerts(key)

def desk(request):
    if request.method=='POST':
        try:
            save(request)
            messages.success(request,'Checking alerts. Reload to see results.' if _lock.locked() else 'Updated.')
        except (ValueError,QueryError,KeyError,TypeError,csv.Error,RecursionError) as e:
            messages.error(request,str(e)[:200])
        return redirect('/desk/')
    records=items(request)
    funcs,labels,selected=options(request)
    labels['promoter_holding']=('Insider estimate','%')
    lists=list(records.filter(kind='list'))
    for group in lists:
        group.members=Company.objects.select_related('snapshot').filter(symbol__in=group.value['symbols'])
    q=request.GET.get('q','').strip()[:100]
    found=Company.objects.filter(Q(symbol__icontains=q)|Q(name__icontains=q)|Q(industry__icontains=q)|Q(isin__iexact=q)|Q(sector__icontains=q))[:50] if q else []
    return render(request,'core/desk.html',dict(saved_queries=records.filter(kind='screen'),lists=lists,ratios=records.filter(kind='ratio'),rules=records.filter(kind__in=['alert','phrase','holder']),checking=_lock.locked(),symbol=request.GET.get('symbol',''),expr=request.GET.get('expr',''),industry=request.GET.get('industry',''),segments=records.filter(kind='segments'),q=q,found=found,local=owner(request)=='desktop',labels=labels,selected=selected,derived=DERIVED,series=records.filter(kind__in=['person','product']),matches=records.filter(Q(name__icontains=q)|Q(value__icontains=q))[:40] if q else [],notes=request.user.note_set.filter(text__icontains=q)[:30] if q and request.user.is_authenticated else []))

def company_excel(request,symbol):
    c=get_object_or_404(Company,symbol=symbol)
    funcs,labels,_=options(request)
    snap=getattr(c,'snapshot',None)
    from .checklist import extras
    row=values(snap,funcs,extra=extras().get(c.symbol))
    sheets={'Summary':[['Metric',c.symbol,'Unit'],['Company',c.name],['Snapshot',str(snap.updated_at) if snap else 'Missing']]+[[v[0],row[k],v[1]] for k,v in labels.items()]}
    try:
        fin=data.get_financials(c.yahoo_symbol)
    except Exception:
        fin={}
    for key,t in fin.items():
        if t and t['rows']:
            sheets[key]=[['Metric']+t['periods']]+[[r['name']]+r['values'] for r in t['rows']]
    seg=items(request).filter(kind='segments',name=symbol).first()
    if seg: sheets['Segments']=[['Period','Segment','Revenue','Profit','Margin %']]+seg.value['rows']
    return workbook(sheets)

def desk_book(request):
    records=items(request)
    funcs,labels,selected=options(request)
    keys=selected or list(labels)
    lists=list(records.filter(kind='list'))
    from .checklist import extras
    tech=extras()
    watch=[['Watchlist','Symbol','Snapshot']+[labels[k][0] for k in keys]]
    for group in lists:
        for c in Company.objects.select_related('snapshot').filter(symbol__in=group.value['symbols']):
            snap=getattr(c,'snapshot',None)
            row=values(snap,funcs,extra=tech.get(c.symbol))
            watch.append([group.name,c.symbol,str(snap.updated_at) if snap else None]+[row[k] for k in keys])
    sheets={'Watchlists':watch,'Ratios':[['Name','Formula']]+list(DERIVED.items())+[[r.name,r.value['expr']] for r in records.filter(kind='ratio')],
            'Alerts':[['Alert','Type','Rule','Check time','New match']],
            'Segments':[['Stock','Period','Segment','Revenue Cr','Profit Cr','Margin %']],
            'History':[['Series','Type','Label','Date','Value']]}
    for r in records:
        if r.kind in ('alert','holder','phrase'):
            for event in r.value.get('history',[]):
                for match in event['results']:
                    sheets['Alerts'].append([r.name,r.kind,r.value['expr'],event['stamp'],match])
        if r.kind=='segments':
            sheets['Segments'].extend([[r.name]+row for row in r.value['rows']])
        if r.kind in ('person','product'):
            for row in r.value['rows']:
                sheets['History'].extend([[r.name,r.kind,row[0],d,v] for d,v in row[-1]])
    return workbook(sheets)

def inbox(request):
    from django.http import JsonResponse
    return JsonResponse(dict(unread=items(request).filter(value__unread=True).count(),checking=_lock.locked()))

def insights(request):
    from .models import Snapshot
    rows=[]
    query=request.GET.get('q','').strip()[:100]
    group=request.GET.get('group','')
    snaps=Snapshot.objects.select_related('company').order_by('-market_cap')
    if query:
        snaps=snaps.filter(Q(company__symbol__icontains=query)|Q(company__name__icontains=query)|Q(company__industry__icontains=query))
    for s in snaps:
        m=s.as_dict()
        good,risk=analysis.pros_cons(m)
        if group=='strengths' and not good or group=='risks' and not risk: continue
        rows.append([s.company.symbol,s.company.name,s.updated_at.strftime('%Y-%m-%d UTC'),s.roe,s.debt_to_equity,s.profit_growth,' '.join(good),' '.join(risk)])
    if request.GET.get('export')=='xlsx':
        return workbook({'Insights':[['Symbol','Company','Snapshot','ROE %','Debt / equity','Profit growth %','Strengths','Risks']]+rows})
    from django.core.paginator import Paginator
    return render(request,'core/insights.html',dict(page=Paginator(rows,50).get_page(request.GET.get('page')),q=query,group=group))
