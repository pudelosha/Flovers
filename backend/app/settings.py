from pathlib import Path
from urllib.parse import urlsplit
import environ
from datetime import timedelta
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# --- .env ---
env = environ.Env()

# Load .env if present (but DO NOT use its existence to decide DB engine)
env_file = BASE_DIR / ".env"
if env.bool("LOAD_DOTENV", default=True) and env_file.exists():
    environ.Env.read_env(env_file)

# --- Core ---
APP_ENV = env("APP_ENV", default="production").strip().lower()
if APP_ENV not in {"production", "development", "test"}:
    raise ImproperlyConfigured("APP_ENV must be production, development, or test.")
_development = APP_ENV in {"development", "test"}
_dev_secret = "django-insecure-local-dev-secret-key-change-me-32-bytes-min"
_dev_jwt_key = "simplejwt-local-dev-signing-key-change-me-32-bytes-min"
SECRET_KEY = env("SECRET_KEY", default=_dev_secret if _development else "")
JWT_SIGNING_KEY = env("JWT_SIGNING_KEY", default=_dev_jwt_key if _development else "")
if not _development:
    for _name, _value in (("SECRET_KEY", SECRET_KEY), ("JWT_SIGNING_KEY", JWT_SIGNING_KEY)):
        if len(_value.strip()) < 32 or _value in {_dev_secret, _dev_jwt_key} or _value.startswith("django-insecure-"):
            raise ImproperlyConfigured(f"{_name} must be an explicitly configured private key of at least 32 characters in production.")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["api.flovers.app"])

# --- Apps ---
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 3rd party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    # local
    "accounts",
    "profiles",
    "contacts",
    "sharing",
    "plant_definitions",
    "plant_instances",
    "locations",
    "reminders",
    "readings",
    "plant_recognition",
]

MIDDLEWARE = [
    "core.middleware.TrustedProxyHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.admin_security.AdminLoginThrottleMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "app.urls"

WSGI_APPLICATION = "app.wsgi.application"

# --- Database ---
# Prefer DATABASE_URL if you have it (common in Docker/prod)
DATABASE_URL = env("DATABASE_URL", default="").strip()
USE_POSTGRES = env.bool("USE_POSTGRES", default=False)

if DATABASE_URL:
    # Example: postgres://appuser:apppass@db:5432/appdb
    DATABASES = {"default": env.db("DATABASE_URL")}
elif USE_POSTGRES:
    # Classic discrete env vars
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB", default="appdb"),
            "USER": env("POSTGRES_USER", default="appuser"),
            "PASSWORD": env("POSTGRES_PASSWORD", default="apppass"),
            "HOST": env("POSTGRES_HOST", default="db"),
            "PORT": env("POSTGRES_PORT", default="5432"),
        }
    }
else:
    # Default local dev (no psycopg needed)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Only new passwords are checked; existing accounts can continue signing in.
EMAIL_CHANGE_TIMEOUT_SECONDS = 24 * 60 * 60

# --- DRF ---
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": "200/min",
        "anon": "50/min",
        "ingest_per_device": "60/hour",
        "feed_per_device": "120/hour",
        "pump_poll_per_device": "120/hour",
        "pump_complete_per_device": "120/hour",
        "contact_invitation_hour": "20/hour",
        "contact_invitation_day": "100/day",
        "plant_sharing_write": "20/min",
    },
    "DEFAULT_RENDERER_CLASSES": ["core.renderers.LocalizedJSONRenderer"],
    # Middleware resolves a client address only from an explicitly trusted proxy.
    "NUM_PROXIES": 0,
}

TRUSTED_PROXY_CIDRS = env.list("TRUSTED_PROXY_CIDRS", default=[])
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False

# The trusted proxy resolves HTTPS before SecurityMiddleware. Keep the existing
# edge HTTP redirect; HSTS must also wrap short-circuit CORS preflight responses.
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0 if _development else 31536000)
if SECURE_HSTS_SECONDS < 0:
    raise ImproperlyConfigured("SECURE_HSTS_SECONDS must not be negative.")
# Limit policy to this API host; neither other subdomains nor preload are opted in.
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
CSRF_COOKIE_SECURE = not _development
SESSION_COOKIE_SECURE = not _development

# Production must never silently use per-worker memory for API quotas.
THROTTLE_CACHE_URL = env("THROTTLE_CACHE_URL", default="" if _development else "redis://redis:6379/2").strip()
if not _development and not THROTTLE_CACHE_URL:
    raise ImproperlyConfigured("THROTTLE_CACHE_URL must select a shared Redis database in production.")
