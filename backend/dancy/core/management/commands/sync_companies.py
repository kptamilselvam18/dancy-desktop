"""Load all NSE-listed equities from NSE's public archive CSVs."""
import csv
import io
from datetime import datetime

import requests
from django.core.management.base import BaseCommand, CommandError
SME = 'https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv'
from django.db import transaction

from dancy.core.models import Company

EQUITY_URLS = (
    'https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv',
    'https://www.nseindia.com/api/equity-master',
)
NIFTY500 = 'https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv'
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) DancY/1.0',
      'Accept': 'text/csv,application/json,text/plain,*/*', 'Referer': 'https://www.nseindia.com/'}


def fetch_csv(urls):
    if isinstance(urls, str):
        urls = (urls,)
    last = None
    for url in urls:
        try:
            r = requests.get(url, headers=UA, timeout=30)
            r.raise_for_status()
            # The current NSE API returns JSON; the archive returns CSV.
            if 'json' in r.headers.get('content-type', '') or r.text.lstrip().startswith('{'):
                data = r.json()
                rows = data.get('data', data) if isinstance(data, dict) else data
                return [{str(k).strip(): str(v or '').strip() for k, v in row.items()} for row in rows]
            rows = csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')))
            return [{(k or '').strip(): (v or '').strip() for k, v in row.items()} for row in rows]
        except requests.RequestException as exc:
            last = exc
    raise last


class Command(BaseCommand):
    help = 'Download the NSE equity list (+ Nifty 500 industries) into Company'

    def handle(self, *args, **opts):
        equities = []
        for label,url in [('Main board',EQUITY_URLS),('SME',SME)]:
            try:
                rows=fetch_csv(url)
                accepted=[]
                for row in rows:
                    r={' '.join(k.upper().split()):v for k,v in row.items()}
                    r['NAME OF COMPANY']=r.get('NAME OF COMPANY') or r.get('COMPANY NAME') or r.get('NAME')
                    if not r.get('SYMBOL') or not r['NAME OF COMPANY']:
                        continue
                    r['SERIES']=r.get('SERIES') or ('SM' if label=='SME' else '')
                    if r['SERIES'] in ('EQ','BE','BZ','SM','ST','SZ'):
                        accepted.append(r)
                if not accepted:
                    raise ValueError('No recognised equity rows')
                self.stdout.write(f'{label}: {len(accepted)} rows')
                equities.extend(accepted)
            except (requests.RequestException,ValueError,TypeError,AttributeError,KeyError) as e:
                self.partial = True
                self.stderr.write(f'{label} unavailable. Keeping saved listings. {e}')
        if not equities:
            raise CommandError('No NSE lists downloaded. Existing listings retained.')
        try:
            n500={r['Symbol']:r for r in fetch_csv(NIFTY500) if r.get('Symbol')}
            if not n500:
                raise ValueError('No index data')
        except (requests.RequestException,ValueError,TypeError,AttributeError,KeyError):
            self.partial = True
            n500=dict.fromkeys(Company.objects.filter(in_nifty500=True).values_list('symbol',flat=True),{})
            self.stderr.write('Using saved Nifty 500 membership.')
        created = 0
        with transaction.atomic():
            for r in equities:
                sym = r['SYMBOL']
                try:
                    listed = datetime.strptime(r.get('DATE OF LISTING', ''), '%d-%b-%Y').date()
                except ValueError:
                    listed = None
                try:
                    fv = float(r.get('FACE VALUE') or 0) or None
                except ValueError:
                    fv = None
                defaults = {'name': r['NAME OF COMPANY'], 'isin': r.get('ISIN NUMBER', ''),
                            'face_value': fv, 'listing_date': listed,
                            'in_nifty500': sym in n500}
                if n500.get(sym,{}).get('Industry'):
                    defaults['sector'] = n500[sym].get('Industry', '')
                _, was_created = Company.objects.update_or_create(symbol=sym, defaults=defaults)
                created += was_created
        self.stdout.write(self.style.SUCCESS(
            f'{Company.objects.count()} companies ({created} new, '
            f'{len(n500)} in Nifty 500)'))
