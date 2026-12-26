from django.test import TestCase,override_settings
from . import disclosure,market
from .models import Company
from unittest.mock import MagicMock,patch
@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class Disclosures(TestCase):
    def setUp(self):
        for s in ['AAA','BBB']:Company.objects.create(symbol=s,name=s)
    def test_extract(self):
        row=disclosure.extract(['Our top ten customers accounted for 36.4% of revenue. The company intends to expand manufacturing capacity.'],2026,'https://example.org/r.pdf')
        self.assertEqual(row['customers'][0]['share_pct'],36.4)
        self.assertEqual(len(row['plans']),1)
        market.put('annual_review','AAA',row)
        self.assertContains(self.client.get('/financials/AAA/'),'36.40%')
        self.assertNotContains(self.client.get('/financials/BBB/'),'36.40%')
        self.assertEqual(self.client.get('/coverage/?kind=plans').context['page'].paginator.count,1)
    def test_guard(self):
        s=MagicMock()
        s.get.return_value.json.return_value={'data':[dict(fileName='https://example.org/a.pdf',toYr=2026)]}
        with self.assertRaises(ValueError):disclosure.collect(s,'AAA')
    @patch('daily.status',return_value={'enabled':True})
    @patch('time.sleep')
    @patch('requests.Session')
    @patch('dancy.core.disclosure.collect',return_value=dict(status='No report listed'))
    def test_sweep(self,collect,*args):
        disclosure.sweep()
        disclosure.sweep()
        self.assertEqual(collect.call_count,2)
    @patch('daily.settings',return_value={'enabled':True})
    @patch('dancy.core.disclosure.time.sleep')
    @patch('dancy.core.brief.fetch_stories',return_value={'news':[]})
    def test_news_resume(self,fetch,*args):
        disclosure.news_sweep()
        disclosure.news_sweep()
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(self.client.get('/coverage/?kind=missing').context['page'].paginator.count,2)
        self.assertTrue(self.client.get('/coverage/?export=1').content.startswith(b'PK'))
    @patch('daily.settings',return_value={'enabled':True})
    @patch('dancy.core.filings.time.sleep')
    @patch('requests.Session')
    def test_bulk(self,session,*args):
        from . import filings
        from django.utils import timezone
        day=timezone.localdate()
        session.return_value.__enter__.return_value.get.return_value.json.return_value=[
            dict(symbol=s,desc='Presentation',an_dt=day.strftime('%d-%b-%Y')+' 10:00',attchmntFile='https://nsearchives.nseindia.in/corporate/'+s+'.pdf') for s in ('AAA','BBB','UNKNOWN')]
        self.assertEqual(filings.backfill(3),2)
        filings.backfill(3)
        self.assertEqual(len(filings.archive_panel('AAA')),1)
        self.assertEqual(filings.archive_panel('UNKNOWN'),[])
        r=self.client.get('/coverage/?kind=filings')
        self.assertEqual(r.context['counts'][3:], [0,2])
        r=self.client.get('/financials/AAA/')
        self.assertContains(r,'AAA.pdf')
        self.assertNotContains(r,'BBB.pdf')
    @patch('dancy.core.filings.time.sleep')
    @patch('dancy.core.disclosure.read_pdf')
    def test_evidence(self,read,*args):
        from . import filings
        url='https://nsearchives.nseindia.com/corporate/AAA.pdf'
        filings.store('AAA',[dict(symbol='AAA',date='2026-01-01',title='Investor presentation',source='NSE',category='Presentation',url=url)])
        read.return_value=disclosure.extract(['Our largest client represented 17% of sales. We plan to build a new plant.'],2026,url)
        filings.extract_updates('AAA',None)
        filings.extract_updates('AAA',None)
        self.assertEqual(read.call_count,1)
        self.assertContains(self.client.get('/financials/AAA/'),'17%')
        self.assertEqual(self.client.get('/coverage/').context['counts'][1:],[1,1,0,1])
    @patch('daily.settings',return_value={'enabled':True})
    @patch('dancy.core.filings.time.sleep')
    @patch('requests.Session')
    def test_integrated(self,session,*args):
        from . import filings
        session.return_value.__enter__.return_value.get.return_value.json.return_value=dict(data=[dict(symbol='AAA',broadcast_Date='12-Nov-2026 11:00',type='Financials',ixbrl='https://nsearchives.nseindia.com/corporate/ixbrl/A.html')],size=100,totalCount=1)
        self.assertEqual(filings.integrated(),1)
        self.assertEqual(len(filings.archive_panel('AAA')),1)
        self.assertEqual(self.client.get('/coverage/?kind=documents').context['page'].paginator.count,0)
    def test_queued_start(self):
        import daily,tempfile,threading
        from pathlib import Path
        events={k:threading.Event() for k in ('annual','news','filings')}
        with tempfile.TemporaryDirectory() as path,patch.multiple(daily,ROOT=Path(path),_active=False,_manual=False,_research_events=events),patch('threading.Thread.start') as start:
            daily.queue_all()
            daily.start()
            self.assertTrue(daily._manual)
            self.assertTrue(all(event.is_set() for event in events.values()))
            self.assertFalse((Path(path)/'update-all.json').exists())
            daily.start()
            self.assertEqual(start.call_count,4)
