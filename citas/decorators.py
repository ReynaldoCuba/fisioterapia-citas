from django.conf import settings
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied


def es_administrador(user):
    """Un administrador es superusuario o pertenece al grupo Administradores."""
    if not user.is_authenticated:
        return False
    return user.is_superuser or user.groups.filter(
        name=settings.GRUPO_ADMINISTRADORES
    ).exists()


def solo_administrador(vista):
    """Restringe una vista solo a administradores (gestión de Especialistas/usuarios)."""

    @login_required
    def wrapper(request, *args, **kwargs):
        if not es_administrador(request.user):
            raise PermissionDenied('Solo un administrador puede acceder a esta sección.')
        return vista(request, *args, **kwargs)

    return wrapper
