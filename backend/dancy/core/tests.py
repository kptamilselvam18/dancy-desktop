from django.contrib.auth.models import User
from django.test import TestCase

from .models import Company, Snapshot


class ApiTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(symbol='TEST', name='Test Industries')
        Snapshot.objects.create(company=self.company, market_cap=100, pe=12,
                                current_price=50, profit_growth=15)

    def test_priority_price(self):
        from unittest.mock import patch
        from . import data
        with patch('dancy.core.nse_mcp.quote',return_value={'price':51}) as quote, patch('dancy.core.nse_mcp.range52') as extra:
            response=self.client.get('/api/company/TEST/quote/?priority=1')
            self.assertEqual(response.json()['quote']['price'],51)
            quote.assert_called_once_with('TEST',refresh=True)
            extra.assert_not_called()
            self.assertFalse(getattr(data._local,'fresh',False))

    def test_last_page_holds_priority(self):
        from unittest.mock import patch
        from . import coverage
        from threading import Event,Thread
        with patch.object(coverage,'enabled',True):
            first=coverage.prioritize()
            latest=coverage.prioritize()
            done=Event()
            worker=Thread(target=lambda:(coverage.yield_to_page(),done.set()),daemon=True)
            worker.start()
            try:
                coverage.release(first)
                self.assertFalse(done.wait(.1))
            finally:
                coverage.release(latest)
            self.assertTrue(done.wait(2))

    def test_search_and_screen(self):
        self.assertEqual(self.client.get('/api/search/?q=TEST').json()['results'][0]['symbol'], 'TEST')
        response = self.client.get('/api/screen/?q=pe%20%3C%2020')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)

    def test_json_auth_register_login_logout(self):
        response = self.client.post('/api/auth/register/', {'username': 'tester', 'password': 'strong-pass-1'},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        self.client.post('/api/auth/logout/')
        response = self.client.post('/api/auth/login/', {'username': 'tester', 'password': 'strong-pass-1'},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200)

    def test_watchlist_requires_authentication(self):
        self.assertEqual(self.client.post('/api/company/TEST/watch/').status_code, 302)
        user = User.objects.create_user('u', password='strong-pass-1')
        self.client.force_login(user)
        response = self.client.post('/api/company/TEST/watch/')
        self.assertEqual(response.json(), {'watching': True})

from django.test import override_settings

@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class UniverseTests(TestCase):
    def test_main_and_sme(self):
        from unittest.mock import patch
        from django.core.management import call_command
        with patch('dancy.core.management.commands.sync_companies.fetch_csv',side_effect=[
            [{'SYMBOL':'MAIN','NAME OF COMPANY':'Main Ltd','SERIES':'EQ'}],
            [{'Symbol':'SMALL','Company Name':'Small Ltd','Series':'SM'}],
            [{'Symbol':'MAIN','Industry':'Tech'}]]):
            call_command('sync_companies')
        Snapshot.objects.create(company=Company.objects.get(symbol='MAIN'),current_price=10)
        self.assertContains(self.client.get('/stocks/'),'Small Ltd')
        self.assertNotContains(self.client.get('/stocks/?status=missing'),'Main Ltd')
        self.assertContains(self.client.get('/stocks/?status=ready'),'Main Ltd')
        with patch('dancy.core.management.commands.refresh_snapshots._one',side_effect=lambda c:(c.symbol,True)) as run:
            call_command('refresh_snapshots','--all','--workers','1')
            self.assertEqual([a.args[0].symbol for a in run.call_args_list],['SMALL','MAIN'])

    def test_full_screen(self):
        c=Company.objects.create(symbol='EXAMPLE',name='Example')
        Snapshot.objects.create(company=c,pe=10)
        Company.objects.bulk_create([Company(symbol=f'X{i}',name=f'Additional {i}') for i in range(510)])
        data=self.client.get('/api/screen/',{'q':'NOT pe > 20','group':'all'}).json()
        self.assertEqual(len(data['results']),511)
        self.assertEqual(data['coverage']['matches'],1)
        self.assertEqual(data['coverage']['unknown'],510)
        self.assertContains(self.client.get('/screen/raw/',{'q':'pe < 20','group':'unknown'}),'Additional 0')
        self.assertEqual(self.client.get('/api/screen/',{'q':'pe < 20 OR roe > 5'}).json()['count'],1)
        self.assertEqual(self.client.get('/api/screen/',{'q':'pe < 20 AND roe > 5'}).json()['count'],0)
        self.assertEqual(self.client.get('/api/screen/',{'q':'1 = 1'}).json()['count'],511)

    def test_background(self):
        from unittest.mock import patch
        from . import coverage
        c=Company.objects.create(symbol='NEW',name='New')
        with patch.object(coverage,'enabled',True), patch.object(coverage,'_attempts',{}), patch('socket.getaddrinfo',return_value=[]), patch('dancy.core.management.commands.refresh_snapshots._one',return_value=('NEW',True)), patch('threading.Thread.start'):
            coverage.schedule([c.pk])
            coverage.schedule([c.pk])
            self.assertEqual(coverage.status()['queued'],1)
            coverage._work()
            self.assertEqual(coverage.status()['updated'],1)

class DailyTests(TestCase):
    def test_schedule(self):
        import daily
        t=daily.datetime(2026,12,25,19,tzinfo=daily.IST)
        previous={'slot':'2026-12-24','status':'complete'}
        self.assertFalse(daily.due(t-daily.timedelta(seconds=1),previous))
        self.assertTrue(daily.due(t,previous))
        self.assertTrue(daily.due(t+daily.timedelta(hours=12),previous))
        failed={'slot':daily.slot(t),'status':'failed','retry':t.timestamp()+3600}
        self.assertFalse(daily.due(t,failed))
        self.assertTrue(daily.due(t+daily.timedelta(hours=1),failed))

    def test_one_run(self):
        import daily, tempfile, os
        from pathlib import Path
        from unittest.mock import patch
        Company.objects.create(symbol='TEST1',name='One')
        Company.objects.create(symbol='TEST2',name='Two')
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ), patch.multiple(daily,ROOT=Path(d),STATE=Path(d)/'status.json',LOG=Path(d)/'test.log'), patch('socket.getaddrinfo',return_value=[]), patch('django.core.management.call_command'), patch('dancy.core.management.commands.refresh_snapshots._one',return_value=('test',True)) as one:
            self.assertEqual(daily.refresh(),0)
            self.assertEqual(daily.read()['updated'],2)
            self.assertEqual(daily.refresh(),0)
            self.assertEqual(one.call_count,2)
            with patch('socket.getaddrinfo',side_effect=OSError):
                self.assertEqual(daily.refresh(True),1)
                self.assertEqual(daily.read()['status'],'failed')