if THROTTLE_CACHE_URL:
    from urllib.parse import urlsplit
    try:
        _cache_url = urlsplit(THROTTLE_CACHE_URL)
        if (_cache_url.scheme not in {"redis", "rediss"} or not _cache_url.hostname
                or not _cache_url.path.removeprefix("/").isdigit() or _cache_url.query or _cache_url.fragment):
            raise ValueError
        _cache_url.port  # validate the port without exposing credentials in errors
    except ValueError:
        raise ImproperlyConfigured("THROTTLE_CACHE_URL must be a Redis URL with an explicit database number.") from None
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": THROTTLE_CACHE_URL,
        "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
    }}

# --- JWT ---
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "CHECK_REVOKE_TOKEN": True,
    # Preserve the existing refresh response contract. Logout revokes this token
    # explicitly; rotating it would strand previously supported mobile clients.
    "ROTATE_REFRESH_TOKENS": False,
    "TOKEN_REFRESH_SERIALIZER": "accounts.serializers.PasswordAwareTokenRefreshSerializer",
}

# --- I18N / TZ ---
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Europe/Warsaw"
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ("id", "Bahasa Indonesia"),
    ("ru", "Русский"),
    ("tr", "Türkçe"),
    ("en", "English"),
    ("pl", "Polski"),
    ("de", "Deutsch"),
]

LOCALE_PATHS = [BASE_DIR / "locale"]

# --- Static / Media ---
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Private user photographs must never be mapped by the public media server.
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private-media")))
PRIVATE_MEDIA_REQUIRE_MOUNT = env.bool("PRIVATE_MEDIA_REQUIRE_MOUNT", default=not _development)
PLANT_PHOTO_MAX_UPLOAD_BYTES = env.int("PLANT_PHOTO_MAX_UPLOAD_BYTES", default=5 * 1024 * 1024)
PLANT_PHOTO_ACCOUNT_QUOTA_BYTES = env.int("PLANT_PHOTO_ACCOUNT_QUOTA_BYTES", default=100 * 1024 * 1024)
PLANT_PHOTO_GLOBAL_QUOTA_BYTES = env.int("PLANT_PHOTO_GLOBAL_QUOTA_BYTES", default=2 * 1024 * 1024 * 1024)
PLANT_PHOTO_MIN_FREE_BYTES = env.int("PLANT_PHOTO_MIN_FREE_BYTES", default=1024 * 1024 * 1024)

# Recognition accepts bounded camera inputs, never arbitrary full-resolution files.
RECOGNITION_MAX_UPLOAD_BYTES = env.int("RECOGNITION_MAX_UPLOAD_BYTES", default=5 * 1024 * 1024)
RECOGNITION_MAX_PIXELS = env.int("RECOGNITION_MAX_PIXELS", default=20_000_000)
RECOGNITION_TIMEOUT_SECONDS = env.int("RECOGNITION_TIMEOUT_SECONDS", default=20)
RECOGNITION_USER_MINUTE_LIMIT = env.int("RECOGNITION_USER_MINUTE_LIMIT", default=5)
RECOGNITION_USER_HOUR_LIMIT = env.int("RECOGNITION_USER_HOUR_LIMIT", default=30)
RECOGNITION_IP_MINUTE_LIMIT = env.int("RECOGNITION_IP_MINUTE_LIMIT", default=10)
for _name, _maximum in (("RECOGNITION_MAX_UPLOAD_BYTES", 5 * 1024 * 1024),
                        ("RECOGNITION_MAX_PIXELS", 20_000_000),
                        ("RECOGNITION_TIMEOUT_SECONDS", 20),
                        ("RECOGNITION_USER_MINUTE_LIMIT", 30),
                        ("RECOGNITION_USER_HOUR_LIMIT", 300),
                        ("RECOGNITION_IP_MINUTE_LIMIT", 60)):
    if not 1 <= globals()[_name] <= _maximum:
        raise ImproperlyConfigured(f"{_name} must be between 1 and {_maximum}.")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Browser CORS: exact origins only, including in development. ---
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = False
CORS_ALLOWED_ORIGIN_REGEXES = []
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=(
    ["http://localhost:5173", "http://127.0.0.1:5173",
     "http://localhost:4173", "http://127.0.0.1:4173"] if _development else
    ["https://flovers.app", "https://www.flovers.app"]
))
for _origin in CORS_ALLOWED_ORIGINS:
    try:
        _parsed = urlsplit(_origin)
        if (_parsed.scheme not in ({"http", "https"} if _development else {"https"}) or
                not _parsed.hostname or _parsed.username is not None or _parsed.password is not None or
                _parsed.path or _parsed.query or _parsed.fragment or "*" in _origin or
                any(char in _origin for char in ("\\", "?", "#")) or any(char.isspace() for char in _origin)):
            raise ValueError
        _parsed.port  # Reject invalid/out-of-range ports, rather than silently accepting a typo.
    except ValueError:
        raise ImproperlyConfigured(
            "CORS_ALLOWED_ORIGINS must contain exact HTTPS origins without paths, wildcards or credentials. "
            "HTTP origins are supported only in development/test."
        ) from None

