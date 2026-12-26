"""JSON API used by the frontend."""
import csv
import json
import os
import subprocess
import sys

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import ensure_csrf_cookie

from . import analysis, data
from .metric_defs import METRICS
from .models import Company, Note, Snapshot, Watchlist
from .snapshots import refresh_company

# More than one auth backend is configured (Django + allauth), so sessions
# created outside allauth must name the backend explicitly.
SESSION_BACKEND = 'django.contrib.auth.backends.ModelBackend'


def _payload(request):
    if request.content_type == 'application/json':
        try:
            value = json.loads(request.body or '{}')
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return request.POST


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({'ok': True})


@require_POST
def refresh_data(request):
    """Start a protected background full-NSE refresh for scheduled jobs."""
    expected = os.environ.get('DANCY_REFRESH_TOKEN')
    supplied = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    if not expected or supplied != expected:
        return JsonResponse({'error': 'Unauthorized.'}, status=401)
    proc = subprocess.Popen([sys.executable, 'manage.py', 'refresh_snapshots', '--all'],
                            cwd=str(__import__('django').conf.settings.BASE_DIR))
    return JsonResponse({'ok': True, 'job': proc.pid}, status=202)


@require_POST
def auth_register(request):
    payload = _payload(request)
    username = str(payload.get('username', '')).strip()
    password = str(payload.get('password', ''))
    email = str(payload.get('email', '')).strip()
    if len(username) < 3 or len(username) > 150:
        return JsonResponse({'error': 'Username must be 3-150 characters.'}, status=400)
    if len(password) < 8:
        return JsonResponse({'error': 'Password must be at least 8 characters.'}, status=400)
    if User.objects.filter(username__iexact=username).exists():
        return JsonResponse({'error': 'Username already exists.'}, status=409)
    user = User.objects.create_user(username=username, email=email, password=password)
    login(request, user, backend=SESSION_BACKEND)
    return JsonResponse({'ok': True, 'user': {'id': user.id, 'username': user.username}}, status=201)


@require_POST
def auth_login(request):
    payload = _payload(request)
    user = authenticate(request, username=payload.get('username', ''), password=payload.get('password', ''))
    if user is None:
        return JsonResponse({'error': 'Invalid username or password.'}, status=401)
    login(request, user, backend=SESSION_BACKEND)
    return JsonResponse({'ok': True, 'user': {'id': user.id, 'username': user.username}})


@require_POST
def auth_logout(request):
    logout(request)
    return JsonResponse({'ok': True})


def _company(symbol):
    return get_object_or_404(Company, symbol=symbol.upper())


def search(request):
    q = request.GET.get('q', '').strip()
    if len(q) < 1:
        return JsonResponse({'results': []})
    qs = (Company.objects.filter(Q(symbol__istartswith=q) | Q(name__icontains=q))
          .annotate(rank=Case(When(symbol__iexact=q, then=Value(0)),
                              When(symbol__istartswith=q, then=Value(1)),
                              When(name__istartswith=q, then=Value(2)),
                              default=Value(3), output_field=IntegerField()))
          .order_by('rank', '-in_nifty500', 'symbol')[:10])
    results=[{'symbol':c.symbol,'name':c.name,'url':f'/company/{c.symbol}/'} for c in qs]
    if len(q)>=3 and 'absmarine'.startswith(q.lower().replace(' ','')) and not Company.objects.filter(symbol='ABSMARINE').exists():
        results.append({'symbol':'ABSMARINE','name':'ABS Marine (supplied snapshot)','url':'/financials/ABSMARINE/'})
    return JsonResponse({'results':results})


def indices(request):
    return JsonResponse({'indices': data.get_indices()})


def quote(request, symbol):
    c = _company(symbol)
    if request.GET.get('priority')!='1':
        return JsonResponse({'symbol': c.symbol, 'quote': data.get_quote(c.yahoo_symbol)})
    data._local.fresh=True
    try:
        return JsonResponse({'symbol':c.symbol,'quote':data.get_quote(c.yahoo_symbol,fast=True)})
    finally:
        data._local.__dict__.clear()


def summary(request, symbol):
    from . import coverage
    try:
        return _summary(request,symbol)
    finally:
        coverage.release(request.GET.get('ticket'))

