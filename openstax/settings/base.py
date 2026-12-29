import json
import os
import sys

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration

from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

import logging.config
from django.utils.log import DEFAULT_LOGGING

# Load environment variables from .env file
load_dotenv()

ENVIRONMENT = os.getenv('ENVIRONMENT', 'local')
RELEASE_VERSION = os.getenv('RELEASE_VERSION')
DEPLOYMENT_VERSION = os.getenv('DEPLOYMENT_VERSION')

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = os.path.join(os.path.dirname(__file__), '..', '..')

SECRET_KEY = os.getenv('SECRET_KEY')
if not SECRET_KEY:
    if ENVIRONMENT in ('local', 'test'):
        # Default to a key starting with django-insecure for local development.
        SECRET_KEY = 'django-insecure-wq21wtjo3@d_qfjvd-#td!%7gfy2updj2z+nev^k$iy%=m4_tr'
    else:
        raise ImproperlyConfigured(f"SECRET_KEY is required when ENVIRONMENT is {ENVIRONMENT!r}. Set the SECRET_KEY environment variable.")

# check if running local dev server - else default to DEBUG=False
if len(sys.argv) > 1:
    DEBUG = (sys.argv[1] == 'runserver')
else:
    DEBUG = False

if DEBUG:
    ALLOWED_HOSTS = ['*']
else:
    if ENVIRONMENT == 'prod':
        # Prod only
        ALLOWED_HOSTS = ['openstax.org']
    else:
        # All non-local and non-prod environments - allow all subdomains of openstax.org
        ALLOWED_HOSTS = [".openstax.org"]

# These should both be set to true. The openstax.middleware will handle resolving the URL
# without a redirect if needed.
APPEND_SLASH = True
WAGTAIL_APPEND_SLASH = True

# urls.W002 warns about slashes at the start of URLs.  But we need those so
#   we don't have to have slashes at the end of URLs.  So ignore.
SILENCED_SYSTEM_CHECKS = ['urls.W002']

ADMINS = ('Michael Volo', 'volo@rice.edu')

DATABASES = {
    'default': {
        'ENGINE': "django.db.backends.postgresql",
        'NAME': os.getenv('DATABASE_NAME', 'oscms_prodcms'),
        'USER': os.getenv('DATABASE_USER', 'postgres'),
        'PASSWORD': os.getenv('DATABASE_PASSWORD', 'postgres'),
        'HOST': os.getenv('DATABASE_HOST', 'localhost'),
        'PORT': os.getenv('DATABASE_PORT', '5432'),
    }
}

SALESFORCE = {
    'username': os.getenv('SALESFORCE_USERNAME'),
    'password': os.getenv('SALESFORCE_PASSWORD'),
    'security_token': os.getenv('SALESFORCE_SECURITY_TOKEN'),
    'host': os.getenv('SALESFORCE_HOST', 'test'),
}

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'
SITE_ID = 1

########################
# Internationalization #
########################

TIME_ZONE = 'America/Chicago'
LANGUAGE_CODE = 'en-us'
USE_I18N = True
USE_L10N = True
USE_TZ = True
DATE_FORMAT = 'j F Y'
WAGTAIL_I18N_ENABLED = True

WAGTAIL_CONTENT_LANGUAGES = [
    ('en', "English"),
    ('es', "Spanish"),
]

################
# AWS settings #
################
# Amazon SES mail settings
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'noreply@openstax.org')
SERVER_EMAIL = os.getenv('SERVER_EMAIL', 'noreply@openstax.org')
AWS_SES_FROM_EMAIL = 'noreply@openstax.org'
AWS_SES_REGION_NAME = os.getenv('AWS_SES_REGION_NAME', 'us-west-2')
AWS_SES_REGION_ENDPOINT = os.getenv('AWS_SES_REGION_ENDPOINT', 'email.us-west-2.amazonaws.com')
# Default to dummy email backend. Configure dev/production/local backend
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')

