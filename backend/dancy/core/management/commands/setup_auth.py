"""Deployment helper: point django.contrib.sites at this deployment.

Run after `migrate` on every deploy (build + start). Idempotent. Google
credentials are read from the environment; this command never writes them to
the database, so rotating them is just an env-var change.
"""
from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Set the Site domain/name and report Google OAuth configuration'

    def handle(self, *args, **options):
        site, _ = Site.objects.get_or_create(pk=settings.SITE_ID)
        site.domain = settings.SITE_DOMAIN
        site.name = settings.SITE_NAME
        site.save()
        self.stdout.write(f'Site {site.pk}: {site.name} @ {site.domain}')

        if settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET:
            self.stdout.write(self.style.SUCCESS(
                'Google OAuth is configured (client ...%s).'
                % settings.GOOGLE_CLIENT_ID[-8:]))
            self.stdout.write(
                'Authorised redirect URI must include: '
                f'https://{settings.SITE_DOMAIN}/accounts/google/login/callback/')
        else:
            self.stdout.write(self.style.WARNING(
                'GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set - the '
                'Google button stays hidden and email/password login is used.'))