@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class InAppScheduleTests(TestCase):
    def test_controls(self):
        import daily, tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch.multiple(daily,CONFIG=Path(d)/'schedule.json',STATE=Path(d)/'status.json',_active=True,_manual=False),patch.object(daily,'refresh') as job:
            self.assertContains(self.client.get('/'),'Save schedule')
            self.client.post('/updates/',{'action':'save','at':'20:15'})
            self.assertEqual(self.client.get('/updates/').json()['next'],'Paused')
            daily.tick()
            job.assert_not_called()
            self.client.post('/updates/',{'action':'run'})
            daily.tick()
            job.assert_called_once_with(True)
            job.reset_mock()
            self.client.post('/updates/',{'action':'save','at':'20:15','enabled':'on'})
            self.assertEqual(daily.settings(),dict(enabled=True,at='20:15'))
            t=daily.datetime(2026,12,25,20,14,tzinfo=daily.IST)
            daily.store(daily.STATE,dict(status='complete',slot='2026-12-24'))
            with patch.object(daily,'now',return_value=t):
                daily.tick()
                job.assert_not_called()
            with patch.object(daily,'now',return_value=t+daily.timedelta(hours=2)):
                daily.tick()
                job.assert_called_once_with(False)
            self.assertEqual(self.client.post('/updates/',{'action':'run'},REMOTE_ADDR='192.0.2.1').status_code,403)