# S3 settings
AWS_STORAGE_BUCKET_NAME = os.getenv('AWS_STORAGE_BUCKET_NAME', 'openstax-assets')
AWS_STORAGE_DIR = os.getenv('AWS_STORAGE_DIR', 'oscms-test')
AWS_S3_CUSTOM_DOMAIN = os.getenv('AWS_S3_CUSTOM_DOMAIN', 'assets.openstax.org')
AWS_DEFAULT_ACL = 'public-read'

################
# Static/Media #
################
if DEBUG or ENVIRONMENT == 'test':
    # Local development storage configuration
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
else:
    # S3 media storage using custom backend
    MEDIAFILES_LOCATION = '{}/media'.format(AWS_STORAGE_DIR)
    MEDIA_URL = "https://%s/%s/media/" % (AWS_S3_CUSTOM_DOMAIN, AWS_STORAGE_DIR)
    
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
            "OPTIONS": {
                "bucket_name": AWS_STORAGE_BUCKET_NAME,
                "custom_domain": AWS_S3_CUSTOM_DOMAIN,
                "default_acl": AWS_DEFAULT_ACL,
                "location": MEDIAFILES_LOCATION,
                "file_overwrite": False,
                "querystring_auth": False,
                "use_ssl": True,
            },
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }

# Absolute path to the directory static files should be collected to.
# Don't put anything in this directory yourself; store your static files
# in apps' "static/" subdirectories and in STATICFILES_DIRS.
STATIC_ROOT = os.path.join(BASE_DIR, 'public', 'static')

# URL prefix for static files.
# Example: "http://openstax.org/static/"
STATIC_URL = '/static/'

# List of finder classes that know how to find static files in various locations.
STATICFILES_FINDERS = [
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
    'compressor.finders.CompressorFinder',
]

# A "public" directory is used so it can be set as the root directory for nginx
# Media (uploaded) files are stored in S3
# Note: used only if DEFAULT_FILE_STORAGE is set to local storage (local config set by DEBUG)
MEDIA_ROOT = os.path.join(BASE_DIR, 'public', 'media')

# django-compressor settings
COMPRESS_PRECOMPILERS = (
    ('text/x-scss', 'django_libsass.SassCompiler'),
)

MIDDLEWARE = [
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'healthcheck.middleware.HealthCheckMiddleware',  # has to be before CommonMiddleware
    'openstax.middleware.CommonMiddlewareAppendSlashWithoutRedirect',
    'openstax.middleware.CommonMiddlewareOpenGraphRedirect',
    'django.middleware.common.CommonMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'oxauth.middleware.AccountsSessionMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'wagtail.contrib.redirects.middleware.RedirectMiddleware',
]

AUTHENTICATION_BACKENDS = (
    'django.contrib.auth.backends.ModelBackend',
    'oxauth.backends.AccountsBackend',
)

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.contrib.auth.context_processors.auth',
                'django.template.context_processors.debug',
                'django.template.context_processors.i18n',
                'django.template.context_processors.media',
                'django.template.context_processors.static',
                'django.template.context_processors.tz',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.request',
            ],
        },
    },
]

ROOT_URLCONF = 'openstax.urls'

# Python dotted path to the WSGI application used by Django's runserver.
WSGI_APPLICATION = 'openstax.wsgi.application'

INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'django.contrib.admin',
    'django.contrib.sitemaps',
    # contrib
    'compressor',
    'taggit',
    'modelcluster',
    'rest_framework',
    'rest_framework.authtoken',
    'django_crontab',
    'django_filters',
    'storages',
    'django_ses',
    'import_export',
    'rangefilter',
    'reversion',
    'wagtail_modeladmin',
    'wagtailautocomplete',
    # custom
    'ai_assist',
    'accounts',
    'api',
    'authoring',
    'pages',
    'books',
    'news',
    'snippets',
    'salesforce',
    'mail',
    'global_settings',
    'errata',
    'redirects',
    'oxauth',
    'webinars',
    'donations',
    'wagtail_transfer',
    'versions',
    'oxmenus',
    'search',
    # wagtail
    'wagtail_ai',
    'wagtail_color_panel',
    'wagtail_html_editor',
    'django_ai_core.contrib.index',
    'wagtail',
    'wagtail.admin',
    'wagtail.documents',
    'wagtail.snippets',
    'oxauth.wagtail_users.WagtailUsersConfig',
    'wagtail.images',
    'wagtail.embeds',
    'wagtail.search',
    'wagtail.contrib.redirects',
    'wagtail.contrib.simple_translation',
    'wagtail.locales',
    'wagtail.contrib.forms',
    'wagtail.sites',
    'wagtail.api.v2',
    'wagtail.contrib.settings',
]

####################
# Wagtail Transfer #
####################

WAGTAILTRANSFER_SECRET_KEY = os.getenv('WAGTAILTRANSFER_SECRET_KEY', 'change-me-in-production')
WAGTAILTRANSFER_INSECURE_SECRET_KEY = 'change-me-in-production'

# Chooser-proxy read timeout (s); the 5s default is too tight when the source is
# slow to serialize a page tree.
WAGTAILTRANSFER_CHOOSER_API_PROXY_TIMEOUT = int(os.getenv('WAGTAILTRANSFER_CHOOSER_API_PROXY_TIMEOUT', '30'))

# Models the importer must NOT follow into when it encounters a reference.
# REPLACES the package default, so wagtailcore.page + contenttypes.contenttype
# must stay listed. Additions:
#   auth.user — the `user` FK on transferred objects; not exportable, so following
#     it 404s and would try to pull staff account fields across environments.
#     Nulled instead (the FKs are nullable).
#   wagtailcore.revision — page.latest_revision forms a Page<->Revision cycle that
#     wagtail-transfer breaks only when it enters via the soft edge, which it picks
#     nondeterministically — otherwise a CircularDependencyException 500. Safe to
#     drop: run() calls save_revision() on every imported page anyway.
WAGTAILTRANSFER_NO_FOLLOW_MODELS = [
    'wagtailcore.page',
    'contenttypes.contenttype',
    'auth.user',
    'wagtailcore.revision',
]

# The secret key is validated two ways, both living outside this (declarative)
# settings module:
#   1. global_settings.checks._check_wagtail_transfer_secret_key — a Django
#      system check (runs on `manage.py check`/`migrate`/`runserver`).
#   2. openstax.wagtail_transfer_security.block_if_insecure_key — a request-time
#      guard on the transfer endpoints, because system checks do NOT run when a
#      WSGI/ASGI worker boots the app, and the AMI bake runs collectstatic
#      before runtime secrets are loaded from SSM.

# Sources this environment can pull content FROM.
#
# Preferred: set WAGTAILTRANSFER_SOURCES_JSON with a JSON object, e.g.
#   {"staging": {"BASE_URL": "https://staging.openstax.org/admin/wagtail-transfer/",
#                "SECRET_KEY": "<staging-secret>"},
#    "prod":    {"BASE_URL": "https://openstax.org/admin/wagtail-transfer/",
#                "SECRET_KEY": "<prod-secret>"}}
# The SECRET_KEY for a source here must equal the WAGTAILTRANSFER_SECRET_KEY
# configured on that source's own environment.
#
# Fallback for a single source: WAGTAILTRANSFER_SOURCE_NAME/_URL/_KEY.
WAGTAILTRANSFER_SOURCES = {}

_transfer_sources_json = os.getenv('WAGTAILTRANSFER_SOURCES_JSON')
if _transfer_sources_json:
    try:
        WAGTAILTRANSFER_SOURCES = json.loads(_transfer_sources_json)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"WAGTAILTRANSFER_SOURCES_JSON is not valid JSON: {e}")
    if not isinstance(WAGTAILTRANSFER_SOURCES, dict):
        raise RuntimeError(
            "WAGTAILTRANSFER_SOURCES_JSON must be a JSON object mapping source names to config objects."
        )
    for _name, _cfg in WAGTAILTRANSFER_SOURCES.items():
        if not isinstance(_cfg, dict) or not _cfg.get('BASE_URL') or not _cfg.get('SECRET_KEY'):
            raise RuntimeError(
                f"WAGTAILTRANSFER_SOURCES_JSON source '{_name}' must have BASE_URL and SECRET_KEY."
            )
