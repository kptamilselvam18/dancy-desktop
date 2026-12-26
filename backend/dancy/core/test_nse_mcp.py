from django.test import TestCase
from unittest.mock import patch
from . import nse_mcp as n,data,market
from .models import Company
from datetime import date
class MCPTests(TestCase):
    def test_quote(self):
        with patch.object(n.live,'read',return_value={'data':{'symbol':'ZZTEST','priceInfo':{'lastPrice':123,'previousClose':100}}}),patch.object(n.eod,'read',return_value={'high_52w':155,'low_52w':85}):
            result=data.get_quote('ZZTEST.NS')
            self.assertEqual(result['source'],'NSE MCP')
            self.assertEqual(result['change'],23)
            self.assertEqual(result['low_52w'],85)
        n.cache.delete_many(['nseprice:ZZTEST','nserange:ZZTEST'])
    def test_wrong_symbol(self):
        with patch.object(n.live,'read',return_value={'symbol':'ABC','lastPrice':200}):
            self.assertIsNone(n.quote('ZZOTHER'))
    def test_fallback(self):
        with patch.object(n.live,'read',return_value=None),patch.object(data,'cached',return_value={'price':10}):
            self.assertEqual(data.get_quote('ZZFALL.NS')['price'],10)
    def test_daily(self):
        Company.objects.create(symbol='ZZTEST',name='Test')
        with patch.object(n.eod,'read',return_value=[dict(symbol='ZZTEST',date='2026-12-23',close=123,volume=100,delivery_pct=42)]),patch.object(market.timezone,'localdate',return_value=date(2026,12,23)),patch.object(n.eod,'status'):
            self.assertEqual(market.fetch_nse(),1)
            self.assertEqual(market.records('bhav').get().value['ZZTEST'],[123,100,42])
    def test_handshake(self):
        s=n.Server('cmmkt')
        with patch.object(s,'rpc',side_effect=[{'protocolVersion':'2025-06-18'},None,{'tools':[dict(name='cm_get_stock_quote',inputSchema={'required':['symbol']})]},{'content':[dict(type='text',text='{"lastPrice":100}')]}]) as rpc:
            self.assertEqual(s.read(['cm_get_stock_quote'],{'symbol':'TCS'}),[{'lastPrice':100}])
            self.assertEqual(rpc.call_count,4)
        s.session.close()
