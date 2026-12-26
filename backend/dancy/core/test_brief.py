from django.test import TestCase,override_settings
from unittest.mock import patch
from . import reports,brief
from .models import Company
@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class BriefTests(TestCase):
    def setUp(self):Company.objects.create(symbol='TEST',name='Example')
    def test_sample(self):
        r=self.client.get('/financials/ABSMARINE/')
        self.assertContains(r,'IndianOil LNG')
        self.assertEqual(r.context['brief']['score'],81.8)
        self.assertIsNone(brief.score(dict(roe=23))['score'])
    def test_data(self):
        for kind,line in [('customers','2026-03-31,TEST,Acme,23.5,Standalone,Report,https://example.org/a'),('plans','2026-03-31,TEST,New plant,FY28,Call,https://example.org/b')]:
            reports.ingest(kind,(reports.HEADERS[kind]+'\n'+line).encode())
        for path in ['/financials/TEST/','/company/TEST/']:
            r=self.client.get(path)
            self.assertContains(r,'23.50%')
            self.assertContains(r,'New plant')
        with self.assertRaises(ValueError):reports.ingest('customers',(reports.HEADERS['customers']+'\n2026-03-31,TEST,X,101,Standalone,Report,https://example.org/a').encode())
    @patch('dancy.core.data.cached',return_value=[('03-Dec-2026 10:10','Expansion','New plant','https://example.org/a')])
    @patch('dancy.core.data.get_news',return_value=[dict(title='Bad',url='javascript:alert(1)',date='',source='')])
    def test_feed(self,*args):
        result=self.client.get('/brief/TEST/').json()
        self.assertEqual(len(result['news']),1)
        self.assertEqual(result['signals'][0]['date'],'2026-12-03')

    def test_fifteen(self):
        self.assertEqual(len(set(k for k,*rest in brief.RULES)),15)
        sample=dict(roe=15,roce=15,opm=12,npm=8,sales_growth_3y=10,profit_growth_3y=10,debt_to_equity=1,free_cash_flow=1,sales_growth=10,profit_growth=10,current_ratio=1.5,eps=1,pe=30,pb=5,ev_ebitda=15)
        self.assertEqual(brief.score(sample)['score'],100)
        self.assertEqual(brief.score(dict(sample,pe=-1))['score'],93.3)
        self.assertIsNone(brief.score(dict(list(sample.items())[:9]))['score'])
    def test_new_patterns(self):
        from .disclosure import extract
        result=extract(['22% of revenue came from our top five clients. Our major customers include Example Limited. We expect to build a new plant.'],2026,'https://example.org')
        self.assertEqual(result['customers'][0]['share_pct'],22)
        self.assertIsNone(result['customers'][1]['share_pct'])
        self.assertEqual(len(result['plans']),1)
    @patch('requests.get')
    def test_headlines(self,get):
        get.return_value.content=b'<rss><channel><item><title>Example order</title><link>https://news.google.com/rss/articles/abc</link><pubDate>Mon, 12 Oct 2026 12:00:00 GMT</pubDate></item></channel></rss>'
        with patch.object(brief.data,'cached',side_effect=lambda k,t,fn:fn()):
            self.assertEqual(brief.headlines('TEST')[0][2],'2026-10-12')
    def test_score_filters(self):
        from .models import Snapshot
        Snapshot.objects.create(company=Company.objects.get(symbol='TEST'),**{k:1 for k,*_ in brief.RULES})
        self.assertEqual(self.client.get('/coverage/?kind=full').context['page'].paginator.count,1)
        self.assertEqual(self.client.get('/coverage/?kind=partial').context['page'].paginator.count,0)