else:
    _transfer_source_name = os.getenv('WAGTAILTRANSFER_SOURCE_NAME')
    _transfer_source_url = os.getenv('WAGTAILTRANSFER_SOURCE_URL')
    _transfer_source_key = os.getenv('WAGTAILTRANSFER_SOURCE_KEY')
    _transfer_vars = {
        'WAGTAILTRANSFER_SOURCE_NAME': _transfer_source_name,
        'WAGTAILTRANSFER_SOURCE_URL': _transfer_source_url,
        'WAGTAILTRANSFER_SOURCE_KEY': _transfer_source_key,
    }
    _set_vars = {name for name, value in _transfer_vars.items() if value}
    if _set_vars and len(_set_vars) != len(_transfer_vars):
        missing = sorted(set(_transfer_vars.keys()) - _set_vars)
        raise RuntimeError(
            "Invalid Wagtail Transfer source configuration: "
            "the environment variables WAGTAILTRANSFER_SOURCE_NAME, "
            "WAGTAILTRANSFER_SOURCE_URL, and WAGTAILTRANSFER_SOURCE_KEY "
            "must either all be set or all be unset. "
            f"Currently missing: {', '.join(missing)}."
        )
    if _transfer_source_name and _transfer_source_url and _transfer_source_key:
        WAGTAILTRANSFER_SOURCES[_transfer_source_name] = {
            'BASE_URL': _transfer_source_url,
            'SECRET_KEY': _transfer_source_key,
        }

# Match snippets across environments by their natural identifier instead of
# wagtail-transfer's auto UUID. Without this, an import would create duplicates
# of any snippet that was authored independently on each environment.
#
# Every tuple ends with `locale__language_code` because all of these snippets
# use Wagtail's TranslatableMixin: the same name/heading legitimately exists
# once per locale, so the natural key is (field, locale). We use the language
# code (e.g. 'en', 'es') rather than the locale's primary key because PKs are
# not stable across environments — wagtail-transfer matches locales themselves
# by language_code (see locators.LOOKUP_FIELDS), and FieldLocator passes these
# names straight to .get()/.values_list(), both of which accept `__` lookups.
#
# Matching on these fields requires them to be unique per locale; the
# corresponding UniqueConstraints live on the snippet models in
# snippets/models.py (added in a snippets migration). The four singleton snippets
# (NoWebinarMessage, AmazonBookBlurb, ContentWarning, RequireLoginMessage)
# have no natural name field, so they are matched by locale alone — one row
# per locale, enforced by a unique constraint on `locale`.
WAGTAILTRANSFER_LOOKUP_FIELDS = {
    'snippets.subject':            ['name', 'locale__language_code'],
    'snippets.k12subject':         ['name', 'locale__language_code'],
    'snippets.role':               ['salesforce_name', 'locale__language_code'],
    'snippets.facultyresource':    ['heading', 'locale__language_code'],
    'snippets.studentresource':    ['heading', 'locale__language_code'],
    'snippets.newssource':         ['name', 'locale__language_code'],
    'snippets.sharedcontent':      ['title', 'locale__language_code'],
    'snippets.erratacontent':      ['heading', 'book_state', 'locale__language_code'],
    'snippets.blogcontenttype':    ['content_type', 'locale__language_code'],
    'snippets.blogcollection':     ['name', 'locale__language_code'],
    'snippets.webinarcollection':  ['name', 'locale__language_code'],
    'snippets.promotesnippet':     ['name', 'locale__language_code'],
    'snippets.subjectcategory':    ['subject__name', 'subject_category', 'locale__language_code'],
    'snippets.nowebinarmessage':   ['locale__language_code'],
    'snippets.amazonbookblurb':    ['locale__language_code'],
    'snippets.contentwarning':     ['locale__language_code'],
    'snippets.requireloginmessage': ['locale__language_code'],
}

