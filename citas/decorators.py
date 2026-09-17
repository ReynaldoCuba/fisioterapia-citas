from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def es_administrador(user):
    """Un administrador es superusuario o pertenece al grupo Administradores."""
    if not user.is_authenticated:
        return False
    return user.is_superuser or user.groups.filter(
        name=settings.GRUPO_ADMINISTRADORES
    ).exists()


def puede_gestionar_especialistas(user):
    """Administradores y recepcionistas pueden gestionar especialistas."""
    if not user.is_authenticated:
        return False
    return es_administrador(user) or user.groups.filter(
        name=settings.GRUPO_RECEPCIONISTAS
    ).exists()


def solo_administrador(vista):
    """Restringe una vista solo a administradores (gestión de Especialistas/usuarios)."""

    @login_required
    def wrapper(request, *args, **kwargs):
        if not es_administrador(request.user):
            raise PermissionDenied('Solo un administrador puede acceder a esta sección.')
        return vista(request, *args, **kwargs)

    return wrapper


def solo_gestion_especialistas(vista):
    """Restringe la gestión de especialistas a administradores y recepcionistas."""

    @login_required
    def wrapper(request, *args, **kwargs):
        if not puede_gestionar_especialistas(request.user):
            raise PermissionDenied(
                'Solo un administrador o recepcionista puede gestionar especialistas.'
            )
        return vista(request, *args, **kwargs)

    return wrapper
