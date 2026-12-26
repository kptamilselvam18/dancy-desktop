"""Fetch live data for the universe and store screening metrics.

  manage.py refresh_snapshots              # Nifty 500 (default)
  manage.py refresh_snapshots --all        # every NSE stock (slow)
  manage.py refresh_snapshots TCS INFY     # specific symbols
  manage.py refresh_snapshots --loop 30    # repeat every 30 minutes
"""
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from dancy.core.models import Company
from dancy.core.snapshots import refresh_company


def _one(company):
    close_old_connections()
    try:
        return company.symbol, refresh_company(company) is not None
    except Exception as exc:  # keep going on per-stock failures
        return company.symbol, exc


class Command(BaseCommand):
    help = 'Refresh screening snapshot metrics from live market data'

    def add_arguments(self, parser):
        parser.add_argument('symbols', nargs='*')
        parser.add_argument('--all', action='store_true')
        parser.add_argument('--workers', type=int, default=4)
        parser.add_argument('--loop', type=int, default=0, help='minutes between runs')

    def handle(self, *args, **o):
        while True:
            self.run_once(o)
            if not o['loop']:
                break
            time.sleep(o['loop'] * 60)

    def run_once(self, o):
        qs = Company.objects.all()
        if o['symbols']:
            qs = qs.filter(symbol__in=[s.upper() for s in o['symbols']])
        elif not o['all']:
            qs = qs.filter(in_nifty500=True)
        # Resume partial runs with unprocessed companies first.
        from django.db.models import F
        companies = list(qs.order_by(F('snapshot__updated_at').asc(nulls_first=True),'symbol'))
        ok, start = 0, time.time()
        with ThreadPoolExecutor(max_workers=o['workers']) as pool:
            futures = [pool.submit(_one, c) for c in companies]
            for i, f in enumerate(as_completed(futures), 1):
                sym, res = f.result()
                if res is True:
                    ok += 1
                elif res is not False:
                    self.stderr.write(f'  {sym}: {res}')
                if i % 25 == 0 or i == len(companies):
                    self.stdout.write(f'  {i}/{len(companies)} done ({ok} ok, '
                                      f'{time.time() - start:.0f}s)')
        self.stdout.write(self.style.SUCCESS(f'Refreshed {ok}/{len(companies)} companies'))
