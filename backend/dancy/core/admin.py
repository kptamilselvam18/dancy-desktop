from django.contrib import admin

from .models import Company, Note, SavedScreen, Snapshot, Watchlist


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ['symbol', 'name', 'sector', 'industry', 'in_nifty500']
    list_filter = ['in_nifty500', 'sector']
    search_fields = ['symbol', 'name', 'isin']


@admin.register(Snapshot)
class SnapshotAdmin(admin.ModelAdmin):
    list_display = ['company', 'current_price', 'market_cap', 'pe', 'roe', 'updated_at']
    search_fields = ['company__symbol']


@admin.register(SavedScreen)
class SavedScreenAdmin(admin.ModelAdmin):
    list_display = ['name', 'user', 'is_public', 'created_at']


admin.site.register(Watchlist)
admin.site.register(Note)
