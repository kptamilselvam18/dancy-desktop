from django.test import TestCase,override_settings
from unittest.mock import patch
from . import automation,market,reports,checklist
from .models import Company,ResearchItem as Item
import io,zipfile,os

@override_settings(STORAGES={'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class LabTests(TestCase):
    def setUp(self):
        Company.objects.create(symbol='XYZ',name='Test')
    def test_prices(self):
        reports.ingest('bhav',b'date,symbol,close,volume,delivery_pct\n2026-01-02,XYZ,23,100,35')
        self.assertEqual(market.universe()['XYZ']['delivery_1d'],35)
        self.assertEqual(market.technical([[str(i+1000),i+1,10,None] for i in range(253)])['return_252d'],25200)
    def test_reports(self):
        reports.ingest('ownership',(reports.HEADERS['ownership']+'\n2025-12-31,XYZ,50,10,12,0,28,200,test\n2026-03-31,XYZ,51,9,12,0,28,201,test').encode())
        self.assertEqual(reports.holdings()['XYZ']['fii_change'],-1)
        with self.assertRaises(ValueError):reports.cleanlink('javascript:bad')
    def test_score(self):
        url='/lab/?tab=score&symbol=XYZ'
        self.assertEqual(self.client.get(url).context['known'],0)
        self.client.post(url,{'action':'evidence','0':'yes','3':'no'})
        ctx=self.client.get(url).context
        self.assertEqual((ctx['yes'],ctx['known']),(1,2))
        self.assertEqual(len(ctx['manual'])+len(ctx['checks']),50)
    def test_excel(self):
        raw=self.client.get('/lab/?tab=auto&sample=1').content
        out=automation.fill(raw,dict(symbol='XYZ',name='A & B',pe=12,rs_rank=None,delivery_5d=None,fii_pct=None))
        with zipfile.ZipFile(io.BytesIO(out)) as f:
            xml=f.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'A &amp; B',xml)
            self.assertNotIn(b'DANCY:',xml)
    @patch.dict(os.environ,DANCY_SMTP_HOST='example.invalid',DANCY_SMTP_USER='a@example.invalid',DANCY_SMTP_PASSWORD='fake')
    @patch('smtplib.SMTP')
    def test_mail(self,smtp):
        Item.objects.create(owner='desktop',kind='alert',name='test',value=dict(unread=True,history=[dict(stamp='today',results=['XYZ'])]))
        automation.digest()
        smtp.assert_not_called()
        Item.objects.create(owner='desktop',kind='mail',name='digest',value=dict(enabled=True))
        automation.digest()
        automation.digest()
        smtp.return_value.__enter__.return_value.send_message.assert_called_once()
