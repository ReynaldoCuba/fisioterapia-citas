from .decorators import es_administrador


def rol_usuario(request):
    """Agrega 'es_admin' al contexto de todas las plantillas."""
    return {'es_admin': es_administrador(request.user)}
