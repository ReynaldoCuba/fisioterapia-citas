from .decorators import es_administrador, puede_gestionar_especialistas


def rol_usuario(request):
    """Agrega los roles y permisos de navegación al contexto."""
    return {
        'es_admin': es_administrador(request.user),
        'puede_gestionar_especialistas': puede_gestionar_especialistas(request.user),
    }
