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

DEBUG = False  # Cambiar a False si se expone fuera de la máquina local

ALLOWED_HOSTS = ['127.0.0.1', 'localhost']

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
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'citas' / 'static']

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
