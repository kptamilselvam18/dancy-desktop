"""Keep the Snapshot table (used by screens) in sync with live data."""
import logging

from .analysis import compute_metrics
from .data import get_info
from .metric_defs import METRICS
from .models import Snapshot

log = logging.getLogger('dancy')


def refresh_company(company, metrics=None):
    """Recompute and store metrics for one company. Returns the metrics dict."""
    ysym = company.yahoo_symbol
    if metrics is None:
        metrics = compute_metrics(ysym)
    if not metrics or all(metrics.get(k) is None for k in ('current_price','sales','net_profit')):
        return None
    # Keep the last good financials if a provider only returns a quote.
    if metrics.get('sales') is None and metrics.get('net_profit') is None:
        if Snapshot.objects.filter(company=company).exclude(sales=None,net_profit=None).exists():
            return None
    if metrics.get('current_price') is None:
        metrics={k:v for k,v in metrics.items() if v is not None}
        if Snapshot.objects.filter(company=company,current_price__isnull=False).exists():
            return None
    info = get_info(ysym) or {}
    changed = False
    if info.get('sector') and not company.sector:
        company.sector = info['sector']; changed = True
    if info.get('industry') and company.industry != info['industry']:
        company.industry = info['industry']; changed = True
    if changed:
        company.save(update_fields=['sector', 'industry'])
    Snapshot.objects.update_or_create(
        company=company, defaults={k: metrics.get(k) for k in METRICS})
    from .periods import metrics as quarter_metrics
    from .models import Statement
    stored=Statement.objects.filter(company=company).values_list('tables',flat=True).first()
    if stored:
        Snapshot.objects.filter(company=company).update(quarterly=quarter_metrics(stored.get('quarters')))
    return metrics
