"""Single background queue for the local desktop screener."""
import socket
import threading
import time
from collections import deque
from django.db import close_old_connections
from .models import Company

enabled = False
_lock = threading.Lock()
_queue = deque()
_attempts = {}
_state = dict(running=False, attempted=0, updated=0, message='')

# The newest stock page gets a bounded head start over bulk workers.
_turn = threading.Condition()
_deadline = 0
_ticket = None

def prioritize():
    import uuid
    global _deadline, _ticket
    if not enabled:
        return ''
    with _turn:
        _ticket = uuid.uuid4().hex
        _deadline = time.monotonic() + 20
        return _ticket

def release(ticket):
    global _deadline
    with _turn:
        if ticket and ticket == _ticket:
            _deadline = 0
            _turn.notify_all()

def yield_to_page():
    with _turn:
        stop = time.monotonic() + 20
        while True:
            remaining = min(stop, _deadline) - time.monotonic()
            if remaining <= 0:
                return
            _turn.wait(remaining)

def status():
    with _lock:
        return dict(_state, queued=len(_queue))

def schedule(ids):
    import daily
    from .data import limited
    if daily._busy.locked() or limited() or not enabled or not ids:
        return status()
    with _lock:
        now = time.monotonic()
        for pk in ids:
            if now >= _attempts.get(pk, 0):
                _queue.append(pk)
                _attempts[pk] = float('inf')
        if _queue and not _state['running']:
            _state.update(running=True, attempted=0, updated=0, message='')
            threading.Thread(target=_work, daemon=True).start()
    return status()

def _work():
    from .management.commands.refresh_snapshots import _one
    try:
        socket.getaddrinfo('query1.finance.yahoo.com',443)
        failures=0
        while True:
            with _lock:
                if not _queue:
                    _state['running']=False
                    return
                pk=_queue.popleft()
                _attempts[pk]=time.monotonic()+3600
            from .data import limited
            import daily
            if limited() or daily._busy.locked():
                raise ConnectionError
            yield_to_page()
            company=Company.objects.filter(pk=pk).first()
            success=bool(company and _one(company)[1] is True)
            with _lock:
                _state['attempted']+=1
                _state['updated']+=int(success)
            failures=0 if success else failures+1
            if failures>=15:
                raise ConnectionError
            time.sleep(0.35)
    except Exception:
        with _lock:
            for pk in _queue:
                _attempts[pk]=time.monotonic()+60
            _queue.clear()
            _state.update(running=False,message='Background lookup paused. See Market data updates on Home.')
    finally:
        close_old_connections()
