from django.contrib.auth import views as auth_views
from django.urls import path

from . import api, views

from .research import research
from . import desk
from . import periods
from . import hub,financial,brief
from . import disclosure
urlpatterns = [
    path('coverage/',disclosure.overview),
    path('brief/<str:symbol>/',brief.feed),
    path('financials/<str:symbol>/',financial.detail),
    path('lab/',hub.lab),
    path('results/',periods.results),
    path('notebook/',periods.notebook),
    path('desk/insights/',desk.insights),
    path('desk/export/',desk.desk_book),
    path('desk/inbox/',desk.inbox),
    path('desk/',desk.desk),
    path('company/<str:symbol>/excel/',desk.company_excel),
    path('updates/',views.schedule,name='updates'),
    path('stocks/', views.stocks, name='stocks'),
    path('research/', research),
    path('healthz', views.healthz, name='healthz'),
    path('', views.home, name='home'),
    path('company/<str:symbol>/', views.company, name='company'),
    path('compare/', views.compare, name='compare'),
    path('screens/', views.screens, name='screens'),
    path('screen/raw/', views.screen, name='screen'),
    path('screens/preset/<slug:slug>/', views.screen, name='preset-screen'),
    path('screens/<int:pk>/', views.screen, name='saved-screen'),
    path('screens/save/', views.save_screen, name='save-screen'),
    path('screens/<int:pk>/delete/', views.delete_screen, name='delete-screen'),
    path('watchlist/', views.watchlist, name='watchlist'),
    path('explore/', views.explore, name='explore'),
    path('signup/', views.signup, name='signup'),
    path('login/', auth_views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    path('api/search/', api.search),
    path('api/auth/register/', api.auth_register),
    path('api/auth/login/', api.auth_login),
    path('api/auth/logout/', api.auth_logout),
    path('api/auth/csrf/', api.csrf_token),
    path('api/admin/refresh/', api.refresh_data),
    path('api/indices/', api.indices),
    path('api/metrics/', api.metrics_list),
    path('api/screen/progress/', api.screen_progress),
    path('api/screen/', api.screen_api),
    path('api/company/<str:symbol>/', api.summary),
    path('api/company/<str:symbol>/quote/', api.quote),
    path('api/company/<str:symbol>/financials/', api.financials),
    path('api/company/<str:symbol>/chart/', api.chart),
    path('api/company/<str:symbol>/documents/', api.documents),
    path('api/company/<str:symbol>/export.csv', api.export_csv, name='export-csv'),
    path('api/company/<str:symbol>/watch/', api.watchlist_toggle),
    path('api/company/<str:symbol>/note/', api.save_note),
]