# --- Celery / Redis ---
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://redis:6379/0")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://redis:6379/1")
if THROTTLE_CACHE_URL:
    def _redis_database_identity(value):
        parsed = urlsplit(value)
        if parsed.scheme not in {"redis", "rediss"}:
            return None
        return (parsed.hostname, parsed.port or 6379, int(parsed.path.removeprefix("/") or "0"))

    try:
        if any(_redis_database_identity(THROTTLE_CACHE_URL) == _redis_database_identity(value)
               for value in (CELERY_BROKER_URL, CELERY_RESULT_BACKEND)):
            raise ImproperlyConfigured("The throttle Redis database must be separate from Celery broker and result databases.")
    except ValueError:
        raise ImproperlyConfigured("Redis database configuration is invalid.") from None


# --- Public base URL (used for email links) ---
SITE_URL = env(
    "SITE_URL",
    default="http://127.0.0.1:8000" if DEBUG else "https://api.flovers.app",
)

# --- Deep link config for mobile ---
DEEP_LINK_SCHEME = env("DEEP_LINK_SCHEME", default="flovers")
DEEP_LINK_HOST = env("DEEP_LINK_HOST", default="")  # keep empty -> flovers://path
DEEP_LINK_ENABLED = env.bool("DEEP_LINK_ENABLED", default=True)
PUBLIC_WEB_BASE = env("PUBLIC_WEB_BASE", default=SITE_URL)  # where /open/* is served

ANDROID_PACKAGE_NAME = "com.flovers.mobile"  # <-- set your actual appId
IOT_TLS_CA_CERT = env("IOT_TLS_CA_CERT", default="")

# --- Celery ---
CELERY_BEAT_SCHEDULE = {
    "flush-expired-auth-tokens-daily": {
        "task": "accounts.tasks.flush_expired_auth_tokens",
        "schedule": crontab(hour=3, minute=23),
    },
    "deliver-contact-invitations-every-minute": {
        "task": "contacts.tasks.deliver_invitation_emails",
        "schedule": crontab(),
    },
    "deliver-user-reports-every-minute": {
        "task": "contacts.report_tasks.deliver_user_report_emails",
        "schedule": crontab(),
    },
    "cleanup-closed-user-reports-daily": {
        "task": "contacts.report_tasks.cleanup_closed_user_reports",
        "schedule": crontab(hour=3, minute=43),
    },
    "cleanup-private-plant-photos-every-hour": {
        "task": "plant_instances.tasks.cleanup_private_plant_photos",
        "schedule": crontab(minute=17),
    },
    "check-and-send-daily-task-notifications-every-minute": {
        "task": "profiles.tasks.check_and_send_daily_task_notifications",
        "schedule": crontab(),  # every minute
    },
    "deliver-shared-care-notifications-every-minute": {
        "task": "sharing.tasks.deliver_shared_care_notifications",
        "schedule": crontab(),
    },
    "check-missing-device-readings-every-minute": {
        "task": "readings.tasks.check_missing_readings",
        "schedule": crontab(),
    },
}

CELERY_TIMEZONE = "UTC"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    # CHANGE: add BASE_DIR/templates
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

# --- Email (MailHog in Docker by default) ---
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="postfix")
EMAIL_PORT = env.int("EMAIL_PORT", default=25)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=False)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=30)
if not 1 <= EMAIL_TIMEOUT <= 120:
    raise ImproperlyConfigured("EMAIL_TIMEOUT must be between 1 and 120 seconds.")
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@flovers.app")
SERVER_EMAIL = env("SERVER_EMAIL", default=DEFAULT_FROM_EMAIL)

# Email + i18n helpers
EMAIL_SUBJECT_PREFIX = ""
EMAIL_DEFAULT_LANG = env("EMAIL_DEFAULT_LANG", default="en").strip()

# Where JSON translations live (core/i18n.py reads this)
I18N_LOCALES_DIR = BASE_DIR / "i18n" / "locales"

# Optional safety: supported langs list (used by helpers)
SUPPORTED_LANGS = ["en", "pl", "de", "it", "fr", "es", "pt", "ar", "hi", "zh", "ja", "ko", "id", "ru", "tr"]

# Contact (Support/Report Bug) inbox
SUPPORT_INBOX_EMAIL = env("SUPPORT_INBOX_EMAIL", default="support@flovers.app")

# Optional store links for invitations; leave blank until the listing is ready.
INVITATION_GOOGLE_PLAY_URL = env("INVITATION_GOOGLE_PLAY_URL", default="")
INVITATION_APP_STORE_URL = env("INVITATION_APP_STORE_URL", default="")
