"""DancY's in-process refresh timer and controller."""
import json, os, sys, threading, time, socket, traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / 'daily-status.json'
CONFIG = ROOT / 'schedule.json'
LOG = ROOT / 'daily-refresh.log'
IST = timezone(timedelta(hours=5, minutes=30))
_guard = threading.Lock()
_busy = threading.Lock()
_wake = threading.Event()
_active = False
_manual = False

def now():
    return datetime.now(IST)

def load(path):
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}

def read():
    return load(STATE)

def store(path,item):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(item),encoding='utf8')
    os.replace(tmp,path)

def settings():
    return load(CONFIG) or {'enabled':True,'at':'19:00'}

def configure(enabled,at):
    if datetime.strptime(at,'%H:%M').strftime('%H:%M') != at:
        raise ValueError('Invalid time')
    with _guard:
        store(CONFIG,dict(enabled=enabled,at=at))
    _wake.set()

def boundary(t,at):
    hour,minute=map(int,at.split(':'))
    return t.replace(hour=hour,minute=minute,second=0,microsecond=0)

def slot(t,at='19:00'):
    return (t.date()-timedelta(days=int(t<boundary(t,at)))).isoformat()

def due(t,item,at='19:00'):
    if item.get('slot') != slot(t,at):
        return True
    return item.get('status') != 'complete' and t.timestamp() >= item.get('retry',0)

def status():
    t=now()
    cfg=settings()
    item=read()
    running=_busy.locked() or _manual
    target=boundary(t,cfg['at'])
    if target<=t:
        target+=timedelta(days=1)
    if not cfg['enabled']:
        nxt='Paused'
    elif not _active:
        nxt='Scheduler offline'
    elif not running and due(t,item,cfg['at']):
        nxt='Due now'
    else:
        if item.get('status') in ('failed','partial'):
            target=min(target,datetime.fromtimestamp(item['retry'],IST))
        nxt=target.strftime('%d %b, %H:%M IST')
    return dict(**cfg,active=_active,busy=running,next=nxt,
                message='Starting refresh…' if _manual else item.get('message','No refresh yet'),
                checked=item.get('checked',0),total=item.get('total',0),
                last=item.get('last','No completed run recorded'))

_research_events={k:threading.Event() for k in ('annual','news','filings')}

def request_refresh():
    global _manual
    with _guard:
        if not _active or _manual or _busy.locked():
            return False
        for event in _research_events.values():event.set()
        _manual=True
        _wake.set()
        return True

def tick():
    global _manual
    with _guard:
        cfg=settings()
        force=_manual
        if not force and (not cfg['enabled'] or not due(now(),read(),cfg['at'])):
            return
        if not _busy.acquire(False):
            return
        _manual=False
    try:
        refresh(force)
    finally:
        _busy.release()

def monitor():
    while True:
        _wake.clear()
        try:
            tick()
        except Exception:
            traceback.print_exc()
        _wake.wait(20)

def queue_all():
    store(ROOT/'update-all.json',dict(requested=now().isoformat()))

def start():
    global _active,_manual
    with _guard:
        if _active:
            return
        _active=True
        pending=ROOT/'update-all.json'
        if pending.is_file():
            for event in _research_events.values():event.set()
            _manual=True
            pending.unlink(missing_ok=True)
        from dancy.core import disclosure,filings
        threading.Thread(target=filings.monitor,name='DancY bulk filings',daemon=True).start()
        threading.Thread(target=disclosure.news_monitor,name='DancY company news',daemon=True).start()
        threading.Thread(target=disclosure.monitor,name='DancY annual reports',daemon=True).start()
        threading.Thread(target=monitor,name='DancY daily refresh',daemon=True).start()

def fetch(company):
    from dancy.core.coverage import yield_to_page
    yield_to_page()
    from dancy.core import data
    from dancy.core.management.commands.refresh_snapshots import _one
    from django.db import close_old_connections
    data._local.fresh=True
    try:
        return _one(company)
    finally:
        data._local.__dict__.clear()
        close_old_connections()