def _summary(request, symbol):
    c = _company(symbol)
    ys = c.yahoo_symbol
    info = data.get_info(ys) or {}
    quote = data.get_quote(ys)
    if not quote and hasattr(c, 'snapshot'):
        m = c.snapshot.as_dict()
        pros, cons = analysis.pros_cons(m)
        return JsonResponse(dict(symbol=c.symbol,name=c.name,isin=c.isin,sector=c.sector,
            industry=c.industry,quote={'price':m['current_price'],'saved':c.snapshot.updated_at.isoformat()},
            about='Live data unavailable. Showing stored financial metrics.',metrics=m,pros=pros,
            cons=cons,growth=[],holders=None,peers=peers(c),
            watching=request.user.is_authenticated and Watchlist.objects.filter(user=request.user,company=c).exists(),
            note=Note.objects.filter(user=request.user,company=c).values_list('text',flat=True).first() if request.user.is_authenticated else ''))
    if not quote:
        return JsonResponse({'error': 'Live data unavailable for this symbol right now.'},
                            status=503)
    metrics = analysis.compute_metrics(ys)
    refresh_company(c, metrics)            # keeps screens fresh as pages are viewed
    pros, cons = analysis.pros_cons(metrics)
    fin = data.get_financials(ys)
    hist_long = data.get_history(ys, 'max')
    return JsonResponse({
        'symbol': c.symbol, 'name': info.get('longName') or c.name,
        'isin': c.isin, 'face_value': c.face_value,
        'sector': info.get('sector') or c.sector, 'industry': info.get('industry') or c.industry,
        'website': info.get('website'), 'about': info.get('longBusinessSummary'),
        'quote': quote, 'metrics': metrics,
        'pros': pros, 'cons': cons,
        'growth': analysis.growth_tables(fin, hist_long),
        'holders': data.get_holders(ys),
        'peers': peers(c),
        'watching': request.user.is_authenticated and
        Watchlist.objects.filter(user=request.user, company=c).exists(),
        'note': (Note.objects.filter(user=request.user, company=c)
                 .values_list('text', flat=True).first() or '')
        if request.user.is_authenticated else None,
    })


PEER_COLS = ['current_price', 'pe', 'market_cap', 'dividend_yield', 'net_profit',
             'sales', 'roce', 'roe', 'debt_to_equity']


def peers(c):
    """Companies in the same industry (or sector), by market cap."""
    c.refresh_from_db(fields=['industry', 'sector'])
    flt = Q(company__industry=c.industry) if c.industry else Q(company__sector=c.sector)
    if not (c.industry or c.sector):
        return []
    rows = (Snapshot.objects.filter(flt).select_related('company')
            .exclude(market_cap=None).order_by('-market_cap')[:12])
    return [{'symbol': s.company.symbol, 'name': s.company.name,
             **{k: getattr(s, k) for k in PEER_COLS}} for s in rows]


def financials(request, symbol):
    c = _company(symbol)
    saved = getattr(c,'statement',None)
    old = saved.tables if saved else {}
    if request.GET.get('priority')=='1':
        data._local.fresh=True
    try:
        tables = data.get_financials(c.yahoo_symbol) or old
    finally:
        data._local.__dict__.clear()
    response = JsonResponse(tables)
    response['X-Archive-Changed'] = 'yes' if tables != old else 'no'
    return response


def chart(request, symbol):
    c = _company(symbol)
    from .market import records
    import pandas as pd
    period = request.GET.get('period', '1y')
    days = {'1mo':31,'6mo':183,'1y':366,'3y':1096,'5y':1827,'10y':3653,'max':None}
    if period not in days:
        period = '1y'
    row = records('daily').filter(name=c.symbol).first()
    points = row.value.get('points', []) if row else []
    h = data.get_history(c.yahoo_symbol, period)
    if len(points) >= 2 and (not h or not h.get('dates') or h['dates'][-1] < points[-1][0] or len(h['dates']) < 2):
        frame = pd.DataFrame([p[:3] for p in points], columns=['dates','close','volume']).sort_values('dates')
        for n in (50,200):
            frame['dma'+str(n)] = frame.close.rolling(n).mean()
        if days[period]:
            cutoff = pd.Timestamp(frame.dates.iloc[-1]) - pd.Timedelta(days=days[period])
            frame = frame[frame.dates >= cutoff.date().isoformat()]
        h = {key:[data.clean(v) for v in frame[key]] for key in ('close','volume','dma50','dma200')}
        h.update(dates=frame.dates.tolist(), saved=True)
    if not h:
        raise Http404('No price history')
    return JsonResponse(h)


def documents(request, symbol):
    c = _company(symbol)
    return JsonResponse({'actions': data.get_actions(c.yahoo_symbol),
                         'news': data.get_news(c.yahoo_symbol)})


