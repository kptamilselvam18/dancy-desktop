"""HTML page views."""
from . import brief
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from . import desk
from .api import run_screen, screen_group
from .metric_defs import METRICS
from .models import Company, SavedScreen, Snapshot, Watchlist
from .presets import PRESET_SCREENS, PRESETS_BY_SLUG
from .query import QueryError


def healthz(request):
    """Liveness probe: no database, no template, no session, no cache."""
    return HttpResponse('ok', content_type='text/plain; charset=utf-8')


def schedule(request):
    import daily
    from django.http import JsonResponse
    if request.META.get('REMOTE_ADDR') not in ('127.0.0.1','::1') or not daily.status()['active']:
        return JsonResponse({'error':'Desktop app required'},status=403)
    if request.method == 'GET':
        return JsonResponse(daily.status())
    if request.method != 'POST':
        return HttpResponse(status=405)
    if request.POST.get('action')=='run':
        messages.info(request,'Refresh requested.' if daily.request_refresh() else 'Refresh already in progress.')
    elif request.POST.get('action')=='save':
        try:
            daily.configure(request.POST.get('enabled')=='on',request.POST.get('at',''))
            messages.success(request,'Refresh schedule saved.')
        except ValueError:
            messages.error(request,'Choose a valid time.')
    else:
        return HttpResponse(status=400)
    return redirect('/#updates')


def home(request):
    import daily
    movers = Snapshot.objects.select_related('company').exclude(return_3m=None)
    return render(request, 'core/home.html', {
        'presets': PRESET_SCREENS[:6],
        'gainers': movers.order_by('-return_3m')[:8],
        'losers': movers.order_by('return_3m')[:8],
        'listed':Company.objects.count(),'schedule': daily.status(), 'universe': Snapshot.objects.count(), 'latest': Snapshot.objects.order_by('-updated_at').values_list('updated_at',flat=True).first(),
    })


def company(request, symbol):
    if symbol.upper().replace(' ','')=='ABSMARINE' and not Company.objects.filter(symbol=symbol.upper()).exists():
        return redirect('/financials/ABSMARINE/')
    c = get_object_or_404(Company, symbol=symbol.upper())
    from . import coverage, analysis
    ticket=coverage.prioritize()
    saved=None
    if hasattr(c,'snapshot'):
        m=c.snapshot.as_dict()
        pros,cons=analysis.pros_cons(m)
        saved=dict(symbol=c.symbol,name=c.name,isin=c.isin,sector=c.sector,industry=c.industry,
                   face_value=c.face_value,metrics=m,pros=pros,cons=cons,
                   quote=dict(price=m.get('current_price'),saved=c.snapshot.updated_at.isoformat()),
                   about='Showing saved figures while checking for updates.')
    funcs,labels,selected=desk.options(request)
    from .periods import metrics
    qmetrics=metrics(c.statement.tables.get('quarters')) if hasattr(c,'statement') else {}
    from .checklist import extras
    values=desk.values(getattr(c,'snapshot',None),funcs,qmetrics,extras().get(c.symbol))
    quick=[(labels[k][0],values[k],labels[k][1]) for k in selected or list(labels)]
    return render(request,'core/company.html',{'ticket':ticket,'initial':saved,'c':c,'brief':brief.panel(c.symbol,c),'quick':quick,
        'segments':desk.items(request).filter(kind='segments',name=c.symbol).first()})


def compare(request):
    syms = [s.strip().upper() for s in request.GET.get('s', '').split(',') if s.strip()][:55]
    funcs,labels,_=desk.options(request)
    if request.GET.get('peers'):
        c=get_object_or_404(Company,symbol=request.GET['peers'])
        peers=Company.objects.filter(industry=c.industry) if c.industry else Company.objects.filter(sector=c.sector)
        syms=[c.symbol]+(list(peers.exclude(pk=c.pk).filter(snapshot__isnull=False).order_by('-snapshot__market_cap').values_list('symbol',flat=True)[:54]) if c.industry or c.sector else [])
    syms=list(dict.fromkeys(syms))
    snaps = {s.company.symbol: s for s in
             Snapshot.objects.select_related('company').filter(company__symbol__in=syms)}
    from .checklist import extras
    tech=extras()
    vals={s:desk.values(snaps.get(s),funcs,extra=tech.get(s)) for s in syms}
    rows=[]
    for k,(label,unit) in labels.items():
        line=[vals[s][k] for s in syms]
        present=[x for x in line if x is not None]
        rows.append((k,label,unit,[desk.median(present) if present else None]+line))
    if request.GET.get('export')=='xlsx' and syms:
        return desk.workbook({'Comparison':[['Metric','Median']+syms]+[[label+' '+unit]+line for _,label,unit,line in rows]})
    return render(request, 'core/compare.html', {
        'symbols': syms, 'companies': [snaps.get(s) for s in syms], 'rows': rows,
        'missing': [s for s in syms if s not in snaps]})


def screens(request):
    mine = SavedScreen.objects.filter(user=request.user) if request.user.is_authenticated else []
    public = SavedScreen.objects.filter(is_public=True).select_related('user')[:30]
    return render(request, 'core/screens.html', {
        'presets': PRESET_SCREENS, 'mine': mine, 'public': public})