# --- Wagtail AI integration -------------------------------------------------
WAGTAIL_AI = {
    "BACKENDS": {
        "default": {  # cheap, high-volume: alt text, grammar
            "CLASS": "wagtail_ai.ai.llm.LLMBackend",
            "CONFIG": {
                "MODEL_ID": os.getenv(
                    "WAGTAIL_AI_DEFAULT_MODEL", "anthropic/claude-haiku-4-5-20251001"
                ),
                "TOKEN_LIMIT": 8192,
            },
        },
        "quality": {  # stronger: content feedback, rewrites
            "CLASS": "wagtail_ai.ai.llm.LLMBackend",
            "CONFIG": {
                "MODEL_ID": os.getenv(
                    "WAGTAIL_AI_QUALITY_MODEL", "anthropic/claude-sonnet-4-6"
                ),
                "TOKEN_LIMIT": 8192,
            },
        },
        "openai": {  # alternate provider, selectable per prompt/feature
            "CLASS": "wagtail_ai.ai.llm.LLMBackend",
            "CONFIG": {
                "MODEL_ID": os.getenv("WAGTAIL_AI_OPENAI_MODEL", "gpt-4o-mini"),
                "TOKEN_LIMIT": 8192,
            },
        },
    },
    "IMAGE_DESCRIPTION_BACKEND": "default",
    # wagtail-ai hardcodes "data:image/jpeg" on the image it uploads, and
    # Anthropic rejects a payload whose bytes don't match that media type. Our
    # WAGTAILIMAGES_FORMAT_CONVERSIONS turns every rendition into webp, so the
    # rendition sent for alt text has to be pinned back to jpeg.
    "IMAGE_DESCRIPTION_RENDITION_FILTER": "max-800x600|format-jpeg",
    # Alt text is cheap and high-volume, so it gets its own alias on a smaller
    # model instead of the "default" Sonnet one (mirrors the BACKENDS split).
    "IMAGE_DESCRIPTION_PROVIDER": "image_description",
    "PROVIDERS": {
        "default": {
            "provider": "anthropic",
            "model": os.getenv("WAGTAIL_AI_AGENT_MODEL", "claude-sonnet-4-6"),
        },
        "image_description": {
            "provider": "anthropic",
            "model": os.getenv(
                "WAGTAIL_AI_IMAGE_DESCRIPTION_MODEL", "claude-haiku-4-5-20251001"
            ),
        },
        # Anthropic has no embedding models, so embeddings stay on OpenAI.
        "embedding": {
            "provider": "openai",
            "model": os.getenv("WAGTAIL_AI_EMBEDDING_MODEL", "text-embedding-3-small"),
        },
    },
}

WAGTAILIMAGES_IMAGE_FORM_BASE = "wagtail_ai.forms.DescribeImageForm"

########
# Cron #
########

CRONJOBS = [
    # ('0 2 * * *', 'django.core.management.call_command', ['delete_resource_downloads']),
    ('0 6 * * *', 'django.core.management.call_command', ['update_resource_downloads']),
    ('0 0 8 * *', 'django.core.management.call_command', ['update_schools_and_mapbox']),
    ('15 6 * * *', 'django.core.management.call_command', ['update_schools', '--days=3']),
    ('0 10 * * *', 'django.core.management.call_command', ['update_partners']),
    ('0 11 * * *', 'django.core.management.call_command', ['sync_thank_you_notes']),
    ('*/5 * * * *', 'django.core.management.call_command', ['flush_cloudfront_invalidations']),
]