def export_csv(request, symbol):
    """Download all financial tables as CSV (opens in Excel)."""
    c = _company(symbol)
    fin = data.get_financials(c.yahoo_symbol) or {}
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = f'attachment; filename="{c.symbol}_financials.csv"'
    w = csv.writer(resp)
    w.writerow([f'{c.name} ({c.symbol}) - figures in Rs Crores'])
    for key, title in (('quarters', 'Quarterly Results'), ('profit_loss', 'Profit & Loss'),
                       ('balance_sheet', 'Balance Sheet'), ('cash_flow', 'Cash Flows'),
                       ('ratios', 'Ratios')):
        t = fin.get(key)
        if not t:
            continue
        w.writerow([])
        w.writerow([title] + t['periods'])
        for r in t['rows']:
            w.writerow([r['name']] + ['' if v is None else round(v, 2) for v in r['values']])
    return resp


@login_required
@require_POST
def watchlist_toggle(request, symbol):
    c = _company(symbol)
    obj, created = Watchlist.objects.get_or_create(user=request.user, company=c)
    if not created:
        obj.delete()
    return JsonResponse({'watching': created})


@login_required
@require_POST
def save_note(request, symbol):
    c = _company(symbol)
    Note.objects.update_or_create(user=request.user, company=c,
                                  defaults={'text': request.POST.get('text', '')[:20000]})
    return JsonResponse({'ok': True})


DEFAULT_COLS = ['current_price', 'pe', 'market_cap', 'dividend_yield', 'net_profit',
                'profit_growth', 'sales', 'sales_growth', 'roce']


def run_screen(query_text, sort='market_cap', desc=True, group='matches', funcs=None, selected=None, industry='', symbols=None):
    from .query import compile_query
    from .coverage import schedule
    from django.utils import timezone
    from datetime import timedelta
    from .desk import values
    funcs=funcs or {}
    pred, used = compile_query(query_text, funcs)
    cols=list(selected or DEFAULT_COLS)
    cols+=sorted(used.difference(cols))
    rows, missing, partial = [], [], []
    counts = dict(matches=0, excluded=0, unknown=0, total=0)
    cutoff = timezone.now() - timedelta(days=1)
    universe=Company.objects.select_related('snapshot')
    if industry: universe=universe.filter(industry=industry)
    if symbols is not None: universe=universe.filter(symbol__in=symbols)
    from .periods import standalone
    from .checklist import extras
    tech=extras()
    extra=standalone()
    for c in universe.iterator(chunk_size=400):
        snap = getattr(c, 'snapshot', None)
        r = values(snap,funcs,extra.get(c.pk),tech.get(c.symbol))
        verdict = pred(r)
        key = 'unknown' if verdict is None else ('matches' if verdict else 'excluded')
        counts[key] += 1
        counts['total'] += 1
        if not snap:
            missing.append(c.pk)
        elif verdict is None and snap.updated_at < cutoff and any(r[k] is None for k in used):
            partial.append(c.pk)
        if group == 'all' or key == group:
            r.update(symbol=c.symbol, name=c.name, status=key,
                     updated_at=snap.updated_at if snap else None)
            rows.append(r)
    counts['refresh'] = schedule(missing + partial) if used else {}
    if sort not in METRICS and sort not in funcs:
        sort = 'market_cap'
    rows.sort(key=lambda r: (r.get(sort) is None, -(r.get(sort) or 0) if desc
                             else (r.get(sort) or 0)))
    return rows, cols, counts


def screen_group(request):
    group = request.GET.get('group')
    return group if group in ('all','excluded','unknown') else 'matches'


def screen_progress(request):
    from .coverage import status
    return JsonResponse(status())


def screen_api(request):
    from .query import QueryError
    from .desk import options
    funcs,labels,selected=options(request)
    try:
        rows, cols, counts = run_screen(request.GET.get('q', ''), request.GET.get('sort', 'market_cap'),
                                request.GET.get('order', 'desc') != 'asc', screen_group(request),funcs,selected,request.GET.get('industry',''))
    except QueryError as e:
        return JsonResponse({'error': str(e)}, status=400)
    return JsonResponse({'count': len(rows), 'columns': cols, 'results': rows, 'coverage': counts})


def metrics_list(request):
    return JsonResponse({'metrics': [{'key': k, 'label': v[0], 'unit': v[1]}
                                     for k, v in METRICS.items()]})
