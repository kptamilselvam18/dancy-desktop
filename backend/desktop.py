"""DancY desktop server. The Windows app owns the server's lifetime."""
import os, sys, threading, webbrowser
from pathlib import Path
from django.core.wsgi import get_wsgi_application
from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler

embedded = '--window' in sys.argv
if embedded:
    sys.stdout = sys.stderr = open(Path(__file__).with_name('window.log'),'w',encoding='utf-8',buffering=1)
os.environ.setdefault('DJANGO_SETTINGS_MODULE','dancy.settings')
app=StaticFilesHandler(get_wsgi_application())
from dancy.core import coverage, api
coverage.enabled = True
with ThreadedWSGIServer(('127.0.0.1',8076),WSGIRequestHandler) as server:
    server.set_app(app)
    url='http://127.0.0.1:8076/'
    print('DancY',url,flush=True)
    if embedded:
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=wintypes.HANDLE
        handle=kernel.OpenProcess(0x00100000,False,os.getppid())
        def watch_parent():
            if handle:
                kernel.WaitForSingleObject(wintypes.HANDLE(handle),wintypes.DWORD(0xffffffff))
                kernel.CloseHandle(wintypes.HANDLE(handle))
                server.shutdown()
        threading.Thread(target=watch_parent,daemon=True).start()
    if not os.getenv('DANCY_TEST'):
        import daily
        if '--no-refresh' not in sys.argv:
            daily.start()
        if not embedded:
            threading.Timer(0.5,webbrowser.open,args=[url]).start()
    if embedded:
        print('DANCY_READY',file=sys.__stdout__,flush=True)
    server.serve_forever()

