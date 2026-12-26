from django.test import TestCase,override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from . import financial
from .models import Company

@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class FinancialTests(TestCase):
    url='/financials/ABSMARINE/'
    def test_reference(self):
        r=self.client.get(self.url)
        self.assertContains(r,'1,00,000')
        self.assertEqual(r.context['median'][10],'82.5')
        self.assertEqual(len(r.context['peers']),7)
        self.assertContains(r,'Sep 2026')
        self.assertNotContains(self.client.get(self.url+'?basis=standalone'),'Sep 2026')
    def test_import(self):
        raw=financial.HEADER+'\nstandalone,half,Sep 2026,Sales,132.5,Annual report,https://example.org/data.pdf'
        self.client.post(self.url,{'file':SimpleUploadedFile('a.csv',raw.encode())})
        r=self.client.get(self.url+'?basis=standalone')
        self.assertContains(r,'132.5')
        self.assertContains(r,'https://example.org/data.pdf')
        self.assertNotContains(self.client.get(self.url),'132.5')
        with self.assertRaises(ValueError):financial.load_csv(raw.replace('https://','javascript:').encode(),{})
    def test_peers(self):
        Company.objects.create(symbol='XYZ',name='Example')
        r=self.client.get(self.url+'?add=XYZ')
        self.assertEqual(len(r.context['peers']),8)
        self.assertEqual(r.context['core'],3)
        self.assertNotContains(self.client.get('/financials/XYZ/'),'ABS Marine')
    def test_shared_views(self):
        self.assertNotContains(self.client.get('/'),'ABS Marine')
        for symbol in ('XYZ','ABC'):
            Company.objects.create(symbol=symbol,name=symbol)
            r=self.client.get('/financials/'+symbol+'/')
            self.assertContains(r,'Half yearly results')
            self.assertContains(r,'Market cap')
            self.assertNotContains(r,'Owned fleet')
            self.assertEqual(len(r.context['tiles']),4)
    def test_half_year(self):
        table=dict(periods=['Mar 2025','Jun 2025','Sep 2025','Mar 2026'],rows=[dict(name='Sales',values=[100,100,200,100]),dict(name='Operating Profit',values=[2,10,50,2])])
        h=financial.half_year(table)
        self.assertEqual(h['periods'],['Sep 2025'])
        self.assertEqual(h['rows'][-1]['values'],[20])
