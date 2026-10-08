"""
Configuración del proyecto Sistema de Reservas - Fisioterapia.
Pensado para uso local/escritorio (LAN interna de un consultorio),
con un administrador y 1-2 recepcionistas.
"""
import os

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------
# SEGURIDAD
# ------------------------------------------------------------------
# Debe definirse en el entorno de ejecución; nunca la guardes en el código.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError(
        'DJANGO_SECRET_KEY no está configurada. '
        'Define una clave secreta antes de iniciar Django.'
    )

DEBUG = os.environ.get('DJANGO_DEBUG', '').strip().lower() in {'1', 'true', 'yes'}
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        'DJANGO_ALLOWED_HOSTS',
        '127.0.0.1,localhost,reynaldocuba.pythonanywhere.com',
    ).split(',')
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = ['https://reynaldocuba.pythonanywhere.com']
SECURE_SSL_REDIRECT = os.environ.get(
    'DJANGO_SECURE_SSL_REDIRECT', ''
).strip().lower() in {'1', 'true', 'yes'}
SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT
CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
SECURE_HSTS_SECONDS = (
    int(os.environ.get('DJANGO_SECURE_HSTS_SECONDS', '0'))
    if SECURE_SSL_REDIRECT else 0
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = (
    SECURE_HSTS_SECONDS > 0
    and os.environ.get('DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS', '').strip().lower()
    in {'1', 'true', 'yes'}
)
SECURE_HSTS_PRELOAD = (
    SECURE_HSTS_SECONDS >= 31536000
    and SECURE_HSTS_INCLUDE_SUBDOMAINS
    and os.environ.get('DJANGO_SECURE_HSTS_PRELOAD', '').strip().lower()
    in {'1', 'true', 'yes'}
)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
if os.environ.get('DJANGO_TRUST_X_FORWARDED_PROTO', '').strip().lower() in {'1', 'true', 'yes'}:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# ------------------------------------------------------------------
# APLICACIONES
# ------------------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',

    'citas',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'fisioterapia_citas.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'citas' / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'citas.context_processors.rol_usuario',
            ],
        },
    },
]

WSGI_APPLICATION = 'fisioterapia_citas.wsgi.application'

# ------------------------------------------------------------------
# BASE DE DATOS (SQLite - suficiente para uso local de consultorio)
# ------------------------------------------------------------------
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# ------------------------------------------------------------------
# VALIDACIÓN DE CONTRASEÑAS
# ------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ------------------------------------------------------------------
# INTERNACIONALIZACIÓN (Perú)
# ------------------------------------------------------------------
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/Lima'
USE_I18N = True
USE_TZ = True

# ------------------------------------------------------------------
# ARCHIVOS ESTÁTICOS
# ------------------------------------------------------------------
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'citas' / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ------------------------------------------------------------------
# AUTENTICACIÓN / LOGIN
# ------------------------------------------------------------------
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

# Nombres de los grupos de permisos que usa la aplicación
GRUPO_ADMINISTRADORES = 'Administradores'
GRUPO_RECEPCIONISTAS = 'Recepcionistas'
GRUPO_PROFESIONALES_CLINICOS = 'Profesionales clínicos'

BACKUP_RETENTION_DAYS = int(os.environ.get('DJANGO_BACKUP_RETENTION_DAYS', '30'))
BACKUP_DIR = Path(os.environ.get('DJANGO_BACKUP_DIR', BASE_DIR / 'backups'))

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'audit_console': {
            'class': 'logging.StreamHandler',
            'level': 'INFO',
        },
    },
    'loggers': {
        'citas.audit': {
            'handlers': ['audit_console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}