@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class DeskTests(TestCase):
    def setUp(self):
        c=Company.objects.create(symbol='TCS',name='Test Ltd',industry='Tech')
        Snapshot.objects.create(company=c,market_cap=100,pe=10,roe=20,free_cash_flow=8)
        Company.objects.create(symbol='OTHER',name='Other')
    def test_desk(self):
        from .desk import Item,evaluate
        from io import BytesIO
        from zipfile import ZipFile
        from xml.etree import ElementTree
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        for kind,name,expr in [('ratio','cash_yield','100 * (free_cash_flow / market_cap)'),('list','My tech','TCS')]:
            self.client.post('/desk/',dict(kind=kind,name=name,expr=expr))
        self.client.post('/desk/',dict(kind='columns',cols=['pe','cash_yield']))
        lid=Item.objects.get(kind='list').pk
        self.assertContains(self.client.get('/desk/'),'My tech')
        for path in ['/','/company/TCS/','/screens/','/compare/?peers=TCS','/screen/raw/?q=pe%3C20']:
            self.assertEqual(self.client.get(path).status_code,200)
        self.assertContains(self.client.get('/screen/raw/',{'q':'cash_yield > 5','list':lid}),'Test Ltd')
        self.assertEqual(self.client.get('/api/screen/',{'q':'cash_yield > 5%','industry':'Tech'}).json()['results'][0]['cash_yield'],8)
        f=SimpleUploadedFile('data.csv',b'period,segment,revenue,profit\n2025,IT,100,20')
        self.client.post('/desk/',dict(kind='segments',symbol='TCS',file=f))
        self.assertContains(self.client.get('/company/TCS/'),'Imported segment')
        with patch('dancy.core.data.get_financials',return_value={}):
            for path in ['/company/TCS/excel/','/compare/?s=TCS&export=xlsx','/screen/raw/?q=pe%3C20&export=xlsx']:
                book=ZipFile(BytesIO(self.client.get(path).content))
                for name in book.namelist(): ElementTree.fromstring(book.read(name))
        rule=Item.objects.create(kind='alert',owner='desktop',name='cheap',value={'symbol':'','expr':'pe < 20'})
        evaluate(rule)
        evaluate(rule)
        self.assertEqual(rule.value['history'],[dict(stamp=rule.value['history'][0]['stamp'],results=['TCS'])])
        self.client.force_login(User.objects.create_user('other'))
        self.assertNotContains(self.client.get('/desk/'),'My tech')
    def test_history_reports_alerts(self):
        from .desk import Item,evaluate
        from django.core.files.uploadedfile import SimpleUploadedFile as F
        from unittest.mock import patch
        for kind,content in [('person',b'date,symbol,shares\n2025-06-30,TCS,5\n2025-09-30,TCS,6'),('product',b'date,product,value\n2025-01-01,Rice,12')]:
            self.client.post('/desk/',dict(kind=kind,name='Sample',file=F('data.csv',content)))
        self.assertContains(self.client.get('/desk/?q=Rice'),'Rice')
        self.assertAlmostEqual(Item.objects.get(kind='person').value['rows'][0][4],20)
        r=self.client.post('/research/?tab=reports',dict(question='revenue',report=[F('a.txt',b'revenue grew'),F('b.txt',b'revenue fell')]))
        self.assertContains(r,'a.txt')
        self.assertContains(r,'b.txt')
        for kind,fn,x in [('phrase','filings',[('today','Orders','details','')]),('holder','named_holders',[('Orders Ltd','today',500)])]:
            rule=Item.objects.create(owner='desktop',kind=kind,name='Tracker',value={'symbol':'TCS','expr':'Orders'})
            with patch('dancy.core.research.'+fn,return_value=x):
                evaluate(rule)
                self.assertTrue(rule.value['unread'])
        self.assertContains(self.client.get('/desk/'),'Tracker')
        self.assertEqual(self.client.get('/api/screen/',dict(q='fcf_yield_pct > 5')).json()['count'],1)

    def test_saved_screen_and_insights(self):
        self.client.post('/desk/',dict(kind='screen',name='Technology',expr='pe < 20',industry='Tech'))
        self.assertContains(self.client.get('/desk/'),'Technology')
        self.assertContains(self.client.get('/desk/insights/?q=Tech'),'Test Ltd')
        self.assertTrue(self.client.get('/desk/export/').content.startswith(b'PK'))

    def test_backoff_and_resume(self):
        import daily,tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch.multiple(daily,ROOT=Path(d),CONFIG=Path(d)/'config.json',STATE=Path(d)/'state.json',LOG=Path(d)/'test.log'),patch('socket.getaddrinfo',return_value=[]),patch('django.core.management.call_command'),patch('daily.fetch',side_effect=lambda c:(c.symbol,c.symbol=='TCS')) as fetch:
            with patch('dancy.core.data.limited',side_effect=[0,3600]):
                self.assertEqual(daily.refresh(),1)
            self.assertEqual(daily.read()['finished'],['TCS'])
            fetch.reset_mock()
            with patch('dancy.core.data.limited',return_value=0):
                self.assertEqual(daily.refresh(True),0)
            self.assertEqual([call.args[0].symbol for call in fetch.call_args_list],['OTHER'])
            self.assertEqual(daily.read()['status'],'partial')
            self.assertEqual(daily.read()['skipped'],['OTHER'])
            self.assertEqual(daily.read()['finished'],['TCS'])

    def test_period_archive(self):
        from .periods import archive,metrics
        t=dict(periods=['Jun 2025','Mar 2026','Jun 2026'],rows=[dict(name='Sales',kind='num',values=[100,120,150]),dict(name='Net Profit',kind='num',values=[-2,None,10])])
        archive('TCS',{'quarters':t})
        m=metrics(t)
        self.assertEqual((m['sales_yoy_pct'],m['sales_qoq_pct']),(50,25))
        self.assertIsNone(m['profit_yoy_pct'])
        self.assertIsNone(m['profit_qoq_pct'])
        self.assertTrue(archive('TCS',{})['quarters'])
        self.assertContains(self.client.get('/results/'),'TCS')
        self.assertEqual(self.client.get('/api/screen/',dict(q='sales_yoy_pct > 20')).json()['count'],1)
        self.assertTrue(self.client.get('/results/?export=xlsx').content.startswith(b'PK'))
        self.client.post('/notebook/',dict(symbol='TCS',body='Test quarterly notes'))
        self.assertContains(self.client.get('/notebook/?q=quarterly'),'Test quarterly notes')
