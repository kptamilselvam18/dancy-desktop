"""DancY settings."""
import os
from pathlib import Path
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get('DANCY_DATA_DIR') or BASE_DIR)
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _env_list(name, default=''):
    return [item.strip() for item in os.environ.get(name, default).split(',') if item.strip()]


def _env_flag(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'dev-secret-key-DO-NOT-USE-IN-PROD')
DEBUG = _env_flag('DJANGO_DEBUG', True)
ALLOWED_HOSTS = _env_list('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1,0.0.0.0')

# Hosts that do not export their own domain (Northflank, Fly, a VPS) set
# DANCY_PUBLIC_HOST so a fresh deployment is trusted before ALLOWED_HOSTS is
# configured by hand. Accepts a bare host or a full URL.
PUBLIC_HOST = os.environ.get('DANCY_PUBLIC_HOST', '').strip().rstrip('/')
if '://' in PUBLIC_HOST:
    PUBLIC_HOST = PUBLIC_HOST.split('://', 1)[1]
if PUBLIC_HOST and PUBLIC_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(PUBLIC_HOST)

CSRF_TRUSTED_ORIGINS = _env_list('DJANGO_CSRF_TRUSTED_ORIGINS')
if PUBLIC_HOST:
    CSRF_TRUSTED_ORIGINS.append(f'https://{PUBLIC_HOST}')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    'dancy.core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'dancy.urls'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'dancy.core.context.metrics',
    ]},
}]

WSGI_APPLICATION = 'dancy.wsgi.application'

DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
if DATABASE_URL:
    # Supabase (or any PgBouncer/Supavisor) transaction pooler runs on 6543:
    # it cannot hold session state, so disable persistent connections and
    # server-side cursors. Use a direct or session-pooler URL otherwise.
    _pooler = ':6543' in DATABASE_URL
    DATABASES = {'default': dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=int(os.environ.get(
            'DB_CONN_MAX_AGE', 0 if _pooler else 600)),
        ssl_require=not DEBUG)}
    if _pooler:
        DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
else:
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATA_DIR / 'db.sqlite3',
        'OPTIONS': {'timeout': 30,'transaction_mode':'IMMEDIATE'},
    }}

# File cache so live data survives restarts and is shared by the refresh job.
CACHES = {'default': {
    'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
    'LOCATION': DATA_DIR / '.cache',
    'TIMEOUT': 3600,
    'OPTIONS': {'MAX_ENTRIES': 20000},
}}

# Cache lifetimes (seconds) for live data
QUOTE_TTL = int(os.environ.get('QUOTE_TTL', 60))          # price / quote
FUNDAMENTALS_TTL = int(os.environ.get('FUNDAMENTALS_TTL', 6 * 3600))
HISTORY_TTL = int(os.environ.get('HISTORY_TTL', 15 * 60))

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

# --- Accounts and Google sign-in ------------------------------------------
# Google credentials come from the deployment environment only. Never commit
# them. The OAuth client must list <origin>/accounts/google/login/callback/
# as an authorised redirect URI.
SITE_ID = 1
SITE_NAME = os.environ.get('DANCY_SITE_NAME', 'DancY')
SITE_DOMAIN = (os.environ.get('DANCY_SITE_DOMAIN') or PUBLIC_HOST
               or (ALLOWED_HOSTS[0] if ALLOWED_HOSTS else 'localhost')).strip()

GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '').strip()
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '').strip()

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

ACCOUNT_ADAPTER = 'dancy.core.adapters.AccountAdapter'
SOCIALACCOUNT_ADAPTER = 'dancy.core.adapters.SocialAccountAdapter'

ACCOUNT_LOGIN_METHODS = {'email', 'username'}
ACCOUNT_SIGNUP_FIELDS = ['email*', 'username*', 'password1*', 'password2*']
ACCOUNT_EMAIL_VERIFICATION = 'optional'
ACCOUNT_UNIQUE_EMAIL = True

SOCIALACCOUNT_AUTO_SIGNUP = True
# The login buttons are plain links, so send the browser straight to Google
# instead of showing allauth's intermediate confirmation page.
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_QUERY_EMAIL = True
# Google verifies the address, so an existing local account with the same
# email can be linked instead of failing with "email already in use".
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'SCOPE': ['openid', 'profile', 'email'],
        'AUTH_PARAMS': {'access_type': 'online'},
        'OAUTH_PKCE_ENABLED': True,
        'APP': {
            'client_id': GOOGLE_CLIENT_ID,
            'secret': GOOGLE_CLIENT_SECRET,
            'key': '',
        },
    },
}

LANGUAGE_CODE = 'en-in'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

if not DEBUG:
    # TLS ends at the platform edge (Northflank redirects :80 to :443 and
    # forwards X-Forwarded-Proto), so Django can safely redirect too.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = True
    # The platform's health probe reaches the container over plain HTTP from
    # inside the cluster, so /healthz must answer 200 instead of a 301.
    SECURE_REDIRECT_EXEMPT = [r'^healthz$']
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = 'same-origin'
    X_FRAME_OPTIONS = 'DENY'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {'dancy': {'handlers': ['console'], 'level': 'INFO'}},
}