if ENVIRONMENT == 'prod':
    CRONJOBS.append(('0 6 1 * *', 'django.core.management.call_command', ['check_redirects']))
    CRONJOBS.append(('0 0 * * *', 'django.core.management.call_command', ['update_opportunities']))

CRONTAB_COMMAND_PREFIX = os.getenv('CRONTAB_COMMAND_PREFIX', '')
CRONTAB_COMMAND_SUFFIX = os.getenv('CRONTAB_COMMAND_SUFFIX', '')
CRONTAB_LOCK_JOBS = os.getenv('CRONTAB_LOCK_JOBS') != 'False'

#########################
# Django Rest Framework #
#########################

REST_FRAMEWORK = {
    'DEFAULT_FILTER_BACKENDS': ('django_filters.rest_framework.DjangoFilterBackend',),
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.TokenAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.AllowAny',
    ),
    # CloudFront and the load balancer each append an address to
    # X-Forwarded-For, so the client is second from the end. Anything before
    # that is whatever the client sent.
    'NUM_PROXIES': 2,
    'DEFAULT_THROTTLE_RATES': {
        # Per-IP cap on anonymous errata submissions (ErrataSubmitThrottle).
        # Shared across workers only when a shared cache backend is configured;
        # with the default local-memory cache the limit is per process.
        'errata_submit': os.environ.get('ERRATA_SUBMIT_THROTTLE_RATE', '15/hour'),
    },
}

###########
# Logging #
###########

LOGGING_CONFIG = None
LOGLEVEL = os.environ.get('LOGLEVEL', 'error').upper()
logging.config.dictConfig({
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'healthcheck_filter': {
            '()': 'healthcheck.filter.HealthCheckFilter'
        },
    },
    'formatters': {
        'default': {
            # exact format is not important, this is the minimum information
            'format': '%(asctime)s %(name)-12s %(levelname)-8s %(message)s',
        },
        'django.server': DEFAULT_LOGGING['formatters']['django.server'],
    },
    'handlers': {
        # disable logs set with null handler
        'null': {
            'class': 'logging.NullHandler',
        },
        # console logs to stderr
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'default',
        },
        'django.server': {
            **DEFAULT_LOGGING['handlers']['django.server'],
            'filters': ['healthcheck_filter']
        },
    },
    'loggers': {
        # default for all undefined Python modules
        '': {
            'level': LOGLEVEL,
            'handlers': ['console'],
        },
        # Our application code
        'openstax': {
            'level': LOGLEVEL,
            'handlers': ['console'],
            'propagate': False,
        },
        'django.security.DisallowedHost': {
            'handlers': ['null'],
            'propagate': False,
        },
        'django.request': {
            'level': 'ERROR',
            'handlers': ['console'],
            'propagate': False,
        },
        # Default runserver request logging
        'django.server': DEFAULT_LOGGING['loggers']['django.server'],
    },
})

BASE_URL = os.getenv('BASE_URL')
if BASE_URL is None:
    APPLICATION_DOMAIN = os.getenv('APPLICATION_DOMAIN')
    if APPLICATION_DOMAIN is None:
        if ENVIRONMENT == 'prod':
            APPLICATION_DOMAIN = 'openstax.org'
        elif ENVIRONMENT == 'test':
            APPLICATION_DOMAIN = 'dev.openstax.org'
        elif ENVIRONMENT == 'local':
            APPLICATION_DOMAIN = 'dev.openstax.org'
        else:
            APPLICATION_DOMAIN = f'{ENVIRONMENT}.openstax.org'
    BASE_URL = f'https://{APPLICATION_DOMAIN}'

WAGTAILADMIN_BASE_URL = BASE_URL

CNX_URL = os.getenv('CNX_URL', 'https://staging.cnx.org/')

# Server host (used to populate links in the email)
HOST_LINK = os.getenv('HOST_LINK', BASE_URL)
if DEBUG:
    HOST_LINK = 'http://localhost:8000'

# Send the website's Salesforce and Pardot forms to salesforce.form_test, which only records them.
# Every environment is configured with the same live Pardot addresses.
FORM_TEST_RECEIVER = ENVIRONMENT in ('local', 'dev')