def refresh(force=False):
    import msvcrt
    with (ROOT/'daily.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return 0
        t=now()
        old=read()
        cfg=settings()
        if not force and (not cfg['enabled'] or not due(t,old,cfg['at'])):
            return 0
        if LOG.exists() and LOG.stat().st_size>2_000_000:
            LOG.replace(ROOT/'daily-previous.log')
        with LOG.open('a',encoding='utf8',buffering=1) as out:
            state=dict(slot=slot(t,cfg['at']),status='running',retry=t.timestamp()+900,
                       skipped=old.get('skipped',[]) if old.get('slot')==slot(t,cfg['at']) else [],
                       finished=old.get('finished',[]) if old.get('slot')==slot(t,cfg['at']) else [],
                       last=old.get('last','No completed run recorded'))
            def update(message):
                state['message']=now().strftime('%d %b %Y %H:%M')+' IST · '+message
                store(STATE,state)
                print(state['message'],file=out)
            update('Fetching NSE listings')
            try:
                from django.core.management import call_command
                from django.core.management.base import CommandError
                from dancy.core.management.commands.sync_companies import Command
                from dancy.core.models import Company
                from dancy.core.data import limited
                from django.db.models import F
                from concurrent.futures import ThreadPoolExecutor
                if _active:
                    from dancy.core import automation
                    automation.run()
                sync=Command(stdout=out,stderr=out)
                try:
                    call_command(sync,stdout=out,stderr=out)
                except CommandError as exc:
                    print(exc,file=out)
                    sync.partial=True
                try:socket.getaddrinfo('query1.finance.yahoo.com',443)
                except OSError:
                    socket.getaddrinfo('mcp.nseindia.in',443)
                companies=list(Company.objects.order_by(F('snapshot__updated_at').asc(nulls_first=True),'symbol'))
                if not companies:
                    raise ValueError('No listed companies')
                resume=old.get('slot')==state['slot'] and old.get('status')!='complete'
                finished=set(old.get('finished',[])) if resume else set()
                finished.intersection_update(c.symbol for c in companies)
                state['total']=len(companies)
                companies=[c for c in companies if c.symbol not in finished]
                ok=done=len(finished)
                no_data=0
                skipped=set(old.get('skipped',[])) if resume else set()
                companies.sort(key=lambda c:c.symbol in skipped)
                state.update(finished=sorted(finished),updated=ok,checked=done)
                update(f'Fetching prices and financials for {len(companies)} remaining stocks')
                with ThreadPoolExecutor(max_workers=2) as pool:
                    for offset in range(0,len(companies),24):
                        if limited():
                            raise ConnectionError('Rate limit')
                        for symbol,result in pool.map(fetch,companies[offset:offset+24]):
                            done+=1
                            no_data=0 if result is True else no_data+1
                            if result is True:
                                ok+=1
                                finished.add(symbol)
                                skipped.discard(symbol)
                            else:
                                skipped.add(symbol)
                                print('Skipped',symbol,str(result)[:180],file=out)
                        state.update(checked=done,updated=ok,finished=sorted(finished),skipped=sorted(skipped))
                        if limited():
                            raise ConnectionError('Rate limit')
                        update(f"{done}/{state['total']} checked · {ok} updated")
                        if no_data>=48 and done<state['total']:
                            raise ConnectionError('No market data returned')
                        time.sleep(1)
                if not ok:
                    raise ConnectionError('No successful updates')
                result=f'{ok}/{done} stocks updated'+(' · Listing sync incomplete' if getattr(sync,'partial',False) else '')
                if ok<done:
                    state.update(status='partial',retry=now().timestamp()+3600)
                    update(result+' · Retry pending for '+str(done-ok)+' missing stocks')
                    return 0
                state.pop('skipped',None)
                state.pop('finished',None)
                state.update(status='complete',last=now().strftime('%d %b %Y %H:%M IST · ')+result)
                update(result)
                return 0
            except Exception as exc:
                traceback.print_exc(file=out)
                state.update(status='failed',retry=now().timestamp()+3600)
                if str(exc)=='Rate limit':
                    update("Provider rate limit. Saved progress · "+str(state.get('updated',0))+" updated. Automatic retry in one hour if enabled.")
                else:
                    update('Market data unavailable' if isinstance(exc,OSError) else 'Refresh failed')
                return 1
            finally:
                if _active:
                    from dancy.core.desk import check_alerts
                    try:
                        from dancy.core import automation
                        automation.run(True)
                    finally:check_alerts(deliver=True)
                from django.db import close_old_connections
                close_old_connections()

if __name__=='__main__':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','dancy.settings')
    import django
    django.setup()
    sys.exit(refresh('--force' in sys.argv))
