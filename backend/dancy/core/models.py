"""DancY data models.

Live data is fetched on demand and cached. `Snapshot` stores one row of
computed metrics per company so screens can filter the universe quickly.
"""
from django.contrib.auth.models import User
from django.db import models

from .metric_defs import METRICS


class Company(models.Model):
    symbol = models.CharField(max_length=32, unique=True)   # NSE symbol
    name = models.CharField(max_length=255)
    isin = models.CharField(max_length=16, blank=True)
    face_value = models.FloatField(null=True, blank=True)
    listing_date = models.DateField(null=True, blank=True)
    sector = models.CharField(max_length=120, blank=True)
    industry = models.CharField(max_length=160, blank=True)
    in_nifty500 = models.BooleanField(default=False)

    class Meta:
        ordering = ['symbol']
        verbose_name_plural = 'companies'

    def __str__(self):
        return f'{self.name} ({self.symbol})'

    @property
    def yahoo_symbol(self):
        return f'{self.symbol}.NS'


class Snapshot(models.Model):
    quarterly = models.JSONField(default=dict)
    company = models.OneToOneField(Company, on_delete=models.CASCADE,
                                   related_name='snapshot')
    updated_at = models.DateTimeField(auto_now=True)
    locals().update({k: models.FloatField(null=True, blank=True) for k in METRICS})

    def as_dict(self):
        return {k: getattr(self, k) for k in METRICS}


class Watchlist(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='watchlist')
    company = models.ForeignKey(Company, on_delete=models.CASCADE)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ['user', 'company']
        ordering = ['-added_at']


class SavedScreen(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True,
                             related_name='screens')
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    query = models.TextField()
    is_public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class Note(models.Model):
    """Private per-user notes on a company (like Screener's notes)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    company = models.ForeignKey(Company, on_delete=models.CASCADE)
    text = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ['user', 'company']

class ResearchItem(models.Model):
    owner = models.CharField(max_length=80,db_index=True)
    kind = models.CharField(max_length=24)
    name = models.CharField(max_length=100)
    value = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('owner','kind','name')]


class Statement(models.Model):
    company = models.OneToOneField(Company,on_delete=models.CASCADE,related_name='statement')
    tables = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)