MAPBOX_TOKEN = os.getenv('MAPBOX_TOKEN', 'sdk-replaceme')  # should be the sk from mapbox

#####################
# Openstax Accounts #
#####################

ACCOUNTS_URL = os.getenv('ACCOUNTS_DOMAIN', f'{BASE_URL}/accounts')
AUTHORIZATION_URL = os.getenv('ACCOUNTS_AUTHORIZATION_URL', f'{ACCOUNTS_URL}/oauth/authorize')
ACCESS_TOKEN_URL = os.getenv('ACCOUNTS_ACCESS_TOKEN_URL', f'{ACCOUNTS_URL}/oauth/token')
USER_QUERY = os.getenv('ACCOUNTS_USER_QUERY', f'{ACCOUNTS_URL}/api/user?')
USERS_QUERY = os.getenv('ACCOUNTS_USERS_QUERY', f'{ACCOUNTS_URL}/api/users?')
SOCIAL_AUTH_OPENSTAX_KEY = os.getenv('SOCIAL_AUTH_OPENSTAX_KEY')
SOCIAL_AUTH_OPENSTAX_SECRET = os.getenv('SOCIAL_AUTH_OPENSTAX_SECRET')
SOCIAL_AUTH_LOGIN_REDIRECT_URL = os.getenv('SOCIAL_AUTH_LOGIN_REDIRECT_URL', BASE_URL)
SOCIAL_AUTH_SANITIZE_REDIRECTS = os.getenv('SOCIAL_AUTH_SANITIZE_REDIRECTS') == 'True'
# SSO Cookie defaults to local running accounts instance. Change as necessary using .env
SSO_COOKIE_NAME = os.getenv('SSO_COOKIE_NAME', 'oxa')
SIGNATURE_PUBLIC_KEY = os.getenv('SSO_SIGNATURE_PUBLIC_KEY',
                                 "-----BEGIN PUBLIC KEY-----\
                                 MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDjvO/E8lO+ZJ7JMglbJyiF5/Ae\
                                 IIS2NKbIAMLBMPVBQY7mSqo6j/yxdVNKZCzYAMDWc/VvEfXQQJ2ipIUuDvO+SOwz\
                                 MewQ70hC71hC4s3dmOSLnixDJlnsVpcnKPEFXloObk/fcpK2Vw27e+yY+kIFmV2X\
                                 zrvTnmm9UJERp6tVTQIDAQAB\
                                 -----END PUBLIC KEY-----")
ENCRYPTION_PRIVATE_KEY = os.getenv('SSO_ENCRYPTION_PRIVATE_KEY', "c6d9b8683fddce8f2a39ac0565cf18ee")

# Wagtail admin login with an OpenStax Accounts session (see oxauth/)
ACCOUNTS_SSO_LOGIN = os.getenv('ACCOUNTS_SSO_LOGIN') == 'True'
ACCOUNTS_CMS_APP_NAME = os.getenv('ACCOUNTS_CMS_APP_NAME', 'OpenStax CMS')
ACCOUNTS_ROLE_RECHECK_SECONDS = int(os.getenv('ACCOUNTS_ROLE_RECHECK_SECONDS', '600'))
ACCOUNTS_SSO_HELP_URL = os.getenv('ACCOUNTS_SSO_HELP_URL', '')

###########
# Wagtail #
###########

WAGTAIL_SITE_NAME = 'OpenStax'
WAGTAILAPI_BASE_URL = os.getenv('WAGTAILAPI_BASE_URL', BASE_URL)
# Wagtail API number of results
WAGTAILAPI_LIMIT_MAX = None
WAGTAIL_GRAVATAR_PROVIDER_URL = '//www.gravatar.com/avatar'
# serve wagtail documents direct for use with remote (s3) storage
WAGTAILADMIN_EXTERNAL_LINK_CONVERSION = 'exact'
WAGTAIL_REDIRECTS_FILE_STORAGE = 'cache'
WAGTAILFORMS_HELP_TEXT_ALLOW_HTML = True
# Autosave duplicates new InlinePanel rows on unpublished pages when the child model uses
# multi-table inheritance (Book subjects/resources): Wagtail sends back `<prefix>-id`, but our key field is `<parent>_ptr`.
WAGTAIL_AUTOSAVE_INTERVAL = 0