def screen(request, slug=None, pk=None):
    """Run a query (from ?q=, a preset slug, or a saved screen)."""
    title, desc, saved = 'Query results', '', None
    q = request.GET.get('q', '').strip()
    if slug:
        if slug not in PRESETS_BY_SLUG:
            return redirect('screens')
        _, title, desc, preset_q = PRESETS_BY_SLUG[slug]
        q = q or preset_q
    elif pk:
        saved = get_object_or_404(SavedScreen, pk=pk)
        if not saved.is_public and saved.user != request.user:
            return redirect('screens')
        title, desc, q = saved.name, saved.description, request.GET.get('q') or saved.query
    sort = request.GET.get('sort', 'market_cap')
    order = request.GET.get('order', 'desc')
    funcs,labels,selected=desk.options(request)
    industry=request.GET.get('industry','')
    lists=desk.items(request).filter(kind='list')
    lid=request.GET.get('list','')
    watch=get_object_or_404(lists,pk=int(lid)) if lid.isdigit() else None
    counts, group = {}, screen_group(request)
    rows, cols, error = [], [], None
    if q:
        try:
            rows, cols, counts = run_screen(q,sort,order!='asc',group,funcs,selected,industry,watch.value['symbols'] if watch else None)
        except QueryError as e:
            error = str(e)
    if request.GET.get('export')=='xlsx' and rows:
        return desk.workbook({'Screen':[['Symbol','Company','Outcome','Snapshot']+[labels[k][0] for k in cols]]+
            [[r['symbol'],r['name'],r['status'],str(r['updated_at'] or '')]+[r[k] for k in cols] for r in rows],
            'Criteria':[['Filter','Value'],['Query',q],['Industry',industry],['List',watch.name if watch else 'All']]})
    if request.GET.get('export') == 'csv' and rows:
        return _screen_csv(title, rows, cols, labels)
    page = Paginator(rows, 50).get_page(request.GET.get('page'))
    page.table = [(r['symbol'], r['name'], [r.get(k) for k in cols], r['status'], r['updated_at']) for r in page]
    return render(request, 'core/screen.html', {
        'title': title, 'desc': desc, 'q': q, 'saved': saved, 'error': error,
        'groups': [(k,label,counts.get('total' if k=='all' else k,0)) for k,label in
                   [('matches','Matches'),('unknown','Insufficient data'),('excluded','No match'),('all','All NSE')]],
        'page': page, 'count': len(rows), 'sort': sort, 'order': order,
        'cols': [(k, labels[k][0], labels[k][1]) for k in cols],
        'industry':industry,'industries':Company.objects.exclude(industry='').order_by('industry').values_list('industry',flat=True).distinct(),
        'lists':lists,'watch':watch,'metrics':labels,'universe': counts.get('total',0), 'coverage': counts, 'group': group})


def _screen_csv(title, rows, cols, labels):
    import csv
    from django.http import HttpResponse
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename="screen_results.csv"'
    w = csv.writer(resp)
    w.writerow(['Symbol', 'Name', 'Query status', 'Snapshot date'] + [f'{labels[k][0]} {labels[k][1]}'.strip() for k in cols])
    for r in rows:
        w.writerow([r['symbol'], r['name'], r['status'], r['updated_at']] +
                   ['' if r.get(k) is None else round(r[k], 2) for k in cols])
    return resp


@login_required
def save_screen(request):
    if request.method == 'POST' and request.POST.get('query'):
        try:
            from .query import compile_query
            compile_query(request.POST['query'],desk.ratios(desk.owner(request)))
        except QueryError as e:
            messages.error(request, f'Invalid query: {e}')
            return redirect('screens')
        s = SavedScreen.objects.create(
            user=request.user, name=request.POST.get('name') or 'My screen',
            description=request.POST.get('description', ''),
            query=request.POST['query'], is_public=bool(request.POST.get('is_public')))
        messages.success(request, 'Screen saved.')
        return redirect('saved-screen', pk=s.pk)
    return redirect('screens')


@login_required
def delete_screen(request, pk):
    if request.method == 'POST':
        SavedScreen.objects.filter(pk=pk, user=request.user).delete()
    return redirect('screens')


@login_required
def watchlist(request):
    items = (Watchlist.objects.filter(user=request.user)
             .select_related('company', 'company__snapshot'))
    return render(request, 'core/watchlist.html', {'items': items})


def stocks(request):
    from django.db.models import Q
    q=request.GET.get('q','').strip()[:100]
    status=request.GET.get('status','')
    items=Company.objects.select_related('snapshot').order_by('symbol')
    total=items.count()
    ready=items.filter(snapshot__isnull=False).count()
    if q:
        items=items.filter(Q(symbol__icontains=q)|Q(name__icontains=q)|Q(isin__iexact=q))
    if status in ('ready','missing'):
        items=items.filter(snapshot__isnull=status=='missing')
    return render(request,'core/stocks.html',dict(page=Paginator(items,100).get_page(request.GET.get('page')),
        total=total,ready=ready,missing=total-ready,q=q,status=status))


def explore(request):
    sector = request.GET.get('sector')
    groups = (Company.objects.exclude(snapshot=None).exclude(sector='')
              .values('sector').annotate(n=Count('id')).order_by('sector'))
    snaps = []
    if sector:
        snaps = (Snapshot.objects.select_related('company')
                 .filter(company__sector=sector).order_by('-market_cap'))
    return render(request, 'core/explore.html',
                  {'groups': groups, 'sector': sector, 'snaps': snaps})


def signup(request):
    form = UserCreationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.save(),
              backend='django.contrib.auth.backends.ModelBackend')
        return redirect('home')
    return render(request, 'registration/signup.html', {'form': form})
