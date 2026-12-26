import os,ssl,smtplib,hashlib,io,zipfile,re
from pathlib import Path
from email.message import EmailMessage
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from . import market,reports
from .models import ResearchItem as Item

DROP=Path(__file__).resolve().parents[2]/'imports'
def run(final=False):
    jobs={'Valuation':market.valuations,'Rankings':market.rebuild} if final else {'Delivery':market.fetch_nse,'Announcements':reports.exchange}
    if not final:
        for k in reports.HEADERS:
            path=DROP/(k+'.csv')
            if path.is_file():jobs[path.name]=lambda p=path,k=k:reports.ingest(k,p.read_bytes())
    for name,task in jobs.items():
        try:
            result=task()
            status=str(result) if result is not None else ('No new file' if name=='Delivery' else 'Done')
        except Exception as exc:status='Failed - '+type(exc).__name__
        market.put('jobs',name,dict(status=status))

def ready():
    return all(os.environ.get('DANCY_SMTP_'+k) for k in ('HOST','USER','PASSWORD'))

def digest():
    if not ready():return
    for pref in Item.objects.filter(kind='mail',name='digest'):
        if not pref.value.get('enabled'):continue
        sent=pref.value.get('sent',{})
        lines=[];pending={}
        for r in Item.objects.filter(owner=pref.owner,kind__in=['alert','holder','phrase']):
            history=r.value.get('history',[])
            if not history or not r.value.get('unread'):continue
            token=hashlib.sha256(str(history[0]).encode()).hexdigest()
            if sent.get(str(r.pk))==token:continue
            pending[str(r.pk)]=token
            lines.append(r.name+' - '+history[0]['stamp']+'\n'+', '.join(history[0]['results']))
        if not lines:continue
        try:
            env=os.environ
            user=env['DANCY_SMTP_USER']
            msg=EmailMessage()
            msg['From']=msg['To']=user
            msg['Subject']='DancY daily alerts'
            msg.set_content('\n\n'.join(lines))
            with smtplib.SMTP(env['DANCY_SMTP_HOST'],int(env.get('DANCY_SMTP_PORT','587')),timeout=20) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(user,env['DANCY_SMTP_PASSWORD'])
                server.send_message(msg)
            pref.value.update(sent={**sent,**pending},status='Sent')
        except Exception:pref.value['status']='Delivery failed. Check SMTP settings.'
        pref.save()

def fill(raw,values):
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src,zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as dst:
        if sum(z.file_size for z in src.infolist())>16000000 or 'xl/workbook.xml' not in src.namelist():raise ValueError('Use a small XLSX workbook')
        strings=[]
        def parse(data):
            if b'<!' in data or b'\x00' in data:raise ValueError('Unsupported XML')
            return ET.fromstring(data)
        if 'xl/sharedStrings.xml' in src.namelist():
            strings=[''.join(s.itertext()) for s in parse(src.read('xl/sharedStrings.xml'))]
        def cell(m):
            attr,body=m.groups()
            if '<f' in body:return m.group()
            if 't="s"' in attr:
                idx=re.search(r'<v>(\d+)</v>',body)
                if not idx:return m.group()
                key=strings[int(idx[1])]
            else:key=''.join(re.findall('<t[^>]*>([^<]*)</t>',body))
            if not key.startswith('DANCY:'):return m.group()
            field=key[6:]
            if field not in values:raise ValueError('Unknown field '+field)
            val=values[field]
            attr=re.sub(r' t="[^"]*"','',attr)
            if val is None:return '<c'+attr+'/>'
            if isinstance(val,(int,float)):return f'<c{attr}><v>{float(val)}</v></c>'
            return f'<c{attr} t="inlineStr"><is><t>{escape(str(val))}</t></is></c>'
        for name in src.namelist():
            data=src.read(name)
            if name.lower().endswith('.bin') or 'externalLinks' in name or b'macroEnabled' in data or (name.endswith('.rels') and b'External' in data):raise ValueError('Remove macros and external links')
            if re.fullmatch('xl/worksheets/sheet[0-9]+[.]xml',name):
                data=re.sub(r'<c([^>/]*?)>(.*?)</c>',cell,data.decode(),flags=re.S).encode()
                parse(data)
            dst.writestr(name,data)
    return out.getvalue()