WAGTAILSEARCH_BACKENDS = {
    'default': {
        'BACKEND': 'wagtail.search.backends.database',
    }
}

WAGTAILIMAGES_EXTENSIONS = ["gif", "jpg", "jpeg", "png", "webp", "svg"]
WAGTAILIMAGES_FORMAT_CONVERSIONS = {
    'webp': 'webp',
    'jpeg': 'webp',
    'jpg': 'webp',
    'png': 'webp',
}
WAGTAILIMAGES_MAX_UPLOAD_SIZE = 20 * 1024 * 1024  # 20MB
# A manual table block posts ~6 fields per cell (+5 per row), so a few hundred
# rows blows past Django's default. Note: raising the ceiling, not removing it —
# tables that big should use the block's Data source instead of manual rows.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 51200

# CodeMirror-based HTML editor (wagtail-html-editor) for raw-HTML StreamField
# blocks. Values below are the package defaults, spelled out for discoverability.
WAGTAIL_HTML_EDITOR = {
    'emmet': True,            # expand abbreviations, e.g. div.row>div.col*3
    'indent_size': 2,         # 2 or 4
    'indent_with_tabs': False,
    'theme': 'auto',          # 'auto' follows Wagtail's light/dark; or 'light'/'dark'
}

WAGTAILADMIN_RICH_TEXT_EDITORS = {
    'default': {
        'WIDGET': 'wagtail.admin.rich_text.DraftailRichTextArea',
        'OPTIONS': {
            'features': ['h1',
                         'h2',
                         'h3',
                         'h4',
                         'h5',
                         'h6',
                         'bold',
                         'italic',
                         'ol',
                         'ul',
                         'hr',
                         'link',
                         'document-link',
                         'image',
                         'embed',
                         'code',
                         'blockquote',
                         'superscript',
                         'subscript',
                         'strikethrough',
                         'ai',
                         'eyebrow',
                         'caption',
                         'text-blue',
                         'text-green',
                         'text-orange',
                         'text-gray',
                         'text-white']
        }
    },
}

from wagtail.embeds.oembed_providers import youtube, vimeo
WAGTAILEMBEDS_FINDERS = [
    {
        'class': 'wagtail.embeds.finders.oembed',
        'providers': [youtube, vimeo]
    }
]

##########
# Sentry #
##########

# Only initialize Sentry when a DSN is configured (i.e. real environments).
# Without a DSN, init() sends nothing but still runs Sentry's auto-enabling
# integration probe, which eagerly imports every instrumentable package that
# happens to be installed — including the heavy `anthropic` and `openai` SDKs
# (transitive deps of wagtail-ai). That added ~0.7s to *every* manage.py command
# locally and in CI. Guarding on the DSN keeps prod behavior identical.
SENTRY_DSN = os.getenv('SENTRY_DSN')
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.4,  # limit the number of errors sent from production - 40%
        send_default_pii=True,  # this will send the user id of admin users only to sentry to help with debugging
        environment=ENVIRONMENT
    )

# --- PostHog (server-side capture) -----------------------------------------
# Disabled (no-op) whenever POSTHOG_API_KEY is unset — e.g. local dev and CI.
POSTHOG_API_KEY = os.getenv('POSTHOG_API_KEY')
POSTHOG_HOST = os.getenv('POSTHOG_HOST', 'https://z.openstax.org')

###################
# Local Overrides #
###################

# To override any of the above settings use a local.py file in this directory
# This should always be at the end of the file.
try:
    from .local import *
except ImportError:
    pass
