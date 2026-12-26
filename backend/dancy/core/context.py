from django.conf import settings

from .metric_defs import METRICS


def metrics(request):
    from .desk import owner,ratios,items
    extra=ratios(owner(request))
    return {
        'unread':items(request).filter(value__unread=True).count(),
        'metric_list': {**METRICS,**{k:(k,'') for k in extra}}.items(),
        'google_login_available': bool(settings.GOOGLE_CLIENT_ID and
                                       settings.GOOGLE_CLIENT_SECRET),
        'site_name': settings.SITE_NAME,
    }
