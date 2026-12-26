"""Read-only NSE MCP clients. Keep public quote data separate from financial disclosures."""
import json,math,re,threading,time
import requests
from django.core.cache import cache

class Server:
    def __init__(self,path):
        self.url='https://mcp.nseindia.in/'+path+'/mcp'
        self.name=path
        self.lock=threading.Lock()
        self.session=None
        self.seq=0
        self.retry=0
        self.next=0
    def rpc(self,method,params,notify=False):
        self.seq+=1
        body=dict(jsonrpc='2.0',method=method,params=params)
        if not notify:body['id']=self.seq
        with self.session.post(self.url,json=body,timeout=(4,12),stream=True,allow_redirects=False) as r:
            r.raise_for_status()
            if method=='initialize' and r.headers.get('Mcp-Session-Id'):
                self.session.headers['Mcp-Session-Id']=r.headers['Mcp-Session-Id']
            if notify:return
            if 'text/event-stream' in r.headers.get('Content-Type',''):
                for line in r.iter_lines(chunk_size=1):
                    if line.startswith(b'data:'):
                        msg=json.loads(line[5:])
                        if msg.get('id')==self.seq:break
                else:raise ValueError('Missing MCP response')
            else:msg=r.json()
            if msg.get('id')!=self.seq or 'error' in msg:raise ValueError('Unexpected MCP reply')
            return msg['result']
    def connect(self):
        self.session=requests.Session()
        self.session.headers['Accept']='application/json, text/event-stream'
        init=self.rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='DancY',version='1.0')))
        self.session.headers['MCP-Protocol-Version']=init['protocolVersion']
        self.rpc('notifications/initialized',{},True)
        listing=self.rpc('tools/list',{})
        self.tools={t['name']:t.get('inputSchema',{}) for t in listing['tools']}
    def read(self,options,args):
        with self.lock:
            if self.retry>time.monotonic():return
            try:
                if not self.session:self.connect()
                tool=next((t for t in options if t in self.tools and set(self.tools[t].get('required',[]))<=set(args)),None)
                if not tool:
                    self.status('Tool unavailable · using fallback')
                    return
                time.sleep(max(0,self.next-time.monotonic()))
                self.next=time.monotonic()+1
                res=self.rpc('tools/call',dict(name=tool,arguments=args))
                if res.get('isError'):raise ValueError('Tool error')
                data=res.get('structuredContent')
                if not data:
                    data=[]
                    for x in res.get('content',[]):
                        if x.get('type')=='text':
                            try:data.append(json.loads(x['text']))
                            except ValueError:continue
                    if not data:self.status('No structured response · using fallback')
                return data
            except Exception as exc:
                if self.session:self.session.close()
                self.session=None
                self.retry=time.monotonic()+900
                self.status('Unavailable · '+type(exc).__name__+' · retry after 15 min')
    def status(self,text):
        cache.set('nsemcp:'+self.name,text,1800)

live=Server('cmmkt')
eod=Server('bhavcopy/cm')
def status():
    return [(s.name,cache.get('nsemcp:'+s.name,'Awaiting request')) for s in (live,eod)]
def key(s):return re.sub('[^a-z0-9]','',s.lower())
def rows(x,inherited=None):
    if isinstance(x,list):
        for v in x:yield from rows(v,inherited)
    if isinstance(x,dict):
        d={key(k):v for k,v in x.items() if not isinstance(v,(dict,list))}
        symbol=d.get('symbol') or d.get('ticker') or inherited
        if symbol:d['symbol']=symbol
        if d:yield d
        for v in x.values():
            if isinstance(v,(list,dict)):yield from rows(v,symbol)
def num(d,*keys):
    for k in keys:
        try:
            x=float(str(d[k]).replace(',',''))
            if math.isfinite(x):return x
        except (KeyError,ValueError):pass

def quote(sym, refresh=False):
    hit=None if refresh else cache.get('nseprice:'+sym)
    if hit:return hit
    raw=live.read(['cm_get_stock_quote'],{'symbol':sym})
    if not raw:return
    d={}
    candidates=list(rows(raw))
    if any('symbol' in r for r in candidates):
        candidates=[r for r in candidates if str(r.get('symbol','')).upper()==sym]
    for r in candidates:
        if str(r.get('symbol',sym)).upper()!=sym or r.get('series','EQ') not in ('EQ','BE','SM','ST','BZ'):continue
        for k,v in r.items():d.setdefault(k,v)
    price=num(d,'lastprice','ltp','lasttradedprice','last','price')
    if not price or price<=0:
        live.status('No matching numeric quote · using fallback')
        return
    prev=num(d,'previousclose','prevclose','previouscloseprice')
    result=dict(price=price,prev_close=prev,change=price-prev if prev else num(d,'change'),
        change_pct=(price/prev-1)*100 if prev else num(d,'pchange','percentchange','changepercent'),
        high_52w=num(d,'weekhigh','52weekhigh','yearhigh','high52w'),low_52w=num(d,'weeklow','52weeklow','yearlow','low52w'),
        day_high=num(d,'dayhigh','intradayhigh'),day_low=num(d,'daylow','intradaylow'),
        volume=num(d,'totaltradedvolume','volume','totaltradedquantity'),market_cap=None,
        source='NSE MCP',asof=str(d.get('lastupdatetime') or d.get('timestamp') or d.get('lasttradetime') or 'Timestamp unavailable')[:60])
    cache.set('nseprice:'+sym,result,90)
    live.status('Quote received · '+sym)
    return result

def daily_rows(day):
    from .market import parse_day
    raw=eod.read(['get_bhavcopy','get_daily_bhavcopy','get_bhavcopy_by_date','get_full_bhavcopy','get_bhavcopy_data','get_all_stocks'],{'date':str(day)})
    if not raw:return []
    result=[]
    for r in rows(raw):
        try:stamp=parse_day(str(r.get('date') or r.get('traddt') or r.get('date1') or r.get('tradedate'))[:10])
        except ValueError:continue
        close=num(r,'close','closeprice','clspric')
        volume=num(r,'volume','totaltradedquantity','ttltrdqnty','ttltradgvol')
        delivery=num(r,'deliverypct','delivper','deliverypercentage')
        sym=r.get('symbol') or r.get('tckrsymb')
        if stamp==str(day) and sym and close and close>0 and volume!=None and volume>=0 and delivery!=None and 0<=delivery<=100:
            result.append((stamp,sym,r.get('series',r.get('sctysrs','EQ')),close,volume,delivery))
    if not result:eod.status('No compatible delivery rows · using NSE CSV')
    return result
def range52(sym):
    hit=cache.get('nserange:'+sym)
    if hit:return hit
    raw=eod.read(['get_52_week_high_low'],dict(symbol=sym))
    if not raw:return {}
    for d in rows(raw):
        if str(d.get('symbol',sym)).upper()!=sym:continue
        hi=num(d,'52weekhigh','high52week','high52w','week52high','highprice','high')
        lo=num(d,'52weeklow','low52week','low52w','week52low','lowprice','low')
        if hi and lo and hi>=lo>0:
            values=dict(high_52w=hi,low_52w=lo)
            cache.set('nserange:'+sym,values,21600)
            eod.status('52-week range received · '+sym)
            return values
    return {}
